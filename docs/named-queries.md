# Named-query catalog (claims)

Allow-listed Trino behind `entry-ops-mcp`. Specialists call `run_named_query` or `run_named_write` with a **label**. Labels are not MCP tools. Free SQL is not registered. On claims, the orchestrator may call `query_view_for_question`, which runs one allow-listed specialist view for a factual question and does not expose spine or routing-signals labels.

Source of truth: `packs/claims/catalog/catalog.yaml` and the handlers in `packs/claims/handlers/`. The SQL below is a snapshot of the claims statements. Live `sql:` files are under `packs/claims/catalog/sql/` and `packs/fnol/catalog/sql/`. Distributions are `packs/retirement_distributions/catalog/`, not this file.

`write_audit_event` and `append_agent_audit_event` are not catalog labels on the Trino packs. The INSERT shape below is what `record_audit_event` writes. `run_named_write` rejects both names.

## Session variables

Initialize `database` and `claim_id` **once** at the top of the Hue / Impala editor (or impala-shell). Every statement below uses Impala `${var:database}` and `${var:claim_id}`. Change the values here only.

**Impala-shell** (and Hue if parameterized queries are off):

```sql
SET VAR:database=car_insurance_claims;
SET VAR:claim_id=404;
```

**Hue** (editor form with defaults). Hue fills the `SET VAR` values; Impala then substitutes `${var:…}` in the SQL:

```sql
SET VAR:database=${database=car_insurance_claims};
SET VAR:claim_id=${claim_id=404};
```

If Hue prompts for `var:database` on the SELECTs, turn off parameterized / “replace variables” for that snippet so Impala does the substitution.

Other write fields (`{run_id}`, `{event_type}`, …) are still markdown placeholders. Fill those per statement.

Boolean columns from Hive-written Iceberg are coerced in Python after SELECT
(`TRUE` / `1` / `"true"`). Playbook CEL evaluates projected columns; the catalog
does not emit derived predicates such as `discovery_aging`.

Distributions live in `packs/retirement_distributions/catalog/`. They are not listed here.

---

## Index

### Reads (`run_named_query`)

