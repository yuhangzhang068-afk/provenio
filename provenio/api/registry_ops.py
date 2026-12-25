"""数据登记簿、公开数据导入、来源卡与老师项目静态站点（S5 Track A）。"""

# ruff: noqa: E501

from __future__ import annotations

import html
import re
import shutil
import sqlite3
import zipfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from provenio.adapters import tabular
from provenio.api import datasets_ops
from provenio.registry import datasets as ds_repo

GEO_RE = re.compile(r"^GSE\d{3,9}$", re.IGNORECASE)
TABULAR_EXT = {".csv", ".tsv", ".txt", ".xlsx", ".xls"}
STORAGE_KINDS = {"local", "external", "cloud"}


class RegistryError(ValueError):
    """登记簿操作失败（中文消息可直接展示）。"""


def _now() -> str:
    return datetime.now(UTC).astimezone().strftime("%Y-%m-%d %H:%M:%S")


def ensure_project(conn: sqlite3.Connection) -> int:
    row = conn.execute("SELECT id FROM projects ORDER BY id LIMIT 1").fetchone()
    if row is not None:
        return int(row[0])
    cur = conn.execute(
        "INSERT INTO projects(name, root_path, created_at) VALUES (?,?,?)",
        ("默认项目", "", _now()),
    )
    conn.commit()
    return int(cur.lastrowid)


def _record_version(conn: sqlite3.Connection, dataset_id: int) -> dict[str, Any] | None:
    cur = ds_repo.get_version(conn, dataset_id, None)
    return cur


def registry_overview(conn: sqlite3.Connection, data_dir: str | Path) -> dict[str, Any]:
    """登记簿总览：数据集元数据 + 重复文件 + 孤儿文件（只读目录清单，不读数据内容）。"""
    rows = conn.execute("SELECT * FROM datasets ORDER BY id DESC").fetchall()
    items: list[dict[str, Any]] = []
    by_sha: dict[str, list[dict[str, Any]]] = {}
    stored_paths: set[str] = set()
    for version in conn.execute(
        "SELECT v.*, d.name AS dataset_name FROM dataset_versions v"
        " JOIN datasets d ON d.id = v.dataset_id ORDER BY v.id"
    ):
        stored_paths.add(str(Path(version["stored_path"]).resolve()))
        if version["sha256"]:
            by_sha.setdefault(str(version["sha256"]), []).append(
                {
                    "dataset_id": int(version["dataset_id"]),
                    "dataset_name": version["dataset_name"],
                    "version_no": int(version["version_no"]),
                    "filename": version["filename"],
                    "version_id": int(version["id"]),
                }
            )
    for row in rows:
        current = _record_version(conn, int(row["id"]))
        items.append(
            {
                "id": int(row["id"]),
                "name": row["name"],
                "batch": row["batch"] or "",
                "collected_at": row["collected_at"] or "",
                "samples": int(current["rows"]) if current else 0,
                "cols": int(current["cols"]) if current else 0,
                "checksum": str(current["sha256"]) if current else "",
                "filename": str(current["filename"]) if current else "",
                "storage_location": row["storage_location"] or "",
                "storage_kind": row["storage_kind"] if "storage_kind" in row.keys() else "local",
                "is_offline": bool(row["is_offline"]),
                "source": (row["source"] if "source" in row.keys() else "") or "",
                "license": (row["license"] if "license" in row.keys() else "") or "",
                "version_count": int(
                    conn.execute(
                        "SELECT COUNT(*) FROM dataset_versions WHERE dataset_id=?",
                        (int(row["id"]),),
                    ).fetchone()[0]
                ),
                "created_at": row["created_at"],
            }
        )
    duplicates = [
        {"sha256": sha, "files": files} for sha, files in by_sha.items() if len(files) > 1
    ]
    orphans: list[dict[str, Any]] = []
    datasets_root = Path(data_dir) / "datasets"
    if datasets_root.is_dir():
        for path in sorted(datasets_root.rglob("*")):
            if not path.is_file():
                continue
            if path.resolve() in stored_paths:
                continue
            stat = path.stat()
            orphans.append(
                {
                    "path": path.relative_to(Path(data_dir)).as_posix(),
                    "size": stat.st_size,
                    "modified_at": datetime.fromtimestamp(stat.st_mtime, tz=UTC).strftime(
                        "%Y-%m-%d %H:%M:%S"
                    ),
                }
            )
    cards = [
        dict(row)
        for row in conn.execute(
            "SELECT id, title, summary, source_ref, source_path, created_at"
            " FROM cards WHERE kind='dataset' ORDER BY id DESC LIMIT 50"
        ).fetchall()
    ]
    return {
        "count": len(items),
        "items": items,
        "duplicates": duplicates,
        "duplicate_count": len(duplicates),
        "orphans": orphans,
        "orphan_count": len(orphans),
        "source_cards": cards,
    }


