-- =============================================================================
-- Carrier loss run — Cloudera Hive + Apache Iceberg DDL
-- =============================================================================
-- Engine target : CDP Hive / Impala Iceberg v2
-- Database      : underwriting
-- Prerequisite  : underwriting_iceberg.sql already applied
--
-- loss-run-report.json is a Hartford loss run for Oakridge Plaza Holdings,
-- policy 42-UEN-88412. The two terms from 12/01/2024 through 12/01/2026
-- each show 0 claims and 0 incurred, and the aggregate matches.
-- claims_detail is empty, so detail_claim_count is 0.
-- The certification has no authorized signature.
-- Word scores stay on ocr_word. The lowest word on the sample page is
-- "reported" at 0.942.
-- This two-year run does not replace claims_count_36m or total_incurred_36m.
-- =============================================================================




CREATE TABLE IF NOT EXISTS "iceberg-base"."underwriting".loss_run_report (
  report_id                     VARCHAR    COMMENT 'PK. One carrier loss run.',
  submission_id                 BIGINT    COMMENT 'FK -> submissions.submission_id.',
  carrier                       VARCHAR    COMMENT 'Reporting carrier.',
  named_insured                 VARCHAR    COMMENT 'Named insured.',
  valuation_date                VARCHAR    COMMENT 'Valuation date, ISO-8601.',
  report_run_date               VARCHAR    COMMENT 'Report run date, ISO-8601.',
  total_claims_count            INTEGER       COMMENT 'Aggregate claim count.',
  detail_claim_count            INTEGER       COMMENT 'Length of claims_detail.',
  total_paid_indemnity          BIGINT    COMMENT 'Aggregate paid indemnity.',
  total_paid_expense            BIGINT    COMMENT 'Aggregate paid expense.',
  total_outstanding_reserve     BIGINT    COMMENT 'Aggregate outstanding reserve.',
  total_gross_incurred          BIGINT    COMMENT 'Aggregate gross incurred.',
  signature_detected            BOOLEAN   COMMENT 'True when an authorized signature is detected.',
  certification_statement       VARCHAR    COMMENT 'Certification text printed on the report.'

)
COMMENT 'Carrier loss run header and account totals.'
WITH (
  format = 'PARQUET',
  format_version = 2,
  partitioning = ARRAY['submission_id']
);


CREATE TABLE IF NOT EXISTS "iceberg-base"."underwriting".loss_run_policy (
  policy_row_id                 VARCHAR    COMMENT 'PK. One policy term on a loss run.',
  report_id                     VARCHAR    COMMENT 'FK -> loss_run_report.report_id.',
  submission_id                 BIGINT    COMMENT 'FK -> submissions.submission_id.',
  policy_number                 VARCHAR    COMMENT 'Policy number.',
  policy_term                   VARCHAR    COMMENT 'Term as printed, e.g. 12/01/2024 to 12/01/2025.',
  line_of_business              VARCHAR    COMMENT 'Line of business as printed.',
  total_claims                  INTEGER       COMMENT 'Claims in the term.',
  total_incurred                BIGINT    COMMENT 'Incurred in the term.',
  total_paid                    BIGINT    COMMENT 'Paid in the term.',
  total_reserved                BIGINT    COMMENT 'Reserved in the term.',
  total_recovered               BIGINT    COMMENT 'Recovered in the term.'

)
COMMENT 'Policy-term totals on a carrier loss run.'
WITH (
  format = 'PARQUET',
  format_version = 2,
  partitioning = ARRAY['submission_id']
);
