"""Named write: record one litigation work item on agent_run_audit (no free SQL)."""

from __future__ import annotations

import hashlib
import json
import os
from typing import Any

from entry_ops_mcp.audit_writer import (
    _parse_json_arg,
    insert_audit_event_sql,
    validate_run_id,
)
from claim_sql import validate_ident

_TASK_TYPES = frozenset({"COMPLETE_FILE", "ESCALATE_DISCOVERY", "DRAFT_HOLD"})
_TASK_TO_STEP = {
    "COMPLETE_FILE": "CompleteLitigationFile",
    "ESCALATE_DISCOVERY": "EscalateDiscovery",
}


def _default_database(database: str | None) -> str:
    return database or os.getenv("IMPALA_DATABASE", "car_insurance_claims")


def _task_id(run_id: str, claim_id: str, task_type: str) -> int:
    digest = hashlib.sha256(f"{run_id}:{claim_id}:{task_type}".encode()).hexdigest()
    return int(digest[:15], 16)


def _optional(value: Any) -> Any:
    return None if value in (None, "") else value


def create_litigation_task(
    run_id: str,
    event_json: str,
    database: str | None = None,
) -> str:
    from entry_ops_mcp.trino_db import execute_dml

    try:
        rid = validate_run_id(run_id)
        db = validate_ident(_default_database(database), "database")
        body = _parse_json_arg(event_json, "event_json")
    except ValueError as exc:
        return json.dumps({"error": str(exc)})

    claim_id = body.get("claim_id")
    task_type = str(body.get("task_type_code") or "").strip().upper()
    if claim_id in (None, ""):
        return json.dumps({"error": "event_json.claim_id is required"})
    if task_type not in _TASK_TYPES:
        return json.dumps(
            {
                "error": "event_json.task_type_code must be COMPLETE_FILE, "
                "ESCALATE_DISCOVERY, or DRAFT_HOLD",
            }
        )

    cid = int(claim_id)
    litigation_task_id = _task_id(rid, str(claim_id), task_type)
    if task_type == "DRAFT_HOLD":
        step = str(body.get("next_step") or "").strip() or "DraftHold"
    else:
        step = _TASK_TO_STEP[task_type]

    payload_json: dict[str, Any] = dict(body)
    payload_json.update(
        {
            "work_item_kind": "litigation_task",
            "litigation_task_id": litigation_task_id,
            "litigation_case_id": _optional(body.get("litigation_case_id")),
            "claim_id": cid,
            "task_type_code": task_type,
            "task_status_code": "OPEN",
            "due_date": _optional(body.get("due_date")),
            "run_id": rid,
        }
    )
    audit_event = {
        "run_id": rid,
        "claim_id": str(claim_id),
        "event_type": step,
        "next_step": step,
        "agent_role": "LitigationAgent",
        "lane": "LITIGATION",
        "terminal": False,
        "payload_json": payload_json,
    }
    audit_sql = insert_audit_event_sql("claims", audit_event)
    audit_result = execute_dml(audit_sql)
    if isinstance(audit_result, str) and audit_result.startswith("Error:"):
        return json.dumps(
            {
                "ok": False,
                "error": audit_result,
                "run_id": rid,
                "database": db,
                "table": "agent_run_audit",
                "audit_table": "agent_run_audit",
                "litigation_task_id": litigation_task_id,
                "audit_written": False,
            }
        )
    return json.dumps(
        {
            "ok": True,
            "run_id": rid,
            "database": db,
            "table": "agent_run_audit",
            "audit_table": "agent_run_audit",
            "litigation_task_id": litigation_task_id,
            "claim_id": cid,
            "task_type_code": task_type,
            "task_status_code": "OPEN",
        }
    )
