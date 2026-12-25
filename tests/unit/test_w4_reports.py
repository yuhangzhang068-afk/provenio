"""PW-W4：结果对比、中文报告、复现包与老师站点。"""

from __future__ import annotations

import base64
import hashlib
import io
import json
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from provenio.api.web.app import create_app
from provenio.registry import runs as runs_repo
from provenio.registry.migrations import connect


def _upload(client: TestClient, df: pd.DataFrame, name: str) -> dict:
    body = {
        "filename": name,
        "content_base64": base64.b64encode(df.to_csv(index=False).encode("utf-8")).decode(),
    }
    resp = client.post("/api/datasets", json=body)
    assert resp.status_code == 200, resp.text
    return resp.json()


def _seed_run(
    db_path: Path,
    data_dir: Path,
    dataset: dict,
    *,
    recipe_id: str,
    recipe_name: str,
    params: dict,
    metrics: list[dict],
    methods: str,
) -> int:
    conn = connect(db_path)
    try:
        current = dataset["current"]
        run_id = runs_repo.create_run(
            conn,
            dataset_id=int(dataset["id"]),
            dataset_version_id=int(current["id"]),
            recipe_id=recipe_id,
            recipe_name=recipe_name,
            recipe_version="1",
            params=params,
            input_sha256=str(current["sha256"]),
        )
        run_dir = data_dir / "runs" / str(run_id)
        (run_dir / "tables").mkdir(parents=True)
        (run_dir / "figures").mkdir(parents=True)
        (run_dir / "tables" / "group_summary.csv").write_text(
            "metric,ctrl_mean,treat_mean,p_value\nweight,20.1,24.2,0.003\n"
            "il6,9.1,11.8,0.012\n",
            encoding="utf-8",
        )
        (run_dir / "figures" / "fig_volcano.svg").write_text(
            '<?xml version="1.0" encoding="UTF-8"?><svg xmlns="http://www.w3.org/2000/svg"'
            ' width="100" height="80"><rect width="100" height="80" fill="#fff"/></svg>',
            encoding="utf-8",
        )
        runs_repo.finish_run(
            conn,
            run_id,
            status="ok",
            methods=methods,
            summary=metrics,
            tables=[
                {
                    "name": "group_summary",
                    "rows": 2,
                    "cols": 4,
                    "file": "tables/group_summary.csv",
                }
            ],
            figures=[
                {
                    "name": "volcano",
                    "title": "火山图",
                    "files": {"svg": "figures/fig_volcano.svg"},
                }
            ],
            duration_ms=120,
        )
        runs_repo.add_audit(conn, "analysis_run", run_id, "completed", {"recipe": recipe_id})
        return run_id
    finally:
        conn.close()


@pytest.fixture()
def env(tmp_path: Path):
    app = create_app(tmp_path / "demo.db", data_dir=tmp_path / "data")
    client = TestClient(app)
    rng = np.random.default_rng(7)
    group = np.array(["C"] * 8 + ["T"] * 8)
    df = pd.DataFrame(
        {
            "group": group,
            "weight": np.round(rng.normal(20, 1.2, 16) + (group == "T") * 4, 2),
            "il6": np.round(rng.normal(9, 1.0, 16) + (group == "T") * 3, 2),
        }
    )
    ds = _upload(client, df, "合成_分组表.csv")
    data_dir = tmp_path / "data"
    metrics = [
        {"label": "校正后显著", "value": 2},
        {"label": "检验方法", "value": "Welch t 检验"},
    ]
    run1 = _seed_run(
        tmp_path / "demo.db",
        data_dir,
        ds,
        recipe_id="group_compare",
        recipe_name="分组比较",
        params={"group_col": "group", "value_cols": ["weight", "il6"], "method": "auto"},
        metrics=metrics,
        methods="单因素方差分析：对每组指标做方差齐性检验后选择检验方法。",
    )
    run2 = _seed_run(
        tmp_path / "demo.db",
        data_dir,
        ds,
        recipe_id="group_compare",
        recipe_name="分组比较",
        params={
            "group_col": "group",
            "value_cols": ["weight", "il6"],
            "method": "mannwhitney",
            "correction": "bh",
        },
        metrics=metrics,
        methods="Mann-Whitney U 检验：多重比较用 BH 校正。",
    )
    run3 = _seed_run(
        tmp_path / "demo.db",
        data_dir,
        ds,
        recipe_id="correlation",
        recipe_name="相关与热图",
        params={"value_cols": ["weight", "il6"], "method": "pearson"},
        metrics=[{"label": "相关系数 r", "value": 0.91}],
        methods="Pearson 相关分析：输出相关矩阵与热图。",
    )
    return {
        "client": client,
        "data_dir": data_dir,
        "ds": int(ds["id"]),
        "run1": run1,
        "run2": run2,
        "run3": run3,
    }


