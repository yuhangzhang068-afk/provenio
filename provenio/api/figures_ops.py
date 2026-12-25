"""图件库编排（PW-W3）：保存图件卡、按风格预设重绘、导出与检索。

图件卡存“数据 + 参数 + 风格”，重绘时从数据集版本重新渲染，保证改颜色/分组/尺寸/风格后
即时得到同一张图的新版本；分析运行产生的图件以运行目录里的文件为准。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd

from provenio.adapters import plotting, tabular
from provenio.api import analysis_ops, figure_health, figure_revision
from provenio.registry import datasets as ds_repo
from provenio.registry import runs as runs_repo

CHART_REQUIRED = ("dataset_id",)


class FigureError(ValueError):
    """图件参数或数据问题（中文消息直接展示给作者）。"""


def styles() -> list[dict[str, Any]]:
    return [
        {"key": key, **{k: v for k, v in preset.items()}}
        for key, preset in plotting.STYLE_PRESETS.items()
    ]


def _load_frame(conn, dataset_id: int, version_id: int | None) -> tuple[pd.DataFrame, int]:
    version = ds_repo.get_version(conn, int(dataset_id), version_id)
    if version is None:
        raise FigureError(f"数据集 {dataset_id} 或指定版本不存在")
    stored = ds_repo.get_stored_path(conn, int(version["id"]))
    if not stored or not Path(stored).is_file():
        raise FigureError("数据文件已不在本机，无法重绘")
    return tabular.read_table_file(stored, version["format"]), int(version["id"])


def effective_spec(
    spec: dict[str, Any], style: str, width_mm: float | None = None
) -> dict[str, Any]:
    """风格预设改字号/线宽；默认 85 mm 宽度的图在非论文风格下换成预设宽度。"""
    if style not in plotting.STYLE_PRESETS:
        raise FigureError(f"不支持的风格预设：{style}")
    out = dict(spec)
    if width_mm is not None:
        out["width_mm"] = float(width_mm)
    elif style != "paper" and float(out.get("width_mm") or 85.0) == 85.0:
        out["width_mm"] = float(plotting.STYLE_PRESETS[style]["width_mm"])
    return out


def render_chart_style(
    frame: pd.DataFrame, spec: dict[str, Any], style: str, fmt: str, width_mm: float | None = None
) -> bytes:
    chart_spec = plotting.ChartSpec(**effective_spec(spec, style, width_mm))
    return plotting.render_chart(frame, chart_spec, fmt, style=style)


def save_figure(conn, data_dir: str | Path, payload: dict[str, Any]) -> dict[str, Any]:
    """保存图件卡。chart 来源：{title, dataset_id, version_id?, spec, style, note}；
    run 来源：{title, run_id, figure_name, style?, note}。保存前先渲染一次 SVG 校验参数。"""
    title = str(payload.get("title") or "").strip()
    source = str(payload.get("source") or "chart")
    style = str(payload.get("style") or "paper")
    if style not in plotting.STYLE_PRESETS:
        raise FigureError(f"不支持的风格预设：{style}")
    note = str(payload.get("note") or "")
    if source == "chart":
        dataset_id = payload.get("dataset_id")
        if dataset_id is None:
            raise FigureError("图件卡必须指定数据集")
        spec = dict(payload.get("spec") or {})
        if not title:
            chart_label = {
                "box": "箱线图",
                "violin": "小提琴图",
                "bar": "柱状图",
                "scatter": "散点图",
                "heatmap": "热图",
                "volcano": "火山图",
            }.get(str(spec.get("chart")), "图件")
            title = f"{chart_label}：{'、'.join(spec.get('y') or []) or '图'}"
        frame, version_id = _load_frame(conn, int(dataset_id), payload.get("version_id"))
        try:
            render_chart_style(frame, spec, style, "svg")
        except plotting.ChartError as exc:
            raise FigureError(str(exc)) from exc
        figure_id = runs_repo.create_figure(
            conn,
            title=title,
            source="chart",
            spec=spec,
            dataset_id=int(dataset_id),
            dataset_version_id=version_id,
            style=style,
            note=note,
        )
        runs_repo.add_audit(
            conn,
            "figure",
            figure_id,
            "created",
            {"source": "chart", "dataset_id": int(dataset_id), "chart": spec.get("chart")},
        )
        return get_figure(conn, figure_id)
    if source == "run":
        run_id = payload.get("run_id")
        run = runs_repo.get_run(conn, int(run_id)) if run_id is not None else None
        if run is None:
            raise FigureError(f"运行记录 {run_id} 不存在")
        figure_name = str(payload.get("figure_name") or "")
        entry = next((f for f in run.get("figures", []) if f.get("name") == figure_name), None)
        if entry is None:
            raise FigureError(f"运行里没有图件：{figure_name}")
        if not title:
            title = str(entry.get("title") or entry.get("name") or "分析图件")
        figure_id = runs_repo.create_figure(
            conn,
            title=title,
            source="run",
            spec=dict(entry.get("spec") or {}),
            dataset_id=run["dataset_id"],
            dataset_version_id=run.get("dataset_version_id"),
            style=style,
            run_id=int(run_id),
            figure_name=figure_name,
            note=note,
        )
        runs_repo.add_audit(
            conn,
            "figure",
            figure_id,
            "created",
            {"source": "run", "run_id": int(run_id), "figure_name": figure_name},
        )
        return get_figure(conn, figure_id)
    raise FigureError(f"不支持的图件来源：{source}")


def _decorate(conn, item: dict[str, Any]) -> dict[str, Any]:
    ds = ds_repo.get_dataset(conn, int(item["dataset_id"])) if item.get("dataset_id") else None
    item["dataset_name"] = ds["name"] if ds else ""
    if item.get("run_id"):
        run = runs_repo.get_run(conn, int(item["run_id"]))
        item["recipe_name"] = run.get("recipe_name", "") if run else ""
    else:
        item["recipe_name"] = ""
    item["revision_count"] = runs_repo.count_figure_revisions(conn, int(item["id"]))
    item["health"] = figure_health.check_figure(conn, item)
    return item


def get_figure(conn, figure_id: int) -> dict[str, Any]:
    item = runs_repo.get_figure(conn, figure_id)
    if item is None:
        raise FigureError(f"图件 {figure_id} 不存在")
    return _decorate(conn, item)


def list_figures(
    conn,
    *,
    query: str | None = None,
    dataset_id: int | None = None,
    style: str | None = None,
    limit: int = 100,
) -> list[dict[str, Any]]:
    return [
        _decorate(conn, item)
        for item in runs_repo.list_figures(
            conn, query=query, dataset_id=dataset_id, style=style, limit=limit
        )
    ]


def update_figure(
    conn, data_dir: str | Path, figure_id: int, fields: dict[str, Any]
) -> dict[str, Any]:
    current = runs_repo.get_figure(conn, figure_id)
    if current is None:
        raise FigureError(f"图件 {figure_id} 不存在")
    changes: dict[str, Any] = {}
    if "title" in fields and fields["title"] is not None:
        title = str(fields["title"]).strip()
        if not title:
            raise FigureError("图件标题不能为空")
        changes["title"] = title
    if "style" in fields and fields["style"] is not None:
        style = str(fields["style"])
        if style not in plotting.STYLE_PRESETS:
            raise FigureError(f"不支持的风格预设：{style}")
        changes["style"] = style
    if "note" in fields and fields["note"] is not None:
        changes["note"] = str(fields["note"])
    if "spec" in fields and fields["spec"] is not None:
        if current["source"] != "chart":
            raise FigureError("分析运行产生的图件不能直接改参数，请到分析页用同一模块重跑")
        spec = dict(fields["spec"])
        frame, _ = _load_frame(conn, int(current["dataset_id"]), current.get("dataset_version_id"))
        try:
            render_chart_style(frame, spec, changes.get("style", current["style"]), "svg")
        except plotting.ChartError as exc:
            raise FigureError(str(exc)) from exc
        changes["spec"] = spec
    if changes:
        runs_repo.update_figure(conn, figure_id, changes)
        runs_repo.add_audit(conn, "figure", figure_id, "updated", {"fields": sorted(changes)})
    return get_figure(conn, figure_id)


def render_figure(
    conn,
    data_dir: str | Path,
    figure_id: int,
    *,
    fmt: str = "svg",
    style: str | None = None,
    width_mm: float | None = None,
) -> tuple[bytes, str]:
    """按图件卡渲染/导出；返回 (字节, 建议文件名)。运行来源的图件优先返回运行目录里的对应格式。"""
    if fmt not in plotting.EXPORT_FORMATS:
        raise FigureError(f"不支持的导出格式：{fmt}")
    item = runs_repo.get_figure(conn, figure_id)
    if item is None:
        raise FigureError(f"图件 {figure_id} 不存在")
    chosen_style = style or item.get("style") or "paper"
    if chosen_style not in plotting.STYLE_PRESETS:
        raise FigureError(f"不支持的风格预设：{chosen_style}")
    stem = f"figure_{figure_id}_{chosen_style}"
    if item["source"] == "run":
        run_id = int(item["run_id"] or 0)
        run = runs_repo.get_run(conn, run_id)
        entry = next(
            (f for f in (run or {}).get("figures", []) if f.get("name") == item.get("figure_name")),
            None,
        )
        if entry is None:
            raise FigureError("对应的分析运行或图件已不存在")
        stored_rel = (entry.get("files") or {}).get(fmt)
        if stored_rel:
            try:
                path = analysis_ops.run_file(data_dir, run_id, stored_rel)
                return path.read_bytes(), f"{item['figure_name']}_{chosen_style}.{fmt}"
            except analysis_ops.AnalysisError:
                pass
        if entry.get("spec") and item.get("dataset_id"):
            frame, _ = _load_frame(conn, int(item["dataset_id"]), item.get("dataset_version_id"))
            return render_chart_style(
                frame, item["spec"], chosen_style, fmt, width_mm
            ), f"{stem}.{fmt}"
        raise FigureError(f"该运行图件没有 {fmt} 文件，可尝试用其他格式导出")
    if not item.get("dataset_id"):
        raise FigureError("图件卡缺少数据集，无法重绘")
    frame, _ = _load_frame(conn, int(item["dataset_id"]), item.get("dataset_version_id"))
    try:
        data = render_chart_style(frame, item["spec"], chosen_style, fmt, width_mm)
    except plotting.ChartError as exc:
        raise FigureError(str(exc)) from exc
    return data, f"{stem}.{fmt}"


def delete_figure(conn, figure_id: int) -> bool:
    ok = runs_repo.delete_figure(conn, figure_id)
    if ok:
        runs_repo.add_audit(conn, "figure", figure_id, "deleted", {})
    return ok


def revise_figure(
    conn,
    data_dir: str | Path,
    figure_id: int,
    *,
    instruction: str,
    selection: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """按圈选框与一句修改意见解析参数改动，校验重绘后落库并保留历史。"""
    current = runs_repo.get_figure(conn, figure_id)
    if current is None:
        raise FigureError(f"图件 {figure_id} 不存在")
    if current["source"] != "chart":
        raise FigureError(
            "分析运行产生的图件暂不支持图上返修（以运行目录文件为准）；请先在「图件」页快速出图另存为图件卡再返修"
        )
    if not current.get("dataset_id"):
        raise FigureError("图件卡缺少数据集，无法重绘")
    box = figure_revision.normalize_selection(selection)
    changes, new_title, new_spec, notes = figure_revision.parse_instruction(
        instruction, dict(current.get("spec") or {}), str(current.get("title") or "")
    )
    if box is not None:
        changes["selection"] = {"before": None, "after": box}
        notes.append(
            f"已记录框选区域（x {box['x0']:g}%–{box['x1']:g}%，y {box['y0']:g}%–{box['y1']:g}%）"
        )
    frame, _ = _load_frame(conn, int(current["dataset_id"]), current.get("dataset_version_id"))
    try:
        render_chart_style(frame, new_spec, current["style"], "svg")
    except plotting.ChartError as exc:
        raise FigureError(f"按意见重绘失败：{exc}") from exc
    fields: dict[str, Any] = {"spec": new_spec}
    if new_title != current["title"]:
        fields["title"] = new_title
    runs_repo.update_figure(conn, figure_id, fields)
    revision_id = runs_repo.create_figure_revision(
        conn,
        figure_id,
        instruction=str(instruction).strip(),
        selection=box,
        changes=changes,
        spec_before=dict(current.get("spec") or {}),
        spec_after=new_spec,
        title_before=str(current["title"]),
        title_after=new_title,
    )
    runs_repo.add_audit(
        conn,
        "figure",
        figure_id,
        "revised",
        {"revision_id": revision_id, "instruction": str(instruction).strip(), "changes": changes},
    )
    revision = runs_repo.get_figure_revision(conn, revision_id)
    return {
        "figure": get_figure(conn, figure_id),
        "revision": revision,
        "changes": changes,
        "notes": notes,
        "message": "已按意见重绘并保存改动历史：" + "；".join(notes),
        "revision_count": runs_repo.count_figure_revisions(conn, figure_id),
    }


def list_revisions(conn, figure_id: int) -> list[dict[str, Any]]:
    if runs_repo.get_figure(conn, figure_id) is None:
        raise FigureError(f"图件 {figure_id} 不存在")
    return runs_repo.list_figure_revisions(conn, figure_id)
