"""PostgreSQL MCP server: safe, read-only database access for AI assistants.

Run:
    pg-mcp-server                 # stdio (Claude Desktop, VS Code, Cursor)
    pg-mcp-server --http          # streamable HTTP on :8000/mcp
"""

from __future__ import annotations

import argparse
from typing import Any

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations

from pg_mcp_server.config import Config
from pg_mcp_server.db import Database, audit
from pg_mcp_server.sql_guard import UnsafeQueryError, check_read_query, check_write_query

READ_ONLY = ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False)

INSTRUCTIONS = """Read-only access to a PostgreSQL database.
Workflow: call list_tables, then describe_table for the tables you need, then run_query with a single SELECT.
Prefer aggregates over pulling many rows. Results are capped and sensitive columns are masked."""


def build_server(cfg: Config | None = None) -> MCPServer:
    cfg = cfg or Config()
    db = Database(cfg)
    schemas = sorted(cfg.allowed_schemas)
    server = MCPServer("postgres", instructions=INSTRUCTIONS, version="1.0.0")

    @server.tool(annotations=READ_ONLY)
    def list_tables() -> dict[str, Any]:
        """List tables and views in the allowed schemas, with estimated row counts and comments."""
        result = db.read(
            """SELECT c.relnamespace::regnamespace::text AS schema, c.relname AS name,
                      CASE c.relkind WHEN 'r' THEN 'table' WHEN 'v' THEN 'view' WHEN 'm' THEN 'materialized view'
                                     WHEN 'p' THEN 'partitioned table' END AS kind,
                      greatest(c.reltuples, 0)::bigint AS estimated_rows,
                      obj_description(c.oid, 'pg_class') AS comment
               FROM pg_class c
               WHERE c.relkind IN ('r', 'v', 'm', 'p') AND c.relnamespace::regnamespace::text = ANY(%s)
               ORDER BY 1, 2""",
            (schemas,),
            metadata=True,
        )
        audit("list_tables", count=result["row_count"])
        return {"tables": result["rows"]}

    @server.tool(annotations=READ_ONLY)
    def describe_table(table: str, schema: str = "public") -> dict[str, Any]:
        """Columns (name, type, nullable, default, comment), primary key, foreign keys and indexes of one table."""
        if schema not in cfg.allowed_schemas:
            raise ToolError(f"Schema not allowed: {schema}")
        cols = db.read(
            """SELECT a.attname AS column, format_type(a.atttypid, a.atttypmod) AS type, NOT a.attnotnull AS nullable,
                      pg_get_expr(d.adbin, d.adrelid) AS default, col_description(a.attrelid, a.attnum) AS comment
               FROM pg_attribute a LEFT JOIN pg_attrdef d ON d.adrelid = a.attrelid AND d.adnum = a.attnum
               WHERE a.attrelid = to_regclass(%s) AND a.attnum > 0 AND NOT a.attisdropped
               ORDER BY a.attnum""",
            (f'"{schema}"."{table}"',),
            metadata=True,
        )["rows"]
        if not cols:
            raise ToolError(f"Table not found: {schema}.{table}")
        constraints = db.read(
            """SELECT conname AS name, CASE contype WHEN 'p' THEN 'primary key' WHEN 'f' THEN 'foreign key'
                      WHEN 'u' THEN 'unique' WHEN 'c' THEN 'check' END AS type, pg_get_constraintdef(oid) AS definition
               FROM pg_constraint WHERE conrelid = to_regclass(%s) ORDER BY contype, conname""",
            (f'"{schema}"."{table}"',),
            metadata=True,
        )["rows"]
        indexes = db.read(
            "SELECT indexname AS name, indexdef AS definition FROM pg_indexes WHERE schemaname = %s AND tablename = %s",
            (schema, table),
            metadata=True,
        )["rows"]
        audit("describe_table", table=f"{schema}.{table}")
        return {"table": f"{schema}.{table}", "columns": cols, "constraints": constraints, "indexes": indexes}

    @server.tool(annotations=READ_ONLY)
    def run_query(sql: str, limit: int = 50) -> dict[str, Any]:
        """Run ONE read-only SELECT and return rows as JSON.

        Rules: a single SELECT / WITH ... SELECT; no writes, DDL, locks or file/network functions.
        Results are capped (`limit`, max set by the server) and sensitive columns are masked.
        """
        try:
            checked = check_read_query(sql, cfg.allowed_schemas)
        except UnsafeQueryError as e:
            audit("run_query_rejected", sql=sql, reason=str(e))
            raise ToolError(str(e)) from e
        cap = max(1, min(limit, cfg.max_rows))
        wrapped = f"SELECT * FROM ({checked.sql}) AS mcp_q LIMIT {cap + 1}"
        result = db.read(wrapped, limit=cap)
        audit("run_query", sql=checked.sql, tables=checked.tables, rows=result["row_count"], ms=result["elapsed_ms"])
        return {"tables": checked.tables, **result}

    @server.tool(annotations=READ_ONLY)
    def explain_query(sql: str) -> dict[str, Any]:
        """Show the PostgreSQL query plan (EXPLAIN, without running the query) to check cost and index use."""
        try:
            checked = check_read_query(sql, cfg.allowed_schemas)
        except UnsafeQueryError as e:
            raise ToolError(str(e)) from e
        plan = db.read(f"EXPLAIN (FORMAT JSON) {checked.sql}")["rows"][0]["QUERY PLAN"]
        audit("explain_query", sql=checked.sql)
        return {"plan": plan}

    @server.tool(annotations=READ_ONLY)
    def sample_rows(table: str, schema: str = "public", n: int = 5) -> dict[str, Any]:
        """Return up to n example rows from a table, to understand its data."""
        if schema not in cfg.allowed_schemas:
            raise ToolError(f"Schema not allowed: {schema}")
        from psycopg import sql as psql

        query = psql.SQL("SELECT * FROM {}.{} LIMIT %s").format(psql.Identifier(schema), psql.Identifier(table))
        audit("sample_rows", table=f"{schema}.{table}")
        return db.read(query, (max(1, min(n, 20)),), limit=20)

    @server.resource("schema://overview", mime_type="text/markdown")
    def schema_overview() -> str:
        """Markdown overview of every table and its columns in the allowed schemas."""
        rows = db.read(
            """SELECT table_schema, table_name, column_name, data_type
               FROM information_schema.columns WHERE table_schema = ANY(%s)
               ORDER BY table_schema, table_name, ordinal_position""",
            (schemas,),
            metadata=True,
        )["rows"]
        lines, current = ["# Database schema"], None
        for r in rows:
            name = f"{r['table_schema']}.{r['table_name']}"
            if name != current:
                lines.append(f"\n## {name}")
                current = name
            lines.append(f"- {r['column_name']}: {r['data_type']}")
        return "\n".join(lines)

    @server.prompt()
    def analyze_table(table: str) -> str:
        """A starter prompt for exploring one table."""
        return (
            f"Explore the table '{table}': describe its columns, show 5 sample rows, then answer three useful "
            "business questions about it with aggregate queries. Explain each query in one sentence."
        )

    if cfg.allow_writes:

        @server.tool(
            annotations=ToolAnnotations(read_only_hint=False, destructive_hint=True, idempotent_hint=False,
                                        open_world_hint=False)
        )  # fmt: skip
        def execute_write(sql: str, confirm: bool = False) -> dict[str, Any]:
            """Run ONE INSERT, or UPDATE with WHERE, on an allow-listed table.

            Ask the user to approve the exact SQL first, then call again with confirm=true.
            """
            try:
                checked = check_write_query(sql, cfg.writable_tables)
            except UnsafeQueryError as e:
                audit("write_rejected", sql=sql, reason=str(e))
                raise ToolError(str(e)) from e
            if not confirm:
                return {"status": "needs_confirmation", "sql": checked.sql,
                        "message": "Show this SQL to the user. Call again with confirm=true only after they approve."}  # fmt: skip
            result = db.write(checked.sql)
            audit("write", sql=checked.sql, rows=result["rows_affected"])
            return {"status": "done", **result}

    return server


def main() -> None:
    parser = argparse.ArgumentParser(description="PostgreSQL MCP server (read-only by default)")
    parser.add_argument("--http", action="store_true", help="serve streamable HTTP instead of stdio")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    server = build_server()
    if args.http:
        server.run(transport="streamable-http", host=args.host, port=args.port)
    else:
        server.run()


if __name__ == "__main__":
    main()
