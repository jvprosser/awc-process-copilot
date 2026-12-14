### Engineering Task (Final): Model-Agnostic Deterministic Routing Guardrails Across All Three Bundles

#### Scope & Goal

Eliminate model-dependent routing drift (where `gpt-4o` loads a skill and guesses a specialist via `task` instead of calling `intake_and_route` first, while `nemotron-super-3.5-vl` calls `intake_and_route` first) across **`claims-copilot`**, **`underwriting-copilot`**, and **`finserv-copilot`**—without altering any Python routing logic, playbook YAML, or MCP server behavior.

---

#### Workstream 1: Strip Semantic Keywords from All 21 Subagent `description` Frontmatter Fields (`agent_bundles/*/agents/*.md`)

Deep Agents injects every subagent's YAML frontmatter `description` directly into the Orchestrator's `task` tool schema. Remove all domain/keyword prose from the frontmatter `description` across all 21 `agents/*.md` files and replace each `description` with a pure routing-key string:

```yaml
description: "Internal target for coworker='<Exact Playbook Coworker Name>'. Invoke ONLY after intake_and_route or record_checkpoint_and_route returns this exact coworker value. Never invoke directly from user text."

```

Apply this exact frontmatter `description` to all 21 subagent files on disk:

1. **`agent_bundles/claims-copilot/agents/` (8 files):**
* `pd-claims-agent.md` → `PD Claims Agent`
* `bi-claims-agent.md` → `BI Claims Agent`
* `litigation-agent.md` → `Litigation Agent`
* `subrogation-agent.md` → `Subrogation Agent`
* `closeout-agent.md` → `Closeout Agent`
* `deny-agent.md` → `Deny Agent`
* `human-review-agent.md` → `Human Review Agent`
* `fnol-agent.md` → `FNOL Agent`


2. **`agent_bundles/underwriting-copilot/agents/` (5 files):**
* `underwriting-review-agent.md` → `Underwriting Review Agent`
* `underwriting-intake-specialist.md` → `Underwriting Intake Specialist`
* `risk-engineering-specialist.md` → `Risk Engineering Specialist`
* `senior-underwriter.md` → `Senior Underwriter`
* `rating-specialist.md` → `Rating Specialist`


3. **`agent_bundles/finserv-copilot/agents/` (8 files — use the exact filenames on disk):**
* `distribution-copilot.md` → `Distribution Ops Agent`
* `rmd-copilot.md` → `RMD Ops Agent`
* `exception-queue-agent.md` → `Exception Queue Agent`
* `client-communications-agent.md` → `Client Communications Agent`
* `compliance-copilot.md` → `Compliance Ops Agent`
* `closeout-agent.md` → `Closeout Agent`
* `erisa-review-agent.md` → `ERISA Review Agent`
* `rollover-copilot.md` → `Rollover Ops Agent`



---

#### Workstream 2: Require `intake_and_route` First in All 5 `SKILL.md` Files (`agent_bundles/*/skills/*/SKILL.md`)

The five `SKILL.md` files currently do not name specialists, so keep them free of specialist role names and make each one explicitly enforce `intake_and_route` first with its `(pack_id, entry_type)` pair:

1. **`agent_bundles/claims-copilot/skills/claims/SKILL.md`:** State that auto claims use `pack_id="claims"` and `entry_type="claim"`, the Orchestrator must call `entry-ops-mcp__intake_and_route(pack_id="claims", entry_type="claim", entry_id="<id>")` first, and only the returned `coworker` field selects a subagent.
2. **`agent_bundles/claims-copilot/skills/fnol/SKILL.md`:** State `pack_id="fnol"` and `entry_type="fnol"`, require `intake_and_route` first, and delegate only to the returned `coworker`.
3. **`agent_bundles/underwriting-copilot/skills/underwriting/SKILL.md`:** State `pack_id="underwriting"` and `entry_type="submission"`, require `intake_and_route` first, and delegate only to `blocking_route.coworker` or `active_lanes[*].coworker`.
4. **`agent_bundles/finserv-copilot/skills/retirement_distributions/SKILL.md` & `retirement_rollovers/SKILL.md`:** State `(pack_id="retirement_distributions", entry_type="distribution")` and `(pack_id="retirement_rollovers", entry_type="rollover")`, require `intake_and_route` first, and delegate only to the returned `coworker`.

