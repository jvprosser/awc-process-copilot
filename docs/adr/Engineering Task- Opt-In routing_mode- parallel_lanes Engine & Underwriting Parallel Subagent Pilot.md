---

### Engineering Task (Final / Locked): Opt-In `routing_mode: parallel_lanes` Engine, Underwriting Specialist Handlers & 2-Lane Parallel Subagent Pilot

#### Scope & Invariants

Add a generalized, opt-in `routing_mode: parallel_lanes` routing engine to `packages/entry-ops-core`, add the three missing underwriting specialist Python read handlers (`get_intake_view`, `get_risk_engineering_view`, `get_rating_view`) to `packs/underwriting` and `mcp_tools/entry-ops-mcp`, and pilot 2-lane parallel ephemeral subagent fan-out (`risk_engineering` + `senior_uw`) in **`agent_bundles/underwriting-copilot`**.

* **Zero impact on serialized packs:** `routing_mode` defaults to `first_match` when omitted. Do **not** add a `routing_mode` key to the route dict on the `first_match` path (keep output byte-for-byte identical). Do **not** edit prompts, playbooks, or `config.json` in `packs/claims/`, `packs/fnol/`, `packs/retirement_distributions/`, `packs/retirement_rollovers/`, `agent_bundles/claims-copilot/`, or `agent_bundles/finserv-copilot/` (note: rebuilding bundles will legitimately update `vendor/entry-ops-core/` inside all three bundles).
* **Preserve existing contracts:** `actions.<id>` stays a YAML list, absent checkpoint keys are seeded inside `route_claim` from the loaded playbook before probe evaluation, `intake_and_route` never returns raw spine/signals/`artifact_path`, and `run_named_query`/`run_named_write` stay off the Orchestrator.


* **Out of scope:** No new Trino DDL (no `CREATE VIEW`), no fake `intake`/`rating` probes, and **no** Iceberg commit-conflict retry in `trino_client.py` (deferred until parallel writes are enabled in `claims`).

---

#### Workstream 1: Core Routing Engine (`packages/entry-ops-core`)

1. **Opt-in Playbook Schema & Fail-Closed Validation:**
* Support optional top-level `routing_mode: first_match | parallel_lanes` (default `first_match`).
* When `routing_mode: parallel_lanes`, support:
* `exception_probes`: existing scored exception list (evaluated **first**).
* `blocking_priorities`: ordered list of Tier 1 global blocking probe IDs (first-match-wins).
* `lanes`: ordered mapping of `<lane_name>: [<probe_id>, ...]` (each lane evaluated independently, first-match-wins *within* the lane).


* **Fail closed (`ValueError`) at load/route time if:**
* `routing_mode` is not in `{"first_match", "parallel_lanes"}`.
* `routing_mode: parallel_lanes` is set without `lanes`, or references any probe ID missing from `probes:`.
* **Overlap / partition violation:** Any probe ID appears in more than one of `exception_probes`, `blocking_priorities`, or a single lane in `lanes`, **or** any probe listed in `priorities` is missing from that partition.
* The same `checkpoint_key` is declared with conflicting `allowed_values` anywhere across `exception_probes`, `blocking_priorities`, or `lanes`.




2. **Evaluation Order in `route_claim` when `routing_mode == "parallel_lanes"`:**
* Stop walking `priorities` directly (keep `priorities` in `playbook.yaml` so `first_match` stays unchanged).
* **Checkpoint seeding:** Seed absent `checkpoint_key` entries to `""` from the loaded playbook object before evaluating any probes.
* **Step 1 — `exception_probes` (Generic, Playbook-Driven):**
* Score all `exception_probes` first. If any exception probe hits, compute `disposition` by walking `blocking_priorities` followed by the `lanes` probes in order (first-match-wins; do not fan out).
* Read `next_step` and `coworker` from `exception_review` in the playbook (do **not** hardcode `RESOLVE_DOCUMENT_EXCEPTIONS` or `Underwriting Review Agent` in `route_claim`).
* Build the decision dict via `_decision`, set `routing_mode: "parallel_lanes"`, set `blocking_route` to that full decision dict (including `next_step`, `coworker`, `checks`, `exceptions`, `disposition`), populate all top-level compatibility fields from it, and set `active_lanes: []`.


