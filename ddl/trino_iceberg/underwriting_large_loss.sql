-- =============================================================================
-- Large loss narrative — Cloudera Hive + Apache Iceberg DDL
-- =============================================================================
-- Engine target : CDP Hive / Impala Iceberg v2
-- Database      : underwriting
-- Prerequisite  : underwriting_iceberg.sql already applied
--
-- large-loss-narrative-scanned.json is a signed narrative for Oakridge Plaza.
-- Loss date 2024-02-18, amount 14250. The Apex invoice lines sum to 14250
-- and the invoice is paid in full. That date is before the Hartford loss
-- run terms that start 12/01/2024.
-- Word scores stay on ocr_word. The words under 0.8 are Rostova 0.741 and
-- Elena 0.768.
-- =============================================================================




CREATE TABLE IF NOT EXISTS "iceberg-base"."underwriting".large_loss_narrative (
  narrative_id              VARCHAR    COMMENT 'PK. One large loss narrative.',
  submission_id             BIGINT    COMMENT 'FK -> submissions.submission_id.',
  named_insured             VARCHAR    COMMENT 'Named insured.',
  date_prepared             VARCHAR    COMMENT 'Date prepared, ISO-8601.',
  related_claim_date        VARCHAR    COMMENT 'Date of loss, ISO-8601.',
  related_claim_amount      BIGINT    COMMENT 'Claim amount in whole currency units.',
  author                    VARCHAR    COMMENT 'Narrative author.',
  author_title              VARCHAR    COMMENT 'Author title.',
  claim_description         VARCHAR    COMMENT 'Loss narrative.',
  future_mitigation         VARCHAR    COMMENT 'Steps taken to prevent recurrence.',
  signature_detected        BOOLEAN   COMMENT 'True when the narrative signature is detected.',
  contractor_name           VARCHAR    COMMENT 'Invoice contractor.',
  invoice_number            VARCHAR    COMMENT 'Invoice number.',
  invoice_date              VARCHAR    COMMENT 'Invoice date, ISO-8601.',
  invoice_total             BIGINT    COMMENT 'Invoice total in whole currency units.',
  invoice_status            VARCHAR    COMMENT 'Paid in Full or another status printed on the invoice.'

)
COMMENT 'Large loss narrative and the remediation invoice header.'
WITH (
  format = 'PARQUET',
  format_version = 2,
  partitioning = ARRAY['submission_id']
);


CREATE TABLE IF NOT EXISTS "iceberg-base"."underwriting".large_loss_invoice_line (
  line_id                   VARCHAR    COMMENT 'PK. One invoice line.',
  narrative_id              VARCHAR    COMMENT 'FK -> large_loss_narrative.narrative_id.',
  submission_id             BIGINT    COMMENT 'FK -> submissions.submission_id.',
  description               VARCHAR    COMMENT 'Line description.',
  amount                    BIGINT    COMMENT 'Line amount in whole currency units.'

)
COMMENT 'Remediation invoice lines for a large loss narrative.'
WITH (
  format = 'PARQUET',
  format_version = 2,
  partitioning = ARRAY['submission_id']
);


CREATE TABLE IF NOT EXISTS "iceberg-base"."underwriting".large_loss_remediation (
  action_id                 VARCHAR    COMMENT 'PK. One remediation step.',
  narrative_id              VARCHAR    COMMENT 'FK -> large_loss_narrative.narrative_id.',
  submission_id             BIGINT    COMMENT 'FK -> submissions.submission_id.',
  action_text               VARCHAR    COMMENT 'Remediation action.'

)
COMMENT 'Remediation steps listed on a large loss narrative.'
WITH (
  format = 'PARQUET',
  format_version = 2,
  partitioning = ARRAY['submission_id']
);
