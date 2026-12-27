### Engineering Task (Final / Locked): Extend Read-Only `query_view_for_question` & View-Q&A Exemplars to `underwriting` / `underwriting-copilot`

#### Goal

Allow underwriters to ask targeted natural-language factual questions about a named submission—such as *"Does submission 9104 have a risk engineering survey on file?"*, *"What is the total insured value TIV and flood zone on submission 9104?"*, *"What is the financial score and construction type on submission 9104?"*, or *"What is the NAICS code, producer ID, and decline reason on submission 9100?"*—and receive an answer from the matching allow-listed underwriting read view in **1 MCP tool call** per single-topic question (or two focused single-topic calls when a prompt spans two distinct view topics), without triggering `intake_and_route`, spawning parallel lane subagents, writing enrichment/referral/decline/audit rows, advancing playbook state, or exposing `get_submission_spine`, `get_submission_routing_signals`, or `list_low_confidence_fields`.

#### Scope & Hard Invariants

* **Inspect first (read-only, before editing):**
1. `packs/underwriting/handlers/uw_tools.py` (`get_intake_view`, `get_risk_engineering_view`, `get_rating_view`, `get_senior_uw_referral_context`, and `_view_envelope`) to confirm the exact wrapper keys (`intake`, `risk_engineering`, `rating`, `referral`) and exact inner column sets returned by each handler.
2. `packs/underwriting/pack.yaml`, `packs/underwriting/exemplars.yaml`, and `packs/underwriting/catalog/catalog.yaml` (including `list_low_confidence_fields` under `reads:`).
3. `mcp_tools/entry-ops-mcp/src/entry_ops_mcp/view_qa.py` and `mcp_tools/entry-ops-mcp/tests/test_query_view_for_question.py`.
4. `mcp_tools/entry-ops-mcp/src/entry_ops_mcp/stub_fixtures/underwriting/` (specifically `get_submission_spine/9104.json`, `get_submission_routing_signals/9104.json`, `get_intake_view/9100.json`, `list_underwriter_open_submissions/14.json`, and any existing specialist view files).
5. `agent_bundles/underwriting-copilot/config.json`, `agent_bundles/underwriting-copilot/AGENTS.md`, `agent_bundles/underwriting-copilot/skills/underwriting/SKILL.md`, and `tests/test_bundle_routing_guards.py` (confirming the exact `AGENTS.md` section header strings sliced by the guard test).


* **Edit:**
* `packs/underwriting/exemplars.yaml`
* `mcp_tools/entry-ops-mcp/src/entry_ops_mcp/view_qa.py` (add `"list_low_confidence_fields"` to `blocked_labels` only; leave `has_records` untouched)
* `mcp_tools/entry-ops-mcp/src/entry_ops_mcp/stub_fixtures/underwriting/` (add **only** absent `9104.json` specialist view files listed in Workstream 2.2; do **not** add `999900.json` and do **not** edit any existing stub files)
* `agent_bundles/underwriting-copilot/config.json`
* `agent_bundles/underwriting-copilot/AGENTS.md`
* `agent_bundles/underwriting-copilot/skills/underwriting/SKILL.md`
* `mcp_tools/entry-ops-mcp/tests/test_query_view_for_question.py`


* **Do NOT edit:**
* `mcp_tools/pack-authoring-mcp/` (including `validate.py`, where `R-OPT-01` smoke-calls `pre_route_text`)
* `packages/entry-ops-core/`
* `tests/test_bundle_routing_guards.py` (must pass unmodified)
* Existing files under `mcp_tools/entry-ops-mcp/src/entry_ops_mcp/stub_fixtures/underwriting/` (`get_intake_view/9100.json`, `get_submission_spine/9104.json`, `get_submission_routing_signals/9104.json`, `list_underwriter_open_submissions/14.json`, or any other existing stub files)
* `packs/underwriting/fixtures/` (do **not** copy `packs/underwriting/fixtures/get_senior_uw_referral_context/9104.json`, which carries stale `total_insured_value: 1500000`)
* `packs/underwriting/playbook/playbook.yaml`, `packs/underwriting/pack.yaml`, `packs/underwriting/catalog/catalog.yaml`, or other packs (`claims`, `fnol`, `fnol_voice`, `retirement_distributions`, `retirement_rollovers`)
* Any `agent_bundles/*/agents/*.md` specialist files (keep all 22 operational subagent frontmatter descriptions keyword-free) or `skills/underwriting-messages/`
* Prompts or `config.json` in `claims-copilot`, `finserv-copilot`, `fnol-voice-copilot`, or `pack-studio-copilot`
* Unrelated dirty files already on the branch (do not stash or revert them)



