"""Read-only Trino. DML, DDL, and extra statements are rejected."""

from __future__ import annotations

import os
import re

_ALLOWED = {"select", "with", "show", "describe"}


def validate_readonly_sql(sql: str) -> str:
    stripped = _strip_comments(sql or "").strip()
    if not stripped:
        raise ValueError("SQL is empty")
    if ";" in stripped:
        raise ValueError("SQL must be one statement")
    keyword = stripped.split(None, 1)[0].lower()
    if keyword not in _ALLOWED:
        raise ValueError(f"read-only SQL only, got {keyword}")
    return stripped


def introspect(schema_name: str, table_name: str = "") -> dict:
    if not os.getenv("TRINO_HOST") or not os.getenv("KNOX_JWT"):
        return {"ok": False, "error": "trino is not configured", "offline": True}
    schema = schema_name.strip()
    if not re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", schema):
        return {"ok": False, "error": "invalid schema"}
    table = table_name.strip()
    sql = f'DESCRIBE "{{catalog}}"."{schema}".{table}' if table else f'SHOW TABLES FROM "{{catalog}}"."{schema}"'
    try:
        validate_readonly_sql(sql.replace('"{catalog}"', '"iceberg"'))
    except ValueError as exc:
        return {"ok": False, "error": str(exc)}
    try:
        from trino.auth import JWTAuthentication
        from trino.dbapi import connect
    except ImportError:
        return {"ok": False, "error": "trino client is not installed", "offline": True}
    host = os.environ["TRINO_HOST"]
    conn = connect(
        host=host,
        port=int(os.getenv("TRINO_PORT") or "443"),
        user=os.getenv("TRINO_USER") or "awc",
        catalog=os.getenv("TRINO_CATALOG") or "iceberg-base",
        schema=schema,
        http_scheme=os.getenv("TRINO_HTTP_SCHEME") or "https",
        auth=JWTAuthentication(os.environ["KNOX_JWT"]),
    )
    try:
        cur = conn.cursor()
        cur.execute(sql.replace('"{catalog}"', f'"{os.getenv("TRINO_CATALOG") or "iceberg-base"}"'))
        rows = cur.fetchmany(50)
    finally:
        conn.close()
    decimal = [list(row) for row in rows if any("decimal" in str(cell).lower() for cell in row)]
    return {"ok": True, "rows": [list(row) for row in rows], "decimal_columns": decimal}


def _strip_comments(sql: str) -> str:
    without = re.sub(r"/\*.*?\*/", " ", sql, flags=re.S)
    return "\n".join(line.split("--", 1)[0] for line in without.splitlines())
