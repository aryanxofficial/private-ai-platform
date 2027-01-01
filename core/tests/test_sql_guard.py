from __future__ import annotations

import pytest

from byon.tools.sql_guard import UnsafeSqlError, check_tool_sql

ALLOWED = ["inv.v_stock"]


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT a FROM inv.v_stock WHERE b = :b",
        "WITH s AS (SELECT a, b FROM inv.v_stock) SELECT a FROM s WHERE b = :b",
        "SELECT a FROM inv.v_stock WHERE b = :b UNION SELECT a FROM inv.v_stock",
        "SELECT lower(a), count(*) FROM inv.v_stock WHERE b = :b GROUP BY 1",
    ],
)
def test_accepts_safe_selects(sql: str) -> None:
    check_tool_sql(sql, ALLOWED, ["b"])


@pytest.mark.parametrize(
    ("sql", "message"),
    [
        ("SELECT 1 FROM inv.v_stock; DROP TABLE x", "exactly one"),
        ("DELETE FROM inv.v_stock", "must be a SELECT"),
        ("UPDATE inv.v_stock SET a = 1", "must be a SELECT"),
        ("WITH d AS (DELETE FROM inv.v_stock RETURNING *) SELECT * FROM d", "Delete"),
        ("SELECT * FROM inv.v_stock FOR UPDATE", "Lock"),
        ("SELECT * INTO evil FROM inv.v_stock", "Into"),
        ("SELECT pg_read_file('/etc/passwd') FROM inv.v_stock", "pg_read_file"),
        ("SELECT pg_sleep(10) FROM inv.v_stock", "pg_sleep"),
        ("SELECT * FROM dblink('host=x', 'select 1') AS t(a int)", "dblink"),
        ("SELECT set_config('role', 'postgres', false) FROM inv.v_stock", "set_config"),
        ("SELECT current_setting('is_superuser') FROM inv.v_stock", "current_setting"),
        ("SELECT * FROM inv.base_table", "not allowlisted"),
        ("SELECT * FROM pg_catalog.pg_authid", "not allowlisted"),
        ("SELECT * FROM v_stock", "not allowlisted"),
        ("SELECT * FROM generate_series(1, 1000000000)", "table functions"),
        ("SELECT * FROM inv.v_stock WHERE a = :other", "undeclared"),
        ("SELECT * FROM inv.v_stock", "declared but unused"),
        ("SELEC nonsense", "must be a SELECT"),
        ("SELECT (", "parse"),
    ],
)
def test_rejects_unsafe_sql(sql: str, message: str) -> None:
    declared = [] if ":other" in sql else ["b"]
    with pytest.raises(UnsafeSqlError, match=message):
        check_tool_sql(sql, ALLOWED, declared)
