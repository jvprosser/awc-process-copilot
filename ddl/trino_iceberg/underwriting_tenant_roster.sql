-- =============================================================================
-- Tenant roster — Cloudera Hive + Apache Iceberg DDL
-- =============================================================================
-- Engine target : CDP Hive / Impala Iceberg v2
-- Database      : underwriting
-- Prerequisite  : underwriting_iceberg.sql already applied
--
-- tenant-roster-scanned.json is the Oakridge Plaza roster as of 2026-11-15.
-- Four units total 18500 sq ft, vacancy is 0, and the signature is present.
-- Units A–D and their areas match the ACORD 810 rent roll.
-- Unit A states there is no commercial cooking.
-- Word scores stay on ocr_word. The lowest word on the page is Manager at 0.812.
-- =============================================================================




CREATE TABLE IF NOT EXISTS "iceberg-base"."underwriting".tenant_roster (
  roster_id                     VARCHAR    COMMENT 'PK. One tenant roster.',
  submission_id                 BIGINT    COMMENT 'FK -> submissions.submission_id.',
  named_insured                 VARCHAR    COMMENT 'Named insured.',
  property_address              VARCHAR    COMMENT 'Property address.',
  as_of_date                    VARCHAR    COMMENT 'Roster date, ISO-8601.',
  total_rentable_area_sq_ft     INTEGER       COMMENT 'Total rentable area.',
  occupied_area_sq_ft           INTEGER       COMMENT 'Occupied area.',
  vacant_area_sq_ft             INTEGER       COMMENT 'Vacant area.',
  vacancy_rate_percentage       DOUBLE    COMMENT 'Vacancy rate as printed, e.g. 0.0.',
  total_units                   INTEGER       COMMENT 'Unit count printed on the summary.',
  certified_by                  VARCHAR    COMMENT 'Certifying party.',
  signature_detected            BOOLEAN   COMMENT 'True when a certification signature is detected.'

)
COMMENT 'Tenant roster header and building occupancy summary.'
WITH (
  format = 'PARQUET',
  format_version = 2,
  partitioning = ARRAY['submission_id']
);


CREATE TABLE IF NOT EXISTS "iceberg-base"."underwriting".tenant_roster_unit (
  unit_id                       VARCHAR    COMMENT 'PK. One roster unit.',
  roster_id                     VARCHAR    COMMENT 'FK -> tenant_roster.roster_id.',
  submission_id                 BIGINT    COMMENT 'FK -> submissions.submission_id.',
  unit_number                   VARCHAR    COMMENT 'Unit letter or number.',
  tenant_name                   VARCHAR    COMMENT 'Tenant name.',
  area_sq_ft                    INTEGER       COMMENT 'Unit area.',
  percent_of_total_area         DOUBLE    COMMENT 'Share of building area as printed.',
  business_classification       VARCHAR    COMMENT 'Business classification.',
  operations_description        VARCHAR    COMMENT 'Operations description.',
  lease_expiration              VARCHAR    COMMENT 'Lease expiration, ISO-8601.'

)
COMMENT 'Units on a tenant roster.'
WITH (
  format = 'PARQUET',
  format_version = 2,
  partitioning = ARRAY['submission_id']
);
