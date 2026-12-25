"""S3-W11 单元测试：gate 探测与占位、合成数据、运行级 crosscheck、公开数据集登记接口。"""

from __future__ import annotations

import json
import stat
from pathlib import Path

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from provenio.adapters import omicsflow_gate
from provenio.api import datasets_ops, run_checks
from provenio.api.web.app import create_app
from provenio.registry import runs as runs_repo
from provenio.registry.migrations import init_db

FAKE_CROSSCHECK = '''
import csv, json, sys
pack = sys.argv[2]
out = sys.argv[sys.argv.index("--out") + 1]
claims = json.load(open(pack + "/claims.json", encoding="utf-8"))["claims"]
rows = {}
with open(pack + "/data/t0001.csv", encoding="utf-8") as handle:
    for row in csv.DictReader(handle):
        rows[(row["__row__"], "B")] = float(row["B"])
results = []
for claim in claims:
    params = claim["params"]
    expected = float(params["expected"])
    actual = rows.get((params["where"]["__row__"], params["column"]))
    ok = actual is not None and abs(actual - expected) <= params.get("tol", 0.0) + 1e-9
    verdict = "VERIFIED" if ok else "REFUTED"
    results.append({"id": claim["id"], "kind": claim["kind"], "verdict": verdict,
                    "evidence": {"expected": expected, "actual": actual, "tol": 0.0},
                    "detail": "matches" if ok else "value mismatch"})
verified = sum(1 for item in results if item["verdict"] == "VERIFIED")
json.dump({"schema": "fake", "pack_sha256": "fake",
           "summary": {"total": len(results), "verified": verified,
                       "refuted": len(results) - verified},
           "results": results}, open(out, "w", encoding="utf-8"))
sys.exit(0 if verified == len(results) else 1)
'''


def _fake_crosscheck_root(root: Path) -> Path:
    pkg = root / "crosscheck"
    pkg.mkdir(parents=True, exist_ok=True)
    (pkg / "__init__.py").write_text("", encoding="utf-8")
    (pkg / "__main__.py").write_text(FAKE_CROSSCHECK, encoding="utf-8")
    return root


