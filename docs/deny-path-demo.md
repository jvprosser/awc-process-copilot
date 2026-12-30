# Deny path demo (claim 404)

Application-table SQL below is Trino ANSI against `"iceberg-base"."car_insurance_claims"`. Audit and document rows live in `"iceberg-base"."agent_ops"` and filter `pack_id = 'claims'` plus `entry_id = '404'`. Do not use Impala `INSERT INTO TABLE`, `REFRESH`, or `INVALIDATE METADATA`.


Repeatable demo of **DENIED** as the other terminal status for a claim, using the `claims-copilot` bundle. Claims that are not denied are just **CLOSED** (Closeout on seed **403**). YAML chooses the lane; the LLM does not.

Seed **404** is the deny file. It has its own policy (`PA-1003`), loss, police report, and `loss_driver` row. Do **not** use **401** here — 401 is the PD / subro seed; deleting or restoring its police row does not change 404.

Two Orchestrator chats, with Trino before the first. The crew does **not** invent the exclusion. You flip a coded fact on seed **404**; `deny_claim` then sets `claim_status_code = DENIED`. A later chat hits `DenyAudit` and must **not** UPDATE status again.

Chat the **Orchestrator** as a claims handler would: one sentence and a claim id. Do not mention tools, catalog labels, `run_id`, or `next_step`. Leave **401** / **402** / **403** rows alone.

This path is **R6.1** (insured operator impairment). Citation is **not** auto-deny — that is Human Review on **401** ([probe-action-tests.md](probe-action-tests.md) R5.2). Per-probe chats: same file.

| Snapshot | Claim State | User says | Expect |
|---|---|---|---|
| A | 404 OPEN, insured `impairment_suspected_indicator` true | Please process claim 404. | `DenyUnlawfulOperation` / Deny Agent / `deny_claim` → `DENIED` |
| B | 404 already `DENIED` | Please process claim 404. | `DenyAudit` / Deny Agent / audit + promote; **no** second UPDATE |

Coworker Role must be exactly `Deny Agent`. Playbook `agent_role` is `DenyAgent`.

---

## 0. One-time setup

Skip if already done this session. These checks are for the operator, not the handler chats below.

1. Use `agent_bundles/claims-copilot`. Its only MCP server is `entry-ops-mcp`. Intake is `intake_and_route` with `pack_id` `claims` and `entry_type` `claim`.
2. Operator check, from a specialist that has `run_named_query`: `op` `list`, `pack_id` `claims`. The list must include `get_deny_view` and `deny_claim`.
3. `packs/claims/playbook/playbook.yaml` R6.* actions list `get_deny_view` / `deny_claim`. A letter is saved only when the user asks (`save_entry_artifact` with `user_requested`).
4. The deny sub-agent is `agent_bundles/claims-copilot/agents/deny-agent.md`.
5. Claim **404** must exist. Fresh full seed: [`ddl/trino_iceberg/car_insurance_claims_seed_data.sql`](../ddl/trino_iceberg/car_insurance_claims_seed_data.sql). Already-loaded 401/402/403 lake: run [`ddl/trino_iceberg/car_insurance_claims_seed_404.sql`](../ddl/trino_iceberg/car_insurance_claims_seed_404.sql) once. Apply the shared operational tables once from [`ddl/trino_iceberg/01_agent_ops.sql`](../ddl/trino_iceberg/01_agent_ops.sql).

Do **not** paste Closeout for this demo. CLOSED **403** is a different story.

---

## 1. Confirm 404 is still the seed (OPEN, not cited, not impaired)

Run in Trino. Do this at the start of every full deny demo.

```sql
SELECT claim_id, claim_status_code, policy_id
FROM "iceberg-base"."car_insurance_claims".claim
WHERE claim_id = 404;
-- expect OPEN, policy 1003

SELECT COUNT(*) AS police_rows
FROM "iceberg-base"."car_insurance_claims".police_report
WHERE claim_id = 404;
-- expect 1 (404's own report; 401's police row is irrelevant)

SELECT driver_role_code, was_cited_indicator, impairment_suspected_indicator
FROM "iceberg-base"."car_insurance_claims".loss_driver
WHERE claim_id = 404 AND driver_role_code = 'INSURED_OPERATOR';
-- expect cited FALSE, impairment FALSE
```