| Label | Params | SQL |
|---|---|---|
| [`get_claim_spine`](#get_claim_spine) | `claim_id` | two SELECTs (spine + roles) |
| [`get_claim_routing_signals`](#get_claim_routing_signals) | `claim_id` | REFRESH + signals SELECT + injury/offers/operators/payment/recovery lists |
| [`get_litigation_view`](#get_litigation_view) | `claim_id` | one SELECT |
| [`get_bi_view`](#get_bi_view) | `claim_id` | one SELECT |
| [`get_subrogation_view`](#get_subrogation_view) | `claim_id` | one SELECT |
| [`get_pd_view`](#get_pd_view) | `claim_id` | police, fault, intake, last SMS |
| [`get_deny_view`](#get_deny_view) | `claim_id` | three SELECTs |
| [`get_schema`](#get_schema) | optional `database` | `SHOW TABLES` |
| [`get_fnol_spine`](#get_fnol_spine) | `fnol_id` | FNOL + policy + vehicle + matching peril coverage |
| [`get_fnol_routing_signals`](#get_fnol_routing_signals) | `fnol_id` | CTE counts for injury / third-party / unlisted operator |
| [`list_adjuster_open_claims`](#list_adjuster_open_claims) | `party_id` | assigned ADJUSTER, not CLOSED |

### Audit insert (`record_audit_event`)

| Playbook name | Params | SQL |
|---|---|---|
| [`write_audit_event`](#write_audit_event) | `run_id`, `event_json` | INSERT `agent_run_audit`. Not a `run_named_write` label. |

### Writes (`run_named_write`)

| Label | Params | SQL |
|---|---|---|
| [`append_agent_audit_evidence`](#append_agent_audit_evidence) | `run_id`, `evidence_json` | INSERT `agent_run_evidence` |
| [`begin_agent_audit_run`](#begin_agent_audit_run) | `run_id` | none (JSON only) |
| [`promote_audit_run`](#promote_audit_run) | `run_id` | none (JSON only) |
| [`promote_agent_audit_run`](#promote_audit_run) | same | alias of `promote_audit_run` |
| [`abandon_agent_audit_run`](#abandon_agent_audit_run) | `run_id` | two DELETEs |
| [`create_litigation_task`](#create_litigation_task) | `run_id`, `event_json` | INSERT `agent_run_audit` |
| [`create_pd_task`](#create_pd_task) | `run_id`, `event_json` | INSERT `agent_run_audit` |
| [`deny_claim`](#deny_claim) | `run_id`, `event_json` | SELECT status, UPDATE `claim`, INSERT audit |
| [`deny_fnol`](#deny_fnol) | `run_id`, `event_json` | UPDATE `fnol` DENIED, INSERT audit |
| [`close_fnol_incident_only`](#close_fnol_incident_only) | `run_id`, `event_json` | UPDATE `fnol` INCIDENT_ONLY, INSERT audit |
| [`convert_fnol_to_claim`](#convert_fnol_to_claim) | `run_id`, `event_json` | INSERT `claim` + optional `claim_reserve`; set `fnol.claim_id` |
| [`review_fnol`](#review_fnol) | `run_id`, `event_json` | UPDATE `fnol` ADJUSTER_REVIEW, INSERT audit |

---

## get_claim_spine

Claim + loss + policy + vehicle + coverage triangle + current party roles.

### Spine

```sql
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
FROM ${var:database}.claim c
LEFT JOIN ${var:database}.loss_event le ON c.loss_event_id = le.loss_event_id
LEFT JOIN ${var:database}.insurance_policy p ON c.policy_id = p.policy_id
LEFT JOIN ${var:database}.vehicle v ON c.insurable_object_id = v.insurable_object_id
LEFT JOIN ${var:database}.policy_insurable_object pio
  ON pio.policy_id = c.policy_id
 AND pio.insurable_object_id = c.insurable_object_id
 AND pio.expiration_date IS NULL
LEFT JOIN ${var:database}.policy_coverage pc ON c.policy_coverage_id = pc.policy_coverage_id
LEFT JOIN ${var:database}.coverage cov ON pc.coverage_id = cov.coverage_id
LEFT JOIN ${var:database}.claim_lifecycle cl ON cl.claim_id = c.claim_id
WHERE c.claim_id = ${var:claim_id}
LIMIT 1
```

### Roles

```sql
SELECT claim_party_role_id, party_id, role_type_code, is_current_assignment
FROM ${var:database}.claim_party_role
WHERE claim_id = ${var:claim_id}
  AND is_current_assignment = TRUE
```

---

## get_claim_routing_signals

Existence flags plus raw litigation/intake/SMS columns for playbook CEL. Before the SELECTs, the handler best-effort `REFRESH`es `loss_driver`, `claim`, `police_report`, and `fault_determination` so Hue writes are visible on this Impala coordinator. Intake flags read `"iceberg-base"."car_insurance_claims".police_report.report_number`. Collect-SMS flags read `"iceberg-base"."agent_ops".outbound_message`. Official police reports require `(narrative_summary IS NOT NULL AND TRIM(narrative_summary) <> '') OR report_datetime IS NOT NULL`. Docket/discovery/operator/policy predicates live in the playbook, not in this SQL.

### Signals (one row)

```sql
WITH
sub AS (
  SELECT COUNT(*) AS cnt,
         MIN(subrogation_case_id) AS subrogation_case_id,
         MIN(subrogation_status_code) AS subrogation_status_code
  FROM ${var:database}.subrogation_case WHERE claim_id = ${var:claim_id}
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
  FROM ${var:database}.litigation_case WHERE claim_id = ${var:claim_id}
),
inj AS (
  SELECT COUNT(*) AS cnt FROM ${var:database}.claim_injury WHERE claim_id = ${var:claim_id}
),
pr AS (
  SELECT COUNT(*) AS cnt, MIN(police_report_id) AS police_report_id
  FROM ${var:database}.police_report
  WHERE claim_id = ${var:claim_id}
    AND (
      (narrative_summary IS NOT NULL AND TRIM(narrative_summary) <> '')
      OR report_datetime IS NOT NULL
    )
),
intake_latest AS (
  SELECT TRIM(report_number) AS incident_report_number,
         ROW_NUMBER() OVER (ORDER BY created_at DESC, police_report_id DESC) AS rn
  FROM ${var:database}.police_report
  WHERE claim_id = ${var:claim_id}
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
  FROM "iceberg-base"."agent_ops".outbound_message
  WHERE pack_id = 'claims'
    AND entry_id = '${var:claim_id}'
    AND purpose_code = 'COLLECT_INCIDENT_REPORT_NUMBER'
),
fd AS (
  SELECT COUNT(*) AS cnt, MIN(fault_determination_id) AS fault_determination_id
  FROM ${var:database}.fault_determination WHERE claim_id = ${var:claim_id}
),
ofr AS (
  SELECT COUNT(*) AS cnt,
         SUM(CASE WHEN offer_status_code = 'EXTENDED' THEN 1 ELSE 0 END) AS extended_cnt,
         SUM(CASE WHEN offer_status_code = 'ACCEPTED' THEN 1 ELSE 0 END) AS accepted_cnt
  FROM ${var:database}.claim_offer WHERE claim_id = ${var:claim_id}
),
pay AS (
  SELECT COUNT(*) AS cnt FROM ${var:database}.claim_payment WHERE claim_id = ${var:claim_id}
),
rec AS (
  SELECT COUNT(*) AS cnt FROM ${var:database}.claim_recovery WHERE claim_id = ${var:claim_id}
),
res AS (
  SELECT COUNT(*) AS cnt FROM ${var:database}.claim_reserve
  WHERE claim_id = ${var:claim_id} AND is_current = TRUE
),
fa AS (
  SELECT COUNT(*) AS cnt,
         MIN(fraud_assessment_id) AS fraud_assessment_id,
         MIN(outcome_code) AS fraud_outcome_code
  FROM ${var:database}.fraud_assessment
  WHERE claim_id = ${var:claim_id} AND outcome_code IN ('SUSPECTED', 'PENDING')
),
doc AS (
  SELECT COUNT(*) AS cnt FROM ${var:database}.claim_document WHERE claim_id = ${var:claim_id}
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
```

### Injury ids

```sql
SELECT claim_injury_id FROM ${var:database}.claim_injury WHERE claim_id = ${var:claim_id}
```

### Insured operators

```sql
SELECT
  ld.driver_id,
  ld.was_cited_indicator,
  ld.impairment_suspected_indicator,
  d.license_status_code,
  CASE WHEN pd.driver_id IS NOT NULL THEN TRUE ELSE FALSE END AS on_policy,
  pd.is_excluded_driver
FROM ${var:database}.loss_driver ld
LEFT JOIN ${var:database}.driver d ON d.driver_id = ld.driver_id
INNER JOIN ${var:database}.claim c ON c.claim_id = ld.claim_id
LEFT JOIN ${var:database}.policy_driver pd
  ON pd.policy_id = c.policy_id
 AND pd.driver_id = ld.driver_id
 AND pd.expiration_date IS NULL
WHERE ld.claim_id = ${var:claim_id}
  AND ld.driver_role_code = 'INSURED_OPERATOR'
```

### Offers

```sql
SELECT claim_offer_id, offer_status_code
FROM ${var:database}.claim_offer
WHERE claim_id = ${var:claim_id}
```

### Payment ids

```sql
SELECT claim_payment_id FROM ${var:database}.claim_payment WHERE claim_id = ${var:claim_id}
```

### Recovery ids

```sql
SELECT claim_recovery_id FROM ${var:database}.claim_recovery WHERE claim_id = ${var:claim_id}
```

---

## get_litigation_view

Business columns only (no PK/FK). Envelope still has `claim_id`.

```sql
SELECT litigation_status_code, docket_number, venue_name,
       venue_country_subdivision_code, filed_date, served_date, closed_date,
       demand_amount, currency_code, created_at
FROM ${var:database}.litigation_case
WHERE claim_id = ${var:claim_id}
```

---

## get_bi_view

```sql
SELECT injury_severity_code, body_region_code, injury_description,
       treatment_start_date, treatment_end_date, ambulance_used_indicator,
       hospitalization_indicator, created_at
FROM ${var:database}.claim_injury
WHERE claim_id = ${var:claim_id}
```

---

## get_subrogation_view

```sql
SELECT subrogation_status_code, demand_amount, recovered_amount, currency_code,
       opened_date, closed_date, statute_limitations_date, created_at
FROM ${var:database}.subrogation_case
WHERE claim_id = ${var:claim_id}
```

---

## get_pd_view

### Police reports

```sql
SELECT report_number, agency_name, report_datetime, report_date,
       citation_issued_indicator, narrative_summary, created_at
FROM ${var:database}.police_report
WHERE claim_id = ${var:claim_id}
  AND (
    (narrative_summary IS NOT NULL AND TRIM(narrative_summary) <> '')
    OR report_datetime IS NOT NULL
  )
```

### Fault determinations

```sql
SELECT insured_fault_percent, adverse_fault_percent, fault_basis_code,
       determination_status_code, determination_datetime, notes, created_at
FROM ${var:database}.fault_determination
WHERE claim_id = ${var:claim_id}
```

### Incident number (policyholder intake)

```sql
SELECT TRIM(report_number) AS incident_report_number
FROM ${var:database}.police_report
WHERE claim_id = ${var:claim_id}
  AND report_number IS NOT NULL
  AND TRIM(report_number) <> ''
ORDER BY created_at DESC, police_report_id DESC
LIMIT 1
```

### Last SMS

```sql
SELECT message_id, channel_code, purpose_code, recipient_sha256, document_id, run_id, created_at
FROM "iceberg-base"."agent_ops".outbound_message
WHERE pack_id = 'claims'
  AND entry_id = '${var:claim_id}'
ORDER BY created_at DESC
LIMIT 1
```

---

## get_deny_view

Operator, policy, and police facts for Deny Agent / Human Review.

### Operators

```sql
SELECT ld.driver_role_code, ld.was_cited_indicator,
       ld.impairment_suspected_indicator, d.license_status_code,
       (pd.is_excluded_driver IS NOT NULL) AS listed_on_policy,
       COALESCE(pd.is_excluded_driver, FALSE) AS is_excluded_driver
FROM ${var:database}.loss_driver ld
LEFT JOIN ${var:database}.driver d ON d.driver_id = ld.driver_id
INNER JOIN ${var:database}.claim c ON c.claim_id = ld.claim_id
LEFT JOIN ${var:database}.policy_driver pd
  ON pd.policy_id = c.policy_id
 AND pd.driver_id = ld.driver_id
 AND pd.expiration_date IS NULL
WHERE ld.claim_id = ${var:claim_id}
```

### Policy

```sql
SELECT c.claim_status_code, c.claim_number, p.policy_number,
       p.policy_status_code, p.effective_date, p.expiration_date,
       p.cancellation_date, le.loss_date
FROM ${var:database}.claim c
INNER JOIN ${var:database}.insurance_policy p ON p.policy_id = c.policy_id
INNER JOIN ${var:database}.loss_event le ON le.loss_event_id = c.loss_event_id
WHERE c.claim_id = ${var:claim_id}
```

### Police (short)

```sql
SELECT report_number, agency_name, narrative_summary
FROM ${var:database}.police_report
WHERE claim_id = ${var:claim_id}
```

---

## get_schema

If `database` is set:

```sql
SHOW TABLES IN ${var:database}
```

Otherwise:

```sql
SHOW TABLES
```

---

## write_audit_event

Playbook name for an audit insert. The specialist calls `record_audit_event`. Same row shape as the old `append_agent_audit_event` label.

`event_ts` uses `CURRENT_TIMESTAMP()` when omitted. JSON fields are string-quoted.

```sql
INSERT INTO "iceberg-base"."agent_ops".agent_run_audit (
  run_id, event_ts, pack_id, entry_id, event_type, next_step, agent_role, lane,
  needs_llm, terminal, reason_probe_ids, payload_json
) VALUES (
  '{run_id}',
  CURRENT_TIMESTAMP(),   -- or CAST('{event_ts}' AS TIMESTAMP)
  'claims',
  '${var:claim_id}',
  '{event_type}',
  '{next_step}',
  '{agent_role}',
  '{lane}',
  '{needs_llm}',
  '{terminal}',
  '{reason_probe_ids}',
  '{payload_json}'
)
```

---

## append_agent_audit_evidence

```sql
INSERT INTO "iceberg-base"."agent_ops".agent_run_evidence (
  run_id, evidence_ts, pack_id, entry_id, evidence_type, probe_id,
  content_format, content_text, content_uri
) VALUES (
  '{run_id}',
  CURRENT_TIMESTAMP(),   -- or CAST('{evidence_ts}' AS TIMESTAMP)
  'claims',
  '${var:claim_id}',
  '{evidence_type}',
  '{probe_id}',
  '{content_format}',    -- default 'json'
  '{content_text}',
  '{content_uri}'
)
```

---

## begin_agent_audit_run

No SQL. Returns `mode=table_append`. Impala has no Iceberg WAP branch on this path.

---

## promote_audit_run

No SQL. Same handler as `promote_agent_audit_run`. Rows are already on main; response is `mode=table_append`.

---

## abandon_agent_audit_run

```sql
DELETE FROM "iceberg-base"."agent_ops".agent_run_audit WHERE pack_id = 'claims' AND run_id = '{run_id}'
```

```sql
DELETE FROM "iceberg-base"."agent_ops".agent_run_evidence WHERE pack_id = 'claims' AND run_id = '{run_id}'
```

---

## create_litigation_task

`event_json.task_type_code` must be `COMPLETE_FILE`, `ESCALATE_DISCOVERY`, or `DRAFT_HOLD`. `litigation_task_id` is a hash of `run_id:claim_id:task_type`. The write inserts one `agent_run_audit` row. `payload_json` carries `work_item_kind` `litigation_task` plus the former work-item fields.

```sql
INSERT INTO "iceberg-base"."agent_ops".agent_run_audit (
  run_id, event_ts, pack_id, entry_id, event_type, next_step, agent_role, lane,
  needs_llm, terminal, reason_probe_ids, payload_json
) VALUES (
  '{run_id}',
  CURRENT_TIMESTAMP(),
  'claims',
  '${var:claim_id}',
  '{next_step}',
  '{next_step}',
  'LitigationAgent',
  'LITIGATION',
  NULL,
  FALSE,
  NULL,
  '{payload_json}'
)
```

---

## create_pd_task

`event_json.task_type_code` must be `COLLECT_INCIDENT_NUMBER`, `REQUEST_POLICE_REPORT`, `DETERMINE_FAULT`, or `PD_REVIEW`. The write inserts one `agent_run_audit` row. `payload_json` carries `work_item_kind` `pd_task` plus the former work-item fields, including `incident_report_number` from `"iceberg-base"."car_insurance_claims".police_report.report_number` on `REQUEST_POLICE_REPORT` (playbook owns whether that write is assigned). `COLLECT_INCIDENT_NUMBER` saves the SMS document first, then inserts `"iceberg-base"."agent_ops".outbound_message` unless a `COLLECT_INCIDENT_REPORT_NUMBER` row already exists for that `entry_id` (idempotent by pack + entry + purpose, not `run_id`). On skip, the write returns `sms_written=false` and `sms_already_sent=true` and still writes the audit row.

`REQUEST_POLICE_REPORT` reads the latest incident number:

```sql
SELECT TRIM(report_number) AS incident_report_number
FROM ${var:database}.police_report
WHERE claim_id = ${var:claim_id}
  AND report_number IS NOT NULL
  AND TRIM(report_number) <> ''
ORDER BY created_at DESC, police_report_id DESC
LIMIT 1
```

`COLLECT_INCIDENT_NUMBER` also (skip this INSERT when the purpose row already exists):

```sql
SELECT message_id, recipient_sha256, document_id, run_id
FROM "iceberg-base"."agent_ops".outbound_message
WHERE pack_id = 'claims'
  AND entry_id = '${var:claim_id}'
  AND purpose_code = 'COLLECT_INCIDENT_REPORT_NUMBER'
ORDER BY created_at DESC
LIMIT 1
```

If that SELECT returns a row, do not INSERT. Otherwise save the SMS through the document store, then:

```sql
INSERT INTO "iceberg-base"."agent_ops".outbound_message (
  message_id, pack_id, entry_id, purpose_code, channel_code,
  recipient_sha256, document_id, run_id, created_at
) VALUES (
  '{message_id}',
  'claims',
  '${var:claim_id}',
  'COLLECT_INCIDENT_REPORT_NUMBER',
  'SMS',
  '{recipient_sha256}',
  '{document_id}',
  '{run_id}',
  CURRENT_TIMESTAMP
)
```

Then the same `INSERT INTO "iceberg-base"."agent_ops".agent_run_audit …` as `write_audit_event`, with `payload_json.work_item_kind` = `pd_task`.

---

## deny_claim

`event_json.next_step` must be `DenyUnlawfulOperation`, `DenyExcludedDriver`, or `DenyLapsedPolicy`. SELECT is existence only (claim not found). The UPDATE is a no-op on `CLOSED` / already-`DENIED`. Playbook CEL owns whether a deny step is assigned.

### Status check

```sql
SELECT claim_status_code FROM ${var:database}.claim WHERE claim_id = ${var:claim_id}
```

### Status write

```sql
UPDATE ${var:database}.claim SET claim_status_code = 'DENIED'
WHERE claim_id = ${var:claim_id}
  AND UPPER(COALESCE(claim_status_code, '')) NOT IN ('CLOSED', 'DENIED')
```

### Audit receipt

Same `INSERT INTO "iceberg-base"."agent_ops".agent_run_audit …` as `write_audit_event`.

---

## get_fnol_spine

Notice grain. `fnol_id` 88 or `FNOL-2026-00088`. Matching coverage is COLLISION when `loss_cause_code` is COLLISION, otherwise COMPREHENSIVE.

```sql
SET VAR:database=car_insurance_claims;
SET VAR:fnol_id=88;

SELECT
  f.fnol_id,
  f.fnol_number,
  f.intake_purpose_code,
  f.triage_status_code,
  f.estimated_loss_amount,
  f.claim_id,
  f.policy_id,
  p.policy_status_code,
  le.loss_cause_code,
  le.loss_date,
  CASE WHEN pio.policy_id IS NOT NULL THEN TRUE ELSE FALSE END AS vehicle_listed_on_policy,
  pc.deductible_amount,
  CASE WHEN pc.policy_coverage_id IS NOT NULL THEN TRUE ELSE FALSE END AS peril_covered
FROM ${var:database}.fnol f
LEFT JOIN ${var:database}.loss_event le ON f.loss_event_id = le.loss_event_id
LEFT JOIN ${var:database}.insurance_policy p ON f.policy_id = p.policy_id
LEFT JOIN ${var:database}.policy_insurable_object pio
  ON pio.policy_id = f.policy_id
 AND pio.insurable_object_id = f.insurable_object_id
 AND pio.expiration_date IS NULL
LEFT JOIN ${var:database}.coverage cov
  ON (
    (UPPER(COALESCE(le.loss_cause_code, '')) = 'COLLISION' AND cov.coverage_type_code = 'COLLISION')
    OR (UPPER(COALESCE(le.loss_cause_code, '')) <> 'COLLISION' AND cov.coverage_type_code = 'COMPREHENSIVE')
  )
LEFT JOIN ${var:database}.policy_coverage pc
  ON pc.policy_id = f.policy_id
 AND pc.coverage_id = cov.coverage_id
 AND pc.is_active = TRUE
 AND pc.expiration_date IS NULL
WHERE f.fnol_id = ${var:fnol_id}
LIMIT 1;
```

---

## get_fnol_routing_signals

Aggregate CTEs + CROSS JOIN. No scalar `COUNT(*)>0`.

```sql
WITH
inj AS (
  SELECT COUNT(*) AS cnt FROM ${var:database}.fnol_injury WHERE fnol_id = ${var:fnol_id}
),
tpv AS (
  SELECT COUNT(*) AS cnt FROM ${var:database}.fnol_third_party_vehicle WHERE fnol_id = ${var:fnol_id}
),
unl AS (
  SELECT COUNT(*) AS cnt
  FROM ${var:database}.fnol f
  INNER JOIN ${var:database}.loss_driver ld
    ON ld.loss_event_id = f.loss_event_id
   AND ld.driver_role_code = 'INSURED_OPERATOR'
  LEFT JOIN ${var:database}.policy_driver pd
    ON pd.policy_id = f.policy_id
   AND pd.driver_id = ld.driver_id
   AND pd.expiration_date IS NULL
  WHERE f.fnol_id = ${var:fnol_id}
    AND pd.driver_id IS NULL
)
SELECT
  (inj.cnt > 0) AS has_injury,
  (tpv.cnt > 0) AS has_third_party_vehicle,
  (unl.cnt > 0) AS has_unlisted_insured_operator
FROM inj
CROSS JOIN tpv
CROSS JOIN unl;
```

---

## deny_fnol

`event_json.next_step` must be `DenyFnolNoCoverage` or `DenyFnolExcludedPeril`. No `claim` row. Do not call `deny_claim`.

```sql
UPDATE ${var:database}.fnol SET triage_status_code = 'DENIED'
WHERE fnol_id = ${var:fnol_id}
  AND UPPER(COALESCE(triage_status_code, '')) IN ('OPEN', 'ADJUSTER_REVIEW');
```

---

## close_fnol_incident_only

`event_json.next_step` must be `ConvertFnolToIncidentOnly`.

```sql
UPDATE ${var:database}.fnol SET triage_status_code = 'INCIDENT_ONLY'
WHERE fnol_id = ${var:fnol_id}
  AND UPPER(COALESCE(triage_status_code, '')) IN ('OPEN', 'ADJUSTER_REVIEW');
```

---

## convert_fnol_to_claim

Idempotent: if `fnol.claim_id` is already set, skip INSERT and return that id. New claims use `claim_id = 80000 + fnol_id` (88 → 80088). Also inserts current `INSURED` (policy `POLICYHOLDER`) and `ADJUSTER` (party **4**, Alice Ng) so PD R2.0 can run. Optional current `claim_reserve` when a matching coverage and estimated amount exist.

---

## review_fnol

`event_json.next_step` must be `FnolAdjusterReview`. No claim yet.

```sql
UPDATE ${var:database}.fnol SET triage_status_code = 'ADJUSTER_REVIEW'
WHERE fnol_id = ${var:fnol_id}
  AND UPPER(COALESCE(triage_status_code, '')) IN ('OPEN', 'ADJUSTER_REVIEW');
```

---

## list_adjuster_open_claims

Currently assigned `ADJUSTER` role (`is_current_assignment` true) and `claim_status_code` not `CLOSED`. Demo party **4** (Alice Ng) returns **401**, **402**, **404**. **403** is assigned but CLOSED, so it is omitted. After FNOL convert, **80088** is also assigned to Alice and OPEN.

```sql
SET VAR:database=car_insurance_claims;
SET VAR:party_id=4;

SELECT
  c.claim_id,
  c.claim_number,
  c.claim_status_code,
  pe.first_name,
  pe.last_name
FROM ${var:database}.claim c
INNER JOIN ${var:database}.claim_party_role r
  ON r.claim_id = c.claim_id
 AND r.role_type_code = 'ADJUSTER'
 AND r.is_current_assignment = TRUE
 AND r.party_id = ${var:party_id}
LEFT JOIN ${var:database}.person pe ON pe.party_id = r.party_id
WHERE UPPER(COALESCE(c.claim_status_code, '')) <> 'CLOSED'
ORDER BY c.claim_id;
```
