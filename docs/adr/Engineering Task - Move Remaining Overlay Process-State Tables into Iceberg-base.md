All 5 blockers and all 8 smaller gaps from Grok's review are locked in the final brief below:

1. **Operator `INSERT` SQL locked:** `record_checkpoint_input` stays strictly on playbook-declared HITL keys (`subro_waiver_approved`, `subro_override_reason`); the portal/operator writes `incident_report_number` via a locked 10-column `INSERT` into `"iceberg-base"."agent_ops".entry_checkpoint_response` (specified for both claim `401` in `docs/pd-path-demo.md` and converted claim `80088` in `docs/fnol-path-demo.md`).
2. **Intake CTE shape locked:** Uses `intake_latest` (`ROW_NUMBER() OVER (ORDER BY created_at DESC)`) with `response_value IS NOT NULL AND TRIM(response_value) <> ''` feeding `intake` (`COUNT(*) AS cnt`, `MAX(incident_report_number) AS incident_report_number`), preserving `intake.cnt` for `has_incident_report_number`.
3. **`packs/claims/handlers/view_tools.py` added** to Inspect First and the edit list (alongside `packs/underwriting/handlers/uw_writes.py`, removing the nonexistent `iceberg_mcp_server_underwriting` path).
4. **FNOL demo `80088` intake `DELETE` + `INSERT` locked** under `pack_id = 'claims'`, `entry_id = '80088'`, `checkpoint_key = 'incident_report_number'`.
5. **Checkpoint coexistence locked:** `incident_report_number` is allowed in `signals.checkpoints`; claims CEL reads the dedicated signal, and precedent/HITL paths ignore undeclared keys.
6. **Return dicts, idempotent audit retry, stub fixture, & test paths locked:** `create_pd_task` intentionally drops `to_phone` and `sms_body`; `send_client_notice` intentionally drops `body_text`; `sms_already_sent = True` still writes the `agent_run_audit` row; `get_pd_view/401.json` is updated to match the PII-free `last_sms` shape; `tests-iceberg-mcp-server-claims/` and `tests-iceberg-mcp-server-underwriting/` are explicitly included in Gate A.

Switch Grok to **Agent mode** and paste this brief.

```markdown
### Engineering Task (Locked — Execute Now): Complete Overlay Cutover of Remaining LoB Process-State Tables into `"iceberg-base"."agent_ops"`

#### Goal
Remove all five remaining copilot-created process-state tables from externally owned LoB schemas (`car_insurance_claims`, `retirement_distributions`, `underwriting`) and consolidate them into `"iceberg-base"."agent_ops"`:
1. `car_insurance_claims.claim_outbound_message` + `retirement_distributions.distribution_outbound_notice` → new **`"iceberg-base"."agent_ops".outbound_message`** (6th and final table in `agent_ops`; PII-free, no inline `body_text`, no unused `status` column).
2. `car_insurance_claims.claim_police_intake` → existing **`"iceberg-base"."agent_ops".entry_checkpoint_response`** (`pack_id = 'claims'`, `checkpoint_key = 'incident_report_number'`, `response_value = <incident_report_number>`).
3. `underwriting.referral_queue` + `underwriting.data_enrichment_request` → existing **`"iceberg-base"."agent_ops".agent_run_audit`** (`payload_json.work_item_kind = "referral_queue" | "data_enrichment_request"`, matching the already-retired `pd_task` and `litigation_task` pattern).

*(Already retired in prior work—do **not** redo: `pd_task` and `litigation_task` are already on `agent_ops.agent_run_audit`.)*

---

#### Locked Decisions (Follow Verbatim)
1. **Intake write path (`entry_checkpoint_response`):** Do **not** edit `playbook.yaml` or loosen `record_checkpoint_input` (which remains restricted to declared HITL keys `subro_waiver_approved` and `subro_override_reason`). As today, the claimant portal / operator inserts `incident_report_number` via Trino SQL using the full 10-column `INSERT` into `"iceberg-base"."agent_ops".entry_checkpoint_response` (`checkpoint_id, pack_id, entry_id, checkpoint_key, response_value, response_notes, reason_code, responded_by, run_id, created_at`) with `pack_id = 'claims'`, `checkpoint_key = 'incident_report_number'`.
2. **Checkpoint coexistence:** `incident_report_number` is allowed to appear in `signals.checkpoints` from `latest_checkpoint_sql`. Claims routing reads the dedicated `has_incident_report_number` / `incident_report_number` signals; precedent compilation and HITL readers ignore undeclared keys.
3. **Intake CTE shape (`packs/claims/handlers/claim_sql.py`):** Preserve `intake.cnt` and `intake.incident_report_number` for the outer select (filtering out `NULL` and blank/whitespace values):
   ```sql
   intake_latest AS (
     SELECT TRIM(response_value) AS incident_report_number,
            ROW_NUMBER() OVER (ORDER BY created_at DESC) AS rn
     FROM {qualify(agent_ops)}.entry_checkpoint_response
     WHERE pack_id = 'claims'
       AND entry_id = {sql_quote(str(cid))}
       AND checkpoint_key = 'incident_report_number'
       AND response_value IS NOT NULL
       AND TRIM(response_value) <> ''
   ),
   intake AS (
     SELECT COUNT(*) AS cnt,
            MAX(incident_report_number) AS incident_report_number
     FROM intake_latest
     WHERE rn = 1
   ),

