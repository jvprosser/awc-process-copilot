"""Named write: insert one outbound client notice plus an audit receipt."""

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
from dist_tools import _parse_required_docs
from sql import (
    distribution_exception_view_sql,
    insert_outbound_message_sql,
    validate_ident,
)

QueryFn = Callable[[str], list[dict[str, Any]]]
DmlFn = Callable[[str], str]

_SELF_CERT_STEP = "RequestSelfCertification"
_SUBSTANTIATION_STEP = "RequestSubstantiation"
_NOTICE_STEPS = frozenset({_SELF_CERT_STEP, _SUBSTANTIATION_STEP})
_PURPOSE_BY_STEP = {
    _SELF_CERT_STEP: "REQUEST_SELF_CERTIFICATION",
    _SUBSTANTIATION_STEP: "REQUEST_SUBSTANTIATION",
}
_SELF_CERT_BODY = (
    "Please sign the hardship self-certification that you have an immediate "
    "and heavy financial need so we can continue processing your request."
)
_SUBSTANTIATION_FALLBACK = (
    "Please provide the documents required to substantiate this hardship "
    "so we can continue processing your request."
)
_DOC_COPY = {
    "medical_bills": "itemized medical bills (or EOBs) covering the requested amount",
    "hardship_attestation": "a signed hardship attestation",
}


def _default_database(database: str | None) -> str:
    return database or os.getenv("IMPALA_DATABASE", "retirement_distributions")


def _message_id(run_id: str, claim_id: str, purpose: str) -> str:
    return hashlib.sha256(f"{run_id}:{claim_id}:{purpose}".encode()).hexdigest()[:16]


def _need_dml(execute_dml: DmlFn | None) -> DmlFn:
    if execute_dml is not None:
        return execute_dml
    from entry_ops_mcp.trino_db import execute_dml as _dml

    return _dml


def _need_query(query_rows: QueryFn | None) -> QueryFn:
    if query_rows is not None:
        return query_rows
    from entry_ops_mcp.trino_db import query_rows as _qr

    return _qr


def _required_doc_codes(rows: list[dict[str, Any]]) -> list[str]:
    preferred = [
        r
        for r in rows
        if str(r.get("reason_code") or "") == "HARDSHIP_SUBSTANTIATION_MISSING"
    ]
    source = preferred or rows
    codes: list[str] = []
    seen: set[str] = set()
    for row in source:
        for code in _parse_required_docs(row.get("required_docs")):
            if code not in seen:
                seen.add(code)
                codes.append(code)
    return codes


def _substantiation_body(codes: list[str]) -> str:
    if not codes:
        return _SUBSTANTIATION_FALLBACK
    phrases: list[str] = []
    seen: set[str] = set()
    for code in codes:
        phrase = _DOC_COPY.get(code, code.replace("_", " "))
        if phrase not in seen:
            seen.add(phrase)
            phrases.append(phrase)
    return (
        "Please send the following so we can continue processing your hardship "
        "request: " + "; ".join(phrases) + "."
    )


def send_client_notice(
    run_id: str,
    event_json: str,
    database: str | None = None,
    *,
    execute_dml: DmlFn | None = None,
    query_rows: QueryFn | None = None,
) -> str:
    try:
        rid = validate_run_id(run_id)
        db = validate_ident(_default_database(database), "database")
        body = _parse_json_arg(event_json, "event_json")
    except ValueError as exc:
        return json.dumps({"error": str(exc)})

    claim_id = body.get("claim_id")
    next_step = str(body.get("next_step") or _SELF_CERT_STEP).strip()
    if claim_id in (None, ""):
        return json.dumps({"error": "event_json.claim_id is required"})
    if next_step not in _NOTICE_STEPS:
        return json.dumps(
            {
                "error": (
                    "event_json.next_step must be RequestSelfCertification "
                    "or RequestSubstantiation"
                )
            }
        )

    cid = int(claim_id)
    purpose = _PURPOSE_BY_STEP[next_step]
    required_docs: list[str] = []
    if next_step == _SUBSTANTIATION_STEP:
        qr = _need_query(query_rows)
        try:
            rows = qr(distribution_exception_view_sql(cid, db))
        except Exception as exc:
            return json.dumps({"error": str(exc), "claim_id": cid, "database": db})
        required_docs = _required_doc_codes(rows)
        text = _substantiation_body(required_docs)
    else:
        text = _SELF_CERT_BODY

    channel_code = str(body.get("channel_code") or "LETTER")
    message_id = _message_id(rid, str(claim_id), purpose)
    from entry_ops_mcp.document_store import save_entry_document

    try:
        saved = save_entry_document(
            "retirement_distributions",
            "distribution",
            cid,
            rid,
            "letter",
            text,
            playbook_required=True,
        )
    except (OSError, ValueError) as exc:
        return json.dumps(
            {
                "ok": False,
                "error": str(exc),
                "run_id": rid,
                "database": db,
                "audit_written": False,
            }
        )
    if not saved.get("ok"):
        return json.dumps(
            {
                "ok": False,
                "error": saved.get("error") or "notice document save failed",
                "run_id": rid,
                "database": db,
                "audit_written": False,
            }
        )
    document_id = saved.get("document_id")
    content_uri = saved.get("content_uri")
    object_version_id = saved.get("object_version_id")
    sha256 = saved.get("sha256")
    row = {
        "message_id": message_id,
        "pack_id": "retirement_distributions",
        "entry_id": str(cid),
        "purpose_code": purpose,
        "channel_code": channel_code,
        "recipient_sha256": None,
        "document_id": document_id,
        "run_id": rid,
    }
    dml = _need_dml(execute_dml)
    notice_sql = insert_outbound_message_sql(row)
    result = dml(notice_sql)
    if isinstance(result, str) and result.startswith("Error:"):
        return json.dumps({"error": result, "run_id": rid, "database": db})

    audit_event = {
        "run_id": rid,
        "claim_id": str(cid),
        "event_type": next_step,
        "next_step": next_step,
        "agent_role": "ClientCommunicationsAgent",
        "lane": "CUSTOMER_REMEDIATION",
        "terminal": False,
        "payload_json": {
            "message_id": message_id,
            "purpose_code": purpose,
            "channel_code": channel_code,
            "document_id": document_id,
            "sha256": sha256,
            "required_docs": required_docs,
        },
    }
    audit_sql = insert_audit_event_sql("retirement_distributions", audit_event)
    audit_result = dml(audit_sql)
    if isinstance(audit_result, str) and audit_result.startswith("Error:"):
        return json.dumps(
            {
                "ok": False,
                "error": audit_result,
                "run_id": rid,
                "database": db,
                "table": "outbound_message",
                "message_id": message_id,
                "audit_written": False,
            }
        )
    return json.dumps(
        {
            "ok": True,
            "run_id": rid,
            "database": db,
            "table": "outbound_message",
            "audit_table": "agent_run_audit",
            "message_id": message_id,
            "entry_id": str(cid),
            "claim_id": cid,
            "purpose_code": purpose,
            "channel_code": channel_code,
            "document_id": document_id,
            "content_uri": content_uri,
            "object_version_id": object_version_id,
            "sha256": sha256,
            "required_docs": required_docs,
            "next_step": next_step,
            "agent_role": "ClientCommunicationsAgent",
            "lane": "CUSTOMER_REMEDIATION",
        }
    )
