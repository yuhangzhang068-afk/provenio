"""执行记录与运行产物接口（补回 26645c8 删除测试中仍适用的部分）。"""

from __future__ import annotations

import sqlite3
from pathlib import Path

from fastapi.testclient import TestClient

from provenio.api.web.app import create_app


def _seed_run(tmp_path: Path) -> TestClient:
    client = TestClient(create_app(tmp_path / "demo.db", data_dir=tmp_path / "data"))
    assert client.get("/api/runs").status_code == 200  # 触发建表
    conn = sqlite3.connect(tmp_path / "demo.db")
    conn.execute(
        "INSERT INTO analysis_runs (id, dataset_id, recipe_id, status, input_sha256, created_at) "
        "VALUES (1, 1, 'omicsflow:demo', 'ok', 'abc', '2026-01-01T00:00:00')"
    )
    conn.commit()
    conn.close()
    run_dir = tmp_path / "data" / "runs" / "1"
    (run_dir / "tables").mkdir(parents=True)
    (run_dir / "tables" / "t.csv").write_text("a,b\n1,2\n", encoding="utf-8")
    return client


def test_execution_without_record_is_labelled_legacy(tmp_path: Path) -> None:
    client = _seed_run(tmp_path)
    detail = client.get("/api/executions/1").json()
    assert detail["execution"]["legacy"] is True
    assert detail["execution"]["exit_code"] == 0
    assert detail["execution"]["script"] == ""
    assert [a["kind"] for a in detail["artifacts"]] == ["结果表"]
    listing = client.get("/api/executions").json()
    assert listing["count"] == 1
    assert listing["items"][0]["artifact_count"] == 1
    assert client.get("/api/executions/999").status_code == 404


def test_run_file_is_served_and_cannot_escape_run_dir(tmp_path: Path) -> None:
    client = _seed_run(tmp_path)
    assert client.get("/api/runs/1/files/tables/t.csv").text.startswith("a,b")
    for bad in ("..%2F..%2F..%2Fdemo.db", "%2E%2E/%2E%2E/%2E%2E/demo.db", "tables/nope.csv"):
        assert client.get(f"/api/runs/1/files/{bad}").status_code == 404
    assert client.delete("/api/runs/1").status_code == 200
    assert client.get("/api/executions/1").status_code == 404