---

#### Workstream 1: Disjoint, Handler-Grounded `view_qa_exemplars` in `packs/underwriting/exemplars.yaml`

1. Preserve all existing `exemplars.yaml` keys and phrases untouched so `pre_route_text("underwriting", ...)` behavior and return payloads stay byte-for-byte identical.
2. **Enforce strict single-intent column ownership grounded in `packs/underwriting/handlers/uw_tools.py`** (reference only columns actually returned by the target handler, and assign every shared column to **one** owning intent so phrases do not overlap across intents). Do **NOT** include `coworker:` inside `view_qa_exemplars`:
| Intent | `view_label` (wrapper) | `strip_fields` | Exclusive Topic & Column Ownership (`uw_tools.py`) | Excluded / Owned Elsewhere |
| --- | --- | --- | --- | --- |
| `INTAKE_VIEW_QA` | `get_intake_view` (`intake`) | `["applicant_tax_id"]` | `naics_code`, `producer_id`, `submission_number`, `submission_status_code`, `decline_id`, `reason_code`, `decline_run_id`, `decline_created_at`, `has_ofac_match`, `has_underwriter`, `claims_count_36m`, `total_incurred_36m`, `has_open_loss_past_36m` | Exclude `"prior claims count"` (lives on `referral`), survey, inspection, TIV, flood, construction, sprinklers, protection class, financial score, and financial stability tier |
| `RISK_ENGINEERING_VIEW_QA` | `get_risk_engineering_view` (`risk_engineering`) | *(omit — handler omits `applicant_tax_id`)* | `has_survey_on_file`, `survey_age_months`, `inspection_completed`, `has_sprinklers`, `protection_class`, `wiring_updated`, `square_footage`, `wind_tier`, `has_recent_cat_run` | Exclude TIV, flood zone/plain, construction type, year built, financial score, prior claims, NAICS, and decline |
| `RATING_VIEW_QA` | `get_rating_view` (`rating`) | *(omit)* | `financial_score`, `construction_type` (`FRAME` / `MASONRY`), `year_built`, rating view factors | Exclude SOV, coinsurance, coverage limits, deductibles, auto-bind, and quote pricing (absent from `get_rating_view`); exclude TIV, flood, sprinklers, protection class, `claims_count_36m`, and `financial_stability_tier` |
| `SENIOR_UW_VIEW_QA` | `get_senior_uw_referral_context` (`referral`) | *(omit)* | `total_insured_value` (TIV), `flood_zone`, `is_in_flood_plain`, `prior_claims_count`, `financial_stability_tier`, `line_of_business`, `class_code`, senior underwriter referral context | Exclude `construction_type` (absent from `get_senior_uw_referral_context`), survey, sprinklers, wiring, `financial_score`, NAICS, and decline |


3. Author `phrases` for each of the 4 intents strictly from its Exclusive Topic & Column Ownership column above, taking care on `INTAKE_VIEW_QA` not to over-weight bare `"decline"` or `"underwriter"` tokens so correspondence and queue commands (`"Write the decline letter for submission 9100"`, `"Show open submissions for underwriter 14"`) fail the cosine cutoffs:
* `INTAKE_VIEW_QA`:
* *"what is the NAICS code or producer ID"*
* *"submission number or submission status code"*
* *"decline reason code decline ID or why was the submission declined"*
* *"OFAC sanctions match flag or is an underwriter assigned on intake"* *(drop or reword `"underwriter"` if cosine probing shows `"Show open submissions for underwriter 14"` clearing `view_qa_threshold` / `view_qa_margin`)*
* *"claims count in 36 months total incurred 36m or open loss in past 36 months"*


* `RISK_ENGINEERING_VIEW_QA`:
* *"does the submission have a risk engineering survey on file or what is the survey age in months"*
* *"has the property inspection been completed"*
* *"does the building have sprinklers or what is the fire protection class"*
* *"was electrical wiring updated or what is the building square footage"*
* *"what is the wind tier or recent CAT model run"*


