"""放入与后台建索引并发：写锁不能在向量编码期间被占住。"""

from __future__ import annotations

import threading
from contextlib import contextmanager
from pathlib import Path

import pytest

from provenio.api import embeddings, home_ops
from provenio.registry.migrations import init_db


def _folder(root: Path, name: str, count: int = 3) -> Path:
    folder = root / name
    folder.mkdir()
    for i in range(count):
        (folder / f"{name}_{i}.csv").write_text("mouse_id,weight\nS1,2\n", encoding="utf-8")
    return folder


@contextmanager
def _indexing_paused(db: Path, monkeypatch):
    """让后台索引停在向量编码中途（代替真实模型的数秒耗时）。"""
    encoding, release = threading.Event(), threading.Event()

    def slow_encode(texts, *, kind="passage"):
        encoding.set()
        assert release.wait(20), "测试没有放行编码"
        return [bytes(embeddings.EMBEDDING_DIM * 4) for _ in texts]

    monkeypatch.setattr(embeddings, "encode_texts", slow_encode)
    worker = threading.Thread(target=home_ops.index_pending, args=(str(db),))
    worker.start()
    try:
        assert encoding.wait(10)
        yield worker
    finally:
        release.set()
        worker.join(20)


def _open(db: Path):
    conn = home_ops.connect(db)
    conn.execute("PRAGMA busy_timeout = 200")  # 锁被长时间占住时立刻暴露
    return conn


@pytest.fixture
def db(tmp_path: Path) -> Path:
    path = tmp_path / "home.db"
    conn = init_db(path)
    home_ops.add_paths(conn, [str(_folder(tmp_path, "first"))])
    conn.close()
    return path


def test_add_succeeds_repeatedly_while_indexing(tmp_path: Path, db: Path, monkeypatch) -> None:
    folders = [_folder(tmp_path, f"more{i}") for i in range(5)]
    with _indexing_paused(db, monkeypatch):
        conn = _open(db)
        added = [home_ops.add_paths(conn, [str(f)])["added"] for f in folders]
        conn.close()
    assert added == [3] * 5
    conn = _open(db)
    assert home_ops.list_items(conn)["queued"] == 0  # 中途放入的也整理完


def test_removed_while_indexing_leaves_no_text(db: Path, monkeypatch) -> None:
    with _indexing_paused(db, monkeypatch):
        conn = _open(db)
        for row in conn.execute("SELECT id FROM home_items").fetchall():
            home_ops.remove_item(conn, row[0])
        conn.close()
    conn = _open(db)
    assert conn.execute("SELECT COUNT(*) FROM knowledge_entries").fetchone()[0] == 0


def test_second_indexer_returns_only_when_queue_is_empty(db: Path, monkeypatch) -> None:
    left: list[int] = []

    def second() -> None:
        home_ops.index_pending(str(db))
        conn = _open(db)
        left.append(home_ops.list_items(conn)["queued"])
        conn.close()

    with _indexing_paused(db, monkeypatch):
        other = threading.Thread(target=second)
        other.start()
        other.join(0.5)
        assert other.is_alive(), "有文件还没整理就返回了"
    other.join(20)
    assert left == [0]


def test_concurrent_adds_get_distinct_batches(tmp_path: Path) -> None:
    path = tmp_path / "batch.db"
    init_db(path).close()
    folders = [_folder(tmp_path, f"b{i}", 1) for i in range(12)]
    start = threading.Barrier(len(folders))
    batches: list[int] = []

    def add(folder: Path) -> None:
        conn = home_ops.connect(path)
        start.wait()
        batches.append(home_ops.add_paths(conn, [str(folder)])["batch"])
        conn.close()

    threads = [threading.Thread(target=add, args=(f,)) for f in folders]
    for t in threads:
        t.start()
    for t in threads:
        t.join(30)
    assert sorted(batches) == list(range(1, 13))
