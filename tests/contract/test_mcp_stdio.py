"""T1.8 契约测试：隔离环境下通过 stdio 启动 MCP 服务并列工具/调用状态工具。"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

import pytest
from mcp.client.session import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

from provenio.registry.migrations import init_db


@pytest.mark.contract
def test_stdio_server_lists_tools_and_calls_status(tmp_path: Path) -> None:
    db = tmp_path / "registry.db"
    conn = init_db(db)
    conn.execute(
        "INSERT INTO projects(name, created_at) VALUES ('demo', '2026-01-01T00:00:00+00:00')"
    )
    conn.commit()
    conn.close()

    async def run():
        params = StdioServerParameters(
            command=sys.executable,
            args=["-m", "provenio.api.mcp_server", "--db", str(db)],
        )
        async with stdio_client(params) as (read_stream, write_stream):
            async with ClientSession(read_stream, write_stream) as session:
                await session.initialize()
                tools = await session.list_tools()
                names = {t.name for t in tools.tools}
                res = await session.call_tool("status_of", {"project": "demo"})
                return names, res

    names, res = asyncio.run(run())
    assert {
        "search",
        "find_result",
        "get_card",
        "provenance",
        "list_recent",
        "status_of",
        "register_card",
        "link",
    } <= names
    assert res.is_error is False
    payload = json.loads(res.content[0].text)
    assert payload["cards_total"] == 0
    assert payload["offline_volumes"] == 0
