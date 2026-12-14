"""Static SQL checks run before any query reaches PostgreSQL.

Layer 1 of defense in depth. Layer 2 is the database itself: every read runs in a
READ ONLY transaction with a statement timeout (see db.py). Use a least-privilege
database role as layer 3.
"""

from __future__ import annotations

from dataclasses import dataclass

import sqlglot
from sqlglot import exp

# Functions that read files, sleep, touch the network, or change server state.
DENIED_FUNCTIONS = {
    "pg_sleep", "pg_sleep_for", "pg_sleep_until",
    "pg_read_file", "pg_read_binary_file", "pg_ls_dir", "pg_stat_file",
    "lo_import", "lo_export", "lo_get", "lo_put",
    "dblink", "dblink_exec", "dblink_connect",
    "pg_terminate_backend", "pg_cancel_backend", "pg_reload_conf", "pg_rotate_logfile",
    "set_config", "pg_advisory_lock", "pg_advisory_xact_lock",
    "query_to_xml", "query_to_json", "query_to_xml_and_xmlschema",
}  # fmt: skip

READ_ROOTS = (exp.Select, exp.Union, exp.Intersect, exp.Except)
WRITE_ROOTS = (exp.Insert, exp.Update)


class UnsafeQueryError(ValueError):
    """Raised when a statement is not allowed."""


@dataclass
class CheckedQuery:
    sql: str
    tables: list[str]


def _parse_single(sql: str) -> exp.Expression:
    try:
        statements = [s for s in sqlglot.parse(sql, read="postgres") if s is not None]
    except sqlglot.errors.ParseError as e:
        raise UnsafeQueryError(f"Could not parse SQL: {str(e).splitlines()[0]}") from e
    if len(statements) != 1:
        raise UnsafeQueryError("Send exactly one SQL statement.")
    return statements[0]


def _check_functions(tree: exp.Expression) -> None:
    for fn in tree.find_all(exp.Func):
        name = (fn.name if isinstance(fn, exp.Anonymous) else fn.sql_name()).lower()
        if name in DENIED_FUNCTIONS:
            raise UnsafeQueryError(f"Function not allowed: {name}")


def _tables(tree: exp.Expression) -> list[str]:
    cte_names = {c.alias_or_name for c in tree.find_all(exp.CTE)}
    out = []
    for t in tree.find_all(exp.Table):
        if t.name and t.name not in cte_names:
            out.append(f"{t.db}.{t.name}" if t.db else t.name)
    return sorted(set(out))


def check_read_query(sql: str, allowed_schemas: set[str] | None = None) -> CheckedQuery:
    """Allow a single SELECT (incl. WITH ... SELECT and set operations). Reject everything else."""
    tree = _parse_single(sql)
    if not isinstance(tree, READ_ROOTS):
        raise UnsafeQueryError(f"Only SELECT queries are allowed (got {tree.key.upper()}).")
    if any(isinstance(node, (exp.Insert, exp.Update, exp.Delete, exp.Merge, exp.Create, exp.Drop, exp.Alter))
           for node in tree.walk()):  # fmt: skip
        raise UnsafeQueryError("Data-modifying statements are not allowed inside a SELECT.")
    if tree.args.get("into") is not None:
        raise UnsafeQueryError("SELECT ... INTO is not allowed.")
    if tree.find(exp.Lock) is not None:
        raise UnsafeQueryError("Row locks (FOR UPDATE/SHARE) are not allowed.")
    _check_functions(tree)
    tables = _tables(tree)
    if allowed_schemas:
        for t in tables:
            schema = t.split(".")[0] if "." in t else "public"
            if schema not in allowed_schemas:
                raise UnsafeQueryError(f"Schema not allowed: {schema}")
    return CheckedQuery(sql=sql.strip().rstrip(";"), tables=tables)


def check_write_query(sql: str, allowed_tables: set[str]) -> CheckedQuery:
    """Allow a single INSERT, or an UPDATE with a WHERE clause, on an allow-listed table."""
    tree = _parse_single(sql)
    if not isinstance(tree, WRITE_ROOTS):
        raise UnsafeQueryError("Only INSERT or UPDATE statements are allowed.")
    if isinstance(tree, exp.Update) and tree.args.get("where") is None:
        raise UnsafeQueryError("UPDATE without WHERE is not allowed.")
    _check_functions(tree)
    target = tree.this.find(exp.Table) if not isinstance(tree.this, exp.Table) else tree.this
    name = target.name if target is not None else ""
    if name not in allowed_tables:
        raise UnsafeQueryError(f"Writes to '{name}' are not allowed. Allowed: {sorted(allowed_tables) or 'none'}")
    return CheckedQuery(sql=sql.strip().rstrip(";"), tables=[name])
