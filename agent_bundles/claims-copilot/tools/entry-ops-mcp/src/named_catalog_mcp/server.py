"""uv MCPB: run_named_query (read-only) and run_named_write (destructive)."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from entry_ops_core.entry import resolve_pack
from entry_ops_core.named_catalog import execute

READ_OPS = frozenset({"list", "query"})


def _params(entry_id: str | None, entry_type: str | None, params: dict[str, Any] | None) -> dict[str, Any]:
    merged = dict(params or {})
    if entry_id not in (None, ""):
        merged["entry_id"] = entry_id
    if entry_type not in (None, ""):
        merged["entry_type"] = entry_type
    return merged


def _catalog_file(pack_id: str) -> Path:
    return resolve_pack(pack_id) / "catalog" / "catalog.yaml"


def run_named_query(
    pack_id: str,
    op: str,
    label: str | None = None,
    entry_id: str | None = None,
    entry_type: str | None = None,
    params: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Read-only catalog call. op is list or query."""
    kind = (op or "").strip().lower()
    if kind not in READ_OPS:
        return {"ok": False, "error": "run_named_query op must be list or query"}
    try:
        catalog_file = _catalog_file(pack_id)
    except FileNotFoundError as exc:
        return {"ok": False, "error": str(exc)}
    return execute(
        op=kind,
        label=label,
        params=_params(entry_id, entry_type, params),
        catalog_file=catalog_file,
    )


def run_named_write(
    pack_id: str,
    label: str,
    params: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Destructive catalog call. Bundle permission is Ask."""
    if (label or "").strip() == "record_checkpoint_input":
        return {
            "ok": False,
            "error": "record_checkpoint_input is not callable from run_named_write",
        }
    try:
        catalog_file = _catalog_file(pack_id)
    except FileNotFoundError as exc:
        return {"ok": False, "error": str(exc)}
    return execute(op="write", label=label, params=dict(params or {}), catalog_file=catalog_file)


def main() -> None:
    from mcp.server.fastmcp import FastMCP

    mcp = FastMCP("named-catalog-mcp")
    mcp.tool(annotations={"readOnlyHint": True, "destructiveHint": False})(run_named_query)
    mcp.tool(annotations={"readOnlyHint": False, "destructiveHint": True})(run_named_write)
    mcp.run(transport=os.getenv("MCP_TRANSPORT", "stdio"))


if __name__ == "__main__":
    main()
