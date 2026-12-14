"""Store one HITL checkpoint answer and an audit receipt."""

from __future__ import annotations

import base64
import hashlib
import json
import os
from typing import Any, Callable
from uuid import uuid4

from entry_ops_mcp.audit_writer import insert_audit_event_sql, validate_run_id
from entry_ops_mcp.sql_utils import qualify, sql_quote, validate_ident

DmlFn = Callable[[str], str]


def latest_checkpoint_sql(database: str, entry_id: str) -> str:
    db = validate_ident(database, "database")
    return f"""
SELECT checkpoint_key, response_value, response_notes
FROM (
  SELECT checkpoint_key, response_value, response_notes,
         ROW_NUMBER() OVER (PARTITION BY checkpoint_key ORDER BY created_at DESC) AS rn
  FROM {qualify(db)}.entry_checkpoint_response
  WHERE entry_id = {sql_quote(str(entry_id))}
) t
WHERE rn = 1
""".strip()


def checkpoints_from_rows(rows: list[dict[str, Any]] | None) -> dict[str, str]:
    found: dict[str, str] = {}
    for row in rows or []:
        key = row.get("checkpoint_key")
        if not key:
            continue
        value = row.get("response_value")
        found[str(key)] = "" if value is None else str(value)
    return found


def checkpoint_notes_from_rows(rows: list[dict[str, Any]] | None) -> dict[str, str]:
    """Latest response_notes by checkpoint_key. Not copied onto the checkpoints map."""
    found: dict[str, str] = {}
    for row in rows or []:
        key = row.get("checkpoint_key")
        if not key:
            continue
        notes = row.get("response_notes")
        found[str(key)] = "" if notes is None else str(notes)
    return found


def record_checkpoints_batch(
    pack_id: str,
    entry_id: str,
    updates: list[dict[str, Any]],
    database: str | None = None,
    run_id: str = "",
) -> dict[str, Any]:
    """Validate every checkpoint, then write them. No partial rows on a bad batch."""
    if not isinstance(updates, list) or not updates:
        return {"ok": False, "error": "updates must be a non-empty list"}
    if database in (None, ""):
        from entry_ops_mcp.intake import _database

        resolved = _database(pack_id)
        if isinstance(resolved, dict):
            return resolved
        database = resolved
    if not run_id or not str(run_id).strip():
        run_id = f"chk-{pack_id}-{entry_id}-{uuid4().hex[:8]}"
    try:
        rid = validate_run_id(run_id)
    except ValueError as exc:
        return {"ok": False, "error": str(exc)}
    try:
        from entry_ops_core.checkpoints import get_allowed_checkpoints

        allowed = get_allowed_checkpoints(pack_id)
    except (OSError, ValueError, FileNotFoundError) as exc:
        return {"ok": False, "error": str(exc)}

    seen: set[str] = set()
    prepared: list[tuple[str, str, str | None]] = []
    for item in updates:
        if not isinstance(item, dict) or "checkpoint_key" not in item or "response_value" not in item:
            return {"ok": False, "error": "each update needs checkpoint_key and response_value"}
        key = str(item.get("checkpoint_key") or "").strip()
        value = str(item.get("response_value") or "").strip()
        if not key or "response_value" not in item:
            return {"ok": False, "error": "each update needs checkpoint_key and response_value"}
        if key in seen:
            return {"ok": False, "error": f"Duplicate checkpoint_key in batch: {key}"}
        if key not in allowed:
            return {"ok": False, "error": f"unknown checkpoint_key {key}"}
        choices = allowed[key]
        if choices and value not in choices:
            return {"ok": False, "error": f"response_value {value} is not allowed for {key}"}
        notes = item.get("response_notes")
        prepared.append((key, value, None if notes is None else str(notes)))
        seen.add(key)

    written: list[dict[str, Any]] = []
    for key, value, notes in prepared:
        raw = record_checkpoint_input(
            rid,
            str(entry_id),
            key,
            value,
            pack_id,
            database,
            notes,
        )
        result = json.loads(raw) if isinstance(raw, str) else dict(raw)
        if result.get("ok") is not True:
            return result
        written.append(result)
    return {"ok": True, "run_id": rid, "database": database, "written": written}


