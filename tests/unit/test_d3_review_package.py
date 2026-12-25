"""D3 一键核对与审计包测试：合成稿件、合成结果表、假 crosscheck 命令。"""

from __future__ import annotations

import hashlib
import json
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from provenio.api.web.app import create_app
from provenio.registry.migrations import init_db

MANUSCRIPT = "得到 p = 0.0032，处理组提升 18.5%，另有未溯源效应量 1.25。\n"

FAKE_CROSSCHECK = '''
import json, sys
pack = sys.argv[2]
out = sys.argv[sys.argv.index("--out") + 1]
claims = json.load(open(pack + "/claims.json", encoding="utf-8"))["claims"]
results, verified, refuted = [], 0, 0
for claim in claims:
    expected = claim["params"]["expected"]
    if abs(expected - 18.5) < 1e-9:
        refuted += 1
        verdict, actual, detail = "REFUTED", expected + 0.5, "value differs"
    else:
        verified += 1
        verdict, actual, detail = "VERIFIED", expected, "value matches"
    results.append({"id": claim["id"], "kind": claim["kind"], "verdict": verdict,
                    "evidence": {"expected": expected, "actual": actual, "tol": 0.0},
                    "detail": detail})
json.dump({"schema": "crosscheck.verify/0.1", "pack_sha256": "fake",
           "summary": {"total": len(claims), "verified": verified, "refuted": refuted,
                       "unverifiable": 0, "invalid": 0},
           "results": results}, open(out, "w", encoding="utf-8"))
sys.exit(1 if refuted else 0)
'''


def _fake_crosscheck(root: Path) -> Path:
    package = root / "fake_crosscheck" / "crosscheck"
    package.mkdir(parents=True)
    (package / "__init__.py").write_text("", encoding="utf-8")
    (package / "__main__.py").write_text(FAKE_CROSSCHECK, encoding="utf-8")
    return root / "fake_crosscheck"


@pytest.fixture()
def workspace(tmp_path: Path) -> dict[str, Path]:
    tables = tmp_path / "结果表"
    tables.mkdir()
    (tables / "统计.csv").write_text("指标,值\np 值,0.0032\n", encoding="utf-8")
    (tables / "丰度.csv").write_text("组别,丰度\n处理组,18.5\n", encoding="utf-8")
    (tables / "分析.py").write_text("print('ok')\n", encoding="utf-8")
    (tables / "输入数据.csv").write_text("id,group\n1,处理组\n", encoding="utf-8")
    manuscript = tmp_path / "稿件.md"
    manuscript.write_text(MANUSCRIPT, encoding="utf-8")
    return {"tables": tables, "manuscript": manuscript, "root": tmp_path}


@pytest.fixture()
def client(workspace: dict[str, Path]) -> TestClient:
    db_path = workspace["root"] / "registry.db"
    init_db(db_path).close()
    app = create_app(
        db_path,
        crosscheck_root=_fake_crosscheck(workspace["root"]),
        work_dir=workspace["root"] / "work",
    )
    return TestClient(app)


def _register(client: TestClient, workspace: dict[str, Path]) -> dict:
    response = client.post(
        "/api/manuscripts",
        json={"path": str(workspace["manuscript"]), "tables_dir": str(workspace["tables"])},
    )
    assert response.status_code == 200, response.text
    return response.json()


def _claim_by_value(manuscript: dict | list[dict], value: str) -> dict:
    claims = manuscript["claims"] if isinstance(manuscript, dict) else manuscript
    for claim in claims:
        if claim["value_text"] == value:
            return claim
    raise AssertionError(f"没有找到数值主张 {value}")


def _confirm(client: TestClient, manuscript: dict, value: str, payload: dict) -> None:
    claim = _claim_by_value(manuscript, value)
    response = client.post(
        f"/api/manuscripts/{manuscript['id']}/claims/{claim['id']}/confirm", json=payload
    )
    assert response.status_code == 200, response.text


