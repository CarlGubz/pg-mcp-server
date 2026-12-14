"""Unit tests for the SQL guard: no database needed."""

import pytest

from pg_mcp_server.sql_guard import UnsafeQueryError, check_read_query, check_write_query

ALLOWED = [
    "SELECT 1",
    "select name, city from customers where segment = 'sme'",
    "WITH big AS (SELECT customer_id, count(*) n FROM orders GROUP BY 1) SELECT * FROM big WHERE n > 1",
    "SELECT id FROM customers UNION SELECT customer_id FROM orders",
    (
        "SELECT c.name, sum(oi.quantity) FROM customers c JOIN orders o ON o.customer_id = c.id "
        "JOIN order_items oi ON oi.order_id = o.id GROUP BY 1"
    ),
    "SELECT * FROM customers;",
]

BLOCKED = [
    ("DELETE FROM customers", "Only SELECT"),
    ("UPDATE customers SET name = 'x'", "Only SELECT"),
    ("DROP TABLE customers", "Only SELECT"),
    ("INSERT INTO customers VALUES (1)", "Only SELECT"),
    ("SELECT 1; DROP TABLE customers", "exactly one"),
    ("SELECT pg_sleep(10)", "pg_sleep"),
    ("SELECT pg_read_file('/etc/passwd')", "pg_read_file"),
    ("SELECT * INTO backup FROM customers", "INTO"),
    ("SELECT * FROM customers FOR UPDATE", "locks"),
    ("WITH d AS (DELETE FROM orders RETURNING *) SELECT * FROM d", "Data-modifying"),
    ("SELECT * FROM pg_catalog.pg_authid", "Schema not allowed"),
    ("SELEC broken", "Could not parse|Only SELECT"),
]


@pytest.mark.parametrize("sql", ALLOWED)
def test_allowed_queries(sql):
    checked = check_read_query(sql, {"public"})
    assert not checked.sql.endswith(";")


@pytest.mark.parametrize("sql,reason", BLOCKED)
def test_blocked_queries(sql, reason):
    with pytest.raises(UnsafeQueryError, match=reason):
        check_read_query(sql, {"public"})


def test_tables_are_reported_without_ctes():
    checked = check_read_query("WITH x AS (SELECT * FROM orders) SELECT * FROM x JOIN customers c ON true", {"public"})
    assert checked.tables == ["customers", "orders"]


def test_write_guard():
    assert check_write_query("INSERT INTO support_notes (customer_id, note) VALUES (1, 'hi')", {"support_notes"})
    with pytest.raises(UnsafeQueryError, match="without WHERE"):
        check_write_query("UPDATE support_notes SET note = 'x'", {"support_notes"})
    with pytest.raises(UnsafeQueryError, match="not allowed"):
        check_write_query("INSERT INTO customers (name) VALUES ('x')", {"support_notes"})
    with pytest.raises(UnsafeQueryError, match="Only INSERT or UPDATE"):
        check_write_query("DELETE FROM support_notes WHERE id = 1", {"support_notes"})
