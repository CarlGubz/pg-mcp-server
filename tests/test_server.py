"""Integration tests: real PostgreSQL, real MCP server objects, and a real stdio client."""

import os
import sys

import pytest
from mcp.server.mcpserver.exceptions import ToolError

from pg_mcp_server.config import Config
from pg_mcp_server.server import build_server


@pytest.fixture
def server(dsn, monkeypatch):
    monkeypatch.setenv("PG_MCP_DSN", dsn)
    monkeypatch.setenv("PG_MCP_MAX_ROWS", "3")
    return build_server(Config())


async def test_tools_are_read_only_by_default(server):
    tools = {t.name: t for t in await server.list_tools()}
    assert set(tools) == {"list_tables", "describe_table", "run_query", "explain_query", "sample_rows"}
    assert all(t.annotations.read_only_hint for t in tools.values())


async def test_list_and_describe(server):
    tables = (await server.call_tool("list_tables", {})).structured_content["tables"]
    assert {"customers", "orders", "products"} <= {t["name"] for t in tables}
    desc = (await server.call_tool("describe_table", {"table": "orders"})).structured_content
    assert any(c["type"] == "foreign key" for c in desc["constraints"])


async def test_query_rows_are_capped(server):
    res = (
        await server.call_tool("run_query", {"sql": "SELECT * FROM products ORDER BY id", "limit": 50})
    ).structured_content
    assert res["row_count"] == 3 and res["truncated"] is True


async def test_sensitive_columns_are_masked(server):
    res = (
        await server.call_tool("run_query", {"sql": "SELECT email, password_hash FROM app_users"})
    ).structured_content
    assert all(r["password_hash"] == "***" for r in res["rows"])
    assert res["masked_columns"] == ["password_hash"]


async def test_writes_rejected(server):
    with pytest.raises(ToolError, match="Only SELECT"):
        await server.call_tool("run_query", {"sql": "DELETE FROM customers"})


async def test_explain_and_resource(server):
    plan = (
        await server.call_tool("explain_query", {"sql": "SELECT * FROM orders WHERE customer_id = 2"})
    ).structured_content
    assert "Plan" in plan["plan"][0]
    overview = next(iter(await server.read_resource("schema://overview"))).content
    assert "## public.customers" in overview


async def test_write_tool_requires_opt_in_and_confirmation(dsn, monkeypatch):
    monkeypatch.setenv("PG_MCP_DSN", dsn)
    monkeypatch.setenv("PG_MCP_ALLOW_WRITES", "true")
    monkeypatch.setenv("PG_MCP_WRITABLE_TABLES", "support_notes")
    server = build_server(Config())
    sql = "INSERT INTO support_notes (customer_id, note) VALUES (1, 'Called about invoice')"
    first = (await server.call_tool("execute_write", {"sql": sql})).structured_content
    assert first["status"] == "needs_confirmation"
    done = (await server.call_tool("execute_write", {"sql": sql, "confirm": True})).structured_content
    assert done == {"status": "done", "rows_affected": 1, "elapsed_ms": done["elapsed_ms"]}
    with pytest.raises(ToolError, match="not allowed"):
        await server.call_tool("execute_write", {"sql": "INSERT INTO customers (name) VALUES ('x')", "confirm": True})


async def test_stdio_end_to_end(dsn):
    """Spawn the server as a subprocess and talk MCP over stdio, like Claude Desktop does."""
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    params = StdioServerParameters(
        command=sys.executable, args=["-m", "pg_mcp_server.server"], env={**os.environ, "PG_MCP_DSN": dsn}
    )
    async with stdio_client(params) as (read, write), ClientSession(read, write) as session:
        await session.initialize()
        names = {t.name for t in (await session.list_tools()).tools}
        assert "run_query" in names
        result = await session.call_tool("run_query", {"sql": "SELECT count(*) AS n FROM customers"})
        assert not result.is_error
        assert result.structured_content["rows"][0]["n"] == 5
        bad = await session.call_tool("run_query", {"sql": "DROP TABLE customers"})
        assert bad.is_error
