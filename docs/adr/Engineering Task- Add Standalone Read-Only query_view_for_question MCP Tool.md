### Engineering Task (Locked): Standalone Read-Only `query_view_for_question` MCP Tool & Claims View-Q&A Exemplars (Option 2)

#### Goal

Allow adjusters to ask targeted natural-language factual questions about a named claim (e.g., *"Were there injuries on claim 999200?"* while that claim is still parked on `R2.0` `CollectIncidentReportNumber`, or *"What happened in the accident on claim 401?"*) and receive an answer from the matching allow-listed specialist read view in **1 MCP tool call**—without triggering `intake_and_route`, delegating to a subagent, writing tasks/audit rows, advancing playbook state, or exposing `get_claim_spine` / `get_claim_routing_signals`.

#### Scope & Hard Invariants

* **Inspect first (read-only, before editing):**
1. `packs/claims/exemplars.yaml` and the TF-IDF cosine / `pre_router` loader in `packages/entry-ops-core` (confirm exact YAML structure, default `threshold` / `margin`, and how `pre_route_text` parses top-level keys).
2. `mcp_tools/pack-authoring-mcp/src/pack_authoring_mcp/validate.py` (`R-OPT-01` and `R-BND-01` checks on `exemplars.yaml`).
3. `packs/claims/pack.yaml` (`graph.derived_cel`, specifically `has_police_report || police_report_id != ''` and related ID-driven derivations), `packs/claims/catalog/catalog.yaml`, and the live claims read handlers (`get_bi_view`, `get_pd_view`, `get_subrogation_view`, `get_litigation_view`, `get_deny_view`—under `packs/claims/handlers/` or `mcp_tools/entry-ops-mcp/src/iceberg_mcp_server_claims/`, wherever located on this branch) to record their **exact** returned dict keys and row column names (including `listed_on_policy` on `get_deny_view` and `subrogation_cases` on `get_subrogation_view`).
4. `mcp_tools/entry-ops-mcp/src/entry_ops_mcp/stub_fixtures/claims/` to confirm the exact contents of existing stub files (`get_claim_spine/{401,402}.json`, `get_claim_routing_signals/{401,402}.json`, `get_subrogation_view/401.json`, `get_litigation_view/402.json`, `list_adjuster_open_claims/4.json`).
5. `mcp_tools/entry-ops-mcp/src/entry_ops_mcp/intake.py` and `server.py` (copy `intake_and_route`'s exact `entry_id: str | int` typing/coercion and `pack.intake` lookup), plus `mcp_tools/entry-ops-mcp/manifest.json`.
6. `agent_bundles/claims-copilot/config.json`, `agent_bundles/claims-copilot/AGENTS.md`, `agent_bundles/claims-copilot/skills/claims/SKILL.md`, `agent_bundles/claims-copilot/skills/fnol/SKILL.md`, and `tests/test_bundle_routing_guards.py`.


* **Edit:**
* `packs/claims/exemplars.yaml`
* `packages/entry-ops-core/src/entry_ops_core/...` **only if** needed to expose a Trino-free TF-IDF `view_qa` helper or keep `pre_route_text` ignoring `view_qa_*` keys
* `mcp_tools/pack-authoring-mcp/src/pack_authoring_mcp/validate.py` **only if** `R-OPT-01` needs an additive check for `view_qa_exemplars`
* `mcp_tools/entry-ops-mcp/src/entry_ops_mcp/view_qa.py` (new module) + `server.py` (+ `manifest.json` only if tools are enumerated statically there)
* `mcp_tools/entry-ops-mcp/src/entry_ops_mcp/stub_fixtures/claims/` (add **only** new missing stub files listed in Workstream 2.4; do **not** modify any existing `401.json`, `402.json`, or `4.json` stub files)
* `agent_bundles/claims-copilot/config.json`
* `agent_bundles/claims-copilot/AGENTS.md`
* `agent_bundles/claims-copilot/skills/claims/SKILL.md` and `agent_bundles/claims-copilot/skills/fnol/SKILL.md`
* `mcp_tools/entry-ops-mcp/tests/test_query_view_for_question.py` (new) + `tests/test_bundle_routing_guards.py` (if it asserts a closed Orchestrator tool/permission set)


* **Do NOT edit:**
* Existing stub fixture files (`get_claim_spine/{401,402}.json`, `get_claim_routing_signals/{401,402}.json`, `get_subrogation_view/401.json`, `get_litigation_view/402.json`, `list_adjuster_open_claims/4.json`)
* `packs/claims/playbook/playbook.yaml`, `packs/claims/pack.yaml`, `packs/claims/catalog/catalog.yaml`, or other packs (`fnol`, `fnol_voice`, `underwriting`, `retirement_distributions`, `retirement_rollovers`)
* Any `agent_bundles/*/agents/*.md` specialist files (keep all 22 operational subagent frontmatter descriptions keyword-free)
* Prompts or `config.json` in `underwriting-copilot`, `finserv-copilot`, `fnol-voice-copilot`, or `pack-studio-copilot`
* `packages/entry-ops-core` Trino-free contract (no module-level `trino` or `entry_ops_mcp` imports)
* Unrelated dirty files already on the branch (do not stash or revert them)



---

#### Workstream 1: Declarative `view_qa_exemplars` in `packs/claims/exemplars.yaml`

1. Preserve all existing `exemplars.yaml` keys and phrases untouched so `pre_route_text("claims", ...)` behavior and return payloads remain byte-for-byte identical.
2. Add a `view_qa_exemplars:` mapping covering the 5 claims specialist read views, plus explicit `view_qa_threshold` / `view_qa_margin` floats if the default pre-router cutoffs miss short factual questions (such as *"Were there injuries on claim 401?"* or *"Is there a subrogation case on claim 401?"*) while rejecting non-topic workflow prompts (*"Please process claim 401"*, *"hello"*). Do **NOT** include `coworker:` inside `view_qa_exemplars` (Option 2 does not delegate, avoiding `R-BND-01` coupling):
* `BI_VIEW_QA`:
* `view_label: get_bi_view`
* `phrases`: bodily injury questions (*"were there injuries"*, *"was anyone hurt or injured"*, *"bodily injury details or severity"*, *"body region injured"*, *"was an ambulance used or hospitalization required"*, *"medical treatment start or end dates"*, *"injury description"*)


* `PD_VIEW_QA`:
* `view_label: get_pd_view`
* `strip_fields: ["to_phone"]`
* `phrases`: accident / police / fault questions (*"what happened in the accident"*, *"police report narrative summary"*, *"police report number date or agency"*, *"was a citation issued on the police report"*, *"who was at fault or fault determination percentage"*, *"fault basis code or fault notes"*, *"incident report number on file"*)


* `SUBRO_VIEW_QA`:
* `view_label: get_subrogation_view`
* `phrases`: subrogation case questions (*"is there a subrogation case"*, *"subrogation case status"*, *"subrogation demand amount or recovered amount"*, *"subrogation statute of limitations date"*, *"when was the subrogation case opened or closed"*)


* `LITIGATION_VIEW_QA`:
* `view_label: get_litigation_view`
* `phrases`: lawsuit / litigation questions (*"lawsuit or litigation status"*, *"docket number or court venue"*, *"when was the lawsuit filed or served"*, *"litigation demand amount"*)


* `DENY_VIEW_QA`:
* `view_label: get_deny_view`
* `phrases`: coverage / operator exclusion questions (*"driver license status or impairment flag"*, *"was the insured operator excluded or listed on the policy"*, *"was the insured driver cited"*, *"policy effective expiration or cancellation dates"*)




3. Verify loader & validator compatibility:
* Ensure `pre_route_text` ignores `view_qa_exemplars` / `view_qa_*` keys instead of treating them as unstructured routing classes.
* Ensure `pack_authoring_mcp.validate.validate_pack_draft(Path("packs/claims"))` returns `valid: True` (if `R-OPT-01` parses `exemplars.yaml`, validate that any declared `view_qa_exemplars.*.view_label` exists under `catalog.yaml` `reads:` and is not in `{intake.spine_label, intake.signals_label, intake.queue_label, "get_schema"}`, skipping cleanly when `view_qa_exemplars` is absent).



---

#### Workstream 2: `query_view_for_question` MCP Tool & Additive Stub Fixtures (`mcp_tools/entry-ops-mcp`)

1. **FastMCP Tool Registration (`server.py`, plus `manifest.json` if tools are listed statically):**
* Match `intake_and_route`'s `entry_id: str | int` signature so Agent Studio callers passing either `"401"` or `401` succeed:
```python
def query_view_for_question(
    pack_id: str,
    entry_type: str,
    entry_id: str | int,
    question: str,
) -> dict:

```


* Annotations: `readOnlyHint=True`, `destructiveHint=False`, `idempotentHint=True`.
* Description: `"Answer a factual question about an entry using an allow-listed read-only view. Does not change workflow state."`


2. **Fail-Closed Validation & Security Guards (`entry_ops_mcp/view_qa.py`):**
* Coerce and validate inputs:
* Reject `isinstance(entry_id, bool)` (`{"ok": False, "error": "entry_id is required"}`) before `str(entry_id).strip()`.
* Reject empty or whitespace-only `pack_id`, `entry_type`, coerced `entry_id_str`, or `question` with `{"ok": False, "error": "..."}`.


* Load `pack = load_pack(pack_id)` (fail closed with `{"ok": False, "error": ...}` if unknown) and reject mismatched `entry_type != pack.entry_type`.
* Load `packs/<pack_id>/exemplars.yaml` via `resolve_pack(pack_id)`. If the file is missing or `view_qa_exemplars` is absent/empty (such as `fnol`, `underwriting`, `retirement_distributions`, `retirement_rollovers`), return without touching Trino:
```json
{
  "ok": true,
  "mode": "view_qa",
  "workflow_state_unchanged": true,
  "supported": false,
  "needs_clarification": true,
  "reason": "no_view_qa_exemplars_for_pack",
  "pack_id": "fnol",
  "entry_type": "fnol",
  "entry_id": "88"
}

```


* **Hard `view_label` allow-list (using `pack.intake`, enforced before any query runs):**
* Load `packs/<pack_id>/catalog/catalog.yaml` (`reads = catalog.get("reads") or {}`).
* Compute blocked labels from `pack.intake`:
```python
intake_cfg = pack.intake if isinstance(pack.intake, dict) else {}
blocked_labels = {
    intake_cfg.get("spine_label"),
    intake_cfg.get("signals_label"),
    intake_cfg.get("queue_label"),
    "get_schema",
} - {None, ""}

```


* Reject (`{"ok": False, "error": ...}`) if `view_label not in reads` or `view_label in blocked_labels`. `get_claim_spine`, `get_claim_routing_signals`, `list_adjuster_open_claims`, `get_schema`, and all `writes:` labels must remain unreachable.




3. **Deterministic TF-IDF Cosine Scoring, Stub Seam & `has_records` Calculation:**
* Score `question` against `view_qa_exemplars` using the existing pure-Python TF-IDF cosine implementation from `entry_ops_core` (reading `view_qa_threshold` / `view_qa_margin` from `exemplars.yaml` when present, falling back to sensible defaults).
* When `top_score < threshold` or `(top_score - second_score) < margin` (including workflow commands like `"Please process claim 401"` or `"hello"`), do **not** touch Trino and return:
```json
{
  "ok": true,
  "mode": "view_qa",
  "workflow_state_unchanged": true,
  "needs_clarification": true,
  "pack_id": "claims",
  "entry_type": "claim",
  "entry_id": "401",
  "available_topics": ["BI_VIEW_QA", "PD_VIEW_QA", "SUBRO_VIEW_QA", "LITIGATION_VIEW_QA", "DENY_VIEW_QA"],
  "confidence": 0.12,
  "margin": 0.03
}

```


* On a valid match, execute the query **through `named_catalog_mcp.server.run_named_query`** (`pack_id=pack_id, op="query", label=view_label, entry_id=entry_id_str, entry_type=entry_type`) — **do NOT call `named_catalog.execute()` directly**, so `TRINO_STUB_MODE=1` serves `stub_fixtures/` without opening Trino.
* If `run_named_query` returns `ok is False` or an `"error"` key, propagate `{"ok": False, "error": ..., "pack_id": pack_id, "entry_id": entry_id_str, "view_label": view_label}`.
* Recursively strip `_LEAK_KEYS` (`spine`, `signals`, `artifact_path`) and any keys listed in the matched exemplar's `strip_fields` (e.g., `"to_phone"` inside `last_sms` on `get_pd_view`) from a deep copy of the result (`view_data`).
* **Compute `has_records: bool` over non-envelope fields of `view_data`** (ignoring top-level envelope keys `claim_id`, `case_id`, `fnol_id`, `submission_id`, `entry_id`, `database`, `named_op`, `named_op_kind`, `ok`, `stub`, `fixture`):
* **Stub-compatibility pre-case subrogation check:** Live `get_subrogation_view` (and `get_subrogation_view/999403.json`) returns `subrogation_cases: [...]`, which follows the standard list rule below, whereas untouched stub `get_subrogation_view/401.json` has shape `{"claim_id": 401, "subrogation": {"has_subrogation_case": false, "paid_loss_amount": 600.0, "deductible_amount": 250.0, "adverse_fault_percent": 50.0, "fault_basis_code": "POLICE_REPORT"}}`. When evaluating any dict `d`, if `d.get("has_subrogation_case") is False`, treat `d` as **empty (`False`)** so sibling pre-case amounts do not register as a `subrogation_case` record (while keeping `view_data["subrogation"]` intact in the returned payload).
* Otherwise evaluate recursively:
* `None`, `""` (or whitespace-only `str`), `[]`, `{}` → empty (`False`) (so live empty collections like `subrogation_cases: []`, `injuries: []`, and `police_reports: []` return `False`).
* `bool`: `True` → `True`; `False` → `False`.
* `int` / `float` (excluding `bool`) or non-whitespace `str` → `True`.
* `list` → `True` if any element is non-empty; `dict` → `False` if `d.get("has_subrogation_case") is False`, otherwise `True` if any value is non-empty.




* Return payload on match (attach `"caveat"` **only** when `has_records` is `False`; omit `"caveat"` when `has_records` is `True`), returning `entry_id` coerced as string `entry_id_str`:
```json
{
  "ok": true,
  "mode": "view_qa",
  "workflow_state_unchanged": true,
  "pack_id": "claims",
  "entry_type": "claim",
  "entry_id": "401",
  "matched_intent": "BI_VIEW_QA",
  "confidence": 0.78,
  "margin": 0.41,
  "view_label": "get_bi_view",
  "has_records": false,
  "view_data": { "...": "..." },
  "caveat": "No records are currently on file in this view; this does not rule out facts not yet collected."
}

```




4. **Additive Stub Fixtures (`mcp_tools/entry-ops-mcp/src/entry_ops_mcp/stub_fixtures/claims/`):**
* **Leave all existing stub files untouched** (`get_claim_spine/{401,402}.json`, `get_claim_routing_signals/{401,402}.json`, `get_subrogation_view/401.json`, `get_litigation_view/402.json`, `list_adjuster_open_claims/4.json`).
* Inspect the live claims view handlers first so every new JSON file below uses the **exact** envelope keys and column names returned by the live handler:
* **Claim `401` missing read views** (add only files that do not already exist):
* `get_bi_view/401.json`: live `get_bi_view` envelope with an empty injury list (`has_records: False`).
* `get_pd_view/401.json`: live `get_pd_view` envelope with `incident_report_number: "SPD-25-11887"`, `last_sms` containing `"to_phone": "+1-555-0101"` (to test `strip_fields`), `police_reports` containing `SPD-25-11887` (`agency_name: "Springfield Police Department"`, `report_date: "2025-06-15"`, `report_datetime: "2025-06-15 18:10:00"`, `citation_issued_indicator: true`, `narrative_summary: "Unit 2 cited for failure to reduce speed; rear-end collision."`, `created_at: "2025-06-16 08:00:00"`), and `fault_determinations` (`50%` adverse fault).
* `get_deny_view/401.json`: live `get_deny_view` envelope using the **exact** live handler field names—specifically `listed_on_policy: true` (**NOT** `on_policy`), `is_excluded_driver: false`, `was_cited_indicator: false`, `impairment_suspected_indicator: false`, `license_status_code: "VALID"`, plus active policy `PA-1001` dates/status and police summary keys matching `get_deny_view`.


* **Synthetic Claim `999200` (proves the motivating PD-work-state + populated-BI-view scenario in both pytest and Gate B):**
* `get_claim_spine/999200.json`: copy from `get_claim_spine/401.json`, updating `claim_id` to `999200` (and `claim_number`, e.g., `"CLM-999200"`), keeping the complete policy/vehicle/coverage triangle (`policy_id`, `insurable_object_id`, `policy_covers_vehicle: true`, coverage fields), `claim_status_code: "OPEN"`, `litigation_indicator: false`, and the assigned `ADJUSTER` party role in `roles` (so `R0.1`, `R0.4`, and `R2.3` evaluate to `did_not_apply`), and setting **`subrogation_indicator: false`**.
* `get_claim_routing_signals/999200.json`: copy from `get_claim_routing_signals/401.json`, updating `claim_id` to `999200`, and **clear both ID fields alongside the boolean flags** inside `signals`:
* **Remove/omit `police_report_id` (or set to `""`; do NOT keep `5301`)** and set `has_police_report: false` — `packs/claims/pack.yaml` derives `has_police_report` via `has_police_report || police_report_id != ''`, so keeping `5301` would treat the police report as on file and advance routing to `R2.2` `DetermineFault` instead of `R2.0` `CollectIncidentReportNumber`.
* **Remove/omit `fault_determination_id` (or set to `""`; do NOT keep `5401`)** and set `has_fault_determination: false`.
* Set `incident_report_number: ""` (and `has_incident_report_number: false` if present in `401.json`), `has_collect_incident_sms: false`, and `has_subrogation_case: false` (with any `subrogation_case_id` omitted or `""`).
* Keep `insured_operators: []` and `injury_ids: []` unchanged from the `401` copy (do **not** invent operator rows; `R2.0` wins ahead of BI probes while the populated injury record lives on `get_bi_view/999200.json`).


* `get_bi_view/999200.json`: live `get_bi_view` envelope with **1 populated injury row** using live lake vocabulary (`injury_severity_code: "MODERATE"`, `body_region_code: "NECK"`, `injury_description: "Whiplash and cervical strain reported by driver"`, `treatment_start_date: "2026-01-16"`, `treatment_end_date: null`, `ambulance_used_indicator: false`, `hospitalization_indicator: false`, `created_at: "2026-01-16 10:30:00"`).
* `get_pd_view/999200.json`: live `get_pd_view` envelope with empty `incident_report_number` (`""` or `null` matching handler), `last_sms: null`, `police_reports: []`, `fault_determinations: []`.


* **Synthetic Claim `999403` (populated subrogation view for demand/recovery Q&A):**
* `get_subrogation_view/999403.json`: live `get_subrogation_view` envelope with 1 `subrogation_cases` row (`subrogation_status_code: "DEMANDED"`, `demand_amount: "4200.00"`, `recovered_amount: "0.00"`, `currency_code: "USD"`, `opened_date: "2026-02-01"`, `closed_date: null`, `statute_limitations_date: "2028-01-15"`, `created_at: "2026-02-01 09:00:00"`).







---

#### Workstream 3: Conflict-Free `claims-copilot` Prompt Paths, Skills & Guard Tests

1. **`agent_bundles/claims-copilot/config.json`:**
* Add `"query_view_for_question"` to `mcpServers[0].tools`.
* Add `{"action": "allow", "tool": "entry-ops-mcp__query_view_for_question"}` to `permissions`.
* Keep all existing tools, `user_config`, `egressRules`, and permissions unchanged.


2. **Reconcile `agent_bundles/claims-copilot/AGENTS.md` in place (give every turn type ONE unambiguous path):**
* Add `entry-ops-mcp__query_view_for_question` to the Orchestrator's tool table/list (keep `run_named_query`, `run_named_write`, and `record_audit_event` off the Orchestrator; do **not** introduce `call_brokered_tool` terminology if the file uses `entry-ops-mcp__*` names).
* **Edit the existing named-ID / `"Call one tool"` dispatch instructions in place** (do not leave a stale sentence saying every named ID calls only `intake_and_route`) so the Orchestrator follows this exact mutually exclusive dispatch order:
1. **Open-Checkpoint STOP & Step 1 Checkpoint Reply (highest precedence):**
* Keep the Open-Checkpoint STOP rule above Step 1 unchanged: whenever `intake_and_route` or `record_checkpoint_and_route` returns a non-empty `checkpoint_prompt`, present `**Team Precedent (informational only)**` (when `checkpoint_precedent` is non-empty, copied byte-for-byte), delegate to `coworker` for neutral gate presentation, and **END THE TURN immediately** (do not call any further tool in that turn—even on a compound prompt).
* On a subsequent user turn answering an open checkpoint (`PURSUE`, `WAIVE`, or `subro_override_reason`) or issuing an explicit direct checkpoint command (e.g., *"Waive subrogation on claim 405"*), call `entry-ops-mcp__record_checkpoint_and_route` once.


2. **Named FNOL Notice (`pack_id="fnol"`, `entry_type="fnol"`):**
* `fnol` has no read-only specialist view Q&A labels. Any turn naming an FNOL ID (e.g., `88` or `FNOL-2026-00088`) calls **one** router tool: `entry-ops-mcp__intake_and_route(pack_id="fnol", entry_type="fnol", entry_id=...)`. Do not call `query_view_for_question` for `fnol`.


3. **Pure Factual Question on a Named Claim (`pack_id="claims"`, `entry_type="claim"`):**
* When the user names a claim ID (or asks a follow-up question about the claim ID already active in chat) and asks **only** a factual record question—with **no** request to process, route, triage, advance workflow, record a checkpoint, or draft/send correspondence—examples (every standalone example carries a claim ID):
* *"Were there injuries on claim 999200?"*
* *"What happened in the accident on claim 401?"*
* *"Was a citation issued on the police report for claim 401?"*
* *"What is the docket number and litigation status on claim 402?"*
* *"Is there a subrogation case on claim 401?"* / *"What is the subrogation demand amount on claim 999403?"*


* If the needed view rows are **already** present in this conversation's history, answer directly from conversation context with **zero** tool calls.
* Otherwise call **one tool**: `entry-ops-mcp__query_view_for_question(pack_id="claims", entry_type="claim", entry_id=<id>, question=<question>)`. Answer directly from `view_data` and end the turn—do **not** call `intake_and_route` and do **not** call `task`.


4. **Claim Workflow Process / Status / Next-Step Turn (`pack_id="claims"`, `entry_type="claim"`):**
* Examples: *"Please process claim 401."*, *"Please process claim 999200."*, *"Route claim 402"*, *"What's the next step on claim 401?"*.
* Call **one** initial router tool—`entry-ops-mcp__intake_and_route`—and follow its route (checkpoint STOP, null-coworker `routing_summary`, or one 2-arg `task` call).


5. **Compound Claim Process + Factual Question Turn (e.g., *"Process claim 999200 and tell me if there were injuries"*):**
* Call `entry-ops-mcp__intake_and_route` **first**.
* If `intake_and_route` returns a non-empty `checkpoint_prompt`, **Open-Checkpoint STOP wins**: present the checkpoint gate and **END THE TURN immediately** without calling `query_view_for_question` (note in one line that the factual question can be answered once the checkpoint is resolved or if asked standalone).
* Otherwise complete the routed specialist `task` (when `coworker` is set). If that specialist's output does not already cover the factual question, call `entry-ops-mcp__query_view_for_question` once before replying.


6. **No Entry ID in Turn or Chat History:**
* Adjuster queue request → `entry-ops-mcp__list_open_entries`.
* Unstructured narrative with no claim/FNOL ID → `entry-ops-mcp__pre_route_text` and ask the user for the claim or FNOL ID.


7. **User-Requested Letter / Email / SMS:**
* Unchanged (`claims-messages` + `save_entry_artifact` + `send_email_message` / `send_sms_message` only when explicitly requested by the user).




* **Cold-start hint update:** Update the fresh-entry cold-start hint in place so on a fresh claim/FNOL ID turn the Orchestrator calls `intake_and_route` (for process/status/FNOL) or `query_view_for_question` (for pure claim factual Q&A) directly without loading skills first or browsing `/bundles`.
* **Empty-view honesty & PD fidelity:** When `query_view_for_question` returns `has_records: false` / `caveat`, state that **no records are currently on file** in that view (e.g., no injury records on file yet, or no subrogation case opened yet; do not claim *"no one was injured"* when records may not be collected yet). On `get_pd_view`, preserve all returned `police_reports` fields (`report_number`, `agency_name`, `report_date`, `report_datetime`, `citation_issued_indicator`, `narrative_summary` verbatim, `created_at`) and do not conflate `police_report.citation_issued_indicator` with an insured-operator citation (`R5.2` uses `loss_driver.was_cited_indicator`).
* **Preserve verbatim:** Step 5 delegation fields inside `description`, strict 2-arg `task` (`description` + `subagent_type` without `.md`), `**Team Precedent (informational only)**` byte-for-byte rule, `user_requested` messaging gates, and the exact `Never call `task` unless `intake_and_route` or `record_checkpoint_and_route` ` guard sentence required by `tests/test_bundle_routing_guards.py`.


3. **Align `skills/claims/SKILL.md` & `skills/fnol/SKILL.md` (preserving `test_bundle_routing_guards.py` invariants):**
* In `agent_bundles/claims-copilot/skills/claims/SKILL.md`:
* Keep YAML frontmatter at byte 0, keep the literal string `intake_and_route`, and include **zero** specialist coworker names (`PD Claims Agent`, `BI Claims Agent`, `FNOL Voice Agent`, etc.).
* Update the body so it matches `AGENTS.md`: auto claims use `pack_id="claims"` and `entry_type="claim"`; workflow processing/status turns call `intake_and_route` first (and delegate only when `intake_and_route` or `record_checkpoint_and_route` returns a `coworker`), whereas pure read-only factual questions on a named claim call `query_view_for_question` with no delegation.


* In `agent_bundles/claims-copilot/skills/fnol/SKILL.md`:
* Keep YAML frontmatter at byte 0, keep `intake_and_route`, include **zero** specialist names, and note in one sentence that `fnol` (`pack_id="fnol"`, `entry_type="fnol"`) routes named notices through `intake_and_route` (no `query_view_for_question` views).




4. **`tests/test_bundle_routing_guards.py`:**
* If `test_bundle_routing_guards.py` asserts a closed set of allowed tools/permissions for `claims-copilot`, add `entry-ops-mcp__query_view_for_question` (`"allow"`). Keep `run_named_query`, `run_named_write`, and `record_audit_event` forbidden on all Orchestrators, and keep all `SKILL.md` count/frontmatter/specialist-ban checks passing.



---

#### Workstream 4: Verification & Bundle Rebuild (Gate A)

1. Record fresh **before** pytest counts, then add unit tests in `mcp_tools/entry-ops-mcp/tests/test_query_view_for_question.py` (using `reset_stub_state()` and `TRINO_STUB_MODE=1`) covering:
* **Motivating PD-state + populated BI Q&A (`999200`):**
* `query_view_for_question("claims", "claim", 999200, "Were there injuries on claim 999200?")` (passing integer `999200` to verify `str | int` coercion) → `ok: True`, `entry_id == "999200"`, `matched_intent == "BI_VIEW_QA"`, `view_label == "get_bi_view"`, `workflow_state_unchanged: True`, `has_records: True`, `"caveat" not in res`, and `NECK` / `Whiplash` present in `view_data`.
* Immediately calling `intake_and_route("claims", "claim", "999200")` afterward returns `validation["valid"] is True` and routes to `next_step == "CollectIncidentReportNumber"` (`probe_id == "R2.0"`, `coworker == "PD Claims Agent"`—not `R2.2` `DetermineFault`), proving `police_report_id` / `fault_determination_id` were cleared and workflow state stayed untouched.


* **Empty BI view (`401`):**
* `query_view_for_question("claims", "claim", "401", "Were there injuries on claim 401?")` → `BI_VIEW_QA` / `get_bi_view`, `has_records: False`, `"caveat"` present, and `intake_and_route("claims", "claim", "401")` still routes to `RequestSubroDecision` (`R4.1a`).


* **PD narrative + `strip_fields` (`401`):**
* `"What happened in the accident on claim 401?"` → `PD_VIEW_QA` / `get_pd_view`, `has_records: True`, `SPD-25-11887` and `narrative_summary` present, and `"to_phone"` recursively stripped from `view_data`.


* **Existing litigation stub shape (`402`, untouched fixture):**
* `"What is the docket number and litigation status on claim 402?"` → `LITIGATION_VIEW_QA` / `get_litigation_view`, `has_records: True`, `view_data["litigation"]["docket_number"] == "2025-CV-4412"`, and `view_data["litigation"]["litigation_status_code"] == "IN_DISCOVERY"`.


* **Subrogation untouched pre-case stub (`401`) vs. populated case stub (`999403`):**
* `"Is there a subrogation case on claim 401?"` on `"401"` → `SUBRO_VIEW_QA` / `get_subrogation_view`, `view_data["subrogation"]["has_subrogation_case"] is False`, `view_data["subrogation"]["paid_loss_amount"] == 600.0`, `has_records: False`, `"caveat"` present.
* `"What is the subrogation demand amount on claim 999403?"` on `"999403"` → `SUBRO_VIEW_QA` / `get_subrogation_view`, `has_records: True`, `"caveat"` absent, `"4200.00"` and `"DEMANDED"` present.


* **Deny view handler-field parity (`401`):**
* `"Was the insured operator excluded or listed on the policy on claim 401?"` → `DENY_VIEW_QA` / `get_deny_view`, `has_records: True`, `listed_on_policy` key present (and no `on_policy` key).


* **Low-confidence / workflow commands:**
* `"Please process claim 401"` and `"hello"` → `needs_clarification: True` with zero catalog reads executed.


* **Unsupported packs (`fnol` and `underwriting`):**
* `query_view_for_question("fnol", "fnol", "88", "Were there injuries?")` and `query_view_for_question("underwriting", "submission", "9104", "What is the TIV?")` → `ok: True`, `supported: False`, `reason == "no_view_qa_exemplars_for_pack"`, zero catalog reads.


* **Fail-closed guards:**
* Mismatched `(pack_id="claims", entry_type="fnol")`, `entry_id=True` (`bool`), `entry_id=""`, blank `question`, and synthetic/monkeypatched `view_qa_exemplars` pointing at `get_claim_spine`, `get_claim_routing_signals`, `list_adjuster_open_claims`, `get_schema`, or `create_pd_task` each return `ok: False` without executing any query.


* **Regression checks:**
* Existing `get_litigation_view` (`402`) and `get_subrogation_view` (`401`) stub tests still pass unchanged.
* `pre_route_text("claims", ...)` unchanged.
* `pack_authoring_mcp.validate.validate_pack_draft(Path("packs/claims"))` returns `valid: True`.




2. Run all affected test suites and report exact before/after pass counts:
```bash
cd packages/entry-ops-core && PYTHONPATH=src python3 -m pytest
cd mcp_tools/entry-ops-mcp && PYTHONPATH=src:../../packages/entry-ops-core/src python3 -m pytest
cd mcp_tools/pack-authoring-mcp && PYTHONPATH=src:../../packages/entry-ops-core/src python3 -m pytest
python3 -m pytest tests/

```


3. Rebuild all 4 operational bundles (which vendor `entry-ops-mcp`):
```bash
python3 scripts/build_awc_bundles.py --bundle claims-copilot
python3 scripts/build_awc_bundles.py --bundle underwriting-copilot
python3 scripts/build_awc_bundles.py --bundle finserv-copilot
python3 scripts/build_awc_bundles.py --bundle fnol-voice-copilot

```


If `packages/entry-ops-core` or `mcp_tools/pack-authoring-mcp` was also edited **and** `agent_bundles/pack-studio-copilot/AGENTS.md` is present on disk, also run:
```bash
python3 scripts/build_awc_bundles.py --bundle pack-studio-copilot

```


Confirm every rebuilt archive passes `_audit_archive` and stays `<= 64 MiB`.
4. Report exact `git status` and a scoped `git diff` summary for the files modified by this task, confirming existing `401`/`402`/`4` stub JSON files were untouched.

---

#### Gate B — Manual Agent Studio Verification (Separate From Code Complete)

##### Gate B1 — Deterministic Stub Smoke (`trino_stub_mode = 1`, Required)

Upload rebuilt `agent_bundles/claims-copilot.tar.gz` as a fresh draft (delete prior draft, click **Edit → Validate**, disable Deep Agents `general-purpose` subagent, set `trino_stub_mode = 1` in Harness **Keys**; set `trino_host` and `knox_jwt` to `stub` if unset keys block broker startup). The rebuilt bundle packages the additive stub fixtures (`999200`, `999403`, and `401` BI/PD/deny views) alongside untouched `401`/`402`:

1. **PD-work-state injury Q&A (motivating case — `999200`, fresh chat):**
* Send `Were there injuries on claim 999200?`
* Confirm **only** `query_view_for_question` runs (`BI_VIEW_QA` → `get_bi_view`, `has_records: true`), returning the `NECK` / whiplash injury record with **zero** `intake_and_route`, `task`, or SMS/PD writes.


2. **Verify `999200` workflow state stayed on `R2.0` (same or fresh chat):**
* Send `Please process claim 999200.`
* Confirm `intake_and_route` routes to `CollectIncidentReportNumber` (`R2.0`, not `DetermineFault`) and delegates via `task` to `pd-claims-agent`, which reads `get_pd_view` (`999200`) and executes `run_named_write` (`create_pd_task`, returning `{ok: true, stub: true, ...}`).


3. **Empty BI view honesty (`401`, fresh chat):**
* Send `Were there injuries on claim 401?`
* Confirm `query_view_for_question` runs alone (`has_records: false`) and states that no injury records are currently on file.


4. **PD accident narrative + phone redaction (`401`, fresh chat):**
* Send `What happened in the accident on claim 401?`
* Confirm `query_view_for_question` hits `get_pd_view`, reports `SPD-25-11887` and `"Unit 2 cited for failure to reduce speed; rear-end collision."`, and `to_phone` is absent from tool output.


5. **Litigation & subrogation Q&A (`402`, `401`, and `999403`, fresh chat):**
* Send `What is the docket number and litigation status on claim 402?` → returns `2025-CV-4412` and `IN_DISCOVERY` via `query_view_for_question`.
* Send `Is there a subrogation case on claim 401?` → `query_view_for_question` returns `has_records: false` (`has_subrogation_case: false`) and reports no subrogation case is on file.
* Send `What is the subrogation demand amount on claim 999403?` → returns `$4,200.00` (`DEMANDED`) via `query_view_for_question`.


6. **Stub `401` workflow + compound checkpoint precedence (fresh chat):**
* Send `Process claim 401 and tell me if there were injuries.`
* Confirm `intake_and_route` hits `R4.1a` (`RequestSubroDecision`) and **Open-Checkpoint STOP wins**: presents `**Team Precedent (informational only)**` + the six `$425.00` figures + `PURSUE`/`WAIVE` prompt and stops immediately without calling `query_view_for_question` or `record_checkpoint_and_route`.


7. **FNOL boundary (`88`, fresh chat):**
* Send `Please process FNOL 88.`
* Confirm `intake_and_route(pack_id="fnol", entry_type="fnol", entry_id="88")` runs (not `query_view_for_question`).



##### Gate B2 — Optional Live Trino Smoke (`trino_stub_mode = 0`)

With `trino_stub_mode = 0` and valid `trino_host` + `knox_jwt`:

1. Send `What is the docket number and court venue on claim 402?` → `query_view_for_question` reads live `get_litigation_view` (`2025-CV-4412`, `Sangamon County Circuit Court`) with zero `litigation_task` inserts.
2. Send `Were there injuries on claim 401?` → `query_view_for_question` reads live `get_bi_view` with zero `pd_task` / audit writes. *(Note: live `"Please process claim 401."` depends on the current lake snapshot—full seed `401` with police report, fault, subrogation case `8801`, and recovery `8901` typically routes to `R1.4` `PdClaimsReview`, whereas a reset demo snapshot routes to its active `R2.*` gap.)*