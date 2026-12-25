"""PF1 数字溯源的操作编排：抽取 → 候选 → 人工确认 → 过期检测 → crosscheck 一致性。

本模块在接口层（provenio.api）里，允许同时调用 registry（档案库）与 adapters
（稿件读取、crosscheck 命令）。
"""

from __future__ import annotations

import hashlib
import time
from pathlib import Path
from typing import Any

from provenio.adapters import binding, crosscheck
from provenio.registry import numbers as repo

SCRIPT_SUFFIXES = {".r", ".py", ".sh", ".bash", ".zsh", ".rmd", ".qmd", ".ipynb"}
DATA_SUFFIXES = {".csv", ".tsv", ".xlsx", ".xlsm", ".sav", ".dta", ".parquet", ".txt"}
INPUT_DIR_NAMES = {"data", "raw", "input", "inputs", "数据", "原始数据", "输入数据"}
MAX_SUGGESTIONS = 30


def _is_script(path: Path) -> bool:
    return path.is_file() and path.suffix.lower() in SCRIPT_SUFFIXES


def _is_input(path: Path) -> bool:
    return path.is_file() and path.suffix.lower() in DATA_SUFFIXES


def suggest_provenance(tables_dir: str, table_path: str) -> dict[str, list[str]]:
    """给候选来源表建议同目录（及同级 data/raw 目录）的脚本与输入数据，只列文件名。"""
    root = Path(tables_dir)
    table = root / table_path
    directory = table.parent
    scripts: list[str] = []
    inputs: list[str] = []
    if directory.is_dir():
        for child in sorted(directory.iterdir()):
            if _is_script(child):
                scripts.append(child.relative_to(root).as_posix())
            elif _is_input(child) and child.resolve() != table.resolve():
                inputs.append(child.relative_to(root).as_posix())
    parent = directory.parent
    if parent != root and parent.is_dir():
        for child in sorted(parent.iterdir()):
            if _is_script(child) and child.relative_to(root).as_posix() not in scripts:
                scripts.append(child.relative_to(root).as_posix())
        for sibling in sorted(parent.iterdir()):
            if sibling.is_dir() and sibling.name.lower() in INPUT_DIR_NAMES:
                for child in sorted(sibling.iterdir()):
                    if _is_input(child):
                        inputs.append(child.relative_to(root).as_posix())
    return {"scripts": scripts[:MAX_SUGGESTIONS], "inputs": inputs[:MAX_SUGGESTIONS]}


def table_context(tables_dir: str, claims: list[dict[str, Any]]) -> dict[str, Any]:
    """给稿件里出现过的结果表准备脚本与输入数据候选。"""
    tables: set[str] = set()
    for claim in claims:
        for candidate in claim.get("candidates", []):
            tables.add(candidate["table_path"])
    return {table: suggest_provenance(tables_dir, table) for table in sorted(tables)}


def register_manuscript(
    conn, path: str, tables_dir: str, title: str | None = None
) -> dict[str, Any]:
    """读稿件与结果表 → 抽主张 → 匹配候选 → 写入档案库。"""
    manuscript = Path(path).expanduser().resolve()
    if not manuscript.is_file():
        raise ValueError(f"稿件文件不存在：{path}")
    root = Path(tables_dir).expanduser().resolve()
    if not root.is_dir():
        raise ValueError(f"结果表目录不存在：{tables_dir}")
    fmt, text = binding.read_manuscript(manuscript)
    claims = binding.extract_claims(text)
    cells = binding.load_tables(root)
    matches = binding.match_claims(claims, cells)
    payload: list[dict[str, Any]] = []
    for match in matches:
        claim = match.claim
        candidates = [
            {
                "table_path": cell.rel_path,
                "sheet": cell.sheet,
                "cell": cell.cell,
                "value_text": cell.value,
                "value_number": cell.number,
            }
            for cell in match.candidates
        ]
        payload.append(
            {
                "value_text": claim.value,
                "number": claim.number,
                "unit": claim.unit,
                "kind": claim.kind,
                "context": claim.context,
                "line": claim.line,
                "char_start": claim.start,
                "char_end": claim.end,
                "match_status": match.status,
                "candidate_total": match.candidate_total or len(candidates),
                "candidates": candidates,
            }
        )
    manuscript_id = repo.save_manuscript(
        conn,
        title=title or manuscript.stem,
        path=str(manuscript),
        fmt=fmt,
        sha256=hashlib.sha256(manuscript.read_bytes()).hexdigest(),
        tables_dir=str(root),
        claims=payload,
    )
    detail = manuscript_detail(conn, manuscript_id)
    assert detail is not None
    return detail


