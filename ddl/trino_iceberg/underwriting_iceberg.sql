-- =============================================================================
-- Underwriting submissions — Cloudera Hive + Apache Iceberg DDL
-- =============================================================================
-- Engine target : CDP Hive / Impala Iceberg v2
-- Database      : underwriting
-- Demo cases    : 9100 decline class, 9101 inspection boundary,
--                 9102 survey then flood referral, 9103 straight-through,
--                 9104 senior referral, 9105 human review,
--                 9106 TIV knockout, 9107 unassigned (then bind)
-- submission_id is the bigint surrogate. submission_number is SUB-9100.
--
-- JSON contract (Studio / MCP): packs/underwriting/fixtures/
-- CREATE TABLE shape: not EXTERNAL; COMMENT before PARTITIONED BY SPEC.
-- =============================================================================





CREATE TABLE IF NOT EXISTS "iceberg-base"."underwriting".submissions (
  submission_id             BIGINT    COMMENT 'PK. Studio claim_id (9200).',
  submission_number         VARCHAR    COMMENT 'Business key (SUB-9200). Not the lookup id.',
  producer_id               VARCHAR    COMMENT 'Producer / broker identifier.',
  applicant_tax_id          VARCHAR    COMMENT 'Applicant tax id (demo values only).',
  line_of_business          VARCHAR    COMMENT 'Primary line, e.g. COMMERCIAL_PROPERTY.',
  class_code                VARCHAR    COMMENT 'Appetite class code.',
  total_insured_value       BIGINT    COMMENT 'Total insured value in whole currency units.',
  submission_timestamp      TIMESTAMP(6) COMMENT 'When the submission was ingested.',
  submission_status_code    VARCHAR    COMMENT 'OPEN | DECLINED | QUOTED | REFERRED.'

)
COMMENT 'Underwriting submission spine (one row per Studio claim_id).'
WITH (
  format = 'PARQUET',
  format_version = 2,
  partitioning = ARRAY['submission_status_code']
);


CREATE TABLE IF NOT EXISTS "iceberg-base"."underwriting".mvr_reports (
  mvr_id                    VARCHAR    COMMENT 'PK. Motor vehicle report id.',
  submission_id             BIGINT    COMMENT 'FK -> submissions.submission_id.',
  violation_count           INTEGER       COMMENT 'Count of violations on the report.',
  major_violation           BOOLEAN   COMMENT 'True when a major violation is present.',
  report_status_code        VARCHAR    COMMENT 'ON_FILE | REQUESTED.'

)
COMMENT 'Motor vehicle report rows for a submission.'
WITH (
  format = 'PARQUET',
  format_version = 2,
  partitioning = ARRAY['report_status_code']
);


CREATE TABLE IF NOT EXISTS "iceberg-base"."underwriting".property_risk_scores (
  risk_score_id             VARCHAR    COMMENT 'PK. Property risk score id.',
  submission_id             BIGINT    COMMENT 'FK -> submissions.submission_id.',
  is_in_flood_plain         BOOLEAN   COMMENT 'True when the location is in a flood plain.',
  inspection_completed      BOOLEAN   COMMENT 'True when the property inspection is on file.',
  flood_zone                VARCHAR    COMMENT 'Flood zone code, or NONE.'

)
COMMENT 'Property flood and inspection flags for CEL routing.'
WITH (
  format = 'PARQUET',
  format_version = 2,
  partitioning = ARRAY['flood_zone']
);


CREATE TABLE IF NOT EXISTS "iceberg-base"."underwriting".loss_history_summary (
  loss_summary_id           VARCHAR    COMMENT 'PK. Loss history summary id.',
  submission_id             BIGINT    COMMENT 'FK -> submissions.submission_id.',
  prior_claims_count        INTEGER       COMMENT 'Prior claims counted for referral and bind.',
  has_open_loss_past_36m    BOOLEAN   COMMENT 'True when an open loss exists in the past 36 months.',
  financial_stability_tier  VARCHAR    COMMENT 'A | B | C. Rating table key.'

)
COMMENT 'Loss history and financial stability tier for a submission.'
WITH (
  format = 'PARQUET',
  format_version = 2,
  partitioning = ARRAY['financial_stability_tier']
);