* **Step 2 — `blocking_priorities` (Tier 1 Global Stops):**
* If no exception probe hit, walk `blocking_priorities` in order. On the first match, build the full decision dict via `_decision` (with `next_step` and `checks`, not the raw YAML action), set `routing_mode: "parallel_lanes"`, `blocking_route: <decision dict>`, `active_lanes: []`, and populate all top-level compatibility fields from `blocking_route`.


* **Step 3 — `lanes` (Tier 2 Parallel Evaluation):**
* If neither `exception_probes` nor `blocking_priorities` hit, evaluate each lane in `lanes` in declaration order (first-match-wins within each lane). For every lane that matches, build its decision via `_decision` and append a lane-route object to `active_lanes` (preserving the action's exact `coworker` string, `lane`, `probe_id`, `next_step`, `agent_role`, `write`, `task_type_code`, `allowed_tools`, `terminal`, `routing_summary`, `checkpoint_*`).
* **Top-level compatibility copy:**
* If **1 lane** matches, copy that lane's `_decision` fields (including `next_step`, `coworker`, `write`, and `checks[-1].probe_id`) onto the top-level route dict, with `routing_mode: "parallel_lanes"`, `blocking_route: null`, and `active_lanes: [<that lane>]`.
* If **2+ lanes** match, populate the top-level `_decision` fields from the **first** matched lane in `lanes` declaration order (same tie-breaker as the consolidated write), with `routing_mode: "parallel_lanes"`, `blocking_route: null`, and `active_lanes: [<all matched lanes>]`.




* **Step 4 — Fallback:**
* If no Tier 2 lane matches either, build `default_action` via `_decision` onto the top-level route dict (e.g., `HOLD_FOR_MANUAL_TRIAGE`), with `routing_mode: "parallel_lanes"`, `blocking_route: null`, and `active_lanes: []`.




3. **When `routing_mode` is omitted or `"first_match"`:**
* Execute the existing `route_claim` code path unchanged and do **not** add a `routing_mode` key to the returned dict.



---

#### Workstream 2: Underwriting Playbook Partition (`packs/underwriting/playbook/playbook.yaml`)

1. Set `routing_mode: parallel_lanes`.
2. Keep `priorities` and `exception_probes` (`P0C` through `P0T`, with `exception_review` intact) unchanged.
3. Add the exact non-overlapping Tier 1 and Tier 2 partitions (preserving all existing action `coworker` strings; do **not** add empty `intake` or `rating` lanes):
```yaml
blocking_priorities:
  - R0.1
  - P00_PROHIBITED_CLASS_CODE
  - P01_SANCTIONS_AND_OFAC_FLAG
  - P02_EXCESSIVE_LOSS_FREQUENCY
  - U0_ASSIGN_UNDERWRITER
  - P10_SIU_HIGH_RISK_TRIGGER
  - P40_ELIGIBLE_FOR_CLEAN_AUTO_BIND

lanes:
  risk_engineering:
    - P20_HIGH_TIV_REQUIRES_RISK_ENGINEERING
    - P21_COASTAL_CONVECTIVE_CAT_MODEL_MISSING
  senior_uw:
    - P30_HIGH_VALUE_OR_NON_STANDARD_CONSTRUCTION
    - P31_SUBSTANDARD_PROTECTION_CLASS

```


*(Keeping `P20` and `P21` in `risk_engineering` preserves first-match-wins between them; a TIV > $10M submission with no survey on file fires `P20` + `P30` across both lanes.)*

---

#### Workstream 3: Underwriting Specialist Read Handlers & `entry-ops-mcp`

1. **Add Three Python Read Handlers (`packs/underwriting/catalog/catalog.yaml` + `uw_tools.py` in `mcp_tools/entry-ops-mcp`):**
Follow the exact pattern of `get_senior_uw_referral_context` (Python handlers querying existing `"iceberg-base"."underwriting".*` tables—**no** `CREATE VIEW` DDL) so no specialist is ever pointed at `get_submission_spine`:
* **`get_intake_view`** (`Underwriting Intake Specialist`, Mode A blocking tasks): Submission intake completeness, missing/pending documents, broker/applicant summary, class & loss history flags.
* **`get_risk_engineering_view`** (`Risk Engineering Specialist`, Mode A & Mode B): Property/exposure schedule (SOV/locations), loss run summary, prior inspection/survey status, and hazard/wind indicators.
* **`get_rating_view`** (`Rating Specialist`, Mode A blocking tasks): Requested coverages/limits/deductibles, rating factors, and auto-bind eligibility/pricing signals.
* **`get_senior_uw_referral_context`** *(existing, unchanged)* (`Senior Underwriter`, Mode A & Mode B).


2. **Extend `intake_and_route` and `record_checkpoint_and_route` in `mcp_tools/entry-ops-mcp`:**
* When `route.get("routing_mode") == "parallel_lanes"`, pass through `routing_mode`, `blocking_route`, and `active_lanes` in the compact payload while keeping top-level compatibility fields intact.
* When `first_match`, keep the compact payload shape unchanged.
* Enforce strict payload hygiene across `blocking_route` and every item in `active_lanes`: never include raw spine, raw signals, or `artifact_path`; keep `reason_probe_ids` on the tool payload and out of user-visible text.





---

#### Workstream 4: Underwriting Copilot Bundle (`agent_bundles/underwriting-copilot`)

1. **Orchestrator (`AGENTS.md`):**
* Keep the Orchestrator's narrowed tool list unchanged (`entry-ops-mcp__intake_and_route`, `entry-ops-mcp__record_checkpoint_and_route`, `entry-ops-mcp__pre_route_text`, `entry-ops-mcp__list_open_entries`).


* **Single-turn parallel fan-out & merge workflow:**
1. Call `entry-ops-mcp__intake_and_route(pack_id="underwriting", entry_type="submission", entry_id=...)` once.


2. **If `blocking_route` is non-null:** Delegate **one** `task` call to `blocking_route.coworker` in **Blocking Mode** (so declines/holds/auto-binds execute their playbook write), or show `checkpoint_prompt`, or reply directly with `routing_summary` if `coworker` is null.
3. **If `active_lanes` is non-empty:**
* Split `active_lanes` into **delegatable lanes** (`coworker != null`) and **held lanes** (`coworker == null`).
* Issue **parallel `task` calls in a single turn**—one ephemeral subagent per delegatable lane—explicitly tagging each call as **Parallel Lane Mode** and passing *only* that lane's compact slice (`entry_id`, `lane`, `next_step`, `routing_summary`, `write`).
* **Merge:** Combine the subagents' structured lane responses into one lane-by-lane underwriting brief.
* **Consolidated write & deterministic tie-breaker:** If one or more lanes return a non-null `proposed_write` (and no blocking HITL checkpoint is open), delegate **one** consolidated write pass to `Underwriting Review Agent` (triggering at most one AWC `Ask` card). If multiple lanes propose different write labels, **the first lane in `playbook.yaml` `lanes` declaration order wins** as the executed write label, and all other lanes' findings/proposed context are folded into that write's notes/payload.
* **HITL tail:** If any held lane has a non-empty `checkpoint_prompt`, append `checkpoint_context`, `checkpoint_prompt`, and `allowed_values` at the bottom of the merged brief and stop. On the next turn, call `entry-ops-mcp__record_checkpoint_and_route` with the prior `entry_id` and `checkpoint_key`.








2. **Two-Mode Specialist Prompts (`agents/*.md`):**
* Update `underwriting-intake-specialist.md`, `risk-engineering-specialist.md`, `rating-specialist.md`, and `senior-underwriter.md` with two explicit modes and their exact permitted read handler:
* **Mode A — Blocking / Single-Route Task:** Query their permitted handler (`get_intake_view`, `get_risk_engineering_view`, `get_rating_view`, or `get_senior_uw_referral_context`) if needed and **execute the playbook's `run_named_write**` (e.g., `Underwriting Intake Specialist` executes `write_submission_decline` on `9100`/`9102`; `Rating Specialist` executes `write_quote_issuance` on `P40`).
* **Mode B — Parallel Lane Slice:** Run **read-and-propose only**. Query only their permitted handler (never `get_submission_spine`), do **not** call `run_named_write`, and return a fixed-shape brief: `lane`, `status`, `findings`, `proposed_write` (label + params, or `null`), and `open_questions`.


* Ensure `risk-engineering-specialist.md` includes `entry-ops-mcp__run_named_query` alongside `entry-ops-mcp__run_named_write`.
* Update `underwriting-review-agent.md`:
* **Single-route path** (document exceptions, OFAC, SIU): continue calling `write_audit_event`.
* **Consolidated parallel path:** execute the winning lane's write label (`write_data_enrichment_request` or `write_referral_queue`) with the merged findings from all active lanes.




3. **Rebuild Bundles:**
* Re-run `scripts/build_awc_bundles.py` and confirm `claims-copilot.tar.gz`, `underwriting-copilot.tar.gz`, and `finserv-copilot.tar.gz` build cleanly and remain `<= 64 MiB`.


* Verify `git diff` on `agent_bundles/claims-copilot` and `agent_bundles/finserv-copilot` shows zero changes to `AGENTS.md`, `agents/*.md`, or `config.json` (only expected `vendor/entry-ops-core` updates).



---

#### Workstream 5: Verification & Acceptance Criteria

Run and report exact pass/fail counts across all suites:

1. **`packages/entry-ops-core` (existing 126+ tests passing, plus new tests):**
* Omitted `routing_mode` (`first_match`) leaves claims, FNOL, and finserv route dicts byte-for-byte identical (no `routing_mode` key added).
* Fail-closed validation rejects unknown `routing_mode`, missing `lanes`, undefined probe IDs, overlapping probe IDs, probes in `priorities` missing from the partition, and conflicting `checkpoint_key` `allowed_values`.
* All existing underwriting tests pass unchanged: `test_low_ocr_confidence_routes_before_class_knockout`, `9100`, `9101`, `9102`, `9103`, `test_submission_9104_orders_survey` (both without and with survey on file), `test_submission_9105_protection_class`, `test_submission_9106_high_value_referral`, `test_wind_tier_orders_cat_model`, and `HOLD_FOR_MANUAL_TRIAGE` fallback.
* Multi-lane Tier 2 test: TIV > $10M with no survey on file fires `P20` (`risk_engineering`) + `P30` (`senior_uw`) together in `active_lanes` in playbook order, sets `blocking_route: null`, and copies `risk_engineering` (`P20`) onto the top-level `_decision` fields; also test mixed delegatable + null-coworker checkpoint lane.
* Exception + lane precedence test: bad OCR scan + high TIV/no survey returns `blocking_route` (`RESOLVE_DOCUMENT_EXCEPTIONS`, `routing_mode: "parallel_lanes"`, `active_lanes: []`) with `disposition.next_step == ORDER_RISK_ENGINEERING_SURVEY`.


2. **`mcp_tools/entry-ops-mcp` (existing 135+ tests passing, plus new tests):**
* Unit tests for `get_intake_view`, `get_risk_engineering_view`, and `get_rating_view` verifying double-quoted `"iceberg-base"."underwriting".<table>` SQL over existing tables, fail-closed params, and structured return payloads.
* `intake_and_route` passes through `routing_mode`, `blocking_route`, and `active_lanes` for underwriting (including on exception hits) without leaking raw spine, raw signals, or `artifact_path`.
* `record_checkpoint_and_route` persists a lane checkpoint and re-evaluates all lanes cleanly.


3. **`tests/test_trino_ddl.py`:** Still passing (2/2).


4. **Evaluations (`evaluations/test_sets/underwriting-ops.json`):**
* Add a multi-lane underwriting test case (TIV > $10M, no survey → `risk_engineering` + `senior_uw`) to `evaluations/test_sets/underwriting-ops.json`.
* Keep `evaluations/evaluators/deterministic-evaluator-v1.json` `route-sequence` on `entry-ops-mcp__intake_and_route` (do **not** add an unsupported `"Unordered set"` matcher).


5. **Bundle build:** `scripts/build_awc_bundles.py` succeeds; `claims-copilot.tar.gz`, `underwriting-copilot.tar.gz`, and `finserv-copilot.tar.gz` all remain `<= 64 MiB`.