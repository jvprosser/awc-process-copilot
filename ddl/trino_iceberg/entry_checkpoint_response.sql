-- HITL answers. claims and fnol share car_insurance_claims.
-- Latest row per checkpoint_key is the value the playbook sees.

CREATE TABLE IF NOT EXISTS "iceberg-base"."car_insurance_claims".entry_checkpoint_response (
  checkpoint_id   VARCHAR,
  entry_id        VARCHAR,
  checkpoint_key  VARCHAR,
  response_value  VARCHAR,
  response_notes  VARCHAR,
  responded_by    VARCHAR,
  run_id          VARCHAR,
  created_at      TIMESTAMP(6)
)
WITH (format = 'PARQUET', format_version = 2);

CREATE TABLE IF NOT EXISTS "iceberg-base"."underwriting".entry_checkpoint_response (
  checkpoint_id   VARCHAR,
  entry_id        VARCHAR,
  checkpoint_key  VARCHAR,
  response_value  VARCHAR,
  response_notes  VARCHAR,
  responded_by    VARCHAR,
  run_id          VARCHAR,
  created_at      TIMESTAMP(6)
)
WITH (format = 'PARQUET', format_version = 2);
