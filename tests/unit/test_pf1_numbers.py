"""PF1 数字溯源测试：合成稿件（md / docx）与合成结果表（csv / xlsx），不读真实数据。"""

from __future__ import annotations

import shutil
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook

from provenio.adapters import binding
from provenio.api import numbers_ops
from provenio.api.web.app import create_app
from provenio.registry.migrations import connect, init_db

MANUSCRIPT_MD = """# 合成稿件

我们在 46 只小鼠中比较两组差异，得到 p = 0.0032。
处理组平均藻类丰度提升 18.5%，对照组为 4.2%。
效应量 d = 1.25，模型 AUC 为 0.87。
"""

FAKE_CROSSCHECK_MAIN = '''
import json
import sys

pack = sys.argv[2]
out = sys.argv[sys.argv.index("--out") + 1]
claims = json.load(open(pack + "/claims.json", encoding="utf-8"))["claims"]
results = []
verified = refuted = 0
for claim in claims:
    expected = claim["params"]["expected"]
    if abs(expected - 18.5) < 1e-9:
        refuted += 1
        results.append({
            "id": claim["id"], "kind": claim["kind"], "verdict": "REFUTED",
            "evidence": {"expected": expected, "actual": expected + 0.5, "tol": 0.0},
            "detail": "value differs",
        })
    else:
        verified += 1
        results.append({
            "id": claim["id"], "kind": claim["kind"], "verdict": "VERIFIED",
            "evidence": {"expected": expected, "actual": expected, "tol": 0.0},
            "detail": "value matches",
        })
json.dump({
    "schema": "crosscheck.verify/0.1", "pack_sha256": "fake",
    "summary": {"total": len(claims), "verified": verified, "refuted": refuted,
                "unverifiable": 0, "invalid": 0},
    "results": results,
}, open(out, "w", encoding="utf-8"))
sys.exit(1 if refuted else 0)
'''


def _write_docx(path: Path, paragraphs: list[str]) -> None:
    body = "".join(
        f"<w:p><w:r><w:t>{text}</w:t></w:r></w:p>" for text in paragraphs
    )
    xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f"<w:body>{body}</w:body></w:document>"
    )
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("word/document.xml", xml)


@pytest.fixture()
def workspace(tmp_path: Path) -> dict[str, Path]:
    tables = tmp_path / "结果表"
    tables.mkdir()
    (tables / "统计.csv").write_text(
        "指标,值,组别\np 值,0.0032,处理组\nAUC,0.87,处理组\n训练样本量,46,处理组\n",
        encoding="utf-8",
    )
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "统计"
    sheet.append(["组别", "丰度"])
    sheet.append(["处理组", 18.5])
    sheet.append(["对照组", 4.2])
    workbook.create_sheet("说明")["A1"] = "合成数据，不是真实结果"
    workbook.save(tables / "丰度.xlsx")
    (tables / "分析.R").write_text("# 合成脚本\nwrite.csv(x, '统计.csv')\n", encoding="utf-8")
    (tables / "输入数据.csv").write_text("id,group,value\n1,处理组,101\n", encoding="utf-8")
    manuscript = tmp_path / "稿件.md"
    manuscript.write_text(MANUSCRIPT_MD, encoding="utf-8")
    docx = tmp_path / "稿件.docx"
    _write_docx(docx, ["p = 0.0032，样本 n = 46。"])
    return {"tables": tables, "manuscript": manuscript, "docx": docx, "root": tmp_path}


def _fake_crosscheck(root: Path) -> Path:
    package = root / "fake_crosscheck" / "crosscheck"
    package.mkdir(parents=True)
    (package / "__init__.py").write_text("", encoding="utf-8")
    (package / "__main__.py").write_text(FAKE_CROSSCHECK_MAIN, encoding="utf-8")
    return root / "fake_crosscheck"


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


def _claim_by_value(manuscript: dict, value: str) -> dict:
    for claim in manuscript["claims"]:
        if claim["value_text"] == value:
            return claim
    raise AssertionError(f"没有找到数值主张 {value}")


@pytest.mark.unit
def test_read_manuscript_md_and_docx(workspace: dict[str, Path]) -> None:
    fmt, text = binding.read_manuscript(workspace["manuscript"])
    assert fmt == "md"
    assert "p = 0.0032" in text
    fmt, text = binding.read_manuscript(workspace["docx"])
    assert fmt == "docx"
    assert "p = 0.0032" in text
    assert "样本 n = 46" in text
    with pytest.raises(ValueError):
        binding.read_manuscript(workspace["root"] / "不存在.pdf")


