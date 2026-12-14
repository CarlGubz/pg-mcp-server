# pg-mcp-server: let AI assistants query PostgreSQL safely

> Teams want to ask Claude, Copilot or Cursor questions about their data, but handing an AI raw database access is risky. This MCP server gives assistants **schema discovery and read-only SQL** with four layers of protection: SQL validation, read-only transactions, row caps with masking, and an audit log.

[Demo video](#) · [PyPI](#) · [Blog post](#)  ← *add your links after publishing*

## Results

| Check | Result |
|---|---|
| Automated tests | 28 passing (unit, integration against PostgreSQL 16, and a real stdio client session) |
| Destructive statements blocked | DELETE, UPDATE, INSERT, DROP, `SELECT … INTO`, `FOR UPDATE`, data-modifying CTEs, multi-statement payloads |
| Dangerous functions blocked | `pg_sleep`, `pg_read_file`, `lo_import`, `dblink`, `set_config`, and more |
| Default row cap | 200 rows per query (configurable) |
| Sensitive columns | Masked automatically (`password`, `token`, `secret`, `ssn`, `tin`, `card_number`, …) |

## What it looks like

> **You:** Which customers ordered the most in November, and what did they buy?
>
> **Claude:** *(calls `list_tables` → `describe_table orders` → `run_query`)* Lakbay Travel Co. placed the largest order: 10 noise-cancelling headsets on Nov 12. Mabuhay Prints ordered 2 monitors and 2 keyboards on Nov 20…

## Architecture

```mermaid
flowchart LR
    A[Claude Desktop / VS Code / Cursor<br/>or your own agent] -- MCP stdio or HTTP --> S[pg-mcp-server]
    S --> G[1. SQL guard<br/>sqlglot parse: single SELECT,<br/>function denylist, schema allowlist]
    G --> T[2. READ ONLY transaction<br/>+ statement_timeout]
    T --> P[(PostgreSQL)]
    P --> M[3. Row cap + column masking]
    M --> S
    S --> L[4. JSON audit log on stderr]
```

Use a least-privilege database role as a fifth layer (`examples/readonly_role.sql`).

## Tools, resources and prompts

| Name | Type | What it does |
|---|---|---|
| `list_tables` | tool | Tables/views in allowed schemas, with estimated rows and comments |
| `describe_table` | tool | Columns, types, defaults, comments, constraints (PK/FK/unique/check), indexes |
| `run_query` | tool | One guarded SELECT; returns columns, rows, `truncated`, `masked_columns`, timing |
| `explain_query` | tool | `EXPLAIN (FORMAT JSON)` plan without running the query |
| `sample_rows` | tool | Up to 20 example rows from a table |
| `execute_write` | tool (opt-in) | One INSERT, or UPDATE with WHERE, on allow-listed tables, **only after `confirm=true`** |
| `schema://overview` | resource | Markdown map of every table and column |
| `analyze_table` | prompt | Starter prompt to explore a table |

All read tools carry MCP annotations `readOnlyHint: true`, so clients can auto-approve them; `execute_write` is marked destructive.

## Quick start

```bash
docker compose up -d db                       # demo database with sample store data
pip install -e .                              # or: pip install pg-mcp-server-safe (after you publish)
export PG_MCP_DSN=postgresql://postgres:postgres@localhost:5432/mcpdemo
pg-mcp-server                                 # stdio; or: pg-mcp-server --http  -> http://localhost:8000/mcp
```

**Claude Desktop**: add to `claude_desktop_config.json` (see `examples/claude_desktop_config.json`):

```json
{
  "mcpServers": {
    "postgres": {
      "command": "pg-mcp-server",
      "env": { "PG_MCP_DSN": "postgresql://postgres:postgres@localhost:5432/mcpdemo" }
    }
  }
}
```

**VS Code**: copy `examples/vscode-mcp.json` to `.vscode/mcp.json`.

**Test interactively** with the MCP Inspector: `npx @modelcontextprotocol/inspector pg-mcp-server`.

## Configuration

| Variable | Default | Purpose |
|---|---|---|
| `PG_MCP_DSN` (or `DATABASE_URL`) | `postgresql://localhost/postgres` | Connection string; use a read-only role |
| `PG_MCP_MAX_ROWS` | `200` | Max rows returned per query |
| `PG_MCP_STATEMENT_TIMEOUT_MS` | `5000` | Per-query timeout |
| `PG_MCP_ALLOWED_SCHEMAS` | `public` | Comma-separated schemas the AI may see |
| `PG_MCP_REDACT_COLUMNS` | `password\|passwd\|secret\|token\|api_key\|ssn\|tin\|card_number` | Regex of column names to mask |
| `PG_MCP_ALLOW_WRITES` | `false` | Register `execute_write` |
| `PG_MCP_WRITABLE_TABLES` | *(empty)* | Tables `execute_write` may touch |

## Security model

1. **Parse, don't regex.** Every query is parsed with sqlglot (PostgreSQL dialect). Only one statement, rooted in SELECT/UNION/INTERSECT/EXCEPT, with no nested writes, no `INTO`, no row locks, no denied functions, and only allowed schemas.
2. **The database enforces it too.** Reads run with `SET TRANSACTION READ ONLY` and a `statement_timeout`, so even a guard bypass cannot write or hang the server.
3. **Least data out.** Results are wrapped in `LIMIT`, capped, and sensitive columns are masked before they reach the model.
4. **Audit everything.** Each call (and each rejection, with the reason) is logged as JSON on stderr; ship it to your log platform.
5. **Writes need two keys.** The operator must enable writes and allow-list tables; the model must show the SQL to the user and call again with `confirm=true`.

## Tests

```bash
pip install -e ".[dev]"
export PG_MCP_TEST_DSN=postgresql://postgres:postgres@localhost:5432/mcpdemo
pytest -q
```

`tests/test_server.py::test_stdio_end_to_end` launches the server as a subprocess and talks to it with the official MCP client, the same way Claude Desktop does.

## Publish to PyPI

1. Pick a unique package name in `pyproject.toml` (`name = ...`).
2. On pypi.org, add a Trusted Publisher for your GitHub repo and the `ci.yml` workflow (environment `pypi`).
3. `git tag v1.0.0 && git push --tags`: CI tests, builds and publishes.
4. Users can then run it with no install: `uvx --from <your-package> pg-mcp-server`.
5. List it in MCP server directories (the official MCP Registry and community lists) and post the demo.

## Design decisions

- **Python + official MCP SDK (v2 `MCPServer`)** for the widest client compatibility and typed tool schemas.
- **sqlglot over regex**: regex filters are easy to bypass (comments, CTEs, casing); a real parser sees the statement tree.
- **Separate caps for metadata vs user queries**: an early version capped catalog queries too and hid tables from the model; caught by tests.
- **Writes off by default**: most teams want analytics, not mutations; opt-in keeps the safe path the easy path.

## Roadmap

- [ ] OAuth for the HTTP transport (remote, multi-user deployments)
- [ ] Per-user row-level security via `SET ROLE`
- [ ] Query cost guard using `EXPLAIN` estimates before execution
- [ ] TypeScript port for npm

## Work with me

I build MCP servers and AI agents that connect safely to company systems: databases, ERPs, CRMs and internal APIs. **[Contact me](#)**: add your portfolio, LinkedIn or email.

## License

MIT
