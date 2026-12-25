"""PW-W1 数据工作台与快速出图（合成数据，全部为单元测试）。"""

from __future__ import annotations

import base64
import hashlib
import io
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from provenio.api.web.app import create_app


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def _sample_df() -> pd.DataFrame:
    rng = np.random.default_rng(42)
    return pd.DataFrame(
        {
            "样本": [f"S{i:02d}" for i in range(1, 21)],
            "分组": ["对照"] * 10 + ["处理"] * 10,
            "批次": ["A", "B"] * 10,
            "体重": rng.normal(25, 3, 20).round(2),
            "血糖": rng.normal(6, 1, 20).round(2),
            "log2FC": rng.normal(0, 1.5, 20).round(3),
            "p值": np.round(rng.uniform(0.0001, 0.5, 20), 5),
        }
    )


@pytest.fixture()
def client(tmp_path: Path) -> TestClient:
    app = create_app(tmp_path / "registry.db", data_dir=tmp_path / "data")
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture()
def csv_bytes() -> bytes:
    return _sample_df().to_csv(index=False).encode("utf-8")


def _upload(client: TestClient, filename: str, data: bytes, **extra):
    return client.post(
        "/api/datasets",
        json={"filename": filename, "content_base64": _b64(data), **extra},
    )


@pytest.mark.unit
def test_upload_csv_profiles_table_and_stores_hash(client: TestClient, csv_bytes: bytes) -> None:
    response = _upload(client, "生长数据.csv", csv_bytes)
    assert response.status_code == 200, response.text
    detail = response.json()
    assert detail["name"] == "生长数据"
    assert detail["is_offline"] is False
    version = detail["current"]
    assert version["version_no"] == 1
    assert version["format"] == "csv"
    assert version["rows"] == 20 and version["cols"] == 7
    assert version["sha256"] == hashlib.sha256(csv_bytes).hexdigest()
    profile = version["profile"]
    assert profile["rows"] == 20
    kinds = {col["name"]: col["dtype"] for col in profile["columns"]}
    assert kinds["分组"] == "categorical"
    assert kinds["体重"] == "numeric"
    balance = {item["column"]: item for item in profile["group_balance"]}
    assert balance["分组"]["balanced"] is True
    assert balance["分组"]["ratio"] == 1.0
    assert detail["grid"]["columns"][0] == "样本"
    assert len(detail["grid"]["rows"]) == 20

    listing = client.get("/api/datasets").json()
    assert listing["count"] == 1
    assert listing["stats"]["versions"] == 1
    stored = Path(detail["grid"] and client.app.state.data_dir) / "datasets" / str(detail["id"])
    assert any(path.name.startswith("v1_") for path in stored.iterdir())


@pytest.mark.unit
def test_profile_reports_missing_and_unbalanced_groups(client: TestClient) -> None:
    frame = pd.DataFrame(
        {
            "组别": ["甲"] * 12 + ["乙"] * 3,
            "数值": [1.0, None, 3.0, 4.0, None] + [2.0] * 10,
        }
    )
    response = _upload(client, "unbalanced.csv", frame.to_csv(index=False).encode())
    assert response.status_code == 200, response.text
    profile = response.json()["current"]["profile"]
    assert profile["missing_cells"] == 2
    numeric = next(col for col in profile["columns"] if col["name"] == "数值")
    assert numeric["missing"] == 2
    assert numeric["min"] == 1.0 and numeric["max"] == 4.0
    balance = profile["group_balance"][0]
    assert balance["column"] == "组别"
    assert balance["ratio"] == 4.0 and balance["balanced"] is False


@pytest.mark.unit
def test_upload_tsv_and_xlsx(client: TestClient) -> None:
    frame = _sample_df()[["分组", "体重"]]
    tsv = frame.to_csv(index=False, sep="\t").encode("utf-8")
    response = client.post("/api/datasets", json={"filename": "t.tsv", "content_base64": _b64(tsv)})
    assert response.status_code == 200, response.text
    assert response.json()["current"]["format"] == "tsv"

    buffer = io.BytesIO()
    frame.to_excel(buffer, index=False, engine="openpyxl")
    response = client.post(
        "/api/datasets", json={"filename": "x.xlsx", "content_base64": _b64(buffer.getvalue())}
    )
    assert response.status_code == 200, response.text
    detail = response.json()
    assert detail["current"]["format"] == "xlsx"
    assert detail["current"]["rows"] == 20 and detail["current"]["cols"] == 2
    assert client.get("/api/datasets").json()["count"] == 2


