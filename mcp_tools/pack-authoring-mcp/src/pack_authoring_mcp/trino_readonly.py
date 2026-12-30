"""Read-only Trino. DML, DDL, and extra statements are rejected."""

from __future__ import annotations

import base64
import json
import os
import re
from typing import Any

_ALLOWED = {"select", "with", "show", "describe"}
_STUB = {"1", "true", "yes"}
_PRINCIPAL_CLAIMS = (
    "sub",
    "preferred_username",
    "username",
    "user_name",
    "upn",
    "unique_name",
)
_NO_PRINCIPAL = "Trino auth failed closed: knox_jwt has no principal (user_config.knox_jwt)"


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
    user = session_user(os.environ["KNOX_JWT"])
    conn = connect(
        host=host,
        port=int(os.getenv("TRINO_PORT") or "443"),
        user=user,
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


def _jwt() -> str:
    return (os.getenv("KNOX_JWT") or os.getenv("TRINO_JWT") or "").strip()


def session_user(token: str = "") -> str:
    """Trino session user. ``TRINO_USER`` overrides the Knox token principal."""
    chosen = os.getenv("TRINO_USER", "").strip()
    if chosen:
        return chosen
    principal = _jwt_principal(token or _jwt())
    if not principal:
        raise RuntimeError(_NO_PRINCIPAL)
    return principal


def _jwt_principal(token: str) -> str:
    raw = (token or "").strip()
    if raw.lower().startswith("bearer "):
        raw = raw[7:].strip()
    raw = raw.strip('"').strip("'")
    parts = raw.split(".")
    if len(parts) < 2:
        return ""
    padded = parts[1] + "=" * (-len(parts[1]) % 4)
    normalized = padded.replace("+", "-").replace("/", "_")
    try:
        payload = json.loads(base64.urlsafe_b64decode(normalized.encode("ascii")))
    except (ValueError, json.JSONDecodeError):
        return ""
    if not isinstance(payload, dict):
        return ""
    for key in _PRINCIPAL_CLAIMS:
        value = payload.get(key)
        text = str(value).strip() if value else ""
        if text and len(text) <= 256:
            return text
    return ""


def query_rows(sql: str) -> list[dict[str, Any]]:
    """Run one read-only statement and return lowercase-keyed row dicts."""
    statement = validate_readonly_sql(sql)
    if (os.getenv("TRINO_STUB_MODE") or "").strip().lower() in _STUB:
        raise RuntimeError("TRINO_STUB_MODE=1: live Trino connection blocked")
    token = _jwt()
    host = (os.getenv("TRINO_HOST") or "").strip()
    if not host or not token:
        raise RuntimeError("trino is not configured")
    user = session_user(token)
    from trino.auth import JWTAuthentication
    from trino.dbapi import connect

    conn = connect(
        host=host,
        port=int(os.getenv("TRINO_PORT") or "443"),
        user=user,
        catalog=os.getenv("TRINO_CATALOG") or "iceberg-base",
        http_scheme=os.getenv("TRINO_HTTP_SCHEME") or "https",
        auth=JWTAuthentication(token),
    )
    try:
        cur = conn.cursor()
        cur.execute(statement)
        columns = [str(col[0]).lower() for col in (cur.description or [])]
        rows = cur.fetchall()
    finally:
        conn.close()
    return [dict(zip(columns, row)) for row in rows]


def _strip_comments(sql: str) -> str:
    without = re.sub(r"/\*.*?\*/", " ", sql, flags=re.S)
    return "\n".join(line.split("--", 1)[0] for line in without.splitlines())
