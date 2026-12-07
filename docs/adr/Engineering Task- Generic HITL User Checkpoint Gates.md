---

# Engineering Task (Final): Conditional HITL Checkpoint Gates with Adjuster Decision Context

## Scope

Implement conditional Human-in-the-Loop (HITL) checkpoint gates—including deterministic decision-support data presented to the adjuster—for **`claims`**, **`fnol`**, and **`underwriting`** (`claims-ops-agent` and `underwriting-ops-agent`). **Ignore retirement packs (`retirement_distributions`, `retirement_rollovers`, `finserv-ops-agent`) in this pass.**

---

## Workstream 1: Trino Iceberg DDL (`ddl/trino_iceberg/`)

Add `entry_checkpoint_response` to the two active schemas (`"iceberg-base"."car_insurance_claims"` — shared by `claims` and `fnol` — and `"iceberg-base"."underwriting"`):

```sql
CREATE TABLE IF NOT EXISTS "iceberg-base"."<schema>".entry_checkpoint_response (
  checkpoint_id   VARCHAR,
  entry_id        VARCHAR,
  checkpoint_key  VARCHAR,
  response_value  VARCHAR,
  response_notes  VARCHAR,
  responded_by    VARCHAR,
  run_id          VARCHAR,
  created_at      TIMESTAMP(6)
) WITH (format = 'PARQUET', format_version = 2);

```

* Keep `ddl/hive_iceberg/` untouched.
* Update `tests/test_trino_ddl.py` to assert `entry_checkpoint_response` exists in both schemas and parses cleanly under `sqlglot.parse(..., read="trino")`.

---

## Workstream 2: Core Package (`packages/entry-ops-core`) & Playbook Gate

1. **Checkpoint allow-list helper (`get_allowed_checkpoints(playbook)` / `get_allowed_checkpoints(pack_id)`):**
* Walk each action list under `actions.<id>` and return `{checkpoint_key: allowed_values | None}` for every action that declares `checkpoint_key`.
* **Fail closed on conflict:** Raise a `ValueError` if the same `checkpoint_key` is declared more than once in a playbook with different `allowed_values`.


2. **Seed empty checkpoint keys inside `route_claim` (before the probe loop):**
* In all three builders (claims triangle, `build_fnol_case`, underwriting generic), copy `signals.get("checkpoints") or {}` onto the case JSON as `"checkpoints"` (excluding `response_notes`).
* Inside **`route_claim`**—right after loading the playbook object and **before** the probe loop—seed every `checkpoint_key` declared in that loaded playbook to `""` when absent from `case_json["checkpoints"]`. (`route_entry` inherits this by calling `route_claim`, and direct `route_claim` unit tests stay covered. Do **not** seed from `pack_id` inside `eval_cel`.)


3. **Numeric coercion & claims builder projection:**
* In the claims triangle builder, project `paid_loss_amount`, `deductible_amount`, `adverse_fault_percent`, `fault_basis_code`, and `net_recoverable_amount` from `signals` onto the case JSON (`loss_date` is already on the spine).
* Pass `paid_loss_amount`, `adverse_fault_percent`, and `net_recoverable_amount` through the **same numeric coercion as `deductible_amount**` (defaulting missing/null values to `0.0` so a missing number never fails the route instead of asking).
* Compute `net_recoverable_amount = (paid_loss_amount + deductible_amount) * (adverse_fault_percent / 100.0)` when not already provided (returning `0.0` if inputs are missing).


4. **Pass through checkpoint fields + `checkpoint_context` in `route_claim`:**
* Support optional fields on `actions.<id>[]`: `checkpoint_key`, `checkpoint_prompt`, `allowed_values`, and `checkpoint_context_fields` (list of case JSON field names).
* When `checkpoint_context_fields` is declared on the matched action, populate `checkpoint_context: {field: case_json.get(field)}` on the route output (omit or `null` when not declared).
* Omit `coworker` on `R4.1a` only.


5. **Conditional HITL probes in `packs/claims/playbook/playbook.yaml`:**
* Place **both `R4.1a` and `R4.1b` immediately above `R4.1**` in `priorities`. `actions.<id>` must be a **YAML list** (matching `R4.1`):


