### Engineering Task (Final / Ready to Implement): Fix R4.1a Autonomous `WAIVE` Bypass & `task` Call Shape (`claims-copilot`)

#### Scope & Guardrails
Prompt-only edits to **two files**:
- `agent_bundles/claims-copilot/AGENTS.md`
- `agent_bundles/claims-copilot/agents/subrogation-agent.md`

Explicitly out of scope (do **not** modify):
- `agent_bundles/claims-copilot/config.json` (do **not** add `max_steps`; leave `record_checkpoint_and_route` on `"allow"`—prompt STOP is the compensating control while `"allow"` stays in place).
- Playbooks, MCP server Python code, and `packs/claims/precedents/subro_waiver_approved.md` (currently contains only `pursue-1` / `PURSUE`; do not regenerate or edit precedents, and do not touch `docs/subro-waive-precedent-demo.md`).
- Other bundles (`underwriting-copilot`, `finserv-copilot`, `fnol-voice-copilot`, `pack-studio-copilot`).
- Existing uncommitted edits already present on `cutover/generic-only-core` under `packs/` and vendored `tools/` (leave them intact; do not stash or revert them).

---

#### 1. `agent_bundles/claims-copilot/AGENTS.md` (Orchestrator)
- **Preserve the existing routing-guard sentence verbatim:** Keep the existing ``Never call `task` unless `intake_and_route` or `record_checkpoint_and_route` `` guard sentence intact so `tests/test_bundle_routing_guards.py` keeps passing.
- **Add an Open-Checkpoint STOP Rule above Step 1 (covers both route tools without disabling Step 1):**
  - Whenever **any** route result in the current turn—from **either** `intake_and_route` **or** `record_checkpoint_and_route`—returns a non-empty `checkpoint_prompt` (e.g., `RequestSubroDecision`, `RequestSubroPursueReason`, `RequestSubroWaiveReason`), delegate to `coworker` (`subrogation-agent`), relay the specialist's presentation verbatim (preserving **all** `Team Precedent` bullets when returned, the six `checkpoint_context` figures, `checkpoint_prompt`, and `allowed_values` when present), and **END THE TURN immediately** to wait for a message from the human user.
  - **NEVER** call `record_checkpoint_and_route` again in the same turn, and **NEVER** treat a subagent's output or rationale as a human reply or override reason.
  - Explicitly state that Step 1 still applies on a **later user turn** replying to an open checkpoint (`PURSUE`, `WAIVE`, or free-text `subro_override_reason`) and on an explicit direct command with no gate open (e.g., the existing *"Waive subrogation on claim 405"* example)—calling `record_checkpoint_and_route` once with the prior `entry_id`, `checkpoint_key`, and forwarded `run_id`.
- **Rewrite Step 5's existing `"Pass entry_id, run_id, ..."` sentence (around line 35):**
  - Do **not** leave the old `"Pass entry_id, run_id, ..."` wording in place as kwargs bait. Rewrite it so all route and checkpoint fields (`pack_id`, `entry_type`, `entry_id`, `run_id`, `next_step`, `coworker`, `lane`, `checkpoint_key`, `checkpoint_prompt`, `allowed_values` when present, and `checkpoint_context`) are placed **inside the single `description` string**.
