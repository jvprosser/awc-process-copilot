"""Claims catalog handlers. Audit labels live in entry_ops_mcp.audit_writer."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Callable


def _load_local():
    here = str(Path(__file__).resolve().parent)
    if here not in sys.path:
        sys.path.insert(0, here)
    import claim_tools
    import deny_claim
    import litigation_tasks
    import pd_tasks
    import view_tools

    return claim_tools, deny_claim, litigation_tasks, pd_tasks, view_tools


def get_handlers() -> dict[str, Callable[[dict[str, Any]], str]]:
    claim_tools, deny_claim, litigation_tasks, pd_tasks, view_tools = _load_local()

    def event(params: dict[str, Any]) -> str:
        value = params.get("event_json")
        if isinstance(value, str):
            return value
        return json.dumps(value if value is not None else {}, default=str)

    def database(params: dict[str, Any]) -> Any:
        return params.get("database")

    return {
        "get_claim_spine": lambda p: claim_tools.get_claim_spine(str(p["claim_id"]), database(p)),
        "get_claim_routing_signals": lambda p: claim_tools.get_claim_routing_signals(
            str(p["claim_id"]), database(p)
        ),
        "get_litigation_view": lambda p: view_tools.get_litigation_view(str(p["claim_id"]), database(p)),
        "get_bi_view": lambda p: view_tools.get_bi_view(str(p["claim_id"]), database(p)),
        "get_subrogation_view": lambda p: view_tools.get_subrogation_view(
            str(p["claim_id"]), database(p)
        ),
        "get_pd_view": lambda p: view_tools.get_pd_view(str(p["claim_id"]), database(p)),
        "get_deny_view": lambda p: view_tools.get_deny_view(str(p["claim_id"]), database(p)),
        "create_litigation_task": lambda p: litigation_tasks.create_litigation_task(
            str(p["run_id"]), event(p), database(p)
        ),
        "create_pd_task": lambda p: pd_tasks.create_pd_task(str(p["run_id"]), event(p), database(p)),
        "deny_claim": lambda p: deny_claim.deny_claim(str(p["run_id"]), event(p), database(p)),
    }
