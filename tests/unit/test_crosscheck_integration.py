"""V4.6 真实集成测试：Provenio RAG 问答链路直接调用 P2 agent-crosscheck 真库（零桩、零 mock）。"""

from __future__ import annotations

import importlib.util
import inspect
from pathlib import Path

import pytest

from provenio.api import qa_ops, rag_crosscheck

pytestmark = pytest.mark.skipif(
    importlib.util.find_spec("crosscheck") is None, reason="需要可选的 agent-crosscheck"
)


def test_real_crosscheck_library_imported_not_stub() -> None:
    import crosscheck.rag as real_rag

    src_path = Path(inspect.getfile(real_rag)).resolve()
    assert "agent-crosscheck" in str(src_path) or "crosscheck" in src_path.parts
    assert callable(real_rag.verify_answer)


def test_rag_crosscheck_accepts_grounded_answer_with_text_key() -> None:
    chunks = [
        {
            "id": "C1",
            "text": "实验组样本量为 24 只小鼠，组间 Shannon 指数检验 p = 0.0032。",
        }
    ]
    ans = "「实验组样本量为 24 只小鼠，组间 Shannon 指数检验 p = 0.0032。」[C1]"
    rep = rag_crosscheck.verify_rag_answer("实验组样本量和 p 值是多少？", ans, chunks)
    assert rep["overall"]["action"] == "keep"
    assert rep["summary"]["contradicted"] == 0


def test_rag_crosscheck_rejects_fabricated_number() -> None:
    chunks = [
        {
            "id": "C1",
            "text": "实验组样本量为 24 只小鼠，组间 Shannon 指数检验 p = 0.0032。",
        }
    ]
    hallucinated = "实验组样本量为 99 只小鼠，组间检验 p = 0.0001。[C1]"
    rep = rag_crosscheck.verify_rag_answer("实验组样本量是多少？", hallucinated, chunks)
    assert rep["overall"]["action"] != "keep"


def test_qa_ops_run_crosscheck_end_to_end_supported_and_fallback() -> None:
    hits = [
        {
            "entry_id": 1,
            "title": "微生物统计结果",
            "body": "队列共纳入 48 例样本，效应量 Cliff's delta = 0.42。",
            "snippet": "队列共纳入 48 例样本，效应量 Cliff's delta = 0.42。",
        }
    ]
    ok_rep = qa_ops._run_crosscheck(
        "样本量和效应量是多少？",
        "「队列共纳入 48 例样本，效应量 Cliff's delta = 0.42。」[C1]",
        hits,
    )
    assert ok_rep["called"] is True
    assert ok_rep["passed"] is True

    bad_rep = qa_ops._run_crosscheck(
        "样本量和效应量是多少？",
        "队列共纳入 500 例样本，效应量 = 0.99。[C1]",
        hits,
    )
    assert bad_rep["called"] is True
    assert bad_rep["passed"] is False
