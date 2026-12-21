"""Distribution catalog handlers. Audit labels live in entry_ops_mcp.audit_writer."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Callable

_LOCAL = ("sql", "dist_tools", "notice_tools")


def _load_local():
    here = Path(__file__).resolve().parent
    text = str(here)
    if text not in sys.path:
        sys.path.insert(0, text)
    for name in _LOCAL:
        loaded = sys.modules.get(name)
        if loaded is None:
            continue
        loaded_file = getattr(loaded, "__file__", None)
        if not loaded_file or Path(loaded_file).resolve().parent != here:
            del sys.modules[name]
    import dist_tools
    import notice_tools

    return dist_tools, notice_tools


def get_handlers() -> dict[str, Callable[[dict[str, Any]], str]]:
    dist_tools, notice_tools = _load_local()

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
