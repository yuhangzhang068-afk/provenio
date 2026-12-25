# ruff: noqa: E501
"""V2.1 知识库 / 本地问答 / 台账浏览视图 / 台账一键分析。"""

from __future__ import annotations

import importlib.util
import os
import sys
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from provenio.api.web.app import create_app

needs_semantic = pytest.mark.skipif(
    importlib.util.find_spec("sentence_transformers") is None, reason="需要可选的语义模型依赖"
)


def _write(path: Path, content: str, mtime: float) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    os.utime(path, (mtime, mtime))


@pytest.fixture
def corpus_tree(tmp_path: Path) -> Path:
    root = tmp_path / "ResearchHub"
    base = time.time() - 10 * 86400
    _write(root / "01_原始数据" / "N-69_20260301" / "小鼠体重.csv", "id,weight\n1,23\n2,26\n", base)
    _write(root / "07_表格" / "N-69" / "样本表.csv", "sample,group\nS1,ctrl\nS2,treated\n", base + 100)
    _write(root / "08_分析结果" / "N-69" / "summary.csv", "metric,value\nweight,24.5\n", base + 200)
    _write(root / "04_图件" / "N-69" / "体重箱线.png", "PNG-DATA", base + 300)
    _write(root / "03_脚本" / "N-69_plot.py", "print('ok')\n", base + 150)
    _write(root / "05_稿件" / "N-69_稿件_终稿.md", "# N-69 稿件\n\n结果：体重箱线图显示组间差异。\n", base + 400)
    _write(
        root / "09_笔记" / "项目备忘.md",
        "# 项目备忘\n\nN-69 的体重箱线图对应 N-69_稿件_终稿，样本表在 07_表格 目录。\n\n方案 SOP：称重前禁食四小时。\n",
        base + 500,
    )
    return root


def _client(tmp_path: Path) -> tuple[TestClient, object]:
    app = create_app(tmp_path / "demo.db", data_dir=tmp_path / "data")
    return TestClient(app), app


@pytest.mark.unit
@needs_semantic
def test_knowledge_crud_and_links(corpus_tree: Path, tmp_path: Path) -> None:
    client, _ = _client(tmp_path)
    created = client.post(
        "/api/knowledge",
        json={"kind": "sop", "title": "称重 SOP", "body": "禁食四小时后称重，记录到样本表。", "tags": "SOP,N-69"},
    )
    assert created.status_code == 200, created.text
    entry = created.json()
    assert entry["id"] > 0 and entry["tags"] == "SOP,N-69"

    linked = client.post(f"/api/knowledge/{entry['id']}/links", json={"target_type": "hub_file", "target_id": 3})
    assert linked.status_code == 200
    filtered = client.get("/api/knowledge", params={"tag": "SOP"}).json()
    assert filtered["count"] == 1 and filtered["items"][0]["links"][0]["target_type"] == "hub_file"

    updated = client.patch(f"/api/knowledge/{entry['id']}", json={"title": "称重 SOP（改）"}).json()
    assert updated["title"] == "称重 SOP（改）"
    assert client.delete(f"/api/knowledge/{entry['id']}").status_code == 200
    assert client.get(f"/api/knowledge/{entry['id']}").status_code == 404


@pytest.mark.unit
@needs_semantic
def test_scan_indexes_notes_and_qa_is_grounded(corpus_tree: Path, tmp_path: Path) -> None:
    client, _ = _client(tmp_path)
    scan = client.post("/api/researchhub/scan", json={"root": str(corpus_tree)})
    assert scan.status_code == 200, scan.text
    summary = scan.json()
    assert summary["files_by_category"]["原始数据"] == 1
    assert summary["files_by_category"]["表"] == 1
    assert summary["files_by_category"]["分析结果"] == 1
    assert summary["files_by_category"]["笔记与问答"] == 1
    assert summary["knowledge_indexed"]["imported"] >= 1

    mode = client.get("/api/qa/modes").json()
    assert mode["default"] == "retrieve"
    assert next(m for m in mode["modes"] if m["id"] == "external")["available"] is False

    answer = client.post("/api/qa/ask", json={"question": "N-69 的体重箱线图对应哪份稿件？"})
    assert answer.status_code == 200, answer.text
    data = answer.json()
    assert data["mode"] == "retrieve" and data["refused"] is False
    assert data["citations"], "应返回可核对引用"
    assert "体重箱线图" in data["answer"] or "N-69" in data["answer"]
    assert data["crosscheck"]["passed"] is True
    assert data["crosscheck"]["called"] is True
    assert data["crosscheck"]["checker"] == "agent-crosscheck/rag_verify"
    cite = data["citations"][0]
    assert cite["source_path"].startswith("09_笔记/")

    refused = client.post("/api/qa/ask", json={"question": "火星基地的年度预算是多少？"}).json()
    assert refused["refused"] is True and refused["citations"] == []
    assert "资料里没有" in refused["answer"]

    local = client.post("/api/qa/ask", json={"question": "N-69 的方案 SOP 是什么？", "mode": "local_llm"}).json()
    assert local["requested_mode"] == "local_llm"
    assert local["available"] is False or local["mode"] == "local_llm"
    if local["available"] is False:
        assert "未验证" in local["reason"] or "不可用" in local["reason"] or "未配置" in local["reason"]

    external = client.post("/api/qa/ask", json={"question": "随便", "mode": "external"})
    assert external.status_code == 400
    logs = client.get("/api/qa/logs").json()
    assert logs["count"] >= 2