@pytest.mark.unit
def test_extract_claim_kinds() -> None:
    claims = binding.extract_claims(MANUSCRIPT_MD)
    kinds = {(claim.value, claim.kind) for claim in claims}
    assert ("0.0032", "p_value") in kinds
    assert ("46", "sample_size") in kinds
    assert ("18.5", "percentage") in kinds
    assert ("1.25", "effect_size") in kinds
    assert all(claim.line >= 1 for claim in claims)


@pytest.mark.unit
def test_manuscript_detail_has_clean_line_text_for_multi_number_paragraph(
    workspace: dict[str, Path], client: TestClient
) -> None:
    manuscript = _register(client, workspace)
    claims = manuscript["claims"]
    # 同一行（同一段）里的两个数字共享同一段正文，前端只渲染一次并高亮两个数字。
    multi = [claim for claim in claims if claim["line"] == 3]
    assert {claim["value_text"] for claim in multi} == {"46", "0.0032"}
    assert multi[0]["line_text"] == multi[1]["line_text"]
    assert multi[0]["line_text"].startswith("我们在 46 只小鼠中")
    assert "#" not in multi[0]["line_text"]
    # 标题行的 Markdown 标记不进入 line_text
    assert all("#" not in claim["line_text"] for claim in claims)


@pytest.mark.unit
def test_matching_uses_half_unit_tolerance(tmp_path: Path) -> None:
    root = tmp_path / "t"
    root.mkdir()
    (root / "统计.csv").write_text("指标,值\n效应量,0.003214\n", encoding="utf-8")
    report = binding.bind_report("得到 p = 0.0032。", root)
    assert report["matches"][0]["status"] == "unique"
    candidate = report["matches"][0]["candidates"][0]
    assert candidate["table_path"] == "统计.csv"
    assert candidate["cell"] == "B2"


@pytest.mark.unit
def test_register_manuscript_finds_candidates(
    workspace: dict[str, Path], client: TestClient
) -> None:
    manuscript = _register(client, workspace)
    counts = manuscript["counts"]
    assert counts["total"] == 6
    assert counts["unique"] == 5
    assert counts["no_source"] == 1
    assert counts["ambiguous"] == 0
    claim = _claim_by_value(manuscript, "0.0032")
    assert claim["kind"] == "p_value"
    assert claim["match_status"] == "unique"
    candidate = claim["candidates"][0]
    assert (candidate["table_path"], candidate["sheet"], candidate["cell"]) == (
        "统计.csv",
        None,
        "B2",
    )
    pct = _claim_by_value(manuscript, "18.5")
    assert pct["unit"] == "%"
    xlsx = pct["candidates"][0]
    assert (xlsx["table_path"], xlsx["sheet"], xlsx["cell"]) == ("丰度.xlsx", "统计", "B2")
    assert _claim_by_value(manuscript, "1.25")["match_status"] == "no_source"
    context = manuscript["table_context"]
    assert "分析.R" in context["统计.csv"]["scripts"]
    assert "输入数据.csv" in context["统计.csv"]["inputs"]


@pytest.mark.unit
def test_confirm_records_provenance_and_ledger(
    client: TestClient, workspace: dict[str, Path]
) -> None:
    manuscript = _register(client, workspace)
    claim = _claim_by_value(manuscript, "0.0032")
    base = f"/api/manuscripts/{manuscript['id']}/claims/{claim['id']}"
    response = client.post(
        base + "/confirm",
        json={
            "table_path": "统计.csv",
            "cell": "B2",
            "script_path": "分析.R",
            "input_paths": ["输入数据.csv"],
        },
    )
    assert response.status_code == 200, response.text
    confirmed = response.json()
    assert confirmed["status"] == "confirmed"
    assert confirmed["source_value"] == "0.0032"
    assert {item["role"] for item in confirmed["files"]} == {"table", "script", "input"}
    assert all(item["changed"] is False for item in confirmed["files"])
    assert confirmed["events"][-1]["action"] == "confirm"

    provenance = client.get(base + "/provenance").json()
    assert provenance["source_path"] == "统计.csv"
    assert provenance["source_cell"] == "B2"
    assert provenance["script_path"] == "分析.R"
    assert provenance["input_paths"] == ["输入数据.csv"]

    detail = client.get(f"/api/manuscripts/{manuscript['id']}").json()
    assert detail["counts"]["confirmed"] == 1
    assert detail["counts"]["unbound"] == 5


