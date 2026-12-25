"""本地重排（bge-reranker-v2-m3，Apache-2.0）：判断“这段正文是否回答了这个问题”。

权重较大，不随仓库分发。找不到时返回 None，调用方退回纯向量检索，不联网下载。
环境变量 PROVENIO_RERANK_DIR 可指定目录；设为空串即关闭。
"""

from __future__ import annotations

import os
import threading
from pathlib import Path
from typing import Any

from provenio.api import embeddings, qa_ops

DEFAULT_DIR = str(Path.home() / ".cache" / "provenio" / "models" / "bge-reranker-v2-m3")
# 合成题库调参组上“不放过任何不可答题”的最低值（见 scripts/home_eval.py）
MIN_SCORE = 0.06
POOL = 20
_lock = threading.Lock()
_model: tuple[str, Any] | None = None


def model_dir() -> Path | None:
    raw = os.environ.get("PROVENIO_RERANK_DIR", DEFAULT_DIR)
    path = Path(raw) if raw else None
    return path if path and (path / "model.safetensors").is_file() else None


def _score(path: Path, pairs: list[tuple[str, str]]) -> list[float]:
    global _model
    with _lock:
        if _model is None or _model[0] != str(path):
            from sentence_transformers import CrossEncoder

            _model = (str(path), CrossEncoder(str(path), max_length=512, local_files_only=True))
        return [float(s) for s in _model[1].predict(pairs, show_progress_bar=False)]


def search(
    conn, question: str, kind: str, min_score: float = MIN_SCORE
) -> list[dict[str, Any]] | None:
    """向量与全文各取候选，重排后只留够分的；没有模型时返回 None。"""
    path = model_dir()
    if path is None:
        return None
    import numpy as np

    rows = conn.execute(
        "SELECT id, title, body, source_path, location, embedding FROM knowledge_entries "
        "WHERE kind=? AND embedding_model=? AND embedding IS NOT NULL",
        (kind, embeddings.EMBEDDING_MODEL),
    ).fetchall()
    if not rows:
        return []
    q_vec = embeddings.encode_query(question)
    dense = np.stack([np.frombuffer(r["embedding"], dtype="<f4") for r in rows]) @ q_vec
    exact = qa_ops._fts_hits(conn, question)
    picked = [rows[i] for i in np.argsort(-dense)[:POOL]]
    seen = {r["id"] for r in picked}
    picked += [r for r in rows if r["id"] in exact and r["id"] not in seen][:POOL]
    scores = _score(path, [(question, f"{r['title']}\n{r['body']}"[:1500]) for r in picked])
    q_set = set(qa_ops._query_tokens(question) or qa_ops._tokens(question))
    ranked = sorted(zip(scores, picked, strict=True), key=lambda x: -x[0])
    return [
        {
            "source_path": row["source_path"],
            "location": row["location"] or "正文",
            "snippet": qa_ops._best_evidence(qa_ops._flat(row["body"]), q_set, q_vec),
        }
        for score, row in ranked
        if score >= min_score
    ][:12]
