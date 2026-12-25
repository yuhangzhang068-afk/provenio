# ruff: noqa: E501
"""个人研究数据台账：只读扫描、问题发现、最新版、来龙去脉与 API。"""

from __future__ import annotations

import os
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from provenio.api import researchhub_ops
from provenio.api.web.app import create_app
from provenio.registry.migrations import init_db


def _write(path: Path, content: str, mtime: float) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    os.utime(path, (mtime, mtime))


@pytest.fixture
def hub_tree(tmp_path: Path) -> Path:
    root = tmp_path / "ResearchHub"
    base = time.time() - 30 * 86400
    # 原始数据与处理后数据（N-12）
    _write(root / "01_原始数据" / "N-12_20260101" / "小鼠体重.csv", "id,weight\n1,23\n2,26\n", base)
    _write(root / "02_处理后" / "N-12_20260101" / "小鼠体重_clean.csv", "id,weight\n1,23\n", base + 86400)
    # 重复文件（内容与 小鼠体重.csv 完全相同，放在另一个目录）
    _write(root / "91_交接包" / "小鼠体重_副本.csv", "id,weight\n1,23\n2,26\n", base + 2 * 86400)
    # 脚本、图件、稿件版本
    _write(root / "03_脚本" / "N-12_plot.py", "print('plot')\n", base + 86400)
    _write(root / "04_图件" / "N-12_20260101" / "图1_体重箱线.png", "FIG1", base + 3 * 86400)
    _write(root / "05_稿件" / "N-12_稿件_初稿_20260101.docx", "draft v1", base + 2 * 86400)
    _write(root / "05_稿件" / "N-12_稿件_终稿_20260110.docx", "final v2", base + 4 * 86400)
    # 数据比图件新 → 图件可能过期；数据也比初稿新，但比终稿旧
    os.utime(root / "01_原始数据" / "N-12_20260101" / "小鼠体重.csv", (base + 5 * 86400, base + 5 * 86400))
    # 行为学版本族：v1 / v2
    _write(root / "04_图件" / "行为学" / "行为学_20260101_v1.png", "B1", base + 86400)
    _write(root / "04_图件" / "行为学" / "行为学_20260201_v2.png", "B2", base + 2 * 86400)
    # 孤儿图件
    _write(root / "04_图件" / "孤立图.png", "LONE", base + 86400)
    # 表 / 分析结果 / 笔记与问答
    _write(root / "07_表格" / "N-12_样本表.csv", "sample,group\nS1,ctrl\n", base + 2 * 86400)
    _write(root / "08_分析结果" / "N-12" / "result_summary.csv", "metric,value\nweight,24.5\n", base + 3 * 86400)
    _write(root / "09_笔记" / "项目备忘.md", "N-12 体重箱线图对应 N-12_稿件_终稿。\n", base + 4 * 86400)
    # 超过哈希上限的大文件
    _write(root / "06_其他" / "大文件.bin", "x" * 200, base + 86400)
    return root


@pytest.mark.unit
def test_scan_is_read_only_and_classifies_with_task_and_dates(hub_tree: Path, tmp_path: Path) -> None:
    conn = init_db(tmp_path / "hub.db")
    before = {str(p.relative_to(hub_tree)): (p.stat().st_mtime, p.read_bytes()) for p in hub_tree.rglob("*") if p.is_file()}
    summary = researchhub_ops.scan_and_store(conn, hub_tree, hash_limit_bytes=128)
    after = {str(p.relative_to(hub_tree)): (p.stat().st_mtime, p.read_bytes()) for p in hub_tree.rglob("*") if p.is_file()}
    assert before == after  # 只读：文件内容与修改时间均未变
    assert summary["stats"]["files_total"] == 14
    assert summary["stats"]["skipped_large"] == 1
    assert summary["stats"]["hashed"] == 13
    assert summary["files_by_category"]["原始数据"] == 1
    assert summary["files_by_category"]["处理后"] == 1
    assert summary["files_by_category"]["表"] == 2
    assert summary["files_by_category"]["分析结果"] == 1
    assert summary["files_by_category"]["笔记与问答"] == 1
    assert summary["files_by_category"]["图"] == 4
    assert summary["files_by_category"]["稿件"] == 2
    assert summary["files_by_category"]["脚本"] == 1
    assert summary["links"] >= 1
    assert summary["findings_by_kind"].get("duplicate", 0) == 1
    assert summary["findings_by_kind"].get("stale_figure", 0) >= 1
    assert summary["findings_by_kind"].get("version_conflict", 0) == 1
    assert summary["findings_by_kind"].get("orphan_file", 0) >= 2

    dup = researchhub_ops.list_findings(conn, kind="duplicate")["items"][0]
    assert "重复文件 ×2" in dup["title"]
    stale = researchhub_ops.list_findings(conn, kind="stale_figure")["items"]
    assert any("图1_体重箱线.png" in item["title"] for item in stale)
    versions = researchhub_ops.list_findings(conn, kind="version_conflict")["items"]
    assert any("稿件版本冲突 ×2" in item["title"] and "终稿" in item["detail"] for item in versions)
    conn.close()


