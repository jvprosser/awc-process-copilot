"""Offline catalog fixtures and in-memory HITL state. Off unless TRINO_STUB_MODE is set."""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

_FIXTURES = Path(__file__).resolve().parent / "stub_fixtures"
_QUEUE_LABELS = frozenset(
    {"list_adjuster_open_claims", "list_underwriter_open_submissions"}
)

_checkpoints: dict[tuple[str, str, str], dict[str, Any]] = {}
_writes: list[dict[str, Any]] = []
_overlays: dict[tuple[str, str, str], dict[str, Any]] = {}
_documents: list[dict[str, Any]] = []
_loaded_from: str | None = None

_DAMAGE_BANDS = {
    "UNDER_500": 350.0,
    "BAND_500_1000": 800.0,
    "OVER_1000": 1800.0,
}
_INTAKE_KEYS = (
    "caller_safe_and_injuries",
    "reported_loss_date",
    "reported_loss_cause",
    "third_party_involved",
    "estimated_damage_band",
)


def is_stub_mode() -> bool:
    return os.getenv("TRINO_STUB_MODE", "").strip().lower() in {"1", "true", "yes"}


def is_cdf_stub_mode() -> bool:
    return os.getenv("CDF_STUB_MODE", "").strip().lower() in {"1", "true", "yes"}


def reset_stub_state() -> None:
    """Drop memory. A state file is rewritten only when TRINO_STUB_STATE_PATH is set."""
    global _loaded_from
    _checkpoints.clear()
    _writes.clear()
    _overlays.clear()
    _documents.clear()
    _loaded_from = None
    path = _state_path()
    if path is not None:
        _flush(path)
        _loaded_from = str(path)


def load_fixture(pack_id: str, label: str, key: str) -> dict[str, Any]:
    """Return one stub JSON object, or an ok:false payload when the file is absent."""
    path = _FIXTURES / pack_id / label / f"{key}.json"
    if not path.is_file():
        return {"ok": False, "error": f"stub fixture not found: {pack_id}/{label}/{key}.json"}
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        return {"ok": False, "error": f"stub fixture is not an object: {pack_id}/{label}/{key}.json"}
    overlay = _overlays.get((str(pack_id), str(label), str(key)))
    if overlay:
        payload = _deep_merge(payload, overlay)
    return payload


def fixture_key(label: str, bound: dict[str, Any]) -> str:
    if label in _QUEUE_LABELS:
        return str(bound.get("party_id") or "").strip()
    for name in ("entry_id", "claim_id", "submission_id", "case_id"):
        value = bound.get(name)
        if value not in (None, ""):
            return str(value).strip()
    return ""


