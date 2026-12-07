-- =============================================================================
-- Retirement distributions — Cloudera Hive + Apache Iceberg DDL
-- =============================================================================
-- Engine target : CDP Hive / Impala Iceberg v2
-- Database      : retirement_distributions
-- Demo cases    : 7001 termination, 7002 hardship substantiation, 7003 RMD,
--                 7011–7017 hardship / ERISA / SECURE 2.0 / QDRO
--
-- JSON contract (Studio / MCP): packs/retirement_distributions/fixtures/
-- CREATE TABLE shape: not EXTERNAL; COMMENT before PARTITIONED BY SPEC.
-- =============================================================================





CREATE TABLE IF NOT EXISTS "iceberg-base"."retirement_distributions".distribution_request (
  distribution_request_id   BIGINT    COMMENT 'PK. Studio claim_id / case_id (7001, 7002, 7003).',
  request_status_code       VARCHAR    COMMENT 'OPEN | CLOSED.',
  distribution_type_code    VARCHAR    COMMENT 'TERMINATION | HARDSHIP | RMD | SECURE20_EMERGENCY.',
  plan_id                   VARCHAR    COMMENT 'Plan identifier (e.g. 401k-alpha).',
  participant_id            VARCHAR    COMMENT 'Participant business key.',
  hold_or_aml_flag          BOOLEAN   COMMENT 'True when request is on hold / AML review.',
  requested_amount          DECIMAL(18,2) COMMENT 'Requested distribution amount.',
  created_at                TIMESTAMP(6) COMMENT 'Row creation timestamp.'

)
COMMENT 'Retirement distribution request spine (one row per Studio claim_id).'
WITH (
  format = 'PARQUET',
  format_version = 2,
  partitioning = ARRAY['request_status_code']
);


CREATE TABLE IF NOT EXISTS "iceberg-base"."retirement_distributions".distribution_exception (
  exception_id              VARCHAR    COMMENT 'PK. Exception business key (e.g. EX-7002).',
  distribution_request_id   BIGINT    COMMENT 'FK -> distribution_request.distribution_request_id.',
  reason_code               VARCHAR    COMMENT 'HARDSHIP_SUBSTANTIATION_MISSING | HOLD_AML | other.',
  queue                     VARCHAR    COMMENT 'Exception queue name (e.g. ExceptionQueue).',
  required_docs             VARCHAR    COMMENT 'JSON array of required document codes.',
  created_at                TIMESTAMP(6) COMMENT 'Row creation timestamp.'

)
COMMENT 'Open exception on a distribution request (Exception Queue view).'
WITH (
  format = 'PARQUET',
  format_version = 2,
  partitioning = ARRAY['reason_code']
);


CREATE TABLE IF NOT EXISTS "iceberg-base"."retirement_distributions".distribution_rmd (
  rmd_id                    BIGINT    COMMENT 'PK. Surrogate RMD assessment id.',
  distribution_request_id   BIGINT    COMMENT 'FK -> distribution_request.distribution_request_id.',
  tax_year                  INTEGER       COMMENT 'RMD tax year.',
  required_amount           DECIMAL(18,2) COMMENT 'Required minimum distribution amount.',
  paid_amount               DECIMAL(18,2) COMMENT 'Amount already paid for the tax year.',
  shortfall_amount          DECIMAL(18,2) COMMENT 'required_amount - paid_amount.',
  deadline                  DATE      COMMENT 'RMD deadline date.',
  created_at                TIMESTAMP(6) COMMENT 'Row creation timestamp.'

)
COMMENT 'RMD required vs paid amounts for a distribution request (RMD Ops view).'
WITH (
  format = 'PARQUET',
  format_version = 2,
  partitioning = ARRAY['tax_year']
);


CREATE TABLE IF NOT EXISTS "iceberg-base"."retirement_distributions".distribution_plan (
  plan_id                       VARCHAR    COMMENT 'PK. Plan identifier (e.g. 401k-alpha).',
  plan_subject_to_qjsa          BOOLEAN   COMMENT 'True when ERISA QJSA / spousal consent applies.',
  plan_mandates_loan_exhaustion BOOLEAN   COMMENT 'True when available loans must be exhausted before hardship.',
  created_at                    TIMESTAMP(6) COMMENT 'Row creation timestamp.'

)
COMMENT 'Plan-level ERISA / hardship loan rules.'
WITH (
  format = 'PARQUET',
  format_version = 2,
  partitioning = ARRAY['plan_id']
);


