"""uv MCPB: intake, checkpoints, catalog reads and writes, cosine, and artifacts."""

from __future__ import annotations

import os
from typing import Any

from entry_ops_core.entry import pre_route_text as route_text
from entry_ops_core.entry import save_entry_artifact as save_artifact
from entry_ops_mcp.audit_writer import record_audit_event
from entry_ops_mcp.precedent import get_checkpoint_precedent
from entry_ops_mcp.intake import intake_and_route as intake_entry
from entry_ops_mcp.intake import list_open_entries as list_entries
from entry_ops_mcp.intake import record_checkpoint_and_route as record_and_route
from entry_ops_mcp.intake import record_checkpoints_and_route as record_batch_and_route
from named_catalog_mcp.server import run_named_query, run_named_write


def intake_and_route(pack_id: str, entry_type: str, entry_id: str) -> dict[str, Any]:
    """Read the entry and return the compact route. No spine or signals."""
    return intake_entry(pack_id, entry_type, entry_id)


def record_checkpoint_and_route(
    pack_id: str,
    entry_type: str,
    entry_id: str,
    checkpoint_key: str,
    response_value: str,
    run_id: str = "",
    response_notes: str = "",
) -> dict[str, Any]:
    """Store one checkpoint answer, then intake the same entry."""
    return record_and_route(
        pack_id,
        entry_type,
        entry_id,
        run_id,
        checkpoint_key,
        response_value,
        response_notes,
    )


def record_checkpoints_and_route(
    pack_id: str,
    entry_type: str,
    entry_id: str,
    updates: list[dict[str, str]],
    run_id: str = "",
) -> dict[str, Any]:
    """Store a batch of checkpoint answers, then intake the same entry once."""
    return record_batch_and_route(pack_id, entry_type, entry_id, updates, run_id)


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


def build_server():
    """Register entry-ops tools. ``record_audit_event`` is not a destructive write."""
    from mcp.server.fastmcp import FastMCP

    mcp = FastMCP("entry-ops-mcp")
    read_only = {"readOnlyHint": True, "destructiveHint": False}
    precedent = {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True}
    destructive = {"readOnlyHint": False, "destructiveHint": True}
    audit = {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": False}
    checkpoint = {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": False}
    for fn in (intake_and_route, pre_route_text, list_open_entries, run_named_query, save_entry_artifact):
        mcp.tool(annotations=read_only)(fn)
    mcp.tool(annotations=precedent)(get_checkpoint_precedent)
    mcp.tool(annotations=audit)(record_audit_event)
    mcp.tool(annotations=checkpoint)(record_checkpoint_and_route)
    mcp.tool(annotations=checkpoint)(record_checkpoints_and_route)
    mcp.tool(annotations=destructive)(run_named_write)
    return mcp


def main() -> None:
    build_server().run(transport=os.getenv("MCP_TRANSPORT", "stdio"))


if __name__ == "__main__":
    main()