```

4. **Strictly PII-free `agent_ops` & intentional return-key drops:**
* Remove raw `to_phone` from `outbound_message`, `agent_run_audit.payload_json`, and `create_pd_task`'s return dict (use `recipient_sha256`).
* Intentionally drop `sms_body` from `create_pd_task`'s return dict (since `create_pd_task` saves the SMS directly and `pd-claims-agent` no longer calls `save_entry_artifact`).
* Intentionally drop `body_text` from `send_client_notice`'s return dict and audit `payload_json` (body lives in `entry_document` via `document_id` / `sha256`).
* Update stub fixture `get_pd_view/401.json` so `last_sms` matches the new PII-free shape (`message_id`, `channel_code`, `purpose_code`, `recipient_sha256`, `document_id`, `run_id`, `created_at` — no `to_phone` or `body_text`).


5. **Uniform fail-closed CDF policy & idempotent retry:**
* Both `create_pd_task` (`COLLECT_INCIDENT_NUMBER` and `REQUEST_POLICE_REPORT`) and `send_client_notice` call `document_store.save_entry_document(...)` **first** and **fail closed** if `saved.get("ok")` is not `True` or raises (zero `outbound_message` or `agent_run_audit` inserts on failure).
* When `COLLECT_INCIDENT_NUMBER` hits the idempotency check (`sms_already_sent = True`), skip the document save and `outbound_message` insert, and **still write the `agent_ops.agent_run_audit` row** (matching current retry-after-audit-failure behavior).


6. **1-arg `qualify(schema)` & Trino SQL hygiene:** Build `agent_ops` tables as `f"{qualify(get_agent_ops_schema())}.<table>"`; keep `needs_llm BOOLEAN` / `terminal BOOLEAN` on `agent_run_audit`; single-statement SQL with no semicolons; preserve `CDF_STUB_MODE` / `TRINO_STUB_MODE` independence.

---

#### Inspect First (Read-Only Inventory Before Editing)

```bash
grep -rn "claim_outbound_message\|distribution_outbound_notice\|claim_police_intake\|referral_queue\|data_enrichment_request" \
  ddl/trino_iceberg/ packs/ mcp_tools/ scripts/ tests/ tests-iceberg-mcp-server-claims/ tests-iceberg-mcp-server-underwriting/ docs/

