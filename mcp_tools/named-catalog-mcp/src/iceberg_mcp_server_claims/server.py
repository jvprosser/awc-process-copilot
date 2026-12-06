"""MCP server: Impala Iceberg named catalog (no free SQL, no per-label aliases).

Based on cloudera/iceberg-mcp-server (Impala). stdio-safe: no prints to stdout.
"""

from __future__ import annotations

import logging
import os
import sys

try:
    from dotenv import load_dotenv
except ImportError:
    def load_dotenv() -> bool:
        return False
try:
    from fastmcp import FastMCP
except ImportError:  # catalog MCPB entrypoint is named_catalog_mcp.server
    class FastMCP:  # type: ignore[no-redef]
        def __init__(self, *args, **kwargs):
            pass

        def tool(self, *args, **kwargs):
            def deco(fn):
                return fn
            return deco

        def run(self, *args, **kwargs):
            raise RuntimeError("fastmcp is not installed")

from iceberg_mcp_server_claims import catalog, server_info

load_dotenv()

# Never use print() — stdout is the MCP stdio channel.
logging.basicConfig(
    level=logging.INFO,
    stream=sys.stderr,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
log = logging.getLogger("iceberg-mcp-server-claims")

mcp = FastMCP(name="iceberg-mcp-server-claims")


@mcp.tool()
def get_server_info() -> str:
    """One-shot MCP identity check. Call once, report JSON, then stop.

    Do not call again. Do not start claim workflows. Just return content_id and version.
    """
    return server_info.get_server_info()


@mcp.tool()
def list_named_queries() -> str:
    """List allow-listed query/write labels. Call once if you need the catalog."""
    return catalog.list_named_queries()


@mcp.tool()
def run_named_query(
    label: str,
    claim_id: str | None = None,
    case_id: str | None = None,
    fnol_id: str | None = None,
    party_id: str | None = None,
    database: str | None = None,
    params_json: str = "{}",
) -> str:
    """Curated READ by catalog label. No free-form SQL.

    Flat Action Input example:
      {"label":"get_litigation_view","claim_id":"402"}
    Read labels: get_claim_spine, get_claim_routing_signals, get_fnol_spine,
    get_fnol_routing_signals, list_adjuster_open_claims, get_litigation_view,
    get_bi_view, get_subrogation_view, get_pd_view, get_deny_view, get_schema.
    Pack fixtures may add labels.
    """
    return catalog.run_named_query(
        label,
        params_json,
        claim_id=claim_id or case_id,
        case_id=case_id,
        fnol_id=fnol_id,
        party_id=party_id,
        database=database,
    )


@mcp.tool()
def run_named_write(
    label: str,
    run_id: str | None = None,
    event_json: str | None = None,
    evidence_json: str | None = None,
    database: str | None = None,
    source_branch: str | None = None,
    params_json: str = "{}",
) -> str:
    """Curated WRITE by catalog label.

    Flat Action Input example:
      {"label":"write_audit_event","run_id":"demo-402","event_json":"{\\"claim_id\\":\\"402\\"}"}
    Write labels: write_audit_event, promote_audit_run, begin_agent_audit_run,
    append_agent_audit_event, append_agent_audit_evidence, abandon_agent_audit_run,
    create_litigation_task, create_pd_task, deny_claim, deny_fnol,
    close_fnol_incident_only, convert_fnol_to_claim, review_fnol.
    """
    return catalog.run_named_write(
        label,
        params_json,
        run_id=run_id,
        event_json=event_json,
        evidence_json=evidence_json,
        database=database,
        source_branch=source_branch,
    )


def main() -> None:
    host = os.getenv("IMPALA_HOST", "(unset)")
    db = os.getenv("IMPALA_DATABASE", "default")
    transport = os.getenv("MCP_TRANSPORT", "stdio")
    log.info(
        "Starting iceberg-mcp-server-claims (transport=%s host=%s db=%s)",
        transport,
        host,
        db,
    )
    mcp.run(transport=transport)


if __name__ == "__main__":
    main()