CREATE TABLE IF NOT EXISTS "iceberg-base"."retirement_distributions".distribution_participant (
  participant_id                VARCHAR    COMMENT 'PK. Participant business key.',
  participant_yodlee_account_id VARCHAR    COMMENT 'Yodlee participant account id.',
  participant_marital_status    VARCHAR    COMMENT 'SINGLE | MARRIED | DIVORCED | WIDOWED.',
  spousal_consent_verified      BOOLEAN   COMMENT 'True when signed spousal consent is on file.',
  created_at                    TIMESTAMP(6) COMMENT 'Row creation timestamp.'

)
COMMENT 'Participant marital / QJSA consent facts.'
WITH (
  format = 'PARQUET',
  format_version = 2,
  partitioning = ARRAY['participant_marital_status']
);


CREATE TABLE IF NOT EXISTS "iceberg-base"."retirement_distributions".distribution_hardship (
  distribution_request_id             BIGINT    COMMENT 'PK/FK -> distribution_request.distribution_request_id.',
  hardship_category                   VARCHAR    COMMENT 'IRS Safe Harbor category code.',
  documented_financial_need_amount    DECIMAL(18,2) COMMENT 'Verified obligation total.',
  estimated_tax_withholding_amount    DECIMAL(18,2) COMMENT 'Estimated withholding added to need.',
  has_participant_self_certified      BOOLEAN   COMMENT 'SECURE 2.0 self-certification of heavy need.',
  requires_substantiation_audit       BOOLEAN   COMMENT 'Plan still requires documentary audit.',
  created_at                          TIMESTAMP(6) COMMENT 'Row creation timestamp.'

)
COMMENT 'Hardship facts for playbook CEL (category, amounts, self-cert).'
WITH (
  format = 'PARQUET',
  format_version = 2,
  partitioning = ARRAY['hardship_category']
);


CREATE TABLE IF NOT EXISTS "iceberg-base"."retirement_distributions".distribution_loan (
  distribution_request_id       BIGINT    COMMENT 'PK/FK -> distribution_request.distribution_request_id.',
  available_plan_loan_capacity  DECIMAL(18,2) COMMENT 'Remaining loan capacity before hardship.',
  outstanding_loan_balance      DECIMAL(18,2) COMMENT 'Current plan loan balance.',
  max_loan_amount               DECIMAL(18,2) COMMENT 'Plan maximum loan amount.',
  created_at                    TIMESTAMP(6) COMMENT 'Row creation timestamp.'

)
COMMENT 'Plan loan capacity for hardship loan-exhaustion probe.'
WITH (
  format = 'PARQUET',
  format_version = 2,
  partitioning = ARRAY['distribution_request_id']
);


CREATE TABLE IF NOT EXISTS "iceberg-base"."retirement_distributions".distribution_qdro (
  qdro_id                     BIGINT    COMMENT 'PK. Surrogate QDRO id.',
  distribution_request_id     BIGINT    COMMENT 'FK -> distribution_request.distribution_request_id.',
  is_active                   BOOLEAN   COMMENT 'True when the QDRO hold is in force.',
  order_status_code           VARCHAR    COMMENT 'ACTIVE | PENDING | RELEASED.',
  alternate_payee_name        VARCHAR    COMMENT 'Alternate payee display name (no SSN).',
  hold_reason                 VARCHAR    COMMENT 'Business reason for the hold.',
  created_at                  TIMESTAMP(6) COMMENT 'Row creation timestamp.'

)
COMMENT 'QDRO hold on a distribution request (Legal / Compliance view).'
WITH (
  format = 'PARQUET',
  format_version = 2,
  partitioning = ARRAY['order_status_code']
);


CREATE TABLE IF NOT EXISTS "iceberg-base"."retirement_distributions".distribution_court_order (
  court_order_id              BIGINT    COMMENT 'PK. Surrogate court-order id.',
  distribution_request_id     BIGINT    COMMENT 'FK -> distribution_request.distribution_request_id.',
  docket_number               VARCHAR    COMMENT 'Court docket number.',
  status_code                 VARCHAR    COMMENT 'PENDING | CLOSED.',
  created_at                  TIMESTAMP(6) COMMENT 'Row creation timestamp.'

)
COMMENT 'Pending court orders on a distribution request (QDRO / legal probe).'
WITH (
  format = 'PARQUET',
  format_version = 2,
  partitioning = ARRAY['status_code']
);


