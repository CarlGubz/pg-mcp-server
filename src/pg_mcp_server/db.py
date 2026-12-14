"""Database access. Reads run in READ ONLY transactions with a statement timeout."""

from __future__ import annotations

import datetime as dt
import decimal
import json
import sys
import time
import uuid
from typing import Any

import psycopg
from psycopg.rows import dict_row

from pg_mcp_server.config import Config

METADATA_MAX_ROWS = 2000


def _jsonable(v: Any) -> Any:
    if isinstance(v, (dt.date, dt.datetime, dt.time)):
        return v.isoformat()
    if isinstance(v, decimal.Decimal):
        return float(v)
    if isinstance(v, uuid.UUID):
        return str(v)
    if isinstance(v, (bytes, memoryview)):
        return f"<{len(bytes(v))} bytes>"
    if isinstance(v, dt.timedelta):
        return v.total_seconds()
    return v


def audit(event: str, **fields: Any) -> None:
    """JSON-lines audit log on stderr (stdout is reserved for the MCP stdio protocol)."""
    print(
        json.dumps({"ts": dt.datetime.now(dt.UTC).isoformat(), "event": event, **fields}, default=str), file=sys.stderr
    )


class Database:
    def __init__(self, cfg: Config):
        self.cfg = cfg

    def _connect(self) -> psycopg.Connection:
        return psycopg.connect(self.cfg.dsn, row_factory=dict_row, connect_timeout=5)

    def read(self, sql, params: tuple | dict | None = None, limit: int | None = None, metadata: bool = False) -> dict:
        """Run a read query; returns columns, rows (masked), row_count, truncated, elapsed_ms.

        User queries are capped at cfg.max_rows. Catalog (metadata) queries use a separate, larger cap.
        """
        cap = METADATA_MAX_ROWS if metadata else self.cfg.max_rows
        limit = min(limit or cap, cap)
        start = time.perf_counter()
        with self._connect() as conn:
            conn.read_only = True
            with conn.transaction():
                conn.execute(f"SET LOCAL statement_timeout = {int(self.cfg.statement_timeout_ms)}")
                cur = conn.execute(sql, params)
                rows = cur.fetchmany(limit + 1) if cur.description else []
                columns = [d.name for d in cur.description] if cur.description else []
        truncated = len(rows) > limit
        rows = rows[:limit]
        masked = {c for c in columns if self.cfg.redact_pattern.search(c)}
        clean = [{k: ("***" if k in masked else _jsonable(v)) for k, v in r.items()} for r in rows]
        return {
            "columns": columns,
            "rows": clean,
            "row_count": len(clean),
            "truncated": truncated,
            "masked_columns": sorted(masked),
            "elapsed_ms": int((time.perf_counter() - start) * 1000),
        }

    def write(self, sql: str) -> dict:
        start = time.perf_counter()
        with self._connect() as conn, conn.transaction():
            conn.execute(f"SET LOCAL statement_timeout = {int(self.cfg.statement_timeout_ms)}")
            cur = conn.execute(sql)
            affected = cur.rowcount
        return {"rows_affected": affected, "elapsed_ms": int((time.perf_counter() - start) * 1000)}
