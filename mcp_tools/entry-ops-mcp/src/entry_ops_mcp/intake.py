"""In-process intake. The model receives the route, not the lake rows."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any, Callable
from uuid import uuid4

from entry_ops_core.entry import build_entry_graph, resolve_pack, route_entry, validate_entry_graph
from entry_ops_core.named_catalog import load_catalog
from entry_ops_core.pack import Pack, load_pack
from entry_ops_mcp.canvas_preview import get_canvas_preview_mode
from entry_ops_mcp.precedent import read_checkpoint_precedent

QueryFn = Callable[..., dict[str, Any]]
WriteFn = Callable[..., str]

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
    "probe_id",
    "playbook_version",
    "matched_cel",
    "reason_code",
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


def _load(pack_id: str) -> Pack | dict[str, Any]:
    try:
        return load_pack(resolve_pack(pack_id))
    except FileNotFoundError as exc:
        return {"ok": False, "error": str(exc), "pack_id": pack_id}


def _database(pack_id: str) -> str | dict[str, Any]:
    try:
        catalog = load_catalog(resolve_pack(pack_id) / "catalog" / "catalog.yaml")
    except (FileNotFoundError, ValueError) as exc:
        return {"ok": False, "error": str(exc), "pack_id": pack_id}
    database = catalog.get("database")
    if database in (None, ""):
        return {"ok": False, "error": "catalog.yaml database is required", "pack_id": pack_id}
    return str(database)


def intake_and_route(
    pack_id: str,
    entry_type: str,
    entry_id: str,
    *,
    query: QueryFn | None = None,
) -> dict[str, Any]:
    """Spine, signals, build, validate, and route. Errors and failed validation stop there."""
    loaded = _load(pack_id)
    if isinstance(loaded, dict):
        return loaded
    expected = loaded.entry_type.strip()
    if not expected or (entry_type or "").strip() != expected:
        return {
            "ok": False,
            "error": "pack_id and entry_type are not a legal pair",
            "pack_id": pack_id,
            "entry_type": entry_type,
        }
    spine_label = str(loaded.intake.get("spine_label") or "").strip()
    signals_label = str(loaded.intake.get("signals_label") or "").strip()
    if not spine_label or not signals_label:
        return {
            "ok": False,
            "error": "pack.yaml intake labels are required",
            "pack_id": pack_id,
            "entry_type": entry_type,
        }
    run = query or _default_query()
    spine = run(pack_id, "query", spine_label, str(entry_id))
    if _is_error(spine):
        return spine
    signals = run(pack_id, "query", signals_label, str(entry_id))
    if _is_error(signals):
        return signals
    from entry_ops_mcp.stub_store import is_stub_mode

    if is_stub_mode():
        signals = _merge_stub_checkpoints(pack_id, str(entry_id), signals)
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
    if isinstance(decision.get("voxtral"), dict):
        route["voxtral"] = decision["voxtral"]
    if isinstance(decision.get("voice"), dict):
        route["voice"] = decision["voice"]
    checkpoint_key = route.get("checkpoint_key")
    if isinstance(checkpoint_key, str) and checkpoint_key.strip():
        precedent = read_checkpoint_precedent(pack_id, checkpoint_key.strip())
        markdown = str(precedent.get("precedent_markdown") or "")
        if precedent.get("ok") and precedent.get("found") and markdown.strip():
            route["checkpoint_precedent"] = precedent["precedent_markdown"]
    route["pack_id"] = pack_id
    route["entry_type"] = entry_type
    route["entry_id"] = str(entry_id)
    route["run_id"] = f"run-{pack_id}-{entry_id}-{uuid4().hex[:8]}"
    route["validation"] = {"valid": True}
    route["canvas_preview_mode"] = get_canvas_preview_mode()
    return route


def _merge_stub_checkpoints(
    pack_id: str, entry_id: str, payload: dict[str, Any]
) -> dict[str, Any]:
    """Overlay checkpoint answers on the inner signals object the builder reads."""
    from entry_ops_mcp.stub_store import get_checkpoint, get_latest_checkpoints

    if not isinstance(payload, dict):
        return payload
    payload = copy.deepcopy(payload)
    inner = payload.get("signals")
    target = inner if isinstance(inner, dict) else payload
    latest = get_latest_checkpoints(pack_id, entry_id)
    if latest:
        current = target.get("checkpoints")
        merged = dict(current) if isinstance(current, dict) else {}
        merged.update(latest)
        target["checkpoints"] = {
            str(key): "" if value is None else str(value)
            for key, value in merged.items()
            if str(key) != "response_notes"
        }
    row = get_checkpoint(pack_id, entry_id, "subro_waiver_approved") or {}
    target["subro_decision_has_notes"] = bool(str(row.get("response_notes") or "").strip())
    return payload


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
    run_id: str = "",
    checkpoint_key: str = "",
    response_value: str = "",
    response_notes: str = "",
    reason_code: str = "",
    *,
    query: QueryFn | None = None,
    write_checkpoint: WriteFn | None = None,
) -> dict[str, Any]:
    """Write one checkpoint in Python, then intake the same entry."""
    if write_checkpoint is None:
        from entry_ops_mcp.checkpoint_writer import record_checkpoint_input

        write_checkpoint = record_checkpoint_input
    database = _database(pack_id)
    if isinstance(database, dict):
        return database
    raw = write_checkpoint(
        run_id,
        str(entry_id),
        checkpoint_key,
        response_value,
        pack_id,
        database,
        response_notes,
        reason_code,
    )
    written = json.loads(raw) if isinstance(raw, str) else dict(raw)
    if not written.get("ok"):
        return written
    route = intake_and_route(pack_id, entry_type, entry_id, query=query)
    route["checkpoint_write"] = {"ok": True, "checkpoint_id": written.get("checkpoint_id")}
    return route


def record_checkpoints_and_route(
    pack_id: str,
    entry_type: str,
    entry_id: str,
    updates: list[dict[str, str]],
    run_id: str = "",
    *,
    query: QueryFn | None = None,
) -> dict[str, Any]:
    """Write a checkpoint batch in Python, then intake the same entry once."""
    loaded = _load(pack_id)
    if isinstance(loaded, dict):
        return loaded
    expected = loaded.entry_type.strip()
    if not expected or (entry_type or "").strip() != expected:
        return {
            "ok": False,
            "error": "pack_id and entry_type are not a legal pair",
            "pack_id": pack_id,
            "entry_type": entry_type,
        }
    from entry_ops_mcp.checkpoint_writer import record_checkpoints_batch

    written = record_checkpoints_batch(pack_id, str(entry_id), updates, run_id=run_id)
    if not written.get("ok"):
        return written
    return intake_and_route(pack_id, entry_type, entry_id, query=query)


def list_open_entries(
    pack_id: str,
    party_id: str,
    *,
    query: QueryFn | None = None,
) -> dict[str, Any]:
    """Queue label from pack.yaml. Packs without one do not run a query."""
    loaded = _load(pack_id)
    if isinstance(loaded, dict):
        return loaded
    label = str(loaded.intake.get("queue_label") or "").strip()
    if not label:
        return {"ok": False, "error": "no queue for this pack", "pack_id": pack_id}
    run = query or _default_query()
    return run(pack_id, "query", label, None, {"party_id": party_id})
