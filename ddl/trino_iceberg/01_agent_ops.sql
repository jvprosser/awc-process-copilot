CREATE SCHEMA IF NOT EXISTS "iceberg-base"."agent_ops";

CREATE TABLE IF NOT EXISTS "iceberg-base"."agent_ops".agent_run_audit (
  run_id           VARCHAR,
  event_ts         TIMESTAMP(6),
  pack_id          VARCHAR,
  entry_id         VARCHAR,
  event_type       VARCHAR,
  next_step        VARCHAR,
  agent_role       VARCHAR,
  lane             VARCHAR,
  needs_llm        BOOLEAN,
  terminal         BOOLEAN,
  reason_probe_ids VARCHAR,
  payload_json     VARCHAR
) WITH (
  format = 'PARQUET',
  format_version = 2,
  partitioning = ARRAY['pack_id', 'day(event_ts)']
);

CREATE TABLE IF NOT EXISTS "iceberg-base"."agent_ops".agent_run_evidence (
  run_id         VARCHAR,
  evidence_ts    TIMESTAMP(6),
  pack_id        VARCHAR,
  entry_id       VARCHAR,
  evidence_type  VARCHAR,
  probe_id       VARCHAR,
  content_format VARCHAR,
  content_text   VARCHAR,
  content_uri    VARCHAR
) WITH (
  format = 'PARQUET',
  format_version = 2,
  partitioning = ARRAY['pack_id', 'day(evidence_ts)']
);

CREATE TABLE IF NOT EXISTS "iceberg-base"."agent_ops".entry_checkpoint_response (
  checkpoint_id  VARCHAR,
  pack_id        VARCHAR,
  entry_id       VARCHAR,
  checkpoint_key VARCHAR,
  response_value VARCHAR,
  response_notes VARCHAR,
  reason_code    VARCHAR,
  responded_by   VARCHAR,
  run_id         VARCHAR,
  created_at     TIMESTAMP(6)
) WITH (
  format = 'PARQUET',
  format_version = 2,
  partitioning = ARRAY['pack_id', 'day(created_at)']
);

CREATE TABLE IF NOT EXISTS "iceberg-base"."agent_ops".checkpoint_precedent (
  precedent_id          VARCHAR,
  pack_id               VARCHAR,
  checkpoint_key        VARCHAR,
  decision_value        VARCHAR,
  reason_code           VARCHAR,
  source_type           VARCHAR,
  summary_text          VARCHAR,
  citation_count        INTEGER,
  source_checkpoint_ids VARCHAR,
  role_bucket           VARCHAR,
  status                VARCHAR,
  date_start            TIMESTAMP(6),
  date_end              TIMESTAMP(6),
  reviewed_by           VARCHAR,
  reviewed_at           TIMESTAMP(6),
  updated_at            TIMESTAMP(6)
) WITH (
  format = 'PARQUET',
  format_version = 2,
  partitioning = ARRAY['pack_id']
);

CREATE TABLE IF NOT EXISTS "iceberg-base"."agent_ops".entry_document (
  document_id        VARCHAR,
  event_id           VARCHAR,
  pack_id            VARCHAR,
  entry_type         VARCHAR,
  entry_id           VARCHAR,
  run_id             VARCHAR,
  direction          VARCHAR,
  doc_type           VARCHAR,
  mime_type          VARCHAR,
  content_uri        VARCHAR,
  object_version_id  VARCHAR,
  sha256             VARCHAR,
  byte_size          BIGINT,
  ocr_confidence     DOUBLE,
  source_system      VARCHAR,
  created_by         VARCHAR,
  created_at         TIMESTAMP(6),
  metadata_json      VARCHAR
) WITH (
  format = 'PARQUET',
  format_version = 2,
  partitioning = ARRAY['pack_id', 'day(created_at)']
);

CREATE TABLE IF NOT EXISTS "iceberg-base"."agent_ops".outbound_message (
  message_id       VARCHAR,
  pack_id          VARCHAR,
  entry_id         VARCHAR,
  purpose_code     VARCHAR,
  channel_code     VARCHAR,
  recipient_sha256 VARCHAR,
  document_id      VARCHAR,
  run_id           VARCHAR,
  created_at       TIMESTAMP(6)
) WITH (
  format = 'PARQUET',
  format_version = 2,
  partitioning = ARRAY['pack_id', 'day(created_at)']
);
