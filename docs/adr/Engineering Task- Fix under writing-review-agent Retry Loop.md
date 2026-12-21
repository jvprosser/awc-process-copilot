---

### Engineering Task (Final / Locked): Fix `underwriting-review-agent` Retry Loop & Populate Both Queues on Parallel Lanes

#### Scope & Goal

Eliminate the 61-tool-call retry loop observed on `9104` and update `underwriting-review-agent` to execute **every** non-null lane write sequentially in playbook `lanes` order (so `9104` populates both `data_enrichment_request` and `referral_queue` in one review pass with zero CEL guessing, zero retries, and zero partial-write failures).

* **Files in scope:**
1. One-line tuple addition (`"matched_cel"`) to `_LANE_KEYS` in `packages/entry-ops-core/src/entry_ops_core/graph/route_claim.py`. *(Leave `mcp_tools/entry-ops-mcp/src/entry_ops_mcp/intake.py` untouched unless a test shows `matched_cel` being stripped; `_strip_leaks` only strips `spine`, `signals`, and `artifact_path`.)*
2. Prompt updates in **`agent_bundles/underwriting-copilot/`** (`AGENTS.md`, `agents/risk-engineering-specialist.md`, `agents/senior-underwriter.md`, `agents/underwriting-review-agent.md`).
3. Targeted unit/guard test updates and rebuilding **`underwriting-copilot` only** (do **not** modify `claims-copilot`, `finserv-copilot`, `fnol-voice-copilot`, or `pack-studio-copilot`; no new Trino DDL).



---

#### Workstream 1: Expose Per-Lane `matched_cel` (`route_claim.py` only)

Because `uw_writes.py` validates `event_json.cel == PROBE_CEL[probe_id]` on both `write_data_enrichment_request` (`P20`) and `write_referral_queue` (`P30`), each item in `active_lanes` must carry its own `matched_cel`:

1. In `packages/entry-ops-core/src/entry_ops_core/graph/route_claim.py`, add `"matched_cel"` to the `_LANE_KEYS` tuple (lane decisions already compute `matched_cel` and `_lane_route` already copies `probe_id`).
2. Do **not** edit `mcp_tools/entry-ops-mcp/src/entry_ops_mcp/intake.py` unless tests show `matched_cel` being dropped.
3. Do **not** alter `first_match` route dicts or `blocking_route` shapes.

---

#### Workstream 2: Prompt Contract Updates (`agent_bundles/underwriting-copilot/` only)

