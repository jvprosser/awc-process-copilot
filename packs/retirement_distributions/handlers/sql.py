"""Curated Impala SQL for distribution spine, signals, and specialist views."""

from __future__ import annotations

import os
import re
from typing import Any

_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_CATALOG_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_-]*$")


def validate_ident(name: str, kind: str = "identifier") -> str:
    if not _IDENT_RE.match(name):
        raise ValueError(f"Invalid {kind}: {name!r}")
    return name


def qualify(schema: str) -> str:
    schema = validate_ident(schema, "database")
    catalog = (os.getenv("TRINO_CATALOG") or "iceberg-base").strip()
    if not _CATALOG_RE.match(catalog):
        raise ValueError(f"Invalid catalog: {catalog!r}")
    return f'"{catalog}"."{schema}"'


def sql_quote(value: Any) -> str:
    if value is None:
        return "NULL"
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return str(value)
    text = str(value).replace("'", "''")
    return f"'{text}'"


def coerce_bool(value: Any) -> bool | None:
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    text = str(value).strip().lower()
    if text in {"true", "t", "1", "yes"}:
        return True
    if text in {"false", "f", "0", "no"}:
        return False
    return bool(value)


def distribution_spine_sql(claim_id: int | str, database: str) -> str:
    db = validate_ident(database, "database")
    cid = int(claim_id)
    return f"""
SELECT
  r.distribution_request_id,
  r.request_status_code,
  r.distribution_type_code,
  r.plan_id,
  r.participant_id,
  r.hold_or_aml_flag,
  r.requested_amount
FROM {qualify(db)}.distribution_request r
WHERE r.distribution_request_id = {cid}
LIMIT 1
""".strip()


def distribution_routing_signals_sql(claim_id: int | str, database: str) -> str:
    """One-row ingredients for playbook CEL. Lists are separate SELECTs."""
    db = validate_ident(database, "database")
    cid = int(claim_id)
    return f"""
WITH
qdro AS (
  SELECT COUNT(*) AS cnt
  FROM {qualify(db)}.distribution_qdro
  WHERE distribution_request_id = {cid}
    AND is_active = TRUE
),
emer AS (
  SELECT COALESCE(MAX(prior_count), 0) AS prior_count
  FROM {qualify(db)}.distribution_emergency_ytd
  WHERE distribution_request_id = {cid}
)
SELECT
  COALESCE(r.hold_or_aml_flag, FALSE) AS hold_or_aml_flag,
  r.requested_amount,
  h.hardship_category,
  h.documented_financial_need_amount,
  h.estimated_tax_withholding_amount,
  h.has_participant_self_certified,
  h.requires_substantiation_audit,
  COALESCE(p.plan_subject_to_qjsa, FALSE) AS plan_subject_to_qjsa,
  COALESCE(p.plan_mandates_loan_exhaustion, FALSE) AS plan_mandates_loan_exhaustion,
  part.participant_marital_status,
  COALESCE(part.spousal_consent_verified, FALSE) AS spousal_consent_verified,
  COALESCE(ln.available_plan_loan_capacity, 0) AS available_plan_loan_capacity,
  (qdro.cnt > 0) AS has_active_qdro_hold,
  emer.prior_count AS prior_emergency_distributions_this_year
FROM {qualify(db)}.distribution_request r
LEFT JOIN {qualify(db)}.distribution_hardship h
  ON h.distribution_request_id = r.distribution_request_id
LEFT JOIN {qualify(db)}.distribution_plan p ON p.plan_id = r.plan_id
LEFT JOIN {qualify(db)}.distribution_participant part
  ON part.participant_id = r.participant_id
LEFT JOIN {qualify(db)}.distribution_loan ln
  ON ln.distribution_request_id = r.distribution_request_id
CROSS JOIN qdro
CROSS JOIN emer
WHERE r.distribution_request_id = {cid}
LIMIT 1
""".strip()


def distribution_exception_view_sql(claim_id: int | str, database: str) -> str:
    db = validate_ident(database, "database")
    cid = int(claim_id)
    return f"""
SELECT exception_id, reason_code, queue, required_docs
FROM {qualify(db)}.distribution_exception
WHERE distribution_request_id = {cid}
""".strip()


def distribution_rmd_view_sql(claim_id: int | str, database: str) -> str:
    db = validate_ident(database, "database")
    cid = int(claim_id)
    return f"""
SELECT tax_year, required_amount, paid_amount, shortfall_amount, deadline
FROM {qualify(db)}.distribution_rmd
WHERE distribution_request_id = {cid}
LIMIT 1
""".strip()


def distribution_court_orders_sql(claim_id: int | str, database: str) -> str:
    db = validate_ident(database, "database")
    cid = int(claim_id)
    return f"""
SELECT court_order_id, docket_number, status_code
FROM {qualify(db)}.distribution_court_order
WHERE distribution_request_id = {cid}
  AND UPPER(COALESCE(status_code, '')) = 'PENDING'
""".strip()


def distribution_compliance_view_sql(claim_id: int | str, database: str) -> str:
    db = validate_ident(database, "database")
    cid = int(claim_id)
    return f"""
SELECT
  r.distribution_request_id,
  r.plan_id,
  r.participant_id,
  COALESCE(p.plan_subject_to_qjsa, FALSE) AS plan_subject_to_qjsa,
  COALESCE(p.plan_mandates_loan_exhaustion, FALSE) AS plan_mandates_loan_exhaustion,
  part.participant_marital_status,
  COALESCE(part.spousal_consent_verified, FALSE) AS spousal_consent_verified
FROM {qualify(db)}.distribution_request r
LEFT JOIN {qualify(db)}.distribution_plan p ON p.plan_id = r.plan_id
LEFT JOIN {qualify(db)}.distribution_participant part
  ON part.participant_id = r.participant_id
WHERE r.distribution_request_id = {cid}
LIMIT 1
""".strip()


def distribution_loan_summary_view_sql(claim_id: int | str, database: str) -> str:
    db = validate_ident(database, "database")
    cid = int(claim_id)
    return f"""
SELECT available_plan_loan_capacity, outstanding_loan_balance, max_loan_amount
FROM {qualify(db)}.distribution_loan
WHERE distribution_request_id = {cid}
LIMIT 1
""".strip()


def distribution_qdro_details_view_sql(claim_id: int | str, database: str) -> str:
    db = validate_ident(database, "database")
    cid = int(claim_id)
    return f"""
SELECT qdro_id, is_active, order_status_code, alternate_payee_name, hold_reason
FROM {qualify(db)}.distribution_qdro
WHERE distribution_request_id = {cid}
""".strip()


def insert_outbound_message_sql(row: dict[str, Any]) -> str:
    from entry_ops_mcp.sql_utils import get_agent_ops_schema

    ops = qualify(get_agent_ops_schema())
    return (
        f"INSERT INTO {ops}.outbound_message ("
        "message_id, pack_id, entry_id, purpose_code, channel_code, "
        "recipient_sha256, document_id, run_id, created_at"
        ") VALUES ("
        f"{sql_quote(str(row['message_id']))}, {sql_quote(row['pack_id'])}, "
        f"{sql_quote(str(row['entry_id']))}, "
        f"{sql_quote(row.get('purpose_code') or 'REQUEST_SELF_CERTIFICATION')}, "
        f"{sql_quote(row.get('channel_code') or 'LETTER')}, "
        f"{sql_quote(row.get('recipient_sha256'))}, {sql_quote(row.get('document_id'))}, "
        f"{sql_quote(row['run_id'])}, CURRENT_TIMESTAMP"
        ")"
    )
