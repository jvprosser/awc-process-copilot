# PURSUE precedent demo (claims 411, 412, 413)

Three new collision claims, each built so `intake_and_route` stops on **R4.1a** `RequestSubroDecision`. All three read the same Team Precedent file, `packs/claims/precedents/subro_waiver_approved.md`. That file is not a Trino table. On the R4.1a route, `intake_and_route` attaches that markdown as `checkpoint_precedent`. `get_checkpoint_precedent` remains registered as a read-only tool and returns the same file. The `pursue-1` / `PURSUE` bullet is the shared precedent.

Lake SQL is Trino ANSI against `"iceberg-base"."car_insurance_claims"`. Do not use Impala `INSERT INTO TABLE`, `REFRESH`, or `INVALIDATE METADATA`.

Leave claims **401**, **402**, **403**, and **404** alone. Claim 401 on the full seed has case **8801**, recovery **8901**, and a net recoverable of `$4,080`, so it opens a case instead of asking PURSUE or WAIVE.

Chat the **Orchestrator** as a claims handler. One sentence and a claim id. Do not mention tools, `run_id`, or `next_step`.

| Claim | Number | Net recoverable | User says | Expect |
|---|---|---|---|---|
| 411 | CLM-2025-000411 | $720.00 | Process claim 411. | `RequestSubroDecision` / Subrogation Agent. Same PURSUE precedent. |
| 412 | CLM-2025-000412 | $720.00 | Process claim 412. | Same route and the same precedent text. |
| 413 | CLM-2025-000413 | $720.00 | Process claim 413. | Same route and the same precedent text. |

Net recoverable is `(paid LOSS + coverage deductible) × adverse fault percent / 100`. Each claim pays `$400` LOSS against coverage **3001** (deductible `$500`) at `80%` adverse fault: `($400 + $500) × 0.80 = $720.00`, under the `$1,000` line. No subrogation case, no checkpoint row, police and final fault on file, adjuster assigned, collision coverage only.

Reply `WAIVE` on any of them. Under `$1,000`, a waive with no reason goes to **R4.1b** `WaiveSubrogation`. A `PURSUE` with no reason goes to `RequestSubroPursueReason`. The precedent text does not change that route.

---

## 0. Precedent the agent reads

`packs/claims/precedents/subro_waiver_approved.md` already contains:

- **pursue-1** `PURSUE` (3 citations, adjuster, 2026-12-17T18:00:00Z to 2026-12-17T18:10:00Z): repeat adverse carrier

On `RequestSubroDecision`, `intake_and_route` attaches `checkpoint_precedent` directly on the R4.1a route payload. The Orchestrator starts the checkpoint block with the exact heading `**Team Precedent (informational only)**` immediately above that verbatim bullet. `get_checkpoint_precedent(pack_id="claims", checkpoint_key="subro_waiver_approved")` remains registered as a read-only tool and returns the same markdown for 411, 412, and 413.

---

## 1. Repeatable reset

Run this before every demo. It removes only 411–413.

```sql
DELETE FROM "iceberg-base"."agent_ops".entry_checkpoint_response
WHERE pack_id = 'claims' AND entry_id IN ('411', '412', '413');

DELETE FROM "iceberg-base"."car_insurance_claims".claim_payment
WHERE claim_id IN (411, 412, 413);

DELETE FROM "iceberg-base"."car_insurance_claims".fault_determination
WHERE claim_id IN (411, 412, 413);

DELETE FROM "iceberg-base"."car_insurance_claims".police_report
WHERE claim_id IN (411, 412, 413);

DELETE FROM "iceberg-base"."car_insurance_claims".loss_driver
WHERE claim_id IN (411, 412, 413);

DELETE FROM "iceberg-base"."car_insurance_claims".claim_lifecycle
WHERE claim_id IN (411, 412, 413);

DELETE FROM "iceberg-base"."car_insurance_claims".claim_party_role
WHERE claim_id IN (411, 412, 413);

DELETE FROM "iceberg-base"."car_insurance_claims".claim
WHERE claim_id IN (411, 412, 413);

DELETE FROM "iceberg-base"."car_insurance_claims".loss_event
WHERE loss_event_id IN (311, 312, 313);
```