def _create_source_card(
    conn: sqlite3.Connection,
    *,
    title: str,
    summary: str,
    body: str,
    source_ref: str,
    source_path: str = "",
) -> int:
    project_id = ensure_project(conn)
    now = _now()
    cur = conn.execute(
        "INSERT INTO cards(project_id, kind, title, summary, body, status, source_ref,"
        " source_path, created_by, created_at, updated_at)"
        " VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (
            project_id,
            "dataset",
            title,
            summary,
            body,
            "draft",
            source_ref,
            source_path,
            "human",
            now,
            now,
        ),
    )
    conn.commit()
    return int(cur.lastrowid)


def register_batch(
    conn: sqlite3.Connection,
    data_dir: str | Path,
    *,
    filename: str,
    content_base64: str,
    name: str = "",
    batch: str = "",
    collected_at: str = "",
    storage_location: str = "",
    storage_kind: str = "local",
    is_offline: bool = False,
    source: str = "",
    license: str = "",
    note: str = "",
    description: str = "",
) -> dict[str, Any]:
    """一键登记新批次：写入数据集 + 版本哈希 + 自动生成来源卡。"""
    if storage_kind not in STORAGE_KINDS:
        raise RegistryError("存放类型只能是 local（本机）/ external（外置卷）/ cloud（云盘）")
    if not name.strip():
        raise RegistryError("请填写批次的数据集名称")
    detail = datasets_ops.register_base64(
        conn,
        data_dir,
        {
            "filename": filename,
            "content_base64": content_base64,
            "name": name.strip(),
            "description": description,
            "batch": batch,
            "collected_at": collected_at,
            "storage_location": storage_location,
            "is_offline": is_offline,
            "source": source or "manual",
            "license": license,
            "storage_kind": storage_kind,
            "note": note,
        },
    )
    current = detail.get("current") or {}
    checksum = str(current.get("sha256") or "")
    card_id = _create_source_card(
        conn,
        title=f"数据来源：{detail['name']}",
        summary=(
            f"批次 {batch or '未填'}；样本数 {int(current.get('rows') or 0)}；"
            f"校验和 {checksum[:16]}…；存放 {storage_location or '未填'}"
            f"（{'离线' if is_offline else storage_kind}）；来源 {source or 'manual'}；"
            f"许可证 {license or '未声明'}"
        ),
        body=(
            f"# 数据来源卡：{detail['name']}\n\n"
            f"- 数据集 ID：#{detail['id']}\n"
            f"- 批次：{batch or '未填'}\n"
            f"- 采集日期：{collected_at or '未填'}\n"
            f"- 样本数：{int(current.get('rows') or 0)}\n"
            f"- 校验和（SHA-256）：`{checksum}`\n"
            f"- 存放位置：{storage_location or '未填'}（{storage_kind}，{'离线' if is_offline else '在线'}）\n"
            f"- 来源：{source or 'manual'}\n"
            f"- 许可证：{license or '未声明，使用前请按原始条目核对'}\n"
        ),
        source_ref=source,
        source_path=str(current.get("filename") or ""),
    )
    return {
        "dataset": detail,
        "source_card_id": card_id,
        "checksum": checksum,
        "samples": int(current.get("rows") or 0),
    }