```yaml
priorities:
  # ... existing higher-priority probes ...
  - R4.1a
  - R4.1b
  - R4.1
  # ... remaining probes ...

probes:
  R4.1a:
    cel: "subrogation_indicator && !has_subrogation_case && net_recoverable_amount < 1000 && checkpoints.subro_waiver_approved == ''"
  R4.1b:
    cel: "subrogation_indicator && !has_subrogation_case && checkpoints.subro_waiver_approved == 'WAIVE'"

actions:
  R4.1a:
    - when: ASK_TRUE
      step: RequestSubroDecision
      agent: HumanReviewAgent
      terminal: true
      checkpoint_key: subro_waiver_approved
      checkpoint_prompt: "Net recoverable amount is under $1,000. Review the figures above and choose whether to pursue subrogation (PURSUE) or waive it (WAIVE)."
      allowed_values: ["PURSUE", "WAIVE"]
      checkpoint_context_fields:
        - loss_date
        - paid_loss_amount
        - deductible_amount
        - adverse_fault_percent
        - fault_basis_code
        - net_recoverable_amount
  R4.1b:
    - when: ASK_TRUE
      step: WaiveSubrogation
      agent: SubrogationAgent
      coworker: Subrogation Agent
      write: write_audit_event

```



---

## Workstream 3: Catalog Server (`mcp_tools/named-catalog-mcp`)

1. **Add `record_checkpoint_input` (`run_named_write`):**
* Register `record_checkpoint_input` in `catalog.yaml` (`writes:`) for `claims`, `fnol`, and `underwriting`.
* **Required `params`:** `run_id`, `entry_id`, `checkpoint_key`, `response_value`. **Optional `params`:** `response_notes`.
* **Fail-closed validation:** Reject unknown `checkpoint_key` (not in `get_allowed_checkpoints(pack_id)`) and disallowed `response_value` (when `allowed_values` is non-empty).
* **Trino SQL:** Always treat `entry_id` as a `VARCHAR` string (e.g., `'401'`, never a bare integer). Generate deterministic `checkpoint_id` (hash of `run_id:entry_id:checkpoint_key`), populate `responded_by` from Knox JWT `sub` (or `"unknown"` in offline mocks), `INSERT INTO "iceberg-base"."<schema>".entry_checkpoint_response (...) VALUES (...)` with `CURRENT_TIMESTAMP`, and append an `agent_run_audit` receipt (`event_type='CHECKPOINT_RECORDED'`).


2. **Project latest checkpoints in `get_*_routing_signals` (`claims`, `fnol`, `underwriting`):**
* Query the latest `response_value` per `checkpoint_key` for `entry_id` using the handler's existing quoted-literal SQL style (no `?` placeholders):
```sql
SELECT checkpoint_key, response_value
FROM (
  SELECT checkpoint_key, response_value,
         ROW_NUMBER() OVER (PARTITION BY checkpoint_key ORDER BY created_at DESC) AS rn
  FROM "iceberg-base"."<schema>".entry_checkpoint_response
  WHERE entry_id = '<escaped_entry_id>'
) t
WHERE rn = 1

```


* Attach as `"checkpoints": {checkpoint_key: response_value, ...}` (`{}` if no rows; exclude `response_notes`).


3. **Exact subrogation decision metrics in `get_claim_routing_signals`:**
* **`paid_loss_amount`:** `SUM(payment_amount)` on `claim_payment` for this `claim_id` where `payment_category_code = 'LOSS'` AND `payment_status_code NOT IN ('VOID', 'STOPPED')`.
* **`deductible_amount`:** Join `policy_coverage` using the `policy_coverage_id` from the **latest** qualifying `LOSS` payment (not `VOID`/`STOPPED`) so exactly one deductible row is returned. Default to `0.0` when no qualifying payment has a `policy_coverage_id`.
* **`adverse_fault_percent` & `fault_basis_code`:** Latest `fault_determination` row for this `claim_id` where `determination_status_code = 'FINAL'` (ignore `PRELIMINARY` rows).
* **`net_recoverable_amount`:** `(paid_loss_amount + deductible_amount) * (adverse_fault_percent / 100.0)` (default `0.0` when inputs are missing).



