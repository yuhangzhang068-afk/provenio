"""T1.8 MCP 工具测试（进程内）。"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from provenio.api.mcp_server import create_server
from provenio.registry.migrations import init_db

EXPECTED_TOOLS = {
    "search",
    "find_result",
    "get_card",
    "provenance",
    "list_recent",
    "status_of",
    "register_card",
    "link",
}


@pytest.fixture()
def server(tmp_path: Path):
    db = tmp_path / "registry.db"
    conn = init_db(db)
    conn.execute(
        "INSERT INTO projects(name, created_at) VALUES ('demo', '2026-01-01T00:00:00+00:00')"
    )
    conn.commit()
    conn.close()
    return create_server(db)


def _call(server, name: str, arguments: dict):
    result = asyncio.run(server.call_tool(name, arguments))
    assert result.is_error is False
    structured = result.structured_content
    if isinstance(structured, dict) and isinstance(structured.get("result"), list):
        return structured["result"]
    return json.loads(result.content[0].text)


@pytest.mark.unit
def test_tool_list_has_eight_tools(server) -> None:
    tools = asyncio.run(server.list_tools())
    assert {t.name for t in tools} == EXPECTED_TOOLS


@pytest.mark.unit
def test_register_search_get_list_recent_and_status(server) -> None:
    reg = _call(
        server,
        "register_card",
        {
            "project": "demo",
            "title": "NOR 结果卡",
            "kind": "result",
            "summary": "代谢组 NOR 数值 0.05",
            "question": "NOR 结果在哪？",
            "status": "final",
        },
    )
    assert reg["registered"] is True
    card_id = reg["card_id"]
    assert reg["card"]["created_by"] == "agent"
    assert reg["card"]["confirmed_by_user"] == 0

    found = _call(server, "search", {"query": "代谢组"})
    assert found and found[0]["card_id"] == card_id

    two_char = _call(server, "search", {"query": "代谢"})
    assert two_char and two_char[0]["matched_table"] == "docs_bigram"

    result = _call(server, "find_result", {"question": "NOR 结果"})
    assert result and result[0]["card_id"] == card_id
    assert "provenance" in result[0]

    card = _call(server, "get_card", {"card_id": card_id})
    assert card["title"] == "NOR 结果卡"
    assert isinstance(card["numbers"], list)

    prov = _call(server, "provenance", {"card_id": card_id})
    assert prov["card"]["id"] == card_id

    recent = _call(server, "list_recent", {"project": "demo", "days": 3650})
    assert len(recent) == 1

    status = _call(server, "status_of", {"project": "demo"})
    assert status["cards_total"] == 1
    assert status["finals"] == 1

    missing = _call(server, "get_card", {"card_id": 99999})
    assert "error" in missing


@pytest.mark.unit
def test_link_is_archive_only_and_idempotent(server) -> None:
    first = _call(
        server,
        "link",
        {
            "src_type": "card",
            "src_id": "1",
            "dst_type": "card",
            "dst_id": "2",
            "rel": "supersedes",
        },
    )
    assert first["linked"] is True
    assert first["duplicate"] is False
    second = _call(
        server,
        "link",
        {
            "src_type": "card",
            "src_id": "1",
            "dst_type": "card",
            "dst_id": "2",
            "rel": "supersedes",
        },
    )
    assert second["duplicate"] is True
    assert second["link_id"] == first["link_id"]