* `RATING_VIEW_QA`:
* *"what is the financial score on the rating view"*
* *"applicant financial score for rating"*
* *"what is the building construction type frame or masonry and year built"*
* *"rating view financial score construction type and year built"*


* `SENIOR_UW_VIEW_QA`:
* *"what is the total insured value TIV"*
* *"what flood zone is the property in or is it in a flood plain"*
* *"what is the financial stability tier and prior claims count"*
* *"senior underwriter referral context line of business and class code"*




4. **Measure cosine scores and pin `view_qa_threshold` / `view_qa_margin` explicitly:**
* Do **not** blindly copy `claims`'s `0.22` / `0.03`.
* Run the TF-IDF cosine scorer over:
* **Required positives:** `"What is the NAICS code, producer ID, and decline reason on submission 9100?"`, `"What is the NAICS code and producer ID on submission 9104?"`, `"What is the NAICS code on submission 999900?"`, `"Does submission 9104 have a risk engineering survey on file?"`, `"What is the financial score and construction type on submission 9104?"`, `"What is the financial score on submission 9104?"`, `"What is the total insured value TIV and flood zone on submission 9104?"`.
* **Required negatives (must all return `needs_clarification: True`):** `"Please process submission 9104"`, `"Process submission 9100"`, `"Show open submissions for underwriter 14"`, `"Write the decline letter for submission 9100"`, `"hello"`.


* Pin explicit `view_qa_threshold` and `view_qa_margin` values in `packs/underwriting/exemplars.yaml` (tuning phrases within the ownership table if needed, especially ensuring `"Write the decline letter for submission 9100"` and `"Show open submissions for underwriter 14"` miss `INTAKE_VIEW_QA`) so every required positive clears both cutoffs for its owning intent and every required negative returns `needs_clarification: True`.
* Confirm `pre_route_text("underwriting", ...)` ignores `view_qa_exemplars` / `view_qa_*` keys and `pack_authoring_mcp.validate.validate_pack_draft(Path("packs/underwriting"))` returns `valid: True`.



---

#### Workstream 2: Block `list_low_confidence_fields`, Add Exact `9104` Stub Views & Lock `999900` Contract (`mcp_tools/entry-ops-mcp`)

1. **Block `list_low_confidence_fields` in `view_qa.py` (no `has_records` edit):**
* Add `"list_low_confidence_fields"` alongside `"get_schema"` in `blocked_labels` inside `mcp_tools/entry-ops-mcp/src/entry_ops_mcp/view_qa.py`:
```python
blocked_labels = {
    intake_cfg.get("spine_label"),
    intake_cfg.get("signals_label"),
    intake_cfg.get("queue_label"),
    "get_schema",
    "list_low_confidence_fields",
} - {None, ""}

```


* Leave `has_records` in `view_qa.py` untouched (`claim_id`, `case_id`, `submission_id`, and `database` are already ignored, and wrappers `intake`, `risk_engineering`, `rating`, and `referral` already evaluate to `False` when `{}`).


2. **Additive `9104` Stub Fixtures (`mcp_tools/entry-ops-mcp/src/entry_ops_mcp/stub_fixtures/underwriting/`):**
* **Leave all existing stub files untouched** (`get_intake_view/9100.json`, `get_submission_spine/9104.json`, `get_submission_routing_signals/9104.json`, `list_underwriter_open_submissions/14.json`, and any specialist view files already on disk).
* **Derive values strictly from stub `get_submission_spine/9104.json` and `get_submission_routing_signals/9104.json` (`total_insured_value: 6000000`, `construction_type: "FRAME"`, `has_survey_on_file: false`, `flood_zone: "AE"`, `is_in_flood_plain: true`).** Do **not** copy `packs/underwriting/fixtures/get_senior_uw_referral_context/9104.json` (`total_insured_value: 1500000`).
* Add **only** whichever of the four `9104.json` view files do not yet exist, matching the **exact** outer envelope (`claim_id`, `case_id`, `submission_id`, `database: "underwriting"`), wrapper key, and exact inner column set built in `packs/underwriting/handlers/uw_tools.py`:
* `get_intake_view/9104.json` (if absent): wrapper `"intake"` with the exact live `get_intake_view` column set from `uw_tools.py`:
* Set `"submission_number": "SUB-9104"` explicitly (stub `get_submission_spine/9104.json` has no `submission_number`), `"submission_status_code": "OPEN"`, `"applicant_tax_id": "91-0910004"` (copied directly from stub `get_submission_spine/9104.json`), `"producer_id"`, `"line_of_business": "COMMERCIAL_PROPERTY"`, `"class_code": "5411"`, `"naics_code"`, `"has_underwriter"`, `"has_ofac_match"`, `"claims_count_36m"`, `"total_incurred_36m"`, `"has_open_loss_past_36m"`, `"inspection_completed"`, `"has_survey_on_file": false`, and `"decline_id": null`, `"reason_code": null`, `"decline_run_id": null`, `"decline_created_at": null`.