def test_report_contains_metrics_methods_tables_and_figures(env):
    client = env["client"]
    resp = client.post(
        "/api/reports",
        json={"title": "体重与炎症分析", "run_ids": [env["run1"], env["run3"]]},
    )
    assert resp.status_code == 200, resp.text
    report = resp.json()
    md = report["content_md"]
    assert report["title"] == "体重与炎症分析"
    assert report["run_ids"] == [env["run1"], env["run3"]]
    assert "# 体重与炎症分析" in md
    assert "分组比较" in md and "相关与热图" in md
    assert "| 指标 | 数值 |" in md
    assert "校正后显著" in md
    assert "单因素方差分析" in md or "检验" in md  # 方法学段落
    assert "group_summary" in md and "|" in md
    assert "figures/fig_" in md and "![" in md
    assert report["share"]["data"] is False

    listed = client.get("/api/reports").json()
    assert listed["count"] == 1 and listed["items"][0]["id"] == report["id"]


def test_report_share_controls_what_is_included(env):
    client = env["client"]
    resp = client.post(
        "/api/reports",
        json={
            "title": "只分享指标",
            "run_ids": [env["run1"]],
            "share": {"metrics": True, "tables": False, "methods": False, "figures": False},
        },
    )
    assert resp.status_code == 200, resp.text
    md = resp.json()["content_md"]
    assert "校正后显著" in md
    assert "figures/fig_" not in md
    assert "group_summary" not in md
    assert "单因素方差分析" not in md


def test_bad_report_requests(env):
    client = env["client"]
    assert client.post("/api/reports", json={"run_ids": []}).status_code == 400
    assert client.post("/api/reports", json={"run_ids": [9999]}).status_code == 400
    assert client.get("/api/reports/9999").status_code == 404


def test_compare_runs_params_metrics_and_recipes(env):
    client = env["client"]
    resp = client.post("/api/compare-runs", json={"run_ids": [env["run1"], env["run2"]]})
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["same_recipe"] is True
    keys = {row["key"] for row in data["param_rows"]}
    assert "method" in keys and "correction" in keys
    labels = [row["label"] for row in data["metric_rows"]]
    assert "校正后显著" in labels
    assert len(data["items"]) == 2

    cross = client.post("/api/compare-runs", json={"run_ids": [env["run1"], env["run3"]]})
    assert cross.status_code == 200
    assert cross.json()["same_recipe"] is False
    missing = client.post("/api/compare-runs", json={"run_ids": [env["run1"], 9999]})
    assert missing.status_code == 400


