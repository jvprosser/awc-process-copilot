"""Curated SQL for claim spine and routing signals (no free-form joins)."""

from __future__ import annotations

from typing import Any

from entry_ops_mcp.sql_utils import (
    coerce_bool,
    get_agent_ops_schema,
    qualify,
    sql_quote,
    validate_ident,
)

def claim_spine_sql(claim_id: int | str, database: str) -> str:
    db = validate_ident(database, "database")
    cid = int(claim_id)
    return f"""
SELECT
  c.claim_id,
  c.claim_number,
  c.claim_status_code,
  c.litigation_indicator,
  c.subrogation_indicator,
  c.fraudulent_claim_indicator,
  c.total_loss_indicator,
  c.loss_event_id,
  le.loss_cause_code,
  le.loss_date,
  c.policy_id,
  p.policy_number,
  p.policy_status_code,
  p.effective_date,
  p.expiration_date,
  p.cancellation_date,
  c.insurable_object_id,
  v.vin,
  CASE WHEN pio.policy_id IS NOT NULL THEN TRUE ELSE FALSE END AS policy_covers_vehicle,
  c.policy_coverage_id,
  cov.coverage_type_code,
  cl.claim_lifecycle_id
FROM {qualify(db)}.claim c
LEFT JOIN {qualify(db)}.loss_event le ON c.loss_event_id = le.loss_event_id
LEFT JOIN {qualify(db)}.insurance_policy p ON c.policy_id = p.policy_id
LEFT JOIN {qualify(db)}.vehicle v ON c.insurable_object_id = v.insurable_object_id
LEFT JOIN {qualify(db)}.policy_insurable_object pio
  ON pio.policy_id = c.policy_id
 AND pio.insurable_object_id = c.insurable_object_id
 AND pio.expiration_date IS NULL
LEFT JOIN {qualify(db)}.policy_coverage pc ON c.policy_coverage_id = pc.policy_coverage_id
LEFT JOIN {qualify(db)}.coverage cov ON pc.coverage_id = cov.coverage_id
LEFT JOIN {qualify(db)}.claim_lifecycle cl ON cl.claim_id = c.claim_id
WHERE c.claim_id = {cid}
LIMIT 1
""".strip()


def list_adjuster_open_claims_sql(party_id: int | str, database: str) -> str:
    """Claims currently assigned to an adjuster and not CLOSED."""
    db = validate_ident(database, "database")
    pid = int(party_id)
    return f"""
SELECT
  c.claim_id,
  c.claim_number,
  c.claim_status_code,
  pe.first_name,
  pe.last_name
FROM {qualify(db)}.claim c
INNER JOIN {qualify(db)}.claim_party_role r
  ON r.claim_id = c.claim_id
 AND r.role_type_code = 'ADJUSTER'
 AND r.is_current_assignment = TRUE
 AND r.party_id = {pid}
LEFT JOIN {qualify(db)}.person pe ON pe.party_id = r.party_id
WHERE UPPER(COALESCE(c.claim_status_code, '')) <> 'CLOSED'
ORDER BY c.claim_id
""".strip()


def claim_roles_sql(claim_id: int | str, database: str) -> str:
    db = validate_ident(database, "database")
    cid = int(claim_id)
    return f"""
SELECT claim_party_role_id, party_id, role_type_code, is_current_assignment
FROM {qualify(db)}.claim_party_role
WHERE claim_id = {cid}
  AND is_current_assignment = TRUE
""".strip()