* `get_risk_engineering_view/9104.json` (if absent): wrapper `"risk_engineering"` containing **only** the exact column set returned by `get_risk_engineering_view` in `uw_tools.py`, populated from stub `9104` spine/signals (`total_insured_value: 6000000`, `construction_type: "FRAME"`, `has_survey_on_file: false`, `flood_zone: "AE"`, etc.).
* `get_rating_view/9104.json` (if absent): wrapper `"rating"` containing **only** the exact 11 columns returned by `get_rating_view` in `packs/underwriting/handlers/uw_tools.py` (lines 356–366), populated from stub `9104` spine/signals:
1. `"total_insured_value"` (`6000000`)
2. `"financial_score"`
3. `"financial_stability_tier"`
4. `"claims_count_36m"`
5. `"flood_zone"` (`"AE"`)
6. `"construction_type"` (`"FRAME"`)
7. `"protection_class"`
8. `"has_sprinklers"`
9. `"year_built"`
10. `"line_of_business"` (`"COMMERCIAL_PROPERTY"`)
11. `"class_code"` (`"5411"`)
*(Include `"claims_count_36m"` and **exclude** `"is_in_flood_plain"`, which `get_rating_view` does not return.)*


* `get_senior_uw_referral_context/9104.json` (if absent): wrapper `"referral"` containing **only** the exact 8 columns returned by `get_senior_uw_referral_context` in `uw_tools.py`: `"line_of_business"` (`"COMMERCIAL_PROPERTY"`), `"class_code"` (`"5411"`), `"total_insured_value"` (`6000000`), `"is_in_flood_plain"` (`true`), `"flood_zone"` (`"AE"`), `"prior_claims_count"` (`0`), `"inspection_completed"` (`true`), and `"financial_stability_tier"` — **no** `"construction_type"`.




3. **Explicit `999900` Missing-Submission Contract (Matches Live `_view_envelope` & `view_qa.py`):**
* Do **NOT** create `get_intake_view/999900.json` or any stub file for `999900`.
* Both live `_view_envelope` (`{"error": "Submission 999900 not found", "claim_id": "999900", "database": "underwriting"}`) and stub missing-fixture lookup cause `view_qa.py` to return `ok: False` with `entry_id == "999900"` and `view_label == "get_intake_view"` when asked `"What is the NAICS code on submission 999900?"`.
* Cover empty-wrapper `{"intake": {}}` -> `has_records: False` + `"caveat"` via `monkeypatch` in pytest using an `INTAKE_VIEW_QA` question (`"What is the NAICS code on submission 9104?"`).



---

#### Workstream 3: Conflict-Free `underwriting-copilot` Wiring & Prompts (Preserving Guard-Test Section Slices)

1. **`agent_bundles/underwriting-copilot/config.json`:**
* Add `"query_view_for_question"` to `mcpServers[0].tools`.
* Add `{"action": "allow", "tool": "entry-ops-mcp__query_view_for_question"}` to `permissions`.
* Keep all existing tools, `user_config`, `egressRules`, and `"allow"` / `"ask"` permissions unchanged.


