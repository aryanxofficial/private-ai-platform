"""The load scripts, the DDL and the generator's column spec must agree."""

from __future__ import annotations

import re
from pathlib import Path

from autosphere.data.generate import SERVICE_TABLES, TABLES

DB_DIR = Path(__file__).resolve().parents[1] / "db"
COPY_RE = re.compile(r"COPY (\w+\.\w+) \(([^)]*)\) FROM '/seed/(\w+)\.csv'")


def _copies(name: str) -> dict[str, tuple[tuple[str, ...], str]]:
    text = (DB_DIR / name).read_text()
    return {m[1]: (tuple(c.strip() for c in m[2].split(",")), m[3]) for m in COPY_RE.finditer(text)}


def test_every_table_is_loaded_with_matching_columns() -> None:
    loaded = _copies("load_biz.sql") | _copies("load_service.sql")
    assert set(loaded) == set(TABLES)
    for table, (columns, file_stem) in loaded.items():
        assert columns == TABLES[table], table
        assert file_stem == table.replace(".", "_")


def test_service_tables_load_into_service_database_only() -> None:
    assert set(_copies("load_service.sql")) == SERVICE_TABLES
    assert not set(_copies("load_biz.sql")) & SERVICE_TABLES


def test_ddl_declares_every_loaded_column() -> None:
    ddl = (DB_DIR / "biz_schema.sql").read_text() + (DB_DIR / "service_schema.sql").read_text()
    for table, columns in TABLES.items():
        body = re.search(rf"CREATE TABLE {re.escape(table)} \((.*?)\n\);", ddl, re.S)
        assert body, f"missing DDL for {table}"
        declared = re.findall(r"^\s{4}(\w+)\s", body[1], re.M)
        assert [c for c in declared if c != "PRIMARY"] == list(columns), table


def test_readonly_role_is_granted_views_only() -> None:
    grants = (DB_DIR / "grants_biz.sql").read_text()
    granted = re.findall(r"(\w+\.\w+)", grants.split("GRANT SELECT ON", 1)[1])
    assert granted, "no SELECT grants found"
    assert all(rel.split(".")[1].startswith("v_") for rel in granted)
    for forbidden in ("INSERT", "UPDATE", "DELETE", "ALL"):
        assert forbidden not in grants
