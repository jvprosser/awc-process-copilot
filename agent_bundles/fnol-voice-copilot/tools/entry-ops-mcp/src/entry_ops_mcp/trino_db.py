"""Trino connection for entry-ops-mcp. Knox JWT, no Impala dialect."""

from __future__ import annotations

import base64
import json
import os
import re
from typing import Any

_IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_CATALOG_IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_-]*$")
_REFRESH = re.compile(r"\b(REFRESH|INVALIDATE\s+METADATA)\b", re.IGNORECASE)
_INSERT_TABLE = re.compile(r"\bINSERT\s+INTO\s+TABLE\b", re.IGNORECASE)
_CURRENT_TS = re.compile(r"\bCURRENT_TIMESTAMP\s*\(\s*\)", re.IGNORECASE)

READONLY_PREFIXES = frozenset({"select", "show", "describe", "with", "explain"})
DML_PREFIXES = frozenset({"insert", "update", "delete"})


def normalize_sql(sql: str) -> str:
    if _REFRESH.search(sql):
        raise ValueError("REFRESH and INVALIDATE METADATA are not used on Trino")
    sql = _INSERT_TABLE.sub("INSERT INTO", sql)
    sql = _CURRENT_TS.sub("CURRENT_TIMESTAMP", sql)
    return sql


def require_jwt() -> str:
    token = (os.getenv("TRINO_JWT") or os.getenv("KNOX_JWT") or "").strip()
    if not token:
        raise RuntimeError(
            "Trino auth failed closed: knox_jwt is missing or expired "
            "(user_config.knox_jwt)"
        )
    return token


_PRINCIPAL_CLAIMS = (
    "sub",
    "preferred_username",
    "username",
    "user_name",
    "upn",
    "unique_name",
)


def _jwt_sub(token: str) -> str:
    raw = token.strip()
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
        if text:
            return text
    return ""


def session_user() -> str:
    """Trino session user. ``TRINO_USER`` overrides the Knox token principal."""
    chosen = os.getenv("TRINO_USER", "").strip()
    if chosen:
        return chosen
    principal = _jwt_sub(require_jwt())
    if not principal:
        raise RuntimeError(
            "Trino auth failed closed: knox_jwt has no principal "
            "(user_config.knox_jwt)"
        )
    return principal


def quote_ident(value: str, kind: str = "identifier") -> str:
    pattern = _CATALOG_IDENT if kind == "catalog" else _IDENT
    if not pattern.match(value or ""):
        raise ValueError(f"invalid {kind}")
    return f'"{value}"'


def connect(schema: str | None = None):
    from entry_ops_mcp.stub_store import is_stub_mode

    if is_stub_mode():
        raise RuntimeError("TRINO_STUB_MODE=1: live Trino connection blocked")
    import trino
    from trino.auth import JWTAuthentication

    host = os.getenv("TRINO_HOST", "").strip()
    if not host:
        raise RuntimeError("TRINO_HOST is not set")
    catalog = (os.getenv("TRINO_CATALOG") or "iceberg-base").strip()
    quote_ident(catalog, "catalog")
    if schema:
        quote_ident(schema, "schema")
    port_text = (os.getenv("TRINO_PORT") or "443").strip()
    scheme = (os.getenv("TRINO_HTTP_SCHEME") or "https").strip()
    return trino.dbapi.connect(
        host=host,
        port=int(port_text) if port_text.isdigit() else 443,
        user=session_user(),
        catalog=catalog,
        schema=schema or None,
        http_scheme=scheme if scheme in ("http", "https") else "https",
        auth=JWTAuthentication(require_jwt()),
    )


def run_sql(query: str, params: list[Any] | None = None) -> dict[str, Any] | str:
    statement = normalize_sql(query)
    conn = None
    try:
        conn = connect()
        cur = conn.cursor()
        if params:
            cur.execute(statement, params)
        else:
            cur.execute(statement)
        if cur.description:
            columns = [col[0] for col in cur.description]
            rows = cur.fetchall()
            cur.close()
            return {"columns": columns, "rows": [list(row) for row in rows]}
        try:
            conn.commit()
        except Exception:
            pass
        cur.close()
        return "Query executed successfully."
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass


def show_tables(database: str | None) -> str:
    schema = database or os.getenv("TRINO_SCHEMA") or os.getenv("IMPALA_DATABASE") or "default"
    catalog = (os.getenv("TRINO_CATALOG") or "iceberg-base").strip()
    sql = f"SHOW TABLES FROM {quote_ident(catalog, 'catalog')}.{quote_ident(schema, 'schema')}"
    result = run_sql(sql)
    if isinstance(result, str):
        return result if result.startswith("Error") else json.dumps({"error": result})
    tables = [row[0] for row in result.get("rows") or []]
    return json.dumps({"database": schema, "tables": tables})


def _execute(query: str, params: list | None = None) -> dict[str, Any] | str:
    try:
        return run_sql(query, params)
    except Exception as exc:
        return f"Error: {exc}"


def execute_query(query: str, params: list | None = None) -> str:
    """Read-only SQL → JSON ``{columns, rows}``."""
    stripped = query.strip().lower()
    if not stripped or stripped.split()[0] not in READONLY_PREFIXES:
        return "Only read-only queries are allowed."
    result = _execute(query, params)
    if isinstance(result, str):
        return result
    return json.dumps(result, default=str)


def execute_dml(statement: str, params: list | None = None) -> str:
    """Allow-listed DML (INSERT/UPDATE/DELETE)."""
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
