"""Read-only factual Q&A over allow-listed specialist views."""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import yaml

from entry_ops_core.entry import resolve_pack
from entry_ops_core.named_catalog import load_catalog
from entry_ops_core.pack import load_pack
from entry_ops_core.pre_router.cosine import build_index, cosine_search
from entry_ops_core.pre_router.route_text import DEFAULT_MARGIN, DEFAULT_THRESHOLD
from named_catalog_mcp.server import coerce_entry_id, run_named_query

_LEAK_KEYS = frozenset({"spine", "signals", "artifact_path"})
_ENVELOPE_KEYS = frozenset(
    {
        "claim_id",
        "case_id",
        "fnol_id",
        "submission_id",
        "entry_id",
        "database",
        "named_op",
        "named_op_kind",
        "ok",
        "stub",
        "fixture",
    }
)
_CAVEAT = (
    "No records are currently on file in this view; "
    "this does not rule out facts not yet collected."
)


def query_view_for_question(
    pack_id: str,
    entry_type: str,
    entry_id: str | int,
    question: str,
) -> dict[str, Any]:
    """Match a factual question to one allow-listed view and return that view."""
    if isinstance(entry_id, bool):
        return {"ok": False, "error": "entry_id is required"}
    pack_key = str(pack_id or "").strip()
    type_key = str(entry_type or "").strip()
    question_text = str(question or "").strip()
    try:
        entry_id_str = coerce_entry_id(entry_id) or ""
    except ValueError as exc:
        return {"ok": False, "error": str(exc), "pack_id": pack_key, "entry_type": type_key}
    if not pack_key or not type_key or not entry_id_str or not question_text:
        return {
            "ok": False,
            "error": "pack_id, entry_type, entry_id, and question are required",
            "pack_id": pack_key,
            "entry_type": type_key,
            "entry_id": entry_id_str,
        }
    try:
        pack_root = resolve_pack(pack_key)
        pack = load_pack(pack_root)
    except (FileNotFoundError, ValueError, OSError) as exc:
        return {"ok": False, "error": str(exc), "pack_id": pack_key, "entry_type": type_key}
    expected = pack.entry_type.strip()
    if not expected or type_key != expected:
        return {
            "ok": False,
            "error": "pack_id and entry_type are not a legal pair",
            "pack_id": pack_key,
            "entry_type": type_key,
            "entry_id": entry_id_str,
        }
    catalog = _load_view_qa(pack.exemplars_path)
    intents = catalog.get("intents") or {}
    if not intents:
        return {
            "ok": True,
            "mode": "view_qa",
            "workflow_state_unchanged": True,
            "supported": False,
            "needs_clarification": True,
            "reason": "no_view_qa_exemplars_for_pack",
            "pack_id": pack_key,
            "entry_type": type_key,
            "entry_id": entry_id_str,
        }
    hit = _score(question_text, catalog)
    if hit["needs_clarification"]:
        return {
            "ok": True,
            "mode": "view_qa",
            "workflow_state_unchanged": True,
            "needs_clarification": True,
            "pack_id": pack_key,
            "entry_type": type_key,
            "entry_id": entry_id_str,
            "available_topics": list(intents),
            "confidence": hit["confidence"],
            "margin": hit["margin"],
        }
    intent_name = str(hit["intent"])
    spec = intents[intent_name]
    view_label = str(spec.get("view_label") or "").strip()
    blocked = _blocked_labels(pack, pack_root)
    if not view_label or view_label not in blocked["reads"] or view_label in blocked["blocked"]:
        return {
            "ok": False,
            "error": "view_label is not an allow-listed specialist read view",
            "pack_id": pack_key,
            "entry_id": entry_id_str,
            "view_label": view_label or None,
        }
    raw = run_named_query(
        pack_key,
        "query",
        view_label,
        entry_id=entry_id_str,
        entry_type=type_key,
    )
    if raw.get("ok") is False or "error" in raw:
        return {
            "ok": False,
            "error": raw.get("error") or "view query failed",
            "pack_id": pack_key,
            "entry_id": entry_id_str,
            "view_label": view_label,
        }
    strip_fields = {str(name) for name in (spec.get("strip_fields") or []) if str(name).strip()}
    view_data = _strip(copy.deepcopy(raw), _LEAK_KEYS | strip_fields)
    records = _has_records(view_data)
    payload = {
        "ok": True,
        "mode": "view_qa",
        "workflow_state_unchanged": True,
        "pack_id": pack_key,
        "entry_type": type_key,
        "entry_id": entry_id_str,
        "matched_intent": intent_name,
        "confidence": hit["confidence"],
        "margin": hit["margin"],
        "view_label": view_label,
        "has_records": records,
        "view_data": view_data,
    }
    if not records:
        payload["caveat"] = _CAVEAT
    return payload


