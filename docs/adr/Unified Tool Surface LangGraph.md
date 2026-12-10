**Superseded as a work plan.** `entry-ops-mcp` is the sole MCP server. `mcp_tools/named-catalog-mcp/` and `mcp_tools/entry-runtime-mcp/` have been deleted. The text below is the task that produced that cutover.

Copy-paste this final engineering handoff directly to Grok.

---

# Engineering Task (Final): Composite `entry-ops-mcp` Server & Deep Agents Orchestrator Refactor

## Scope & Design Goal

Collapse `named-catalog-mcp` and `entry-runtime-mcp` into a single vendored `uv` MCPB server (**`mcp_tools/entry-ops-mcp`**) so `intake_and_route` runs spine → signals → build → validate → route in-process without returning raw lake rows to the LLM. Retire `agents/intake-agent.md` and `agents/routing-agent.md`. **Keep** `pre_route_text` and `save_entry_artifact`.

---

## Workstream 1: Unified MCPB Server (`mcp_tools/entry-ops-mcp/`)

1. **Consolidate into `mcp_tools/entry-ops-mcp/`:**
* Package as a single `uv` MCPB (`manifest_version: "0.4"`, `trino_host`, `knox_jwt`, `trino_jwt_audience`, `TRINO_CATALOG=iceberg-base`).
* Keep `build_entry_graph`, `validate_entry_graph`, and `route_claim` intact as Python functions in `packages/entry-ops-core` so offline `pytest` suites stay green.
* **Do not delete** `mcp_tools/named-catalog-mcp/` or `mcp_tools/entry-runtime-mcp/` until `entry-ops-mcp` is the sole caller and all three bundle archives rebuild under 64 MiB.


2. **Expose the narrowed MCP tool surface:**

| Tool Name (`config.json`) | Permission | Caller | Behavior |
| --- | --- | --- | --- |
| `entry-ops-mcp__intake_and_route` | **allow** (read-only) | Orchestrator | Runs spine → signals → case builder → validate → route in memory. Leaves `artifact_path`, raw spine, and raw signals out of the tool result. |
| `entry-ops-mcp__record_checkpoint_and_route` | **ask** (destructive) | Orchestrator | Sole checkpoint writer. Calls `record_checkpoint_input` **directly in Python** (never via `run_named_write`), validates `checkpoint_key` and `response_value` against `allowed_values` (even if edited in the Studio approval card), then runs intake on the same `entry_id`. Safe on retry (latest row per `checkpoint_key` wins). |
| `entry-ops-mcp__pre_route_text` | **allow** (read-only) | Orchestrator | Unchanged TF-IDF cosine over `exemplars.yaml` for unstructured text without an `entry_id` (`entry_id` still supersedes cosine). |
| `entry-ops-mcp__list_open_entries` | **allow** (read-only) | Orchestrator | Takes `(pack_id, party_id)`. Maps `claims` → `list_adjuster_open_claims` and `underwriting` → `list_underwriter_open_submissions`. For packs without a queue (`retirement_distributions`, `retirement_rollovers`, `fnol`), returns a clear `"no queue for this pack"` response without inventing a query. |
| `entry-ops-mcp__run_named_query` | **allow** (read-only) | Specialists only | Existing signature (`named_catalog_mcp/server.py`). |
| `entry-ops-mcp__run_named_write` | **ask** (destructive) | Specialists only | Domain writes (`deny_claim`, `create_pd_task`, `convert_fnol_to_claim`, etc.). **Remove `record_checkpoint_input` from the model-callable write catalog** so `run_named_write` rejects it. |
| `entry-ops-mcp__save_entry_artifact` | **allow** | Specialists only | Unchanged; preserves `sms_written` and `user_requested` gates for SMS and letter files. |

3. **`intake_and_route(pack_id, entry_type, entry_id)` legal pack pairs & contract:**
* Enforce this exact allow-list; any other `(pack_id, entry_type)` pair returns an error and no route:



| `pack_id` | `entry_type` | Spine and signals |
| --- | --- | --- |
| `claims` | `claim` | `get_claim_spine`, `get_claim_routing_signals` |
| `fnol` | `fnol` | `get_fnol_spine`, `get_fnol_routing_signals` |
| `underwriting` | `submission` | `get_submission_spine`, `get_submission_routing_signals` |
| `retirement_distributions` | `distribution` | `get_distribution_spine`, `get_distribution_routing_signals` |
| `retirement_rollovers` | `rollover` | `get_rollover_spine`, `get_rollover_routing_signals` |