def _geo_url(accession: str) -> str:
    return f"https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc={accession}"


def import_public(
    conn: sqlite3.Connection,
    data_dir: str | Path,
    *,
    accession: str = "",
    local_dir: str = "",
    name: str = "",
    license: str = "",
    batch: str = "",
    storage_location: str = "",
    storage_kind: str = "external",
    is_offline: bool = False,
    max_files: int = 8,
) -> dict[str, Any]:
    """公开数据集一键流程：GEO 编号或本地文件夹 → 登记 → 生成来源卡。

    - 本地文件夹：逐个登记其中的表格文件，来源记为 `GEO:GSE…` 或 `folder:<名称>`。
    - 只填 GEO 编号：不下载大文件；先建立「待下载」来源卡并给出 NCBI 链接，
      提示把补充文件下载到本地目录后再一键登记（不伪造数据集）。
    """
    acc = accession.strip().upper()
    if acc and not GEO_RE.match(acc):
        raise RegistryError("GEO 编号格式应类似 GSE12345")
    folder = Path(local_dir).expanduser() if local_dir.strip() else None
    if not acc and folder is None:
        raise RegistryError("请填写 GEO 编号或本地文件夹路径（至少一个）")
    source_label = f"GEO:{acc}" if acc else f"folder:{folder.name if folder else ''}"
    if folder is None:
        url = _geo_url(acc)
        card_id = _create_source_card(
            conn,
            title=f"GEO 来源（待下载）：{acc}",
            summary=f"尚未登记数据文件；请从 NCBI GEO 下载补充表格到本地目录后一键登记。链接：{url}",
            body=f"# GEO 来源：{acc}\n\n- 入口：{url}\n- 状态：待下载补充文件\n- 许可证：{license or '未声明，请核对 GEO 条目'}\n",
            source_ref=url,
        )
        return {
            "mode": "geo_pending",
            "accession": acc,
            "url": url,
            "datasets": [],
            "source_card_id": card_id,
            "message": f"已建立 {acc} 的待下载来源卡；把补充表格下载到本地文件夹后，再填写本地目录即可一键登记。",
        }
    if not folder.is_dir():
        raise RegistryError(f"本地文件夹不存在：{folder}")
    files = [p for p in sorted(folder.iterdir()) if p.is_file() and p.suffix.lower() in TABULAR_EXT]
    if not files:
        raise RegistryError(f"文件夹里没有可登记的表格文件（支持 csv/tsv/txt/xlsx）：{folder}")
    registered: list[dict[str, Any]] = []
    skipped: list[str] = []
    for path in files[:max_files]:
        if path.stat().st_size > tabular.MAX_UPLOAD_BYTES:
            skipped.append(f"{path.name}（超过 {tabular.MAX_UPLOAD_BYTES // (1024 * 1024)} MB）")
            continue
        dataset_name = (name.strip() or folder.name) + (f" · {path.stem}" if len(files) > 1 else "")
        try:
            detail = datasets_ops.register_path(conn, data_dir, str(path), dataset_name)
        except (tabular.TableError, ValueError) as exc:
            skipped.append(f"{path.name}（{exc}）")
            continue
        ds_repo.update_metadata(
            conn,
            int(detail["id"]),
            {
                "batch": batch,
                "collected_at": "",
                "storage_location": storage_location or folder.name,
                "storage_kind": storage_kind,
                "is_offline": is_offline,
                "source": source_label,
                "license": license,
                "description": f"公开数据导入自 {source_label}（{path.name}）",
            },
        )
        detail = datasets_ops.dataset_detail(conn, int(detail["id"])) or detail
        current = detail.get("current") or {}
        registered.append(
            {
                "dataset_id": int(detail["id"]),
                "name": detail["name"],
                "filename": current.get("filename") or path.name,
                "samples": int(current.get("rows") or 0),
                "checksum": str(current.get("sha256") or ""),
            }
        )
    if not registered:
        raise RegistryError("没有文件登记成功：" + "；".join(skipped))
    first = registered[0]
    url = _geo_url(acc) if acc else str(folder)
    card_id = _create_source_card(
        conn,
        title=f"数据来源：{acc or folder.name}",
        summary=(
            f"已登记 {len(registered)} 个数据集；来源 {source_label}；"
            f"首个文件校验和 {first['checksum'][:16]}…；许可证 {license or '未声明'}"
        ),
        body=(
            f"# 数据来源卡：{acc or folder.name}\n\n"
            f"- 来源：{source_label}\n"
            f"- 入口/目录：{url}\n"
            f"- 许可证：{license or '未声明，使用前请按原始条目核对'}\n"
            f"- 已登记：{', '.join(item['name'] for item in registered)}\n"
            + (f"- 跳过：{'; '.join(skipped)}\n" if skipped else "")
        ),
        source_ref=url,
        source_path=str(folder),
    )
    return {
        "mode": "folder",
        "accession": acc,
        "url": url,
        "datasets": registered,
        "skipped": skipped,
        "source_card_id": card_id,
        "message": f"已登记 {len(registered)} 个数据集并生成来源卡 #{card_id}",
    }


