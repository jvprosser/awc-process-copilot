"""Named write: insert one pd_task row (no free SQL)."""

from __future__ import annotations

import hashlib
import json
import os
from typing import Any, Callable

from iceberg_mcp_server_claims.tools.audit_tools import (
    _parse_json_arg,
    insert_audit_event_sql,
    validate_run_id,
)
from iceberg_mcp_server_claims.tools.claim_sql import qualify, sql_quote, validate_ident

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


def _message_id(run_id: str, claim_id: str, purpose: str) -> int:
    digest = hashlib.sha256(f"{run_id}:{claim_id}:{purpose}".encode()).hexdigest()
    return int(digest[:15], 16)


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


def intake_incident_number_sql(database: str, claim_id: int) -> str:
    db = validate_ident(database, "database")
    return f"""
SELECT incident_report_number
FROM {qualify(db)}.claim_police_intake
WHERE claim_id = {int(claim_id)}
  AND incident_report_number IS NOT NULL
  AND TRIM(incident_report_number) <> ''
ORDER BY collected_at DESC
LIMIT 1
""".strip()


def existing_collect_sms_sql(database: str, claim_id: int) -> str:
    db = validate_ident(database, "database")
    return f"""
SELECT message_id, to_phone, body_text, run_id
FROM {qualify(db)}.claim_outbound_message
WHERE claim_id = {int(claim_id)}
  AND purpose_code = '{_SMS_PURPOSE}'
ORDER BY created_at DESC
LIMIT 1
""".strip()


def insert_pd_task_sql(database: str, row: dict[str, Any]) -> str:
    db = validate_ident(database, "database")
    loss_id = row.get("loss_event_id")
    loss_sql = "NULL" if loss_id in (None, "") else str(int(loss_id))
    due = row.get("due_date")
    due_sql = "NULL" if due in (None, "") else f"CAST({sql_quote(str(due)[:10])} AS DATE)"
    incident = row.get("incident_report_number")
    incident_sql = "NULL" if incident in (None, "") else sql_quote(str(incident).strip())
    return (
        f"INSERT INTO {qualify(db)}.pd_task ("
        "pd_task_id, claim_id, loss_event_id, task_type_code, "
        "task_status_code, due_date, incident_report_number, run_id, created_at"
        ") VALUES ("
        f"{int(row['pd_task_id'])}, {int(row['claim_id'])}, {loss_sql}, "
        f"{sql_quote(row['task_type_code'])}, {sql_quote(row.get('task_status_code') or 'OPEN')}, "
        f"{due_sql}, {incident_sql}, {sql_quote(row['run_id'])}, CURRENT_TIMESTAMP"
        ")"
    )


