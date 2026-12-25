"""T1.7 CLI 测试（合成工作区）。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from provenio.api.cli import main


@pytest.fixture()
def workspace(tmp_path: Path) -> Path:
    root = tmp_path / "workspace"
    root.mkdir()
    (root / "scripts").mkdir()
    (root / "scripts" / "run.py").write_text("print('ok')\n", encoding="utf-8")
    docs = root / "00_说明与清单"
    docs.mkdir()
    (docs / "notes.md").write_text("# 代谢组说明\n叶片代谢组结果。\n", encoding="utf-8")
    return root


@pytest.mark.unit
def test_cli_scan_search_show_status_link_export(tmp_path: Path, workspace: Path, capsys) -> None:
    db = str(tmp_path / "registry.db")
    assert main(["--db", db, "scan", str(workspace), "--project", "demo"]) == 0
    scan_out = json.loads(capsys.readouterr().out)
    assert scan_out["new"] == 2

    assert main(["--db", db, "import", str(workspace), "--project", "demo"]) == 0
    capsys.readouterr()

    assert main(["--db", db, "search", "代谢组", "--project", "demo", "--json"]) == 0
    results = json.loads(capsys.readouterr().out)
    assert len(results) == 1
    card_id = results[0]["card_id"]

    assert main(["--db", db, "search", "代谢", "--project", "demo"]) == 0
    text = capsys.readouterr().out
    assert "docs_bigram" in text

    assert main(["--db", db, "show", str(card_id), "--json"]) == 0
    card = json.loads(capsys.readouterr().out)
    assert card["title"] == "代谢组说明"

    assert main(["--db", db, "status", "--project", "demo", "--json"]) == 0
    status = json.loads(capsys.readouterr().out)
    assert status["cards_total"] == 1
    assert status["assets_existing"] == 2

    assert main(
        [
            "--db", db, "link",
            "--src-type", "card", "--src-id", str(card_id),
            "--dst-type", "asset", "--dst-id", "1",
            "--rel", "binds_to",
        ]
    ) == 0
    capsys.readouterr()
    assert main(["--db", db, "show", str(card_id), "--provenance"]) == 0
    prov_text = capsys.readouterr().out
    assert "binds_to" in prov_text

    out_json = tmp_path / "export.json"
    assert main(["--db", db, "export", "--out", str(out_json), "--project", "demo"]) == 0
    exported = json.loads(out_json.read_text(encoding="utf-8"))
    assert len(exported["cards"]) == 1
    assert len(exported["links"]) == 1

    assert main(["--db", db, "link", "--src-type", "card", "--src-id", "1",
                 "--dst-type", "card", "--dst-id", "2", "--rel", "bogus"]) == 2


@pytest.mark.unit
def test_cli_reconcile_ingests_inbox_and_proposes_families(
    tmp_path: Path, workspace: Path, capsys
) -> None:
    db = str(tmp_path / "registry.db")
    main(["--db", db, "scan", str(workspace), "--project", "demo"])
    capsys.readouterr()
    inbox_file = tmp_path / "inbox.jsonl"
    payload = {
        "project": "demo",
        "kind": "result",
        "title": "智能体登记结果",
        "summary": "代谢组草稿",
        "status": "unclaimed",
        "source_ref": "agent:1",
    }
    inbox_file.write_text(json.dumps(payload, ensure_ascii=False) + "\n", encoding="utf-8")
    assert main(["--db", db, "reconcile", "--file", str(inbox_file), "--json"]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["ingested"] == 1
    assert result["accepted"] == 1

    assert main(["--db", db, "search", "智能体登记结果", "--project", "demo"]) == 0
    assert "智能体登记结果" in capsys.readouterr().out
