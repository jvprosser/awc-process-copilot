# PD path demo (claim 401)

Application-table SQL below is Trino ANSI against `"iceberg-base"."car_insurance_claims"`. Audit, evidence, checkpoint, precedent, document, and outbound-message rows live in `"iceberg-base"."agent_ops"` and filter `pack_id` plus `entry_id`. Do not use Impala `INSERT INTO TABLE`, `REFRESH`, or `INVALIDATE METADATA`.


Repeatable demo of the property-damage probes on seed **401** with the `claims-copilot` bundle. Orchestrator chats, with Trino between them. The run does **not** walk FNOL → payout in one turn. Each **user message** classifies the current lake snapshot (`intake_and_route` re-reads routing signals). A new message in the same chat is enough; a new chat also works.

FNOL convert then PD uses claim **80088**, not 401. Runbook: [fnol-path-demo.md](fnol-path-demo.md#3-convert-then-pd-claim-80088). Leave **401** rows alone for this 401 path.

Chat the **Orchestrator** as a claims handler would: one sentence and a claim id. Do not mention tools, catalog labels, `run_id`, or `next_step`. Orchestrator supplies `run_id` and the specialist Role; the PD agent Goal owns the catalog write. Leave **402** / **403** / **404** rows alone.

Probe order (first match wins): R2.0 `CollectIncidentReportNumber` → R2.0b `WaitForIncidentNumber` → R2.1 `RequestPoliceReport` → R2.2 `DetermineFault` → … → R1.4 `PdClaimsReview`. Snapshot-to-`next_step` table: [architecture.md — typical PD path](architecture.md#typical-pd-path-separate-calls). Per-probe chats: [probe-action-tests.md](probe-action-tests.md).

| Snapshot | Lake | User says | Expect |
|---|---|---|---|
| A0 | no police, no intake number, no collect SMS | Please process claim 401. | `CollectIncidentReportNumber` / R2.0; collect SMS on `outbound_message` |
| A0b | no police, no intake number, collect SMS on file | Please process claim 401. | `WaitForIncidentNumber` / R2.0b; no second SMS |
| A1 | intake `SPD-25-11887`, no police | Please process claim 401. | `RequestPoliceReport` / R2.1; letter/task cite **SPD-25-11887** not 401 |
| B | police present, no fault | Please process claim 401. | `DetermineFault` / R2.2 |
| C | police + fault (seed) | Please process claim 401. | `PdClaimsReview` / R1.4 |

Coworker Role must be exactly `PD Claims Agent`. Playbook `agent_role` is `PdClaimsAgent`.

---

## 0. One-time setup

Skip if already done this session. These checks are for the operator, not the handler chats below.

1. Use `agent_bundles/claims-copilot`. Its only MCP server is `entry-ops-mcp`. Rebuild with `scripts/build_awc_bundles.py` after pack or tool edits.
2. The orchestrator calls `intake_and_route` (`pack_id` `claims`, `entry_type` `claim`). It does not call `run_named_query`.
3. Operator check, from a specialist that has `run_named_query`: `op` `list`, `pack_id` `claims`. The list must include `get_pd_view` and `create_pd_task`.
4. `packs/claims/playbook/playbook.yaml` has **R2.0** `CollectIncidentReportNumber` then **R2.0b** `WaitForIncidentNumber` before R2.1.
5. The PD sub-agent is `agent_bundles/claims-copilot/agents/pd-claims-agent.md`. It may call `run_named_query`, `run_named_write`, and `save_entry_artifact`. `create_pd_task` saves the collect SMS when `sms_written` is true. The police-report letter is written on `RequestPoliceReport` from the incident number.
6. In Trino, apply the shared operational tables once from [`ddl/trino_iceberg/01_agent_ops.sql`](../ddl/trino_iceberg/01_agent_ops.sql). Fresh full seed: [`ddl/trino_iceberg/car_insurance_claims_iceberg.sql`](../ddl/trino_iceberg/car_insurance_claims_iceberg.sql). PD work items land on `"iceberg-base"."agent_ops".agent_run_audit` with `pack_id = 'claims'` and `entry_id = '401'`. Saved SMS and letters land on `"iceberg-base"."agent_ops".entry_document`. Collect SMS rows land on `"iceberg-base"."agent_ops".outbound_message`. Incident numbers land on `"iceberg-base"."car_insurance_claims".police_report.report_number`.

---

## 1. Reset 401 to “no police, no intake, no fault”

Run in Trino. This is the start of every full PD demo.

```sql
DELETE FROM "iceberg-base"."agent_ops".agent_run_audit
WHERE pack_id = 'claims' AND entry_id = '401'
  AND json_extract_scalar(json_parse(payload_json), '$.work_item_kind') = 'pd_task';

DELETE FROM "iceberg-base"."agent_ops".entry_document
WHERE pack_id = 'claims' AND entry_id = '401';

DELETE FROM "iceberg-base"."agent_ops".outbound_message WHERE pack_id = 'claims' AND entry_id = '401';

DELETE FROM "iceberg-base"."car_insurance_claims".police_report
WHERE claim_id = 401;

DELETE FROM "iceberg-base"."car_insurance_claims".fault_determination
WHERE claim_id = 401;

-- expect 0, 0, 0, 0, 0
SELECT COUNT(*) FROM "iceberg-base"."car_insurance_claims".police_report WHERE claim_id = 401;
SELECT COUNT(*) FROM "iceberg-base"."agent_ops".outbound_message
WHERE pack_id = 'claims' AND entry_id = '401';
SELECT COUNT(*) FROM "iceberg-base"."car_insurance_claims".fault_determination WHERE claim_id = 401;
SELECT COUNT(*) FROM "iceberg-base"."agent_ops".agent_run_audit
WHERE pack_id = 'claims' AND entry_id = '401'
  AND json_extract_scalar(json_parse(payload_json), '$.work_item_kind') = 'pd_task';
SELECT COUNT(*) FROM "iceberg-base"."agent_ops".entry_document
WHERE pack_id = 'claims' AND entry_id = '401';
```

If `DELETE` is rejected, do **not** truncate `police_report` / `fault_determination` (that also wipes 403 / 402).

---

## 2. Snapshot A0 — `CollectIncidentReportNumber`

New user message (same Orchestrator chat is fine):

```text
Please process claim 401.
```

**Pass:** `next_step=CollectIncidentReportNumber`, `agent_role=PdClaimsAgent`, probe **R2.0**, `create_pd_task` `COLLECT_INCIDENT_NUMBER`. Trino shows an `outbound_message` row with `purpose_code = COLLECT_INCIDENT_REPORT_NUMBER`, `recipient_sha256`, and `document_id`. Live mode persists the SMS bytes via CDF on `"iceberg-base"."agent_ops".entry_document`. Orchestrator Goal supplies `run_id` (`demo-401-e2e`).

```sql
SELECT message_id, purpose_code, channel_code, recipient_sha256, document_id, run_id
FROM "iceberg-base"."agent_ops".outbound_message
WHERE pack_id = 'claims' AND entry_id = '401'
ORDER BY created_at DESC
LIMIT 1;
-- expect COLLECT_INCIDENT_REPORT_NUMBER, recipient_sha256, document_id

SELECT document_id, doc_type, content_uri, sha256
FROM "iceberg-base"."agent_ops".entry_document
WHERE pack_id = 'claims' AND entry_id = '401' AND doc_type = 'sms'
ORDER BY created_at DESC
LIMIT 1;

SELECT
  run_id,
  next_step,
  json_extract_scalar(json_parse(payload_json), '$.task_type_code') AS task_type_code,
  json_extract_scalar(json_parse(payload_json), '$.task_status_code') AS task_status_code,
  json_extract_scalar(json_parse(payload_json), '$.pd_task_id') AS pd_task_id,
  event_ts
FROM "iceberg-base"."agent_ops".agent_run_audit
WHERE pack_id = 'claims' AND entry_id = '401'
  AND json_extract_scalar(json_parse(payload_json), '$.work_item_kind') = 'pd_task'
  AND json_extract_scalar(json_parse(payload_json), '$.task_type_code') = 'COLLECT_INCIDENT_NUMBER';
```

The process turn saves the SMS draft and does not open Canvas. To preview that draft:

```text
Show this in Canvas.
```

The agent does **not** insert the incident-number stub on `police_report`. The policyholder (you, in Trino) does that next.

---

## 2b. Snapshot A0b — `WaitForIncidentNumber`

Leave the SMS row in place. Do **not** insert the incident-number stub yet. New user message:

```text
Please process claim 401.
```

**Pass:** `next_step=WaitForIncidentNumber`, probe **R2.0b**, playbook `write=write_audit_event` (the specialist calls `record_audit_event`). The lake still has **one** `COLLECT_INCIDENT_REPORT_NUMBER` SMS. Status-only: `Has an SMS been sent for claim 401?` — intake only; same `next_step`; no specialist write.

```sql
SELECT COUNT(*) AS sms_rows
FROM "iceberg-base"."agent_ops".outbound_message
WHERE pack_id = 'claims' AND entry_id = '401'
  AND purpose_code = 'COLLECT_INCIDENT_REPORT_NUMBER';
-- expect 1
```

---

## 3. Policyholder reply — incident number on file

This is the app update. Do **not** `UPDATE` if the table is empty — `INSERT` the intake stub. The stub keeps `report_date` set and leaves official-report details `NULL`, so `has_incident_report_number` is true and `has_police_report` stays false.

```sql
INSERT INTO "iceberg-base"."car_insurance_claims".police_report
SELECT CAST(5300 AS BIGINT), CAST(301 AS BIGINT), CAST(401 AS BIGINT),
       'SPD-25-11887', CAST(NULL AS VARCHAR), CAST(NULL AS BIGINT),
       CAST(NULL AS TIMESTAMP), CAST('2025-06-15' AS DATE),
       CAST(NULL AS BIGINT), CAST(NULL AS BOOLEAN), CAST(NULL AS VARCHAR),
       CURRENT_TIMESTAMP;

SELECT TRIM(report_number) AS incident_report_number, report_date
FROM "iceberg-base"."car_insurance_claims".police_report
WHERE claim_id = 401
  AND report_number IS NOT NULL
  AND TRIM(report_number) <> ''
ORDER BY created_at DESC, police_report_id DESC
LIMIT 1;
-- expect SPD-25-11887
```

---

## 4. Snapshot A1 — `RequestPoliceReport`

New user message (same Orchestrator chat is fine):

```text
Please process claim 401.
```

**Pass:** `next_step=RequestPoliceReport`, probe **R2.1**, view `incident_report_number=SPD-25-11887`, `police_reports` empty, task `REQUEST_POLICE_REPORT` with **`incident_report_number=SPD-25-11887`**. The police-report letter is written on this step. It requests **SPD-25-11887**, not claim 401 / `CLM-2025-000401`. It is not sent.

```sql
SELECT
  run_id,
  next_step,
  json_extract_scalar(json_parse(payload_json), '$.task_type_code') AS task_type_code,
  json_extract_scalar(json_parse(payload_json), '$.incident_report_number') AS incident_report_number,
  json_extract_scalar(json_parse(payload_json), '$.pd_task_id') AS pd_task_id,
  event_ts
FROM "iceberg-base"."agent_ops".agent_run_audit
WHERE pack_id = 'claims' AND entry_id = '401'
  AND json_extract_scalar(json_parse(payload_json), '$.work_item_kind') = 'pd_task'
  AND json_extract_scalar(json_parse(payload_json), '$.task_type_code') = 'REQUEST_POLICE_REPORT';
-- expect SPD-25-11887

SELECT run_id, pack_id, entry_id, event_type, next_step, agent_role
FROM "iceberg-base"."agent_ops".agent_run_audit
WHERE pack_id = 'claims' AND entry_id = '401' AND next_step = 'RequestPoliceReport';

SELECT document_id, doc_type, content_uri, sha256
FROM "iceberg-base"."agent_ops".entry_document
WHERE pack_id = 'claims' AND entry_id = '401' AND doc_type = 'letter'
ORDER BY created_at DESC
LIMIT 1;
```

The process turn saves the police-report letter and does not open Canvas. To preview that draft:

```text
Show this in Canvas.
```

The agent does **not** replace the intake stub with the official report. You do that next.

---

## 5. Advance lake — police present, still no fault

Delete the intake stub, then insert the official report. Do **not** `UPDATE` the stub row.

```sql
DELETE FROM "iceberg-base"."car_insurance_claims".police_report
WHERE police_report_id = 5300;

INSERT INTO "iceberg-base"."car_insurance_claims".police_report
SELECT CAST(5301 AS BIGINT), CAST(301 AS BIGINT), CAST(401 AS BIGINT),
       'SPD-25-11887', 'Springfield Police Department', CAST(12 AS BIGINT),
       TIMESTAMP '2025-06-15 18:10:00.000000', CAST('2025-06-15' AS DATE),
       CAST(501 AS BIGINT), TRUE,
       'Unit 2 cited for failure to reduce speed; rear-end collision.',
       TIMESTAMP '2025-06-16 08:00:00.000000';


SELECT COUNT(*) FROM "iceberg-base"."car_insurance_claims".police_report WHERE claim_id = 401;
-- expect 1
SELECT COUNT(*) FROM "iceberg-base"."car_insurance_claims".fault_determination WHERE claim_id = 401;
-- expect 0
```

If that `INSERT` duplicates (row 5301 already restored), skip it.

---

## 6. Snapshot B — `DetermineFault`

New user message (same Orchestrator chat is fine):

```text
Please process claim 401.
```

**Pass:** `next_step=DetermineFault`, probe **R2.2**, view shows a police row and empty `fault_determinations`, task `DETERMINE_FAULT`.

---

## 7. Advance lake — restore fault (full PD facts)

```sql
INSERT INTO "iceberg-base"."car_insurance_claims".fault_determination
SELECT CAST(5401 AS BIGINT), CAST(401 AS BIGINT), CAST(301 AS BIGINT),
       CAST(503 AS BIGINT), CAST(3 AS BIGINT),
       CAST(20.00 AS DECIMAL(5,2)), CAST(80.00 AS DECIMAL(5,2)),
       'POLICE', 'FINAL',
       TIMESTAMP '2025-06-18 10:00:00.000000',
       'Final liability: adverse primarily at fault based on police report and photos.',
       TIMESTAMP '2025-06-18 10:00:00.000000';

SELECT COUNT(*) FROM "iceberg-base"."car_insurance_claims".police_report WHERE claim_id = 401;
-- expect 1
SELECT COUNT(*) FROM "iceberg-base"."car_insurance_claims".fault_determination WHERE claim_id = 401;
-- expect 1
```

---

## 8. Snapshot C — `PdClaimsReview`

New user message (same Orchestrator chat is fine):

```text
Please process claim 401.
```

**Pass:** `next_step=PdClaimsReview`, probe **R1.4**, view has report `SPD-25-11887` and fault 20/80, task `PD_REVIEW`.

If you get `RequestSubroDecision`, `OpenSubrogationCase`, or `PursueSubrogationRecovery` instead, case **8801** or recovery **8901** is missing. A missing case with net recoverable under $1,000 asks the waiver gate (`R4.1a`) before it opens a case. Re-run those INSERTs from `ddl/trino_iceberg/car_insurance_claims_seed_data.sql` and chat again. Do not invent those rows in the crew.

---

## 9. Confirm the work items

```sql
SELECT
  run_id,
  next_step,
  json_extract_scalar(json_parse(payload_json), '$.task_type_code') AS task_type_code,
  json_extract_scalar(json_parse(payload_json), '$.task_status_code') AS task_status_code,
  json_extract_scalar(json_parse(payload_json), '$.incident_report_number') AS incident_report_number,
  json_extract_scalar(json_parse(payload_json), '$.pd_task_id') AS pd_task_id,
  event_ts
FROM "iceberg-base"."agent_ops".agent_run_audit
WHERE pack_id = 'claims' AND entry_id = '401'
  AND json_extract_scalar(json_parse(payload_json), '$.work_item_kind') = 'pd_task'
ORDER BY event_ts;
```

Expect OPEN work items: `COLLECT_INCIDENT_NUMBER`, `REQUEST_POLICE_REPORT` (incident **SPD-25-11887**), `DETERMINE_FAULT`, `PD_REVIEW`. `run_id` is whatever Orchestrator Goal used (typically `demo-401-e2e`).

---

## 10. Repeat from a clean slate

Run **step 1**, then 2 → 8 again. `"iceberg-base"."agent_ops".agent_run_audit` is append-only, so a rerun with the same `run_id` writes another receipt with the same hashed `pd_task_id` in `payload_json`. Use a fresh `run_id`, or delete that `run_id` from `agent_ops.agent_run_audit` with `pack_id = 'claims'`. `abandon_agent_audit_run` deletes audit rows for a `pack_id` and `run_id` and therefore also deletes the PD work-item record for that `run_id`.

To put 401 back to the original seed (police 5301 + fault 5401) without re-seeding the whole database, run steps **5** and **7** if those counts are 0.

---

## Short path (one chat)

Skip steps 1–7. On an already-seeded 401 (police + fault present):

```text
Please process claim 401.
```

That only demos `PdClaimsReview` when case **8801** and recovery **8901** are present. A missing case asks the waiver gate or opens a case, and does not walk the intake / police / fault gaps.