1. **Orchestrator (`AGENTS.md`):**
* **Parallel Lane Mode fan-out:** Replace the *"Pass only `entry_id`, `lane`, `next_step`, `routing_summary`, and `write`"* instruction. For each delegatable lane in `active_lanes`, pass:
* `entry_id`, `run_id`, and `playbook_version` (from the top-level `intake_and_route` payload), plus
* `lane`, `next_step`, `write`, `probe_id`, `matched_cel`, and `routing_summary` (from that lane's object in `active_lanes`).


* **Consolidated sequential write delegation:** Remove the stale *"At most one Ask card"* sentence and the *"first lane wins / drop other writes"* rule from the consolidated Trino write section *(keep the outbound send-tool Ask-card instructions intact)*. When one or more lanes return a non-null `proposed_write` and no blocking checkpoint is open, make **one** `task` call to `underwriting-review-agent` passing:
* Top-level `entry_id`, `run_id`, `playbook_version`, and `next_step` (from the first matched lane, satisfying the bounce-back guard).
* The **ordered list of all non-null lane `proposed_write` entries** in `playbook.yaml` `lanes` order—each carrying `lane`, `next_step`, `probe_id`, `matched_cel`, `label`, `params`, and that lane's findings summary.




2. **Risk Engineering Specialist (`agents/risk-engineering-specialist.md` — Mode B Parallel Lane Slice):**
* **When `next_step == "ORDER_RISK_ENGINEERING_SURVEY"` (`P20`):** Return `proposed_write`:
* `label`: `"write_data_enrichment_request"`
* `params`: `{"run_id": "<run_id>", "event_json": {"claim_id": <entry_id>, "next_step": "ORDER_RISK_ENGINEERING_SURVEY", "playbook_version": "<playbook_version>", "probe_id": "<probe_id>", "cel": "<matched_cel>", "provider_type": "INSPECTION", "findings": "..."}}`
* *(`provider_type` belongs inside `event_json`, NOT as a top-level catalog param.)*


* **When `next_step == "TRIGGER_CAT_MODEL_RUN"` (`P21`):** Do **not** propose `write_data_enrichment_request`. Return `proposed_write`:
* `label`: `"write_audit_event"`
* `params`: `{"run_id": "<run_id>", "event_json": {"claim_id": <entry_id>, "event_type": "TRIGGER_CAT_MODEL_RUN", "next_step": "TRIGGER_CAT_MODEL_RUN", "agent_role": "RiskEngineeringSpecialist", "playbook_version": "<playbook_version>", "probe_id": "<probe_id>", "cel": "<matched_cel>"}}`




3. **Senior Underwriter (`agents/senior-underwriter.md` — Mode B Parallel Lane Slice):**
* **When `next_step` is `REFER_SENIOR_PROPERTY_UW` (`P30`) or `REFER_PROPERTY_FACULTATIVE_DESK` (`P31`):** Return `proposed_write`:
* `label`: `"write_referral_queue"`
* `params`: `{"run_id": "<run_id>", "event_json": {"claim_id": <entry_id>, "next_step": "<next_step>", "playbook_version": "<playbook_version>", "probe_id": "<probe_id>", "cel": "<matched_cel>", "findings": "..."}}`
* *(Do **not** include `provider_type` on `write_referral_queue`.)*




4. **Underwriting Review Agent (`agents/underwriting-review-agent.md` — Consolidated Parallel Mode):**
* Preserve existing single-route behavior (`RESOLVE_DOCUMENT_EXCEPTIONS`, OFAC, SIU, `HOLD_FOR_MANUAL_TRIAGE` → `record_audit_event`), YAML frontmatter `description`, and the `entry_id` / `next_step` bounce-back guard.
* **All-or-nothing preflight validation (BEFORE the first insert):** Inspect **every** proposed write in the consolidated list before calling any write tool:
* `write_data_enrichment_request` (`run_named_write`): requires `run_id` and `event_json` with `claim_id`, `next_step`, `playbook_version`, `probe_id`, `cel`, and `provider_type == "INSPECTION"` (`provider_type` is required **only** for this label).
* `write_referral_queue` (`run_named_write`): requires `run_id` and `event_json` with `claim_id`, `next_step`, `playbook_version`, `probe_id`, and `cel` (do **not** require `provider_type`).
* `write_audit_event` (`record_audit_event` — never `run_named_write`): requires `run_id` and `event_json` with `claim_id`, `event_type`, `next_step`, `agent_role`, `playbook_version`, `probe_id`, and `cel`.
* If **any** lane write in the list is missing a required field, stop **before** executing any insert, return the exact missing-fields list per lane, and never guess CEL or field names.


* **Sequential multi-queue execution:** Once all items pass preflight validation, copy each lane's `proposed_write.params` directly and execute them **sequentially in the order received** (playbook `lanes` order—e.g., on `9104`, execute `write_data_enrichment_request` via `run_named_write`, then `write_referral_queue` via `run_named_write`; for `P21` `write_audit_event`, call `record_audit_event`). If any write returns an error JSON, return all completed receipts plus that exact error JSON and stop.



---

#### Workstream 3: Tests & Targeted Bundle Rebuild

1. **Per-lane `matched_cel` tests:**
* **`packages/entry-ops-core/tests/`:** Add an assertion on `route_claim` verifying `active_lanes` items include each lane's `matched_cel`.
* **`mcp_tools/entry-ops-mcp/tests/test_trino_stub_mode.py`:** Extend `test_underwriting_9104_opens_both_lanes` to assert that Lane 0 (`risk_engineering` / `P20`) carries `P20`'s exact `matched_cel` and Lane 1 (`senior_uw` / `P30`) carries `P30`'s exact `matched_cel`.


2. **Guard test (`tests/test_bundle_routing_guards.py`):**
* Assert that `agent_bundles/underwriting-copilot/AGENTS.md` references `run_id`, `playbook_version`, `probe_id`, and `matched_cel` in its parallel/consolidated handoff, and does **not** contain the stale consolidated-write phrase `"At most one Ask card"` (do **not** ban `"Ask card"` globally, since outbound send tools legitimately keep Ask-card text).
* Run `pytest packages/entry-ops-core`, `pytest mcp_tools/entry-ops-mcp`, and `pytest tests/test_bundle_routing_guards.py`, reporting exact pass/fail counts.


3. **Rebuild `underwriting-copilot` only:**
* Rebuild **`underwriting-copilot.tar.gz`** only (avoiding `pack-studio-copilot`), confirm it passes the tar audit (`<= 64 MiB`), and confirm `git diff` shows zero prompt or `config.json` changes in `claims-copilot` or `finserv-copilot`.



---

**Live acceptance check once uploaded:** Open a fresh chat (`/clear`) in `underwriting-copilot` and run `process 9104`. Success is one parallel fan-out (`risk-engineering-specialist` + `senior-underwriter`), one `underwriting-review-agent` delegation executing `write_data_enrichment_request` (`provider_type: "INSPECTION"` inside `event_json`) followed immediately by `write_referral_queue`, zero CEL guessing, zero retries, and both `data_enrichment_request` and `referral_queue` populated.