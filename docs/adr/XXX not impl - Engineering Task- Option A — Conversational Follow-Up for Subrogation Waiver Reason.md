### Engineering Task (Final): Option A — Conversational Follow-Up for Subrogation Waiver Reason

#### Scope & Goal

Eliminate the `Ask` approval card when an adjuster replies `WAIVE` **with a reason** (or `PURSUE`) on Claim `401`, while enforcing a conversational follow-up in `claims-copilot` whenever the adjuster replies `WAIVE` **without** a reason so structured rationales are captured in `response_notes` for Stage 3 Precedent Memory.

---

#### Workstream 1: Update `R4.1a` Checkpoint Prompt (`packs/claims/playbook/playbook.yaml`)

1. In `actions.R4.1a[0]`, update `checkpoint_prompt` so it explicitly requests a brief reason alongside `WAIVE` (retaining `"under $1,000"` so `test_route_subro_waiver_gate_asks_then_waives_or_opens` stays green):
```yaml
checkpoint_prompt: "Net recoverable amount is under $1,000. Review the figures above and reply PURSUE to open subrogation, or WAIVE with your reason (e.g., uneconomical recovery, uncollectible party, disputed liability, or contractual waiver)."

```


2. Keep `checkpoint_key: subro_waiver_approved`, `allowed_values: ["PURSUE", "WAIVE"]`, `agent: SubrogationAgent`, `coworker: Subrogation Agent`, `terminal: true`, and `checkpoint_context_fields` unchanged.
3. **Do not edit `agent_bundles/claims-copilot/agents/subrogation-agent.md`:** It already presents `checkpoint_prompt` dynamically from the playbook route payload; hardcoding the reason sentence there would drift from `playbook.yaml`.

---

#### Workstream 2: Split `record_checkpoint_and_route` Hint & Allow in Claims (`mcp_tools/entry-ops-mcp`, `agent_bundles/*`)

1. **Give `record_checkpoint_and_route` its own `destructiveHint: False` registration (`mcp_tools/entry-ops-mcp/src/entry_ops_mcp/server.py`):**
* Currently `record_checkpoint_and_route` and `run_named_write` share the same `destructive` annotations dict in `server.py`. Split `record_checkpoint_and_route` onto its own annotations dict with `destructiveHint=False` (keeping `readOnlyHint=False`, `idempotentHint=False`), and leave `run_named_write` on the `destructive` dict (`destructiveHint=True`).
* Remove `"Requires approval."` from `record_checkpoint_and_route`'s Python docstring in `server.py`.


2. **Update `mcp_tools/entry-ops-mcp/manifest.json`:**
* Remove `"Requires human approval."` from `record_checkpoint_and_route`'s description in `manifest.json` (which is separate from the `server.py` docstring).


3. **Update bundle permissions (`agent_bundles/claims-copilot/config.json` only):**
* Change `entry-ops-mcp__record_checkpoint_and_route` in `agent_bundles/claims-copilot/config.json` from `"ask"` to `"allow"`:
```json
{"action": "allow", "tool": "entry-ops-mcp__record_checkpoint_and_route"}

```


* Keep `entry-ops-mcp__run_named_write` set to `"ask"` in `claims-copilot/config.json`.
* Leave `entry-ops-mcp__record_checkpoint_and_route` on `"ask"` in `agent_bundles/underwriting-copilot/config.json` and `agent_bundles/finserv-copilot/config.json`.



---

#### Workstream 3: Replace Step 1 in `agent_bundles/claims-copilot/AGENTS.md`

1. **Replace Step 1 completely (do not append beneath the existing rule):**
* Remove the existing blanket Step 1 rule that immediately records every reply to an open gate (otherwise a bare `WAIVE` gets stored before the follow-up runs).
* Replace Step 1 with the four `subro_waiver_approved` cases below, keeping the explicit guard **on every reply and follow-up turn** (`do not call pre_route_text, do not start a new entry`—because the playground's follow-up message contains only the reason with no claim ID and would otherwise cosine-route via Step 3):
1. **`PURSUE` (with or without rationale):** Normalize `response_value="PURSUE"`, put any user rationale in `response_notes` (or `""` if none), call `record_checkpoint_and_route` once with the prior `entry_id`, `checkpoint_key="subro_waiver_approved"`, and forwarded `run_id`, then delegate the re-routed `R4.1` (`OpenSubrogationCase`) result to `Subrogation Agent`.
2. **`WAIVE` WITH a reason/explanation:** Normalize `response_value="WAIVE"`, pass the user's verbatim explanation in `response_notes` (note: `checkpoint_writer` rejects any `response_value` other than exact `"PURSUE"` or `"WAIVE"`), call `record_checkpoint_and_route` once (executes automatically with no `Ask` card), and delegate the re-routed `R4.1b` (`WaiveSubrogation`) result to `Subrogation Agent` (which logs `record_audit_event` automatically).
3. **`WAIVE` WITHOUT a reason (bare `"WAIVE"`, `"waive it"`, or `"yes, waive"` with no explanation of why):** Do **not** call `record_checkpoint_and_route` yet, do **not** call `pre_route_text`, and do **not** start a new entry. Reply directly in chat with a brief follow-up asking for the reason before recording the waiver (e.g., *"Before I record the waiver on Claim 401, please share a brief reason—such as uneconomical recovery, uncollectible party, disputed liability, or contractual waiver—or confirm if you want to waive without recording a rationale."*).
4. **Follow-up turn after bare `WAIVE` (do not call `pre_route_text`, do not start a new entry):**
* If the user supplies a reason: call `record_checkpoint_and_route` once with `response_value="WAIVE"`, the prior `entry_id`, `checkpoint_key="subro_waiver_approved"`, forwarded `run_id`, and the user's verbatim reason in `response_notes`, then delegate `R4.1b` (`WaiveSubrogation`) to `Subrogation Agent`.
* If the user explicitly confirms waiving with no rationale (e.g., `"waive it"` / `"no reason"`): call `record_checkpoint_and_route` once with `response_value="WAIVE"` and `response_notes=""` (stored as SQL `NULL` so an unreasoned waiver never compiles into precedent memory), then delegate `R4.1b` (`WaiveSubrogation`) to `Subrogation Agent`.







---

#### Workstream 4: Verification & Bundle Rebuild

Run and report exact pass/fail counts for:

1. **`packages/entry-ops-core` pytest suite:** All `133` tests pass (including `test_route_subro_waiver_gate_asks_then_waives_or_opens`).
2. **`mcp_tools/entry-ops-mcp` pytest suite:** All `126` tests pass—add the `destructiveHint is False` assertion for `record_checkpoint_and_route` (alongside `run_named_write` remaining `destructiveHint is True`) inside an existing MCP tool registration test so the count stays at `126`.
3. **`tests/test_compile_precedents.py` & `tests/test_trino_ddl.py`:** Both pass (`2 passed` each).
4. **`scripts/build_awc_bundles.py`:** Rebuilds `claims-copilot.tar.gz`, `underwriting-copilot.tar.gz`, and `finserv-copilot.tar.gz` cleanly (`<= 64 MiB`, clean tar audit, updated vendored `entry-ops-mcp` in all three archives).