---

## Workstream 4: Agent Bundles (`claims-ops-agent`, `underwriting-ops-agent`)

1. **Orchestrator (`AGENTS.md` in both bundles):**
* Keep the Orchestrator tool-free.
* **Gate prompt rule (overrides default null-coworker Final Answer):** When `route_entry` returns `coworker` omitted/null **and** `checkpoint_prompt` is non-empty, present `checkpoint_context` clearly (paid loss, deductible, adverse fault %, fault basis, loss date, net recoverable amount), followed by `checkpoint_prompt` and `allowed_values`, then stop—do **not** dump the raw route JSON.
* **Checkpoint reply rule (must sit AHEAD of both "no entry id → cosine" and "new entry id → new intake"):** When an open checkpoint gate is active and the user replies, do **not** send the reply to cosine and do **not** validate the answer in the Orchestrator. Forward the user's reply (normalized value + optional notes) along with the prior `entry_id` and `checkpoint_key` to `Intake Agent`.




2. **Intake Agent (`agents/intake-agent.md` in both bundles):**
* Add `run_named_write` to Intake Agent's tool list (keeps bundle `Ask` permission so the user confirms the approval card before saving).
* Add `checkpoint_key`, `checkpoint_prompt`, `allowed_values`, and `checkpoint_context` to Intake's copied route output fields.
* Add an explicit exception to Intake's two existing rules ("do not perform specialist writes" and "do not run intake twice in the same task"): when delegated a checkpoint reply, execute **one** `run_named_write(label="record_checkpoint_input", ...)` (letting the handler reject invalid values), then immediately re-run spine → signals → `build_entry_graph` → `validate_entry_graph` → `route_entry` for the same `entry_id`.




3. **Rebuild bundles:**
* Re-run `scripts/build_awc_bundles.py` and confirm `claims-ops-agent.tar.gz` and `underwriting-ops-agent.tar.gz` build cleanly and are `<= 64 MiB`.





---

## Workstream 5: Verification & Acceptance Criteria

Run and report exact pass/fail counts (current green suite + all new tests passing):

1. **`packages/entry-ops-core`:**
* `get_allowed_checkpoints` rejects duplicate `checkpoint_key` with conflicting `allowed_values`.
* Direct `route_claim` calls seed absent checkpoint keys to `""` from the loaded playbook object before the probe loop and do not throw.
* Missing numeric subrogation inputs coerce cleanly to `0.0` without failing the route.
* Conditional HITL + priority test: `R4.1a` fires ahead of `R4.1` when `net_recoverable_amount < 1000 && checkpoints.subro_waiver_approved == ''` and populates `checkpoint_context` (`loss_date`, `paid_loss_amount`, `deductible_amount`, `adverse_fault_percent`, `fault_basis_code`, `net_recoverable_amount`); `net_recoverable_amount >= 1000` or `PURSUE` falls through to `R4.1` (`OpenSubrogationCase`); `WAIVE` fires `R4.1b` (`WaiveSubrogation`).


2. **`mcp_tools/named-catalog-mcp`:**
* `record_checkpoint_input` rejects unknown `checkpoint_key` and disallowed `response_value`.
* Valid write quotes `entry_id` as a `VARCHAR` string, targets `"iceberg-base"."<schema>".entry_checkpoint_response`, and appends an audit receipt.
* `get_*_routing_signals` uses quoted string literals (no raw `?`), returns only the latest `response_value` per key, and excludes `response_notes` from `checkpoints`.
* `get_claim_routing_signals` filters `claim_payment` to `LOSS` excluding `VOID`/`STOPPED`, takes `deductible_amount` from the **latest** qualifying `LOSS` payment's `policy_coverage_id` (defaulting to `0.0` when none has a coverage id), and filters `fault_determination` to `FINAL`.


3. **`tests/test_trino_ddl.py`:** Passes with `entry_checkpoint_response` verified in both schemas.
4. **Bundle build:** `scripts/build_awc_bundles.py` succeeds and both archives are `<= 64 MiB`.