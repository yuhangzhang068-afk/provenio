"""agent-crosscheck 适配器（PF1 一致性监视）。

把"已确认绑定的稿件数字"做成一个 crosscheck pack（report.md + data/*.csv + claims.json），
调用外部命令 `python3 -m crosscheck verify <pack> --out <json>`，解析判定。

已核对的 crosscheck 命令行与输出（../agent-crosscheck，v0.2.0，2026-12-15 实测）：
- verify 退出码：0 全部通过，1 有 REFUTED / INVALID，2 只有 UNVERIFIABLE，3 pack 级错误；
- 输出 JSON：{"schema", "pack_sha256", "summary": {"total","verified","refuted",
  "unverifiable","invalid","invalidated","observed"}, "results": [{"id","kind",
  "verdict","evidence":{"expected","actual","tol"},"detail"}], "receipt": {...}}。

本模块不改原表：pack 里的表是规范化副本（首列 __row__ 行号，列名为 Excel 列字母）。
"""

from __future__ import annotations

import csv
import hashlib
import json
import os
import re
import subprocess
import sys
import unicodedata
from pathlib import Path
from typing import Any

from provenio.adapters.binding import col_letter

CELL_RE = re.compile(r"^([A-Z]+)(\d+)$")
VALID_VERDICTS = {
    "VERIFIED",
    "REFUTED",
    "UNVERIFIABLE",
    "PARTIAL",
    "NEEDS_REVIEW",
    "INVALID",
    "INVALIDATED",
    "OBSERVED",
}
SIGN_TRANSLATION = str.maketrans({"−": "-", "－": "-", "＋": "+"})


class CrosscheckError(RuntimeError):
    """crosscheck 运行失败或输出不可读。"""


def parse_cell(cell: str) -> tuple[int, str]:
    """'B7' → (7, 'B')。"""
    match = CELL_RE.match(cell.strip().upper())
    if not match:
        raise ValueError(f"无法识别的单元格地址：{cell}")
    return int(match.group(2)), match.group(1)


def _text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, float):
        if value.is_integer():
            return str(int(value))
        return format(value, ".15g")
    return unicodedata.normalize("NFC", str(value)).strip()


def _csv_rows(path: Path) -> list[list[str]]:
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        return [list(row) for row in csv.reader(handle)]


def _xlsx_rows(path: Path, sheet: str | None) -> list[list[str]]:
    from openpyxl import load_workbook

    workbook = load_workbook(path, read_only=True, data_only=True)
    try:
        if sheet:
            worksheet = workbook[sheet]
        else:
            worksheet = workbook.worksheets[0]
        rows: list[list[str]] = []
        for row in worksheet.iter_rows(values_only=True):
            rows.append([_text(value) for value in row])
        return rows
    finally:
        workbook.close()


def _normalized_csv(rows: list[list[str]], dest: Path) -> None:
    """写规范化副本：表头 __row__,A,B,...；__row__ 保留原表的行号（从 1 起）。"""
    width = max((len(row) for row in rows), default=0)
    dest.parent.mkdir(parents=True, exist_ok=True)
    with dest.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["__row__", *[col_letter(index) for index in range(1, width + 1)]])
        for row_number, row in enumerate(rows, start=1):
            padded = row + [""] * (width - len(row))
            writer.writerow([row_number, *padded])


def _table_key(table_path: str, sheet: str | None) -> tuple[str, str | None]:
    return table_path, sheet or None


