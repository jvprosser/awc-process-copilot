"""uv MCPB: session build, validate, route, pre-route, and artifacts."""

from __future__ import annotations

import os
from typing import Any

from entry_ops_core import entry as entry_api


def build_entry_graph(
    pack_id: str,
    entry_type: str,
    entry_id: str,
    spine_json: Any,
    signals_json: Any,
) -> dict[str, Any]:
    return entry_api.build_entry_graph(pack_id, entry_type, entry_id, spine_json, signals_json)


def validate_entry_graph(
    pack_id: str,
    entry_id: str,
    entry_json: Any = None,
) -> dict[str, Any]:
    return entry_api.validate_entry_graph(pack_id, entry_id, entry_json)


def route_entry(
    pack_id: str,
    entry_id: str,
    entry_json: Any = None,
) -> dict[str, Any]:
    return entry_api.route_entry(pack_id, entry_id, entry_json)


def pre_route_text(pack_id: str, text: str, entry_id: str | None = None) -> dict[str, Any]:
    return entry_api.pre_route_text(pack_id, text, entry_id)


def save_entry_artifact(
    pack_id: str,
    entry_id: str,
    artifact_type: str,
    content: str,
    user_requested: bool = False,
    sms_written: bool = False,
) -> dict[str, Any]:
    return entry_api.save_entry_artifact(
        pack_id,
        entry_id,
        artifact_type,
        content,
        user_requested=user_requested,
        sms_written=sms_written,
    )


def main() -> None:
    from mcp.server.fastmcp import FastMCP

    mcp = FastMCP("entry-runtime-mcp")
    for fn in (
        build_entry_graph,
        validate_entry_graph,
        route_entry,
        pre_route_text,
        save_entry_artifact,
    ):
        mcp.tool(annotations={"readOnlyHint": True, "destructiveHint": False})(fn)
    mcp.run(transport=os.getenv("MCP_TRANSPORT", "stdio"))


if __name__ == "__main__":
    main()