def record_checkpoint(
    pack_id: str,
    entry_id: str,
    checkpoint_key: str,
    response_value: str,
    response_notes: str | None,
    run_id: str,
    checkpoint_id: str,
    reason_code: str | None = None,
) -> None:
    _ensure_loaded()
    record = {
        "checkpoint_id": checkpoint_id,
        "entry_id": str(entry_id),
        "checkpoint_key": checkpoint_key,
        "response_value": response_value,
        "response_notes": response_notes,
        "reason_code": reason_code,
        "responded_by": "stub_user",
        "run_id": run_id,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    _checkpoints[(str(pack_id), str(entry_id), checkpoint_key)] = record
    _writes.append(
        {
            "event_type": "CHECKPOINT_RECORDED",
            "pack_id": str(pack_id),
            "entry_id": str(entry_id),
            "checkpoint_key": checkpoint_key,
            "response_value": response_value,
            "checkpoint_id": checkpoint_id,
        }
    )
    _maybe_flush()


def get_checkpoint(
    pack_id: str, entry_id: str, checkpoint_key: str
) -> dict[str, Any] | None:
    _ensure_loaded()
    return _checkpoints.get((str(pack_id), str(entry_id), checkpoint_key))


def get_latest_checkpoints(pack_id: str, entry_id: str) -> dict[str, str]:
    """checkpoint_key to response_value. response_notes stays out of this map."""
    _ensure_loaded()
    found: dict[str, str] = {}
    prefix = (str(pack_id), str(entry_id))
    for (pack, entry, key), record in _checkpoints.items():
        if (pack, entry) == prefix:
            value = record.get("response_value")
            found[key] = "" if value is None else str(value)
    return found


def apply_fnol_voice_write(pack_id: str, label: str, params: dict[str, Any]) -> dict[str, Any]:
    """Mutate the in-memory FNOL 89 overlay. Live SQL stays in the pack handler."""
    name = (label or "").strip()
    if name == "create_draft_fnol":
        return {
            "ok": True,
            "stub": True,
            "label": name,
            "fnol_id": 89,
            "fnol_number": "FNOL-2026-00089",
        }
    body = _event_body(params)
    if isinstance(body, dict) and body.get("ok") is False:
        return body
    fnol_id = str(body.get("fnol_id") or body.get("entry_id") or params.get("entry_id") or "89")
    step = str(body.get("next_step") or "").strip()
    if name == "finalize_fnol_intake":
        if step != "FinalizeFnolIntake":
            return {"ok": False, "error": "event_json.next_step must be FinalizeFnolIntake"}
        latest = get_latest_checkpoints(pack_id, fnol_id)
        missing = [key for key in _INTAKE_KEYS if not str(latest.get(key) or "").strip()]
        if missing:
            return {"ok": False, "error": f"intake checkpoints missing: {', '.join(missing)}"}
        amount = _damage_amount(latest["estimated_damage_band"])
        if amount is None:
            return {"ok": False, "error": "estimated_damage_band is not a known band"}
        cause = str(latest["reported_loss_cause"])
        loss_date = str(latest["reported_loss_date"])
        injury = latest["caller_safe_and_injuries"] == "INJURY_REPORTED"
        third = latest["third_party_involved"] == "YES"
        _merge_overlay(
            pack_id,
            "get_fnol_voice_spine",
            fnol_id,
            {
                "spine": {
                    "loss_date": loss_date,
                    "loss_cause_code": cause,
                    "estimated_loss_amount": amount,
                }
            },
        )
        _merge_overlay(
            pack_id,
            "get_fnol_voice_routing_signals",
            fnol_id,
            {
                "signals": {
                    "loss_date": loss_date,
                    "loss_cause_code": cause,
                    "estimated_loss_amount": amount,
                    "has_injury": injury,
                    "has_third_party_vehicle": third,
                    "fnol_intake_complete": True,
                }
            },
        )
        return {"ok": True, "stub": True, "label": name, "fnol_id": int(fnol_id)}
    status = {
        "convert_fnol_to_claim": ("ConvertFnolToClaim", "CONVERTED"),
        "close_fnol_incident_only": ("ConvertFnolToIncidentOnly", "INCIDENT_ONLY"),
        "review_fnol": ("FnolAdjusterReview", "ADJUSTER_REVIEW"),
    }.get(name)
    if status is None:
        return {"ok": True, "stub": True, "label": name}
    expected, code = status
    if step != expected:
        return {"ok": False, "error": f"event_json.next_step must be {expected}"}
    claim_id = 80000 + int(fnol_id) if name == "convert_fnol_to_claim" else None
    spine_patch: dict[str, Any] = {"triage_status_code": code}
    if claim_id is not None:
        spine_patch["claim_id"] = claim_id
    _merge_overlay(pack_id, "get_fnol_voice_spine", fnol_id, {"spine": spine_patch})
    result = {"ok": True, "stub": True, "label": name, "fnol_id": int(fnol_id), "triage_status_code": code}
    if claim_id is not None:
        result["claim_id"] = claim_id
    return result


def _event_body(params: dict[str, Any]) -> dict[str, Any]:
    raw = params.get("event_json")
    if raw in (None, ""):
        return {}
    if isinstance(raw, dict):
        return raw
    try:
        parsed = json.loads(str(raw))
    except json.JSONDecodeError as exc:
        return {"ok": False, "error": str(exc)}
    if not isinstance(parsed, dict):
        return {"ok": False, "error": "event_json must be an object"}
    return parsed


def _damage_amount(band: str) -> float | None:
    text = str(band or "").strip()
    if text in _DAMAGE_BANDS:
        return _DAMAGE_BANDS[text]
    try:
        return float(text)
    except ValueError:
        return None


def _merge_overlay(pack_id: str, label: str, key: str, patch: dict[str, Any]) -> None:
    slot = (str(pack_id), str(label), str(key))
    current = _overlays.get(slot) or {}
    _overlays[slot] = _deep_merge(current, patch)


def _deep_merge(base: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:
    merged = dict(base)
    for key, value in patch.items():
        current = merged.get(key)
        if isinstance(current, dict) and isinstance(value, dict):
            merged[key] = _deep_merge(current, value)
        else:
            merged[key] = value
    return merged


def append_write(pack_id: str, label: str, params: dict[str, Any]) -> None:
    _ensure_loaded()
    _writes.append({"pack_id": str(pack_id), "label": label, "params": dict(params)})
    _maybe_flush()


def write_log() -> list[dict[str, Any]]:
    _ensure_loaded()
    return list(_writes)


def record_document(record: dict[str, Any]) -> None:
    _documents.append(dict(record))


def list_documents(
    pack_id: str,
    entry_type: str,
    entry_id: str,
    direction: str = "",
    doc_type: str = "",
) -> list[dict[str, Any]]:
    latest: dict[str, dict[str, Any]] = {}
    for record in _documents:
        if (
            str(record.get("pack_id")) != str(pack_id)
            or str(record.get("entry_type")) != str(entry_type)
            or str(record.get("entry_id")) != str(entry_id)
        ):
            continue
        if direction and str(record.get("direction")) != direction:
            continue
        if doc_type and str(record.get("doc_type")) != doc_type:
            continue
        latest[str(record.get("document_id"))] = record
    columns = (
        "document_id",
        "direction",
        "doc_type",
        "mime_type",
        "content_uri",
        "object_version_id",
        "sha256",
        "byte_size",
        "ocr_confidence",
        "source_system",
        "created_at",
    )
    return [{column: row.get(column) for column in columns} for row in latest.values()]


def get_document(
    pack_id: str,
    entry_type: str,
    entry_id: str,
    document_id: str,
) -> dict[str, Any] | None:
    found = None
    for record in _documents:
        if (
            str(record.get("pack_id")) == str(pack_id)
            and str(record.get("entry_type")) == str(entry_type)
            and str(record.get("entry_id")) == str(entry_id)
            and str(record.get("document_id")) == str(document_id)
        ):
            found = record
    return dict(found) if found is not None else None


def _state_path() -> Path | None:
    raw = os.getenv("TRINO_STUB_STATE_PATH", "").strip()
    if not raw:
        return None
    return Path(raw)


def _ensure_loaded() -> None:
    global _loaded_from
    path = _state_path()
    key = str(path) if path is not None else ""
    if _loaded_from == key:
        return
    _checkpoints.clear()
    _writes.clear()
    _loaded_from = key
    if path is None or not path.is_file():
        return
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return
    if not isinstance(payload, dict):
        return
    for record in payload.get("checkpoints") or []:
        if not isinstance(record, dict):
            continue
        pack = str(record.get("pack_id") or "")
        entry = str(record.get("entry_id") or "")
        checkpoint_key = str(record.get("checkpoint_key") or "")
        if pack and entry and checkpoint_key:
            _checkpoints[(pack, entry, checkpoint_key)] = record
    for item in payload.get("writes") or []:
        if isinstance(item, dict):
            _writes.append(item)


def _maybe_flush() -> None:
    path = _state_path()
    if path is not None:
        _flush(path)


def _flush(path: Path) -> None:
    rows = []
    for (pack_id, entry_id, checkpoint_key), record in _checkpoints.items():
        row = dict(record)
        row["pack_id"] = pack_id
        row["entry_id"] = entry_id
        row["checkpoint_key"] = checkpoint_key
        rows.append(row)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps({"checkpoints": rows, "writes": _writes}, indent=2) + "\n",
        encoding="utf-8",
    )
