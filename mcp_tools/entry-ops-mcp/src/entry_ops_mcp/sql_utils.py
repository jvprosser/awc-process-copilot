"""Identifier checks and SQL literals shared by every pack."""

from __future__ import annotations

import os
import re
from typing import Any

_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_CATALOG_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_-]*$")


def validate_ident(name: str, kind: str = "identifier") -> str:
    if not _IDENT_RE.match(name):
        raise ValueError(f"Invalid {kind}: {name!r}")
    return name


def qualify(schema: str) -> str:
    """Quoted catalog.schema. Schema and table names stay hyphen-free."""
    schema = validate_ident(schema, "database")
    catalog = (os.getenv("TRINO_CATALOG") or "iceberg-base").strip()
    if not _CATALOG_RE.match(catalog):
        raise ValueError(f"Invalid catalog: {catalog!r}")
    return f'"{catalog}"."{schema}"'


def get_agent_ops_schema() -> str:
    """Shared operational schema. Hyphen-free; fail closed on invalid values."""
    schema = (os.environ.get("AGENT_OPS_SCHEMA", "agent_ops").strip() or "agent_ops")
    return validate_ident(schema, "schema")


def sql_quote(value: Any) -> str:
    if value is None:
        return "NULL"
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return str(value)
    text = str(value).replace("'", "''")
    return f"'{text}'"


def coerce_bool(value: Any) -> bool | None:
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    text = str(value).strip().lower()
    if text in {"true", "t", "1", "yes"}:
        return True
    if text in {"false", "f", "0", "no"}:
        return False
    return bool(value)


def sql_bool_truthy(expr: str) -> str:
    """Match Iceberg booleans that SELECT shows as true but ``= TRUE`` misses.

    Hive-written Iceberg booleans may arrive as TRUE, 1, or the strings
    ``true`` / ``1``. ``CAST(... AS STRING)`` covers those encodings.
    """
    return f"UPPER(TRIM(CAST({expr} AS STRING))) IN ('TRUE', '1', 'T')"