@pytest.mark.unit
@needs_semantic
def test_hub_browse_views_and_combined_search(corpus_tree: Path, tmp_path: Path) -> None:
    client, _ = _client(tmp_path)
    client.post("/api/researchhub/scan", json={"root": str(corpus_tree)})
    files = client.get("/api/researchhub/files", params={"category": "表"}).json()["items"]
    table_file = files[0]
    preview = client.get(f"/api/researchhub/table/{table_file['id']}").json()
    assert preview["columns"] == ["sample", "group"]
    assert len(preview["rows"]) == 2
    assert {s["name"] for s in preview["column_stats"]} == {"sample", "group"}

    filtered = client.get(f"/api/researchhub/table/{table_file['id']}", params={"column": "group", "q": "treated"}).json()
    assert filtered["matched_rows"] == 1 and filtered["rows"][0][0] == "S2"
    exported = client.get(f"/api/researchhub/table/{table_file['id']}/export", params={"column": "group", "q": "treated"})
    assert exported.status_code == 200 and "S2,treated" in exported.text

    figures = client.get("/api/researchhub/files", params={"category": "图"}).json()["items"]
    image = client.get(f"/api/researchhub/image/{figures[0]['id']}")
    assert image.status_code == 200 and image.content == b"PNG-DATA"
    assert image.headers["content-type"].startswith("image/png")

    raw = client.get("/api/researchhub/raw-view").json()
    assert raw["total"] == 1
    raw_file = raw["groups"][0]["files"][0]
    assert raw_file["hash_status"] == "hashed" and raw_file["sha256"]
    assert raw_file["processed"], "应列出同任务号的处理后/表/分析结果版本"
    assert raw_file["used_by_figures"], "应列出引用它的图件"

    search = client.get("/api/researchhub/search", params={"q": "体重箱线"}).json()
    assert search["files"], "文件名命中"
    assert search["fulltext"] and search["semantic"]
    assert any(item["source_path"].startswith("09_笔记/") for item in search["semantic"])

    prov = client.get(f"/api/researchhub/provenance/{figures[0]['id']}").json()
    assert prov["knowledge"]
    assert any(item["source_path"].startswith("09_笔记/") or item["source_path"].startswith("05_稿件/") for item in prov["knowledge"])


@pytest.mark.unit
def test_one_click_analysis_from_hub_writes_lineage(corpus_tree: Path, tmp_path: Path, monkeypatch) -> None:
    client, _ = _client(tmp_path)
    client.post("/api/researchhub/scan", json={"root": str(corpus_tree)})
    fake = tmp_path / "fake_omicsflow.py"
    fake.write_text(
        """
import json, sys
from pathlib import Path
args = sys.argv[1:]
out = Path(args[args.index('--out') + 1])
(out / '04.Differential').mkdir(parents=True, exist_ok=True)
(out / 'figures').mkdir(parents=True, exist_ok=True)
png = bytes.fromhex('89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4890000000a49444154789c6300010000050001')
(out / 'figures' / 'volcano.png').write_bytes(png)
(out / 'delivery.json').write_text(json.dumps({'project': '合成', 'omicsflow_version': 'test-0.9', 'levels': [{'id': '04', 'name': '04.Differential', 'files': 1}]}, ensure_ascii=False), encoding='utf-8')
(out / 'figures' / 'figures_manifest.json').write_text(json.dumps({'figures': [{'id': 'f1', 'file_png': 'figures/volcano.png', 'title': '火山图', 'caption_zh': '合成图注', 'how_to_read_zh': '看右上角'}]}, ensure_ascii=False), encoding='utf-8')
(out / 'report.html').write_text('<html><body>report</body></html>', encoding='utf-8')
(out / 'validation_report.json').write_text(json.dumps({'checks': [{'id': 'a', 'status': 'PASS'}]}), encoding='utf-8')
(out / 'summary.json').write_text('{}', encoding='utf-8')
print('ok')
""",
        encoding="utf-8",
    )
    monkeypatch.setenv("PROVENIO_OMICSFLOW_SCRN_CMD", "")
    monkeypatch.setenv("PROVENIO_OMICSFLOW_SCRNA_CMD", f"{sys.executable} {fake}")
    files = client.get("/api/researchhub/files", params={"category": "原始数据"}).json()["items"]
    raw_file = files[0]
    res = client.post(
        f"/api/researchhub/files/{raw_file['id']}/analyze",
        json={"modality": "scrna", "group_column": "group"},
    )
    assert res.status_code == 200, res.text
    data = res.json()
    assert data["run_id"] > 0 and data["hub_file_id"] == raw_file["id"]
    assert data["input_sha256"] == raw_file["sha256"]
    run = client.get(f"/api/runs/{data['run_id']}").json()
    assert run["params"]["hub_file_id"] == raw_file["id"]
    assert run["params"]["input_path"].endswith("小鼠体重.csv")
    prov = client.get(f"/api/researchhub/provenance/{raw_file['id']}").json()
    assert any(item["run_id"] == data["run_id"] for item in prov["runs"])
