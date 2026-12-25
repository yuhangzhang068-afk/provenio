# ruff: noqa: E501
"""本地神经语义嵌入：sentence-transformers + BAAI/bge-m3（1024 维，离线加载）。

模型权重放在本机 HuggingFace 缓存（不入仓库、不随仓库分发）；运行时强制离线，不联网、不外发。
未安装/未缓存时明确抛出 EmbeddingUnavailable，不静默退回哈希向量基线。
"""

from __future__ import annotations

import os
import threading
from pathlib import Path
from typing import Any

# 选型依据见 docs/SEARCH.md（中文问英文文献，e5-small 页面召回过低）
MODEL_ID = "BAAI/bge-m3"
EMBEDDING_MODEL = f"sentence-transformers:{MODEL_ID}"
EMBEDDING_DIM = 1024

_lock = threading.Lock()
_model: Any = None


class EmbeddingUnavailable(RuntimeError):
    """本地嵌入模型不可用（缺依赖或未缓存权重）。"""


def _resolve_model_path() -> str:
    explicit = os.environ.get("PROVENIO_EMBED_MODEL_PATH", "").strip()
    if explicit:
        return explicit
    try:
        return snapshot_dir(MODEL_ID)
    except OSError as exc:  # 权重未缓存
        raise EmbeddingUnavailable(
            f"未找到本地嵌入模型 {MODEL_ID}（先联网下载一次到 HuggingFace 缓存）：{exc}"
        ) from exc


def snapshot_dir(model_id: str) -> str:
    """缓存里的快照目录；不用 snapshot_download，它会因缺 ONNX/说明等无关文件报不完整。"""
    from huggingface_hub.constants import HF_HUB_CACHE

    base = Path(HF_HUB_CACHE) / f"models--{model_id.replace('/', '--')}"
    commit = (base / "refs" / "main").read_text(encoding="utf-8").strip()
    return str(base / "snapshots" / commit)


def get_model() -> Any:
    global _model
    if _model is not None:
        return _model
    with _lock:
        if _model is not None:
            return _model
        os.environ.setdefault("HF_HUB_OFFLINE", "1")
        os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
        try:
            from sentence_transformers import SentenceTransformer
        except Exception as exc:
            raise EmbeddingUnavailable(f"未安装 sentence-transformers：{exc}") from exc
        path = _resolve_model_path()
        try:
            model = SentenceTransformer(path, local_files_only=True)
            model.max_seq_length = 2048  # bge-m3 默认 8192，长条目会耗尽内存
        except Exception as exc:
            raise EmbeddingUnavailable(f"本地嵌入模型加载失败：{exc}") from exc
        _model = model
        return _model


def encode_texts(texts: list[str], *, kind: str = "passage") -> list[bytes]:
    """批量编码为 normalized float32 BLOB（bge-m3 不需要 query/passage 前缀）。"""
    if not texts:
        return []
    payload = [(text or "")[:8000] for text in texts]
    model = get_model()
    vectors = model.encode(
        payload,
        batch_size=8,
        show_progress_bar=False,
        convert_to_numpy=True,
        normalize_embeddings=True,
    )
    return [vec.astype("<f4").tobytes() for vec in vectors]


def encode_query(text: str) -> Any:
    """返回 numpy float32 一维向量；依赖 numpy（随 sentence-transformers 安装）。"""
    import numpy as np

    raw = encode_texts([text], kind="query")[0]
    return np.frombuffer(raw, dtype="<f4")


def warmup() -> None:
    """预热模型；供服务器启动/健康检查与验收脚本调用。"""
    encode_texts(["warmup"], kind="query")
