### Engineering Task (Final): Split `record_audit_event` Out of `run_named_write`

#### Scope & Goal

Separate append-only audit event logging from destructive domain writes so audit records execute automatically under an `allow` permission rule without triggering an AWC approval card that a user could reject. Keep `run_named_write` (`ask` + `destructiveHint: true`) strictly for domain mutations (`deny_claim`, `create_pd_task`, `convert_fnol_to_claim`, `write_submission_decline`, etc.) and `promote_audit_run`.

---

#### Workstream 1: Dedicated `record_audit_event` Tool & Fail-Closed Guard (`mcp_tools/entry-ops-mcp`, `packs/*`)

1. **Expose `record_audit_event` in `src/entry_ops_mcp/server.py` and `manifest.json`:**
* Add a new MCP tool `record_audit_event(pack_id: str, run_id: str, event_json: str | dict[str, Any]) -> dict[str, Any]` annotated with `destructiveHint=False`, `readOnlyHint=False`, and `idempotentHint=False`.
* Declare `record_audit_event` in `mcp_tools/entry-ops-mcp/manifest.json` under `"tools"`.


2. **Implement fixture, stub, and live branches in `record_audit_event`:**
* Validate `pack_id`, `run_id`, and `event_json` (accepting either a `dict` or a valid JSON `str`; `_parse_json_arg` inside `audit_writer.py` accepts both), and load the pack's `catalog.yaml`.
* **Fixture pack branch (`package == "fixtures"`):** Return `{"ok": True, "fixture": True, "mode": "fixture"}` without opening Trino.


* **Stub mode branch (`is_stub_mode()`):** Use `is_stub_mode()` (which treats `"1"`, `"true"`, and `"yes"` as enabled) and return `{"ok": True, "stub": True, "label": "write_audit_event"}` without opening Trino.
* **Live Trino branch:** Resolve `database` from that pack's `catalog.yaml` (failing closed if omitted), call `append_agent_audit_event(run_id, event_json, database)` **positionally with three arguments**, and return `json.loads(...)` of the returned JSON string.




3. **Block both `write_audit_event` and `append_agent_audit_event` on `run_named_write`:**
* Copy the existing `record_checkpoint_input` guard at the top of `run_named_write` (running **before** the catalog lookup, required-param check, or stub path) to fail closed whenever `label in {"write_audit_event", "append_agent_audit_event"}`, returning an error directing callers to `record_audit_event`.
* Remove both `write_audit_event` and `append_agent_audit_event` from `writes:` in the Trino pack catalogs (`packs/claims/catalog/catalog.yaml`, `packs/fnol/catalog/catalog.yaml`, `packs/underwriting/catalog/catalog.yaml`, `packs/retirement_distributions/catalog/catalog.yaml`), while keeping `entry_ops_mcp.audit_writer` importable for `record_audit_event`, `begin_agent_audit_run`, `append_agent_audit_evidence`, and `abandon_agent_audit_run`.
* **Keep `write_audit_event` (`fixture_write: true`) in `packs/retirement_rollovers/catalog/catalog.yaml`:** `test_fixture_write_does_not_need_trino` in `packages/entry-ops-core/tests/test_entry_contract.py` calls `execute()` directly on `packs/retirement_rollovers/catalog/catalog.yaml` with `label="write_audit_event"` and expects `fixture: True` and `mode: "fixture"`. Leaving that fixture label in `retirement_rollovers` preserves `execute()`'s fixture-write contract while `run_named_write` still fails closed on `write_audit_event` for every pack.


* **Keep `promote_audit_run` in `catalog.yaml` (`writes:`):** `closeout-agent.md` (in claims and finserv) and the `DenyAudit` step in `deny-agent.md` call `promote_audit_run` after logging the audit event and expect its `mode: table_append` response.




4. **Preserve `write: write_audit_event` in `packs/*/playbook/playbook.yaml`:**
* Leave `write: write_audit_event` untouched across all playbooks so core routing tests, `evaluations/test_sets/*.json`, and the evaluator's `expected-write` check remain valid.



---

#### Workstream 2: Bundle Permissions, Subagent `mcpServers` Tool Lists & Prompts (`agent_bundles/*`)

Apply across all three bundles (`claims-copilot`, `underwriting-copilot`, `finserv-copilot`):

1. **Update `config.json`:**
* Add `"record_audit_event"` to `mcpServers[0].tools`.
* Add `{"action": "allow", "tool": "entry-ops-mcp__record_audit_event"}` to `permissions`, keeping `entry-ops-mcp__run_named_write` and `entry-ops-mcp__record_checkpoint_and_route` as `"ask"`.




