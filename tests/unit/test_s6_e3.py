"""S6 E3 功能测试：血缘、运行对比、稿件差异、批量确认、去重、哈希清单、备份恢复与撤销。"""

# ruff: noqa: E501, UP032

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from provenio.api import undo_ops
from provenio.api.web.app import create_app
from provenio.api.web.s6_api import (
    batch_confirm,
    compare_runs,
    dedupe_library,
    hash_manifest,
    lineage_graph,
    version_diff,
)
from provenio.registry.migrations import init_db

ROOT = Path(__file__).resolve().parents[2]
NOW = "2026-12-18T00:00:00+00:00"


def _seed(db_path: Path, data_dir: Path) -> sqlite3.Connection:
    conn = init_db(db_path)
    conn.execute("INSERT INTO projects(id,name,created_at) VALUES (1,'demo',?)", (NOW,))
    conn.execute("INSERT INTO datasets(id,name,created_at,updated_at,is_offline,storage_kind) VALUES (1,'叶片队列','{}','{}',0,'local')".format(NOW, NOW))
    conn.execute(
        "INSERT INTO analysis_runs(id,dataset_id,recipe_id,recipe_name,status,params_json,summary_json,tables_json,figures_json,created_at,duration_ms,input_sha256)"
        " VALUES (1,1,1,'bulk_rnaseq','ok','{\"alpha\":0.05}','{\"n\":46}','[]','[]',?,1000,'abc')",
        (NOW,),
    )
    conn.execute(
        "INSERT INTO analysis_runs(id,dataset_id,recipe_id,recipe_name,status,params_json,summary_json,tables_json,figures_json,created_at,duration_ms,input_sha256)"
        " VALUES (2,1,1,'bulk_rnaseq','ok','{\"alpha\":0.01}','{\"n\":46}','[{\"name\":\"deg.csv\"}]','[]',?,1200,'abc')",
        (NOW,),
    )
    conn.execute("INSERT INTO figures(id,title,source,dataset_id,run_id,created_at) VALUES (1,'图1 3.2 n=46','chart',1,1,?)", (NOW,))
    tables_dir = data_dir / "tables"
    tables_dir.mkdir(parents=True, exist_ok=True)
    (tables_dir / "results.csv").write_text("metric,value\nn,46\n", encoding="utf-8")
    for mid, title, value in ((1, "稿件 V1", "3.2"), (2, "稿件 V2", "4.5")):
        conn.execute(
            "INSERT INTO manuscripts(id,project_id,title,path,format,sha256,tables_dir,created_at,updated_at)"
            " VALUES (?,1,?,?, 'md','sha',?,?,?)",
            (mid, title, f"/tmp/{title}.md", str(tables_dir), NOW, NOW),
        )
        conn.execute(
            "INSERT INTO manuscript_claims(manuscript_id,ordinal,line,char_start,char_end,value_text,number,unit,kind,context,"
            "match_status,status,created_at,updated_at) VALUES (?,0,1,0,3,?,3.2,'','number','模型比值 3.2','ambiguous','unbound',?,?)",
            (mid, value, NOW, NOW),
        )
        cid = mid
        conn.execute(
            "INSERT INTO claim_candidates(claim_id,table_path,sheet,cell,value_text,value_number) VALUES (?, 'results.csv', NULL, 'B2', ?, ?)",
            (cid, value, float(value)),
        )
    for pid, title, sha in ((1, "重复标题", "aa" * 32), (2, "重复 标题 ", "aa" * 32), (3, "独立论文", "bb" * 32)):
        conn.execute(
            "INSERT INTO cards(id,project_id,kind,title,summary,body,status,created_by,created_at,updated_at) VALUES (?,1,'paper',?,'','','draft','t',?,?)",
            (pid, title, NOW, NOW),
        )
        conn.execute(
            "INSERT INTO paper(card_id,title,pdf_sha256,corpus) VALUES (?,?,?,'private')", (pid, title, sha)
        )
    conn.execute("INSERT INTO passage(paper_id,text,text_sha256) VALUES (2,'段落','h')")
    conn.commit()
    return conn


