"""Configuration from environment variables."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field


def _csv(name: str, default: str = "") -> set[str]:
    return {v.strip() for v in os.getenv(name, default).split(",") if v.strip()}


@dataclass
class Config:
    dsn: str = field(
        default_factory=lambda: os.getenv("PG_MCP_DSN") or os.getenv("DATABASE_URL", "postgresql://localhost/postgres")
    )
    max_rows: int = field(default_factory=lambda: int(os.getenv("PG_MCP_MAX_ROWS", "200")))
    statement_timeout_ms: int = field(default_factory=lambda: int(os.getenv("PG_MCP_STATEMENT_TIMEOUT_MS", "5000")))
    allowed_schemas: set[str] = field(default_factory=lambda: _csv("PG_MCP_ALLOWED_SCHEMAS", "public"))
    # Columns whose values are masked in every result (regex, case-insensitive)
    redact_pattern: re.Pattern = field(
        default_factory=lambda: re.compile(
            os.getenv("PG_MCP_REDACT_COLUMNS", r"password|passwd|secret|token|api_key|ssn|tin|card_number"),
            re.IGNORECASE,
        )
    )
    # Writes are OFF by default. Turn on with PG_MCP_ALLOW_WRITES=true and list the tables.
    allow_writes: bool = field(default_factory=lambda: os.getenv("PG_MCP_ALLOW_WRITES", "false").lower() == "true")
    writable_tables: set[str] = field(default_factory=lambda: _csv("PG_MCP_WRITABLE_TABLES"))
