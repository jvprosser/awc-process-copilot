-- =============================================================================
-- Scanned ACORD 125, 126, and 140 — Cloudera Hive + Apache Iceberg DDL
-- =============================================================================
-- Engine target : CDP Hive / Impala Iceberg v2
-- Database      : underwriting
-- Prerequisite  : underwriting_iceberg.sql already applied
--
-- One Mistral OCR response is one ocr_document. forms_detected on the sample
-- scan are ACORD 125 (2016/03), ACORD 140 (2016/03), and ACORD 126 (2016/03).
-- Annotation values live on ocr_field. Confidence lives on ocr_page and
-- ocr_word. The payload does not tie a word to a field.
--
-- ACORD 126 paths (acord-125-126-140-confidence.json):
--   acord_126_commercial_general_liability.coverages_and_limits.limits.each_occurrence
--   acord_126_commercial_general_liability.schedule_of_hazards.1.premises_ops_rate
--   acord_126_commercial_general_liability.schedule_of_hazards.1.class_code
--   acord_126_commercial_general_liability.general_liability_underwriting_questions.6.answer
-- Words under 0.8 on that scan: page 8 Rostova 0.691, page 8 Elena 0.738,
-- page 6 55.28 0.768, page 8 Vance 0.795.
-- =============================================================================




CREATE TABLE IF NOT EXISTS "iceberg-base"."underwriting".ocr_document (
  document_id               VARCHAR    COMMENT 'PK. One Mistral OCR response.',
  submission_id             BIGINT    COMMENT 'FK -> submissions.submission_id.',
  ocr_model                 VARCHAR    COMMENT 'OCR model name, e.g. mistral-ocr-2505.',
  pages_processed           INTEGER       COMMENT 'usage_info.pages_processed.',
  doc_size_bytes            BIGINT    COMMENT 'usage_info.doc_size_bytes.',
  application_date          VARCHAR    COMMENT 'submission_metadata.application_date, ISO-8601.',
  status_of_transaction     VARCHAR    COMMENT 'submission_metadata.status_of_transaction.'

)
COMMENT 'One scanned application. May contain ACORD 125, ACORD 126, and ACORD 140.'
WITH (
  format = 'PARQUET',
  format_version = 2,
  partitioning = ARRAY['submission_id']
);


CREATE TABLE IF NOT EXISTS "iceberg-base"."underwriting".ocr_form (
  form_id                   VARCHAR    COMMENT 'PK. One detected form on a scan.',
  document_id               VARCHAR    COMMENT 'FK -> ocr_document.document_id.',
  submission_id             BIGINT    COMMENT 'FK -> submissions.submission_id.',
  form_label                VARCHAR    COMMENT 'forms_detected entry, e.g. ACORD 126 (2016/03).'

)
COMMENT 'Forms detected on one scan. ACORD 125, 126, and 140 are separate rows.'
WITH (
  format = 'PARQUET',
  format_version = 2,
  partitioning = ARRAY['submission_id']
);


CREATE TABLE IF NOT EXISTS "iceberg-base"."underwriting".ocr_field (
  field_id                  VARCHAR    COMMENT 'PK. One annotation value.',
  document_id               VARCHAR    COMMENT 'FK -> ocr_document.document_id.',
  submission_id             BIGINT    COMMENT 'FK -> submissions.submission_id.',
  field_path                VARCHAR    COMMENT 'Dotted path. Repeating groups use a numeric index, e.g. acord_126_commercial_general_liability.schedule_of_hazards.1.class_code.',
  field_value               VARCHAR    COMMENT 'Annotation value. No confidence; scores are on ocr_word.'

)
COMMENT 'Flattened document_annotation for ACORD 125, ACORD 126, and ACORD 140.'
WITH (
  format = 'PARQUET',
  format_version = 2,
  partitioning = ARRAY['submission_id']
);


CREATE TABLE IF NOT EXISTS "iceberg-base"."underwriting".ocr_page (
  page_id                   VARCHAR    COMMENT 'PK. One page that carried confidence scores.',
  document_id               VARCHAR    COMMENT 'FK -> ocr_document.document_id.',
  submission_id             BIGINT    COMMENT 'FK -> submissions.submission_id.',
  page_index                INTEGER       COMMENT 'pages[].index from the OCR response.',
  average_page_confidence   DOUBLE    COMMENT 'average_page_confidence_score.',
  minimum_page_confidence   DOUBLE    COMMENT 'minimum_page_confidence_score.'

)
COMMENT 'Page-level OCR confidence. Markdown and dimensions are not stored.'
WITH (
  format = 'PARQUET',
  format_version = 2,
  partitioning = ARRAY['submission_id']
);


CREATE TABLE IF NOT EXISTS "iceberg-base"."underwriting".ocr_word (
  word_id                   VARCHAR    COMMENT 'PK. One scored token.',
  document_id               VARCHAR    COMMENT 'FK -> ocr_document.document_id.',
  submission_id             BIGINT    COMMENT 'FK -> submissions.submission_id.',
  page_index                INTEGER       COMMENT 'Page index of the token.',
  word_text                 VARCHAR    COMMENT 'word_confidence_scores[].text.',
  confidence                DOUBLE    COMMENT 'word_confidence_scores[].confidence.'

)
COMMENT 'Word confidence from the OCR response. The review probe reads this table.'
WITH (
  format = 'PARQUET',
  format_version = 2,
  partitioning = ARRAY['submission_id']
);
