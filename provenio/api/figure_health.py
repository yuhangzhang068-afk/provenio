"""图件体检（S3-W14）：对任一图件给出可读的检查结果并显示在图件卡上。

检查项：按 85 mm 期刊版心折算后的最小字号、配色是否色盲友好、标签是否重叠、
是否标注样本量与统计方法、是否能导出矢量格式。结果只依据当前图件 spec/style 与
真实渲染，不伪造通过；缺少数据文件时如实标为「无法检查」。
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

from provenio.adapters import plotting, tabular
from provenio.registry import datasets as ds_repo

JOURNAL_WIDTH_MM = 85.0
MIN_FONT_PT = 7.0


def _effective_spec(spec: dict[str, Any], style: str) -> dict[str, Any]:
    out = dict(spec)
    if style != "paper" and float(out.get("width_mm") or 85.0) == 85.0:
        out["width_mm"] = float(plotting.STYLE_PRESETS[style]["width_mm"])
    return out


@lru_cache(maxsize=128)
def _render_checks(stored_path: str, fmt: str, spec_json: str, style: str) -> dict[str, Any]:
    """按（数据文件、有效 spec、风格）缓存真实渲染检查，避免列表请求重复重绘。"""
    try:
        frame = tabular.read_table_file(stored_path, fmt)
        spec_dict = json.loads(spec_json)
        chart_spec = plotting.ChartSpec(**spec_dict)
        report: dict[str, Any] = {}
        data = plotting.render_chart(frame, chart_spec, "svg", style=style, report=report)
        vector_ok = bool(data) and data.lstrip().startswith(b"<?xml")
        return {
            "ok": True,
            "overlaps": list(report.get("label_overlaps") or []),
            "vector_ok": vector_ok,
            "error": "",
        }
    except Exception as exc:  # noqa: BLE001 - 体检需要把任何渲染问题转成可读结果
        return {"ok": False, "overlaps": [], "vector_ok": False, "error": str(exc)}


def _item(
    key: str,
    label: str,
    status: str,
    value: str,
    detail: str,
    suggestion: str = "",
) -> dict[str, Any]:
    return {
        "key": key,
        "label": label,
        "status": status,
        "value": value,
        "detail": detail,
        "suggestion": suggestion,
    }


def _summary(items: list[dict[str, Any]]) -> dict[str, Any]:
    passed = sum(1 for item in items if item["status"] == "pass")
    warnings = sum(1 for item in items if item["status"] == "warn")
    failed = sum(1 for item in items if item["status"] == "fail")
    unknown = sum(1 for item in items if item["status"] == "unknown")
    total = len(items)
    text = f"{passed}/{total} 通过"
    if failed:
        text += f" · {failed} 项不达标"
    if warnings:
        text += f" · {warnings} 项建议"
    if unknown:
        text += f" · {unknown} 项无法检查"
    return {
        "total": total,
        "passed": passed,
        "warnings": warnings,
        "failed": failed,
        "unknown": unknown,
        "all_pass": passed == total and total > 0,
        "text": text,
    }


def _font_check(spec: dict[str, Any], style: str, preset: dict[str, Any]) -> dict[str, Any]:
    width_mm = float(spec.get("width_mm") or 85.0)
    font_scale = float(spec.get("font_scale") or 1.0)
    base_min = min(float(plotting.STYLE_RC[key]) for key in plotting.STYLE_RC_KEYS)
    raw_min = round(base_min * float(preset["font_scale"]) * font_scale, 2)
    shrink = 1.0 if width_mm <= JOURNAL_WIDTH_MM else JOURNAL_WIDTH_MM / width_mm
    scaled = round(raw_min * shrink, 2)
    passed = scaled >= MIN_FONT_PT
    detail = (
        f"当前风格「{preset['label']}」最小字号 {raw_min:g} pt（字号倍率 {font_scale:g}），"
        f"图宽 {width_mm:g} mm；按 {JOURNAL_WIDTH_MM:g} mm 期刊版心折算为 {scaled:g} pt，"
        f"常用下限 {MIN_FONT_PT:g} pt。"
    )
    suggestion = (
        "" if passed else "缩小图宽、换用字号更大的风格，或在返修意见里写「字号放大 1.3 倍」"
    )
    return _item(
        "font_size",
        "版心最小字号",
        "pass" if passed else "fail",
        f"{scaled:g} pt",
        detail,
        suggestion,
    )


def _palette_check(spec: dict[str, Any]) -> dict[str, Any]:
    palette = str(spec.get("palette") or "default")
    custom = bool(spec.get("colors"))
    if custom:
        return _item(
            "colorblind",
            "色盲友好配色",
            "warn",
            "自定义颜色",
            "图件使用了自定义颜色列表，无法自动判定是否色盲友好，需要人工确认。",
            "如不确定，在返修意见里写「配色改成色盲友好」使用 Okabe-Ito 色板",
        )
    if palette in ("okabe_ito", "gray"):
        label = "Okabe-Ito" if palette == "okabe_ito" else "灰度"
        return _item(
            "colorblind",
            "色盲友好配色",
            "pass",
            label,
            f"当前色板为 {label}，属于色盲友好/灰度可辨配色。",
        )
    return _item(
        "colorblind",
        "色盲友好配色",
        "warn",
        "未采用",
        f"当前色板为「{palette}」，未采用色盲友好配色；色觉差异读者可能难以区分分组颜色。",
        "在返修意见里写「配色改成色盲友好」（Okabe-Ito）或「配色改成灰度」",
    )


def _overlap_check(cached: dict[str, Any] | None) -> dict[str, Any]:
    if cached is None:
        return _item(
            "label_overlap",
            "标签重叠",
            "unknown",
            "无法检查",
            "缺少可读取的数据版本文件，无法按当前参数真实渲染检查标签重叠。",
        )
    if not cached["ok"]:
        return _item(
            "label_overlap",
            "标签重叠",
            "fail",
            "渲染失败",
            f"按当前参数渲染失败：{cached['error']}",
        )
    overlaps = cached["overlaps"]
    if not overlaps:
        return _item(
            "label_overlap",
            "标签重叠",
            "pass",
            "无重叠",
            "按当前版心与风格真实渲染，未检测到标题、轴标签、刻度或图例文字互相重叠。",
        )
    shown = "；".join(
        f"「{item['a']}」↔「{item['b']}」（重叠 {round(float(item['ratio']) * 100)}%）"
        for item in overlaps[:3]
    )
    return _item(
        "label_overlap",
        "标签重叠",
        "warn",
        f"{len(overlaps)} 处",
        f"检测到 {len(overlaps)} 处标签重叠：{shown}。",
        "在返修意见里写「图宽改为 120 mm」或缩短标签/分组名",
    )


def _annotation_checks(spec: dict[str, Any]) -> list[dict[str, Any]]:
    show_n = bool(spec.get("show_n"))
    stats_note = str(spec.get("stats_note") or "").strip()
    return [
        _item(
            "sample_size",
            "样本量标注",
            "pass" if show_n else "warn",
            "已标注" if show_n else "未标注",
            "图底已标注各组样本量。" if show_n else "图底未标注样本量，读者无法直接看出每组 n。",
            "" if show_n else "在返修意见里写「标注样本量」",
        ),
        _item(
            "stats_note",
            "统计方法标注",
            "pass" if stats_note else "warn",
            "已标注" if stats_note else "未标注",
            f"图底已标注统计方法：{stats_note}。" if stats_note else "图底未标注统计方法。",
            "" if stats_note else "在返修意见里写「标注统计方法：Welch t 检验」",
        ),
    ]


def _vector_check(cached: dict[str, Any] | None) -> dict[str, Any]:
    if cached is None:
        return _item(
            "vector",
            "矢量导出",
            "unknown",
            "无法确认",
            "缺少可读取的数据版本文件，无法确认当前参数能导出矢量格式。",
        )
    if cached["ok"] and cached["vector_ok"]:
        return _item(
            "vector",
            "矢量导出",
            "pass",
            "SVG / PDF",
            "按当前风格与参数可导出 SVG 与 PDF 矢量图（PNG 为位图导出）。",
        )
    return _item(
        "vector",
        "矢量导出",
        "fail",
        "失败",
        f"按当前风格与参数无法生成矢量 SVG：{cached['error'] or '输出不是有效 SVG'}",
    )


def check_figure(conn, figure: dict[str, Any]) -> dict[str, Any]:
    """返回图件体检结构：{summary, items}；任何异常都转成可读状态而非崩溃。"""
    spec = dict(figure.get("spec") or {})
    style = str(figure.get("style") or "paper")
    preset = plotting.STYLE_PRESETS.get(style)
    if preset is None:
        items = [
            _item(
                "params",
                "渲染参数",
                "fail",
                "风格无效",
                f"不支持的风格预设：{style}",
                "在「图件库」卡片上重新选择论文 / PPT / 海报风格",
            )
        ]
        return {"summary": _summary(items), "items": items}
    effective = _effective_spec(spec, style)
    try:
        plotting.ChartSpec(**effective)
    except (TypeError, plotting.ChartError) as exc:
        items = [
            _item(
                "params",
                "渲染参数",
                "fail",
                "参数不合法",
                f"当前图件参数无法渲染：{exc}",
                "在「图件库」卡片或「圈选返修」中修正参数",
            )
        ]
        return {"summary": _summary(items), "items": items}

    cached: dict[str, Any] | None = None
    dataset_id = figure.get("dataset_id")
    if dataset_id:
        version = ds_repo.get_version(
            conn, int(dataset_id), figure.get("dataset_version_id")
        )
        if version is not None:
            stored = ds_repo.get_stored_path(conn, int(version["id"]))
            if stored and Path(stored).is_file():
                cached = _render_checks(
                    str(stored),
                    str(version["format"]),
                    json.dumps(effective, ensure_ascii=False, sort_keys=True),
                    style,
                )

    items = [
        _font_check(effective, style, preset),
        _palette_check(spec),
        _overlap_check(cached),
        *_annotation_checks(spec),
        _vector_check(cached),
    ]
    return {"summary": _summary(items), "items": items}


__all__ = ["MIN_FONT_PT", "JOURNAL_WIDTH_MM", "check_figure"]
