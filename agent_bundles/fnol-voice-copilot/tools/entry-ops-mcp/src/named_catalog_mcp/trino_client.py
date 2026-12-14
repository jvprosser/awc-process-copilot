"""Re-export. The Trino client lives in entry_ops_mcp.trino_db."""

from entry_ops_mcp.trino_db import (
    connect,
    normalize_sql,
    quote_ident,
    require_jwt,
    run_sql,
    show_tables,
)

__all__ = [
    "connect",
    "normalize_sql",
    "quote_ident",
    "require_jwt",
    "run_sql",
    "show_tables",
]
