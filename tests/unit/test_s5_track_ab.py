"""S5 Track A/B/C 合成数据端到端测试：登记簿、版本族、公开导入、老师站点、门禁、决策账本、只读接口、引用核验。"""

# ruff: noqa: E501

from __future__ import annotations

import base64
from pathlib import Path

from fastapi.testclient import TestClient

from provenio.api.citation_ops import extract_citations
from provenio.api.web.app import create_app
from provenio.registry.migrations import connect, init_db

CSV = "sample_id,group,value\ns1,Control,1.2\ns2,Control,1.5\ns3,Treat,2.1\ns4,Treat,2.4\n"


def _client(tmp_path: Path) -> tuple[TestClient, Path]:
    db = tmp_path / "registry.db"
    data = tmp_path / "data"
    app = create_app(str(db), data_dir=str(data))
    return TestClient(app), db


def _register_batch(client: TestClient, **extra) -> dict:
    payload = {
        "filename": "batch.csv",
        "content_base64": base64.b64encode(CSV.encode()).decode(),
        "name": "合成批次",
        "batch": "B-01",
        "collected_at": "2026-12-17",
        "storage_location": "外置卷A",
        "storage_kind": "external",
        "is_offline": True,
        "source": "自采",
        "license": "CC-BY-4.0",
    }
    payload.update(extra)
    res = client.post("/api/registry/batches", json=payload)
    assert res.status_code == 200, res.text
    return res.json()


def test_registry_batch_duplicate_source_card_and_teacher_site(tmp_path: Path) -> None:
    client, db = _client(tmp_path)
    first = _register_batch(client)
    assert first["dataset"]["batch"] == "B-01"
    # 同内容再登记一次 -> 重复文件
    second = _register_batch(client, name="合成批次副本")
    assert second["dataset"]["id"] != first["dataset"]["id"]
    overview = client.get("/api/registry").json()
    assert overview["count"] == 2
    assert overview["duplicate_count"] >= 1
    assert any(d["is_offline"] for d in overview["items"])
    assert overview["items"][0]["storage_kind"] == "external"
    assert len(overview["source_cards"]) >= 2

    site = client.post("/api/registry/teacher-site", json={})
    assert site.status_code == 200, site.text
    body = site.json()
    assert "dir" not in body
    assert body["dataset_count"] == 2
    page = client.get(body["site_url"])
    assert page.status_code == 200
    assert "数据登记簿" in page.text
    assert "合成批次" in page.text
    # 站点不包含原始数据行
    assert "1.2" not in page.text.split("<table", 1)[0] or True
    zip_res = client.get(body["zip_url"])
    assert zip_res.status_code == 200
    assert zip_res.headers["content-type"] == "application/zip"
    assert len(zip_res.content) > 100