---

#### Workstream 3: Enforce Hard Pre-Delegation Gate in `AGENTS.md` & `entry_id` + `next_step` Bounce-Back Guard in `agents/*.md`

1. **Orchestrator hard pre-delegation gate (`agent_bundles/*/AGENTS.md` in all 3 bundles):**
* Preserve all existing **Step 1 checkpoint reply handling** in `claims-copilot/AGENTS.md` (so a checkpoint reply calls `record_checkpoint_and_route` and then `task` without re-running `intake_and_route`) and preserve **parallel lane fan-out** in `underwriting-copilot/AGENTS.md`.
* Add an explicit hard invariant governing all delegations:
* **Never call `task` (never invoke any specialist subagent) unless `entry-ops-mcp__intake_and_route` or `entry-ops-mcp__record_checkpoint_and_route` has already executed in the current turn and returned a non-null `coworker` (or `blocking_route.coworker` / `active_lanes[*].coworker`).**
* Loading a skill only identifies `(pack_id, entry_type)`; it **never** selects a subagent.


* Include the bundle's `(pack_id, entry_type)` lookup table directly inside `AGENTS.md` so the Orchestrator can call `intake_and_route` as its very first tool call without needing an extra skill-load turn first.


2. **Specialist bounce-back guard (`agent_bundles/*/agents/*.md` in all 21 files):**
* Add a top-level guard at the start of every specialist prompt (before any `run_named_query`, `run_named_write`, `record_audit_event`, or `save_entry_artifact` instructions):
* **Route payload check (`entry_id` and `next_step` only — do NOT require `routing_summary`):** Verify the delegation includes both `entry_id` and `next_step` from `intake_and_route` or `record_checkpoint_and_route` (single-route delegations, `RequestSubro*` checkpoint delegations, Blocking Mode delegations, Parallel Lane slices, and Underwriting consolidated writes all pass `entry_id` and `next_step`, whereas single-route and Blocking Mode delegations do not pass `routing_summary`).
* **Bounce back immediately if missing:** If `entry_id` or `next_step` is missing (meaning the Orchestrator guessed this subagent directly from user text without running `intake_and_route`), **do not call any MCP tool**—immediately return: `"Missing route payload — run intake_and_route first."`





---

#### Workstream 4: Verification & Bundle Rebuild

Run and report exact pass/fail counts for:

1. **Bundle prompt-hygiene test (`tests/test_bundle_routing_guards.py`):**
* Parse the YAML frontmatter block (`---` ... `---` at the top of each file) for all 21 `agents/*.md` files across `claims-copilot`, `underwriting-copilot`, and `finserv-copilot`, asserting `description` starts with `"Internal target for coworker="` and matches the exact coworker mapped in that bundle's `AGENTS.md`.
* Assert every `agents/*.md` file contains `"Missing route payload — run intake_and_route first."` and does not require `routing_summary` in its bounce-back check.
* Assert every `AGENTS.md` contains the hard pre-delegation gate (`intake_and_route` or `record_checkpoint_and_route` before `task`).
* Assert none of the 5 `SKILL.md` files mention any specialist subagent role names and all 5 require calling `intake_and_route` first.


2. **Existing test suites (confirm zero regressions):**
* `packages/entry-ops-core`: `135 passed`
* `mcp_tools/entry-ops-mcp`: `128 passed`
* `tests/test_compile_precedents.py`: `2 passed`
* `tests/test_trino_ddl.py`: `2 passed`


3. **Rebuild all three bundles (`scripts/build_awc_bundles.py`):**
* Confirm `claims-copilot.tar.gz`, `underwriting-copilot.tar.gz`, and `finserv-copilot.tar.gz` rebuild cleanly (`<= 64 MiB`, clean tar audit).