def _manuscript_lines(path: str) -> list[str]:
    """读回稿件正文并按行去 Markdown 行首标记，供左栏按段渲染一次。"""
    if not path:
        return []
    try:
        _fmt, text = binding.read_manuscript(path)
    except (OSError, ValueError):
        return []
    return [binding.strip_markdown_markers(line) for line in text.splitlines()]


def manuscript_detail(conn, manuscript_id: int) -> dict[str, Any] | None:
    manuscript = repo.get_manuscript(conn, manuscript_id)
    if manuscript is None:
        return None
    claims = repo.manuscript_claims(conn, manuscript_id)
    lines = _manuscript_lines(str(manuscript.get("path") or ""))
    for claim in claims:
        index = int(claim.get("line") or 0) - 1
        claim["line_text"] = lines[index] if 0 <= index < len(lines) else ""
    manuscript["claims"] = claims
    manuscript["table_context"] = table_context(manuscript["tables_dir"], claims)
    return manuscript


def confirm_claim(
    conn,
    claim_id: int,
    *,
    table_path: str,
    sheet: str | None,
    cell: str,
    script_path: str | None,
    input_paths: list[str] | None,
) -> dict[str, Any]:
    return repo.confirm_claim(
        conn,
        claim_id,
        table_path=table_path,
        sheet=sheet,
        cell=cell,
        script_path=script_path,
        input_paths=input_paths or [],
    )


def run_crosscheck(
    conn,
    manuscript_id: int,
    *,
    work_dir: str | Path,
    crosscheck_root: str | Path | None = None,
    python: str | None = None,
) -> dict[str, Any]:
    """对稿件里已确认绑定的数字调用 agent-crosscheck，判定写回档案库。"""
    manuscript = repo.get_manuscript(conn, manuscript_id)
    if manuscript is None:
        raise ValueError(f"稿件 {manuscript_id} 不存在")
    path = Path(manuscript["path"])
    if not path.is_file():
        raise ValueError(f"稿件文件已不存在：{manuscript['path']}")
    _, text = binding.read_manuscript(path)
    claims = repo.manuscript_claims(conn, manuscript_id)
    bound = []
    for claim in claims:
        if claim["status"] not in ("confirmed", "stale"):
            continue
        if not (claim["source_path"] and claim["source_cell"]):
            continue
        bound.append(
            {
                "claim_id": claim["id"],
                "number": claim["number"],
                "tolerance": binding.value_tolerance(claim["value_text"]),
                "line": claim["line"],
                "text": claim["context"],
                "value_text": claim["value_text"],
                "table_path": claim["source_path"],
                "sheet": claim["source_sheet"],
                "cell": claim["source_cell"],
                "unit": claim.get("unit") or "",
            }
        )
    if not bound:
        raise ValueError("没有已确认绑定的数字，先确认绑定再核对")
    base = Path(work_dir)
    base.mkdir(parents=True, exist_ok=True)
    work = base / f"manuscript_{manuscript_id}_{int(time.time() * 1000)}"
    result = crosscheck.verify_bindings(
        text,
        bound,
        manuscript["tables_dir"],
        work,
        crosscheck_root=crosscheck_root,
        python=python,
    )
    results = []
    for item in result["results"]:
        if item["claim_id"] is None:
            continue
        verdict = item["verdict"]
        if verdict == "REFUTED":
            detail = (
                f"稿件写 {item['expected']}，来源单元格实际 {item['actual']}（{item['detail']}）"
            )
        else:
            detail = item["detail"] or verdict
        repo.set_crosscheck(conn, int(item["claim_id"]), verdict=verdict, detail=detail)
        results.append({**item, "text": detail})
    return {
        "manuscript_id": manuscript_id,
        "checked": len(results),
        "summary": result["summary"],
        "pack_sha256": result["pack_sha256"],
        "results": results,
    }


def pending(conn) -> dict[str, Any]:
    """待处理清单：先刷新过期状态，再列出未确认 / 过期 / 不一致的数字。"""
    repo.refresh_staleness(conn)
    return repo.pending_numbers(conn)