@pytest.mark.unit
def test_lineage_compare_diff_batch_undo_dedupe(tmp_path: Path) -> None:
    db_path = tmp_path / "demo.db"
    data_dir = tmp_path / "data"
    conn = _seed(db_path, data_dir)
    try:
        graph = lineage_graph(conn)
        assert graph["counts"]["nodes"] >= 8
        assert any(e["source"] == "d:1" and e["target"] == "r:1" for e in graph["edges"])

        cmp = compare_runs(conn, 1, 2)
        fields = {r["field"]: r for r in cmp["rows"]}
        assert fields["param.alpha"]["same"] is False
        assert fields["summary.n"]["same"] is True
        assert fields["table.deg.csv"]["same"] is False
        assert cmp["different"] == 3

        diff = version_diff(conn, 1, 2)
        assert diff["counts"]["added"] == 1 and diff["counts"]["removed"] == 1
        assert diff["changes"][0]["kind"] == "replace"

        res = batch_confirm(conn, 1, [1, 999])
        assert res["confirmed_count"] == 1
        assert res["skipped"][0]["reason"] == "not_found"
        assert conn.execute("SELECT status FROM manuscript_claims WHERE id=1").fetchone()[0] == "confirmed"
        graph2 = lineage_graph(conn)
        assert any(e["source"] == "f:1" and e["target"] == "c:1" for e in graph2["edges"])
        actions = undo_ops.list_actions(conn)
        assert actions and "批量确认" in actions[0]["label"]
        undone = undo_ops.undo_last(conn)
        assert undone and undone["action"] == "undo"
        assert conn.execute("SELECT status FROM manuscript_claims WHERE id=1").fetchone()[0] == "unbound"
        redone = undo_ops.redo_last(conn)
        assert redone and redone["action"] == "redo"
        assert conn.execute("SELECT status FROM manuscript_claims WHERE id=1").fetchone()[0] == "confirmed"

        report = dedupe_library(conn, merge=False)
        assert report["duplicate_count"] == 1 and report["merged"] == 0
        merged = dedupe_library(conn, merge=True)
        assert merged["merged"] == 1
        assert conn.execute("SELECT COUNT(*) FROM paper").fetchone()[0] == 2
        assert conn.execute("SELECT paper_id FROM passage").fetchone()[0] == 2

        manifest = hash_manifest(conn, data_dir)
        assert manifest["count"] == 3 and all(len(i["sha256"]) == 64 for i in manifest["items"])
    finally:
        conn.close()


@pytest.mark.unit
def test_s6_api_and_backup_restore(tmp_path: Path) -> None:
    db_path = tmp_path / "demo.db"
    data_dir = tmp_path / "data"
    conn = _seed(db_path, data_dir)
    conn.close()
    app = create_app(str(db_path), data_dir=str(data_dir))
    client = TestClient(app)
    assert client.get("/api/s6/lineage").status_code == 200
    assert client.get("/api/s6/runs/compare?left=1&right=2").json()["different"] == 3
    assert client.get("/api/s6/versions/diff?left=1&right=2").json()["counts"]["added"] == 1
    assert client.get("/api/s6/runs/compare?left=1&right=99").status_code == 404
    dedupe = client.post("/api/s6/library/dedupe", json={"merge": False}).json()
    assert dedupe["duplicate_count"] == 1
    manifest = client.get("/api/s6/export/hash-manifest").json()
    assert manifest["count"] == 3
    backup = client.post("/api/s6/backup/export", json={"label": "drill"}).json()
    backup_file = data_dir / "backups" / backup["file"]
    assert backup_file.is_file()
    assert hashlib.sha256(backup_file.read_bytes()).hexdigest() == backup["sha256"]

    restored = tmp_path / "restored.db"
    proc = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "backup_restore.py"), "--restore", str(backup_file), "--db", str(restored)],
        capture_output=True, text=True,
    )
    assert proc.returncode == 0, proc.stderr
    payload = json.loads(proc.stdout)
    assert payload["integrity"] == "ok" and payload["sha256_verified"] is True
    check = sqlite3.connect(restored)
    assert check.execute("SELECT COUNT(*) FROM datasets").fetchone()[0] == 1
    check.close()
    # 篡改后拒绝恢复
    tampered = tmp_path / "tampered.db"
    tampered.write_bytes(backup_file.read_bytes() + b"x")
    (tampered.with_suffix(".json")).write_text(backup_file.with_suffix(".json").read_text(encoding="utf-8"), encoding="utf-8")
    bad = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "backup_restore.py"), "--restore", str(tampered), "--db", str(tmp_path / "x.db")],
        capture_output=True, text=True,
    )
    assert bad.returncode != 0 and "SHA-256" in (bad.stderr + bad.stdout)
    # 无报告时 PDF 返回 404
    assert client.post("/api/s6/reports/999/pdf").status_code in (404, 503)


@pytest.mark.unit
def test_search_5000_synthetic_docs_under_300ms(tmp_path: Path) -> None:
    """搜索性能：5,000 篇合成文档，热点查询 < 300ms（取 3 次最慢值）。"""
    import time

    from provenio.registry.repository import reindex_card
    from provenio.registry.search import search

    db_path = tmp_path / "perf.db"
    conn = init_db(db_path)
    conn.execute("INSERT INTO projects(id,name,created_at) VALUES (1,'perf',?)", (NOW,))
    rows = [
        (1, "paper", f"合成论文 {i}", f"摘要 {i} 代谢组 叶片 队列", f"正文 {i}", "draft", "t", NOW, NOW)
        for i in range(5000)
    ]
    conn.executemany(
        "INSERT INTO cards(project_id,kind,title,summary,body,status,created_by,created_at,updated_at)"
        " VALUES (?,?,?,?,?,?,?,?,?)",
        rows,
    )
    for i in range(5000):
        reindex_card(conn, i + 1, f"合成论文 {i}", f"摘要 {i} 代谢组 叶片 队列", f"正文 {i}")
    conn.commit()
    # 预热
    search(conn, "代谢组", limit=20)
    timings = []
    for query in ("代谢组 叶片", "合成论文 4999", "队列"):
        started = time.perf_counter()
        found = search(conn, query, limit=20)
        timings.append((time.perf_counter() - started) * 1000)
        assert found, query
    conn.close()
    assert max(timings) < 300, timings