@pytest.mark.unit
def test_confirm_rejects_non_candidate(client: TestClient, workspace: dict[str, Path]) -> None:
    manuscript = _register(client, workspace)
    claim = _claim_by_value(manuscript, "1.25")
    response = client.post(
        f"/api/manuscripts/{manuscript['id']}/claims/{claim['id']}/confirm",
        json={"table_path": "统计.csv", "cell": "B2"},
    )
    assert response.status_code == 400
    assert "候选" in response.json()["detail"]


@pytest.mark.unit
def test_staleness_on_script_and_table_change(
    client: TestClient, workspace: dict[str, Path]
) -> None:
    manuscript = _register(client, workspace)
    claim = _claim_by_value(manuscript, "0.0032")
    base = f"/api/manuscripts/{manuscript['id']}/claims/{claim['id']}"
    client.post(
        base + "/confirm",
        json={
            "table_path": "统计.csv",
            "cell": "B2",
            "script_path": "分析.R",
            "input_paths": ["输入数据.csv"],
        },
    ).raise_for_status()

    script = workspace["tables"] / "分析.R"
    original_script = script.read_text(encoding="utf-8")
    script.write_text(original_script + "# 改了脚本\n", encoding="utf-8")
    result = client.post(f"/api/manuscripts/{manuscript['id']}/staleness").json()
    assert result["stale_count"] == 1
    assert "分析.R" in result["stale"][0]["reason"]
    assert result["stale"][0]["changed"][0]["role"] == "script"
    detail = client.get(f"/api/manuscripts/{manuscript['id']}").json()
    assert _claim_by_value(detail, "0.0032")["status"] == "stale"

    script.write_text(original_script, encoding="utf-8")
    result = client.post(f"/api/manuscripts/{manuscript['id']}/staleness").json()
    assert result["stale_count"] == 0
    detail = client.get(f"/api/manuscripts/{manuscript['id']}").json()
    assert _claim_by_value(detail, "0.0032")["status"] == "confirmed"

    table = workspace["tables"] / "统计.csv"
    original_table = table.read_text(encoding="utf-8")
    table.write_text(original_table.replace("0.0032", "0.0041"), encoding="utf-8")
    result = client.post(f"/api/manuscripts/{manuscript['id']}/staleness").json()
    assert result["stale_count"] == 1
    assert "统计.csv" in result["stale"][0]["reason"]
    table.write_text(original_table, encoding="utf-8")