2. **Reconcile `agent_bundles/underwriting-copilot/AGENTS.md` in place (preserving exact `test_bundle_routing_guards.py` section headers):**
* Add `entry-ops-mcp__query_view_for_question` to the Orchestrator's permitted tools (keep `run_named_query`, `run_named_write`, and `record_audit_event` off the Orchestrator).
* **CRITICAL GUARD-TEST INVARIANT:** `tests/test_bundle_routing_guards.py` slices `agent_bundles/underwriting-copilot/AGENTS.md` on these **exact** header lines:
* `If `blocking_route` is null and `active_lanes` is non-empty:`
* `7. If `blocking_route` is null and `active_lanes` is empty`
Keep those exact lines (including step number `7.`), their relative order, and the parallel/consolidated handoff tokens inside that slice (`run_id`, `playbook_version`, `probe_id`, `matched_cel`, `MODE: Parallel Lane Mode`, same-turn `underwriting-review-agent` delegation, and no `"At most one Ask card"`) intact verbatim.


* **Edit the cold-start / fresh-submission-ID rule in place** (removing the conflict that every fresh submission ID calls **only** `intake_and_route`) and add a clear pre-routing dispatch rule above the `intake_and_route` workflow steps so each turn type has **one** path:
1. **Open-Checkpoint STOP & Checkpoint Reply (highest precedence):**
* Whenever `intake_and_route` or `record_checkpoint_and_route` returns an open `checkpoint_prompt` (on `blocking_route` or a held lane), present the checkpoint context/prompt/`allowed_values` and **END THE TURN immediately** (no further tool calls in that turn—even on a compound prompt).
* On a subsequent user turn replying to that open checkpoint, call `entry-ops-mcp__record_checkpoint_and_route` once.


2. **User-Requested Letter / Email / SMS Workflow:**
* Requests to draft, write, or send correspondence (*"Write the decline letter for submission 9100"*, *"Yes, draft the decline letter"*, or supplying a recipient email like `underwriter-test@example.com`) stay on the User-Requested Message / Letter / SMS Workflow.
* Factual decline questions that do **not** ask to draft or send correspondence (*"What is the NAICS code, producer ID, and decline reason on submission 9100?"*) take Path 3 (`query_view_for_question`) instead.


3. **Pure Factual Question on a Named Submission (`pack_id="underwriting"`, `entry_type="submission"`):**
* When the user names a submission ID (or asks a follow-up question about the submission ID already active in chat) and asks **only** a factual record question—with **no** request to process, route, triage, advance workflow, record a checkpoint, or draft/send correspondence—examples (using exact owning-view wording and carrying a submission ID):
* *"What is the NAICS code, producer ID, and decline reason on submission 9100?"*
* *"Does submission 9104 have a risk engineering survey on file?"*
* *"What is the total insured value TIV and flood zone on submission 9104?"*
* *"What is the financial score and construction type on submission 9104?"*


* If the needed view fields are **already** in this conversation's history, answer directly from conversation context with **zero** tool calls.
* Otherwise call **one tool** for a single-topic question: `entry-ops-mcp__query_view_for_question(pack_id="underwriting", entry_type="submission", entry_id=<id>, question=<question>)` (or two focused single-topic calls only when the user explicitly asks about two distinct view topics in one message). Answer directly from `view_data` and end the turn—do **not** call `intake_and_route`, do **not** call `task`, and do **not** load `underwriting-messages`.
* If `query_view_for_question` returns `ok: false` (e.g., submission not found) or `has_records: false` / `caveat`, report clearly that the submission or view record is not on file without guessing missing facts.


4. **Submission Workflow Process / Triage / Next-Step Turn (`pack_id="underwriting"`, `entry_type="submission"`):**
* Examples: *"Please process submission 9104."*, *"Process submission 9100"*, *"Triage submission 9101"*, *"What's the next step on submission 9104?"*.
* Call `entry-ops-mcp__intake_and_route` first and follow the numbered routing steps below unchanged.


5. **Compound Submission Process + Factual Question Turn (e.g., *"Process submission 9104 and tell me the producer ID"*):**
* Call `entry-ops-mcp__intake_and_route` **first**. If a `checkpoint_prompt` is open, **checkpoint STOP wins** (end the turn immediately without calling `query_view_for_question`). Otherwise finish the routed workflow (`Blocking Mode` `task`, or `Parallel Lane Mode` fan-out + same-turn `underwriting-review-agent` consolidated write), and call `entry-ops-mcp__query_view_for_question` once before replying only if the specialists' findings did not already answer the factual question.