```

Inspect:

1. `ddl/trino_iceberg/{01_agent_ops.sql,car_insurance_claims_pd_intake.sql,retirement_distributions_iceberg.sql,retirement_distributions_hardship_erisa.sql,underwriting_iceberg.sql}`
2. `packs/claims/handlers/{claim_sql.py,claim_tools.py,view_tools.py,pd_tasks.py}` and `get_pd_view/401.json`
3. `packs/retirement_distributions/handlers/` (`send_client_notice`)
4. `packs/underwriting/handlers/uw_writes.py`
5. `agent_bundles/claims-copilot/agents/pd-claims-agent.md`
6. `tests/test_trino_ddl.py`, `mcp_tools/entry-ops-mcp/tests/`, `tests-iceberg-mcp-server-claims/`, `tests-iceberg-mcp-server-underwriting/`

#### Scope & Boundaries

* **Edit / Delete:**
* `ddl/trino_iceberg/01_agent_ops.sql` (add `outbound_message`)
* `ddl/trino_iceberg/{car_insurance_claims_pd_intake.sql,retirement_distributions_iceberg.sql,retirement_distributions_hardship_erisa.sql,underwriting_iceberg.sql}` (and any other file in `ddl/trino_iceberg/` defining or seeding the 5 tables; delete `car_insurance_claims_pd_intake.sql` if empty after removal)
* `packs/claims/handlers/{claim_sql.py,claim_tools.py,view_tools.py,pd_tasks.py}` and stub fixture `get_pd_view/401.json`
* `packs/retirement_distributions/handlers/` (`send_client_notice`)
* `packs/underwriting/handlers/uw_writes.py`
* `agent_bundles/claims-copilot/agents/pd-claims-agent.md` (body only; preserve YAML frontmatter `description`, `tools:`, and bounce-back guard verbatim)
* Tests in `tests/test_trino_ddl.py`, `mcp_tools/entry-ops-mcp/tests/`, `tests-iceberg-mcp-server-claims/`, `tests-iceberg-mcp-server-underwriting/`
* Operating docs (**5 named files only**): `docs/pd-path-demo.md`, `docs/fnol-path-demo.md`, `docs/named-queries.md`, `docs/architecture.md`, `docs/probe-action-tests.md`


* **Do NOT edit:**
* `ddl/hive_iceberg/`, `docs/adr/`, `ddl/trino_iceberg/drop_claims_task_tables.sql`, `packs/underwriting/README.md`
* `packages/entry-ops-core/`
* `packs/*/playbook/playbook.yaml`, `AGENTS.md`, `SKILL.md`, `config.json`, `mcp.json`, or any specialist YAML frontmatter
* `underwriting.submission_decline` or `underwriting.submission_quote`
* Hand-edited files under `agent_bundles/*/tools/` (rebuild via `scripts/build_awc_bundles.py`)
* Unrelated dirty files on the branch



---

#### Workstream 1: Unified Trino DDL (`ddl/trino_iceberg/`)

1. Append `outbound_message` to `ddl/trino_iceberg/01_agent_ops.sql` (6 tables total in `agent_ops`):
```sql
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

