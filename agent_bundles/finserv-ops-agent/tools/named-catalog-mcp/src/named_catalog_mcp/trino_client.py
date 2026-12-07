"""Trino connection for named-catalog-mcp. Knox JWT, no Impala dialect."""

from __future__ import annotations

import os
import re
from typing import Any

_IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_CATALOG_IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_-]*$")
_REFRESH = re.compile(r"\b(REFRESH|INVALIDATE\s+METADATA)\b", re.IGNORECASE)
_INSERT_TABLE = re.compile(r"\bINSERT\s+INTO\s+TABLE\b", re.IGNORECASE)
_CURRENT_TS = re.compile(r"\bCURRENT_TIMESTAMP\s*\(\s*\)", re.IGNORECASE)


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


def quote_ident(value: str, kind: str = "identifier") -> str:
    pattern = _CATALOG_IDENT if kind == "catalog" else _IDENT
    if not pattern.match(value or ""):
        raise ValueError(f"invalid {kind}")
    return f'"{value}"'


def connect(schema: str | None = None):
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
        user=os.getenv("TRINO_USER", "awc"),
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
    import json

    schema = database or os.getenv("TRINO_SCHEMA") or os.getenv("IMPALA_DATABASE") or "default"
    catalog = (os.getenv("TRINO_CATALOG") or "iceberg-base").strip()
    sql = f"SHOW TABLES FROM {quote_ident(catalog, 'catalog')}.{quote_ident(schema, 'schema')}"
    result = run_sql(sql)
    if isinstance(result, str):
        return result if result.startswith("Error") else json.dumps({"error": result})
    tables = [row[0] for row in result.get("rows") or []]
    return json.dumps({"database": schema, "tables": tables})
