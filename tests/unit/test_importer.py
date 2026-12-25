"""T1.4 导入器测试（合成夹具：CSV、xlsx、Markdown、审计文档）。"""

from __future__ import annotations

import csv
import json
from pathlib import Path

import pytest
from openpyxl import Workbook

from provenio.registry.importer import import_workspace
from provenio.registry.migrations import init_db


def _build_workspace(root: Path) -> None:
    root.mkdir(parents=True)
    manifest = root / "DELIVERABLE_MANIFEST.csv"
    fields = [
        "freeze_date",
        "category",
        "deliverable",
        "artifact_type",
        "artifact_path",
        "acceptance_status",
        "scope_or_version",
        "exists",
        "size_bytes",
        "sha256",
        "notes",
    ]
    rows = [
        {
            "freeze_date": "2026-10-12",
            "category": "科学要求",
            "deliverable": "D01 合成交付物一",
            "artifact_type": "table",
            "artifact_path": str(root / "03_正式交付入口" / "a.csv"),
            "acceptance_status": "已验收",
            "scope_or_version": "v1",
            "exists": "yes",
            "size_bytes": "12",
            "sha256": "a" * 64,
            "notes": "合成备注",
        },
        {
            "freeze_date": "2026-10-12",
            "category": "科学要求",
            "deliverable": "D02 合成交付物二",
            "artifact_type": "report",
            "artifact_path": str(root / "03_正式交付入口" / "b.md"),
            "acceptance_status": "部分完成",
            "scope_or_version": "v2",
            "exists": "yes",
            "size_bytes": "",
            "sha256": "",
            "notes": "",
        },
    ]
    with manifest.open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)

    nav = root / "分析导航"
    nav.mkdir()
    wb = Workbook()
    ws = wb.active
    ws.title = "总目录"
    ws.append(["数据集", "内容", "类型"])
    ws.append(["合成数据集A", "用于测试", "表"])
    ws.append(["合成数据集B", "用于测试", "图"])
    wb.save(nav / "01_总目录.xlsx")
    wb2 = Workbook()
    ws2 = wb2.active
    ws2.title = "名单与流程"
    ws2.append(["层级", "名单或结果", "方法与软件"])
    ws2.append(["第一层", "合成名单X", "测试方法"])
    wb2.save(nav / "03_名单与分析流程总表.xlsx")

    docs = root / "00_说明与清单"
    docs.mkdir()
    (docs / "合成说明文档_20261211.md").write_text(
        "# 合成说明标题\n\n这是摘要段落。\n\n## 小节\n正文。\n", encoding="utf-8"
    )
    (docs / "无日期文档.md").write_text("没有一级标题的内容。\n", encoding="utf-8")

    (root / "MASTER_STATUS_AUDIT.md").write_text(
        "# 合成状态审计\n\n审计日期：2026-10-12（Asia/Taipei）\n\n结论摘要。\n",
        encoding="utf-8",
    )


@pytest.mark.unit
def test_import_workspace_creates_importer_cards(tmp_path: Path) -> None:
    root = tmp_path / "workspace"
    _build_workspace(root)
    db = init_db(tmp_path / "registry.db")
    result = import_workspace(db, root, project_name="demo")
    assert result["manifest"] == {"created": 2, "updated": 0, "skipped": 0}
    assert result["xlsx"]["01_总目录.xlsx"]["created"] == 2
    assert result["xlsx"]["03_名单与分析流程总表.xlsx"]["created"] == 1
    assert result["markdown"]["created"] == 2
    assert isinstance(result["audit"], int)
    total = db.execute("SELECT COUNT(*) FROM cards").fetchone()[0]
    assert total == 8

    rows = [dict(r) for r in db.execute("SELECT * FROM cards").fetchall()]
    assert all(r["created_by"] == "importer" for r in rows)
    assert all(r["confirmed_by_user"] == 0 for r in rows)

    manifest_card = next(r for r in rows if r["title"] == "D01 合成交付物一")
    extra = json.loads(manifest_card["extra_json"])
    assert extra["acceptance_status"] == "已验收"
    assert extra["sha256"] == "a" * 64
    assert manifest_card["source_path"] == "03_正式交付入口/a.csv"
    assert str(root) not in manifest_card["source_path"]
    assert manifest_card["kind"] == "table"

    md_card = next(r for r in rows if r["title"] == "合成说明标题")
    assert json.loads(md_card["extra_json"])["date"] == "2026-12-11"
    fallback_md = next(r for r in rows if r["title"] == "无日期文档")
    assert json.loads(fallback_md["extra_json"])["date"] is None

    audit_card = next(r for r in rows if r["title"] == "合成状态审计")
    assert json.loads(audit_card["extra_json"])["audit_date"] == "2026-10-12"

    xlsx_card = next(r for r in rows if r["title"] == "合成数据集A")
    xlsx_extra = json.loads(xlsx_card["extra_json"])
    assert xlsx_extra["sheet"] == "总目录"
    assert xlsx_extra["row_data"]["内容"] == "用于测试"

    indexed = db.execute("SELECT COUNT(*) FROM docs_fts").fetchone()[0]
    bigram_indexed = db.execute("SELECT COUNT(*) FROM docs_bigram").fetchone()[0]
    assert indexed == total
    assert bigram_indexed == total


@pytest.mark.unit
def test_reimport_is_idempotent_and_preserves_user_fields(tmp_path: Path) -> None:
    root = tmp_path / "workspace"
    _build_workspace(root)
    db = init_db(tmp_path / "registry.db")
    import_workspace(db, root, project_name="demo")
    card_id = db.execute(
        "SELECT id FROM cards WHERE title='D01 合成交付物一'"
    ).fetchone()[0]
    db.execute(
        "UPDATE cards SET status='final', confirmed_by_user=1 WHERE id=?", (card_id,)
    )
    db.commit()

    again = import_workspace(db, root, project_name="demo")
    assert again["manifest"] == {"created": 0, "updated": 2, "skipped": 0}
    assert db.execute("SELECT COUNT(*) FROM cards").fetchone()[0] == 8
    row = db.execute(
        "SELECT status, confirmed_by_user FROM cards WHERE id=?", (card_id,)
    ).fetchone()
    assert row["status"] == "final"
    assert row["confirmed_by_user"] == 1
