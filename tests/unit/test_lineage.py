"""溯源接口：按文件路径独立运行（-I），不依赖本项目的任何第三方包。"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from provenio import lineage

SCRIPT = Path(lineage.__file__)


def run(*args: str) -> tuple[int, dict]:
    proc = subprocess.run(
        [sys.executable, "-I", str(SCRIPT), *args], capture_output=True, text=True, check=False
    )
    return proc.returncode, json.loads(proc.stdout)


def test_record_trace_and_detect_changes(tmp_path: Path) -> None:
    source, package = tmp_path / "in", tmp_path / "out"
    source.mkdir()
    package.mkdir()
    (source / "counts.tsv").write_text("gene\tS1\nA\t12\n", "utf-8")
    (package / "de.tsv").write_text("gene\tpadj\tn\nTP53\t0.012345\t12\nB\t1.23e-05\t3\n", "utf-8")

    code, made = run("record", "--package", str(package), "--input", str(source),
                     "--param", "alpha=0.05")  # fmt: skip
    assert code == 0 and made == {"inputs": 1, "outputs": 1}

    code, found = run("trace", "--package", str(package), "0.012")
    assert code == 0 and found["params"] == {"alpha": "0.05"}
    assert [(h["row"], h["column"], h["line"]) for h in found["hits"]] == [("TP53", "padj", 2)]
    assert found["inputs"][0]["path"].endswith("counts.tsv")
    assert run("trace", "--package", str(package), "1.2e-5")[1]["hits"][0]["row"] == "B"
    assert [h["column"] for h in run("trace", "--package", str(package), "12")[1]["hits"]] == ["n"]
    assert run("trace", "--package", str(package), "0.5")[0] == 1

    (source / "counts.tsv").write_text("gene\tS1\nA\t13\n", "utf-8")
    code, check = run("verify", "--package", str(package))
    assert code == 1 and check["changed_inputs"] and not check["changed_outputs"]
    (package / "de.tsv").write_text("gene\tpadj\n", "utf-8")
    assert run("verify", "--package", str(package))[1]["changed_outputs"] == ["de.tsv"]


def test_bad_requests_are_reported(tmp_path: Path) -> None:
    assert run("verify", "--package", str(tmp_path))[0] == 2  # 没有记录
    lineage.record(tmp_path, [])
    assert run("trace", "--package", str(tmp_path), "不是数字")[0] == 2
