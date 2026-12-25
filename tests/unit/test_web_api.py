"""波次 B · B3：本地网页 REST 接口测试（全部用合成夹具）。

接口一律返回真实档案库里的数据，测试里不允许出现占位数字。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from provenio.api.web.app import create_app
from provenio.registry.assets_index import index_asset
from provenio.registry.families import propose_families
from provenio.registry.migrations import init_db
from provenio.registry.repository import upsert_card


def _make_db(tmp_path: Path) -> Path:
    db_path = tmp_path / "registry.db"
    db = init_db(db_path)
    pid = int(
        db.execute(
            "INSERT INTO projects(name, created_at) VALUES ('demo','2026-01-01T00:00:00+00:00')"
        ).lastrowid
    )
    db.commit()
    card_id = upsert_card(
        db,
        pid,
        kind="result",
        title="叶片代谢组结果",
        summary="比值 0.0032，样本量 46",
        body="叶片代谢组结果\n比值 0.0032，样本量 46",
        status="draft",
        created_by="importer",
        source_ref="test:plasma:1",
        source_path="结果/叶片代谢组.csv",
    )
    db.execute("UPDATE cards SET updated_at=? WHERE id=?", ("2026-11-01T00:00:00+00:00", card_id))
    for rel, kind, mtime in (
        ("结果/叶片代谢组.csv", "table", 1795000000.0),
        ("结果/分析脚本.R", "script", 1796500000.0),
        ("其他/未认领数据.csv", "table", 1794000000.0),
        ("结果/周报_v1.md", "doc", 1793000000.0),
        ("结果/周报_v2.md", "doc", 1793100000.0),
    ):
        cur = db.execute(
            "INSERT INTO assets(project_id, path, rel_path, kind, size, mtime, mtime_ns, "
            "fingerprint, first_seen, last_seen, exists_flag) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,1)",
            (
                pid,
                f"/demo/{rel}",
                rel,
                kind,
                10,
                mtime,
                int(mtime * 1e9),
                "a4:x",
                "2026-01-01",
                "2026-01-01",
            ),
        )
        index_asset(db, asset_id=int(cur.lastrowid), rel_path=rel)
    db.commit()
    propose_families(db, pid)
    db.commit()
    db.close()
    return db_path


@pytest.fixture()
def client(tmp_path: Path) -> TestClient:
    db_path = _make_db(tmp_path)
    return TestClient(create_app(db_path))


@pytest.mark.unit
def test_health_reports_card_count(client: TestClient) -> None:
    response = client.get("/api/health")
    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is True
    assert body["cards_total"] == 1


@pytest.mark.unit
def test_jobs_metrics_come_from_the_real_database(client: TestClient) -> None:
    body = client.get("/api/jobs").json()
    assert len(body["jobs"]) == 6
    assert {job["id"] for job in body["jobs"]} == {
        "pending",
        "adjudicate",
        "provenance",
        "orphans",
        "consistency",
        "delivery",
    }
    tiles = {tile["key"]: tile["value"] for tile in body["tiles"]}
    assert tiles["total"] == 1
    assert tiles["existing"] == 5
    provenance = next(job for job in body["jobs"] if job["id"] == "provenance")
    metrics = {m["key"]: m["value"] for m in provenance["metrics"]}
    assert metrics["numbers_total"] == 2
    assert metrics["numbers_verified"] == 0
    assert metrics["coverage"] == 0.0


@pytest.mark.unit
def test_search_returns_cards_and_files_with_paths(client: TestClient) -> None:
    body = client.get("/api/search", params={"q": "叶片"}).json()
    assert body["count"] >= 1
    kinds = {row["result_type"] for row in body["results"]}
    assert "card" in kinds
    file_rows = [row for row in body["results"] if row["result_type"] == "file"]
    assert file_rows, "文件类结果应当与卡片并列返回"
    assert all(row["path"] for row in file_rows)


@pytest.mark.unit
def test_card_detail_lists_numbers_with_ids(client: TestClient) -> None:
    body = client.get("/api/cards/1").json()
    assert body["title"] == "叶片代谢组结果"
    assert len(body["numbers"]) == 2  # 由摘要自动抽取：0.0032 与 46
    assert all(number["number_id"] > 0 for number in body["numbers"])
    assert all(number["verified"] == 0 for number in body["numbers"])


@pytest.mark.unit
def test_bind_number_records_pointer_and_verifies(client: TestClient) -> None:
    numbers = client.get("/api/numbers").json()
    target = numbers[0]
    response = client.post(
        f"/api/numbers/{target['number_id']}/bind",
        json={"pointer": {"path": "结果/叶片代谢组.csv", "cell": "B7"}, "verified": True},
    )
    assert response.status_code == 200
    assert response.json()["verified"] == 1
    refreshed = client.get("/api/numbers").json()
    bound = [n for n in refreshed if n["number_id"] == target["number_id"]][0]
    assert bound["verified"] == 1
    assert bound["source_pointer"]["cell"] == "B7"


@pytest.mark.unit
def test_orphan_assets_exclude_claimed_paths(client: TestClient) -> None:
    body = client.get("/api/orphans").json()
    paths = [item["rel_path"] for item in body["items"]]
    assert "结果/叶片代谢组.csv" not in paths
    assert "其他/未认领数据.csv" in paths
    assert body["basis"]


@pytest.mark.unit
def test_stale_candidates_flag_newer_scripts(client: TestClient) -> None:
    body = client.get("/api/stale").json()
    assert body["total"] >= 1
    item = body["items"][0]
    assert item["card_id"] == 1
    assert any("分析脚本" in row["rel_path"] for row in item["newer_inputs"])


@pytest.mark.unit
def test_provenance_graph_links_card_to_source_and_scripts(client: TestClient) -> None:
    body = client.get("/api/provenance/1").json()
    node_types = {node["type"] for node in body["nodes"]}
    assert "card" in node_types
    assert "asset" in node_types
    assert body["edges"]


@pytest.mark.unit
def test_family_proposal_can_be_confirmed(client: TestClient) -> None:
    proposals = client.get("/api/families").json()
    assert proposals["count"] >= 1
    proposal_id = proposals["proposals"][0]["id"]
    response = client.post(f"/api/families/{proposal_id}/confirm")
    assert response.status_code == 200
    assert response.json()["state"] == "confirmed"


@pytest.mark.unit
def test_openapi_document_is_valid_json(client: TestClient) -> None:
    schema = client.get("/openapi.json").json()
    assert schema["openapi"].startswith("3.")
    for path in (
        "/api/health",
        "/api/jobs",
        "/api/search",
        "/api/cards/{card_id}",
        "/api/families",
        "/api/numbers",
        "/api/orphans",
        "/api/stale",
        "/api/provenance/{card_id}",
    ):
        assert path in schema["paths"], path
    assert json.dumps(schema)  # 可序列化，供前端类型生成使用
