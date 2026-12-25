"""T1.12 来源绑定测试：数字提取、来源指针校验与未核验标记。"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from provenio.api.cli import main as cli_main
from provenio.api.mcp_server import create_server
from provenio.registry.bindings import extract_numbers, is_valid_pointer, pointer_location
from provenio.registry.migrations import init_db
from provenio.registry.queries import get_card
from provenio.registry.repository import upsert_card


@pytest.fixture()
def conn(tmp_path: Path):
    db = init_db(tmp_path / "registry.db")
    pid = int(
        db.execute(
            "INSERT INTO projects(name, created_at) VALUES ('demo', '2026-01-01T00:00:00+00:00')"
        ).lastrowid
    )
    db.commit()
    yield db, pid, tmp_path / "registry.db"
    db.close()


@pytest.mark.unit
def test_extract_numbers_and_pointer_validation() -> None:
    numbers = extract_numbers("结果 p=0.05，n=46，D01 与 V17 不算，0.72 也未绑定")
    values = [n["value"] for n in numbers]
    assert values == ["0.05", "46", "0.72"]
    assert is_valid_pointer({"path": "tables/x.csv", "locator": "row 3, col p"})
    assert is_valid_pointer({"table": "5.1-1"})
    assert is_valid_pointer({"ledger_file": "ledger.sqlite", "event_hash": "abc123"})
    assert not is_valid_pointer({"path": "tables/x.csv"})
    assert not is_valid_pointer(None)
    assert pointer_location({"path": "a.csv", "locator": "line 3"}) == "a.csv#line 3"
    assert pointer_location({"table": "5.1-1"}) == "table:5.1-1"
    assert pointer_location({"ledger_file": "l.sqlite", "event_hash": "h1"}) == "ledger:l.sqlite:h1"


@pytest.mark.unit
def test_upsert_binds_valid_sources_and_marks_missing_unverified(conn) -> None:
    db, pid, _ = conn
    summary = "结果 p=0.05，n=46，R2=0.72，表号 5.1"
    sources = {
        "0.05": {"path": "tables/result.csv", "locator": "row 3, col p"},
        "46": {"table": "5.1-1"},
        "0.72": {"path": "tables/result.csv"},  # 缺位置，无效
    }
    card_id = upsert_card(
        db,
        pid,
        kind="result",
        title="带数字的结论卡",
        summary=summary,
        status="final",
        created_by="cli",
        source_ref="cli:1",
        number_sources=sources,
    )
    card = get_card(db, card_id)
    by_value = {}
    for num in card["numbers"]:
        by_value.setdefault(num["value_text"], []).append(num)
    assert set(by_value) == {"0.05", "46", "0.72", "5.1"}
    assert by_value["0.05"][0]["verified"] == 1
    assert by_value["0.05"][0]["source_pointer"]["path"] == "tables/result.csv"
    assert by_value["46"][0]["verified"] == 1
    assert by_value["46"][0]["source_pointer"]["table"] == "5.1-1"
    assert by_value["0.72"][0]["verified"] == 0
    assert by_value["5.1"][0]["verified"] == 0


def _parse_mcp(result):
    assert result.is_error is False
    structured = result.structured_content
    if isinstance(structured, dict) and isinstance(structured.get("result"), list):
        return structured["result"]
    return json.loads(result.content[0].text)


@pytest.mark.unit
def test_mcp_register_and_get_card_return_number_sources(conn) -> None:
    db, pid, db_path = conn
    server = create_server(db_path)
    reg = _parse_mcp(
        asyncio.run(
            server.call_tool(
                "register_card",
                {
                    "project": "demo",
                    "title": "MCP 数字卡",
                    "summary": "p=0.05，N=46",
                    "status": "final",
                    "sources": {"0.05": {"path": "a.csv", "locator": "cell C3"}},
                },
            )
        )
    )
    card_id = reg["card_id"]
    numbers = reg["card"]["numbers"]
    assert len(numbers) == 2
    states = {n["value_text"]: n["verified"] for n in numbers}
    assert states == {"0.05": 1, "46": 0}

    fetched = _parse_mcp(asyncio.run(server.call_tool("get_card", {"card_id": card_id})))
    assert {n["value_text"]: n["verified"] for n in fetched["numbers"]} == {
        "0.05": 1,
        "46": 0,
    }
    assert fetched["numbers"][0]["source_pointer"]["locator"] == "cell C3"


@pytest.mark.unit
def test_cli_register_with_sources_json(conn, capsys) -> None:
    db, pid, db_path = conn
    assert cli_main(
        [
            "--db", str(db_path),
            "register", "CLI 数字卡",
            "--project", "demo",
            "--summary", "n=46，p=0.05",
            "--status", "draft",
            "--sources-json", json.dumps({"46": {"table": "T1"}}, ensure_ascii=False),
            "--json",
        ]
    ) == 0
    card = json.loads(capsys.readouterr().out)
    states = {n["value_text"]: n["verified"] for n in card["numbers"]}
    assert states == {"46": 1, "0.05": 0}


@pytest.mark.unit
def test_ten_cards_every_number_is_bound_or_marked_unverified(conn) -> None:
    db, pid, _ = conn
    for i in range(10):
        p_val = f"0.0{i + 1}"
        n_val = str(40 + i)
        summary = f"结果 p={p_val}，n={n_val}"
        sources = {"p": {}}
        if i % 2 == 0:
            sources = {p_val: {"path": f"tables/t{i}.csv", "locator": "row 2, col p"}}
        card_id = upsert_card(
            db,
            pid,
            kind="result",
            title=f"含数字卡片 {i + 1}",
            summary=summary,
            status="final",
            created_by="cli",
            source_ref=f"cli:ten:{i}",
            number_sources=sources,
        )
        numbers = get_card(db, card_id)["numbers"]
        assert len(numbers) == 2
        for num in numbers:
            if i % 2 == 0 and num["value_text"] == p_val:
                assert num["verified"] == 1
                assert num["source_pointer"]["path"] == f"tables/t{i}.csv"
            else:
                assert num["verified"] == 0
                assert num["source_pointer"] is None