def record_checkpoint_input(
    run_id: str,
    entry_id: str,
    checkpoint_key: str,
    response_value: str,
    pack_id: str,
    database: str | None = None,
    response_notes: str | None = None,
    *,
    execute_dml: DmlFn | None = None,
) -> str:
    from entry_ops_core.checkpoints import get_allowed_checkpoints

    if not run_id or not str(run_id).strip():
        run_id = f"chk-{pack_id}-{entry_id}-{uuid4().hex[:8]}"
    try:
        rid = validate_run_id(run_id)
        if not str(pack_id or "").strip():
            raise ValueError("pack_id is required")
        if not str(database or "").strip():
            raise ValueError("database is required")
        db = validate_ident(str(database), "database")
        key = str(checkpoint_key or "").strip()
        value = str(response_value or "").strip()
        entry = str(entry_id or "").strip()
        pack = str(pack_id).strip()
        if not entry:
            raise ValueError("entry_id is required")
        allowed = get_allowed_checkpoints(pack)
        if key not in allowed:
            raise ValueError(f"unknown checkpoint_key {key}")
        choices = allowed[key]
        if choices and value not in choices:
            raise ValueError(f"response_value {value} is not allowed for {key}")
    except (OSError, ValueError) as exc:
        return json.dumps({"ok": False, "error": str(exc)})

    checkpoint_id = hashlib.sha256(f"{rid}:{entry}:{key}".encode()).hexdigest()
    notes = None if response_notes is None or not str(response_notes).strip() else str(response_notes)
    from entry_ops_mcp.stub_store import is_stub_mode, record_checkpoint

    if is_stub_mode():
        record_checkpoint(
            pack,
            entry,
            key,
            value,
            notes,
            rid,
            checkpoint_id,
        )
        return json.dumps(
            {
                "ok": True,
                "stub": True,
                "run_id": rid,
                "database": db,
                "checkpoint_id": checkpoint_id,
                "entry_id": entry,
                "checkpoint_key": key,
                "response_value": value,
            }
        )
    insert = (
        f"INSERT INTO {qualify(db)}.entry_checkpoint_response ("
        "checkpoint_id, entry_id, checkpoint_key, response_value, response_notes, "
        "responded_by, run_id, created_at) VALUES ("
        f"{sql_quote(checkpoint_id)}, {sql_quote(entry)}, {sql_quote(key)}, "
        f"{sql_quote(value)}, {sql_quote(notes)}, {sql_quote(_jwt_sub())}, "
        f"{sql_quote(rid)}, CURRENT_TIMESTAMP)"
    )
    dml = execute_dml or _default_dml()
    result = dml(insert)
    if isinstance(result, str) and result.startswith("Error:"):
        return json.dumps({"ok": False, "error": result, "run_id": rid, "database": db})
    audit = insert_audit_event_sql(
        db,
        {
            "run_id": rid,
            "claim_id": entry,
            "event_type": "CHECKPOINT_RECORDED",
            "next_step": key,
            "agent_role": "IntakeAgent",
            "lane": "HITL",
            "terminal": False,
            "payload_json": {"checkpoint_key": key, "response_value": value},
        },
    )
    audit_result = dml(audit)
    if isinstance(audit_result, str) and audit_result.startswith("Error:"):
        return json.dumps(
            {
                "ok": False,
                "error": audit_result,
                "run_id": rid,
                "database": db,
                "checkpoint_id": checkpoint_id,
                "audit_written": False,
            }
        )
    return json.dumps(
        {
            "ok": True,
            "run_id": rid,
            "database": db,
            "table": "entry_checkpoint_response",
            "audit_table": "agent_run_audit",
            "checkpoint_id": checkpoint_id,
            "entry_id": entry,
            "checkpoint_key": key,
            "response_value": value,
        }
    )


def _jwt_sub() -> str:
    token = os.getenv("KNOX_JWT") or os.getenv("TRINO_JWT") or ""
    parts = token.split(".")
    if len(parts) < 2:
        return "unknown"
    padded = parts[1] + "=" * (-len(parts[1]) % 4)
    try:
        payload = json.loads(base64.urlsafe_b64decode(padded.encode("ascii")))
    except (ValueError, json.JSONDecodeError):
        return "unknown"
    sub = payload.get("sub") if isinstance(payload, dict) else None
    return str(sub) if sub else "unknown"


def _default_dml() -> DmlFn:
    from entry_ops_mcp.trino_db import execute_dml

    return execute_dml
