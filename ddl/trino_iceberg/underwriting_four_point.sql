-- =============================================================================
-- 4-point system update verification — Cloudera Hive + Apache Iceberg DDL
-- =============================================================================
-- Engine target : CDP Hive / Impala Iceberg v2
-- Database      : underwriting
-- Prerequisite  : underwriting_iceberg.sql already applied
--
-- 4-point-inspection-scanned.json is one page for Oakridge Plaza, built 2004.
-- Roof: TPO membrane, full replacement 2021.
-- Plumbing: copper / PVC, original 2004, no polybutylene.
-- Electrical: copper 800-amp, original 2004, no aluminum branch wiring.
-- HVAC: rooftop units, partial replacement 2023.
-- Word scores stay on ocr_word. On this page the words under 0.8 are
-- OConnor 0.718 and James 0.742.
-- =============================================================================




CREATE TABLE IF NOT EXISTS "iceberg-base"."underwriting".four_point_inspection (
  inspection_id             VARCHAR    COMMENT 'PK. One 4-point inspection.',
  submission_id             BIGINT    COMMENT 'FK -> submissions.submission_id.',
  form_title                VARCHAR    COMMENT '4-POINT SYSTEM UPDATE VERIFICATION.',
  inspection_date           VARCHAR    COMMENT 'Inspection date, ISO-8601.',
  property_address          VARCHAR    COMMENT 'Address printed on the inspection.',
  named_insured             VARCHAR    COMMENT 'Named insured.',
  year_built                INTEGER       COMMENT 'Year built printed on the inspection.',
  inspector_name            VARCHAR    COMMENT 'Inspector name.',
  license_number            VARCHAR    COMMENT 'Inspector license number.',
  company_name              VARCHAR    COMMENT 'Inspection company.',
  signature_detected        BOOLEAN   COMMENT 'True when a signature is detected.',
  date_signed               VARCHAR    COMMENT 'Signature date, ISO-8601.'

)
COMMENT '4-point roof, plumbing, electrical, and HVAC inspection.'
WITH (
  format = 'PARQUET',
  format_version = 2,
  partitioning = ARRAY['submission_id']
);


CREATE TABLE IF NOT EXISTS "iceberg-base"."underwriting".four_point_system (
  system_id                 VARCHAR    COMMENT 'PK. One inspected system.',
  inspection_id             VARCHAR    COMMENT 'FK -> four_point_inspection.inspection_id.',
  submission_id             BIGINT    COMMENT 'FK -> submissions.submission_id.',
  system_name               VARCHAR    COMMENT 'roof, plumbing, electrical, or hvac.',
  system_type               VARCHAR    COMMENT 'System description printed on the form.',
  year_last_updated         INTEGER       COMMENT 'Year the system was last updated.',
  update_type               VARCHAR    COMMENT 'Full Replacement, Partial Replacement, or Original.',
  notes                     VARCHAR    COMMENT 'Inspector notes for the system.'

)
COMMENT 'Roof, plumbing, electrical, and HVAC rows on a 4-point inspection.'
WITH (
  format = 'PARQUET',
  format_version = 2,
  partitioning = ARRAY['submission_id']
);