def _verify_manifest(package_dir: Path) -> dict:
    manifest = json.loads((package_dir / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["schema"] == "provenio.audit_package/0.1"
    for name, digest in manifest["files"].items():
        assert hashlib.sha256((package_dir / name).read_bytes()).hexdigest() == digest
    return manifest


@pytest.mark.unit
def test_review_without_bindings_skips_crosscheck_and_exports(
    client: TestClient, workspace: dict[str, Path]
) -> None:
    manuscript = _register(client, workspace)
    response = client.post(f"/api/manuscripts/{manuscript['id']}/review")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["schema"] == "provenio.audit_package/0.1"
    assert body["crosscheck"]["status"] == "skipped"
    assert body["required_count"] == 3
    assert body["warning_count"] == 0
    categories = {item["category"] for item in body["findings"]}
    assert {"unbound", "no_source"} <= categories
    assert "数据可得性声明（草稿）" in body["data_availability"]
    assert "尚无已确认绑定的来源表" in body["data_availability"]

    package_dir = Path(body["package_dir"])
    manifest = _verify_manifest(package_dir)
    assert set(manifest["files"]) == {
        "review_report.md",
        "review_report.json",
        "data_availability.md",
        "revision_checklist.md",
    }
    assert len(body["files"]) == 5
    report_md = (package_dir / "review_report.md").read_text(encoding="utf-8")
    assert "稿件核对报告" in report_md
    assert "crosscheck：skipped" in report_md
    checklist = (package_dir / "revision_checklist.md").read_text(encoding="utf-8")
    assert "必改项（3）" in checklist
    stored = json.loads((package_dir / "review_report.json").read_text(encoding="utf-8"))
    assert stored["counts"]["total"] == 3

    download = client.get(body["download_url"])
    assert download.status_code == 200
    assert download.headers["content-type"] == "application/zip"
    assert "audit_package.zip" in download.headers["content-disposition"]
    zip_path = workspace["root"] / "downloaded.zip"
    zip_path.write_bytes(download.content)
    with zipfile.ZipFile(zip_path) as archive:
        names = set(archive.namelist())
        assert names == set(manifest["files"]) | {"manifest.json"}
        assert "必改项（3）" in archive.read("revision_checklist.md").decode("utf-8")


@pytest.mark.unit
def test_review_runs_crosscheck_and_lists_revision_items(
    client: TestClient, workspace: dict[str, Path]
) -> None:
    manuscript = _register(client, workspace)
    _confirm(
        client,
        manuscript,
        "0.0032",
        {
            "table_path": "统计.csv",
            "cell": "B2",
            "script_path": "分析.py",
            "input_paths": ["输入数据.csv"],
        },
    )
    _confirm(client, manuscript, "18.5", {"table_path": "丰度.csv", "cell": "B2"})

    response = client.post(f"/api/manuscripts/{manuscript['id']}/review")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["crosscheck"]["status"] == "completed"
    assert body["crosscheck"]["checked"] == 2
    assert body["crosscheck"]["summary"]["verified"] == 1
    assert body["crosscheck"]["summary"]["refuted"] == 1
    findings = body["findings"]
    mismatch = [item for item in findings if item["category"] == "mismatch"]
    assert len(mismatch) == 1
    assert mismatch[0]["value_text"] == "18.5"
    assert mismatch[0]["severity"] == "required"
    assert any(
        item["category"] == "no_source" and item["value_text"] == "1.25"
        for item in findings
    )
    assert body["required_count"] == 2
    assert "统计.csv" in body["data_availability"]
    assert "丰度.csv" in body["data_availability"]
    assert "分析.py" in body["data_availability"]
    assert "输入数据.csv" in body["data_availability"]
    assert "crosscheck 已核对 2 条" in body["data_availability"]
    assert _claim_by_value(body["claims"], "0.0032")["crosscheck_verdict"] == "VERIFIED"
    assert _claim_by_value(body["claims"], "18.5")["crosscheck_verdict"] == "REFUTED"

    package_dir = Path(body["package_dir"])
    _verify_manifest(package_dir)
    report = json.loads((package_dir / "review_report.json").read_text(encoding="utf-8"))
    assert report["crosscheck"]["status"] == "completed"
    assert any(item["category"] == "mismatch" for item in report["findings"])
    assert "REFUTED" in (package_dir / "review_report.md").read_text(encoding="utf-8")

    manifest = json.loads((package_dir / "manifest.json").read_text(encoding="utf-8"))
    download = client.get(f"/api/manuscripts/{manuscript['id']}/audit-package")
    assert download.status_code == 200
    zip_path = workspace["root"] / "downloaded.zip"
    zip_path.write_bytes(download.content)
    with zipfile.ZipFile(zip_path) as archive:
        assert set(archive.namelist()) == set(manifest["files"]) | {"manifest.json"}


@pytest.mark.unit
def test_review_marks_stale_source_as_required(
    client: TestClient, workspace: dict[str, Path]
) -> None:
    manuscript = _register(client, workspace)
    _confirm(client, manuscript, "0.0032", {"table_path": "统计.csv", "cell": "B2"})
    script = workspace["tables"] / "分析.py"
    script.write_text("print('changed')\n", encoding="utf-8")
    response = client.post(f"/api/manuscripts/{manuscript['id']}/review")
    assert response.status_code == 200, response.text
    body = response.json()
    stale = [item for item in body["findings"] if item["category"] == "stale"]
    assert len(stale) == 0, "未关联脚本时修改脚本不应触发过期"

    # 重新绑定带脚本的来源，再改脚本，一键核对应标出过期。
    _confirm(
        client,
        manuscript,
        "0.0032",
        {"table_path": "统计.csv", "cell": "B2", "script_path": "分析.py"},
    )
    script.write_text("print('changed again')\n", encoding="utf-8")
    response = client.post(f"/api/manuscripts/{manuscript['id']}/review")
    assert response.status_code == 200, response.text
    body = response.json()
    stale = [item for item in body["findings"] if item["category"] == "stale"]
    assert len(stale) == 1
    assert "分析.py" in stale[0]["reason"]
    assert stale[0]["severity"] == "required"
    assert _claim_by_value(body["claims"], "0.0032")["status"] == "stale"


@pytest.mark.unit
def test_audit_package_requires_review_and_manuscript(
    client: TestClient, workspace: dict[str, Path]
) -> None:
    assert client.get("/api/manuscripts/999/audit-package").status_code == 404
    assert client.post("/api/manuscripts/999/review").status_code == 400
    manuscript = _register(client, workspace)
    missing = client.get(f"/api/manuscripts/{manuscript['id']}/audit-package")
    assert missing.status_code == 404
    assert "尚未生成" in missing.json()["detail"]
