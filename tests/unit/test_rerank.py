"""重排接线：够分才返回、按分排序；没有模型时退回向量检索。模型用假打分代替。"""

from __future__ import annotations

from pathlib import Path

import pytest

from provenio.api import embeddings, home_ops, rerank
from provenio.registry.migrations import init_db


def test_rerank_filters_and_orders_and_falls_back(tmp_path: Path, monkeypatch) -> None:
    def fake_encode(texts, *, kind="passage"):
        return [bytes(embeddings.EMBEDDING_DIM * 4) for _ in texts]

    monkeypatch.setattr(embeddings, "encode_texts", fake_encode)
    for name in ("a.csv", "b.csv", "c.csv"):
        (tmp_path / name).write_text(f"col_{name[0]}\n1\n", encoding="utf-8")
    conn = init_db(tmp_path / "home.db")
    home_ops.add_paths(conn, [str(tmp_path)])
    home_ops.index_pending(str(tmp_path / "home.db"))
    assert home_ops.search(conn, "随便问一句")["reranked"] is False

    scores = {"a.csv": 0.2, "b.csv": 0.9, "c.csv": rerank.MIN_SCORE / 2}
    monkeypatch.setattr(rerank, "model_dir", lambda: tmp_path)
    monkeypatch.setattr(
        rerank, "_score", lambda _p, pairs: [scores[t.split(" · ")[0]] for _q, t in pairs]
    )
    out = home_ops.search(conn, "随便问一句")
    assert out["reranked"] is True
    assert [r["item"]["name"] for r in out["results"]] == ["b.csv", "a.csv"]


@pytest.mark.parametrize("value", ["", "/不存在的目录"])
def test_missing_model_is_not_an_error(monkeypatch, value: str) -> None:
    monkeypatch.setenv("PROVENIO_RERANK_DIR", value)
    assert rerank.model_dir() is None
