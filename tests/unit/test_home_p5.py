"""P5 验收的可复跑部分：V5 过期预警（种子测试）、V7 断网可用。合成数据。"""

from __future__ import annotations

import io
import socket
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook

from provenio.api import embeddings, home_ops
from provenio.api.modality_run import _fingerprint_dir
from provenio.api.web.app import create_app
from provenio.registry import datasets as datasets_repo
from provenio.registry import runs as runs_repo
from provenio.registry.migrations import init_db


def _seed_run(conn, dataset_id: int, source: Path) -> int:
    run_id = runs_repo.create_run(
        conn,
        dataset_id=dataset_id,
        dataset_version_id=None,
        recipe_id="omicsflow_metabolomics",
        recipe_name="OmicsFlow · metabolomics",
        recipe_version="",
        params={"modality": "metabolomics", "input_path": str(source)},
        input_sha256=_fingerprint_dir(source),
    )
    runs_repo.finish_run(conn, run_id, status="ok")
    return run_id


def test_seeded_staleness_recall_and_false_positives(tmp_path: Path) -> None:
    conn = init_db(tmp_path / "home.db")
    dataset_id = datasets_repo.create_dataset_shell(conn, "种子")
    folders, ids = [], []
    for i in range(100):
        folder = tmp_path / f"input_{i:03d}"
        folder.mkdir()
        (folder / "table.tsv").write_text(f"id\tv\nS1\t{i}\n", encoding="utf-8")
        (folder / "observations.tsv").write_text("id\tgroup\nS1\ta\n", encoding="utf-8")
        folders.append(folder)
        ids.append(_seed_run(conn, int(dataset_id), folder))
    changed = set()
    for i in range(0, 40):
        folder = folders[i]
        if i % 4 == 0:  # 改内容
            (folder / "table.tsv").write_text(f"id\tv\nS1\t{i}\nS2\t1\n", encoding="utf-8")
        elif i % 4 == 1:  # 同样大小的改动
            (folder / "table.tsv").write_text(f"id\tv\nS9\t{i}\n", encoding="utf-8")
        elif i % 4 == 2:  # 删掉一个输入
            (folder / "observations.tsv").unlink()
        else:  # 整个来源不见了
            folder.rename(tmp_path / f"moved_{i:03d}")
        changed.add(ids[i])
    (tmp_path / "无关文件.txt").write_text("x", encoding="utf-8")
    flagged = {r["id"] for r in home_ops.results(conn)["items"] if r["stale"]}
    assert changed - flagged == set()  # 召回 100%
    assert len(flagged - changed) <= 0.02 * (len(ids) - len(changed))


@pytest.fixture
def no_network(monkeypatch: pytest.MonkeyPatch) -> list:
    """任何对外连接都直接失败并记下来。"""
    attempts: list = []

    def refuse(self, address, *args):
        attempts.append(address)
        raise OSError(f"测试中禁止联网：{address}")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket.socket, "connect_ex", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: refuse(None, a))
    return attempts


def test_home_flow_works_offline(tmp_path: Path, no_network: list, monkeypatch) -> None:
    def fake_encode(texts, *, kind="passage"):
        return [bytes(embeddings.EMBEDDING_DIM * 4) for _ in texts]

    monkeypatch.setattr(embeddings, "encode_texts", fake_encode)
    folder = tmp_path / "课题"
    folder.mkdir()
    book = Workbook()
    book.active.append(["mouse_id", "body_weight_g"])
    book.save(folder / "weights.xlsx")
    client = TestClient(create_app(tmp_path / "home.db", data_dir=tmp_path / "data"))
    assert client.post("/api/home/add", json={"paths": [str(folder)]}).status_code == 200
    home_ops.index_pending(str(tmp_path / "home.db"))
    assert client.get("/api/home/search", params={"q": "weights"}).json()["results"]
    assert client.get("/api/home/results").status_code == 200
    assert client.get("/api/home/health").json()["count"] == 0
    pack = client.get("/api/home/export/project", params={"name": "课题"})
    assert pack.status_code == 200 and zipfile.is_zipfile(io.BytesIO(pack.content))
    assert no_network == []


def test_changed_or_missing_result_file_marks_run_stale(tmp_path: Path) -> None:
    from provenio.api.modality_run import output_hashes

    source, package = tmp_path / "in", tmp_path / "out"
    source.mkdir(), package.mkdir()
    (source / "table.tsv").write_text("a\n", encoding="utf-8")
    (package / "result.tsv").write_text("p\t0.01\n", encoding="utf-8")
    run = {
        "params": {
            "input_path": str(source),
            "package_dir": str(package),
            "outputs": output_hashes(package),
        },
        "input_sha256": _fingerprint_dir(source),
    }
    assert home_ops._stale(run) == ""
    (package / "新笔记.txt").write_text("x", encoding="utf-8")
    assert home_ops._stale(run) == ""  # 新增文件不算
    (package / "result.tsv").write_text("p\t0.05\n", encoding="utf-8")
    assert home_ops._stale(run) == "结果文件改过了"
    (package / "result.tsv").unlink()
    assert home_ops._stale(run) == "结果文件改过了"
    assert [f["name"] for f in home_ops._inputs(run)] == ["table.tsv"]