6. **No Submission ID in Turn or Chat History:**
* Underwriter open queue (*"Show open submissions for underwriter 14"*) → `entry-ops-mcp__list_open_entries`.
* Unstructured underwriting text with no submission ID → `entry-ops-mcp__pre_route_text` and ask for the submission ID.




* **Cold-start + no-filesystem-browse rule:** On a fresh submission ID with no open checkpoint, call `intake_and_route` (for process/triage/status or fresh-chat letter requests) or `query_view_for_question` (for pure factual Q&A) directly—do **not** load the `underwriting` skill first, do **not** search/read `/bundles`, `/scratchpad`, `packs/`, `fixtures/`, or `stub_fixtures/`, and do **not** pass filesystem paths to MCP broker browse calls.
* **Preserve verbatim:** single-call Blocking Mode guard, strict 2-arg `task` (`description` + `subagent_type` without `.md`), `user_requested` messaging gates, and the exact `Never call `task` unless `intake_and_route` or `record_checkpoint_and_route` ` guard sentence.


3. **Align `agent_bundles/underwriting-copilot/skills/underwriting/SKILL.md`:**
* Keep YAML frontmatter at byte 0 (`---`), keep the literal string `intake_and_route`, keep existing `blocking_route` / `active_lanes` delegation wording, and include **zero** live specialist coworker names (`Underwriting Review Agent`, `Underwriting Intake Specialist`, `Risk Engineering Specialist`, `Senior Underwriter`, `Rating Specialist`, `FNOL Voice Agent`, etc.).
* Add one concise sentence matching `AGENTS.md`: pure read-only factual questions on a named submission (`pack_id="underwriting"`, `entry_type="submission"`) call `query_view_for_question` with no subagent delegation, whereas workflow processing/status turns call `intake_and_route` first.



---

#### Workstream 4: Verification & Bundle Rebuild (Gate A)

1. Record fresh **before** pytest counts, then update `mcp_tools/entry-ops-mcp/tests/test_query_view_for_question.py` (using `reset_stub_state()` and `TRINO_STUB_MODE=1`):
* **Retarget the unsupported-pack test:** Replace `"underwriting"` in the unsupported-pack assertion with `"retirement_distributions"` (`entry_type="distribution"`, `entry_id="7001"`, `"What is the distribution amount?"`) alongside `"fnol"` (`"88"`), asserting both return `ok: True`, `supported: False`, `reason == "no_view_qa_exemplars_for_pack"` with zero catalog reads.
* **Intake/decline Q&A + `applicant_tax_id` stripping on untouched `9100` (`INTAKE_VIEW_QA`):**
* `query_view_for_question("underwriting", "submission", 9100, "What is the NAICS code, producer ID, and decline reason on submission 9100?")` (integer `9100` to verify `str | int` coercion) → `ok: True`, `entry_id == "9100"`, `matched_intent == "INTAKE_VIEW_QA"`, `view_label == "get_intake_view"`, `workflow_state_unchanged: True`, `has_records: True`, `"caveat" not in res`, `naics_code == "325120"`, `producer_id == "PRD-100"`, `reason_code == "OUT_OF_APPETITE"`, `decline_id == "dd12013a06e96763"`, and `"applicant_tax_id"` absent from `view_data`.


* **All 4 views on `9104`, exact handler-column parity & parallel-lane workflow preservation:**
* `"What is the NAICS code and producer ID on submission 9104?"` → `INTAKE_VIEW_QA` / `get_intake_view`, `has_records: True`, `submission_number == "SUB-9104"`, `submission_status_code == "OPEN"`, and `"applicant_tax_id"` (`"91-0910004"` on disk) stripped from `view_data`.
* `"Does submission 9104 have a risk engineering survey on file?"` → `RISK_ENGINEERING_VIEW_QA` / `get_risk_engineering_view`, `has_records: True`, `view_data["risk_engineering"]["has_survey_on_file"] is False`.
* `"What is the financial score and construction type on submission 9104?"` and `"What is the financial score on submission 9104?"` → both match `RATING_VIEW_QA` / `get_rating_view`, `has_records: True`, `view_data["rating"]["construction_type"] == "FRAME"`, `financial_score` present, and `set(view_data["rating"].keys()) == {"total_insured_value", "financial_score", "financial_stability_tier", "claims_count_36m", "flood_zone", "construction_type", "protection_class", "has_sprinklers", "year_built", "line_of_business", "class_code"}` (confirming `"claims_count_36m"` is present and `"is_in_flood_plain"` is absent).
* `"What is the total insured value TIV and flood zone on submission 9104?"` → `SENIOR_UW_VIEW_QA` / `get_senior_uw_referral_context`, `has_records: True`, `view_data["referral"]["total_insured_value"] == 6000000`, `view_data["referral"]["flood_zone"] == "AE"`, and `set(view_data["referral"].keys()) == {"line_of_business", "class_code", "total_insured_value", "is_in_flood_plain", "flood_zone", "prior_claims_count", "inspection_completed", "financial_stability_tier"}` (confirming `"construction_type"` is absent).
* Immediately calling `intake_and_route("underwriting", "submission", "9104")` afterward returns `validation["valid"] is True`, `routing_mode == "parallel_lanes"`, `blocking_route is None`, and both `active_lanes` (`risk_engineering` / `P20_HIGH_TIV_REQUIRES_RISK_ENGINEERING` and `senior_uw` / `P30_HIGH_VALUE_OR_NON_STANDARD_CONSTRUCTION`) intact with their `matched_cel` strings.