CREATE TABLE IF NOT EXISTS "iceberg-base"."underwriting".appetite_class_codes (
  class_code                VARCHAR    COMMENT 'PK. Class code (4812 and 5921 are prohibited).',
  appetite_status_code      VARCHAR    COMMENT 'PROHIBITED | ACCEPT.'

)
COMMENT 'Governed appetite list. Playbook CEL is the runtime knockout.'
WITH (
  format = 'PARQUET',
  format_version = 2,
  partitioning = ARRAY['appetite_status_code']
);


CREATE TABLE IF NOT EXISTS "iceberg-base"."underwriting".submission_decline (
  decline_id                VARCHAR    COMMENT 'PK. Decline row id.',
  submission_id             BIGINT    COMMENT 'FK -> submissions.submission_id.',
  reason_code               VARCHAR    COMMENT 'Allow-listed reason. OUT_OF_APPETITE.',
  run_id                    VARCHAR    COMMENT 'Agent run id.',
  created_at                TIMESTAMP(6) COMMENT 'Row creation timestamp.'

)
COMMENT 'Playbook decline write (write_submission_decline).'
WITH (
  format = 'PARQUET',
  format_version = 2,
  partitioning = ARRAY['reason_code']
);


CREATE TABLE IF NOT EXISTS "iceberg-base"."underwriting".quote_issuance (
  quote_id                  VARCHAR    COMMENT 'PK. Indicative quote id.',
  submission_id             BIGINT    COMMENT 'FK -> submissions.submission_id.',
  rating_tier               VARCHAR    COMMENT 'A | B | C | STANDARD. Computed by the catalog.',
  premium_cents             BIGINT    COMMENT 'Premium in cents. Computed by the catalog.',
  run_id                    VARCHAR    COMMENT 'Agent run id.',
  created_at                TIMESTAMP(6) COMMENT 'Row creation timestamp.'

)
COMMENT 'Indicative quote write (write_quote_issuance). Premium is not an agent argument.'
WITH (
  format = 'PARQUET',
  format_version = 2,
  partitioning = ARRAY['rating_tier']
);


CREATE TABLE IF NOT EXISTS "iceberg-base"."underwriting".data_enrichment_request (
  enrichment_id             VARCHAR    COMMENT 'PK. Third-party data request id.',
  submission_id             BIGINT    COMMENT 'FK -> submissions.submission_id.',
  provider_type             VARCHAR    COMMENT 'Allow-listed provider. INSPECTION.',
  run_id                    VARCHAR    COMMENT 'Agent run id.',
  created_at                TIMESTAMP(6) COMMENT 'Row creation timestamp.'

)
COMMENT 'Inspection / data order (write_data_enrichment_request).'
WITH (
  format = 'PARQUET',
  format_version = 2,
  partitioning = ARRAY['provider_type']
);


CREATE TABLE IF NOT EXISTS "iceberg-base"."underwriting".referral_queue (
  referral_id               VARCHAR    COMMENT 'PK. Referral row id.',
  submission_id             BIGINT    COMMENT 'FK -> submissions.submission_id.',
  queue_code                VARCHAR    COMMENT 'SENIOR_UW.',
  run_id                    VARCHAR    COMMENT 'Agent run id.',
  created_at                TIMESTAMP(6) COMMENT 'Row creation timestamp.'

)
COMMENT 'Senior underwriter queue (write_referral_queue).'
WITH (
  format = 'PARQUET',
  format_version = 2,
  partitioning = ARRAY['queue_code']
);