@pytest.mark.unit
def test_links_latest_and_provenance(hub_tree: Path, tmp_path: Path) -> None:
    conn = init_db(tmp_path / "hub.db")
    researchhub_ops.scan_and_store(conn, hub_tree, hash_limit_bytes=4096)
    links = researchhub_ops.list_links(conn)["items"]
    weight_link = next(item for item in links if item["figure_name"] == "图1_体重箱线.png")
    assert weight_link["chapter"] == "结果"
    assert weight_link["data_name"] == "小鼠体重.csv"
    assert weight_link["script_name"] == "N-12_plot.py"
    assert weight_link["manuscript_name"] == "N-12_稿件_终稿_20260110.docx"
    assert weight_link["status"] in ("auto", "confirmed")

    confirmed = researchhub_ops.confirm_link(conn, weight_link["id"], chapter="讨论")
    assert confirmed is not None and confirmed["status"] == "confirmed" and confirmed["chapter"] == "讨论"

    latest = researchhub_ops.latest_versions(conn, "行为学")
    assert latest["latest"]["name"] == "行为学_20260201_v2.png"
    assert [item["name"] for item in latest["ancestors"]] == ["行为学_20260101_v1.png"]

    latest_ms = researchhub_ops.latest_versions(conn, "稿件")
    assert latest_ms["latest"]["name"] == "N-12_稿件_终稿_20260110.docx"
    assert any(item["name"] == "N-12_稿件_初稿_20260101.docx" for item in latest_ms["ancestors"])

    prov = researchhub_ops.provenance(conn, weight_link["figure_file_id"])
    assert prov is not None
    roles = [item["role"] for item in prov["chain"]]
    assert any(role.startswith("稿件章节") for role in roles)
    assert "分析脚本" in roles and "数据源" in roles
    assert any(role.startswith("当前文件") for role in roles)
    conn.close()


@pytest.mark.unit
def test_researchhub_api_end_to_end(hub_tree: Path, tmp_path: Path) -> None:
    app = create_app(tmp_path / "demo.db", data_dir=tmp_path / "data")
    client = TestClient(app)
    empty = client.get("/api/researchhub/overview").json()
    assert empty["scan"] is None

    bad = client.post("/api/researchhub/scan", json={"root": str(tmp_path / "不存在")})
    assert bad.status_code == 400

    resp = client.post("/api/researchhub/scan", json={"root": str(hub_tree)})
    assert resp.status_code == 200, resp.text
    summary = resp.json()
    assert summary["stats"]["files_total"] == 14
    assert summary["findings_by_kind"]["duplicate"] == 1

    overview = client.get("/api/researchhub/overview").json()
    assert overview["scan"]["root_path"] == str(hub_tree.resolve())
    assert overview["links"]["total"] >= 1
    assert any(item["category"] == "图" for item in overview["categories"])

    tree = client.get("/api/researchhub/tree").json()
    assert any(cat["category"] == "图" and cat["dirs"] for cat in tree["categories"])
    files = client.get("/api/researchhub/files", params={"category": "图", "q": "箱线"}).json()
    assert files["total"] == 1
    figure = files["items"][0]

    findings = client.get("/api/researchhub/findings", params={"kind": "stale_figure"}).json()
    assert findings["count"] >= 1
    finding_id = findings["items"][0]["id"]
    verified = client.post(f"/api/researchhub/findings/{finding_id}/verify", json={"verified": True})
    assert verified.status_code == 200 and verified.json()["verified"] == 1
    assert client.post("/api/researchhub/findings/99999/verify", json={"verified": True}).status_code == 404

    links = client.get("/api/researchhub/links").json()
    link = links["items"][0]
    confirm = client.post(f"/api/researchhub/links/{link['id']}/confirm", json={"chapter": "补充材料"})
    assert confirm.status_code == 200 and confirm.json()["status"] == "confirmed"
    assert confirm.json()["chapter"] == "补充材料"

    prov = client.get(f"/api/researchhub/provenance/{figure['id']}").json()
    assert prov["file"]["name"] == "图1_体重箱线.png"
    assert any("当前文件" in item["role"] for item in prov["chain"])

    latest = client.get("/api/researchhub/latest", params={"q": "行为学"}).json()
    assert latest["latest"]["name"] == "行为学_20260201_v2.png"
    assert client.get("/api/researchhub/latest", params={"q": "不存在的关键词"}).json()["latest"] is None
    assert client.get("/api/researchhub/provenance/99999").status_code == 404


def test_hardlinks_dependencies_and_new_extensions(tmp_path: Path) -> None:
    from provenio.api.researchhub_scan import scan_tree

    (tmp_path / "R_library" / "x").mkdir(parents=True)
    (tmp_path / "R_library" / "x" / "a.hpp").write_text("x", encoding="utf-8")
    (tmp_path / "一.csv").write_text("同样内容", encoding="utf-8")
    (tmp_path / "链接.csv").hardlink_to(tmp_path / "一.csv")
    (tmp_path / "模型.rds").write_bytes(b"r")
    (tmp_path / "汇报.pptx").write_bytes(b"p")
    files = {f["name"]: f for f in scan_tree(tmp_path)["files"]}
    assert "a.hpp" not in files
    assert sorted(files[n]["hash_status"] for n in ("一.csv", "链接.csv")) == ["hardlink", "hashed"]
    assert files["模型.rds"]["category"] == "处理后" and files["汇报.pptx"]["category"] == "稿件"
