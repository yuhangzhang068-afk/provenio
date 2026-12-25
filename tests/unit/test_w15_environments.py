"""S3-W15 执行环境抽象：默认本机、远程预留、不落盘/不接受明文密码或密钥。"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from provenio.api import execution_envs
from provenio.api.web.app import create_app
from provenio.registry.migrations import init_db


@pytest.mark.unit
def test_default_local_environment_and_remote_crud(tmp_path: Path) -> None:
    app = create_app(str(tmp_path / "registry.db"), data_dir=str(tmp_path / "data"))
    client = TestClient(app)
    listed = client.get("/api/environments").json()
    assert listed["count"] == 1
    local = listed["items"][0]
    assert local["kind"] == "local" and local["available"] is True
    assert "数据不离开" in local["note"]

    created = client.post(
        "/api/environments",
        json={
            "name": "合成计算服务器",
            "host": "192.0.2.10",
            "port": 2222,
            "username": "analyst",
            "credential_env": "PROVENIO_TEST_REMOTE_KEY",
            "remote_dir": "/data/provenio",
        },
    )
    assert created.status_code == 200, created.text
    remote = created.json()
    assert remote["kind"] == "remote" and remote["available"] is False
    assert "预留" in remote["note"]
    # 凭据环境变量未设置时只给状态，不回显值
    assert "PROVENIO_TEST_REMOTE_KEY" in remote["credential_note"]
    assert "尚未设置" in remote["credential_note"]

    deleted = client.delete(f"/api/environments/{remote['id']}")
    assert deleted.status_code == 200
    assert client.delete(f"/api/environments/{local['id']}").status_code == 400
    assert client.get("/api/environments").json()["count"] == 1


@pytest.mark.unit
@pytest.mark.parametrize(
    "extra",
    [
        {"password": "plain-text-secret"},
        {"secret": "plain-text-secret"},
        {"token": "plain-text-secret"},
        {"private_key": "-----BEGIN KEY-----"},
        {"passphrase": "plain-text-secret"},
    ],
)
def test_environment_api_rejects_secret_fields(tmp_path: Path, extra: dict) -> None:
    app = create_app(str(tmp_path / "registry.db"), data_dir=str(tmp_path / "data"))
    client = TestClient(app)
    payload = {
        "name": "合成服务器",
        "host": "192.0.2.10",
        "port": 22,
        "username": "analyst",
        "credential_env": "PROVENIO_TEST_REMOTE_KEY",
        "remote_dir": "/data/provenio",
        **extra,
    }
    response = client.post("/api/environments", json=payload)
    assert response.status_code == 422
    assert client.get("/api/environments").json()["count"] == 1


@pytest.mark.unit
def test_environment_rejects_inline_password_in_env_name_and_db_has_no_secret_columns(
    tmp_path: Path,
) -> None:
    app = create_app(str(tmp_path / "registry.db"), data_dir=str(tmp_path / "data"))
    client = TestClient(app)
    response = client.post(
        "/api/environments",
        json={
            "name": "合成服务器",
            "host": "192.0.2.10",
            "port": 22,
            "username": "analyst",
            "credential_env": "my-password-is-123",
            "remote_dir": "/data/provenio",
        },
    )
    assert response.status_code == 400
    assert "环境变量名" in response.json()["detail"]

    created = client.post(
        "/api/environments",
        json={
            "name": "合成服务器",
            "host": "192.0.2.10",
            "port": 22,
            "username": "analyst",
            "credential_env": "PROVENIO_TEST_REMOTE_KEY",
            "remote_dir": "/data/provenio",
        },
    )
    assert created.status_code == 200
    import sqlite3

    conn = sqlite3.connect(tmp_path / "registry.db")
    columns = {row[1] for row in conn.execute("PRAGMA table_info(execution_environments)")}
    conn.close()
    assert not (columns & {"password", "secret", "token", "private_key", "passphrase"})
    assert {"kind", "host", "username", "credential_env", "remote_dir"} <= columns


@pytest.mark.unit
def test_run_resolves_local_by_default_and_rejects_reserved_remote(tmp_path: Path) -> None:
    conn_sql = tmp_path / "registry.db"
    db_conn = init_db(conn_sql)
    import sqlite3

    local = execution_envs.default_environment(db_conn)
    assert local["kind"] == "local"
    remote = execution_envs.create_remote(
        db_conn,
        {
            "name": "合成远程",
            "host": "192.0.2.10",
            "port": 22,
            "username": "analyst",
            "credential_env": "PROVENIO_TEST_REMOTE_KEY",
            "remote_dir": "/data/provenio",
        },
    )
    db_conn.close()
    check_conn = sqlite3.connect(conn_sql)
    check_conn.row_factory = sqlite3.Row
    with pytest.raises(execution_envs.EnvironmentError, match="预留能力"):
        execution_envs.resolve_for_run(check_conn, remote["id"])
    check_conn.close()
