# FNOL path demo (notice 88)

Application-table SQL below is Trino ANSI against `"iceberg-base"."car_insurance_claims"`. FNOL and claims share that application schema. Operational rows live in `"iceberg-base"."agent_ops"` and stay isolated by `pack_id`: notice writes use `fnol`, and PD on converted claim **80088** uses `claims`. Do not use Impala `INSERT INTO TABLE`, `REFRESH`, or `INVALIDATE METADATA`.


Repeatable demo of first-notice triage with the `claims-copilot` bundle. A notice is **not** a claim. Seed **88** is Marcus Vance / `PA-9018442-01` / RAV4 garage scrape: active policy, listed vehicle, collision covered, no injury or third party, estimated 450 vs 1000 deductible, `RECORD_ONLY_NOTIFICATION`. First match is **F6** `ConvertFnolToIncidentOnly`.

Leave **401** / **402** / **403** / **404** rows alone.

Chat the **Orchestrator** as a handler: one sentence and an FNOL id. Do not mention tools, catalog labels, `run_id`, or probe ids.

| Snapshot | Lake | User says | Expect |
|---|---|---|---|
| Seed | FNOL 88 OPEN, 450 vs 1000 | Please process FNOL 88. | `ConvertFnolToIncidentOnly` / F6; `close_fnol_incident_only` |
| Alias | same | Please process FNOL-2026-00088. | same |
| Grey band | estimated_loss 800 | Please process FNOL 88. | `FnolAdjusterReview` / F4b; `review_fnol` |
| Over deductible | estimated_loss 1500 | Please process FNOL 88. | `ConvertFnolToClaim` / F5; claim **80088**; then PD on 80088 |
| Injury | one `fnol_injury` row | Please process FNOL 88. | `ConvertFnolToClaim` / F2 |
| Lapsed | policy LAPSED | Please process FNOL 88. | `DenyFnolNoCoverage` / F1; `deny_fnol` (no claim row) |
| Already converted | `fnol.claim_id` set | Please process FNOL 88. | `FnolAlreadyTriaged` / F0; then process claim N |

Coworker Roles must be exactly `FNOL Agent`, `Deny Agent`, or `Human Review Agent`. Convert-then-PD also needs `PD Claims Agent`.

---

## 0. One-time setup

1. Use `agent_bundles/claims-copilot`. Its only MCP server is `entry-ops-mcp`. FNOL intake is `intake_and_route` with `pack_id` `fnol` and `entry_type` `fnol`.
2. Operator check, from a specialist that has `run_named_query`: `op` `list`, `pack_id` `fnol`. The list must include `get_fnol_spine`, `get_fnol_routing_signals`, `deny_fnol`, `close_fnol_incident_only`, `convert_fnol_to_claim`, and `review_fnol`.
3. `packs/fnol/playbook/playbook.yaml` has **F0–F7** before the claims probes.
4. Sub-agents: `fnol-agent`, `deny-agent`, `human-review-agent`, and `pd-claims-agent` for convert-then-PD. Prompts are `agent_bundles/claims-copilot/agents/`.
5. In Trino, create FNOL tables if they do not exist, then seed 88. Fresh full seed: [`ddl/trino_iceberg/car_insurance_claims_iceberg.sql`](../ddl/trino_iceberg/car_insurance_claims_iceberg.sql) then [`car_insurance_claims_seed_data.sql`](../ddl/trino_iceberg/car_insurance_claims_seed_data.sql). Apply the shared operational tables once from [`ddl/trino_iceberg/01_agent_ops.sql`](../ddl/trino_iceberg/01_agent_ops.sql). Already-loaded lake:

```sql
-- tables
-- ddl/trino_iceberg/car_insurance_claims_fnol.sql
-- seed (skip if fnol_id 88 exists)
-- ddl/trino_iceberg/car_insurance_claims_seed_fnol_88.sql
```

Trino check after seed:

```sql
SELECT fnol_id, fnol_number, intake_purpose_code, triage_status_code,
       estimated_loss_amount, claim_id
FROM "iceberg-base"."car_insurance_claims".fnol
WHERE fnol_id = 88;
```

Expect `OPEN`, `RECORD_ONLY_NOTIFICATION`, 450, `claim_id` NULL.

---

## 1. Process FNOL 88 (STP)