- **Strict `task` tool call rule:**
  - Instruct: *"Call `task` with ONLY two keyword arguments: `description` (a single string containing all route/checkpoint fields above) and `subagent_type` (the target specialist's table `name` — filename **without** `.md`, e.g., `subrogation-agent`, NOT `subrogation-agent.md`). Never pass `entry_id`, `run_id`, or other route fields as extra keyword arguments."*
  - *(Note: `subagent_type` matches Deep Agents' runtime error observed in live/stub traces; confirm the exact `task` schema parameter name in Agent Studio during manual testing if a mismatch appears.)*
- **Neutral delegation wording on open checkpoints:**
  - For any route with a non-empty `checkpoint_prompt`, forbid writing `"must choose"`, `"decide"`, or `"execute OpenSubrogationCase/WaiveSubrogation"` inside `task.description`. Require this exact instruction:
    > *"Present the checkpoint_context figures, every Team Precedent bullet verbatim (when applicable), checkpoint_prompt, and allowed_values (when present) for the human adjuster, then stop. Do NOT pick, recommend, or output a Decision or reason, and do NOT call record_audit_event."*

---

#### 2. `agent_bundles/claims-copilot/agents/subrogation-agent.md` (Specialist)
Preserve the existing YAML frontmatter `description` and bounce-back guard, and update the `RequestSubro*` gate branch (`RequestSubroDecision`, `RequestSubroPursueReason`, `RequestSubroWaiveReason`):
- **Forbid decisions and recommendations:** Never output `Decision:`, `Recommendation:`, a chosen option, or a fabricated rationale on any `RequestSubro*` gate—even if `task.description` asks to choose or execute.
- **Scope `get_checkpoint_precedent`:** Call `get_checkpoint_precedent(pack_id="claims", checkpoint_key="subro_waiver_approved")` **only** when `checkpoint_key == "subro_waiver_approved"`. Do **not** call it on `RequestSubroPursueReason` / `RequestSubroWaiveReason` (which use `subro_override_reason` and have no `allowed_values`).
- **Verbatim precedent output (replace `"short Team Precedent summary"`):** Output **every** bullet returned by `get_checkpoint_precedent` verbatim (no summarizing, rephrasing, or dropping bullets) alongside the six `checkpoint_context` figures, `checkpoint_prompt`, and `allowed_values` **when present**.
- **Stop cleanly:** End immediately without calling `record_audit_event`.

---

#### 3. Gate A — Code Complete (In-Repo Implement Pass)
1. Edit `agent_bundles/claims-copilot/AGENTS.md` and `agent_bundles/claims-copilot/agents/subrogation-agent.md` first.
2. Run `python3 scripts/build_awc_bundles.py --bundle claims-copilot` (note: this recopies the current `packs/` tree into `tools/` and packs the archive; it does not edit `AGENTS.md` or `config.json`). Confirm `agent_bundles/claims-copilot.tar.gz` passes the tar audit (`<= 64 MiB`).
3. Run `python3 -m pytest tests/` and confirm `test_bundle_routing_guards.py` passes (note: this is regression cover only—it does not verify the STOP behavior or `task` kwargs).
4. Confirm this task's edits touch **only** `AGENTS.md` and `subrogation-agent.md` (plus the rebuilt `claims-copilot.tar.gz` / vendored bundle artifacts)—do **not** edit `config.json` or `packs/`. Report exact `git diff -- agent_bundles/claims-copilot/AGENTS.md agent_bundles/claims-copilot/agents/subrogation-agent.md` and test counts.

---

#### 4. Gate B — Manual Verification in Agent Studio (Human / Playground — Separate From Code Complete)
Upload the rebuilt `agent_bundles/claims-copilot.tar.gz` as a fresh draft (delete prior draft first, disable `general-purpose` subagent), open **New chat** / fresh stub session, and run on **`trino_stub_mode = 1` with Claim `401`** *(or live Trino with Claim `411` once demo data is loaded — do **not** use live Claim `401`, which already has subrogation case `8801` and routes to `R1.4` `PdClaimsReview`)*:
- **Check A — `R4.1a` stop (`Please process claim 401` on `trino_stub_mode = 1`):** Single `task` call (no kwargs error retry, `subagent_type: "subrogation-agent"`), zero `Decision:` / `Recommendation:` block, `pursue-1` bullet relayed verbatim (confirming disk currently has `PURSUE` only), **zero** `record_checkpoint_and_route` calls in Turn 1, no `record_audit_event`, no `max_steps_exceeded`.
- **Check B — User `WAIVE` reply (same session: `WAIVE — uneconomical recovery under $1,000`):** Step 1 still fires, calling `record_checkpoint_and_route` once, routing to `R4.1b` (`WaiveSubrogation`), and logging `record_audit_event`.
- **Check C — Bare `PURSUE` follow-up (fresh `trino_stub_mode = 1` session: `401` → bare `PURSUE`):** Step 1 calls `record_checkpoint_and_route`, receives `RequestSubroPursueReason` (non-empty `checkpoint_prompt`, `checkpoint_key="subro_override_reason"`, no `allowed_values`), skips `get_checkpoint_precedent`, relays the prompt without inventing a reason, and **stops** with zero second `record_checkpoint_and_route` call in that turn.
- *(Optional Check D — example only:)* There is no repo seed or stub fixture for Claim `405`; verify via diff inspection that Step 1 still covers explicit direct waiver commands (e.g., *"Waive subrogation on claim 405"*).