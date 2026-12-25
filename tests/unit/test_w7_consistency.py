"""PW-W7 单元测试：一致性徽标（已核对/已过期）、运行自动入账与文献库接口。"""

from __future__ import annotations

import base64
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from provenio.api.web.app import create_app
from provenio.registry import runs as runs_repo
from provenio.registry.migrations import connect


def _client(tmp_path: Path) -> TestClient:
    app = create_app(tmp_path / "demo.db", data_dir=tmp_path / "data")
    return TestClient(app)


def _upload(client: TestClient, frame: pd.DataFrame, name: str) -> int:
    csv = frame.to_csv(index=False).encode("utf-8")
    resp = client.post(
        "/api/datasets",
        json={
            "filename": name,
            "content_base64": base64.b64encode(csv).decode("ascii"),
            "description": "合成测试表",
        },
    )
    assert resp.status_code == 200, resp.text
    return int(resp.json()["id"])


def _grouped(seed: int = 11) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    return pd.DataFrame(
        {
            "分组": ["Control"] * 10 + ["Model"] * 10,
            "体重": np.concatenate([rng.normal(22, 1.2, 10), rng.normal(27, 1.5, 10)]).round(2),
            "炎症": np.concatenate([rng.normal(3, 0.4, 10), rng.normal(5, 0.5, 10)]).round(2),
        }
    )


def _mini_pdf(path: Path, text: str) -> Path:
    objs = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792]"
        " /Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>",
        "",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET"
    objs[3] = f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream"
    out = "%PDF-1.4\n"
    offsets: list[int] = []
    for index, obj in enumerate(objs, 1):
        offsets.append(len(out))
        out += f"{index} 0 obj\n{obj}\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n"
    for offset in offsets:
        out += f"{offset:010d} 00000 n \n"
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n"
    path.write_bytes(out.encode("latin1"))
    return path


@pytest.mark.unit
def test_consistency_badges_transition_from_verified_to_stale(tmp_path: Path) -> None:
    client = _client(tmp_path)
    frame = _grouped()
    dataset_id = _upload(client, frame, "grouped.csv")
    dataset = client.get(f"/api/datasets/{dataset_id}").json()
    current = dataset["current"]
    conn = connect(tmp_path / "demo.db")
    try:
        run_id = runs_repo.create_run(
            conn,
            dataset_id=dataset_id,
            dataset_version_id=int(current["id"]),
            recipe_id="group_compare",
            recipe_name="分组比较",
            recipe_version="1",
            params={"group_col": "分组"},
            input_sha256=str(current["sha256"]),
        )
        runs_repo.finish_run(conn, run_id, status="ok", methods="t 检验", summary=[])
        runs_repo.add_audit(conn, "analysis_run", run_id, "completed", {"recipe": "group_compare"})
        conn.commit()
    finally:
        conn.close()
    figure_resp = client.post(
        "/api/figures",
        json={
            "source": "chart",
            "dataset_id": dataset_id,
            "title": "分组箱线图",
            "spec": {"chart": "box", "x": "分组", "y": ["体重"]},
        },
    )
    assert figure_resp.status_code == 200, figure_resp.text
    figure_id = int(figure_resp.json()["id"])
    report_resp = client.post("/api/reports", json={"title": "合成报告", "run_ids": [run_id]})
    assert report_resp.status_code == 200, report_resp.text
    report_id = int(report_resp.json()["id"])

    status = client.get("/api/consistency-status")
    assert status.status_code == 200, status.text
    body = status.json()
    assert body["runs"][str(run_id)]["status"] == "verified"
    assert body["runs"][str(run_id)]["label"] == "已核对"
    assert body["runs"][str(run_id)]["audit_logged"] is True
    assert body["datasets"][str(dataset_id)]["status"] == "verified"
    assert body["datasets"][str(dataset_id)]["label"] == "已核对"
    assert body["figures"][str(figure_id)]["status"] == "verified"
    assert body["reports"][str(report_id)]["status"] == "verified"
    assert body["summary"]["stale"] == 0

    # 编辑数据行 → 生成新版本 v2，所有依赖旧版本的结果应变为「已过期」
    edited = frame.copy()
    edited.loc[0, "体重"] = float(edited.loc[0, "体重"]) + 5.0
    rows_resp = client.post(
        f"/api/datasets/{dataset_id}/rows",
        json={
            "columns": list(edited.columns),
            "rows": edited.astype(object).where(edited.notna(), None).values.tolist(),
            "note": "合成改动，触发新版本",
        },
    )
    assert rows_resp.status_code == 200, rows_resp.text
    assert rows_resp.json()["current"]["version_no"] == 2

    stale = client.get("/api/consistency-status").json()
    assert stale["runs"][str(run_id)]["status"] == "stale"
    assert stale["runs"][str(run_id)]["label"] == "已过期"
    assert "v2" in stale["runs"][str(run_id)]["reason"]
    assert stale["runs"][str(run_id)]["audit_logged"] is True
    assert stale["datasets"][str(dataset_id)]["status"] == "stale"
    assert stale["figures"][str(figure_id)]["status"] == "stale"
    assert stale["figures"][str(figure_id)]["label"] == "已过期"
    assert stale["reports"][str(report_id)]["status"] == "stale"
    assert stale["reports"][str(report_id)]["label"] == "已过期"
    assert stale["summary"]["stale"] >= 4


