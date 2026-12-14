### Engineering Task (Final): Assign `R4.1a` Subrogation Gate to `Subrogation Agent` & Implement Stage 3 Precedent Memory

#### Scope & Goal

1. Route `R4.1a` (`RequestSubroDecision`) to **`Subrogation Agent`** first so the subrogation specialist owns Claim `401`, queries `get_subrogation_view`, and presents the `PURSUE` / `WAIVE` checkpoint alongside the adjuster decision metrics.
2. Implement **Stage 3: HITL Override Precedent Memory (Reviewed Periodic Compile)**—compiling PII-scrubbed override rationales offline into versioned Markdown + `.claims/` evidence manifests and exposing them read-only via `get_checkpoint_precedent` without bypassing deterministic CEL routing.



---

#### Workstream 1: Assign `R4.1a` (`RequestSubroDecision`) to `Subrogation Agent`

1. **Update `packs/claims/playbook/playbook.yaml` (`actions.R4.1a[0]` only):**
* In `actions.R4.1a[0]`, change `agent: HumanReviewAgent` to `agent: SubrogationAgent` and add `coworker: Subrogation Agent`, keeping `when: ASK_TRUE`, `step: RequestSubroDecision`, `terminal: true`, `checkpoint_key: subro_waiver_approved`, `checkpoint_prompt`, `allowed_values: ["PURSUE", "WAIVE"]`, and `checkpoint_context_fields` intact.
* Leave `R5.2` (`HumanCitationReview` / `HumanReviewAgent`), `R4.1b` (`WaiveSubrogation`), and `R4.1` (`OpenSubrogationCase`) unchanged.


2. **Flip Orchestrator delegation order (`agent_bundles/claims-copilot/AGENTS.md`):**
* Evaluate `coworker` **before** checking `checkpoint_prompt` directly in the Orchestrator:
* **When `coworker` is set (including `R4.1a` where `coworker == "Subrogation Agent"` and `checkpoint_prompt` is present):** Delegate once to `coworker` via `task`, passing `entry_id`, `run_id`, `next_step`, `write`, `task_type_code`, `letter_on_request`, `allowed_tools`, and—whenever present—`checkpoint_key`, `checkpoint_prompt`, `allowed_values`, and `checkpoint_context`.
* **When `coworker` is omitted/null and `checkpoint_prompt` is set:** Present `checkpoint_context`, `checkpoint_prompt`, and `allowed_values` directly in the Orchestrator and stop.
* **When `coworker` is omitted/null and `checkpoint_prompt` is absent:** Reply directly with `routing_summary`.


* **Keep checkpoint reply handling at the top of `AGENTS.md` (ahead of cosine and new-entry intake):** When the user replies (`PURSUE` or `WAIVE` + optional rationale) to an open checkpoint gate, the Orchestrator calls `record_checkpoint_and_route` once with the prior `entry_id`, `checkpoint_key`, forwarded `run_id`, and verbatim `response_notes`, then dispatches the re-routed result (`R4.1b` `WaiveSubrogation` or `R4.1` `OpenSubrogationCase`) to `Subrogation Agent`.