Checkpoint storage, if the table is not already present (`ddl/trino_iceberg/01_agent_ops.sql`):

```sql
CREATE TABLE IF NOT EXISTS "iceberg-base"."agent_ops".entry_checkpoint_response (
  checkpoint_id   VARCHAR,
  pack_id         VARCHAR,
  entry_id        VARCHAR,
  checkpoint_key  VARCHAR,
  response_value  VARCHAR,
  response_notes  VARCHAR,
  reason_code     VARCHAR,
  responded_by    VARCHAR,
  run_id          VARCHAR,
  created_at      TIMESTAMP(6)
)
WITH (format = 'PARQUET', format_version = 2, partitioning = ARRAY['pack_id', 'day(created_at)']);
```

---

## 2. Insert the three claims

Reuses policy **1001** (`PA-1001`, in force `2025-01-01` through `2026-01-01`), vehicle **201**, collision coverage **3001** (deductible `$500`), insured party **1**, adjuster party **4**, adverse party **3**, insured driver **501** (not cited), adverse driver **503**, location **501**, and agency party **12**. No offer, injury, litigation, subrogation case, or recovery.

Loss dates sit inside that term. **R6.3** `DenyLapsedPolicy` matches when `loss_date` is after `expiration_date`, and it wins before **R4.1a**. A February 2026 loss on this policy routes to the Deny Agent. Re-run the section 1 reset, then this insert. If Deny Agent already set claim 413 to `DENIED`, the reset replaces that row.