@pytest.mark.unit
def test_build_pack_writes_valid_manifest(tmp_path: Path) -> None:
    import hashlib
    import json

    from provenio.adapters.crosscheck import build_pack

    tables = tmp_path / "tables"
    tables.mkdir()
    (tables / "统计.csv").write_text("指标,值\np 值,0.0032\n", encoding="utf-8")
    pack = tmp_path / "pack"
    build_pack(
        "效果为 −0.0032。\n",
        [
            {
                "claim_id": 1,
                "number": 0.0032,
                "tolerance": 0.00005,
                "line": 1,
                "text": "p = 0.0032",
                "table_path": "统计.csv",
                "sheet": None,
                "cell": "B2",
            }
        ],
        tables,
        pack,
    )
    assert "-0.0032" in (pack / "report.md").read_text(encoding="utf-8")
    manifest = json.loads((pack / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["schema"] == "crosscheck.manifest/0.1"
    assert {"report.md", "claims.json", "data/t0001.csv"} <= set(manifest["files"])
    for rel, digest in manifest["files"].items():
        assert hashlib.sha256((pack / rel).read_bytes()).hexdigest() == digest


@pytest.mark.unit
def test_crosscheck_reports_mismatch(client: TestClient, workspace: dict[str, Path]) -> None:
    manuscript = _register(client, workspace)
    for value, payload in (
        ("0.0032", {"table_path": "统计.csv", "cell": "B2"}),
        ("18.5", {"table_path": "丰度.xlsx", "sheet": "统计", "cell": "B2"}),
    ):
        claim = _claim_by_value(manuscript, value)
        client.post(
            f"/api/manuscripts/{manuscript['id']}/claims/{claim['id']}/confirm", json=payload
        ).raise_for_status()

    response = client.post(f"/api/manuscripts/{manuscript['id']}/crosscheck")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["checked"] == 2
    assert body["summary"]["verified"] == 1
    assert body["summary"]["refuted"] == 1
    refuted = [item for item in body["results"] if item["verdict"] == "REFUTED"]
    assert len(refuted) == 1
    assert "18.5" in refuted[0]["detail"] or "实际" in refuted[0]["text"]

    detail = client.get(f"/api/manuscripts/{manuscript['id']}").json()
    pct = _claim_by_value(detail, "18.5")
    assert pct["crosscheck_verdict"] == "REFUTED"
    assert pct["status"] == "confirmed"
    ok = _claim_by_value(detail, "0.0032")
    assert ok["crosscheck_verdict"] == "VERIFIED"

    pending = client.get("/api/pending").json()
    assert pending["counts"]["mismatch"] == 1
    assert pending["counts"]["unbound"] == 4
    actions = {item["action"] for item in pending["items"]}
    assert "resolve_mismatch" in actions


@pytest.mark.unit
def test_crosscheck_unavailable_is_reported(workspace: dict[str, Path]) -> None:
    db_path = workspace["root"] / "registry2.db"
    init_db(db_path).close()
    client = TestClient(
        create_app(
            db_path,
            crosscheck_root=workspace["root"] / "没有这个目录",
            work_dir=workspace["root"] / "work2",
        )
    )
    manuscript = _register(client, workspace)
    claim = _claim_by_value(manuscript, "0.0032")
    client.post(
        f"/api/manuscripts/{manuscript['id']}/claims/{claim['id']}/confirm",
        json={"table_path": "统计.csv", "cell": "B2"},
    ).raise_for_status()
    response = client.post(f"/api/manuscripts/{manuscript['id']}/crosscheck")
    assert response.status_code == 503
    assert "crosscheck 不可用" in response.json()["detail"]


@pytest.mark.unit
def test_unbind_returns_claim_to_unbound(client: TestClient, workspace: dict[str, Path]) -> None:
    manuscript = _register(client, workspace)
    claim = _claim_by_value(manuscript, "0.0032")
    base = f"/api/manuscripts/{manuscript['id']}/claims/{claim['id']}"
    client.post(base + "/confirm", json={"table_path": "统计.csv", "cell": "B2"}).raise_for_status()
    response = client.post(base + "/unbind")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "unbound"
    assert body["source_path"] is None
    assert body["events"][-1]["action"] == "unbind"


@pytest.mark.unit
def test_docx_manuscript_registers(workspace: dict[str, Path], client: TestClient) -> None:
    response = client.post(
        "/api/manuscripts",
        json={"path": str(workspace["docx"]), "tables_dir": str(workspace["tables"])},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    values = {claim["value_text"]: claim for claim in body["claims"]}
    assert "0.0032" in values and "46" in values
    assert values["0.0032"]["match_status"] == "unique"
    assert values["46"]["match_status"] == "unique"


@pytest.mark.unit
def test_reregister_replaces_claims(client: TestClient, workspace: dict[str, Path]) -> None:
    first = _register(client, workspace)
    second = _register(client, workspace)
    assert first["id"] == second["id"]
    assert second["counts"]["total"] == 6
    conn = connect(workspace["root"] / "registry.db")
    try:
        rows = conn.execute("SELECT COUNT(*) FROM manuscript_claims").fetchone()[0]
        assert rows == 6
    finally:
        conn.close()


@pytest.mark.unit
def test_suggest_provenance_lists_scripts_and_inputs(workspace: dict[str, Path]) -> None:
    suggestions = numbers_ops.suggest_provenance(str(workspace["tables"]), "统计.csv")
    assert suggestions["scripts"] == ["分析.R"]
    assert "输入数据.csv" in suggestions["inputs"]
    assert "统计.csv" not in suggestions["inputs"]
    shutil.rmtree(workspace["tables"])  # 清理：确认建议函数只是列文件名，不缓存旧状态
    assert numbers_ops.suggest_provenance(str(workspace["tables"]), "统计.csv") == {
        "scripts": [],
        "inputs": [],
    }