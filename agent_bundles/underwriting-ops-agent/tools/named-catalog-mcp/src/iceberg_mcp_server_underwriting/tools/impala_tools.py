"""Impala connectivity (based on cloudera/iceberg-mcp-server; returns columns+rows)."""

from __future__ import annotations

import json
import os
from typing import Any

from named_catalog_mcp.trino_client import normalize_sql

from iceberg_mcp_server_underwriting.tools.sql import validate_ident

READONLY_PREFIXES = frozenset({"select", "show", "describe", "with", "explain"})
DML_PREFIXES = frozenset({"insert", "update", "delete"})


def _env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}



def get_db_connection(schema: str | None = None):
    from named_catalog_mcp.trino_client import connect
    return connect(schema)


def _close(conn) -> None:
    if conn is None:
        return
    try:
        conn.close()
    except Exception:
        pass


def _execute(query: str, params: list | None = None) -> dict[str, Any] | str:
    from named_catalog_mcp.trino_client import run_sql
    try:
        return run_sql(query, params)
    except Exception as exc:
        return f"Error: {exc}"


def execute_query(query: str, params: list | None = None) -> str:
    """Read-only SQL → JSON ``{columns, rows}``. Not registered as an MCP tool."""
    stripped = query.strip().lower()
    if not stripped or stripped.split()[0] not in READONLY_PREFIXES:
        return "Only read-only queries are allowed."
    result = _execute(query, params)
    if isinstance(result, str):
        return result
    return json.dumps(result, default=str)


def execute_dml(statement: str, params: list | None = None) -> str:
    """Allow-listed DML (INSERT/UPDATE/DELETE) for catalog writes only."""
    stripped = statement.strip().lower()
    if not stripped or stripped.split()[0] not in DML_PREFIXES:
        return "Error: only INSERT, UPDATE, and DELETE are allowed"
    result = _execute(statement, params)
    if isinstance(result, str):
        return result
    return json.dumps(result, default=str)



def refresh_table(database: str, table: str) -> None:
    """Trino Iceberg reads the current snapshot. Do not REFRESH or INVALIDATE."""
    return None



def get_schema(database: str | None = None) -> str:
    from named_catalog_mcp.trino_client import show_tables
    try:
        return show_tables(database)
    except Exception as exc:
        return f"Error: {exc}"


def query_rows(query: str, params: list | None = None) -> list[dict[str, Any]]:
    """Execute read-only SQL and return list of row dicts (raises on error)."""
    raw = execute_query(query, params)
    if isinstance(raw, str) and (raw.startswith("Error:") or raw.startswith("Only read-only")):
        raise RuntimeError(raw)
    payload = json.loads(raw)
    columns = payload.get("columns") or []
    rows = payload.get("rows") or []
    out: list[dict[str, Any]] = []
    cols = [str(c).lower() for c in columns]
    for row in rows:
        out.append({cols[i]: row[i] for i in range(min(len(cols), len(row)))})
    return out
