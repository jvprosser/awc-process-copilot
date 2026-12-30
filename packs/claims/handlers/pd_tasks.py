"""Named write: record one PD work item on agent_run_audit (no free SQL)."""

from __future__ import annotations

import hashlib
import json
import os
from typing import Any, Callable

from entry_ops_mcp.audit_writer import (
    _parse_json_arg,
    insert_audit_event_sql,
    validate_run_id,
)
from entry_ops_mcp.sql_utils import get_agent_ops_schema
from claim_sql import qualify, sql_quote, validate_ident

QueryFn = Callable[[str], list[dict[str, Any]]]
DmlFn = Callable[[str], str]

_TASK_TYPES = frozenset(
    {
        "COLLECT_INCIDENT_NUMBER",
        "REQUEST_POLICE_REPORT",
        "DETERMINE_FAULT",
        "PD_REVIEW",
    }
)
_TASK_TO_STEP = {
    "COLLECT_INCIDENT_NUMBER": "CollectIncidentReportNumber",
    "REQUEST_POLICE_REPORT": "RequestPoliceReport",
    "DETERMINE_FAULT": "DetermineFault",
    "PD_REVIEW": "PdClaimsReview",
}
_SMS_PURPOSE = "COLLECT_INCIDENT_REPORT_NUMBER"


def _default_database(database: str | None) -> str:
    return database or os.getenv("IMPALA_DATABASE", "car_insurance_claims")


def _task_id(run_id: str, claim_id: str, task_type: str) -> int:
    digest = hashlib.sha256(f"{run_id}:{claim_id}:{task_type}".encode()).hexdigest()
    return int(digest[:15], 16)


def _message_id(run_id: str, claim_id: str, purpose: str) -> str:
    return hashlib.sha256(f"{run_id}:{claim_id}:{purpose}".encode()).hexdigest()[:16]


def _optional(value: Any) -> Any:
    return None if value in (None, "") else value


def _recipient_sha256(phone: Any) -> str | None:
    if phone in (None, ""):
        return None
    normalized = str(phone).strip()
    if not normalized:
        return None
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def _ops_table(name: str) -> str:
    return f"{qualify(get_agent_ops_schema())}.{name}"


def insured_phone_sql(database: str, claim_id: int) -> str:
    db = validate_ident(database, "database")
    return f"""
SELECT pe.phone_number
FROM {qualify(db)}.claim_party_role cpr
INNER JOIN {qualify(db)}.person pe ON pe.party_id = cpr.party_id
WHERE cpr.claim_id = {int(claim_id)}
  AND cpr.role_type_code = 'INSURED'
  AND cpr.is_current_assignment = TRUE
LIMIT 1
""".strip()


def intake_incident_number_sql(claim_id: int) -> str:
    return f"""
SELECT TRIM(response_value) AS incident_report_number
FROM {_ops_table("entry_checkpoint_response")}
WHERE pack_id = 'claims'
  AND entry_id = {sql_quote(str(int(claim_id)))}
  AND checkpoint_key = 'incident_report_number'
  AND response_value IS NOT NULL
  AND TRIM(response_value) <> ''
ORDER BY created_at DESC
LIMIT 1
""".strip()


def existing_collect_sms_sql(claim_id: int) -> str:
    return f"""
SELECT message_id, recipient_sha256, document_id, run_id
FROM {_ops_table("outbound_message")}
WHERE pack_id = 'claims'
  AND entry_id = {sql_quote(str(int(claim_id)))}
  AND purpose_code = '{_SMS_PURPOSE}'
ORDER BY created_at DESC
LIMIT 1
""".strip()


def insert_outbound_message_sql(row: dict[str, Any]) -> str:
    return (
        f"INSERT INTO {_ops_table('outbound_message')} ("
        "message_id, pack_id, entry_id, purpose_code, channel_code, "
        "recipient_sha256, document_id, run_id, created_at"
        ") VALUES ("
        f"{sql_quote(str(row['message_id']))}, {sql_quote(row['pack_id'])}, "
        f"{sql_quote(str(row['entry_id']))}, {sql_quote(row['purpose_code'])}, "
        f"{sql_quote(row.get('channel_code') or 'SMS')}, "
        f"{sql_quote(row.get('recipient_sha256'))}, {sql_quote(row.get('document_id'))}, "
        f"{sql_quote(row['run_id'])}, CURRENT_TIMESTAMP"
        ")"
    )


def _collect_sms_body() -> str:
    from entry_ops_core.claim_templates import render_claim_message

    text = render_claim_message("collect_incident_sms")
    if not isinstance(text, str) or not text:
        raise ValueError("collect_incident_sms template is empty")
    if "CLM-" in text:
        raise ValueError("collect_incident_sms must not include a claim number")
    return text


