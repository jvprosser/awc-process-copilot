-- Additive FNOL tables for an already-loaded car_insurance_claims lake.
-- Notice grain is not a claim. Fresh full seed: tables are also in
-- car_insurance_claims_iceberg.sql. Seed row 88: car_insurance_claims_seed_fnol_88.sql.



CREATE TABLE IF NOT EXISTS "iceberg-base"."car_insurance_claims".fnol (
  fnol_id                   BIGINT    COMMENT 'PK. Surrogate first-notice id (not a claim_id).',
  fnol_number               VARCHAR    COMMENT 'Business key, e.g. FNOL-2026-00088.',
  report_timestamp          TIMESTAMP(6) COMMENT 'When the notice was taken.',
  reported_by_relationship  VARCHAR    COMMENT 'POLICYHOLDER | AGENT | OTHER.',
  intake_channel            VARCHAR    COMMENT 'APP | PHONE | PORTAL.',
  intake_purpose_code       VARCHAR    COMMENT 'RECORD_ONLY_NOTIFICATION | CLAIM_INTAKE.',
  policy_id                 BIGINT    COMMENT 'FK -> insurance_policy.policy_id.',
  insurable_object_id       BIGINT    COMMENT 'FK -> insurable_object / vehicle.',
  loss_event_id             BIGINT    COMMENT 'FK -> loss_event.loss_event_id.',
  estimated_loss_amount     DECIMAL(18,2) COMMENT 'Reporter estimate at notice; not a reserve.',
  triage_status_code        VARCHAR    COMMENT 'OPEN | DENIED | INCIDENT_ONLY | ADJUSTER_REVIEW | CONVERTED.',
  claim_id                  BIGINT    COMMENT 'Nullable FK -> claim.claim_id after convert_fnol_to_claim.',
  run_id                    VARCHAR    COMMENT 'Optional agent run that last wrote triage.',
  created_at                TIMESTAMP(6) COMMENT 'Row creation timestamp.'

)
COMMENT 'First notice of loss. One notice file; not a claim until convert_fnol_to_claim.'
WITH (
  format = 'PARQUET',
  format_version = 2,
  partitioning = ARRAY['triage_status_code', 'year(report_timestamp)']
);

CREATE TABLE IF NOT EXISTS "iceberg-base"."car_insurance_claims".fnol_injury (
  fnol_injury_id            BIGINT    COMMENT 'PK. Surrogate injury reported at FNOL.',
  fnol_id                   BIGINT    COMMENT 'FK -> fnol.fnol_id.',
  party_id                  BIGINT    COMMENT 'Optional injured party.',
  injury_severity_code      VARCHAR    COMMENT 'MINOR | MODERATE | SEVERE | UNKNOWN.',
  body_part_code            VARCHAR    COMMENT 'Optional body-part code.',
  created_at                TIMESTAMP(6) COMMENT 'Row creation timestamp.'

)
COMMENT 'Injury reported on a notice before a claim exists (not claim_injury).'
WITH (
  format = 'PARQUET',
  format_version = 2,
  partitioning = ARRAY['year(created_at)']
);

CREATE TABLE IF NOT EXISTS "iceberg-base"."car_insurance_claims".fnol_third_party_vehicle (
  fnol_third_party_vehicle_id BIGINT COMMENT 'PK. Surrogate third-party vehicle at FNOL.',
  fnol_id                   BIGINT    COMMENT 'FK -> fnol.fnol_id.',
  vin                       VARCHAR    COMMENT 'Optional third-party VIN.',
  make_name                 VARCHAR    COMMENT 'Optional make.',
  model_name                VARCHAR    COMMENT 'Optional model.',
  license_plate_number      VARCHAR    COMMENT 'Optional plate.',
  created_at                TIMESTAMP(6) COMMENT 'Row creation timestamp.'

)
COMMENT 'Third-party vehicle on a notice before a claim exists.'
WITH (
  format = 'PARQUET',
  format_version = 2,
  partitioning = ARRAY['year(created_at)']
);



