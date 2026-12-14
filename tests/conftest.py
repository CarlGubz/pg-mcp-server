import os
from pathlib import Path

import psycopg
import pytest

DSN = os.getenv("PG_MCP_TEST_DSN", "postgresql://postgres:postgres@localhost:5432/mcpdemo")
SEED = Path(__file__).parent.parent / "examples" / "seed.sql"


@pytest.fixture(scope="session")
def dsn():
    try:
        with psycopg.connect(DSN, connect_timeout=2, autocommit=True) as conn:
            conn.execute(SEED.read_text())
    except psycopg.OperationalError:
        pytest.skip("PostgreSQL not available (set PG_MCP_TEST_DSN)")
    return DSN