```


2. Strip `claim_outbound_message` and `claim_police_intake` from `car_insurance_claims_pd_intake.sql` (and any other claims Trino DDL/seed file; delete `car_insurance_claims_pd_intake.sql` if empty), strip `distribution_outbound_notice` from `retirement_distributions_iceberg.sql` and `retirement_distributions_hardship_erisa.sql`, and strip `referral_queue` and `data_enrichment_request` from `underwriting_iceberg.sql`.
3. Update `tests/test_trino_ddl.py` to assert all 6 tables exist solely in `"agent_ops"`, `outbound_message` has the exact 9 columns above (no `to_phone`, `body_text`, or `status`), and zero `CREATE TABLE` statements for any of the 5 retired LoB tables remain in `ddl/trino_iceberg/`.

---

#### Workstream 2: Claims Handlers (`claim_sql.py`, `claim_tools.py`, `view_tools.py`, `pd_tasks.py`) & `pd-claims-agent.md`

1. **`packs/claims/handlers/claim_tools.py`:** Remove `claim_outbound_message` and `claim_police_intake` from the `car_insurance_claims` refresh list.
2. **`packs/claims/handlers/claim_sql.py` (`get_claim_routing_signals`):**
* Point the `sms` CTE at `f"{qualify(get_agent_ops_schema())}.outbound_message"` (`WHERE pack_id = 'claims' AND entry_id = {sql_quote(str(cid))} AND purpose_code = 'COLLECT_INCIDENT_REPORT_NUMBER'`).
* Replace the `intake` CTE with the locked `intake_latest` + `intake` CTEs from Decision 3 so `intake.cnt` (`has_incident_report_number`) and `intake.incident_report_number` keep their exact outer-select semantics.


3. **`packs/claims/handlers/view_tools.py` (`get_pd_view`) & stub `get_pd_view/401.json`:**
* Query `incident_report_number` from `f"{qualify(get_agent_ops_schema())}.entry_checkpoint_response"` (`WHERE pack_id = 'claims' AND entry_id = {sql_quote(str(cid))} AND checkpoint_key = 'incident_report_number' AND response_value IS NOT NULL AND TRIM(response_value) <> '' ORDER BY created_at DESC LIMIT 1`).
* Query `last_sms` from `f"{qualify(get_agent_ops_schema())}.outbound_message"` selecting `message_id, channel_code, purpose_code, recipient_sha256, document_id, run_id, created_at` (`WHERE pack_id = 'claims' AND entry_id = {sql_quote(str(cid))} ORDER BY created_at DESC LIMIT 1`).
* Update stub fixture `get_pd_view/401.json` `last_sms` to match that exact PII-free shape.


4. **`packs/claims/handlers/pd_tasks.py` (`create_pd_task`):**
* **`REQUEST_POLICE_REPORT`:** Read `incident_report_number` from `agent_ops.entry_checkpoint_response` (same `pack_id = 'claims'`, `checkpoint_key = 'incident_report_number'`, non-empty trimmed, latest row). Keep fail-closed `save_entry_document(..., "letter", ..., playbook_required=True)`.
* **`COLLECT_INCIDENT_NUMBER`:**
1. Check idempotency against `agent_ops.outbound_message` (`WHERE pack_id = 'claims' AND entry_id = {sql_quote(str(cid))} AND purpose_code = 'COLLECT_INCIDENT_REPORT_NUMBER' LIMIT 1`).
2. If a row exists: set `sms_written = False`, `sms_already_sent = True`, skip document save and `outbound_message` insert, and **still write the `agent_ops.agent_run_audit` row**.
3. Otherwise: compute `recipient_sha256` (SHA-256 hex of normalized phone if present, else `None`), call `document_store.save_entry_document("claims", "claim", cid, run_id, "sms", sms_body, sms_written=True)` **first**, and **fail closed** if `saved.get("ok")` is not `True` or raises (zero Trino inserts). On success, insert into `agent_ops.outbound_message` with `document_id = saved["document_id"]` and `recipient_sha256`, then insert `agent_ops.agent_run_audit` (`work_item_kind = "pd_task"`) with `recipient_sha256`, `message_id`, `document_id`, `sha256` (zero raw `to_phone`).
4. Return `ok: True`, `pd_task_id`, `claim_id`, `task_type_code`, `task_status_code`, `sms_written`, `sms_already_sent`, `message_id`, `recipient_sha256`, `document_id`, `content_uri`, `object_version_id`, `sha256`, `table: "agent_run_audit"`, `audit_table: "agent_run_audit"` (dropping `to_phone` and `sms_body`).




5. **`agent_bundles/claims-copilot/agents/pd-claims-agent.md` (Body Only):**
* Update `CollectIncidentReportNumber` instructions to state that `create_pd_task` persists the SMS directly to the document store and returns `sms_written`, `message_id`, `document_id`, and `sha256` — do **not** call `save_entry_artifact` a second time for that SMS.



---

#### Workstream 3: Retirement Distributions (`send_client_notice`) & Underwriting (`packs/underwriting/handlers/uw_writes.py`)

1. **`send_client_notice` (`packs/retirement_distributions/handlers/`):**
* Remove `INSERT INTO ...distribution_outbound_notice`.
* Call `document_store.save_entry_document("retirement_distributions", "distribution", req_id, run_id, "letter", body_text, playbook_required=True)` **first** and **fail closed** if `saved.get("ok")` is not `True` or raises (zero Trino inserts).
* Insert into `agent_ops.outbound_message` (`message_id`, `pack_id = 'retirement_distributions'`, `entry_id = str(req_id)`, `purpose_code`, `channel_code`, `recipient_sha256 = NULL`, `document_id = saved["document_id"]`, `run_id`, `created_at = CURRENT_TIMESTAMP`).
* Insert PII-free `agent_ops.agent_run_audit` receipt (`message_id`, `purpose_code`, `channel_code`, `document_id`, `sha256` — zero inline `body_text`).
* Return `ok: True`, `run_id`, `message_id`, `entry_id`, `purpose_code`, `channel_code`, `document_id`, `content_uri`, `object_version_id`, `sha256`, `table: "outbound_message"`, `audit_table: "agent_run_audit"` (intentionally dropping `body_text`).


2. **`write_referral_queue` & `write_data_enrichment_request` (`packs/underwriting/handlers/uw_writes.py`):**
* Keep all existing `PLAYBOOK_VERSION`, `probe_id`, `cel == PROBE_CEL[probe_id]`, `provider_type == "INSPECTION"`, and deterministic `referral_id` / `enrichment_id` logic unchanged.
* Remove the `INSERT INTO ...referral_queue` and `INSERT INTO ...data_enrichment_request` statements.
* Insert one `agent_ops.agent_run_audit` row (`pack_id = 'underwriting'`, `entry_id = str(submission_id)`) with `payload_json` preserving every former queue column plus `"work_item_kind": "referral_queue"` or `"data_enrichment_request"`.
* Return existing success keys with `table: "agent_run_audit"`, `audit_table: "agent_run_audit"`, and `database: get_agent_ops_schema()`.



---

#### Workstream 4: Operating Docs (5 Named Files)

1. **`docs/pd-path-demo.md`:** Replace `claim_outbound_message` and `claim_police_intake` demo/reset SQL with `"iceberg-base"."agent_ops".outbound_message` (`recipient_sha256`, `document_id`, `purpose_code`), `agent_ops.entry_document` verification, and the locked 10-column operator `INSERT` into `"iceberg-base"."agent_ops".entry_checkpoint_response` (`checkpoint_id = 'chk-claims-401-incident'`, `pack_id = 'claims'`, `entry_id = '401'`, `checkpoint_key = 'incident_report_number'`, `response_value = 'SPD-25-11887'`, `responded_by = 'portal:claimant'`, `run_id = 'demo-401-intake'`).
2. **`docs/fnol-path-demo.md`:** Replace all three `80088` statements:
* `DELETE FROM "iceberg-base"."agent_ops".outbound_message WHERE pack_id = 'claims' AND entry_id = '80088'`
* `DELETE FROM "iceberg-base"."agent_ops".entry_checkpoint_response WHERE pack_id = 'claims' AND entry_id = '80088' AND checkpoint_key = 'incident_report_number'`
* Locked 10-column `INSERT INTO "iceberg-base"."agent_ops".entry_checkpoint_response (...) VALUES ('chk-claims-80088-incident', 'claims', '80088', 'incident_report_number', 'SPD-26-88088', NULL, NULL, 'portal:claimant', 'demo-80088-intake', CURRENT_TIMESTAMP)`


3. **`docs/named-queries.md`:** Update `get_claim_routing_signals`, `get_pd_view`, and `create_pd_task` to `agent_ops.outbound_message` and `agent_ops.entry_checkpoint_response`.
4. **`docs/architecture.md`:** Update the PD path description to `agent_ops.outbound_message`, `agent_ops.entry_document`, and `agent_ops.entry_checkpoint_response`; note that live mode persists SMS/letter bytes via CDF (`entry_document`) with no local `claim_{id}_sms.txt`, while `cdf_stub_mode=1` uses `stub://` URIs (and any local stub file written by `document_store` in stub mode).
5. **`docs/probe-action-tests.md`:** Update `R2.0` and `R2.1` notes to reference `agent_ops.outbound_message` and `agent_ops.entry_checkpoint_response`.