```sql
INSERT INTO "iceberg-base"."car_insurance_claims".loss_event
SELECT * FROM (
  SELECT CAST(311 AS BIGINT) AS loss_event_id, TIMESTAMP '2025-03-04 14:10:00.000000' AS loss_datetime, CAST('2025-03-04' AS DATE) AS loss_date, 'COLLISION' AS loss_cause_code, CAST(501 AS BIGINT) AS location_id, '62701' AS loss_location_postal_code, 'IL' AS loss_location_country_subdivision_code, 'Rear-end collision, claim 411.' AS loss_description, TIMESTAMP '2025-03-04 15:00:00.000000' AS created_at
  UNION ALL SELECT 312, TIMESTAMP '2025-04-08 11:20:00.000000', CAST('2025-04-08' AS DATE), 'COLLISION', 501, '62701', 'IL', 'Rear-end collision, claim 412.', TIMESTAMP '2025-04-08 12:00:00.000000'
  UNION ALL SELECT 313, TIMESTAMP '2025-05-12 16:40:00.000000', CAST('2025-05-12' AS DATE), 'COLLISION', 501, '62701', 'IL', 'Rear-end collision, claim 413.', TIMESTAMP '2025-05-12 17:00:00.000000'
) s;

INSERT INTO "iceberg-base"."car_insurance_claims".claim
SELECT * FROM (
  SELECT CAST(411 AS BIGINT) AS claim_id, 'CLM-2025-000411' AS claim_number, CAST(311 AS BIGINT) AS loss_event_id, CAST(1001 AS BIGINT) AS policy_id, CAST(201 AS BIGINT) AS insurable_object_id, CAST(3001 AS BIGINT) AS policy_coverage_id, TIMESTAMP '2025-03-04 15:00:00.000000' AS fnol_report_datetime, 'OPEN' AS claim_status_code, FALSE AS fraudulent_claim_indicator, FALSE AS litigation_indicator, TRUE AS subrogation_indicator, FALSE AS total_loss_indicator, TIMESTAMP '2025-03-04 15:00:00.000000' AS created_at
  UNION ALL SELECT 412, 'CLM-2025-000412', 312, 1001, 201, 3001, TIMESTAMP '2025-04-08 12:00:00.000000', 'OPEN', FALSE, FALSE, TRUE, FALSE, TIMESTAMP '2025-04-08 12:00:00.000000'
  UNION ALL SELECT 413, 'CLM-2025-000413', 313, 1001, 201, 3001, TIMESTAMP '2025-05-12 17:00:00.000000', 'OPEN', FALSE, FALSE, TRUE, FALSE, TIMESTAMP '2025-05-12 17:00:00.000000'
) s;

INSERT INTO "iceberg-base"."car_insurance_claims".claim_party_role
SELECT * FROM (
  SELECT CAST(6411 AS BIGINT) AS claim_party_role_id, CAST(411 AS BIGINT) AS claim_id, CAST(1 AS BIGINT) AS party_id, 'INSURED' AS role_type_code, TIMESTAMP '2025-03-04 15:00:00.000000' AS assigned_at, CAST(NULL AS TIMESTAMP) AS unassigned_at, TRUE AS is_current_assignment, TIMESTAMP '2025-03-04 15:00:00.000000' AS created_at
  UNION ALL SELECT 6412, 411, 4, 'ADJUSTER', TIMESTAMP '2025-03-04 15:10:00.000000', NULL, TRUE, TIMESTAMP '2025-03-04 15:10:00.000000'
  UNION ALL SELECT 6413, 411, 3, 'ADVERSE_PARTY', TIMESTAMP '2025-03-04 16:00:00.000000', NULL, TRUE, TIMESTAMP '2025-03-04 16:00:00.000000'
  UNION ALL SELECT 6414, 412, 1, 'INSURED', TIMESTAMP '2025-04-08 12:00:00.000000', NULL, TRUE, TIMESTAMP '2025-04-08 12:00:00.000000'
  UNION ALL SELECT 6415, 412, 4, 'ADJUSTER', TIMESTAMP '2025-04-08 12:10:00.000000', NULL, TRUE, TIMESTAMP '2025-04-08 12:10:00.000000'
  UNION ALL SELECT 6416, 412, 3, 'ADVERSE_PARTY', TIMESTAMP '2025-04-08 13:00:00.000000', NULL, TRUE, TIMESTAMP '2025-04-08 13:00:00.000000'
  UNION ALL SELECT 6417, 413, 1, 'INSURED', TIMESTAMP '2025-05-12 17:00:00.000000', NULL, TRUE, TIMESTAMP '2025-05-12 17:00:00.000000'
  UNION ALL SELECT 6418, 413, 4, 'ADJUSTER', TIMESTAMP '2025-05-12 17:10:00.000000', NULL, TRUE, TIMESTAMP '2025-05-12 17:10:00.000000'
  UNION ALL SELECT 6419, 413, 3, 'ADVERSE_PARTY', TIMESTAMP '2025-05-12 18:00:00.000000', NULL, TRUE, TIMESTAMP '2025-05-12 18:00:00.000000'
) s;

INSERT INTO "iceberg-base"."car_insurance_claims".claim_lifecycle
SELECT * FROM (
  SELECT CAST(7411 AS BIGINT) AS claim_lifecycle_id, CAST(411 AS BIGINT) AS claim_id, TIMESTAMP '2025-03-04 15:00:00.000000' AS intake_datetime, TIMESTAMP '2025-03-04 16:00:00.000000' AS triage_datetime, CAST(NULL AS TIMESTAMP) AS inspection_datetime, CAST(NULL AS TIMESTAMP) AS settlement_offer_datetime, CAST(NULL AS TIMESTAMP) AS closed_datetime, CAST(4 AS BIGINT) AS current_adjuster_party_id, TIMESTAMP '2025-03-04 16:00:00.000000' AS last_updated_at
  UNION ALL SELECT 7412, 412, TIMESTAMP '2025-04-08 12:00:00.000000', TIMESTAMP '2025-04-08 13:00:00.000000', NULL, NULL, NULL, 4, TIMESTAMP '2025-04-08 13:00:00.000000'
  UNION ALL SELECT 7413, 413, TIMESTAMP '2025-05-12 17:00:00.000000', TIMESTAMP '2025-05-12 18:00:00.000000', NULL, NULL, NULL, 4, TIMESTAMP '2025-05-12 18:00:00.000000'
) s;

INSERT INTO "iceberg-base"."car_insurance_claims".loss_driver
SELECT * FROM (
  SELECT CAST(5211 AS BIGINT) AS loss_driver_id, CAST(311 AS BIGINT) AS loss_event_id, CAST(501 AS BIGINT) AS driver_id, CAST(411 AS BIGINT) AS claim_id, CAST(201 AS BIGINT) AS insurable_object_id, 'INSURED_OPERATOR' AS driver_role_code, FALSE AS was_cited_indicator, FALSE AS impairment_suspected_indicator, TIMESTAMP '2025-03-04 15:05:00.000000' AS created_at
  UNION ALL SELECT 5212, 311, 503, 411, 203, 'ADVERSE_OPERATOR', TRUE, FALSE, TIMESTAMP '2025-03-04 16:00:00.000000'
  UNION ALL SELECT 5213, 312, 501, 412, 201, 'INSURED_OPERATOR', FALSE, FALSE, TIMESTAMP '2025-04-08 12:05:00.000000'
  UNION ALL SELECT 5214, 312, 503, 412, 203, 'ADVERSE_OPERATOR', TRUE, FALSE, TIMESTAMP '2025-04-08 13:00:00.000000'
  UNION ALL SELECT 5215, 313, 501, 413, 201, 'INSURED_OPERATOR', FALSE, FALSE, TIMESTAMP '2025-05-12 17:05:00.000000'
  UNION ALL SELECT 5216, 313, 503, 413, 203, 'ADVERSE_OPERATOR', TRUE, FALSE, TIMESTAMP '2025-05-12 18:00:00.000000'
) s;

INSERT INTO "iceberg-base"."car_insurance_claims".police_report
SELECT * FROM (
  SELECT CAST(5311 AS BIGINT) AS police_report_id, CAST(311 AS BIGINT) AS loss_event_id, CAST(411 AS BIGINT) AS claim_id, 'SPD-25-00411' AS report_number, 'Springfield Police Department' AS agency_name, CAST(12 AS BIGINT) AS agency_party_id, TIMESTAMP '2025-03-04 14:20:00.000000' AS report_datetime, CAST('2025-03-04' AS DATE) AS report_date, CAST(501 AS BIGINT) AS location_id, TRUE AS citation_issued_indicator, 'Adverse driver cited for failure to reduce speed.' AS narrative_summary, TIMESTAMP '2025-03-04 18:00:00.000000' AS created_at
  UNION ALL SELECT 5312, 312, 412, 'SPD-25-00412', 'Springfield Police Department', 12, TIMESTAMP '2025-04-08 11:30:00.000000', CAST('2025-04-08' AS DATE), 501, TRUE, 'Adverse driver cited for failure to reduce speed.', TIMESTAMP '2025-04-08 15:00:00.000000'
  UNION ALL SELECT 5313, 313, 413, 'SPD-25-00413', 'Springfield Police Department', 12, TIMESTAMP '2025-05-12 16:50:00.000000', CAST('2025-05-12' AS DATE), 501, TRUE, 'Adverse driver cited for failure to reduce speed.', TIMESTAMP '2025-05-12 19:00:00.000000'
) s;

INSERT INTO "iceberg-base"."car_insurance_claims".fault_determination
SELECT * FROM (
  SELECT CAST(5411 AS BIGINT) AS fault_determination_id, CAST(411 AS BIGINT) AS claim_id, CAST(311 AS BIGINT) AS loss_event_id, CAST(503 AS BIGINT) AS at_fault_driver_id, CAST(3 AS BIGINT) AS at_fault_party_id, CAST(20.00 AS DECIMAL(5,2)) AS insured_fault_percent, CAST(80.00 AS DECIMAL(5,2)) AS adverse_fault_percent, 'POLICE' AS fault_basis_code, 'FINAL' AS determination_status_code, TIMESTAMP '2025-03-05 10:00:00.000000' AS determination_datetime, 'Adverse primarily at fault.' AS notes, TIMESTAMP '2025-03-05 10:00:00.000000' AS created_at
  UNION ALL SELECT 5412, 412, 312, 503, 3, CAST(20.00 AS DECIMAL(5,2)), CAST(80.00 AS DECIMAL(5,2)), 'POLICE', 'FINAL', TIMESTAMP '2025-04-09 10:00:00.000000', 'Adverse primarily at fault.', TIMESTAMP '2025-04-09 10:00:00.000000'
  UNION ALL SELECT 5413, 413, 313, 503, 3, CAST(20.00 AS DECIMAL(5,2)), CAST(80.00 AS DECIMAL(5,2)), 'POLICE', 'FINAL', TIMESTAMP '2025-05-13 10:00:00.000000', 'Adverse primarily at fault.', TIMESTAMP '2025-05-13 10:00:00.000000'
) s;

INSERT INTO "iceberg-base"."car_insurance_claims".claim_payment
SELECT * FROM (
  SELECT CAST(9211 AS BIGINT) AS claim_payment_id, CAST(411 AS BIGINT) AS claim_id, TIMESTAMP '2025-03-20 11:00:00.000000' AS payment_datetime, CAST('2025-03-20' AS DATE) AS payment_date, 'LOSS' AS payment_category_code, CAST(400.00 AS DECIMAL(18,2)) AS payment_amount, CAST(500.00 AS DECIMAL(18,2)) AS deductible_applied_amount, 'USD' AS currency_code, CAST(7 AS BIGINT) AS payee_party_id, 'BODY_SHOP' AS payee_type_code, 'CLEARED' AS payment_status_code, CAST(3001 AS BIGINT) AS policy_coverage_id, TIMESTAMP '2025-03-20 11:00:00.000000' AS created_at
  UNION ALL SELECT 9212, 412, TIMESTAMP '2025-04-24 11:00:00.000000', CAST('2025-04-24' AS DATE), 'LOSS', CAST(400.00 AS DECIMAL(18,2)), CAST(500.00 AS DECIMAL(18,2)), 'USD', 7, 'BODY_SHOP', 'CLEARED', 3001, TIMESTAMP '2025-04-24 11:00:00.000000'
  UNION ALL SELECT 9213, 413, TIMESTAMP '2025-05-28 11:00:00.000000', CAST('2025-05-28' AS DATE), 'LOSS', CAST(400.00 AS DECIMAL(18,2)), CAST(500.00 AS DECIMAL(18,2)), 'USD', 7, 'BODY_SHOP', 'CLEARED', 3001, TIMESTAMP '2025-05-28 11:00:00.000000'
) s;
```