@pytest.mark.unit
def test_upload_rejects_bad_files(client: TestClient) -> None:
    bad_ext = client.post(
        "/api/datasets", json={"filename": "notes.pdf", "content_base64": _b64(b"%PDF-1.4")}
    )
    assert bad_ext.status_code == 400
    assert "暂不支持的文件类型" in bad_ext.json()["detail"]
    empty = client.post("/api/datasets", json={"filename": "a.csv", "content_base64": ""})
    assert empty.status_code == 400
    header_only = _upload(client, "only_header.csv", b"a,b\n")
    assert header_only.status_code == 400
    assert "没有数据行" in header_only.json()["detail"]


@pytest.mark.unit
def test_metadata_edit_and_offline_flag(client: TestClient, csv_bytes: bytes) -> None:
    dataset = _upload(client, "meta.csv", csv_bytes).json()
    response = client.patch(
        f"/api/datasets/{dataset['id']}",
        json={
            "name": "小鼠生长记录",
            "description": "合成演示批次",
            "batch": "B2026-01",
            "collected_at": "2026-12-01",
            "storage_location": "外置盘 A / 生长",
            "is_offline": True,
        },
    )
    assert response.status_code == 200, response.text
    updated = response.json()
    assert updated["name"] == "小鼠生长记录"
    assert updated["batch"] == "B2026-01"
    assert updated["storage_location"] == "外置盘 A / 生长"
    assert updated["is_offline"] is True
    assert client.patch(f"/api/datasets/{dataset['id']}", json={"name": " "}).status_code == 400
    assert client.get("/api/datasets/9999").status_code == 404


@pytest.mark.unit
def test_edit_rows_creates_new_version_with_new_hash(client: TestClient, csv_bytes: bytes) -> None:
    dataset = _upload(client, "edit.csv", csv_bytes).json()
    grid = dataset["grid"]
    columns = list(grid["columns"])
    rows = [list(row) for row in grid["rows"]]
    y_index = columns.index("体重")
    rows[0][y_index] = 99.99
    response = client.post(
        f"/api/datasets/{dataset['id']}/rows",
        json={"columns": columns, "rows": rows, "note": "改了一个样本的体重"},
    )
    assert response.status_code == 200, response.text
    updated = response.json()
    assert updated["current"]["version_no"] == 2
    assert updated["current"]["source"] == "edit"
    assert updated["current"]["sha256"] != dataset["current"]["sha256"]
    assert updated["current"]["note"] == "改了一个样本的体重"
    assert len(updated["versions"]) == 2
    numeric = next(col for col in updated["current"]["profile"]["columns"] if col["name"] == "体重")
    assert numeric["max"] == 99.99
    first = client.get(
        f"/api/datasets/{dataset['id']}",
        params={"version_id": dataset["current"]["id"]},
    )
    assert first.status_code == 200
    assert first.json()["current"]["version_no"] == 1
    bad = client.post(
        f"/api/datasets/{dataset['id']}/rows",
        json={"columns": ["a", "a"], "rows": [[1, 2]]},
    )
    assert bad.status_code == 400


@pytest.mark.unit
def test_register_from_path_and_health(
    client: TestClient, tmp_path: Path, csv_bytes: bytes
) -> None:
    source = tmp_path / "from_disk.csv"
    source.write_bytes(csv_bytes)
    response = client.post("/api/datasets/from-path", json={"path": str(source), "name": "盘上表"})
    assert response.status_code == 200, response.text
    assert response.json()["name"] == "盘上表"
    missing = client.post("/api/datasets/from-path", json={"path": str(tmp_path / "none.csv")})
    assert missing.status_code == 400
    health = client.get("/api/health").json()
    assert health["crosscheck_configured"] is False
    assert health["data_dir"].endswith("data")
