# ruff: noqa: E501
"""P2 agent-crosscheck 的真库桥接：调用 crosscheck.rag.verify_answer（不写桩、不 mock）。"""

from __future__ import annotations

from typing import Any


def verify_rag_answer(question: str, answer: str, citations: list[dict[str, Any]]) -> dict[str, Any]:
    from crosscheck.rag import verify_answer

    chunks = [
        {
            "id": str(cite.get("id") or f"C{idx + 1}"),
            "text": str(cite.get("text") or cite.get("snippet") or ""),
        }
        for idx, cite in enumerate(citations)
    ]
    return verify_answer(question, answer, chunks)