---

#### Workstream 5: Verification & Acceptance Gate

##### Gate A — Automated In-Repo Verification

1. Update existing tests across `tests/test_trino_ddl.py`, `mcp_tools/entry-ops-mcp/tests/`, `tests-iceberg-mcp-server-claims/`, and `tests-iceberg-mcp-server-underwriting/`, adding assertions for:
* `test_trino_ddl.py`: all 6 tables in `01_agent_ops.sql` parse cleanly; zero `CREATE TABLE` for the 5 retired LoB tables in `ddl/trino_iceberg/`.
* `claim_sql.py`, `claim_tools.py`, `view_tools.py`: `intake_latest` + `intake` CTEs return `cnt` and trimmed `incident_report_number` from `agent_ops.entry_checkpoint_response`; `sms` CTE and `get_pd_view` read `agent_ops.outbound_message` (`pack_id = 'claims'`, no `to_phone`/`body_text`); `claim_tools.py` no longer refreshes `claim_outbound_message` or `claim_police_intake`; `incident_report_number` in `signals.checkpoints` does not break routing or precedent compilation.
* `create_pd_task` (`COLLECT_INCIDENT_NUMBER`): saves SMS via `save_entry_document` first, populates `outbound_message.document_id` and `recipient_sha256`, omits `to_phone` and `sms_body` from audit `payload_json` and return dict, fails closed (zero Trino inserts) on `save_entry_document` failure, and still writes the audit row on `sms_already_sent = True`.
* `send_client_notice`: saves letter via `save_entry_document` first, populates `outbound_message.document_id`, omits `body_text` from return dict and audit payload, and fails closed (zero Trino inserts) on `save_entry_document` failure.
* `write_referral_queue` & `write_data_enrichment_request`: write `agent_ops.agent_run_audit` with `work_item_kind` and zero `referral_queue` / `data_enrichment_request` SQL.


