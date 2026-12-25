"""PF1 契约测试：crosscheck 适配器与真实 agent-crosscheck 命令行之间的契约。

需要一个本机的 agent-crosscheck 仓库（只读引用，不改它），例如：
`PROVENIO_CROSSCHECK_ROOT=/path/x pytest tests/contract/test_crosscheck_adapter.py`
未设置该环境变量时跳过。
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from provenio.adapters import crosscheck

CROSSCHECK_ROOT = os.environ.get("PROVENIO_CROSSCHECK_ROOT", "")


@pytest.mark.contract
@pytest.mark.skipif(
    not CROSSCHECK_ROOT or not Path(CROSSCHECK_ROOT).is_dir(),
    reason="需要本机 agent-crosscheck 仓库（设置 PROVENIO_CROSSCHECK_ROOT）",
)
def test_real_crosscheck_verifies_confirmed_cell_and_refutes_changed_cell(tmp_path: Path) -> None:
    tables = tmp_path / "tables"
    tables.mkdir()
    (tables / "统计.csv").write_text("指标,值\np 值,0.0032\n", encoding="utf-8")
    text = "组间 p 值为 0.0032。\n"
    claims = [
        {
            "claim_id": 7,
            "number": 0.0032,
            "tolerance": 0.00005,
            "line": 1,
            "text": "p = 0.0032",
            "table_path": "统计.csv",
            "sheet": None,
            "cell": "B2",
        }
    ]

    verified = crosscheck.verify_bindings(
        text, claims, tables, tmp_path / "work1", crosscheck_root=CROSSCHECK_ROOT
    )
    assert verified["summary"]["total"] == 1
    assert verified["summary"]["verified"] == 1
    assert verified["results"][0]["claim_id"] == 7
    assert verified["results"][0]["verdict"] == "VERIFIED"

    (tables / "统计.csv").write_text("指标,值\np 值,0.0099\n", encoding="utf-8")
    refuted = crosscheck.verify_bindings(
        text, claims, tables, tmp_path / "work2", crosscheck_root=CROSSCHECK_ROOT
    )
    assert refuted["summary"]["refuted"] == 1
    assert refuted["results"][0]["verdict"] == "REFUTED"
    assert refuted["results"][0]["actual"] == 0.0099