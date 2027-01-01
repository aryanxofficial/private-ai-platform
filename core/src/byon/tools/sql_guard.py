"""Load-time validation of tool SQL (architecture §6.4).

SQL in tools is written by the deployment engineer, never by the LLM. This guard still
treats it as untrusted, so a review slip can't ship a write, a dangerous function or a
reference to a relation the read-only role shouldn't touch. Runtime protections (read-only
role and transaction, timeout, row cap) apply on top.
"""

from __future__ import annotations

from collections.abc import Collection

import sqlglot
from sqlglot import exp

WRITE_NODES: tuple[type[exp.Expression], ...] = (
    exp.Insert,
    exp.Update,
    exp.Delete,
    exp.Merge,
    exp.Create,
    exp.Drop,
    exp.Alter,
    exp.Command,
    exp.Copy,
    exp.Grant,
    exp.Set,
    exp.Lock,
    exp.Into,
)
DENIED_FUNCTION_PREFIXES = ("pg_", "dblink", "lo_", "txid_", "set_config", "current_setting")
DENIED_FUNCTIONS = frozenset(
    {
        "query_to_xml",
        "query_to_json",
        "table_to_xml",
        "cursor_to_xml",
        "version",
        "inet_server_addr",
    }
)


class UnsafeSqlError(ValueError):
    pass


def _function_name(node: exp.Func) -> str:
    return (node.name if isinstance(node, exp.Anonymous) else node.sql_name()).lower()


def check_tool_sql(
    sql: str, allowed_relations: Collection[str], declared_params: Collection[str]
) -> None:
    try:
        statements = [s for s in sqlglot.parse(sql, read="postgres") if s is not None]
    except sqlglot.errors.ParseError as exc:
        raise UnsafeSqlError(f"does not parse: {exc}") from exc
    if len(statements) != 1:
        raise UnsafeSqlError("must be exactly one statement")
    tree = statements[0]
    if not isinstance(tree, exp.Select | exp.Union):
        raise UnsafeSqlError(f"must be a SELECT, got {type(tree).__name__}")

    for node in tree.walk():
        if isinstance(node, WRITE_NODES):
            raise UnsafeSqlError(f"forbidden construct: {type(node).__name__}")
        if isinstance(node, exp.Func):
            name = _function_name(node)
            if name in DENIED_FUNCTIONS or name.startswith(DENIED_FUNCTION_PREFIXES):
                raise UnsafeSqlError(f"forbidden function: {name}")

    ctes = {cte.alias_or_name for cte in tree.find_all(exp.CTE)}
    allowed = {r.lower() for r in allowed_relations}
    for table in tree.find_all(exp.Table):
        if not isinstance(table.this, exp.Identifier):
            raise UnsafeSqlError(f"table functions are not allowed: {table.sql()}")
        qualified = f"{table.db}.{table.name}".lower() if table.db else table.name.lower()
        if not table.db and qualified in {c.lower() for c in ctes}:
            continue
        if table.catalog or qualified not in allowed:
            raise UnsafeSqlError(f"relation not allowlisted: {table.sql()}")

    used = {p.name for p in tree.find_all(exp.Placeholder)}
    if unknown := used - set(declared_params):
        raise UnsafeSqlError(f"undeclared parameters: {sorted(unknown)}")
    if unused := set(declared_params) - used:
        raise UnsafeSqlError(f"declared but unused parameters: {sorted(unused)}")