def _figure_sources(conn: sqlite3.Connection, data_dir: Path) -> list[dict[str, Any]]:
    """图件卡表只存规格；导出时按图件卡现渲染 SVG，避免依赖本机绝对路径。"""
    from provenio.api import figures_ops

    rows = conn.execute("SELECT id, title, note FROM figures ORDER BY id DESC LIMIT 40").fetchall()
    out: list[dict[str, Any]] = []
    for row in rows:
        data = b""
        suffix = ".svg"
        try:
            data, _name = figures_ops.render_figure(conn, data_dir, int(row["id"]), fmt="svg")
        except Exception:  # noqa: BLE001 - 图件损坏时站点仍可展示其余内容
            data = b""
        out.append(
            {
                "id": int(row["id"]),
                "title": row["title"] or f"图件 #{row['id']}",
                "caption": row["note"] or "",
                "bytes": data,
                "suffix": suffix,
            }
        )
    return out


def export_teacher_site(
    conn: sqlite3.Connection, data_dir: str | Path, project_id: int | None = None
) -> dict[str, Any]:
    """生成只读老师项目站点（静态 HTML 包，含数据/分析/图件/数字绑定状态，不含原始数据）。"""
    data_path = Path(data_dir)
    pid = int(project_id) if project_id else ensure_project(conn)
    project = conn.execute("SELECT * FROM projects WHERE id=?", (pid,)).fetchone()
    project_name = project["name"] if project is not None else "课题项目"
    site_dir = data_path / "sites" / f"project-{pid}"
    if site_dir.exists():
        shutil.rmtree(site_dir)
    assets_dir = site_dir / "assets" / "figures"
    assets_dir.mkdir(parents=True, exist_ok=True)

    datasets = registry_overview(conn, data_path)["items"]
    runs = [
        dict(row)
        for row in conn.execute("SELECT * FROM analysis_runs ORDER BY id DESC LIMIT 100").fetchall()
    ]
    checks = {int(row["run_id"]): dict(row) for row in conn.execute("SELECT * FROM run_checks")}
    figures = _figure_sources(conn, data_path)
    copy_figs: list[dict[str, Any]] = []
    for index, fig in enumerate(figures, start=1):
        rel = ""
        if fig.get("bytes"):
            target = assets_dir / f"figure_{index:02d}{fig.get('suffix') or '.svg'}"
            target.write_bytes(fig["bytes"])
            rel = f"assets/figures/{target.name}"
        copy_figs.append({k: v for k, v in fig.items() if k != "bytes"} | {"asset": rel})
    claims = {
        row[0]: int(row[1])
        for row in conn.execute("SELECT status, COUNT(*) FROM manuscript_claims GROUP BY status")
    }
    manuscripts = [
        dict(row)
        for row in conn.execute(
            "SELECT id, title, updated_at FROM manuscripts ORDER BY id DESC LIMIT 30"
        )
    ]
    total_claims = sum(claims.values()) or 0

    def esc(value: Any) -> str:
        return html.escape(str(value if value is not None else ""))

    dataset_rows = (
        "".join(
            "<tr>"
            f"<td>{esc(d['name'])}</td><td>{esc(d['batch'] or '—')}</td>"
            f"<td class='num'>{d['samples']}</td><td>{esc(d['checksum'][:16] + '…' if d['checksum'] else '—')}</td>"
            f"<td>{esc(d['storage_location'] or '—')}{' <span class=tag>离线</span>' if d['is_offline'] else ''}</td>"
            f"<td>{esc(d['source'] or '—')}</td><td>{esc(d['license'] or '未声明')}</td>"
            "</tr>"
            for d in datasets
        )
        or "<tr><td colspan='7'>暂无登记数据</td></tr>"
    )
    run_rows = (
        "".join(
            "<tr>"
            f"<td class='num'>#{int(r['id'])}</td><td>{esc(r['recipe_name'] or r['recipe_id'])}</td>"
            f"<td>{esc(r['status'])}</td>"
            f"<td>{esc((checks.get(int(r['id'])) or {}).get('status') or '未核对')}</td>"
            f"<td>{esc(r['created_at'])}</td>"
            "</tr>"
            for r in runs
        )
        or "<tr><td colspan='5'>暂无分析记录</td></tr>"
    )
    fig_cards = (
        "".join(
            "<figure class='fig'>"
            + (
                f"<img src='{esc(f['asset'])}' alt='{esc(f['title'])}'/>"
                if f["asset"]
                else "<div class='placeholder'>图件文件未在本机</div>"
            )
            + f"<figcaption><b>{esc(f['title'])}</b>{(' · ' + esc(f['caption'])) if f['caption'] else ''}</figcaption>"
            "</figure>"
            for f in copy_figs[:24]
        )
        or "<p class='muted'>暂无图件</p>"
    )
    manuscript_rows = (
        "".join(
            f"<li>#{int(m['id'])} {esc(m['title'])}（更新 {esc(m['updated_at'])}）</li>"
            for m in manuscripts
        )
        or "<li class='muted'>暂无稿件记录</li>"
    )
    generated = _now()
    page = f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1"/>
