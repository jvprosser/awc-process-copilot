-- =============================================================================
-- Statement of values — Cloudera Hive + Apache Iceberg DDL
-- =============================================================================
-- Engine target : CDP Hive / Impala Iceberg v2
-- Database      : underwriting
-- Prerequisite  : underwriting_iceberg.sql already applied
--
-- One row per subject of insurance at a location and building.
-- Oakridge_Plaza_Statement_of_Values.csv is location 001 / building 001:
--   Building                         4250000  RC   90%          deductible 5000
--   Business Income & Extra Expense   480000  ALS  1/3 Monthly  deductible 72
--   Equipment Breakdown              4250000  RC   N/A          deductible 5000
--   Outdoor Signs                      35000  RC   80%          deductible 1000
-- Equipment Breakdown repeats the building limit, so the routing total
-- excludes it: 4250000 + 480000 + 35000 = 4765000.
-- =============================================================================




CREATE TABLE IF NOT EXISTS "iceberg-base"."underwriting".statement_of_values (
  sov_id                    VARCHAR    COMMENT 'PK. One coverage line.',
  submission_id             BIGINT    COMMENT 'FK -> submissions.submission_id.',
  loc_number                VARCHAR    COMMENT 'Location number, e.g. 001.',
  bldg_number               VARCHAR    COMMENT 'Building number, e.g. 001.',
  named_insured             VARCHAR    COMMENT 'Named insured on the schedule.',
  street_address            VARCHAR    COMMENT 'Street address.',
  city                      VARCHAR    COMMENT 'City.',
  state                     VARCHAR    COMMENT 'State.',
  zip                       VARCHAR    COMMENT 'ZIP code.',
  subject_of_insurance      VARCHAR    COMMENT 'Building, Business Income & Extra Expense, Equipment Breakdown, Outdoor Signs.',
  occupancy                 VARCHAR    COMMENT 'Occupancy description.',
  construction_type         VARCHAR    COMMENT 'Schedule text, e.g. Masonry Non-Combustible (ISO 4).',
  year_built                INTEGER       COMMENT 'Year built.',
  area_sq_ft                INTEGER       COMMENT 'Building area in square feet.',
  sprinklered               BOOLEAN   COMMENT 'True when the schedule says Yes.',
  protection_class          VARCHAR    COMMENT 'Public protection class as printed, e.g. 02.',
  limit_amount              BIGINT    COMMENT 'Coverage limit in whole currency units.',
  valuation                 VARCHAR    COMMENT 'RC, ALS (12 Mos), or other valuation text.',
  coinsurance               VARCHAR    COMMENT '90%, 80%, N/A, or 1/3 Monthly.',
  deductible                INTEGER       COMMENT 'Deductible amount, or waiting period hours for business income.'

)
COMMENT 'Statement of values. One row per subject of insurance.'
WITH (
  format = 'PARQUET',
  format_version = 2,
  partitioning = ARRAY['submission_id']
);