2. **Keep `record_audit_event` off the Orchestrator (`AGENTS.md`):**
* Leave `AGENTS.md` restricted to `intake_and_route`, `record_checkpoint_and_route`, `pre_route_text`, and `list_open_entries`.




3. **Update frontmatter `mcpServers` `tools` lists and prompt bodies in `agents/*.md`:**
* **Audit-only specialists — add `record_audit_event` and remove `run_named_write` only (preserve `run_named_query` where present):**
* Keeps `run_named_query` + `record_audit_event`:
* `claims-copilot/agents/`: `subrogation-agent.md`, `bi-claims-agent.md`
* `finserv-copilot/agents/`: `compliance-copilot.md`, `rmd-copilot.md`, `erisa-review-agent.md`, `exception-queue-agent.md`


* Ends with `record_audit_event` alone:
* `finserv-copilot/agents/`: `distribution-copilot.md`, `rollover-copilot.md`




* **Mixed audit + domain-write specialists — add `record_audit_event` and keep `run_named_write` (plus `run_named_query` where present):**
* `claims-copilot/agents/`: `pd-claims-agent.md`, `litigation-agent.md`, `deny-agent.md`, `human-review-agent.md`, `closeout-agent.md` (keeps `run_named_write` for `promote_audit_run`)
* `underwriting-copilot/agents/`: `risk-engineering-specialist.md`, `underwriting-review-agent.md`
* `finserv-copilot/agents/`: `closeout-agent.md` (keeps `run_named_write` for `promote_audit_run`)


* **Leave untouched (never call `write_audit_event`):**
* `claims-copilot/agents/`: `fnol-agent.md`
* `underwriting-copilot/agents/`: `underwriting-intake-specialist.md`, `senior-underwriter.md`, `rating-specialist.md`
* `finserv-copilot/agents/`: `client-communications-agent.md`


* **Prompt body replacement rule:** In every updated specialist prompt body, replace calls to `run_named_write` with `label` `write_audit_event` by `record_audit_event(pack_id, run_id, event_json)` and keep the exact same `event_json` fields.



---

#### Workstream 3: Evaluations, Migrated Tests & Bundle Rebuild (`evaluations/`, `tests/`, `scripts/build_awc_bundles.py`)

1. **Split `specialist-view-then-write` in `evaluations/evaluators/deterministic-evaluator-v1.json`:**
* Split the sequence check so routes whose expected `write` is `write_audit_event` expect `entry-ops-mcp__record_audit_event`, while domain-write routes continue to expect `entry-ops-mcp__run_named_write`.




2. **Migrate existing tests & add unit tests (`mcp_tools/entry-ops-mcp/tests/`):**
* **Migrate `test_named_write_stubs_after_required_params`:** Move the `write_audit_event` stub assertion to `record_audit_event`, remove the `missing == ["run_id", "event_json"]` assertion on `run_named_write` (since the fail-closed guard runs before catalog required-param validation), and assert `run_named_write` rejects both `write_audit_event` and `append_agent_audit_event`.
* **Migrate `test_rollover_write_does_not_open_trino`:** Update it to call `record_audit_event("retirement_rollovers", ...)` and assert `fixture is True` and `mode == "fixture"` without opening Trino.


* **Add coverage for `record_audit_event`:**
* Registers in MCP `tools/list` with `destructiveHint=False` and `readOnlyHint=False`.
* Stub mode (`is_stub_mode()` with `"1"`, `"true"`, `"yes"`) returns `{"ok": True, "stub": True, "label": "write_audit_event"}` without opening Trino.
* Live mode with `execute_dml` mocked resolves `database` from `catalog.yaml`, calls `append_agent_audit_event(run_id, event_json, database)` with three arguments, and returns the parsed dict for both `dict` and JSON `str` payloads.






3. **Run full test suites and rebuild archives:**
* Run `pytest packages/entry-ops-core`, `pytest mcp_tools/entry-ops-mcp`, and `pytest tests/test_trino_ddl.py`, reporting the updated pass/fail counts.
* Run `python scripts/build_awc_bundles.py` to overwrite `agent_bundles/*/tools/` and rebuild `claims-copilot.tar.gz`, `underwriting-copilot.tar.gz`, and `finserv-copilot.tar.gz` passing all built-in tar audit checks (`<= 64 MiB`, root `AGENTS.md`/`config.json`, zero `.venv`/`__pycache__`/`.pytest_cache`/`.pyc`/`.DS_Store`, relative links only).