<title>{esc(project_name)} · 项目进展</title>
<style>
:root{{--bg:#e6e8e6;--panel:#f4f5f3;--line:#c3c8c5;--text:#141918;--muted:#5b6662;--accent:#0b6d68}}
*{{box-sizing:border-box}}body{{margin:0;background:var(--bg);color:var(--text);font:13px/1.6 "PingFang SC","Noto Sans CJK SC",system-ui,sans-serif}}
main{{max-width:1080px;margin:0 auto;padding:22px 18px 40px}}header{{border-bottom:2px solid var(--text);padding-bottom:10px;margin-bottom:18px}}
h1{{font-size:22px;margin:0 0 4px}}h2{{font-size:14px;margin:22px 0 8px;padding-top:7px;border-top:1px solid #9ba39f}}
.meta{{color:var(--muted);font-family:ui-monospace,Menlo,monospace;font-size:11px}}
table{{width:100%;border-collapse:collapse;background:var(--panel);border:1px solid var(--line);font-size:12px}}
th,td{{border-bottom:1px solid var(--line);padding:6px 8px;text-align:left;vertical-align:top}}th{{background:#e2e5e2;font-family:ui-monospace,monospace;font-size:10px;letter-spacing:.04em;color:#48524f}}
.num{{font-family:ui-monospace,monospace;text-align:right}}.tag{{background:#d8ecdf;color:#1c6f4b;border:1px solid #8dbca1;border-radius:2px;padding:0 4px;font-size:10px}}
.grid{{display:grid;grid-template-columns:repeat(auto-fill,minmax(240px,1fr));gap:10px}}
.fig{{margin:0;background:var(--panel);border:1px solid var(--line);padding:8px}}.fig img{{display:block;width:100%;height:auto;background:#fff}}
.fig figcaption{{font-size:11px;margin-top:6px;color:var(--muted)}}.placeholder{{padding:24px;text-align:center;background:#e2e5e2;color:var(--muted)}}
.kpis{{display:flex;gap:0;border:1px solid var(--line);background:var(--panel)}}.kpi{{flex:1;padding:9px 12px;border-right:1px solid var(--line)}}.kpi:last-child{{border-right:0}}
.kpi b{{display:block;font-family:ui-monospace,monospace;font-size:22px}}.kpi span{{font-size:11px;color:var(--muted)}}
.muted{{color:var(--muted)}}footer{{margin-top:26px;border-top:1px solid var(--line);padding-top:8px;color:var(--muted);font-size:11px}}
</style></head><body><main>
<header><h1>{esc(project_name)} · 项目进展</h1>
<div class="meta">只读页面 · 生成于 {esc(generated)} · 不含原始数据与受控稿件正文</div></header>
<section class="kpis">
<div class="kpi"><b>{len(datasets)}</b><span>登记数据集</span></div>
<div class="kpi"><b>{len(runs)}</b><span>分析运行</span></div>
<div class="kpi"><b>{len(copy_figs)}</b><span>图件</span></div>
<div class="kpi"><b>{total_claims}</b><span>稿件数字（已确认 {claims.get("confirmed", 0)} / 过期 {claims.get("stale", 0)}）</span></div>
</section>
<h2>数据登记簿</h2><table><thead><tr><th>数据集</th><th>批次</th><th>样本数</th><th>校验和</th><th>存放</th><th>来源</th><th>许可证</th></tr></thead><tbody>{dataset_rows}</tbody></table>
<h2>分析运行与核对</h2><table><thead><tr><th>运行</th><th>模块</th><th>状态</th><th>crosscheck</th><th>时间</th></tr></thead><tbody>{run_rows}</tbody></table>
<h2>图件</h2><div class="grid">{fig_cards}</div>
<h2>稿件数字绑定状态</h2>
<p class="muted">已确认 {claims.get("confirmed", 0)} · 可能过期 {claims.get("stale", 0)} · 未绑定 {claims.get("unbound", 0)}（仅统计数量，不展示稿件正文）</p>
<ul>{manuscript_rows}</ul>
<footer>Provenio Studio · 静态导出 · 交给老师/合作者查阅；原始数据与分析脚本未包含在此页面。</footer>
</main></body></html>
"""
    (site_dir / "index.html").write_text(page, encoding="utf-8")
    zip_path = data_path / "sites" / f"project-{pid}.zip"
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for file in sorted(site_dir.rglob("*")):
            if file.is_file():
                zf.write(file, file.relative_to(site_dir).as_posix())
    return {
        "project_id": pid,
        "project_name": project_name,
        "site_url": f"/api/registry/teacher-site/{pid}/index.html",
        "zip_url": f"/api/registry/teacher-site/{pid}.zip",
        "figure_count": len(copy_figs),
        "dataset_count": len(datasets),
        "run_count": len(runs),
        "generated_at": generated,
    }


def teacher_site_file(data_dir: str | Path, project_id: int, rel_path: str) -> Path:
    base = (Path(data_dir) / "sites" / f"project-{project_id}").resolve()
    target = (base / rel_path).resolve()
    if not str(target).startswith(str(base) + "/") or not target.is_file():
        raise RegistryError("静态站点文件不存在")
    if rel_path.endswith(".zip"):
        raise RegistryError("请使用 zip 下载接口")
    return target