CREATE TABLE IF NOT EXISTS "iceberg-base"."retirement_distributions".distribution_emergency_ytd (
  distribution_request_id     BIGINT    COMMENT 'PK/FK -> distribution_request.distribution_request_id.',
  tax_year                    INTEGER       COMMENT 'Calendar year of the emergency count.',
  prior_count                 INTEGER       COMMENT 'Prior SECURE 2.0 emergency distributions this year.',
  created_at                  TIMESTAMP(6) COMMENT 'Row creation timestamp.'

)
COMMENT 'Year-to-date emergency distribution count (SECURE 2.0 § 115).'
WITH (
  format = 'PARQUET',
  format_version = 2,
  partitioning = ARRAY['tax_year']
);


CREATE TABLE IF NOT EXISTS "iceberg-base"."retirement_distributions".distribution_outbound_notice (
  notice_id                   BIGINT    COMMENT 'PK. Deterministic id from run_id + claim_id.',
  distribution_request_id     BIGINT    COMMENT 'FK -> distribution_request.distribution_request_id.',
  purpose_code                VARCHAR    COMMENT 'REQUEST_SELF_CERTIFICATION | other.',
  channel_code                VARCHAR    COMMENT 'LETTER | EMAIL | SMS.',
  body_text                   VARCHAR    COMMENT 'Notice body (no SSN).',
  run_id                      VARCHAR    COMMENT 'Agent Studio / workflow run id.',
  created_at                  TIMESTAMP(6) COMMENT 'Row creation timestamp.'

)
COMMENT 'Outbound client notice written by send_client_notice (no carrier send).'
WITH (
  format = 'PARQUET',
  format_version = 2,
  partitioning = ARRAY['purpose_code']
);


-- High-volume production should partition by day or hour instead of run_id.
CREATE TABLE IF NOT EXISTS "iceberg-base"."retirement_distributions".agent_run_audit (
  run_id                    VARCHAR    COMMENT 'PK part. Agent Studio / workflow run id.',
  event_ts                  TIMESTAMP(6) COMMENT 'Event timestamp UTC.',
  claim_id                  VARCHAR    COMMENT 'Studio claim_id / case_id as string.',
  event_type                VARCHAR    COMMENT 'ROUTE_DECISION|WORKER_START|WORKER_END|ERROR|STOP.',
  next_step                 VARCHAR    COMMENT 'Playbook step id.',
  agent_role                VARCHAR    COMMENT 'Worker role id.',
  lane                      VARCHAR    COMMENT 'Routing lane.',
  needs_llm                 BOOLEAN   COMMENT 'Whether LLM tools were allowed.',
  terminal                  BOOLEAN   COMMENT 'Whether router marked terminal.',
  reason_probe_ids          VARCHAR    COMMENT 'JSON array of probe ids.',
  payload_json              VARCHAR    COMMENT 'Full decision / event JSON.'

)
COMMENT 'Append-only agent routing/worker audit events (Impala table-append).'
WITH (
  format = 'PARQUET',
  format_version = 2,
  partitioning = ARRAY['run_id']
);


-- High-volume production should partition by day or hour instead of run_id.
CREATE TABLE IF NOT EXISTS "iceberg-base"."retirement_distributions".agent_run_evidence (
  run_id                    VARCHAR    COMMENT 'FK/logical -> agent_run_audit.run_id.',
  evidence_ts               TIMESTAMP(6) COMMENT 'Evidence timestamp UTC.',
  claim_id                  VARCHAR    COMMENT 'Studio claim_id / case_id as string.',
  evidence_type             VARCHAR    COMMENT 'VALIDATION|WORKER_OUTPUT|other.',
  probe_id                  VARCHAR    COMMENT 'Optional probe id.',
  content_format            VARCHAR    COMMENT 'json|text.',
  content_text              VARCHAR    COMMENT 'Evidence payload.',
  content_uri               VARCHAR    COMMENT 'Optional external URI.'

)
COMMENT 'Evidence artifacts for an agent run. Keep PII out of payloads.'
WITH (
  format = 'PARQUET',
  format_version = 2,
  partitioning = ARRAY['run_id']
);