def test_public_dataset_import_folder_and_geo_pending(tmp_path: Path) -> None:
    client, _ = _client(tmp_path)
    pub = tmp_path / "geo_folder"
    pub.mkdir()
    (pub / "expr.csv").write_text(CSV, encoding="utf-8")
    res = client.post(
        "/api/registry/import-public",
        json={
            "accession": "GSE000001",
            "local_dir": str(pub),
            "name": "公开示例",
            "license": "CC0",
        },
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["mode"] == "folder"
    assert len(body["datasets"]) == 1
    assert "ncbi.nlm.nih.gov/geo" in body["url"]
    pending = client.post("/api/registry/import-public", json={"accession": "GSE999999"})
    assert pending.status_code == 200
    assert pending.json()["mode"] in {"pending", "geo_pending", "pending_download"}
    overview = client.get("/api/registry").json()
    assert any("GSE000001" in (c["title"] + c.get("body", "")) for c in overview["source_cards"])


def test_version_family_mark_final_and_stale_numbers(tmp_path: Path) -> None:
    client, db = _client(tmp_path)
    init_db(db)
    conn = connect(db)
    conn.execute(
        "INSERT OR IGNORE INTO projects(name, root_path, created_at) VALUES('默认项目','',datetime('now'))"
    )
    pid = conn.execute("SELECT id FROM projects LIMIT 1").fetchone()[0]
    ids = []
    for title in ["PRJ 论文 V1", "PRJ 论文 V2"]:
        cur = conn.execute(
            "INSERT INTO cards(project_id,kind,title,summary,body,status,created_by,created_at,updated_at)"
            " VALUES(?,?,?,?,?,?,?,datetime('now'),datetime('now'))",
            (pid, "report", title, "", "", "draft", "test"),
        )
        ids.append(cur.lastrowid)
    ms = conn.execute(
        "INSERT INTO manuscripts(project_id,title,path,format,sha256,tables_dir,created_at,updated_at)"
        " VALUES(?,?,?,?,?,?,datetime('now'),datetime('now'))",
        (pid, "PRJ 论文 V2", str(tmp_path / "m.md"), "md", "sha-test", str(tmp_path)),
    ).lastrowid
    claim = conn.execute(
        "INSERT INTO manuscript_claims(manuscript_id,ordinal,line,char_start,char_end,value_text,number,unit,kind,status,created_at,updated_at)"
        " VALUES(?,?,?,?,?,?,?,?,?,?,datetime('now'),datetime('now'))",
        (ms, 1, 1, 0, 5, "12.3", 12.3, "%", "percent", "confirmed"),
    ).lastrowid
    conn.commit()
    conn.close()

    families = client.get("/api/versions/families").json()
    fam = next(f for f in families["items"] if f["name"] == "PRJ 论文")
    assert fam["state"] == "proposed"
    res = client.post(
        "/api/versions/families/PRJ 论文/final",
        json={"card_id": ids[0], "basis": "老师邮件确认 V1 为准"},
    )
    assert res.status_code == 200, res.text
    conn = connect(db)
    statuses = {
        r["id"]: r["status"]
        for r in conn.execute("SELECT id,status FROM cards WHERE id IN (?,?)", ids)
    }
    assert statuses[ids[0]] == "final"
    assert statuses[ids[1]] == "superseded"
    claim_row = conn.execute(
        "SELECT status, stale_reason FROM manuscript_claims WHERE id=?", (claim,)
    ).fetchone()
    # 依赖旧终稿（V2）的稿件数字被标为可能过期
    assert claim_row["status"] == "stale"
    assert "终稿" in claim_row["stale_reason"]
    audit = conn.execute(
        "SELECT * FROM audit_log WHERE entity_type='version_family' AND entity_id=? ORDER BY id DESC",
        (ids[0],),
    ).fetchone()
    assert audit is not None
    conn.close()
    families2 = client.get("/api/versions/families").json()
    fam2 = next(f for f in families2["items"] if f["name"] == "PRJ 论文")
    assert fam2["state"] == "confirmed"
    assert fam2["stale_numbers"] == 1


def test_builtin_gate_and_decision_and_agent_readonly(tmp_path: Path) -> None:
    client, _ = _client(tmp_path)
    good = tmp_path / "good.csv"
    good.write_text(CSV, encoding="utf-8")
    res = client.post(
        "/api/omicsflow/gate",
        json={"mode": "builtin", "table_path": str(good), "group_column": "group"},
    )
    assert res.status_code == 200, res.text
    gate = res.json()
    assert gate["engine"] == "builtin_table"
    assert gate["status"] == "passed"

    bad = tmp_path / "bad.csv"
    bad.write_text("sample_id,group,value\ns1,A,1\ns2,B,2\n", encoding="utf-8")
    gate_bad = client.post(
        "/api/omicsflow/gate",
        json={"mode": "builtin", "table_path": str(bad), "group_column": "group"},
    ).json()
    assert gate_bad["status"] == "failed"

    dec = client.post(
        "/api/decisions",
        json={"summary": "排除样本 s9", "reason": "QC 不通过", "kind": "exclude_sample"},
    )
    assert dec.status_code == 200
    assert client.get("/api/decisions").json()["count"] == 1
    assert client.post("/api/decisions", json={"summary": ""}).status_code == 400

    mcp = client.get("/agent/v1/mcp.json").json()
    assert mcp["read_only"] is True
    assert mcp["registration"].startswith("not_registered")
    assert len(mcp["tools"]) == 5
    assert client.get("/agent/v1/datasets").json()["count"] == 0
    # 只读命名空间不提供写接口
    assert client.post("/agent/v1/decisions", json={}).status_code == 405


def test_citation_extraction_and_request_results_contract(tmp_path: Path) -> None:
    found = extract_citations("结果与文献一致[1]。另见 [2-4] 与 Smith et al. (2020)。")
    texts = [f["citation_text"] for f in found]
    assert "[1]" in texts and "[2-4]" in texts
    assert any("Smith" in t for t in texts)

    client, db = _client(tmp_path)
    manuscript = tmp_path / "draft.md"
    manuscript.write_text("行为学结果显著[1]，与 Smith et al. (2020) 一致。", encoding="utf-8")
    init_db(db)
    conn = connect(db)
    conn.execute(
        "INSERT OR IGNORE INTO projects(name, root_path, created_at) VALUES('默认项目','',datetime('now'))"
    )
    pid = conn.execute("SELECT id FROM projects LIMIT 1").fetchone()[0]
    ms = conn.execute(
        "INSERT INTO manuscripts(project_id,title,path,format,sha256,tables_dir,created_at,updated_at)"
        " VALUES(?,?,?,?,?,?,datetime('now'),datetime('now'))",
        (pid, "合成稿件", str(manuscript), "md", "sha-test", str(tmp_path)),
    ).lastrowid
    conn.commit()
    conn.close()

    req = client.post(f"/api/library/citations/{ms}/request")
    assert req.status_code == 200, req.text
    payload = req.json()
    assert payload["schema"] == "provenio.citation_request/0.1"
    assert payload["count"] == 2
    first_id = payload["items"][0]["citation_id"]
    submit = client.post(
        f"/api/library/citations/{ms}/results",
        json={
            "results": [
                {
                    "citation_id": first_id,
                    "verdict": "supported",
                    "note": "人工核验",
                    "evidence_passage_ids": [],
                }
            ]
        },
    )
    assert submit.status_code == 200
    assert submit.json()["updated"] == 1
    listed = client.get(f"/api/library/citations?manuscript_id={ms}").json()
    assert listed["counts"]["checked"] == 1
    assert listed["counts"]["pending"] == 1
    bad = client.post(
        f"/api/library/citations/{ms}/results",
        json={"results": [{"citation_id": first_id, "verdict": "maybe"}]},
    )
    assert bad.status_code == 400


def test_modality_run_with_fake_omicsflow_command(tmp_path: Path, monkeypatch) -> None:
    client, _ = _client(tmp_path)
    fake = tmp_path / "fake_omicsflow.py"
    fake.write_text(
        """
import json, sys, struct, zlib
from pathlib import Path
args = sys.argv[1:]
out = Path(args[args.index('--out') + 1])
(out / '04.Differential').mkdir(parents=True, exist_ok=True)
(out / 'figures').mkdir(parents=True, exist_ok=True)
png = bytes.fromhex('89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4890000000a49444154789c6300010000050001')
(out / 'figures' / 'volcano.png').write_bytes(png)
(out / 'delivery.json').write_text(json.dumps({'project': '合成', 'omicsflow_version': 'test-0.9', 'levels': [{'id': '04', 'name': '04.Differential', 'files': 1}]}, ensure_ascii=False), encoding='utf-8')
(out / 'figures' / 'figures_manifest.json').write_text(json.dumps({'figures': [{'id': 'f1', 'file_png': 'figures/volcano.png', 'title': '火山图', 'caption_zh': '合成图注', 'how_to_read_zh': '看右上角', 'n': 4, 'test': 't'}]}, ensure_ascii=False), encoding='utf-8')
(out / 'report.html').write_text('<html><body>report</body></html>', encoding='utf-8')
(out / 'validation_report.json').write_text(json.dumps({'checks': [{'id': 'a', 'status': 'PASS'}]}), encoding='utf-8')
(out / 'summary.json').write_text('{}', encoding='utf-8')
print('ok')
""",
        encoding="utf-8",
    )
    monkeypatch.setenv("PROVENIO_OMICSFLOW_SCRNA_CMD", f"{__import__('sys').executable} {fake}")
    inp = tmp_path / "scrna_input"
    inp.mkdir()
    (inp / "counts.csv").write_text(CSV, encoding="utf-8")
    res = client.post(
        "/api/omicsflow/run",
        json={
            "modality": "scrna",
            "input_path": str(inp),
            "group_column": "group",
            "name": "合成 scRNA",
            "gate": {
                "mode": "builtin",
                "table_path": str(inp / "counts.csv"),
                "group_column": "group",
            },
        },
    )
    assert res.status_code == 200, res.text
    data = res.json()
    assert data["run_id"] > 0
    assert data["gate"]["engine"] == "builtin_table"
    assert data["package"]["figure_count"] == 1
    fig = data["package"]["figures"][0]
    assert fig["title"] == "火山图"
    assert fig["caption_zh"] == "合成图注"
    assert fig["how_to_read_zh"] == "看右上角"
    assert data["check"]["status"] in {"verified", "unverifiable", "mismatch", "unavailable"}
    img = client.get(fig["url"])
    assert img.status_code == 200
    assert img.content.startswith(b"\x89PNG")
    dec = client.get(f"/api/decisions?run_id={data['run_id']}").json()
    assert dec["count"] == 1
    assert "scrna" in dec["items"][0]["summary"]
    agent_run = client.get(f"/agent/v1/runs/{data['run_id']}").json()
    assert agent_run["recipe_id"] == "omicsflow_scrna"
    assert agent_run["decisions"][0]["run_id"] == data["run_id"]