3. **Add `RequestSubroDecision` gate branch first in `agent_bundles/claims-copilot/agents/subrogation-agent.md`:**
* Add `get_checkpoint_precedent` to `subrogation-agent.md`'s frontmatter `mcpServers` `tools` list (alongside `run_named_query` and `record_audit_event`).
* Place the **`RequestSubroDecision` / `checkpoint_prompt` gate branch FIRST** in `subrogation-agent.md` (ahead of the existing subrogation audit branches so it never logs an audit event while awaiting the adjuster's choice):
1. Query `get_subrogation_view` via `run_named_query` (note: an empty `subrogation_cases: []` list is the normal expected state before a subrogation case is opened—not an error—and still proceeds to raise the gate).
2. Call `get_checkpoint_precedent(pack_id="claims", checkpoint_key="subro_waiver_approved")`.
3. Confirm the claim is assigned to **Subrogation Agent**, present all six `checkpoint_context` figures (`loss_date`, `paid_loss_amount`, `deductible_amount`, `adverse_fault_percent`, `fault_basis_code`, `net_recoverable_amount`), include a concise **"Team Precedent"** summary when `found` is true (explicitly noting it is informational only and never overrides deterministic routing), present `checkpoint_prompt` and `allowed_values` (`PURSUE` or `WAIVE`), and **stop** without calling `record_audit_event`.


* Preserve existing handling for `WaiveSubrogation` (`R4.1b`) and `OpenSubrogationCase` / `PursueSubrogationRecovery` (`R4.1` / `R4.3`), calling `record_audit_event` automatically.


4. **Update the `R4.1a` gate test (`packages/entry-ops-core/tests/`):**
* Update `test_route_subro_waiver_gate_asks_then_waives_or_opens` (which currently asserts `coworker is None`) to assert `coworker == "Subrogation Agent"`.
* Leave `test_route_insured_cited_human_review` (`HumanCitationReview` / `R5.2` / `HumanReviewAgent`) untouched.



---

#### Workstream 2: Offline Periodic Precedent Compiler (`scripts/compile_precedents.py`)

Create `scripts/compile_precedents.py` implementing the offline compile pipeline so agent-wide precedent memory updates only through reviewed Git commits:

1. **CLI interface (`--input-file`):**
* Accept `--input-file <path.jsonl>` (reading JSONL records with `checkpoint_id`, `pack_id`, `entry_id`, `checkpoint_key`, `response_value`, `response_notes`, `responded_by`, `created_at`), `--min-citations <int>` (default `3`), and optional `--packs-dir <path>` (default `packs`).


2. **Deterministic PII scrubbing & role anonymization (runs before clustering):**
* Strip/redact claimant and insured names (`Mr./Ms./Dr. <Name>`, `claimant <Name>`, `insured <Name>`), 17-char VINs (`\b[A-HJ-NPR-Z0-9]{17}\b`), policy/claim/FNOL/subro identifiers (`\b(?:POL|CLM|FNOL|SUB)-?[A-Z0-9-]+\b`, `\bclaim\s+#?\d+\b`), SSNs, email addresses, and phone numbers.
* Replace `responded_by` with a role bucket (`adjuster` for `claims`/`fnol`, `underwriter` for `underwriting`, `specialist` otherwise) and drop raw `entry_id` values from compiled text.


3. **Clustered guideline synthesis & minimum evidence threshold (`--min-citations`, default `3`):**
* Group scrubbed records by `(pack_id, checkpoint_key, response_value)` and normalize/cluster matching scrubbed rationale patterns so recurring rationales aggregate together and count distinct `checkpoint_id` values per clustered guideline.
* Drop any clustered guideline with fewer than `--min-citations` (`< 3`) distinct `checkpoint_id` values so single-occurrence outliers never become agent-wide precedent.
* Emit two files per `(pack_id, checkpoint_key)` when at least one cluster meets the threshold:
* `packs/<pack_id>/precedents/<checkpoint_key>.md`: concise Markdown containing a **"Team Precedent"** section (bulleted clustered guidelines by `response_value`, distinct citation count, and date window) and a **"Rule Graduation Candidates"** section flagging highly consistent clusters (`>= 5` distinct `checkpoint_id`s) for potential promotion into deterministic CEL probes in `playbook.yaml`.
* `packs/<pack_id>/precedents/.claims/<checkpoint_key>.json`: sidecar evidence manifest mapping each compiled bullet ID to its distinct `checkpoint_id` list, `response_value`, and date window.




4. **Checked-in seed fixture & compiled claims precedent:**
* Add `tests/fixtures/precedents/claims_overrides.jsonl` containing:
* One repeated `WAIVE` rationale pattern across `>= 3` distinct `checkpoint_id`s (with planted claimant names, VINs, policy/claim IDs, emails, or phones that scrub to the same canonical pattern).
* One repeated `PURSUE` rationale pattern across `>= 3` distinct `checkpoint_id`s.
* One singleton outlier rationale (`1` `checkpoint_id`) to verify `< 3` filtering drops it.


* Run `scripts/compile_precedents.py --input-file tests/fixtures/precedents/claims_overrides.jsonl` to generate `packs/claims/precedents/subro_waiver_approved.md` and `packs/claims/precedents/.claims/subro_waiver_approved.json`.





---

#### Workstream 3: Read-Only `get_checkpoint_precedent` Tool & Claims Bundle Wiring

1. **Add `get_checkpoint_precedent` to `mcp_tools/entry-ops-mcp`:**
* Expose `get_checkpoint_precedent(pack_id: str, checkpoint_key: str) -> dict[str, Any]` in `src/entry_ops_mcp/server.py` with `readOnlyHint=True`, `destructiveHint=False`, `idempotentHint=True`, and declare it in `mcp_tools/entry-ops-mcp/manifest.json`.
* **Path resolution & fail-closed validation:**
* Resolve the pack directory via `resolve_pack(pack_id)` from `entry_ops_core` (not a hardcoded repo path) so both the vendored bundle and a dev checkout read the exact same file.
* Verify `checkpoint_key` is declared in `get_allowed_checkpoints(pack_id)` (which already accepts `"claims"` and returns `"subro_waiver_approved"`), and reject any `/` or `..` in `checkpoint_key`.
* Resolve `precedents_dir = (pack_dir / "precedents").resolve()` and `target = (precedents_dir / f"{checkpoint_key}.md").resolve()`, asserting `target.parent == precedents_dir` so the path cannot escape `precedents/`.


* Return `{"ok": True, "found": True, "pack_id": pack_id, "checkpoint_key": checkpoint_key, "precedent_markdown": ...}` when `target` exists, or `{"ok": True, "found": False, "pack_id": pack_id, "checkpoint_key": checkpoint_key, "precedent_markdown": ""}` when absent.


2. **Wire into `agent_bundles/claims-copilot` only:**
* In `agent_bundles/claims-copilot/config.json`, add `"get_checkpoint_precedent"` to `mcpServers[0].tools` and `{"action": "allow", "tool": "entry-ops-mcp__get_checkpoint_precedent"}` to `permissions`.
* Keep `get_checkpoint_precedent` **off** `claims-copilot/AGENTS.md` (since `R4.1a` now delegates to `Subrogation Agent`) and **off** `underwriting-copilot` (which has no `checkpoint_key` in its playbook).
* Explicitly state in `subrogation-agent.md` that compiled precedents are advisory context only and never override deterministic CEL `next_step`, `coworker`, `write`, or `allowed_values`.


* *(Note: `scripts/build_awc_bundles.py` already copies each pack tree—including `precedents/` and `.claims/`—into the bundle and its tar audit already allows `.claims`, so no change to `build_awc_bundles.py` is required.)*



---

#### Workstream 4: Verification & Acceptance Criteria

Run and report exact pass/fail counts for:

1. **`packages/entry-ops-core` pytest suite:** All tests pass with `test_route_subro_waiver_gate_asks_then_waives_or_opens` asserting `coworker == "Subrogation Agent"` and `test_route_insured_cited_human_review` untouched.
2. **`mcp_tools/entry-ops-mcp` pytest suite:** All tests pass, plus new unit tests verifying:
* `get_checkpoint_precedent("claims", "subro_waiver_approved")` resolves via `resolve_pack("claims")` and returns `found: True` with `packs/claims/precedents/subro_waiver_approved.md`.
* Against a temporary pack (`tmp_path`) that declares a checkpoint key in its playbook without a `precedents/<key>.md` file, `get_checkpoint_precedent` returns `found: False` and `precedent_markdown == ""`.
* Path-traversal inputs (`..`, `/`) fail the path containment check, and any undeclared `checkpoint_key` on `"claims"` fails `get_allowed_checkpoints("claims")`.


3. **Precedent compiler tests (`tests/test_compile_precedents.py`):**
* Redacts planted claimant names, VINs, policy/claim IDs, SSNs, emails, and phones, and anonymizes `responded_by` to role buckets.
* Clusters matching scrubbed rationales, drops clusters with `< 3` distinct `checkpoint_id` citations, and emits `.md` + `.claims/<checkpoint_key>.json` for clusters with `>= 3` citations.


4. **`tests/test_trino_ddl.py`:** All tests pass.
5. **`scripts/build_awc_bundles.py`:** Rebuilds `claims-copilot.tar.gz`, `underwriting-copilot.tar.gz`, and `finserv-copilot.tar.gz` cleanly (`<= 64 MiB`, clean tar audit) with `packs/claims/precedents/subro_waiver_approved.md` packaged inside `claims-copilot.tar.gz`. 