* Rollovers stay on the fixture catalog.
* **In-memory execution:** Call the case builder and pass the resulting case dict directly into validate and route (leaving `artifact_path`, raw spine, and raw signals out of the tool result; a leftover case file is fine).
* **Validation failure:** Return the validation report directly and do **not** invent a route.
* **Compact route payload:** Return `next_step`, `coworker`, `write`, `task_type_code`, `allowed_tools`, `lane`, `terminal`, `letter_on_request`, `routing_summary`, `checks`, `reason_probe_ids` (for audit/evals; kept out of user-visible reply), and `checkpoint_*` fields (`checkpoint_key`, `checkpoint_prompt`, `allowed_values`, `checkpoint_context`).

---

## Workstream 2: Agent Bundles (`claims-copilot`, `underwriting-copilot`, `finserv-copilot`)

1. **Tool scoping (`config.json`, `mcp.json`, `agents/*.md`):**
* Point `mcp.json` to the single local `tools/entry-ops-mcp` folder.
* In `config.json`, keep `entry-ops-mcp__run_named_query` and `entry-ops-mcp__run_named_write` **off** the Orchestrator. Grant the Orchestrator only `intake_and_route`, `record_checkpoint_and_route`, `pre_route_text`, and `list_open_entries`.
* Because `config.json` permissions are per-tool (not per-label), enforce view-label and write-label limits inside each specialist's `agents/*.md` prompt.
* *Platform note (not a `config.json` change):* Disabling Deep Agents' default `general-purpose` subagent is a harness/platform setting; document it in the deployment notes rather than adding an unsupported `config.json` key.


2. **Retire obsolete subagents & update `AGENTS.md`:**
* Delete `agents/intake-agent.md` and `agents/routing-agent.md` from all three bundles.
* Update `AGENTS.md` (remove leftover CrewAI "Final Answer" wording):
* Run **one** `intake_and_route` per entry, then **one** `task` call to the `coworker` filename.
* When `coworker` is absent and no checkpoint is open, reply directly with `routing_summary` (never expose `reason_probe_ids`).
* On an open checkpoint gate (`checkpoint_prompt` present), show `checkpoint_context`, `checkpoint_prompt`, and `allowed_values`, then stop.
* When the user replies to an open gate, call `record_checkpoint_and_route` with the prior `entry_id` and `checkpoint_key` (ahead of cosine/new-intake rules).




3. **Update `scripts/build_awc_bundles.py`:**
* Vendor one copy of `entry-ops-core` and one copy of each bundle's `packs/` into `tools/entry-ops-mcp/`.
* Rebuild all three `.tar.gz` archives and assert each is `<= 64 MiB`.
* Once verified and sole-caller confirmed, delete `mcp_tools/named-catalog-mcp/` and `mcp_tools/entry-runtime-mcp/`.



---

## Workstream 3: Evaluations & Verification

1. **Update `evaluations/evaluators/deterministic-evaluator-v1.json`:**
* Update `route-sequence` from the old 5-tool sequence (`build_entry_graph`, etc.) to expect `entry-ops-mcp__intake_and_route`, keeping specialist traces checking `run_named_query` → `run_named_write` when `coworker` is set.


2. **Run and report exact pass/fail counts:**
* `packages/entry-ops-core`: full `pytest` suite passing.
* `mcp_tools/entry-ops-mcp`: full `pytest` suite passing, plus new tests verifying:
* `intake_and_route` enforces the 5 legal `(pack_id, entry_type)` pairs, rejects mismatches, returns validation failure without inventing a route, and returns the compact payload (including `letter_on_request`; excluding `artifact_path`, raw spine, and raw signals).
* `run_named_write` rejects `record_checkpoint_input`; `record_checkpoint_and_route` calls the Python checkpoint writer directly, rejects undeclared keys or disallowed values, and re-routes safely on retry.
* `list_open_entries(pack_id, party_id)` routes `claims` and `underwriting` to their queue labels and returns `"no queue for this pack"` for retirement packs and `fnol`.


* `tests/test_trino_ddl.py`: passing.
* `scripts/build_awc_bundles.py`: all three `.tar.gz` archives build cleanly and are `<= 64 MiB`.