def _ready_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "fake_omicsflow"
    datasets = repo / "omicsflow" / "datasets"
    datasets.mkdir(parents=True)
    (datasets / "gate_registry.json").write_text(
        json.dumps(
            {
                "datasets": [
                    {
                        "id": "gate-demo",
                        "name": "Gate 示例公开数据",
                        "organism": "Mus musculus",
                        "samples": 12,
                        "files": {"counts": "counts.tsv", "design": "design.tsv"},
                    }
                ]
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    exe = repo / ".venv" / "bin" / "omicsflow"
    exe.parent.mkdir(parents=True)
    exe.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    exe.chmod(exe.stat().st_mode | stat.S_IXUSR)
    return repo


@pytest.mark.unit
def test_gate_catalog_ready_uses_registry_when_command_supported(tmp_path: Path) -> None:
    repo = _ready_repo(tmp_path)
    catalog = omicsflow_gate.catalog(repo=repo)
    assert catalog["ready"] is True
    assert catalog["source"] == "omicsflow_gate"
    assert catalog["placeholder"] is False
    item = catalog["items"][0]
    assert item["id"] == "gate-demo"
    assert item["name"] == "Gate 示例公开数据"
    assert item["files"] == [
        {"role": "counts", "path": "counts.tsv"},
        {"role": "design", "path": "design.tsv"},
    ]
    assert ("/Use" "rs/") not in json.dumps(catalog, ensure_ascii=False)


@pytest.mark.unit
def test_gate_catalog_not_ready_falls_back_to_labeled_placeholder(tmp_path: Path) -> None:
    repo = tmp_path / "missing_omicsflow"
    repo.mkdir()
    (repo / "omicsflow").mkdir()
    catalog = omicsflow_gate.catalog(repo=repo, executable=str(tmp_path / "no-such-bin"))
    assert catalog["ready"] is False
    assert catalog["source"] == "synthetic_placeholder"
    assert catalog["placeholder"] is True
    assert "gate_registry.json" in catalog["reason"]
    item = catalog["items"][0]
    assert item["placeholder"] is True
    assert item["kind"] == "synthetic_placeholder"
    assert "合成占位" in item["name"]
    assert item["not_ready_reason"]


@pytest.mark.unit
def test_parse_gate_registry_accepts_list_and_rejects_bad_root() -> None:
    items = omicsflow_gate.parse_gate_registry([{"dataset_id": "x", "title": "X 数据"}])
    assert len(items) == 1
    assert items[0]["id"] == "x"
    assert items[0]["name"] == "X 数据"
    assert items[0]["placeholder"] is False
    with pytest.raises(omicsflow_gate.GateError):
        omicsflow_gate.parse_gate_registry({"bad": 1})


@pytest.mark.unit
def test_placeholder_tables_are_deterministic_and_have_expected_signal() -> None:
    counts, design = omicsflow_gate.build_placeholder_tables()
    counts_again, _ = omicsflow_gate.build_placeholder_tables()
    assert counts.shape == (24, 7)
    assert list(counts.columns)[0] == "gene_id"
    assert list(design.columns) == ["sample", "group"]
    assert design["group"].value_counts().to_dict() == {"Control": 3, "Treat": 3}
    assert counts.equals(counts_again)
    treated_mean = counts[["Treat_1", "Treat_2", "Treat_3"]].mean(axis=1)
    control_mean = counts[["Control_1", "Control_2", "Control_3"]].mean(axis=1)
    ratio = treated_mean / control_mean
    assert (ratio.iloc[:3] > 3).all()
    assert (ratio.iloc[3:6] < 0.5).all()


def _make_fake_run(tmp_path: Path):
    conn = init_db(tmp_path / "registry.db")
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    ds = datasets_ops.register_bytes(
        conn,
        data_dir,
        filename="counts.csv",
        data=b"gene_id,C1,C2,T1,T2\nG1,10,12,90,95\n",
        name="合成输入",
    )
    run_id = runs_repo.create_run(
        conn,
        dataset_id=int(ds["id"]),
        dataset_version_id=None,
        recipe_id="differential",
        recipe_name="差异分析",
        recipe_version="1",
        params={"sample_cols": ["C1", "C2", "T1", "T2"], "alpha": 0.05},
        input_sha256="0" * 64,
    )
    run_dir = data_dir / "runs" / str(run_id) / "tables"
    run_dir.mkdir(parents=True)
    frame = pd.DataFrame(
        {
            "gene_id": ["G1", "G2", "G3", "G4", "G5"],
            "log2FoldChange": [2.0, -1.5, 0.1, 3.0, -0.2],
            "padj": [0.001, 0.004, 0.5, 0.2, 0.8],
        }
    )
    frame.to_csv(run_dir / "differential_all.csv", index=False)
    runs_repo.finish_run(
        conn,
        run_id,
        status="ok",
        methods="方法",
        summary=[
            {"label": "基因数", "value": "5"},
            {"label": "样本数", "value": "4"},
            {"label": "显著（padj < 0.05）", "value": "2"},
            {"label": "上调 / 下调", "value": "1 / 1"},
        ],
        tables=[
            {
                "name": "differential_all",
                "file": "tables/differential_all.csv",
                "rows": 5,
                "cols": 3,
            }
        ],
        duration_ms=12,
    )
    return conn, data_dir, run_id


@pytest.mark.unit
def test_check_run_verifies_and_detects_mismatch(tmp_path: Path) -> None:
    conn, data_dir, run_id = _make_fake_run(tmp_path)
    root = _fake_crosscheck_root(tmp_path / "cc")
    ok = run_checks.check_run(conn, data_dir, run_id, crosscheck_root=root)
    assert ok["status"] == "verified"
    assert (ok["verified"], ok["total"]) == (6, 6)
    assert all(item["verdict"] == "VERIFIED" for item in ok["detail"]["claims"])

    run = runs_repo.get_run(conn, run_id)
    summary = run["summary"]
    for item in summary:
        if item["label"].startswith("显著"):
            item["value"] = "9"
    runs_repo.finish_run(
        conn,
        run_id,
        status="ok",
        methods="方法",
        summary=summary,
        tables=run["tables"],
    )
    bad = run_checks.check_run(conn, data_dir, run_id, crosscheck_root=root)
    assert bad["status"] == "mismatch"
    assert bad["verified"] == 5
    refused = [c for c in bad["detail"]["claims"] if c["verdict"] == "REFUTED"]
    assert len(refused) == 1
    assert refused[0]["expected"] == 9.0 and refused[0]["actual"] == 2.0


@pytest.mark.unit
def test_check_run_marks_unavailable_when_crosscheck_cannot_start(tmp_path: Path) -> None:
    conn, data_dir, run_id = _make_fake_run(tmp_path)
    result = run_checks.check_run(
        conn, data_dir, run_id, crosscheck_root=tmp_path / "cc", python="/no/such/python"
    )
    assert result["status"] == "unavailable"
    assert result["verified"] == 0


@pytest.mark.unit
def test_public_dataset_register_endpoint_returns_labeled_placeholder(tmp_path: Path) -> None:
    root = tmp_path / "app"
    (root / "data").mkdir(parents=True)
    empty_repo = tmp_path / "empty_repo"
    empty_repo.mkdir()
    app = create_app(root / "db.sqlite", scan_config=root / "cfg.yaml", data_dir=root / "data")
    # 用默认探测（当前 OmicsFlow 未就绪）验证占位登记；调用真实目录不访问网络
    client = TestClient(app)
    catalog = client.get("/api/public-datasets").json()
    assert catalog["count"] >= 1
    item = catalog["items"][0]
    if item["placeholder"]:
        reg = client.post(f"/api/public-datasets/{item['id']}/register")
        assert reg.status_code == 200
        body = reg.json()
        assert body["placeholder"] is True
        assert "合成占位" in body["label"]
        assert body["dataset_id"] != body["design_dataset_id"]
        again = client.get("/api/public-datasets").json()
        assert again["items"][0]["registered_counts_id"] == body["dataset_id"]
        datasets = client.get("/api/datasets").json()
        names = [d["name"] for d in datasets["items"]]
        assert any("合成占位" in name for name in names)
    else:
        pytest.skip("OmicsFlow gate 已就绪，占位登记用例不适用")