@pytest.mark.unit
def test_seal_trace_band_and_ledger_endpoints(tmp_path: Path) -> None:
    db_path = tmp_path / "demo.db"
    data_dir = tmp_path / "data"
    conn = _seed(db_path, data_dir)
    conn.close()
    app = create_app(str(db_path), data_dir=str(data_dir))
    client = TestClient(app)
    band = client.get("/api/seal/trace-band")
    assert band.status_code == 200
    payload = band.json()
    assert len(payload["stations"]) == 5
    assert payload["stations"][0]["id"] == "data" and payload["stations"][0]["total"] == 1
    ledger = client.get("/api/seal/ledger?limit=5")
    assert ledger.status_code == 200
    assert "events" in ledger.json()
    actions = client.get("/api/s6/history/actions")
    assert actions.status_code == 200 and actions.json()["actions"] == []
    assert client.post("/api/s6/history/undo").status_code == 409
    assert client.post("/api/s6/history/redo").status_code == 409


@pytest.mark.unit
def test_s6_api_error_branches_and_merge(tmp_path: Path) -> None:
    db_path = tmp_path / "demo.db"
    data_dir = tmp_path / "data"
    conn = _seed(db_path, data_dir)
    conn.execute(
        "INSERT INTO manuscript_claims(manuscript_id,ordinal,line,char_start,char_end,value_text,number,unit,kind,context,"
        "match_status,status,created_at,updated_at) VALUES (1,1,1,0,2,'9.9',9.9,'','number','无候选','ambiguous','unbound',?,?)",
        (NOW, NOW),
    )
    conn.commit()
    conn.close()
    client = TestClient(create_app(str(db_path), data_dir=str(data_dir)))
    assert client.get("/api/s6/versions/diff?left=1&right=99").status_code == 404
    assert client.post("/api/s6/manuscripts/999/claims/batch-confirm", json={"claim_ids": [1]}).status_code == 400
    res = client.post("/api/s6/manuscripts/1/claims/batch-confirm", json={"claim_ids": [1, 2, 3, 1]}).json()
    assert res["confirmed_count"] == 1
    reasons = {item["claim_id"]: item["reason"] for item in res["skipped"]}
    assert reasons[2] == "not_found" and reasons[1] == "already_confirmed" and reasons[3] == "no_candidate"
    filtered = client.get("/api/seal/ledger", params={"kind": "manuscript", "actor": "本机用户", "q": "batch_confirm"}).json()
    assert filtered["count"] >= 1 and filtered["events"][0]["action"] == "batch_confirm"
    merged = client.post("/api/s6/library/dedupe", json={"merge": True}).json()
    assert merged["merged"] == 1 and merged["mode"] == "merge"
    assert client.post("/api/s6/library/dedupe", json={"merge": True}).json()["duplicate_count"] == 0
    assert client.post("/api/s6/history/undo").json()["action"] == "undo"
    assert client.post("/api/s6/history/redo").json()["action"] == "redo"
    conn = init_db(db_path)
    conn.execute("INSERT INTO cards(id,project_id,kind,title,summary,body,status,created_by,created_at,updated_at) VALUES (9,1,'paper','','','','draft','t',?,?)", (NOW, NOW))
    conn.execute("INSERT INTO paper(card_id,title,pdf_sha256,corpus) VALUES (9,'','','private')")
    conn.execute("UPDATE analysis_runs SET params_json='{broken' WHERE id=1")
    conn.commit()
    conn.close()
    assert client.post("/api/s6/library/dedupe", json={"merge": False}).status_code == 200
    assert client.get("/api/s6/runs/compare?left=1&right=2").status_code == 200


@pytest.mark.unit
def test_corrupt_db_returns_503_json(tmp_path: Path) -> None:
    bad = tmp_path / "bad.db"
    bad.write_bytes(b"not a sqlite database at all")
    client = TestClient(create_app(str(bad), data_dir=str(tmp_path / "data")))
    res = client.get("/api/health")
    assert res.status_code == 503
    assert "档案库不可用" in res.json()["detail"]


@pytest.mark.unit
def test_readonly_data_dir_backup_returns_503(tmp_path: Path) -> None:
    data = tmp_path / "data"
    data.mkdir()
    client = TestClient(create_app(str(tmp_path / "demo.db"), data_dir=str(data)))
    assert client.get("/api/health").status_code == 200
    os.chmod(data, 0o500)
    try:
        res = client.post("/api/s6/backup/export", json={"label": "ro"})
        if os.geteuid() != 0:
            assert res.status_code == 503
            assert "路径不可写" in res.json()["detail"]
    finally:
        os.chmod(data, 0o700)
