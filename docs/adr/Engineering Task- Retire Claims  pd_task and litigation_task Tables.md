Copy-paste this updated engineering handoff directly to Grok.

---

# Engineering Task (Final — Ready to Execute): Retire Claims `pd_task` & `litigation_task` Tables onto `agent_run_audit`

## Goal & Scope

Execute a **direct cutover** (no production deployments; existing dev `pd_task` / `litigation_task` rows are disposable—no dual-write or backfill). Stop writing to `"iceberg-base"."car_insurance_claims".pd_task` and `"iceberg-base"."car_insurance_claims".litigation_task`, record all PD and Litigation work items on `agent_run_audit` (`payload_json`), prune now-unused handler SQL/code, remove both tables from **both** Trino (`ddl/trino_iceberg/`) and Hive (`ddl/hive_iceberg/`) DDL, and add a one-shot Trino `DROP TABLE` script.

**Hard guardrails (do not change):**

* Keep the shared `agent_run_audit` schema untouched—do **not** add columns.
* Keep catalog labels `create_pd_task` and `create_litigation_task` under `writes:` in `packs/claims/catalog/catalog.yaml` so playbook `write:`, `allowed_tools`, agent tool lists, and routing tests stay unchanged.
* Do **not** modify `agent_bundles/claims-copilot/config.json` (`run_named_write` stays `allow`).
* Leave `agent_bundles/claims-copilot/agents/pd-claims-agent.md` and `litigation-agent.md` untouched (neither asserts `table == "pd_task"` or `"litigation_task"`).
* Keep all PD side effects intact (`claim_outbound_message` SMS idempotency on `COLLECT_INCIDENT_NUMBER` and police-report letter artifact on `REQUEST_POLICE_REPORT`).
* Do **not** modify `packages/entry-ops-core/`, `packs/claims/playbook/playbook.yaml`, `docs/mcp-fork-charter.md`, or unrelated dirty files already on the branch.
* Do **not** hand-edit `agent_bundles/*/tools/`; rebuild via `scripts/build_awc_bundles.py`.

---

## Workstream 1: Cut Over Handlers to `agent_run_audit` & Prune Dead Code (`packs/claims/handlers/`)

### 1.1 `packs/claims/handlers/pd_tasks.py`

1. Keep validation (`run_id`, `claim_id`, `task_type_code`), `claim_police_intake` incident-number resolution, `pd_task_id` hash (`run_id:claim_id:task_type_code`), and SMS / letter side effects.
2. Remove the `INSERT INTO ... pd_task` statement.
3. **Merge `event_json` with handler-owned fields winning:** Start from a shallow copy of the incoming `event_json` dict (preserving caller provenance keys like `playbook_version`, `probe_id`, `matched_cel`), then **explicitly overwrite** these handler-owned keys so callers cannot spoof them:
* `"work_item_kind": "pd_task"`
* `"pd_task_id"`: computed hash
* `"claim_id"`: `claim_id`
* `"task_type_code"`: validated `COLLECT_INCIDENT_NUMBER` | `REQUEST_POLICE_REPORT` | `DETERMINE_FAULT` | `PD_REVIEW`
* `"task_status_code": "OPEN"`
* `"incident_report_number"`: resolved value from `claim_police_intake` (or explicit `None`)
* `"run_id"`: `run_id`
* `"loss_event_id"`: `event_json.get("loss_event_id")` (explicit `None` if absent)
* `"due_date"`: `event_json.get("due_date")` (explicit `None` if absent)
* Existing SMS / letter flags (`sms_written`, `sms_already_sent`, `to_phone`, `letter_written`, `letter_subject`)


4. Insert one `agent_run_audit` row via `entry_ops_mcp.audit_writer` (`event_type` / `next_step` mapped to `CollectIncidentReportNumber`, `RequestPoliceReport`, `DetermineFault`, or `PdClaimsReview`; `agent_role="PdClaimsAgent"`; `lane="PD"`).
5. **Update BOTH success and failure result JSONs:**
* Success: keep `pd_task_id`, `task_type_code`, `task_status_code`, and SMS/letter keys; set `"table": "agent_run_audit"` and `"audit_table": "agent_run_audit"`.
* Error returns (SMS failure, letter failure, and audit failure — currently lines 283, 308, 351): change `"table": "pd_task"` to `"table": "agent_run_audit"` on every error path (and include `"audit_written": False` on audit failure; SMS/letter side effects that already succeeded stay).



### 1.2 `packs/claims/handlers/litigation_tasks.py`

