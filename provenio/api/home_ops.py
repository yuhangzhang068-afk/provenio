"""科研之家：拖入即索引、搜索、结果架与静默体检。原文件只读，索引存本机数据库。"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import re
import threading
import zipfile
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote

from provenio.adapters import omicsflow_modalities
from provenio.api import embeddings, knowledge_ops, profile_ops, qa_ops, rerank
from provenio.api.modality_run import _fingerprint_dir, output_hashes
from provenio.api.researchhub_ops import _stem_key
from provenio.registry import runs as runs_repo
from provenio.registry.migrations import connect

FTYPES = {
    "table": (".xlsx", ".csv", ".tsv"),
    "image": (".png", ".jpg", ".jpeg", ".tif", ".tiff", ".svg", ".gif"),
    "pdf": (".pdf",),
    "word": (".docx",),
}
MAX_FILES_PER_ADD = 2000
MAX_PACK_BYTES = 500 * 1024 * 1024
GENERIC_FOLDERS = {"desktop", "downloads", "documents", "桌面", "下载"}
PRESETS = {
    "microbiome_16s": "16S 扩增子",
    "bulk_rnaseq": "bulk RNA-seq",
    "metabolomics": "靶向代谢组",
}
_index_lock = threading.Lock()


class HomeError(ValueError):
    """面向使用者的错误。"""


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def file_type(path: Path) -> str:
    suffix = path.suffix.lower()
    return next((kind for kind, exts in FTYPES.items() if suffix in exts), "")


def guess_project(path: Path) -> str:
    """用所在文件夹名当课题名；通用目录不猜，留给使用者改。"""
    parent = path.parent
    if parent == Path.home() or parent.name.lower() in GENERIC_FOLDERS:
        return ""
    return parent.name


def _walk(paths: list[str], skip_dirs: frozenset[str]) -> tuple[list[Path], int]:
    found: list[Path] = []
    skipped = 0
    for raw in paths:
        root = Path(raw).expanduser()
        if not root.exists():
            raise HomeError(f"找不到：{raw}")
        if root.is_file():
            candidates = [root]
        else:
            candidates = []
            for folder, dirs, files in os.walk(root, followlinks=False):
                dirs[:] = sorted(
                    d for d in dirs if not d.startswith(".") and d not in skip_dirs
                )
                candidates += [Path(folder) / f for f in sorted(files) if not f.startswith(".")]
        for item in candidates:
            if item.is_symlink() or not file_type(item):
                skipped += 1
            else:
                found.append(item.resolve())
    if len(found) > MAX_FILES_PER_ADD:
        raise HomeError(
            f"一次最多放入 {MAX_FILES_PER_ADD} 个文件（这次 {len(found)} 个），请分批"
        )
    return found, skipped


def add_paths(conn, paths: list[str], values: dict | None = None) -> dict[str, Any]:
    rules = (values or {}).get("scanning", {})
    names = rules.get("project_names", {})
    files, skipped = _walk(paths, frozenset(rules.get("skip_dirs", [])))
    rows = []
    for path in files:
        stat = path.stat()
        rows.append(
            (str(path), path.name, file_type(path),
             names.get(path.parent.name) or guess_project(path),
             stat.st_size, stat.st_mtime_ns, _now())
        )  # fmt: skip
    added = 0
    with conn:
        # 先拿写锁再取批次号，两次同时放入不会撞号
        conn.execute("BEGIN IMMEDIATE")
        batch = conn.execute("SELECT COALESCE(MAX(batch), 0) + 1 FROM home_items").fetchone()[0]
        for row in rows:
            added += conn.execute(
                "INSERT OR IGNORE INTO home_items (batch, path, name, ftype, project, "
                "size_bytes, mtime_ns, added_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (batch, *row),
            ).rowcount
    return {
        "batch": batch,
        "added": added,
        "already": len(files) - added,
        "unsupported": skipped,
    }


def _drop_entries(conn, item_id: int) -> None:
    conn.execute(
        "DELETE FROM knowledge_entries WHERE kind='home' AND tags=?", (f"home:{item_id}",)
    )


def remove_item(conn, item_id: int) -> bool:
    """只从索引里拿掉，原文件不动。"""
    _drop_entries(conn, item_id)
    removed = conn.execute("DELETE FROM home_items WHERE id=?", (item_id,)).rowcount
    conn.commit()
    return bool(removed)


def undo_batch(conn, batch: int) -> int:
    ids = [r[0] for r in conn.execute("SELECT id FROM home_items WHERE batch=?", (batch,))]
    for item_id in ids:
        remove_item(conn, item_id)
    return len(ids)


def update_item(conn, item_id: int, *, project: str | None, ftype: str | None) -> None:
    if ftype is not None and ftype not in FTYPES:
        raise HomeError(f"类型只能是：{', '.join(FTYPES)}")
    changed = conn.execute(
        "UPDATE home_items SET project=COALESCE(?, project), ftype=COALESCE(?, ftype) WHERE id=?",
        (project, ftype, item_id),
    ).rowcount
    conn.commit()
    if not changed:
        raise HomeError(f"没有这条记录：{item_id}")


def list_items(conn) -> dict[str, Any]:
    rows = [dict(r) for r in conn.execute("SELECT * FROM home_items ORDER BY id DESC")]
    return {
        "items": rows,
        "queued": sum(r["state"] == "queued" for r in rows),
        "last_batch": max((r["batch"] for r in rows), default=0),
    }


def _table_headers(path: Path) -> str:
    """只取表名与列头，不索引数据行。"""
    if path.suffix.lower() == ".xlsx":
        from openpyxl import load_workbook

        book = load_workbook(path, read_only=True, data_only=True)
        try:
            lines = []
            for sheet in book.worksheets:
                first = next(sheet.iter_rows(max_row=1, values_only=True), ())
                lines.append(f"{sheet.title}: {' | '.join(str(c) for c in first if c is not None)}")
            return "\n".join(lines)
        finally:
            book.close()
    delimiter = "," if path.suffix.lower() == ".csv" else "\t"
    with path.open("r", encoding="utf-8-sig", errors="replace", newline="") as handle:
        return " | ".join(next(csv.reader(handle, delimiter=delimiter), []))


def _passages(path: Path, ftype: str) -> list[tuple[str, str]]:
    """返回 [(位置, 正文)]；图片只有文件名可搜。"""
    if ftype == "pdf":
        pages = knowledge_ops.extract_pdf_pages(path, max_pages=300)
        blocks = [(f"第{no}页", text) for no, text in enumerate(pages, start=1)]
    elif ftype == "word":
        blocks = [("正文", knowledge_ops._extract_docx(path))]
    elif ftype == "table":
        header = _table_headers(path)
        # 列名常带下划线，另附空格写法便于按词查到
        blocks = [("表头", header + ("\n" + header.replace("_", " ") if "_" in header else ""))]
    else:
        blocks = [("文件名", path.stem)]
    out: list[tuple[str, str]] = []
    for location, text in blocks:
        for start in range(0, len(text), 1800):
            piece = text[start : start + 1800].strip()
            if piece:
                out.append((location, piece))
    return out


def _prepare(path: Path, ftype: str, item_id: int) -> tuple[list[dict[str, Any]], list[bytes]]:
    """抽取正文并算向量。耗时数秒，期间不得持有写事务。"""
    entries = [
        {
            "kind": "home",
            "title": f"{path.name} · {location}",
            "body": body,
            "tags": f"home:{item_id}",
            "source_path": str(path),
            "location": location,
        }
        for location, body in _passages(path, ftype)
    ]
    if not entries:
        raise HomeError("没有抽取到文字（扫描件？）")
    try:
        vectors = knowledge_ops.encode_entries(entries)
    except embeddings.EmbeddingUnavailable:  # 没装语义模型：正文照样入库，按词查
        vectors = [None] * len(entries)
    return entries, vectors


def index_item(conn, item_id: int) -> None:
    row = conn.execute("SELECT * FROM home_items WHERE id=?", (item_id,)).fetchone()
    if row is None:
        return
    path = Path(row["path"])
    error = ""
    try:
        stat = path.stat()
        entries, vectors = _prepare(path, row["ftype"], item_id)
    except Exception as exc:  # 单个坏文件不能拖垮整批；原因留给界面显示
        error = str(exc)[:300]
    # 数据库错误不在上面兜住：回滚后抛出，条目保持“整理中”，下次重试
    with conn:
        conn.execute("BEGIN IMMEDIATE")
        same = conn.execute(
            "SELECT 1 FROM home_items WHERE id=? AND path=?", (item_id, row["path"])
        ).fetchone()
        if same is None:  # 编码期间被移出，编号也可能已给了别的文件
            return
        if error:
            conn.execute(
                "UPDATE home_items SET state='failed', error=? WHERE id=?", (error, item_id)
            )
            return
        _drop_entries(conn, item_id)
        knowledge_ops.insert_entries(conn, entries, vectors)
        conn.execute(
            "UPDATE home_items SET state='indexed', error='', size_bytes=?, mtime_ns=? WHERE id=?",
            (stat.st_size, stat.st_mtime_ns, item_id),
        )


def index_pending(db_path: str) -> None:
    """逐个建索引；同一时间只跑一个。后来者排队，返回时队列已清空。"""
    with _index_lock:
        conn = connect(db_path)
        try:
            while row := conn.execute(
                "SELECT id FROM home_items WHERE state='queued' ORDER BY id LIMIT 1"
            ).fetchone():
                index_item(conn, row[0])
        finally:
            conn.close()


def requeue(conn, item_id: int) -> None:
    conn.execute("UPDATE home_items SET state='queued', error='' WHERE id=?", (item_id,))
    conn.commit()


def _version_groups(items: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    """同一目录里去掉版本号、日期后同名同后缀的文件视为同一份的各版本。"""
    groups: dict[tuple[str, str, str], list[dict[str, Any]]] = {}
    for item in items:
        path = Path(item["path"])
        key = (str(path.parent), _stem_key(path.name), path.suffix.lower())
        groups.setdefault(key, []).append(item)
    out: dict[str, list[dict[str, Any]]] = {}
    for members in groups.values():
        members.sort(key=lambda i: i["mtime_ns"], reverse=True)
        for member in members:
            out[member["path"]] = members
    return out


# 中文领域词 → 英文常见写法（文件名、课题名多为英文）。小而通用，只做检索层扩展。
_DOMAIN_SYNONYMS: dict[str, tuple[str, ...]] = {
    "代谢组": ("metabolom", "metabolite", "lcms", "gcms"),
    "代谢物": ("metabolite", "metabolom"),
    "转录组": ("transcriptom", "rnaseq", "rna-seq", "rna_seq", "rna seq", "expression"),
    "基因表达": ("expression", "rnaseq", "rna-seq", "rna_seq"),
    "蛋白组": ("proteom", "protein"),
    "蛋白质组": ("proteom", "protein"),
    "基因组": ("genom", "wgs"),
    "宏基因组": ("metagenom", "shotgun"),
    "菌群": ("16s", "microbiom", "microbiota", "microbial"),
    "微生物": ("microb", "16s"),
    "生长记录": ("growth",),
    "生长": ("growth",),
    "体重": ("weight", "bodyweight"),
    "差异分析": ("differential", "deseq", "diff"),
    "差异": ("differential", "diff"),
    "样本": ("sample",),
    "分组": ("group",),
    "元数据": ("metadata", "meta"),
    "实验记录": ("notebook", "log", "record"),
    "记录": ("record", "log"),
    "方案": ("protocol", "plan"),
    "论文": ("paper", "manuscript"),
    "手稿": ("manuscript", "draft"),
    "报告": ("report",),
    "结果": ("result",),
    "原始数据": ("raw",),
    "补充材料": ("supplement",),
    "质谱": ("massspec", "lcms", "ms"),
    "测序": ("seq", "sequenc"),
    "小鼠": ("mouse", "mice"),
    "大鼠": ("rat",),
    "细胞": ("cell",),
    "肠道": ("gut", "intestin"),
    "肿瘤": ("tumor", "tumour", "cancer"),
    "血清": ("serum",),
    "土壤": ("soil",),
    "植物": ("plant",),
    "课题": ("project",),
}
_FILLER = re.compile(
    r"(的|资料|文件|数据|相关|有关|关于|那份|这份|一份|我的|帮我|找|查"
    r"|有没有|在哪|哪里|吗|呢|[？?，,。])"
)
_SHORT_WORD = 4  # 不超过此长度的英文写法只按整词匹配，避免命中无关词的中间


def _word_hit(word: str, haystack: str, synonym: bool) -> bool:
    """同义词英文写法：短词按整词匹配（容许复数、数字后缀），长词干按词首前缀匹配。"""
    if not synonym or not word.isascii() or not word.isalnum():
        return word in haystack
    edge = r"(?<![a-z0-9])" + re.escape(word)
    if len(word) <= _SHORT_WORD:
        return re.search(edge + r"(?:s|es)?\d*(?![a-z0-9])", haystack) is not None
    return re.search(edge, haystack) is not None


def _concepts(question: str) -> list[tuple[str, ...]]:
    """把查询拆成"概念"：每个概念是一组任一命中即可的写法；全部概念都命中才算匹配。"""
    concepts: list[tuple[str, ...]] = []
    for term in question.lower().split():
        if not re.search(r"[一-鿿]", term):
            concepts.append((term,))
            continue
        keys = sorted((k for k in _DOMAIN_SYNONYMS if k in term), key=len, reverse=True)
        rest = term
        found: list[str] = []
        for key in keys:  # 长词优先，避免"生长记录"又被"记录"重复计入
            if key in rest:
                found.append(key)
                rest = rest.replace(key, " ")
        for key in found:
            concepts.append((key, *_DOMAIN_SYNONYMS[key]))
        leftover = _FILLER.sub(" ", rest).split()
        concepts.extend((word,) for word in leftover if len(word) > 1 or word.isascii())
    return concepts


def _all_hit(concepts: list[tuple[str, ...]], haystack: str) -> bool:
    return bool(concepts) and all(
        any(_word_hit(w, haystack, len(c) > 1 and i > 0) for i, w in enumerate(c)) for c in concepts
    )


def _word_hits(conn, concepts: list[tuple[str, ...]]) -> list[dict[str, Any]]:
    """没有语义模型时的退路：正文里每个概念都出现才算命中。"""
    rows = conn.execute(
        "SELECT source_path, location, body FROM knowledge_entries WHERE kind='home'"
    )
    return [
        {"source_path": r["source_path"], "location": r["location"], "snippet": r["body"][:160]}
        for r in rows
        if _all_hit(concepts, r["body"].lower())
    ]


def search(conn, question: str, values: dict | None = None) -> dict[str, Any]:
    """文件名/课题匹配在前，正文语义匹配在后；只返回位置与原文片段，不归纳作答。"""
    q = question.strip()
    if not q:
        raise HomeError("先输入要找什么")
    items = {r["path"]: dict(r) for r in conn.execute("SELECT * FROM home_items")}
    concepts = _concepts(q)
    results: list[dict[str, Any]] = []
    seen: set[str] = set()
    for path, item in items.items():
        haystack = f"{item['name']} {item['project']}".lower()
        if _all_hit(concepts, haystack):
            results.append({"item": item, "location": "文件名", "snippet": ""})
            seen.add(path)
    # 表头里逐个概念都对得上是词面证据，不受重排分数限制（模型对中文问英文列名打分偏低）
    for row in conn.execute(
        "SELECT source_path, body FROM knowledge_entries WHERE kind='home' AND location='表头'"
    ):
        path = row["source_path"]
        if path in items and path not in seen and _all_hit(concepts, row["body"].lower()):
            results.append({"item": items[path], "location": "表头", "snippet": row["body"][:160]})
            seen.add(path)
    answering = (values or {}).get("answering", {})
    hits = rerank.search(conn, q, "home", answering.get("min_relevance", rerank.MIN_SCORE))
    reranked = hits is not None
    if hits is None:
        try:
            hits = qa_ops.retrieve(conn, q, k=12, kind="home")
        except embeddings.EmbeddingUnavailable:
            hits = _word_hits(conn, concepts)
    for hit in hits:
        path = hit["source_path"]
        if path in items and path not in seen:
            results.append(
                {"item": items[path], "location": hit["location"], "snippet": hit["snippet"]}
            )
            seen.add(path)
    groups = _version_groups(list(items.values()))
    # 文件名命中按新旧排（新版在前）；正文命中保持相关度顺序
    results.sort(
        key=lambda r: (False, -r["item"]["mtime_ns"]) if r["location"] == "文件名" else (True, 0)
    )
    for result in results:
        members = groups[result["item"]["path"]]
        result["versions"] = len(members)
        result["latest"] = members[0]["path"] == result["item"]["path"]
    limit = answering.get("max_results", 12)
    return {"query": q, "results": results[:limit], "reranked": reranked}


def _input_of(run: dict[str, Any]) -> Path:
    return Path(str((run.get("params") or {}).get("input_path") or ""))


def _stale(run: dict[str, Any]) -> str:
    source = _input_of(run)
    if not source.exists():
        return "来源不见了"
    if _fingerprint_dir(source) != run.get("input_sha256"):
        return "来源改过了"
    recorded = (run.get("params") or {}).get("outputs")
    package = _package_of(run)
    if recorded and (package is None or _changed(package, recorded)):
        return "结果文件改过了"
    return ""


def _changed(package: Path, recorded: dict[str, str]) -> list[str]:
    """登记过的结果文件里，现在缺失或内容不同的。新增文件不算。"""
    now = output_hashes(package)
    return sorted(name for name, digest in recorded.items() if now.get(name) != digest)


def _inputs(run: dict[str, Any]) -> list[dict[str, Any]]:
    """来源文件清单：名称、大小、最后修改时间。"""
    source = _input_of(run)
    paths = [source] if source.is_file() else sorted(source.glob("*")) if source.is_dir() else []
    return [
        {
            "name": p.name,
            "size_bytes": p.stat().st_size,
            "modified": datetime.fromtimestamp(p.stat().st_mtime)
            .astimezone()
            .isoformat(timespec="seconds"),
        }
        for p in paths[:50]
        if p.is_file() and not p.name.startswith(".")
    ]


def _package_of(run: dict[str, Any]) -> Path | None:
    """交付目录；没记下来就是没有（空串不能当成当前目录）。"""
    raw = str((run.get("params") or {}).get("package_dir") or "")
    return Path(raw) if raw and Path(raw).is_dir() else None


def _tables(run: dict[str, Any]) -> list[dict[str, str]]:
    """交付目录顶层与 tables/ 下的结果表。"""
    package = _package_of(run)
    if package is None:
        return []
    patterns = ("*.tsv", "*.csv", "tables/*.[tc]sv")
    found = sorted(path for pattern in patterns for path in package.glob(pattern))
    base = f"/api/omicsflow/runs/{run['id']}/package/"
    return [
        {"name": path.name, "url": base + quote(path.relative_to(package).as_posix())}
        for path in found[:20]
    ]


def _paragraph(run: dict[str, Any], values: dict | None = None) -> str:
    """可粘贴的方法与结果段落：只写可核对的事实，不下结论。"""
    params = run.get("params") or {}
    label = PRESETS.get(str(params.get("modality")), str(params.get("modality")))
    text = f"方法：使用 OmicsFlow 对{label}数据进行分析"
    try:
        profile = omicsflow_modalities.profile_input(_input_of(run))
    except (omicsflow_modalities.ModalityError, OSError):
        profile = {}
    table, obs = profile.get("table"), profile.get("observations")
    if table and obs:
        groups = "、".join(f"{g['name']}（n={g['count']}）" for g in obs["groups"])
        text += (
            f"；输入为 {table['features']} 个特征、{table['samples']} 个样本，"
            f"按 {obs['group_column']} 分组：{groups}"
        )
    figures, tables = len(run.get("figures") or []), len(_tables(run))
    text += f"。\n结果：生成图件 {figures} 张、结果表 {tables} 个，数值见结果表。"
    args = [str(a) for a in params.get("extra_args") or []]
    if "--alpha" in args[:-1]:
        text += f"\n显著性阈值 α = {args[args.index('--alpha') + 1]}。"
    wording = (values or {}).get("wording", {})
    if wording.get("note_unverified", True):
        text += "\n以上为程序记录的运行事实，结论尚未核实。"
    if wording.get("closing_sentence"):
        text += "\n" + wording["closing_sentence"]
    return text


def _checked_paragraph(run: dict[str, Any], values: dict) -> tuple[str, str]:
    """返回 (段落, 违规说明)；违规时不给段落。"""
    text = _paragraph(run, values)
    try:
        profile_ops.check_wording(values, text)
    except profile_ops.ProfileError as exc:
        return "", str(exc)
    return text, ""


def _defaults(_project: str) -> dict:
    return profile_ops.Profile().model_dump()


def _values_of(run: dict[str, Any], values_for: Callable[[str], dict]) -> dict:
    """结果按它自己的课题（输入文件夹名）取偏好。"""
    source = _input_of(run)
    return values_for(source.name if source.is_dir() else source.parent.name)


def results(conn, values_for: Callable[[str], dict] = _defaults) -> dict[str, Any]:
    out = []
    for summary in runs_repo.list_runs(conn, limit=100):
        if not str(summary["recipe_id"]).startswith("omicsflow_"):
            continue
        run = runs_repo.get_run(conn, int(summary["id"]))
        ok = run["status"] == "ok"
        paragraph, blocked = (
            _checked_paragraph(run, _values_of(run, values_for)) if ok else ("", "")
        )
        out.append(
            {
                "id": int(run["id"]),
                "name": run["recipe_name"],
                "status": run["status"],
                "error": run.get("error") or "",
                "created_at": run["created_at"],
                "source": str(_input_of(run)),
                "input_sha256": run["input_sha256"],
                "params": {k: v for k, v in (run.get("params") or {}).items() if k != "outputs"},
                "inputs": _inputs(run),
                "outputs_recorded": len((run.get("params") or {}).get("outputs") or {}),
                "figures": [f.get("url") for f in run.get("figures") or [] if f.get("url")],
                "tables": _tables(run) if ok else [],
                "paragraph": paragraph,
                "blocked": blocked,
                "stale": _stale(run) if ok else "",
            }
        )
    return {"items": out}


def _digest(values: dict) -> str:
    text = json.dumps(values, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _zip(entries: list[tuple[str, bytes]], meta: dict[str, Any]) -> bytes:
    """写入 zip 并附带哈希清单。"""
    buffer = io.BytesIO()
    hashes: dict[str, str] = {}
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in entries:
            hashes[name] = hashlib.sha256(data).hexdigest()
            archive.writestr(name, data)
        manifest = {"created_at": _now(), **meta, "files": hashes}
        archive.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
    return buffer.getvalue()


def export_results(
    conn, run_ids: list[int], values_for: Callable[[str], dict] = _defaults
) -> bytes:
    """勾选的结果打成一包：各自的交付目录、段落与来源。"""
    entries: list[tuple[str, bytes]] = []
    sources: list[dict[str, Any]] = []
    for run_id in run_ids:
        run = runs_repo.get_run(conn, run_id)
        package = _package_of(run or {})
        if run is None or run["status"] != "ok" or package is None:
            raise HomeError(f"结果 #{run_id} 没有可导出的交付包")
        values = _values_of(run, values_for)
        profile_ops.require_exportable(values, [_input_of(run), package])
        paragraph, blocked = _checked_paragraph(run, values)
        if blocked:
            raise profile_ops.ProfileError(blocked)
        entries += [
            (f"result_{run_id}/{path.relative_to(package).as_posix()}", path.read_bytes())
            for path in sorted(package.rglob("*"))
            if path.is_file() and not path.is_symlink()
        ]
        entries.append((f"result_{run_id}/方法与结果段落.txt", paragraph.encode("utf-8")))
        sources.append(
            {
                "run": run_id,
                "source": str(_input_of(run)),
                "input_sha256": run["input_sha256"],
                "params": run.get("params"),
                "profile_hash": _digest(values),
            }
        )
    if not entries:
        raise HomeError("先勾选要导出的结果")
    return _zip(entries, {"results": sources})


def export_project(conn, project: str, values: dict | None = None) -> bytes:
    """按课题打交接包：复制原文件（原处不动），同名加序号。"""
    rows = conn.execute(
        "SELECT path, name FROM home_items WHERE project=? ORDER BY path", (project,)
    ).fetchall()
    values = values or profile_ops.Profile().model_dump()
    profile_ops.require_exportable(values, [row["path"] for row in rows])
    entries: list[tuple[str, bytes]] = []
    origins: dict[str, str] = {}
    total = 0
    for row in rows:
        path = Path(row["path"])
        if not path.is_file():
            continue
        total += path.stat().st_size
        if total > MAX_PACK_BYTES:
            raise HomeError("这个课题超过 500 MB，请分批移出大文件后再打包")
        name = row["name"]
        if name in origins:
            name = f"{len(origins)}_{name}"
        origins[name] = str(path)
        entries.append((name, path.read_bytes()))
    if not entries:
        raise HomeError("这个课题里没有可打包的文件")
    meta = {"project": project, "origins": origins, "profile_hash": _digest(values)}
    return _zip(entries, meta)


def health(conn) -> dict[str, Any]:
    """静默体检：只报“有几处值得看”，不打扰。"""
    notes: list[dict[str, str]] = []
    for row in conn.execute("SELECT * FROM home_items"):
        path = Path(row["path"])
        if not path.is_file():
            notes.append({"what": row["name"], "why": "原文件被移动或删除"})
        elif path.stat().st_mtime_ns != row["mtime_ns"]:
            notes.append({"what": row["name"], "why": "放入后改过，索引是旧的"})
        elif row["state"] == "failed":
            notes.append({"what": row["name"], "why": row["error"]})
    for run in results(conn)["items"]:
        if run["stale"]:
            notes.append({"what": f"{run['name']} #{run['id']}", "why": run["stale"]})
    return {"count": len(notes), "notes": notes}