Check that each net is under `$1,000` and no case or checkpoint exists:

```sql
SELECT claim_id, payment_amount
FROM "iceberg-base"."car_insurance_claims".claim_payment
WHERE claim_id IN (411, 412, 413)
  AND payment_category_code = 'LOSS';

SELECT (CAST(400.00 AS DECIMAL(18,2)) + CAST(500.00 AS DECIMAL(18,2))) * 0.80
  AS net_recoverable_amount;

SELECT c.claim_id, c.claim_status_code, le.loss_date, p.expiration_date
FROM "iceberg-base"."car_insurance_claims".claim c
JOIN "iceberg-base"."car_insurance_claims".loss_event le
  ON le.loss_event_id = c.loss_event_id
JOIN "iceberg-base"."car_insurance_claims".insurance_policy p
  ON p.policy_id = c.policy_id
WHERE c.claim_id IN (411, 412, 413);
```

Each row should be `OPEN` with `loss_date` on or before `2026-01-01`.

---

## 3. Handler chat

Use a new orchestrator turn for each claim.

1. `Process claim 411.`
2. `Process claim 412.`
3. `Process claim 413.`

Each turn expects `RequestSubroDecision`, coworker **Subrogation Agent**, checkpoint `subro_waiver_approved`, allowed values `PURSUE` and `WAIVE`, and net recoverable `$720.00`. `intake_and_route` attaches `checkpoint_precedent` on that route. The checkpoint block must start with the exact heading `**Team Precedent (informational only)**` and the verbatim line `- **pursue-1** `PURSUE` (3 citations, adjuster, 2026-12-17T18:00:00Z to 2026-12-17T18:10:00Z): repeat adverse carrier` on all three. The specialist does not call `record_audit_event` on this step.