@pytest.mark.unit
def test_consistency_quick_chart_figure_stale_after_new_version(tmp_path: Path) -> None:
    client = _client(tmp_path)
    frame = _grouped(seed=3)
    dataset_id = _upload(client, frame, "quick.csv")
    figure_resp = client.post(
        "/api/figures",
        json={
            "source": "chart",
            "dataset_id": dataset_id,
            "title": "合成箱线图",
            "spec": {"chart": "box", "x": "分组", "y": ["体重"]},
        },
    )
    assert figure_resp.status_code == 200, figure_resp.text
    figure_id = int(figure_resp.json()["id"])
    before = client.get("/api/consistency-status").json()
    assert before["figures"][str(figure_id)]["status"] == "verified"
    assert before["datasets"][str(dataset_id)]["status"] == "verified"

    rows_resp = client.post(
        f"/api/datasets/{dataset_id}/rows",
        json={
            "columns": list(frame.columns),
            "rows": frame.astype(object).values.tolist(),
            "note": "",
        },
    )
    assert rows_resp.status_code == 200, rows_resp.text
    after = client.get("/api/consistency-status").json()
    assert after["figures"][str(figure_id)]["status"] == "stale"
    assert after["figures"][str(figure_id)]["label"] == "已过期"


@pytest.mark.unit
def test_library_empty_import_and_passage_search(tmp_path: Path) -> None:
    client = _client(tmp_path)
    summary = client.get("/api/library/summary").json()
    assert summary["papers"] == 0 and summary["passages"] == 0
    assert client.get("/api/library/papers").json()["count"] == 0
    assert client.get("/api/library/passages").json()["count"] == 0
    assert client.get("/api/library/reading-list").json()["count"] == 0

    bad = client.post("/api/library/import", json={"path": str(tmp_path / "missing.pdf")})
    assert bad.status_code == 400

    pdf = _mini_pdf(tmp_path / "synthetic.pdf", "Synthetic paper about group comparison methods")
    imported = client.post(
        "/api/library/import",
        json={"path": str(pdf), "title": "合成文献一", "corpus": "private"},
    )
    assert imported.status_code == 200, imported.text
    paper = imported.json()
    assert paper["title"] == "合成文献一"
    assert paper["corpus"] == "private"
    after = client.get("/api/library/summary").json()
    assert after["papers"] == 1
    assert after["passages"] >= 1
    assert after["reading_list"] == 1

    hits = client.get("/api/library/passages", params={"query": "group comparison"}).json()
    assert hits["count"] >= 1
    assert "group comparison" in hits["items"][0]["snippet"]
    assert hits["items"][0]["paper_title"] == "合成文献一"

    papers = client.get("/api/library/papers").json()
    assert papers["count"] == 1 and papers["items"][0]["card_id"] == paper["card_id"]