def claim_insured_operators_sql(claim_id: int | str, database: str) -> str:
    """Insured-operator rows for playbook CEL (citation / exclusion / unlawful)."""
    db = validate_ident(database, "database")
    cid = int(claim_id)
    return f"""
SELECT
  ld.driver_id,
  ld.was_cited_indicator,
  ld.impairment_suspected_indicator,
  d.license_status_code,
  CASE WHEN pd.driver_id IS NOT NULL THEN TRUE ELSE FALSE END AS on_policy,
  pd.is_excluded_driver
FROM {qualify(db)}.loss_driver ld
LEFT JOIN {qualify(db)}.driver d ON d.driver_id = ld.driver_id
INNER JOIN {qualify(db)}.claim c ON c.claim_id = ld.claim_id
LEFT JOIN {qualify(db)}.policy_driver pd
  ON pd.policy_id = c.policy_id
 AND pd.driver_id = ld.driver_id
 AND pd.expiration_date IS NULL
WHERE ld.claim_id = {cid}
  AND ld.driver_role_code = 'INSURED_OPERATOR'
""".strip()


def claim_routing_signals_sql(claim_id: int | str, database: str) -> str:
    """Impala-friendly signals SQL (no scalar COUNT(*)>0 subqueries).

    Nested ``(SELECT COUNT(*) > 0 …)`` plans frequently hang or mis-optimize
    on Iceberg V2 under Impala. Aggregate CTEs + CROSS JOIN stay one row each.
    Playbook CEL evaluates docket/discovery/operator/policy predicates from
    projected columns plus ``claim_insured_operators_sql``.
    """
    db = validate_ident(database, "database")
    cid = int(claim_id)
    ops = qualify(get_agent_ops_schema())
    entry = sql_quote(str(cid))
    return f"""
WITH
sub AS (
  SELECT COUNT(*) AS cnt,
         MIN(subrogation_case_id) AS subrogation_case_id,
         MIN(subrogation_status_code) AS subrogation_status_code
  FROM {qualify(db)}.subrogation_case WHERE claim_id = {cid}
),
lit AS (
  SELECT COUNT(*) AS cnt,
         MIN(litigation_case_id) AS litigation_case_id,
         MIN(docket_number) AS docket_number,
         MIN(defense_counsel_party_id) AS defense_counsel_party_id,
         MIN(plaintiff_counsel_party_id) AS plaintiff_counsel_party_id,
         MIN(served_date) AS served_date,
         MIN(filed_date) AS filed_date,
         MIN(closed_date) AS closed_date,
         MIN(litigation_status_code) AS litigation_status_code
  FROM {qualify(db)}.litigation_case WHERE claim_id = {cid}
),
inj AS (
  SELECT COUNT(*) AS cnt FROM {qualify(db)}.claim_injury WHERE claim_id = {cid}
),
pr AS (
  SELECT COUNT(*) AS cnt, MIN(police_report_id) AS police_report_id
  FROM {qualify(db)}.police_report
  WHERE claim_id = {cid}
    AND (
      (narrative_summary IS NOT NULL AND TRIM(narrative_summary) <> '')
      OR report_datetime IS NOT NULL
    )
),
intake_latest AS (
  SELECT TRIM(report_number) AS incident_report_number,
         ROW_NUMBER() OVER (ORDER BY created_at DESC, police_report_id DESC) AS rn
  FROM {qualify(db)}.police_report
  WHERE claim_id = {cid}
    AND report_number IS NOT NULL
    AND TRIM(report_number) <> ''
),
intake AS (
  SELECT COUNT(*) AS cnt,
         MAX(incident_report_number) AS incident_report_number
  FROM intake_latest
  WHERE rn = 1
),
sms AS (
  SELECT COUNT(*) AS cnt
  FROM {ops}.outbound_message
  WHERE pack_id = 'claims'
    AND entry_id = {entry}
    AND purpose_code = 'COLLECT_INCIDENT_REPORT_NUMBER'
),
fd AS (
  SELECT COUNT(*) AS cnt, MIN(fault_determination_id) AS fault_determination_id
  FROM {qualify(db)}.fault_determination WHERE claim_id = {cid}
),
ofr AS (
  SELECT COUNT(*) AS cnt,
         SUM(CASE WHEN offer_status_code = 'EXTENDED' THEN 1 ELSE 0 END) AS extended_cnt,
         SUM(CASE WHEN offer_status_code = 'ACCEPTED' THEN 1 ELSE 0 END) AS accepted_cnt
  FROM {qualify(db)}.claim_offer WHERE claim_id = {cid}
),
pay AS (
  SELECT COUNT(*) AS cnt FROM {qualify(db)}.claim_payment WHERE claim_id = {cid}
),
rec AS (
  SELECT COUNT(*) AS cnt FROM {qualify(db)}.claim_recovery WHERE claim_id = {cid}
),
res AS (
  SELECT COUNT(*) AS cnt FROM {qualify(db)}.claim_reserve
  WHERE claim_id = {cid} AND is_current = TRUE
),
fa AS (
  SELECT COUNT(*) AS cnt,
         MIN(fraud_assessment_id) AS fraud_assessment_id,
         MIN(outcome_code) AS fraud_outcome_code
  FROM {qualify(db)}.fraud_assessment
  WHERE claim_id = {cid} AND outcome_code IN ('SUSPECTED', 'PENDING')
),
doc AS (
  SELECT COUNT(*) AS cnt FROM {qualify(db)}.claim_document WHERE claim_id = {cid}
)
SELECT
  (sub.cnt > 0) AS has_subrogation_case,
  sub.subrogation_case_id,
  sub.subrogation_status_code,
  (lit.cnt > 0) AS has_litigation_case,
  lit.litigation_case_id,
  lit.docket_number,
  lit.defense_counsel_party_id,
  lit.plaintiff_counsel_party_id,
  lit.served_date,
  lit.filed_date,
  lit.closed_date,
  lit.litigation_status_code,
  (inj.cnt > 0) AS has_injury,
  (pr.cnt > 0) AS has_police_report,
  pr.police_report_id,
  (fd.cnt > 0) AS has_fault_determination,
  fd.fault_determination_id,
  (intake.cnt > 0) AS has_incident_report_number,
  intake.incident_report_number,
  (sms.cnt > 0) AS has_collect_incident_sms,
  (ofr.cnt > 0) AS has_offer,
  (COALESCE(ofr.extended_cnt, 0) > 0) AS has_unresolved_offer,
  (COALESCE(ofr.accepted_cnt, 0) > 0) AS has_accepted_offer,
  (pay.cnt > 0) AS has_loss_payment,
  (rec.cnt > 0) AS has_recovery,
  (res.cnt > 0) AS has_current_reserve,
  (fa.cnt > 0) AS has_siu_suspected,
  fa.fraud_assessment_id,
  fa.fraud_outcome_code,
  (doc.cnt > 0) AS has_document
FROM sub
CROSS JOIN lit
CROSS JOIN inj
CROSS JOIN pr
CROSS JOIN fd
CROSS JOIN intake
CROSS JOIN sms
CROSS JOIN ofr
CROSS JOIN pay
CROSS JOIN rec
CROSS JOIN res
CROSS JOIN fa
CROSS JOIN doc
""".strip()


def claim_injury_ids_sql(claim_id: int | str, database: str) -> str:
    db = validate_ident(database, "database")
    cid = int(claim_id)
    return f"SELECT claim_injury_id FROM {qualify(db)}.claim_injury WHERE claim_id = {cid}"


def claim_offers_sql(claim_id: int | str, database: str) -> str:
    db = validate_ident(database, "database")
    cid = int(claim_id)
    return f"""
SELECT claim_offer_id, offer_status_code
FROM {qualify(db)}.claim_offer
WHERE claim_id = {cid}
""".strip()


def claim_payment_ids_sql(claim_id: int | str, database: str) -> str:
    db = validate_ident(database, "database")
    cid = int(claim_id)
    return f"SELECT claim_payment_id FROM {qualify(db)}.claim_payment WHERE claim_id = {cid}"


def claim_recovery_ids_sql(claim_id: int | str, database: str) -> str:
    db = validate_ident(database, "database")
    cid = int(claim_id)
    return f"SELECT claim_recovery_id FROM {qualify(db)}.claim_recovery WHERE claim_id = {cid}"