To accept the precedent and waive, reply on that claim:

`WAIVE`

Expect `WaiveSubrogation`. A reason is not required under `$1,000`. To show the reason gate instead, reply `PURSUE` with no explanation. Expect `RequestSubroPursueReason`, then send the reason in the next turn.

---

## 4. Live Precedent Memory

Live mode reads Trino first. `PRECEDENT_SOURCE` defaults to `trino` when `TRINO_STUB_MODE` is off. Until three distinct claims share a structured `reason_code`, or a lead marks a `checkpoint_precedent` row `APPROVED`, `REJECTED`, or `GRADUATED`, `PRECEDENT_FILE_FALLBACK=1` still serves the bundled file. Claim **411** then shows the same `pursue-1` / `repeat adverse carrier` bullet as the file demo. Stub claim **401** keeps that file path because stub mode never opens Trino.

Apply the shared operational tables once from `ddl/trino_iceberg/01_agent_ops.sql`. `reason_code` is already on `"iceberg-base"."agent_ops".entry_checkpoint_response`, and `checkpoint_precedent` lives in the same schema.

After the three demo claims exist and their checkpoints are cleared, backfill a structured pursue code:

```sql
UPDATE "iceberg-base"."agent_ops".entry_checkpoint_response
SET reason_code = 'REPEAT_ADVERSE_CARRIER'
WHERE pack_id = 'claims'
  AND entry_id IN ('411', '412', '413')
  AND checkpoint_key = 'subro_waiver_approved';
```