def build_pack(
    manuscript_text: str,
    bound_claims: list[dict[str, Any]],
    tables_dir: str | Path,
    pack_dir: str | Path,
) -> dict[str, int]:
    """生成 crosscheck pack；返回 crosscheck 主张 id（C001…）→ 本地 claim_id 的映射。"""
    pack = Path(pack_dir)
    data_dir = pack / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    (pack / "report.md").write_text(
        manuscript_text.translate(SIGN_TRANSLATION), encoding="utf-8"
    )

    table_files: dict[tuple[str, str | None], str] = {}
    for claim in bound_claims:
        key = _table_key(claim["table_path"], claim.get("sheet"))
        if key in table_files:
            continue
        source = Path(tables_dir) / key[0]
        if not source.is_file():
            raise CrosscheckError(f"来源表不存在，无法核对：{key[0]}")
        rows = _csv_rows(source) if source.suffix.lower() == ".csv" else _xlsx_rows(source, key[1])
        rel = f"data/t{len(table_files) + 1:04d}.csv"
        _normalized_csv(rows, pack / rel)
        table_files[key] = rel

    crosscheck_claims: list[dict[str, Any]] = []
    id_map: dict[str, int] = {}
    for index, claim in enumerate(bound_claims, start=1):
        cc_id = f"C{index:03d}"
        id_map[cc_id] = int(claim["claim_id"])
        row_number, letter = parse_cell(claim["cell"])
        rel = table_files[_table_key(claim["table_path"], claim.get("sheet"))]
        text = str(claim.get("text") or claim.get("value_text") or "数值")
        crosscheck_claims.append(
            {
                "id": cc_id,
                "kind": "csv_cell",
                "type": "numeric",
                "text": text,
                "unit": str(claim.get("unit") or ""),
                "locator": f"report.md#L{int(claim.get('line') or 1)}",
                "params": {
                    "file": rel,
                    "where": {"__row__": str(row_number)},
                    "column": letter,
                    "expected": float(claim["number"]),
                    "tol": round(float(claim.get("tolerance") or 0.0), 12),
                },
            }
        )
    payload = {"schema": "crosscheck.claims/0.1", "claims": crosscheck_claims}
    (pack / "claims.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    files = {
        path.relative_to(pack).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(pack.rglob("*"))
        if path.is_file() and path.name != "manifest.json"
    }
    (pack / "manifest.json").write_text(
        json.dumps(
            {"schema": "crosscheck.manifest/0.1", "files": files},
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    return id_map


def run_verify(
    pack_dir: str | Path,
    out_path: str | Path,
    *,
    crosscheck_root: str | Path | None = None,
    python: str | None = None,
    timeout: int = 120,
) -> dict[str, Any]:
    """调用 `python -m crosscheck verify`，返回解析后的报告 JSON。"""
    out = Path(out_path)
    if out.exists():
        out.unlink()
    command = [
        python or sys.executable,
        "-m",
        "crosscheck",
        "verify",
        str(pack_dir),
        "--out",
        str(out),
    ]
    env = os.environ.copy()
    if crosscheck_root:
        root_path = Path(crosscheck_root).expanduser().resolve()
        if not root_path.is_dir():
            raise CrosscheckError(f"crosscheck 不可用：目录不存在（{root_path}）")
        root = str(root_path)
        env["PYTHONPATH"] = root + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    try:
        completed = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=timeout,
            env=env,
            cwd=str(Path(pack_dir).parent),
        )
    except FileNotFoundError as exc:
        raise CrosscheckError(f"找不到 Python 解释器：{command[0]}") from exc
    except subprocess.TimeoutExpired as exc:
        raise CrosscheckError(f"crosscheck 运行超时（{timeout} 秒）") from exc
    stderr = (completed.stderr or "").strip()
    if "No module named crosscheck" in stderr or "No module named 'crosscheck'" in stderr:
        raise CrosscheckError(
            "crosscheck 不可用：请设置环境变量 PROVENIO_CROSSCHECK_ROOT 指向 agent-crosscheck 仓库"
        )
    if completed.returncode not in (0, 1, 2):
        raise CrosscheckError(
            f"crosscheck 退出码 {completed.returncode}：{stderr[:300] or '(无输出)'}"
        )
    if not out.is_file():
        raise CrosscheckError(f"crosscheck 没有写出报告文件：{out}")
    try:
        report = json.loads(out.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise CrosscheckError(f"crosscheck 报告无法解析：{exc}") from exc
    if not isinstance(report, dict) or not isinstance(report.get("results"), list):
        raise CrosscheckError("crosscheck 报告缺少 results 列表")
    return report


def verify_bindings(
    manuscript_text: str,
    bound_claims: list[dict[str, Any]],
    tables_dir: str | Path,
    work_dir: str | Path,
    *,
    crosscheck_root: str | Path | None = None,
    python: str | None = None,
    timeout: int = 120,
) -> dict[str, Any]:
    """一步到位：建 pack → 跑 verify → 把结果映射回本地 claim_id。"""
    work = Path(work_dir)
    pack = work / "pack"
    out = work / "verify_report.json"
    id_map = build_pack(manuscript_text, bound_claims, tables_dir, pack)
    report = run_verify(
        pack,
        out,
        crosscheck_root=crosscheck_root,
        python=python,
        timeout=timeout,
    )
    results: list[dict[str, Any]] = []
    for item in report.get("results", []):
        evidence = item.get("evidence") or {}
        verdict = str(item.get("verdict") or "")
        results.append(
            {
                "claim_id": id_map.get(str(item.get("id"))),
                "verdict": verdict if verdict in VALID_VERDICTS else "INVALID",
                "detail": str(item.get("detail") or ""),
                "expected": evidence.get("expected"),
                "actual": evidence.get("actual"),
            }
        )
    return {
        "summary": report.get("summary") or {},
        "pack_sha256": report.get("pack_sha256"),
        "results": results,
        "out_path": str(out),
    }