def insert_outbound_message_sql(database: str, row: dict[str, Any]) -> str:
    db = validate_ident(database, "database")
    return (
        f"INSERT INTO {qualify(db)}.claim_outbound_message ("
        "message_id, claim_id, channel_code, to_phone, body_text, "
        "purpose_code, run_id, created_at"
        ") VALUES ("
        f"{int(row['message_id'])}, {int(row['claim_id'])}, "
        f"{sql_quote(row.get('channel_code') or 'SMS')}, "
        f"{sql_quote(row.get('to_phone'))}, {sql_quote(row['body_text'])}, "
        f"{sql_quote(row['purpose_code'])}, {sql_quote(row['run_id'])}, "
        "CURRENT_TIMESTAMP"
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
    from iceberg_mcp_server_claims.tools.impala_tools import query_rows as _qr

    return _qr


def _need_dml(execute_dml: DmlFn | None) -> DmlFn:
    if execute_dml is not None:
        return execute_dml
    from iceberg_mcp_server_claims.tools.impala_tools import execute_dml as _dml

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
    to_phone = None
    sms_written = False
    sms_already_sent = False
    letter_subject = None
    letter_body = None
    letter_content = None
    letter_path = None

    if task_type == "COLLECT_INCIDENT_NUMBER":
        try:
            sms_template = _collect_sms_body()
        except (OSError, ValueError) as exc:
            return json.dumps({"error": str(exc), "run_id": rid, "database": db})

    if task_type == "REQUEST_POLICE_REPORT":
        qr = _need_query(query_rows)
        try:
            intake_rows = qr(intake_incident_number_sql(db, cid))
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

    row = {
        "pd_task_id": _task_id(rid, str(claim_id), task_type),
        "claim_id": cid,
        "loss_event_id": body.get("loss_event_id"),
        "task_type_code": task_type,
        "task_status_code": "OPEN",
        "due_date": body.get("due_date"),
        "incident_report_number": incident,
        "run_id": rid,
    }
    dml = _need_dml(execute_dml)
    sql = insert_pd_task_sql(db, row)
    result = dml(sql)
    if isinstance(result, str) and result.startswith("Error:"):
        return json.dumps({"error": result, "run_id": rid, "database": db})

    if task_type == "COLLECT_INCIDENT_NUMBER":
        qr = _need_query(query_rows)
        try:
            existing = qr(existing_collect_sms_sql(db, cid))
        except Exception as exc:
            return json.dumps({"error": str(exc), "run_id": rid, "database": db})
        if existing:
            sms_already_sent = True
            sms_body = existing[0].get("body_text") or sms_template
            to_phone = existing[0].get("to_phone")
        else:
            try:
                phone_rows = qr(insured_phone_sql(db, cid))
            except Exception as exc:
                return json.dumps({"error": str(exc), "run_id": rid, "database": db})
            to_phone = phone_rows[0].get("phone_number") if phone_rows else None
            sms_body = sms_template
            msg = {
                "message_id": _message_id(rid, str(claim_id), _SMS_PURPOSE),
                "claim_id": cid,
                "channel_code": "SMS",
                "to_phone": to_phone,
                "body_text": sms_body,
                "purpose_code": _SMS_PURPOSE,
                "run_id": rid,
            }
            sms_sql = insert_outbound_message_sql(db, msg)
            sms_result = dml(sms_sql)
            if isinstance(sms_result, str) and sms_result.startswith("Error:"):
                return json.dumps(
                    {
                        "ok": False,
                        "error": sms_result,
                        "run_id": rid,
                        "database": db,
                        "table": "pd_task",
                        "pd_task_id": row["pd_task_id"],
                        "sms_written": False,
                    }
                )
            sms_written = True

    if letter_content:
        from entry_ops_core.entry import save_entry_artifact

        try:
            saved = save_entry_artifact(
                "claims",
                cid,
                "letter",
                letter_content,
                playbook_required=True,
            )
        except (OSError, ValueError) as exc:
            return json.dumps(
                {
                    "ok": False,
                    "error": str(exc),
                    "run_id": rid,
                    "database": db,
                    "table": "pd_task",
                    "pd_task_id": row["pd_task_id"],
                    "letter_written": False,
                }
            )
        letter_path = saved["file_path"]

    step = _TASK_TO_STEP[task_type]
    payload_json: dict[str, Any] = {
        "pd_task_id": row["pd_task_id"],
        "task_type_code": task_type,
        "task_status_code": "OPEN",
    }
    if incident:
        payload_json["incident_report_number"] = incident
    if task_type == "COLLECT_INCIDENT_NUMBER":
        payload_json["channel_code"] = "SMS"
        payload_json["to_phone"] = to_phone
        payload_json["sms_written"] = sms_written
        payload_json["sms_already_sent"] = sms_already_sent
    if task_type == "REQUEST_POLICE_REPORT":
        payload_json["letter_written"] = letter_path is not None
        if letter_subject:
            payload_json["letter_subject"] = letter_subject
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
    audit_sql = insert_audit_event_sql(db, audit_event)
    audit_result = dml(audit_sql)
    if isinstance(audit_result, str) and audit_result.startswith("Error:"):
        return json.dumps(
            {
                "ok": False,
                "error": audit_result,
                "run_id": rid,
                "database": db,
                "table": "pd_task",
                "pd_task_id": row["pd_task_id"],
                "audit_written": False,
            }
        )
    out: dict[str, Any] = {
        "ok": True,
        "run_id": rid,
        "database": db,
        "table": "pd_task",
        "audit_table": "agent_run_audit",
        "pd_task_id": row["pd_task_id"],
        "claim_id": row["claim_id"],
        "task_type_code": task_type,
        "task_status_code": "OPEN",
        "next_step": step,
    }
    if incident:
        out["incident_report_number"] = incident
    if task_type == "COLLECT_INCIDENT_NUMBER":
        out["sms_table"] = "claim_outbound_message"
        out["sms_body"] = sms_body
        out["to_phone"] = to_phone
        out["channel_code"] = "SMS"
        out["sms_written"] = sms_written
        out["sms_already_sent"] = sms_already_sent
    if task_type == "REQUEST_POLICE_REPORT":
        out["letter_written"] = letter_path is not None
        if letter_subject:
            out["letter_subject"] = letter_subject
            out["letter_body"] = letter_body
            out["letter_path"] = letter_path
    return json.dumps(out)