If those claims have no checkpoint rows yet, record `PURSUE` with `reason_code` `REPEAT_ADVERSE_CARRIER` on each, then clear only the rows that would change the next route if you still need `RequestSubroDecision` on 411. Three distinct `entry_id`s with that code are enough for the live reader.

Compile and review from Trino only. The procedure is [compile-precedents.md](compile-precedents.md). Preview, then write candidates:

```bash
python3 scripts/compile_precedents.py --from-trino --pack-id claims --dry-run
python3 scripts/compile_precedents.py --from-trino --pack-id claims --write-candidates
```

Do not pass `--input-file`. Runtime agents never write `checkpoint_precedent`.

A lead publishes or retires a bullet with SQL, not a bundle rebuild:

```sql
UPDATE "iceberg-base"."agent_ops".checkpoint_precedent
SET status = 'APPROVED',
    summary_text = 'Repeat adverse carrier (batch recovery potential)',
    reviewed_by = 'lead',
    reviewed_at = CURRENT_TIMESTAMP,
    updated_at = CURRENT_TIMESTAMP
WHERE pack_id = 'claims'
  AND checkpoint_key = 'subro_waiver_approved'
  AND reason_code = 'REPEAT_ADVERSE_CARRIER';
```

Set `REJECTED` to hide a live count. Set `GRADUATED` only after a `playbook.yaml` CEL rule for that pattern has landed. `GRADUATED` retires the advisory bullet. It does not change routing.

After three distinct claims hold `REPEAT_ADVERSE_CARRIER`, `Process claim 411.` on a cleared 411 shows the live label `Repeat adverse carrier (batch recovery potential)`. The bundled fallback bullet stays `repeat adverse carrier`. An `APPROVED` `summary_text` edit is visible on the next chat after `PRECEDENT_CACHE_TTL_SECONDS` (default 60) with no bundle rebuild.