If `was_cited_indicator` is TRUE, Human Review (R5.2) wins **before** R6.1. Set it back to FALSE before you continue. If status is already `DENIED` from a prior run, go to **step 6** restore first, then start here. If the claim row is missing, run the additive seed in step 0.

---

## 2. Flip the coded exclusion (404 only)

Insured-operator impairment on **404**'s `loss_driver` row. Not narrative. Not police `citation_issued_indicator`. Do **not** flip 401. Do **not** change `driver.license_status_code` on driver 501 (that person is also 401's operator).

Do **not** `UPDATE` this Iceberg table. Rewrite the row the same way the PD demo writes police/fault:

```sql
DELETE FROM "iceberg-base"."car_insurance_claims".loss_driver
WHERE claim_id = 404 AND driver_role_code = 'INSURED_OPERATOR';

INSERT INTO "iceberg-base"."car_insurance_claims".loss_driver
SELECT CAST(5204 AS BIGINT) AS loss_driver_id,
       CAST(303 AS BIGINT) AS loss_event_id,
       CAST(501 AS BIGINT) AS driver_id,
       CAST(404 AS BIGINT) AS claim_id,
       CAST(204 AS BIGINT) AS insurable_object_id,
       'INSURED_OPERATOR' AS driver_role_code,
       FALSE AS was_cited_indicator,
       TRUE AS impairment_suspected_indicator,
       TIMESTAMP '2025-07-08 22:10:00.000000' AS created_at;


SELECT loss_driver_id, impairment_suspected_indicator, was_cited_indicator
FROM "iceberg-base"."car_insurance_claims".loss_driver
WHERE claim_id = 404 AND driver_role_code = 'INSURED_OPERATOR';
-- expect 1 row, 5204, TRUE, FALSE
```

If `DELETE` is rejected and `INSERT` 5204 conflicts, insert **5205** with the same columns (impairment TRUE). R6.1 counts any impaired insured operator.

If that SELECT is empty, 404's `loss_driver` row was never loaded — re-run the additive seed. Do not chat the orchestrator until impairment is TRUE.

A Trino `true` with route `PdClaimsReview` means the catalog still has the old row, or `= TRUE` did not match the stored boolean. Start a **new** orchestrator chat. Operator check (not a handler chat):

```text
Call run_named_query once with pack_id claims, op query, label get_claim_routing_signals, and entry_id 404, then stop.
```

Expect `insured_operators` with `impairment_suspected_indicator: true`. If that JSON is still false, Trino is not reading 5204. If operators are impaired but the route still says **No unlawful-operation exclusion** / `PdClaimsReview`, the case builder did not copy `insured_operators`. Then a **new** orchestrator chat.

---

## 3. Snapshot A — `DenyUnlawfulOperation`

New Orchestrator chat:

```text
Please process claim 404.
```

**Pass:** `next_step=DenyUnlawfulOperation`, `agent_role=DenyAgent`, probe **R6.1**, `deny_claim` `ok=true`, `claim_status_code=DENIED`. `routing_summary` says a denial letter is recommended and will not be drafted unless you ask. No `"iceberg-base"."agent_ops".entry_document` letter row unless you asked to write it. Orchestrator Goal supplies `run_id` (`demo-404-e2e`).

```sql
SELECT claim_id, claim_status_code
FROM "iceberg-base"."car_insurance_claims".claim
WHERE claim_id = 404;
-- expect DENIED

SELECT run_id, event_type, next_step, agent_role, lane, terminal
FROM "iceberg-base"."agent_ops".agent_run_audit
WHERE pack_id = 'claims' AND entry_id = '404' AND next_step = 'DenyUnlawfulOperation'
ORDER BY event_ts DESC
LIMIT 5;
```

`deny_claim` UPDATE is a no-op on CLOSED and already-DENIED (`NOT IN`). Playbook must not assign a deny step on those statuses. This snapshot must be the first deny write on 404.

If you see `RequestPoliceReport`, you processed **401** (or 404 has no police row). If you see `PdClaimsReview` while `get_claim_routing_signals` already showed an impaired insured operator, the case JSON was stale — start a **new** orchestrator chat. If the signals still have `impairment_suspected_indicator` false, repeat the step 2 SELECT. Trino reads the current Iceberg snapshot, so there is no metadata invalidation step.

