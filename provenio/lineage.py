"""结果溯源的最小接口：只用标准库，任何 Python 3.11+ 都能直接运行本文件。

    python lineage.py record --package 结果目录 --input 源文件或目录 [...] [--param 键=值 ...]
    python lineage.py verify --package 结果目录
    python lineage.py trace  --package 结果目录 0.0123

记录写在结果目录的 provenio_lineage.json（含本机绝对路径，外发前自行检查）。
只读源文件与结果文件，不联网。退出码：0 正常；1 有改动或没找到；2 用法或记录错误。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from pathlib import Path
from typing import Any

RECORD_NAME = "provenio_lineage.json"
TEXT_SUFFIXES = {".tsv", ".csv", ".txt", ".md", ".json", ".yaml", ".yml", ".html"}
MAX_HITS = 50
_NUMBER = re.compile(r"(?<![\w.])[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?(?![\w.]*\d)")


def file_sha256(path: Path) -> str:
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def output_hashes(package: Path) -> dict[str, str]:
    """结果目录里每个文件的 SHA-256（不含溯源记录本身）。"""
    return {
        p.relative_to(package).as_posix(): file_sha256(p)
        for p in sorted(package.rglob("*"))
        if p.is_file() and not p.is_symlink() and p.name != RECORD_NAME
    }


def _input_files(sources: list[str | Path]) -> list[Path]:
    files: list[Path] = []
    for source in sources:
        path = Path(source).expanduser().resolve()
        if path.is_dir():
            files += sorted(
                p for p in path.rglob("*") if p.is_file() and not p.name.startswith(".")
            )
        elif path.is_file():
            files.append(path)
        else:
            raise FileNotFoundError(f"源不存在：{path}")
    return files


def record(
    package: str | Path, inputs: list[str | Path], params: dict[str, Any] | None = None
) -> dict[str, Any]:
    """分析跑完后登记：源文件、结果文件各自的哈希，参数和时间。"""
    root = Path(package).expanduser().resolve()
    if not root.is_dir():
        raise FileNotFoundError(f"结果目录不存在：{root}")
    data = {
        "version": 1,
        "recorded_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "params": params or {},
        "inputs": [
            {
                "path": str(p),
                "sha256": file_sha256(p),
                "size_bytes": p.stat().st_size,
                "modified": datetime.fromtimestamp(p.stat().st_mtime)
                .astimezone()
                .isoformat(timespec="seconds"),
            }
            for p in _input_files(inputs)
        ],
        "outputs": output_hashes(root),
    }
    (root / RECORD_NAME).write_text(json.dumps(data, ensure_ascii=False, indent=2), "utf-8")
    return data


def load(package: str | Path) -> dict[str, Any]:
    return json.loads((Path(package).expanduser() / RECORD_NAME).read_text("utf-8"))


def verify(package: str | Path) -> dict[str, Any]:
    """现在的文件和登记时是否一致。新增文件不算改动。"""
    root = Path(package).expanduser().resolve()
    data = load(root)
    now = output_hashes(root)
    inputs = [
        item["path"]
        for item in data["inputs"]
        if not Path(item["path"]).is_file() or file_sha256(Path(item["path"])) != item["sha256"]
    ]
    outputs = sorted(name for name, digest in data["outputs"].items() if now.get(name) != digest)
    return {"ok": not inputs and not outputs, "changed_inputs": inputs, "changed_outputs": outputs}


def _matches(token: str, wanted: Decimal) -> bool:
    try:
        value = Decimal(token)
        exponent = wanted.as_tuple().exponent
        if exponent >= 0:  # 整数要求完全相等
            return value == wanted
        return value.quantize(Decimal(1).scaleb(exponent), rounding=ROUND_HALF_UP) == wanted
    except InvalidOperation:
        return False


def trace(package: str | Path, number: str) -> dict[str, Any]:
    """一个数字出现在哪个结果文件的哪一行哪一列；按给出的小数位数匹配。"""
    wanted = Decimal(number.strip())  # 非数字时抛 InvalidOperation
    root = Path(package).expanduser().resolve()
    data = load(root)
    check = verify(root)
    hits: list[dict[str, Any]] = []
    for name in data["outputs"]:
        path = root / name
        if path.suffix.lower() not in TEXT_SUFFIXES or not path.is_file():
            continue
        delimiter = {".tsv": "\t", ".csv": ","}.get(path.suffix.lower())
        header: list[str] = []
        with path.open("r", encoding="utf-8", errors="replace") as handle:
            for line_no, line in enumerate(handle, start=1):
                line = line.rstrip("\n")
                cells = line.split(delimiter) if delimiter else [line]
                if delimiter and line_no == 1:
                    header = cells
                for index, cell in enumerate(cells):
                    for token in _NUMBER.findall(cell):
                        if len(hits) < MAX_HITS and _matches(token, wanted):
                            hits.append(
                                {
                                    "file": name,
                                    "line": line_no,
                                    "column": header[index] if index < len(header) else "",
                                    "row": cells[0] if delimiter else "",
                                    "text": cell[:160],
                                    "file_changed": name in check["changed_outputs"],
                                }
                            )
    return {
        "number": number,
        "hits": hits,
        "truncated": len(hits) == MAX_HITS,
        "inputs": data["inputs"],
        "params": data["params"],
        "recorded_at": data["recorded_at"],
        "verify": check,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="结果溯源：登记、核对、查数字来源")
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("record", "verify", "trace"):
        sub = commands.add_parser(name)
        sub.add_argument("--package", required=True, help="结果目录")
        if name == "record":
            sub.add_argument("--input", nargs="+", required=True, help="源文件或目录")
            sub.add_argument("--param", action="append", default=[], help="键=值，可重复")
        if name == "trace":
            sub.add_argument("number")
    args = parser.parse_args(argv)
    try:
        if args.command == "record":
            params = dict(item.split("=", 1) for item in args.param)
            data = record(args.package, args.input, params)
            result: dict[str, Any] = {
                "inputs": len(data["inputs"]),
                "outputs": len(data["outputs"]),
            }
            code = 0
        elif args.command == "verify":
            result = verify(args.package)
            code = 0 if result["ok"] else 1
        else:
            result = trace(args.package, args.number)
            code = 0 if result["hits"] and result["verify"]["ok"] else 1
    except (OSError, ValueError, KeyError, InvalidOperation) as exc:
        print(json.dumps({"error": f"{type(exc).__name__}: {exc}"}, ensure_ascii=False))
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return code


if __name__ == "__main__":
    sys.exit(main())
