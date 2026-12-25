"""科研之家：拖入、索引、搜索、撤销、体检。合成文件。"""

from __future__ import annotations

import hashlib
import importlib.util
import io
import json
import time
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook

from provenio.api import embeddings, home_ops, rerank
from provenio.api.web.app import create_app
from provenio.registry.migrations import init_db

needs_semantic = pytest.mark.skipif(
    importlib.util.find_spec("sentence_transformers") is None, reason="需要可选的语义模型依赖"
)


def _files(root: Path) -> Path:
    folder = root / "示例课题"
    folder.mkdir()
    book = Workbook()
    book.active.append(["sample_id", "body_weight_g"])
    book.active.append(["S1", 21.4])
    book.save(folder / "growth.xlsx")
    w = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    with zipfile.ZipFile(folder / "notes.docx", "w") as doc:
        doc.writestr(
            "word/document.xml",
            f'<w:document xmlns:w="{w}"><w:body><w:p><w:r><w:t>'
            "旷场实验记录：适应三十分钟后开始录像。</w:t></w:r></w:p></w:body></w:document>",
        )
    (folder / "heatmap_final.png").write_bytes(b"\x89PNG synthetic")
    (folder / "raw.bin").write_bytes(b"x")
    return folder


@needs_semantic
def test_add_index_search_undo_and_health(tmp_path: Path) -> None:
    folder = _files(tmp_path)
    before = {p.name: p.read_bytes() for p in folder.iterdir()}
    db = tmp_path / "home.db"
    conn = init_db(db)
    added = home_ops.add_paths(conn, [str(folder)])
    assert (added["added"], added["unsupported"]) == (3, 1)
    home_ops.index_pending(str(db))
    listing = home_ops.list_items(conn)
    assert {i["state"] for i in listing["items"]} == {"indexed"}
    assert {i["project"] for i in listing["items"]} == {"示例课题"}

    assert home_ops.search(conn, "heatmap")["results"][0]["item"]["ftype"] == "image"
    top = home_ops.search(conn, "body_weight_g")["results"][0]
    assert (top["item"]["name"], top["location"]) == ("growth.xlsx", "表头")
    assert home_ops.search(conn, "旷场实验适应多久")["results"][0]["item"]["name"] == "notes.docx"

    (folder / "heatmap_final.png").write_bytes(b"\x89PNG changed!!")
    assert home_ops.health(conn)["count"] == 1
    (folder / "heatmap_final.png").write_bytes(before["heatmap_final.png"])

    assert home_ops.undo_batch(conn, added["batch"]) == 3
    assert home_ops.list_items(conn)["items"] == []
    assert conn.execute("SELECT COUNT(*) FROM knowledge_entries").fetchone()[0] == 0
    assert {p.name: p.read_bytes() for p in folder.iterdir()} == before


def test_bad_inputs_are_reported(tmp_path: Path) -> None:
    client = TestClient(create_app(tmp_path / "x.db", data_dir=tmp_path / "data"))
    assert client.post("/api/home/add", json={"paths": ["/no/such/file"]}).status_code == 400
    assert client.get("/api/home/search", params={"q": " "}).status_code == 400
    assert client.patch("/api/home/items/9", json={"project": "x"}).status_code == 400
    assert client.get("/api/home/export/results", params={"ids": "9"}).status_code == 400


def test_versions_and_project_pack(tmp_path: Path) -> None:
    folder = tmp_path / "课题甲"
    folder.mkdir()
    for name in ("figure_v1.png", "figure_v2.png"):
        (folder / name).write_bytes(b"\x89PNG " + name.encode())
        time.sleep(0.02)
    conn = init_db(tmp_path / "home.db")
    home_ops.add_paths(conn, [str(folder)])
    hits = home_ops.search(conn, "figure")["results"]
    assert [(h["item"]["name"], h["latest"], h["versions"]) for h in hits] == [
        ("figure_v2.png", True, 2),
        ("figure_v1.png", False, 2),
    ]
    with zipfile.ZipFile(io.BytesIO(home_ops.export_project(conn, "课题甲"))) as pack:
        manifest = json.loads(pack.read("manifest.json"))
        for name, digest in manifest["files"].items():
            assert hashlib.sha256(pack.read(name)).hexdigest() == digest
    assert set(manifest["files"]) == {"figure_v1.png", "figure_v2.png"}


def test_run_without_package_dir_exposes_nothing(tmp_path: Path, monkeypatch) -> None:
    (tmp_path / "private.csv").write_text("x\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    assert home_ops._tables({"id": 1, "params": {}}) == []


def test_header_terms_found_even_when_reranker_scores_low(tmp_path, monkeypatch):
    from provenio.api import home_ops, rerank
    from provenio.registry.migrations import init_db

    conn = init_db(tmp_path / "h.db")
    source = tmp_path / "growth_record.csv"
    source.write_text("sample_id,body_weight_g\nS1,20\n", "utf-8")
    home_ops.add_paths(conn, [str(source)])
    home_ops.index_pending(str(tmp_path / "h.db"))
    monkeypatch.setattr(rerank, "search", lambda *a, **k: [])  # 重排一条不留
    found = home_ops.search(conn, "体重")["results"]
    assert [(r["item"]["name"], r["location"]) for r in found] == [("growth_record.csv", "表头")]
    assert home_ops.search(conn, "斑马鱼体重")["results"] == []  # 有对不上的词就不算


def test_without_embedding_model_files_still_found_by_words(tmp_path, monkeypatch):
    def unavailable(*args, **kwargs):
        raise embeddings.EmbeddingUnavailable("未安装")

    monkeypatch.setattr(embeddings, "encode_texts", unavailable)
    monkeypatch.setattr(rerank, "search", lambda *a, **k: None)
    note = tmp_path / "notes.docx"
    with zipfile.ZipFile(note, "w") as doc:
        doc.writestr(
            "word/document.xml",
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            "<w:body><w:p><w:r><w:t>高脂饲料喂养八周，每周称重。</w:t></w:r></w:p></w:body></w:document>",
        )
    db = str(tmp_path / "home.db")
    init_db(Path(db)).close()
    conn = home_ops.connect(db)
    home_ops.add_paths(conn, [str(note)])
    home_ops.index_pending(db)
    assert [r["state"] for r in conn.execute("SELECT state FROM home_items")] == ["indexed"]
    assert home_ops.search(conn, "高脂饲料")["results"][0]["item"]["name"] == "notes.docx"
    assert home_ops.search(conn, "红烧肉")["results"] == []
    conn.close()