def _police_letter(incident: str) -> tuple[str, str, str]:
    from entry_ops_core.claim_templates import render_claim_message

    rendered = render_claim_message(
        "police_report_request",
        {"incident_report_number": incident},
    )
    if not isinstance(rendered, dict):
        raise ValueError("police_report_request template must be a subject and body")
    subject = str(rendered.get("subject") or "").strip()
    body = str(rendered.get("body") or "").strip()
    if not subject or not body:
        raise ValueError("police_report_request template is missing subject or body")
    if incident not in subject or incident not in body:
        raise ValueError("police-report letter must include the incident report number")
    if "CLM-" in subject or "CLM-" in body:
        raise ValueError("police-report letter must not use a CLM number")
    return subject, body, f"Subject: {subject}\n\n{body}"


def _need_query(query_rows: QueryFn | None) -> QueryFn:
    if query_rows is not None:
        return query_rows
    from entry_ops_mcp.trino_db import query_rows as _qr

    return _qr


def _need_dml(execute_dml: DmlFn | None) -> DmlFn:
    if execute_dml is not None:
        return execute_dml
    from entry_ops_mcp.trino_db import execute_dml as _dml

    return _dml


def create_pd_task(
    run_id: str,
    event_json: str,
    database: str | None = None,
    *,
    query_rows: QueryFn | None = None,
    execute_dml: DmlFn | None = None,
) -> str:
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
                "error": "event_json.task_type_code must be COLLECT_INCIDENT_NUMBER, "
                "REQUEST_POLICE_REPORT, DETERMINE_FAULT, or PD_REVIEW",
            }
        )

    cid = int(claim_id)
    incident = None
    sms_body = None
    sms_template = None
    recipient_sha256 = None
    sms_written = False
    sms_already_sent = False
    letter_subject = None
    letter_body = None
    letter_content = None
    letter_written = False
    letter_error = None
    document_id = None
    content_uri = None
    object_version_id = None
    sha256 = None
    message_id = None

    if task_type == "COLLECT_INCIDENT_NUMBER":
        try:
            sms_template = _collect_sms_body()
        except (OSError, ValueError) as exc:
            return json.dumps({"error": str(exc), "run_id": rid, "database": db})

    if task_type == "REQUEST_POLICE_REPORT":
        qr = _need_query(query_rows)
        try:
            intake_rows = qr(intake_incident_number_sql(cid))
        except Exception as exc:
            return json.dumps({"error": str(exc), "run_id": rid, "database": db})
        incident = (intake_rows[0].get("incident_report_number") if intake_rows else None)
        if isinstance(incident, str):
            incident = incident.strip() or None
        if incident:
            try:
                letter_subject, letter_body, letter_content = _police_letter(incident)
            except (OSError, ValueError) as exc:
                return json.dumps({"error": str(exc), "run_id": rid, "database": db})

    pd_task_id = _task_id(rid, str(claim_id), task_type)
    dml = _need_dml(execute_dml)

    if task_type == "COLLECT_INCIDENT_NUMBER":
        qr = _need_query(query_rows)
        try:
            existing = qr(existing_collect_sms_sql(cid))
        except Exception as exc:
            return json.dumps({"error": str(exc), "run_id": rid, "database": db})
        if existing:
            sms_already_sent = True
            sms_body = sms_template
            message_id = existing[0].get("message_id")
            recipient_sha256 = existing[0].get("recipient_sha256")
            document_id = existing[0].get("document_id")
        else:
            try:
                phone_rows = qr(insured_phone_sql(db, cid))
            except Exception as exc:
                return json.dumps({"error": str(exc), "run_id": rid, "database": db})
            to_phone = phone_rows[0].get("phone_number") if phone_rows else None
            recipient_sha256 = _recipient_sha256(to_phone)
            sms_body = sms_template
            from entry_ops_mcp.document_store import save_entry_document

            try:
                saved = save_entry_document(
                    "claims",
                    "claim",
                    cid,
                    rid,
                    "sms",
                    sms_body,
                    sms_written=True,
                )
            except (OSError, ValueError) as exc:
                return json.dumps(
                    {
                        "ok": False,
                        "error": str(exc),
                        "run_id": rid,
                        "database": db,
                        "sms_written": False,
                        "audit_written": False,
                    }
                )
            if not saved.get("ok"):
                return json.dumps(
                    {
                        "ok": False,
                        "error": saved.get("error") or "sms document save failed",
                        "run_id": rid,
                        "database": db,
                        "sms_written": False,
                        "audit_written": False,
                    }
                )
            document_id = saved.get("document_id")
            content_uri = saved.get("content_uri")
            object_version_id = saved.get("object_version_id")
            sha256 = saved.get("sha256")
            message_id = _message_id(rid, str(claim_id), _SMS_PURPOSE)
            sms_sql = insert_outbound_message_sql(
                {
                    "message_id": message_id,
                    "pack_id": "claims",
                    "entry_id": str(cid),
                    "channel_code": "SMS",
                    "purpose_code": _SMS_PURPOSE,
                    "recipient_sha256": recipient_sha256,
                    "document_id": document_id,
                    "run_id": rid,
                }
            )
            sms_result = dml(sms_sql)
            if isinstance(sms_result, str) and sms_result.startswith("Error:"):
                return json.dumps(
                    {
                        "ok": False,
                        "error": sms_result,
                        "run_id": rid,
                        "database": db,
                        "table": "agent_run_audit",
                        "pd_task_id": pd_task_id,
                        "sms_written": False,
                    }
                )
            sms_written = True

    if letter_content:
        from entry_ops_mcp.document_store import save_entry_document

        try:
            saved = save_entry_document(
                "claims",
                "claim",
                cid,
                rid,
                "letter",
                letter_content,
                playbook_required=True,
            )
        except (OSError, ValueError) as exc:
            return json.dumps(
                {
                    "ok": False,
                    "error": str(exc),
                    "letter_error": str(exc),
                    "run_id": rid,
                    "database": db,
                    "table": "agent_run_audit",
                    "pd_task_id": pd_task_id,
                    "letter_written": False,
                    "audit_written": False,
                }
            )
        letter_written = bool(saved.get("ok"))
        if not letter_written:
            letter_error = str(saved.get("error") or "letter save failed")
            return json.dumps(
                {
                    "ok": False,
                    "error": letter_error,
                    "letter_error": letter_error,
                    "run_id": rid,
                    "database": db,
                    "table": "agent_run_audit",
                    "pd_task_id": pd_task_id,
                    "letter_written": False,
                    "audit_written": False,
                }
            )
        document_id = saved.get("document_id")
        content_uri = saved.get("content_uri")
        object_version_id = saved.get("object_version_id")
        sha256 = saved.get("sha256")

    step = _TASK_TO_STEP[task_type]
    payload_json: dict[str, Any] = dict(body)
    payload_json.update(
        {
            "work_item_kind": "pd_task",
            "pd_task_id": pd_task_id,
            "claim_id": cid,
            "task_type_code": task_type,
            "task_status_code": "OPEN",
            "incident_report_number": incident,
            "run_id": rid,
            "loss_event_id": _optional(body.get("loss_event_id")),
            "due_date": _optional(body.get("due_date")),
        }
    )
    if task_type == "COLLECT_INCIDENT_NUMBER":
        payload_json["channel_code"] = "SMS"
        payload_json["recipient_sha256"] = recipient_sha256
        payload_json["message_id"] = message_id
        payload_json["document_id"] = document_id
        payload_json["sha256"] = sha256
        payload_json["sms_written"] = sms_written
        payload_json["sms_already_sent"] = sms_already_sent
    if task_type == "REQUEST_POLICE_REPORT":
        payload_json["letter_written"] = letter_written
        if letter_subject:
            payload_json["letter_subject"] = letter_subject
        if letter_written:
            payload_json["document_id"] = document_id
            payload_json["content_uri"] = content_uri
            payload_json["object_version_id"] = object_version_id
            payload_json["sha256"] = sha256
    audit_event = {
        "run_id": rid,
        "claim_id": str(claim_id),
        "event_type": step,
        "next_step": step,
        "agent_role": "PdClaimsAgent",
        "lane": "PD",
        "terminal": False,
        "payload_json": payload_json,
    }
    audit_sql = insert_audit_event_sql("claims", audit_event)
    audit_result = dml(audit_sql)
    if isinstance(audit_result, str) and audit_result.startswith("Error:"):
        return json.dumps(
            {
                "ok": False,
                "error": audit_result,
                "run_id": rid,
                "database": db,
                "table": "agent_run_audit",
                "audit_table": "agent_run_audit",
                "pd_task_id": pd_task_id,
                "audit_written": False,
            }
        )
    out: dict[str, Any] = {
        "ok": True,
        "run_id": rid,
        "database": db,
        "table": "agent_run_audit",
        "audit_table": "agent_run_audit",
        "pd_task_id": pd_task_id,
        "claim_id": cid,
        "task_type_code": task_type,
        "task_status_code": "OPEN",
        "next_step": step,
    }
    if incident:
        out["incident_report_number"] = incident
    if task_type == "COLLECT_INCIDENT_NUMBER":
        out["channel_code"] = "SMS"
        out["sms_written"] = sms_written
        out["sms_already_sent"] = sms_already_sent
        out["message_id"] = message_id
        out["recipient_sha256"] = recipient_sha256
        out["document_id"] = document_id
        out["content_uri"] = content_uri
        out["object_version_id"] = object_version_id
        out["sha256"] = sha256
    if task_type == "REQUEST_POLICE_REPORT":
        out["letter_written"] = letter_written
        if letter_subject:
            out["letter_subject"] = letter_subject
            out["letter_body"] = letter_body
        if letter_written:
            out["document_id"] = document_id
            out["content_uri"] = content_uri
            out["object_version_id"] = object_version_id
            out["sha256"] = sha256
        if letter_error:
            out["letter_error"] = letter_error
    return json.dumps(out)