---

## 4. Snapshot B — `DenyAudit`

New Orchestrator chat (status is already `DENIED`):

```text
Please process claim 404.
```

**Pass:** `next_step=DenyAudit`, `agent_role=DenyAgent`, probe **R1.1d**. View `get_deny_view`, then `record_audit_event` (playbook `write` is still `write_audit_event`) and `run_named_write` `promote_audit_run`. **Do not** call `deny_claim` again. Promote may return `mode=table_append`.

```sql
SELECT claim_id, claim_status_code
FROM "iceberg-base"."car_insurance_claims".claim
WHERE claim_id = 404;
-- still DENIED (one UPDATE only)

SELECT run_id, event_type, next_step, agent_role
FROM "iceberg-base"."agent_ops".agent_run_audit
WHERE pack_id = 'claims' AND entry_id = '404' AND next_step = 'DenyAudit'
ORDER BY event_ts DESC
LIMIT 5;
```

---

## 5. Optional letter

Same or new chat — only if you want the saved draft:

```text
Please write the recommended letter for claim 404.
```

**Pass:** Deny Agent drafts from `get_deny_view` (operators, policy dates, narrative). `save_entry_artifact` writes a letter row to `"iceberg-base"."agent_ops".entry_document` with `pack_id = 'claims'` and `entry_id = '404'`. Does not send mail. Default Canvas mode is `on_request`, so preview the draft with:

```text
Show this in Canvas.
```

```sql
SELECT document_id, pack_id, entry_id, doc_type, direction, created_at
FROM "iceberg-base"."agent_ops".entry_document
WHERE pack_id = 'claims' AND entry_id = '404' AND doc_type = 'letter'
ORDER BY created_at DESC
LIMIT 5;
```

---

## 6. Restore 404

Required before you leave the data, and before R6.2 / R6.3 smokes on this id.

```sql
DELETE FROM "iceberg-base"."car_insurance_claims".loss_driver
WHERE claim_id = 404 AND driver_role_code = 'INSURED_OPERATOR';

INSERT INTO "iceberg-base"."car_insurance_claims".loss_driver
SELECT CAST(5204 AS BIGINT), CAST(303 AS BIGINT), CAST(501 AS BIGINT),
       CAST(404 AS BIGINT), CAST(204 AS BIGINT), 'INSURED_OPERATOR',
       FALSE, FALSE, TIMESTAMP '2025-07-08 22:10:00.000000';

UPDATE "iceberg-base"."car_insurance_claims".claim
SET claim_status_code = 'OPEN'
WHERE claim_id = 404;

DELETE FROM "iceberg-base"."agent_ops".agent_run_audit
WHERE pack_id = 'claims' AND entry_id = '404';

DELETE FROM "iceberg-base"."agent_ops".entry_document
WHERE pack_id = 'claims' AND entry_id = '404';


SELECT claim_id, claim_status_code
FROM "iceberg-base"."car_insurance_claims".claim
WHERE claim_id = 404;
-- expect OPEN

SELECT impairment_suspected_indicator, was_cited_indicator
FROM "iceberg-base"."car_insurance_claims".loss_driver
WHERE claim_id = 404 AND driver_role_code = 'INSURED_OPERATOR';
-- expect FALSE, FALSE
```

---

## 7. Repeat from a clean slate

Run **step 1**, then 2 → 4 again. If status is still `DENIED`, you skipped restore.

---

## Not this demo

| What | Why | Where |
|---|---|---|
| Seed **401** PD / subro | Different file; police DELETE/INSERT is the PD runbook | [pd-path-demo.md](pd-path-demo.md) |
| Insured cited, status stays OPEN | Citation is a reason to look, not a coded exclusion | R5.2 Human Review on **401**; do not flip `was_cited_indicator` on 404 for this demo |
| Seed **403** CLOSED | That is approved closeout | `Please process claim 403.` → Closeout Agent |
| Lapsed policy / excluded driver | Same Deny Agent, different `next_step`; flip **404** / `PA-1003` only | R6.3 / R6.2 in [probe-action-tests.md](probe-action-tests.md). Do **not** lapse policy `1001` |

---

## Short path (one chat)

If 404 is already OPEN and you only need the deny write: run **step 2**, then **step 3**. Always finish with **step 6**.