* **Missing submission `999900` (`ok: False`) + monkeypatched live error & empty-wrapper coverage (using `INTAKE_VIEW_QA` questions):**
* `query_view_for_question("underwriting", "submission", "999900", "What is the NAICS code on submission 999900?")` → `ok: False`, `"error" in res`, `entry_id == "999900"`, `view_label == "get_intake_view"`.
* Monkeypatching `run_named_query` to return live `_view_envelope`'s missing shape (`{"error": "Submission 999900 not found", "claim_id": "999900", "database": "underwriting"}`) on `"What is the NAICS code on submission 999900?"` → `ok: False`, `res["error"] == "Submission 999900 not found"`.
* Monkeypatching `run_named_query` to return an empty wrapper (`{"claim_id": 9104, "case_id": 9104, "submission_id": 9104, "database": "underwriting", "intake": {}}`) on `"What is the NAICS code on submission 9104?"` → `ok: True`, `view_label == "get_intake_view"`, `has_records: False`, `"caveat"` present.


* **Low-confidence / workflow / letter / queue commands on `underwriting`:**
* `"Please process submission 9104"`, `"Process submission 9100"`, `"Show open submissions for underwriter 14"`, `"Write the decline letter for submission 9100"`, and `"hello"` → each returns `needs_clarification: True` with zero catalog reads executed.


* **Fail-closed guards on `underwriting` (including `list_low_confidence_fields`):**
* Mismatched `(pack_id="underwriting", entry_type="claim")` returns `ok: False`.
* Synthetic/monkeypatched `underwriting` `view_qa_exemplars` pointing at `list_low_confidence_fields`, `get_submission_spine`, `get_submission_routing_signals`, `list_underwriter_open_submissions`, `get_schema`, `write_submission_decline`, or `write_data_enrichment_request` each return `ok: False` without executing any query.


* **Regression checks:**
* Existing `claims` `query_view_for_question` tests and `test_trino_stub_mode.py` pass unchanged.
* `pre_route_text("underwriting", ...)` unchanged.
* `pack_authoring_mcp.validate.validate_pack_draft(Path("packs/underwriting"))` returns `valid: True` (with `validate.py` untouched).
* `tests/test_bundle_routing_guards.py` passes **unmodified**.




2. Run all test suites and report exact before/after pass counts:
```bash
cd packages/entry-ops-core && PYTHONPATH=src python3 -m pytest
cd mcp_tools/entry-ops-mcp && PYTHONPATH=src:../../packages/entry-ops-core/src python3 -m pytest
cd mcp_tools/pack-authoring-mcp && PYTHONPATH=src:../../packages/entry-ops-core/src python3 -m pytest
python3 -m pytest tests/

```


3. Rebuild all 4 operational bundles (which vendor `entry-ops-mcp` and its updated `stub_fixtures/`):
```bash
python3 scripts/build_awc_bundles.py --bundle underwriting-copilot
python3 scripts/build_awc_bundles.py --bundle claims-copilot
python3 scripts/build_awc_bundles.py --bundle finserv-copilot
python3 scripts/build_awc_bundles.py --bundle fnol-voice-copilot

```