2. Run all test suites (including `tests-iceberg-mcp-server-claims/` and `tests-iceberg-mcp-server-underwriting/`) and report exact pass/fail counts:
```bash
cd packages/entry-ops-core && PYTHONPATH=src python3 -m pytest
cd mcp_tools/entry-ops-mcp && PYTHONPATH=src:../../packages/entry-ops-core/src python3 -m pytest
cd mcp_tools/pack-authoring-mcp && PYTHONPATH=src:../../packages/entry-ops-core/src python3 -m pytest
python3 -m pytest tests/ tests-iceberg-mcp-server-claims/ tests-iceberg-mcp-server-underwriting/

```


3. Rebuild all 5 bundles via `python3 scripts/build_awc_bundles.py` and confirm every `.tar.gz` archive passes `_audit_archive` and stays `<= 64 MiB`.
4. Run a targeted table-SQL grep across `ddl/trino_iceberg/`, `packs/`, `mcp_tools/`, `scripts/`, and the **5 named operating docs** (`docs/{pd-path-demo.md,fnol-path-demo.md,named-queries.md,architecture.md,probe-action-tests.md}`) confirming zero remaining table references to `claim_outbound_message`, `distribution_outbound_notice`, `claim_police_intake`, `INSERT INTO .*referral_queue`, or `INSERT INTO .*data_enrichment_request` (excluding `ddl/hive_iceberg/`, `docs/adr/`, `drop_claims_task_tables.sql`, catalog write labels, and `work_item_kind` JSON keys), then report `git status` and a concise diff summary.

##### Gate B — Pre-Live Trino Cutover Checklist (Operator Step)

1. Apply `ddl/trino_iceberg/01_agent_ops.sql` on Trino so all 6 tables (`agent_run_audit`, `agent_run_evidence`, `entry_checkpoint_response`, `checkpoint_precedent`, `entry_document`, `outbound_message`) exist in `"iceberg-base"."agent_ops"`.
2. Grant `SELECT, INSERT` on `"iceberg-base"."agent_ops".outbound_message` to the `entry-ops-mcp` runtime principal in Ranger / Trino.
3. Drop the retired overlay tables from the LoB schemas:
* `"iceberg-base"."car_insurance_claims".{claim_outbound_message, claim_police_intake, pd_task, litigation_task}`
* `"iceberg-base"."retirement_distributions".distribution_outbound_notice`
* `"iceberg-base"."underwriting".{referral_queue, data_enrichment_request}`



```

```