def test_static_site_crate_and_checksums(env):
    client = env["client"]
    report = client.post(
        "/api/reports",
        json={"title": "给老师的报告", "run_ids": [env["run1"]], "share": {"data": True}},
    ).json()
    rid = report["id"]
    site = client.post(f"/api/reports/{rid}/site")
    assert site.status_code == 200, site.text
    info = site.json()
    site_dir = Path(info["dir"])
    index = (site_dir / "index.html").read_text(encoding="utf-8")
    assert "<!doctype html>" in index
    assert "给老师的报告" in index
    assert "figures/fig_" in index
    assert "导出批注 JSON" in index
    assert (site_dir / "report.md").is_file()
    # 勾选共享原始数据表后才包含 data/ 目录
    data_files = list((site_dir / "data").glob("*")) if (site_dir / "data").exists() else []
    assert data_files and data_files[0].name.endswith(".csv")
    crate = json.loads((site_dir / "ro-crate-metadata.json").read_text(encoding="utf-8"))
    assert crate["@context"].startswith("https://w3id.org/ro/crate/1.1")
    root = next(item for item in crate["@graph"] if item["@id"] == "./")
    assert root["@type"] == "Dataset"
    part_ids = {part["@id"] for part in root["hasPart"]}
    assert "index.html" in part_ids and "report.md" in part_ids
    assert any(pid.startswith("figures/") for pid in part_ids)
    # 校验 checksums.sha256 与文件内容一致
    checksum_lines = (
        (site_dir / "checksums.sha256").read_text(encoding="utf-8").strip().splitlines()
    )
    assert checksum_lines
    for line in checksum_lines:
        digest, rel = line.split("  ", 1)
        actual = hashlib.sha256((site_dir / rel).read_bytes()).hexdigest()
        assert actual == digest, rel
    # 站点经接口可访问
    assert client.get(f"/api/reports/{rid}/site").status_code == 200
    fig_rel = next(iter(sorted(p for p in part_ids if p.startswith("figures/"))))
    fig_resp = client.get(f"/api/reports/{rid}/site/{fig_rel}")
    assert fig_resp.status_code == 200 and "svg" in fig_resp.headers["content-type"]
    # 复现包 zip 内包含站点文件与一致的 sha256
    crate_resp = client.get(f"/api/reports/{rid}/crate")
    assert crate_resp.status_code == 200
    assert crate_resp.headers["content-type"] == "application/zip"
    archive = zipfile.ZipFile(io.BytesIO(crate_resp.content))
    names = archive.namelist()
    assert any(n.endswith("/ro-crate-metadata.json") for n in names)
    assert any(n.endswith("/report.md") for n in names)
    assert any("/figures/" in n for n in names)
    prefix = names[0].split("/")[0]
    for part in root["hasPart"]:
        digest = hashlib.sha256(archive.read(f"{prefix}/{part['@id']}")).hexdigest()
        assert digest == part["sha256"], part["@id"]


def test_annotations_import_dedupe_and_site_embed(env):
    client = env["client"]
    rid = client.post("/api/reports", json={"title": "批注测试", "run_ids": [env["run1"]]}).json()[
        "id"
    ]
    payload = {
        "annotations": [
            {"anchor": "结果表 group_tests", "text": "补充组间两两比较", "author": "老师"}
        ]
    }
    first = client.post(f"/api/reports/{rid}/annotations", json=payload)
    assert first.status_code == 200, first.text
    assert first.json()["count"] == 1
    second = client.post(f"/api/reports/{rid}/annotations", json=payload)
    assert second.json()["count"] == 1  # 重复批注不重复入库
    # 站点端导出的 content 字符串形式也可导入
    as_text = {
        "content": json.dumps(
            {"annotations": [{"anchor": "方法段", "text": "补样本量"}]}, ensure_ascii=False
        )
    }
    third = client.post(f"/api/reports/{rid}/annotations", json=as_text)
    assert third.status_code == 200 and third.json()["count"] == 2
    assert (
        client.post(f"/api/reports/{rid}/annotations", json={"annotations": []}).status_code == 400
    )
    client.post(f"/api/reports/{rid}/site")
    html = client.get(f"/api/reports/{rid}/site").text
    assert "补充组间两两比较" in html and "补样本量" in html
    assert "老师：补样本量" not in html or "老师" in html


def test_report_update_and_delete(env):
    client = env["client"]
    rid = client.post("/api/reports", json={"title": "旧标题", "run_ids": [env["run1"]]}).json()[
        "id"
    ]
    patched = client.patch(
        f"/api/reports/{rid}", json={"title": "新标题", "run_ids": [env["run2"], env["run3"]]}
    )
    assert patched.status_code == 200, patched.text
    body = patched.json()
    assert body["title"] == "新标题" and body["run_ids"] == [env["run2"], env["run3"]]
    assert "# 新标题" in body["content_md"] and "相关与热图" in body["content_md"]
    assert client.delete(f"/api/reports/{rid}").json()["ok"] is True
    assert client.get(f"/api/reports/{rid}").status_code == 404
    assert client.delete(f"/api/reports/{rid}").status_code == 404