1. Keep validation and `litigation_task_id` hash (`run_id:claim_id:task_type_code`).
2. Remove the `INSERT INTO ... litigation_task` statement.
3. **Merge `event_json` with handler-owned fields winning:** Start from a shallow copy of the incoming `event_json` dict (preserving provenance keys like `playbook_version`, `probe_id`, `matched_cel`, `docket_number`), then **explicitly overwrite**:
* `"work_item_kind": "litigation_task"`
* `"litigation_task_id"`: computed hash
* `"litigation_case_id"`: `event_json.get("litigation_case_id")` (explicit `None` if absent)
* `"claim_id"`: `claim_id`
* `"task_type_code"`: validated `COMPLETE_FILE` | `ESCALATE_DISCOVERY` | `DRAFT_HOLD`
* `"task_status_code": "OPEN"`
* `"due_date"`: `event_json.get("due_date")` (explicit `None` if absent)
* `"run_id"`: `run_id`


4. Insert one `agent_run_audit` row via `entry_ops_mcp.audit_writer`:
* `event_type` / `next_step`: `COMPLETE_FILE` → `CompleteLitigationFile`, `ESCALATE_DISCOVERY` → `EscalateDiscovery`, `DRAFT_HOLD` → `event_json.get("next_step") or "DraftHold"`.
* `agent_role="LitigationAgent"`, `lane="LITIGATION"`, `terminal=False`.
* Leave `LitigationSupport` untouched (it already audits via `record_audit_event`).


5. **Success and failure result JSONs:**
* Success: keep `litigation_task_id`, `task_type_code`, `task_status_code`; set `"table": "agent_run_audit"` and `"audit_table": "agent_run_audit"`.
* Audit failure: catch/handle audit insert failure and return `ok: False`, `audit_written: False`, `"table": "agent_run_audit"`, `"audit_table": "agent_run_audit"`, plus the error message.



### 1.3 Dead-Code & SQL Helper Sweep

* Remove any now-unreferenced SQL builder functions, table-name constants, or unused imports in `packs/claims/handlers/pd_tasks.py`, `litigation_tasks.py`, and `claim_sql.py` (along with any unit tests that only tested those deleted helpers).
* Verify via `rg` that zero table references to `pd_task` or `litigation_task` remain under `packs/claims/handlers/` (outside `work_item_kind`, `pd_task_id`, `litigation_task_id`, and the `create_*_task` label/function names).

---

## Workstream 2: Remove `pd_task` & `litigation_task` from Trino and Hive DDL

1. **Trino DDL (`ddl/trino_iceberg/`):**
* `ddl/trino_iceberg/car_insurance_claims_iceberg.sql`: Remove `CREATE TABLE ... pd_task` and `CREATE TABLE ... litigation_task`.
* `ddl/trino_iceberg/car_insurance_claims_pd_intake.sql`: Remove lines 39–40 (`ALTER TABLE ... pd_task ADD COLUMN incident_report_number`).
* `ddl/trino_iceberg/car_insurance_claims_seed_data.sql`: Remove line 47 (`-- TRUNCATE TABLE litigation_task`).
* Add `ddl/trino_iceberg/drop_claims_task_tables.sql`:
```sql
DROP TABLE IF EXISTS "iceberg-base"."car_insurance_claims".pd_task;
DROP TABLE IF EXISTS "iceberg-base"."car_insurance_claims".litigation_task;

```




2. **Hive DDL (`ddl/hive_iceberg/`):**
* Search `ddl/hive_iceberg/` for all occurrences of `pd_task` and `litigation_task` (`CREATE TABLE`, `ALTER TABLE`, seed/truncate lines, or standalone task DDL files) and remove them so Hive DDL stays in sync with Trino DDL.



---

## Workstream 3: Tests, Bundle Prompt & Documentation

1. **Handler tests:**
* **`mcp_tools/entry-ops-mcp/tests-iceberg-mcp-server-claims/test_pd_tasks.py`:**
* Update DML count and ordering assertions (`DETERMINE_FAULT` is 1 audit INSERT; `COLLECT_INCIDENT_NUMBER` SMS path is 2 DMLs: SMS + audit; zero `INSERT INTO ... pd_task`).
* Assert `"table": "agent_run_audit"` and `"audit_table": "agent_run_audit"` on success, and `"table": "agent_run_audit"` on SMS, letter, and audit failure returns.
* Assert `payload_json` contains every former `pd_task` column (including explicit `null` for `loss_event_id`, `due_date`, `incident_report_number`), `"work_item_kind": "pd_task"`, preserved provenance keys, and that handler-owned fields overwrite caller-supplied `task_status_code` / `incident_report_number` / `pd_task_id` / `work_item_kind`.
* Keep all SMS idempotency, `claim_police_intake` incident-number, and police-report letter tests green.


* **`mcp_tools/entry-ops-mcp/tests-iceberg-mcp-server-claims/test_litigation_tasks.py`:**
* Assert 1 audit INSERT and zero `INSERT INTO ... litigation_task`.
* Assert `payload_json` contains every former `litigation_task` column (including explicit `null` for `litigation_case_id`, `due_date`), `"work_item_kind": "litigation_task"`, preserved provenance keys, and handler-owned overwrites.
* Assert `"table": "agent_run_audit"` and `"audit_table": "agent_run_audit"` on success, plus a test covering audit insert failure (`ok: False`, `audit_written: False`, `"table": "agent_run_audit"`).


