"""In-process intake. The model receives the route, not the lake rows."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable

from entry_ops_core.entry import build_entry_graph, resolve_pack, route_entry, validate_entry_graph
from entry_ops_core.named_catalog import load_catalog

QueryFn = Callable[..., dict[str, Any]]
WriteFn = Callable[..., str]

PAIRS: dict[tuple[str, str], tuple[str, str]] = {
    ("claims", "claim"): ("get_claim_spine", "get_claim_routing_signals"),
    ("fnol", "fnol"): ("get_fnol_spine", "get_fnol_routing_signals"),
    ("underwriting", "submission"): ("get_submission_spine", "get_submission_routing_signals"),
    ("retirement_distributions", "distribution"): (
        "get_distribution_spine",
        "get_distribution_routing_signals",
    ),
    ("retirement_rollovers", "rollover"): ("get_rollover_spine", "get_rollover_routing_signals"),
}

QUEUE_LABELS = {
    "claims": "list_adjuster_open_claims",
    "underwriting": "list_underwriter_open_submissions",
}

ROUTE_FIELDS = (
    "next_step",
    "coworker",
    "write",
    "task_type_code",
    "allowed_tools",
    "lane",
    "terminal",
    "letter_on_request",
    "routing_summary",
    "checks",
    "reason_probe_ids",
    "checkpoint_key",
    "checkpoint_prompt",
    "allowed_values",
    "checkpoint_context",
)

_LEAK_KEYS = frozenset({"spine", "signals", "artifact_path"})


def _default_query() -> QueryFn:
    from named_catalog_mcp.server import run_named_query

    def query(
        pack_id: str,
        op: str,
        label: str,
        entry_id: str | None = None,
        params: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        return run_named_query(pack_id, op, label, entry_id=entry_id, params=params)

    return query


def _is_error(payload: dict[str, Any]) -> bool:
    return payload.get("ok") is False or "error" in payload


def _database(pack_id: str) -> str:
    catalog = load_catalog(resolve_pack(pack_id) / "catalog" / "catalog.yaml")
    return str(catalog.get("database") or "car_insurance_claims")


def intake_and_route(
    pack_id: str,
    entry_type: str,
    entry_id: str,
    *,
    query: QueryFn | None = None,
) -> dict[str, Any]:
    """Spine, signals, build, validate, and route. Errors and failed validation stop there."""
    pair = ((pack_id or "").strip(), (entry_type or "").strip())
    labels = PAIRS.get(pair)
    if labels is None:
        return {
            "ok": False,
            "error": "pack_id and entry_type are not a legal pair",
            "pack_id": pack_id,
            "entry_type": entry_type,
        }
    run = query or _default_query()
    spine = run(pack_id, "query", labels[0], str(entry_id))
    if _is_error(spine):
        return spine
    signals = run(pack_id, "query", labels[1], str(entry_id))
    if _is_error(signals):
        return signals
    try:
        built = build_entry_graph(pack_id, entry_type, entry_id, spine, signals)
        case = json.loads(Path(built["artifact_path"]).read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError, json.JSONDecodeError) as exc:
        return {"ok": False, "error": str(exc), "pack_id": pack_id, "entry_id": str(entry_id)}
    report = validate_entry_graph(pack_id, entry_id, case)
    if not report.get("valid"):
        return report
    decision = route_entry(pack_id, entry_id, case)
    route = {field: decision.get(field) for field in ROUTE_FIELDS}
    if decision.get("routing_mode") == "parallel_lanes":
        route["routing_mode"] = "parallel_lanes"
        route["blocking_route"] = _strip_leaks(decision.get("blocking_route"))
        route["active_lanes"] = _strip_leaks(decision.get("active_lanes") or [])
    route["pack_id"] = pack_id
    route["entry_type"] = entry_type
    route["entry_id"] = str(entry_id)
    route["validation"] = {"valid": True}
    return route


def _strip_leaks(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            key: _strip_leaks(item)
            for key, item in value.items()
            if key not in _LEAK_KEYS
        }
    if isinstance(value, list):
        return [_strip_leaks(item) for item in value]
    return value


def record_checkpoint_and_route(
    pack_id: str,
    entry_type: str,
    entry_id: str,
    run_id: str,
    checkpoint_key: str,
    response_value: str,
    response_notes: str | None = None,
    *,
    query: QueryFn | None = None,
    write_checkpoint: WriteFn | None = None,
) -> dict[str, Any]:
    """Write one checkpoint in Python, then intake the same entry."""
    if write_checkpoint is None:
        from iceberg_mcp_server_claims.tools.checkpoint_tools import record_checkpoint_input

        write_checkpoint = record_checkpoint_input
    raw = write_checkpoint(
        run_id,
        str(entry_id),
        checkpoint_key,
        response_value,
        pack_id,
        _database(pack_id),
        response_notes,
    )
    written = json.loads(raw) if isinstance(raw, str) else dict(raw)
    if not written.get("ok"):
        return written
    route = intake_and_route(pack_id, entry_type, entry_id, query=query)
    route["checkpoint_write"] = {"ok": True, "checkpoint_id": written.get("checkpoint_id")}
    return route


def list_open_entries(
    pack_id: str,
    party_id: str,
    *,
    query: QueryFn | None = None,
) -> dict[str, Any]:
    """Fixed queue labels. Packs without a queue do not run a query."""
    label = QUEUE_LABELS.get((pack_id or "").strip())
    if label is None:
        return {"ok": False, "error": "no queue for this pack", "pack_id": pack_id}
    run = query or _default_query()
    return run(pack_id, "query", label, None, {"party_id": party_id})