CREATE TABLE IF NOT EXISTS "iceberg-base"."underwriting".person (
  party_id                  BIGINT    COMMENT 'PK. Demo underwriter party id (14 = Riley Cho).',
  first_name                VARCHAR    COMMENT 'Given name.',
  last_name                 VARCHAR    COMMENT 'Family name.'

)
COMMENT 'Person rows for underwriter assignment. Demo owner is party 14.'
WITH (
  format = 'PARQUET',
  format_version = 2,
  partitioning = ARRAY['party_id']
);


CREATE TABLE IF NOT EXISTS "iceberg-base"."underwriting".submission_party_role (
  submission_party_role_id  VARCHAR    COMMENT 'PK. Surrogate for a party playing a role on a submission.',
  submission_id             BIGINT    COMMENT 'FK -> submissions.submission_id.',
  party_id                  BIGINT    COMMENT 'FK -> person.party_id.',
  role_type_code            VARCHAR    COMMENT 'UNDERWRITER.',
  assigned_at               TIMESTAMP(6) COMMENT 'When the role assignment started.',
  unassigned_at             TIMESTAMP(6) COMMENT 'When the role assignment ended; NULL if current.',
  is_current_assignment     BOOLEAN   COMMENT 'True for the active assignment of this role type.',
  created_at                TIMESTAMP(6) COMMENT 'Row creation timestamp.'

)
COMMENT 'Current and historical underwriter assignment. Authoritative owner of a submission.'
WITH (
  format = 'PARQUET',
  format_version = 2,
  partitioning = ARRAY['role_type_code', 'is_current_assignment']
);


-- High-volume production should partition by day or hour instead of run_id.
CREATE TABLE IF NOT EXISTS "iceberg-base"."underwriting".agent_run_audit (
  run_id                    VARCHAR    COMMENT 'PK part. Agent Studio / workflow run id.',
  event_ts                  TIMESTAMP(6) COMMENT 'Event timestamp UTC.',
  claim_id                  VARCHAR    COMMENT 'Studio claim_id / submission id.',
  event_type                VARCHAR    COMMENT 'Playbook next_step or audit event type.',
  next_step                 VARCHAR    COMMENT 'Playbook step id.',
  agent_role                VARCHAR    COMMENT 'Worker role id.',
  lane                      VARCHAR    COMMENT 'Routing lane.',
  needs_llm                 BOOLEAN   COMMENT 'Whether LLM tools were allowed.',
  terminal                  BOOLEAN   COMMENT 'Whether router marked terminal.',
  reason_probe_ids          VARCHAR    COMMENT 'JSON array of probe ids.',
  payload_json              VARCHAR    COMMENT 'playbook_version, cel, and lake snapshot.'

)
COMMENT 'Append-only underwriting decision audit (Impala table-append).'
WITH (
  format = 'PARQUET',
  format_version = 2,
  partitioning = ARRAY['run_id']
);


-- High-volume production should partition by day or hour instead of run_id.
CREATE TABLE IF NOT EXISTS "iceberg-base"."underwriting".agent_run_evidence (
  run_id                    VARCHAR    COMMENT 'FK/logical -> agent_run_audit.run_id.',
  evidence_ts               TIMESTAMP(6) COMMENT 'Evidence timestamp UTC.',
  claim_id                  VARCHAR    COMMENT 'Studio claim_id / submission id.',
  evidence_type             VARCHAR    COMMENT 'VALIDATION|WORKER_OUTPUT|other.',
  probe_id                  VARCHAR    COMMENT 'Optional probe id.',
  content_format            VARCHAR    COMMENT 'json|text.',
  content_text              VARCHAR    COMMENT 'Evidence payload.',
  content_uri               VARCHAR    COMMENT 'Optional external URI.'

)
COMMENT 'Evidence artifacts for an underwriting agent run.'
WITH (
  format = 'PARQUET',
  format_version = 2,
  partitioning = ARRAY['run_id']
);