* Check `mcp_tools/entry-ops-mcp/tests/` for any test asserting `table == "pd_task"` or `"litigation_task"` and update if found.


2. **DDL lint (`tests/test_trino_ddl.py`):**
* Add assertions confirming `pd_task` and `litigation_task` are absent from `ddl/trino_iceberg/car_insurance_claims_iceberg.sql`, `car_insurance_claims_pd_intake.sql`, `car_insurance_claims_seed_data.sql`, and all `ddl/hive_iceberg/*.sql` files (`sqlglot.parse` already walks every `ddl/trino_iceberg/*.sql` file including `drop_claims_task_tables.sql`).


3. **Orchestrator prompt (`agent_bundles/claims-copilot/AGENTS.md`):**
* Replace the stale phrasing `"create another pd_task"` with audit-based wording (e.g., `"create another PD task"` or `"record another PD work item"`). Keep all `test_bundle_routing_guards.py` strings and STOP/delegation rules verbatim.


4. **Catalog summaries & docs:**
* Update `create_pd_task` and `create_litigation_task` descriptions in `packs/claims/catalog/catalog.yaml`.
* Update `docs/pd-path-demo.md`, `docs/fnol-path-demo.md`, `docs/named-queries.md`, `docs/architecture.md`, and `docs/probe-action-tests.md`:
* Use **`json_parse(payload_json)`** in every Trino operator query (since `payload_json` is `VARCHAR`):
```sql
SELECT
  run_id,
  next_step,
  json_extract_scalar(json_parse(payload_json), '$.task_type_code') AS task_type_code,
  json_extract_scalar(json_parse(payload_json), '$.task_status_code') AS task_status_code,
  json_extract_scalar(json_parse(payload_json), '$.incident_report_number') AS incident_report_number,
  json_extract_scalar(json_parse(payload_json), '$.pd_task_id') AS pd_task_id,
  event_ts
FROM "iceberg-base"."car_insurance_claims".agent_run_audit
WHERE claim_id = '401'
  AND json_extract_scalar(json_parse(payload_json), '$.work_item_kind') = 'pd_task'
ORDER BY event_ts;

```


*(Apply the same `json_extract_scalar(json_parse(payload_json), ...)` pattern for Litigation 402 with `'litigation_task'`.)*
* In `docs/pd-path-demo.md`: remove setup step 6 (`CREATE TABLE pd_task` + additive `ALTER`), replace the reset `COUNT(*)` and `DELETE FROM ... pd_task`, update the rerun-collision paragraph for append-only `agent_run_audit`, and note that `abandon_agent_audit_run` (deleting audit rows for a `run_id`) now also deletes the work-item record for that `run_id`.
* In `docs/fnol-path-demo.md`: replace `DELETE FROM ... pd_task` for claim `80088` with audit-based reset (`agent_run_audit` by `run_id` or `claim_id = '80088'`).





---

## Workstream 4: Verification & Bundle Rebuild

Run each command from its exact working directory and report before/after pass counts:

1. **`mcp_tools/entry-ops-mcp`:**
```bash
(cd mcp_tools/entry-ops-mcp && PYTHONPATH=src:../../packages/entry-ops-core/src python3 -m pytest)

```


2. **`mcp_tools/pack-authoring-mcp` & claims pack validation:**
```bash
(cd mcp_tools/pack-authoring-mcp && PYTHONPATH=src:../../packages/entry-ops-core/src python3 -m pytest)
(cd mcp_tools/pack-authoring-mcp && PYTHONPATH=src:../../packages/entry-ops-core/src python3 -c '
from pathlib import Path
from pack_authoring_mcp.validate import validate_pack_draft
res = validate_pack_draft(Path("../../packs/claims"))
assert res["valid"], f"claims failed: {res}"
print("claims valid:", res["valid"])
')

```


3. **Repo root tests (`test_trino_ddl.py` + `test_bundle_routing_guards.py`):**
```bash
python3 -m pytest tests/

```


4. **Rebuild `claims-copilot` (`<= 64 MiB`):**
```bash
python3 scripts/build_awc_bundles.py --bundle claims-copilot

```


*(Note: `--bundle claims-copilot` does not refresh `pack-studio-copilot`'s baseline `packs/claims/catalog/catalog.yaml` summaries; rebuild `pack-studio-copilot` separately when syncing Pack Studio baselines.)*
5. **Report:** Exact before/after pytest counts, `claims-copilot.tar.gz` size, list of pruned dead helpers/DDL files, and `git diff --stat` scoped to files edited by this task.

---

## Live Cluster Cutover Order (Post-Grok)

1. Upload the rebuilt `agent_bundles/claims-copilot.tar.gz` draft to Agent Studio.
2. Run a live PD (claim `401`) or Litigation (claim `402`) write and confirm the row lands on `agent_run_audit` with `work_item_kind` in `payload_json`.
3. Run `ddl/trino_iceberg/drop_claims_task_tables.sql` against Trino.