Confirm every rebuilt archive passes `_audit_archive` and stays `<= 64 MiB`.
4. Report exact `git status`, the measured cosine scores/margins for all positive and negative prompts (including `"Write the decline letter for submission 9100"` and `"Show open submissions for underwriter 14"`), and a scoped `git diff` summary confirming `mcp_tools/pack-authoring-mcp/`, `packages/entry-ops-core/`, existing `stub_fixtures/underwriting/` files, `packs/underwriting/fixtures/`, `tests/test_bundle_routing_guards.py`, and other bundles' prompts/`config.json` were untouched.

---

#### Gate B — Manual Agent Studio Verification (Separate From Code Complete)

##### Gate B1 — Deterministic Stub Smoke (`trino_stub_mode = 1`, Required)

Upload rebuilt `agent_bundles/underwriting-copilot.tar.gz` as a fresh draft (delete prior draft, click **Edit → Validate**, disable Deep Agents `general-purpose` subagent, set `trino_stub_mode = 1` in Harness **Keys**; set `trino_host` and `knox_jwt` to `stub` if unset keys block broker startup):

1. **Risk Engineering Q&A on 2-lane submission (`9104`, fresh chat):**
* Send `Does submission 9104 have a risk engineering survey on file?`
* Confirm **only** `query_view_for_question` runs (`RISK_ENGINEERING_VIEW_QA` → `get_risk_engineering_view`, `has_records: true`), reporting `has_survey_on_file: false` with **zero** `intake_and_route`, **zero** parallel subagents, and **zero** writes.


2. **Senior UW & Rating Q&A (`9104`, fresh chat):**
* Send `What is the total insured value TIV and flood zone on submission 9104?` → `query_view_for_question` hits `get_senior_uw_referral_context` and returns `$6,000,000` and flood zone `AE`.
* Send `What is the financial score and construction type on submission 9104?` → `query_view_for_question` hits `get_rating_view` and returns the stub financial score and `FRAME` construction.


3. **Verify `9104` parallel workflow state stayed intact (fresh chat):**
* Send `Please process submission 9104.`
* Confirm `intake_and_route` returns `parallel_lanes` (`P20` + `P30`), fans out to `risk-engineering-specialist` and `senior-underwriter` in `MODE: Parallel Lane Mode` (neither calls `run_named_write`), and calls `underwriting-review-agent` in the same turn to execute the sequential stub writes (`write_data_enrichment_request` then `write_referral_queue`).


4. **Intake/decline Q&A + FEIN/tax-ID redaction (`9100`, fresh chat):**
* Send `What is the NAICS code, producer ID, and decline reason on submission 9100?`
* Confirm **only** `query_view_for_question` runs (`INTAKE_VIEW_QA` → `get_intake_view`), reporting `325120`, `PRD-100`, and `OUT_OF_APPETITE` (`dd12013a06e96763`), with `applicant_tax_id` absent from `view_data` and **zero** `underwriting-messages` or `save_entry_artifact` calls.


5. **Missing-submission error & queue boundary (`999900` and underwriter `14`, fresh chat):**
* Send `What is the NAICS code on submission 999900?` → `query_view_for_question` returns `ok: false` and the Orchestrator states submission `999900` was not found without guessing facts.
* Send `Show open submissions for underwriter 14` → calls `list_open_entries` (`14.json`), not `query_view_for_question`.



##### Gate B2 — Optional Live Trino Smoke (`trino_stub_mode = 0`)

With `trino_stub_mode = 0` and valid `trino_host` + `knox_jwt`:

1. Send `What is the total insured value TIV and flood zone on submission 9104?` → `query_view_for_question` reads live `get_senior_uw_referral_context` without `data_enrichment_request` or `referral_queue` inserts. *(Note: live `9104` returns `$6,000,000` / `AE` when the governance seed is applied, or `$1,500,000` under base `underwriting_seed_data.sql`.)*
2. Send `What is the NAICS code and producer ID on submission 9100?` → `query_view_for_question` reads live `get_intake_view` (`325120`, `PRD-100`, `applicant_tax_id` stripped) without `submission_decline` inserts whether live `9100` is currently `OPEN` or `DECLINED`.
3. Send `What is the NAICS code on submission 999900?` → `query_view_for_question` returns `ok: false` (`"Submission 999900 not found"`).