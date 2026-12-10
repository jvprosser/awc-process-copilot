"""Distribution catalog handlers. Audit labels live in entry_ops_mcp.audit_writer."""

from __future__ import annotations

import json
from typing import Any, Callable


def get_handlers() -> dict[str, Callable[[dict[str, Any]], str]]:
    from iceberg_mcp_server_finserv.tools import dist_tools, notice_tools

    def event(params: dict[str, Any]) -> str:
        value = params.get("event_json")
        if isinstance(value, str):
            return value
        return json.dumps(value if value is not None else {}, default=str)

    def database(params: dict[str, Any]) -> Any:
        return params.get("database")

    return {
        "get_distribution_spine": lambda p: dist_tools.get_distribution_spine(
            str(p["claim_id"]), database(p)
        ),
        "get_distribution_routing_signals": lambda p: dist_tools.get_distribution_routing_signals(
            str(p["claim_id"]), database(p)
        ),
        "get_distribution_exception_view": lambda p: dist_tools.get_distribution_exception_view(
            str(p["claim_id"]), database(p)
        ),
        "get_rmd_view": lambda p: dist_tools.get_rmd_view(str(p["claim_id"]), database(p)),
        "get_compliance_view": lambda p: dist_tools.get_compliance_view(
            str(p["claim_id"]), database(p)
        ),
        "get_loan_summary_view": lambda p: dist_tools.get_loan_summary_view(
            str(p["claim_id"]), database(p)
        ),
        "get_qdro_details_view": lambda p: dist_tools.get_qdro_details_view(
            str(p["claim_id"]), database(p)
        ),
        "send_client_notice": lambda p: notice_tools.send_client_notice(
            str(p["run_id"]), event(p), database(p)
        ),
    }
