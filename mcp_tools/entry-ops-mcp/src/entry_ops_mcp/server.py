"""uv MCPB: intake, checkpoints, catalog reads and writes, cosine, and artifacts."""

from __future__ import annotations

import os
from typing import Any

from entry_ops_core.entry import pre_route_text as route_text
from entry_ops_core.entry import save_entry_artifact as save_artifact
from entry_ops_mcp.intake import intake_and_route as intake_entry
from entry_ops_mcp.intake import list_open_entries as list_entries
from entry_ops_mcp.intake import record_checkpoint_and_route as record_and_route
from named_catalog_mcp.server import run_named_query, run_named_write


def intake_and_route(pack_id: str, entry_type: str, entry_id: str) -> dict[str, Any]:
    """Read the entry and return the compact route. No spine or signals."""
    return intake_entry(pack_id, entry_type, entry_id)


def record_checkpoint_and_route(
    pack_id: str,
    entry_type: str,
    entry_id: str,
    run_id: str,
    checkpoint_key: str,
    response_value: str,
    response_notes: str | None = None,
) -> dict[str, Any]:
    """Store one checkpoint answer, then intake the same entry. Requires approval."""
    return record_and_route(
        pack_id,
        entry_type,
        entry_id,
        run_id,
        checkpoint_key,
        response_value,
        response_notes,
    )


def pre_route_text(pack_id: str, text: str, entry_id: str | None = None) -> dict[str, Any]:
    """Classify unstructured text. An entry id supersedes cosine."""
    return route_text(pack_id, text, entry_id)


def list_open_entries(pack_id: str, party_id: str) -> dict[str, Any]:
    """Queue for claims or underwriting. Other packs have no queue."""
    return list_entries(pack_id, party_id)


def save_entry_artifact(
    pack_id: str,
    entry_id: str,
    artifact_type: str,
    content: str,
    user_requested: bool = False,
    sms_written: bool = False,
) -> dict[str, Any]:
    """Save a letter or SMS. Letters need user_requested. SMS needs sms_written."""
    return save_artifact(
        pack_id,
        entry_id,
        artifact_type,
        content,
        user_requested=user_requested,
        sms_written=sms_written,
    )


def main() -> None:
    from mcp.server.fastmcp import FastMCP

    mcp = FastMCP("entry-ops-mcp")
    read_only = {"readOnlyHint": True, "destructiveHint": False}
    destructive = {"readOnlyHint": False, "destructiveHint": True}
    for fn in (intake_and_route, pre_route_text, list_open_entries, run_named_query, save_entry_artifact):
        mcp.tool(annotations=read_only)(fn)
    for fn in (record_checkpoint_and_route, run_named_write):
        mcp.tool(annotations=destructive)(fn)
    mcp.run(transport=os.getenv("MCP_TRANSPORT", "stdio"))


if __name__ == "__main__":
    main()