```text
Please process FNOL 88.
```

Expect `ConvertFnolToIncidentOnly` / `FNOL Agent` / `close_fnol_incident_only`. Trino:

```sql
SELECT triage_status_code, claim_id
FROM "iceberg-base"."car_insurance_claims".fnol WHERE fnol_id = 88;
```

Expect `INCIDENT_ONLY` and still no claim row.

---

## 2. Reset 88 for another snapshot

```sql
UPDATE "iceberg-base"."car_insurance_claims".fnol
SET triage_status_code = 'OPEN', claim_id = NULL, run_id = NULL
WHERE fnol_id = 88;

DELETE FROM "iceberg-base"."agent_ops".agent_run_audit
WHERE pack_id = 'fnol' AND entry_id = '88';
```

If a convert created claim 80088, delete that claim (and its children) before a second convert, or leave it and expect F0 / idempotent convert. Restore `estimated_loss_amount = 450` for the STP snapshot.

---

## 3. Convert then PD (claim 80088)

Do **not** use claim **401**. Convert inserts `claim_id = 80000 + fnol_id` (**80088**), plus current `INSURED` (Marcus Vance, party 15) and `ADJUSTER` (Alice Ng, party 4). Then run the PD snapshots on **80088**. Leave 401 / 402 / 403 / 404 alone.

Use F5 (estimated 1500 vs collision deductible **1000**), not F2 injury — a `claim_injury` row would steal BI later. `get_fnol_spine` must show deductible **1000** (collision), not 500 (comprehensive). If you still see 500, MCP is pre-V14; restart after pull.

### 3a. Lake: over-deductible convert snapshot

```sql
-- children of a prior 80088 convert
DELETE FROM "iceberg-base"."agent_ops".agent_run_audit
WHERE (pack_id = 'fnol' AND entry_id IN ('88', '80088'))
   OR (pack_id = 'claims' AND entry_id = '80088');
DELETE FROM "iceberg-base"."agent_ops".entry_document
WHERE entry_id = '80088' AND pack_id IN ('fnol', 'claims');
DELETE FROM "iceberg-base"."agent_ops".outbound_message WHERE pack_id = 'claims' AND entry_id = '80088';
DELETE FROM "iceberg-base"."car_insurance_claims".police_report WHERE claim_id = 80088;
DELETE FROM "iceberg-base"."car_insurance_claims".fault_determination WHERE claim_id = 80088;
DELETE FROM "iceberg-base"."car_insurance_claims".claim_reserve WHERE claim_id = 80088;
DELETE FROM "iceberg-base"."car_insurance_claims".claim_party_role WHERE claim_id = 80088;
DELETE FROM "iceberg-base"."car_insurance_claims".claim WHERE claim_id = 80088;

UPDATE "iceberg-base"."car_insurance_claims".fnol
SET estimated_loss_amount = 1500,
    triage_status_code = 'OPEN',
    claim_id = NULL,
    run_id = NULL
WHERE fnol_id = 88;
```

### 3b. Convert the notice

```text
Please process FNOL 88.
```

Expect `ConvertFnolToClaim` / `FNOL Agent` / `convert_fnol_to_claim` / claim **80088**. Trino:

```sql
SELECT triage_status_code, claim_id, estimated_loss_amount
FROM "iceberg-base"."car_insurance_claims".fnol WHERE fnol_id = 88;
-- CONVERTED, 80088, 1500

SELECT claim_id, claim_status_code, policy_id, insurable_object_id
FROM "iceberg-base"."car_insurance_claims".claim WHERE claim_id = 80088;
-- OPEN, 1088, 288

SELECT party_id, role_type_code
FROM "iceberg-base"."car_insurance_claims".claim_party_role
WHERE claim_id = 80088 AND is_current_assignment = TRUE;
-- 15 INSURED, 4 ADJUSTER

SELECT pack_id, entry_id, next_step, event_type
FROM "iceberg-base"."agent_ops".agent_run_audit
WHERE pack_id = 'fnol' AND entry_id = '80088'
ORDER BY event_ts DESC
LIMIT 5;
-- convert receipt stays on pack_id fnol with entry_id 80088
```

### 3c. PD on 80088 (same probes as 401)

New user message (same Orchestrator chat is fine). Do not re-run FNOL F* probes.

