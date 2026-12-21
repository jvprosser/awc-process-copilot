"""Underwriting catalog handlers. Audit labels live in entry_ops_mcp.audit_writer."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Callable

_LOCAL = ("sql", "uw_tools", "uw_writes")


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
    import uw_tools
    import uw_writes

    return uw_tools, uw_writes


def get_handlers() -> dict[str, Callable[[dict[str, Any]], str]]:
    from entry_ops_mcp.checkpoint_writer import record_checkpoint_input

    uw_tools, uw_writes = _load_local()

    def event(params: dict[str, Any]) -> str:
        value = params.get("event_json")
        if isinstance(value, str):
            return value
        return json.dumps(value if value is not None else {}, default=str)

    def database(params: dict[str, Any]) -> Any:
        return params.get("database")

    return {
        "get_submission_spine": lambda p: uw_tools.get_submission_spine(
            str(p["claim_id"]), database(p)
        ),
        "get_submission_routing_signals": lambda p: uw_tools.get_submission_routing_signals(
            str(p["claim_id"]), database(p)
        ),
        "get_senior_uw_referral_context": lambda p: uw_tools.get_senior_uw_referral_context(
            str(p["claim_id"]), database(p)
        ),
        "get_intake_view": lambda p: uw_tools.get_intake_view(str(p["claim_id"]), database(p)),
        "get_risk_engineering_view": lambda p: uw_tools.get_risk_engineering_view(
            str(p["claim_id"]), database(p)
        ),
        "get_rating_view": lambda p: uw_tools.get_rating_view(str(p["claim_id"]), database(p)),
        "list_underwriter_open_submissions": lambda p: uw_tools.list_underwriter_open_submissions(
            str(p["party_id"]), database(p)
        ),
        "list_low_confidence_fields": lambda p: uw_tools.list_low_confidence_fields(
            str(p["claim_id"]),
            database(p),
            min_confidence_score=p.get("min_confidence_score"),
        ),
        "write_submission_decline": lambda p: uw_writes.write_submission_decline(
            str(p["run_id"]), event(p), database(p)
        ),
        "write_quote_issuance": lambda p: uw_writes.write_quote_issuance(
            str(p["run_id"]), event(p), database(p)
        ),
        "write_data_enrichment_request": lambda p: uw_writes.write_data_enrichment_request(
            str(p["run_id"]), event(p), database(p)
        ),
        "write_referral_queue": lambda p: uw_writes.write_referral_queue(
            str(p["run_id"]), event(p), database(p)
        ),
        "record_checkpoint_input": lambda p: record_checkpoint_input(
            str(p["run_id"]),
            str(p["entry_id"]),
            str(p["checkpoint_key"]),
            str(p["response_value"]),
            str(p.get("pack_id") or ""),
            database(p),
            p.get("response_notes"),
        ),
    }
