  -- =============================================================================
  -- Agent run audit tables (WAP branches via Iceberg MCP)
  -- Prerequisite for begin_agent_audit_run / append_* / promote_* helpers.
  -- =============================================================================

  

  -- High-volume production should partition by day or hour instead of run_id.
CREATE TABLE IF NOT EXISTS "iceberg-base"."car_insurance_claims".agent_run_audit (
    run_id              VARCHAR  COMMENT 'PK part. Agent Studio / workflow run id',
    event_ts            TIMESTAMP(6) COMMENT 'Event timestamp UTC',
    claim_id            VARCHAR  COMMENT 'Claim surrogate id as string',
    event_type          VARCHAR  COMMENT 'ROUTE_DECISION|WORKER_START|WORKER_END|ERROR|STOP',
    next_step           VARCHAR  COMMENT 'Playbook step id',
    agent_role          VARCHAR  COMMENT 'Worker role id',
    lane                VARCHAR  COMMENT 'Routing lane',
    needs_llm           BOOLEAN COMMENT 'Whether LLM tools were allowed',
    terminal            BOOLEAN COMMENT 'Whether router marked terminal',
    reason_probe_ids    VARCHAR  COMMENT 'JSON array of probe ids',
    payload_json        VARCHAR  COMMENT 'Full decision / event JSON'
  
)
COMMENT 'Append-only agent routing/worker audit events. Writes should target Iceberg branches branch_agent_run_<run_id>.'
WITH (
  format = 'PARQUET',
  format_version = 2,
  partitioning = ARRAY['run_id']
);


  -- High-volume production should partition by day or hour instead of run_id.
CREATE TABLE IF NOT EXISTS "iceberg-base"."car_insurance_claims".agent_run_evidence (
    run_id              VARCHAR  COMMENT 'FK/logical -> agent_run_audit.run_id',
    evidence_ts         TIMESTAMP(6) COMMENT 'Evidence timestamp UTC',
    claim_id            VARCHAR,
    evidence_type       VARCHAR  COMMENT 'SPARQL_TRACE|VALIDATION|GRAPH_TTL|WORKER_OUTPUT',
    probe_id            VARCHAR  COMMENT 'Optional probe id',
    content_format      VARCHAR  COMMENT 'json|turtle|text',
    content_text        VARCHAR  COMMENT 'Evidence payload',
    content_uri         VARCHAR  COMMENT 'Optional external URI if payload stored elsewhere'
  
)
COMMENT 'Evidence artifacts for an agent run (probe traces, validation, graph excerpts). Branch-write via Iceberg MCP.'
WITH (
  format = 'PARQUET',
  format_version = 2,
  partitioning = ARRAY['run_id']
);