```text
Please process claim 80088.
```

**A0** `CollectIncidentReportNumber` / R2.0 / collect SMS on `"iceberg-base"."agent_ops".outbound_message`. Then leave the SMS; chat again → **A0b** `WaitForIncidentNumber`. Insert intake, chat → **A1** `RequestPoliceReport` citing **SPD-26-88088**. Insert police, chat → **B** `DetermineFault`. Insert fault, chat → **C** `PdClaimsReview`. Pattern: [pd-path-demo.md](pd-path-demo.md) with `401` → `80088`, incident `SPD-25-11887` → `SPD-26-88088`, `run_id` `demo-80088-e2e`.

After A0:

```sql
SELECT message_id, purpose_code, channel_code, recipient_sha256, document_id, run_id
FROM "iceberg-base"."agent_ops".outbound_message
WHERE pack_id = 'claims' AND entry_id = '80088'
ORDER BY created_at DESC
LIMIT 1;
-- expect COLLECT_INCIDENT_REPORT_NUMBER, recipient_sha256, document_id

SELECT document_id, doc_type, content_uri, sha256
FROM "iceberg-base"."agent_ops".entry_document
WHERE pack_id = 'claims' AND entry_id = '80088' AND doc_type = 'sms'
ORDER BY created_at DESC
LIMIT 1;
```

The A0 process turn saves the SMS draft and does not open Canvas. To preview that draft:

```text
Show this in Canvas.
```

Intake (after A0b). Stub `police_report_id` **5380**; official-report details stay `NULL`:

```sql
INSERT INTO "iceberg-base"."car_insurance_claims".police_report
SELECT CAST(5380 AS BIGINT), CAST(388 AS BIGINT), CAST(80088 AS BIGINT),
       'SPD-26-88088', CAST(NULL AS VARCHAR), CAST(NULL AS BIGINT),
       CAST(NULL AS TIMESTAMP), CAST('2026-10-20' AS DATE),
       CAST(NULL AS BIGINT), CAST(NULL AS BOOLEAN), CAST(NULL AS VARCHAR),
       CURRENT_TIMESTAMP;
```

After A1, confirm the police-report letter:

```sql
SELECT document_id, doc_type, content_uri, sha256
FROM "iceberg-base"."agent_ops".entry_document
WHERE pack_id = 'claims' AND entry_id = '80088' AND doc_type = 'letter'
ORDER BY created_at DESC
LIMIT 1;
```

The A1 process turn saves the police-report letter and does not open Canvas. To preview that draft:

```text
Show this in Canvas.
```

Police (after A1). Delete stub **5380**, then insert official report **5388**. `loss_event_id` **388**, location **588**:

```sql
DELETE FROM "iceberg-base"."car_insurance_claims".police_report
WHERE police_report_id = 5380;

INSERT INTO "iceberg-base"."car_insurance_claims".police_report
SELECT CAST(5388 AS BIGINT), CAST(388 AS BIGINT), CAST(80088 AS BIGINT),
       'SPD-26-88088', 'Springfield Police Department', CAST(12 AS BIGINT),
       TIMESTAMP '2026-10-20 18:40:00.000000', CAST('2026-10-20' AS DATE),
       CAST(588 AS BIGINT), FALSE,
       'Garage-frame scrape; no other vehicle; incident number taken.',
       TIMESTAMP '2026-10-21 08:00:00.000000';
```

Fault (after B). Insured operator **588** / party **15**:

```sql
INSERT INTO "iceberg-base"."car_insurance_claims".fault_determination
SELECT CAST(5488 AS BIGINT), CAST(80088 AS BIGINT), CAST(388 AS BIGINT),
       CAST(588 AS BIGINT), CAST(15 AS BIGINT),
       CAST(100.00 AS DECIMAL(5,2)), CAST(0.00 AS DECIMAL(5,2)),
       'POLICE', 'FINAL',
       TIMESTAMP '2026-10-21 10:00:00.000000',
       'Insured solely at fault; single-vehicle garage scrape.',
       TIMESTAMP '2026-10-21 10:00:00.000000';
```

Converted `subrogation_indicator` is false, so C is `PdClaimsReview`, not subrogation. If you get `AssignAdjuster`, the ADJUSTER role is missing (pre-V14 convert); insert party 4 on 80088 and chat again.