def _load_view_qa(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {"intents": {}, "threshold": DEFAULT_THRESHOLD, "margin": DEFAULT_MARGIN}
    loaded = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(loaded, dict):
        return {"intents": {}, "threshold": DEFAULT_THRESHOLD, "margin": DEFAULT_MARGIN}
    raw = loaded.get("view_qa_exemplars") or {}
    intents = raw if isinstance(raw, dict) else {}
    threshold = loaded.get("view_qa_threshold", DEFAULT_THRESHOLD)
    margin = loaded.get("view_qa_margin", DEFAULT_MARGIN)
    return {
        "intents": intents,
        "threshold": float(threshold),
        "margin": float(margin),
    }


def _score(question: str, catalog: dict[str, Any]) -> dict[str, Any]:
    docs = []
    for intent, spec in (catalog.get("intents") or {}).items():
        if not isinstance(spec, dict):
            continue
        for idx, phrase in enumerate(spec.get("phrases") or []):
            text = str(phrase or "").strip()
            if text:
                docs.append({"id": f"{intent}-{idx}", "label": str(intent), "text": text})
    if not docs:
        return {"needs_clarification": True, "intent": None, "confidence": 0.0, "margin": 0.0}
    hit = cosine_search(question, build_index(docs))
    by_label = hit.get("scores_by_label") or {}
    ranked = sorted(by_label.items(), key=lambda item: item[1], reverse=True)
    top_score = float(ranked[0][1]) if ranked else 0.0
    second_score = float(ranked[1][1]) if len(ranked) > 1 else 0.0
    margin = top_score - second_score
    below = top_score < float(catalog["threshold"]) or margin < float(catalog["margin"])
    return {
        "needs_clarification": below or not ranked,
        "intent": None if below or not ranked else ranked[0][0],
        "confidence": round(top_score, 6),
        "margin": round(margin, 6),
    }


def _blocked_labels(pack: Any, pack_root: Path) -> dict[str, Any]:
    catalog = load_catalog(pack_root / "catalog" / "catalog.yaml")
    reads = catalog.get("reads") or {}
    intake_cfg = pack.intake if isinstance(pack.intake, dict) else {}
    blocked = {
        intake_cfg.get("spine_label"),
        intake_cfg.get("signals_label"),
        intake_cfg.get("queue_label"),
        "get_schema",
        "list_low_confidence_fields",
    } - {None, ""}
    return {"reads": reads if isinstance(reads, dict) else {}, "blocked": blocked}


def _strip(value: Any, keys: set[str] | frozenset[str]) -> Any:
    if isinstance(value, dict):
        return {key: _strip(item, keys) for key, item in value.items() if key not in keys}
    if isinstance(value, list):
        return [_strip(item, keys) for item in value]
    return value


def _nonempty(value: Any) -> bool:
    if value is None:
        return False
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return True
    if isinstance(value, str):
        return bool(value.strip())
    if isinstance(value, list):
        return any(_nonempty(item) for item in value)
    if isinstance(value, dict):
        if value.get("has_subrogation_case") is False:
            return False
        return any(_nonempty(item) for item in value.values())
    return True


def _has_records(view_data: dict[str, Any]) -> bool:
    return any(
        _nonempty(value) for key, value in view_data.items() if key not in _ENVELOPE_KEYS
    )
