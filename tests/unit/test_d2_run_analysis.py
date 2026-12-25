"""D2 验收：数据轮廓 → 调 OmicsFlow CLI → 打开交付包（只用合成输入与假命令）。"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from provenio.adapters import omicsflow_modalities
from provenio.api.web.app import create_app

FAKE_AMP_MAIN = '''
import json, sys
from pathlib import Path
args = sys.argv[1:]
out = Path(args[args.index("--out") + 1])
table = Path(args[args.index("--table") + 1])
observations = Path(args[args.index("--observations") + 1])
out.mkdir(parents=True, exist_ok=True)
(out / "amplicon_report.md").write_text(
    "# 合成 16S 报告\\n\\n结果来自假命令。\\n", encoding="utf-8"
)
(out / "amplicon.json").write_text(json.dumps({
    "schema": "omicsflow-amplicon-1",
    "input": {"table": table.name, "observations": observations.name},
}, ensure_ascii=False), encoding="utf-8")
(out / "permanova.tsv").write_text("distance\\tr2\\tp\\nbray\\t0.2\\t0.01\\n", encoding="utf-8")
'''


def _fixture_dir(tmp_path: Path) -> Path:
    root = tmp_path / "public_16s"
    root.mkdir()
    (root / "table.tsv").write_text(
        "feature_id\tS1\tS2\tS3\tS4\n"
        "TaxonA\t10\t12\t3\t4\n"
        "TaxonB\t0\t1\t8\t9\n"
        "TaxonC\t5\t4\t4\t5\n",
        encoding="utf-8",
    )
    (root / "observations.tsv").write_text(
        "sample\tgroup\nS1\tControl\nS2\tControl\nS3\tTreat\nS4\tTreat\n",
        encoding="utf-8",
    )
    return root


@pytest.fixture()
def client(tmp_path: Path) -> TestClient:
    app = create_app(tmp_path / "registry.db", data_dir=tmp_path / "data")
    return TestClient(app)


@pytest.mark.unit
def test_profile_input_reports_dims_groups_and_alignment(tmp_path: Path) -> None:
    root = _fixture_dir(tmp_path)
    profile = omicsflow_modalities.profile_input(root)
    assert profile["ready"] is True
    assert profile["table"] == {"file": "table.tsv", "features": 3, "samples": 4}
    assert profile["observations"]["rows"] == 4
    assert profile["observations"]["group_column"] == "group"
    assert profile["observations"]["groups"] == [
        {"name": "Control", "count": 2},
        {"name": "Treat", "count": 2},
    ]
    assert profile["matched_samples"] == 4
    assert profile["issues"] == []
    assert "sample_ids" not in profile["table"]
    assert "sample_ids" not in profile["observations"]
    assert profile["suggested_modality"] == "microbiome_16s"


@pytest.mark.unit
def test_profile_endpoint_reports_missing_table(tmp_path: Path, client: TestClient) -> None:
    root = tmp_path / "only_obs"
    root.mkdir()
    (root / "observations.tsv").write_text(
        "sample\tgroup\nS1\tA\nS2\tB\n", encoding="utf-8"
    )
    response = client.post("/api/omicsflow/profile", json={"input_path": str(root)})
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["ready"] is False
    assert any("特征表" in issue for issue in body["issues"])
    bad = client.post("/api/omicsflow/profile", json={"input_path": str(root / "missing")})
    assert bad.status_code == 400
    wrong_group = client.post(
        "/api/omicsflow/profile", json={"input_path": str(root), "group_column": "nope"}
    )
    assert wrong_group.status_code == 200
    assert wrong_group.json()["ready"] is False


@pytest.mark.unit
def test_profile_endpoint_rejects_missing_group_column(tmp_path: Path, client: TestClient) -> None:
    root = _fixture_dir(tmp_path)
    response = client.post(
        "/api/omicsflow/profile",
        json={"input_path": str(root), "group_column": "not_here"},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["ready"] is False
    assert any("分组列" in issue for issue in body["issues"])


@pytest.mark.unit
def test_thin_run_amplicon_and_open_delivery_package(
    tmp_path: Path, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _fixture_dir(tmp_path)
    fake = tmp_path / "fake_omicsflow.py"
    fake.write_text(FAKE_AMP_MAIN, encoding="utf-8")
    monkeypatch.setenv(
        "PROVENIO_OMICSFLOW_MICROBIOME_16S_CMD", f"{sys.executable} {fake}"
    )
    response = client.post(
        "/api/omicsflow/run",
        json={
            "modality": "microbiome_16s",
            "input_path": str(root),
            "group_column": "group",
            "gate": None,
        },
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["run_id"] > 0
    package = body["package"]
    assert package["delivery_present"] is False
    assert package["figures"] == []
    assert "--table" in package["command"]
    assert "--observations" in package["command"]
    assert "amplicon_report.md" in package["output_files"]

    info = client.get(f"/api/omicsflow/runs/{body['run_id']}/package").json()
    paths = {item["path"] for item in info["files"]}
    assert {"amplicon_report.md", "amplicon.json", "permanova.tsv"} <= paths
    assert info["report_path"] == "amplicon_report.md"
    assert info["report_url"] == f"/api/omicsflow/runs/{body['run_id']}/report"

    report = client.get(info["report_url"])
    assert report.status_code == 200
    assert "合成 16S 报告" in report.text
    assert report.headers["content-type"].startswith("text/plain")

    file_res = client.get(f"/api/omicsflow/runs/{body['run_id']}/package/amplicon.json")
    assert file_res.status_code == 200
    assert file_res.json()["schema"] == "omicsflow-amplicon-1"

    outside = tmp_path / "outside.txt"
    outside.write_text("secret", encoding="utf-8")
    traversal = client.get(
        f"/api/omicsflow/runs/{body['run_id']}/package/..%2Foutside.txt"
    )
    assert traversal.status_code == 404
    missing = client.get(f"/api/omicsflow/runs/{body['run_id']}/package/absent.txt")
    assert missing.status_code == 404


@pytest.mark.unit
def test_public_sample_endpoint_is_honest_when_missing(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    sample = client.get("/api/omicsflow/public-sample").json()
    assert set(sample) == {"available", "path", "label", "note"}
    monkeypatch.setattr(omicsflow_modalities, "omicsflow_repo", lambda: Path("/no/such/repo"))
    sample = client.get("/api/omicsflow/public-sample").json()
    assert sample["available"] is False
    assert sample["path"] == ""
