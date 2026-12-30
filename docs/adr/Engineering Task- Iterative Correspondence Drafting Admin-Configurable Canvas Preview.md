All four blockers and all eight minor gaps are now locked in the revised brief below—ready to switch Grok to **Agent** mode and execute.

**Summary of what is locked in this revision:**

* **Blocker 1 (`/scratchpad` carve-out):** Preserves the ban on browsing `/scratchpad` for tool/pack discovery while explicitly carving out `/scratchpad/drafts/` for Orchestrator correspondence staging (and `/artifacts/outputs/` when Canvas preview is active).
* **Blocker 2 (Built-in tools vs. `config.json`):** Keeps `config.json` `permissions` strictly to `entry-ops-mcp__*` tools (relying on Agent Studio `1.2.0`'s built-in Deep Agents file/Canvas tools so **Validate** stays green) and adds a `/tools` built-in check as Gate B Step 0.


* **Blocker 3 (PD automatic saves & re-drafts):** Explicitly exempts `pd-claims-agent`'s automatic `CollectIncidentReportNumber` SMS and `create_pd_task`'s `RequestPoliceReport` letter, and locks both the send-as-is path (reuse existing `document_id` + `sha256`, no duplicate save) and the revise/re-draft path (stage edit in `/scratchpad/drafts/`, mint a new WORM `document_id` + `sha256` on commit).


* **Blocker 4 (Template → `doc_type` → `artifact_type` mapping):** Locks the deterministic stem mapping across all 11 templates in `underwriting-messages`, `claims-messages`, and `finserv-messages` (verified against disk in Step 0).


* **All 8 minor gaps:** Locked `canvas_preview_mode` on `save_entry_artifact` (success + failure, all modes) and on successful `intake_and_route` / `record_checkpoint_and_route` only (omitted on error/invalid-graph dicts); silent pure normalization (including unexpanded `${user_config.canvas_preview_mode}` for `fnol-voice-copilot` -> `"on_request"`); exact `PYTHONPATH` pytest commands; strict Canvas trigger phrasing (`"Preview the letter in Canvas"` / `"Show this in Canvas"` / `"Give me a downloadable copy"`); user-requested SMS staging; and `"on_request"` fallback whenever a follow-up turn has not seen the key.



---

```markdown
### Engineering Task (Locked — Clean Slate): Iterative Correspondence Drafting & Admin-Configurable Canvas Preview (`claims-copilot`, `underwriting-copilot`, `finserv-copilot`)

#### Goal
Add multi-turn conversational correspondence drafting (backed by thread-checkpointed `/scratchpad/drafts/`) and optional Agent Studio **Canvas** preview (`present_files` over `/artifacts/outputs/`) across the three operational correspondence bundles (`claims-copilot`, `underwriting-copilot`, `finserv-copilot`), governed by an **admin-settable deployment parameter**: `canvas_preview_mode`.

- **Default (`canvas_preview_mode = "on_request"`):** Drafts and conversational revisions stay in `/scratchpad/drafts/` and chat text; the Orchestrator copies the draft to `/artifacts/outputs/` and calls `present_files` **only when the user explicitly requests a Canvas preview or downloadable copy**.
- **Admin override values:** `"on_request"` (default), `"every_revision"` (refresh Canvas on initial draft and every revision), or `"off"` (never call `present_files`).
- **Clean WORM/forensic commit boundary:** Orchestrator-owned user-requested drafts and wording tweaks happen in `/scratchpad/drafts/` via `write_file` / `edit_file` — `save_entry_artifact` runs **only** once the draft is finalized to save or send, so rough edits do not pollute WORM storage, `agent_ops.entry_document`, or `agent_run_evidence`.
- **PD deterministic save exemption:** `pd-claims-agent.md` automatic `CollectIncidentReportNumber` SMS saves and `create_pd_task`'s automatic `RequestPoliceReport` letter saves remain exempt and unchanged.

---

#### Step 0 — Read-Only Inspection Before Editing
1. `mcp_tools/entry-ops-mcp/src/entry_ops_mcp/intake.py`, `document_store.py`, `server.py`, and `manifest.json` (confirm exact `save_entry_artifact` gates for `letter` and `sms`, `send_email_message` / `send_sms_message` signatures, and how `intake_and_route` / `record_checkpoint_and_route` build success vs. error dicts).
2. `agent_bundles/{claims-copilot,underwriting-copilot,finserv-copilot}/{config.json,mcp.json,AGENTS.md}` and `skills/*-messages/SKILL.md`.
3. Verify the exact filenames on disk under:
   - `agent_bundles/underwriting-copilot/skills/underwriting-messages/templates/`
   - `agent_bundles/claims-copilot/skills/claims-messages/templates/`
   - `agent_bundles/finserv-copilot/skills/finserv-messages/templates/`
4. `agent_bundles/{claims-copilot,underwriting-copilot,finserv-copilot}/agents/*.md` and `tests/test_bundle_routing_guards.py`.

#### Scope & Boundaries
- **Edit:**
  - `mcp_tools/entry-ops-mcp/src/entry_ops_mcp/intake.py`, `server.py` (or `document_store.py`), `manifest.json`
  - `mcp_tools/entry-ops-mcp/tests/test_canvas_preview_config.py` (new) + update any closed-key assertions if needed
  - `agent_bundles/{claims-copilot,underwriting-copilot,finserv-copilot}/{config.json,mcp.json,AGENTS.md}`
  - `agent_bundles/{claims-copilot,underwriting-copilot,finserv-copilot}/skills/*-messages/SKILL.md`
  - `agent_bundles/{claims-copilot,underwriting-copilot,finserv-copilot}/agents/*.md` (add explicit no-`present_files` / no-`/scratchpad/drafts/` guardrail line)
  - `tests/test_bundle_routing_guards.py`
- **Do NOT edit:**
  - `packages/entry-ops-core/`
  - `mcp_tools/pack-authoring-mcp/`, `agent_bundles/pack-studio-copilot/`, or `agent_bundles/fnol-voice-copilot/` prompts/configs (rebuild `fnol-voice-copilot.tar.gz` only so its vendored `entry-ops-mcp` stays in sync)
  - `packs/*/playbook/playbook.yaml`, `packs/*/catalog/catalog.yaml`, or `ddl/`
  - Existing literal `egressRules`, CDF `user_config` keys, or `entry-ops-mcp__*` permission entries in `config.json`
  - Hand-edited files under `agent_bundles/*/tools/` (always rebuild via `scripts/build_awc_bundles.py`)
  - Unrelated dirty files already on the branch (do not stash or revert)

---

#### Locked Architectural Decisions (Resolve All Prior Blockers & Gaps)

1. **Built-in file & Canvas tools (`config.json` `permissions`):**
   - Keep `config.json` `permissions` strictly to `entry-ops-mcp__*` tools — do **not** add `write_file`, `edit_file`, `read_file`, or `present_files` to `config.json` `permissions`.
   - Rely on Agent Studio `specVersion: "1.2.0"`'s default built-in Deep Agents filesystem and Canvas tools so **Edit → Validate** is guaranteed to pass. Gate B Step 0 explicitly runs `/tools` in the Test Harness to verify the runtime built-in tool names before executing the Canvas smoke flow.

2. **`/scratchpad` carve-out in `AGENTS.md`:**
   - Update line 5 of `agent_bundles/underwriting-copilot/AGENTS.md` (and any matching `/scratchpad` ban in `claims-copilot/AGENTS.md` or `finserv-copilot/AGENTS.md`) to keep the discovery ban while carving out correspondence drafts:
     *"Do not search, browse `/`, or read `/scratchpad` to find tools or pack data. The only permitted use of `/scratchpad` is staging user-requested correspondence drafts under `/scratchpad/drafts/` (and copying to `/artifacts/outputs/` when Canvas preview is active)."*

3. **Template → `<doc_type>` → `artifact_type` mapping (verify filenames on disk in Step 0):**
   - Rule: `<doc_type>` is the exact template filename stem without `.md`; draft path is `/scratchpad/drafts/<pack_id>_<entry_id>_<doc_type>.md`; Canvas preview path is `/artifacts/outputs/<pack_id>_<entry_id>_<doc_type>.md`; `artifact_type` passed to `save_entry_artifact` is `"sms"` for `*_sms.md` templates and `"letter"` for all other templates:

   | Bundle | Template Path | `<doc_type>` | `artifact_type` |
   | :--- | :--- | :--- | :--- |
   | `underwriting-copilot` | `templates/decline_letter.md` | `decline_letter` | `letter` |
   | `underwriting-copilot` | `templates/referral_notice.md` | `referral_notice` | `letter` |
   | `underwriting-copilot` | `templates/quote_binder_notice.md` | `quote_binder_notice` | `letter` |
   | `claims-copilot` | `templates/deny_letter.md` | `deny_letter` | `letter` |
   | `claims-copilot` | `templates/police_report_request.md` | `police_report_request` | `letter` |
   | `claims-copilot` | `templates/incident_report_sms.md` | `incident_report_sms` | `sms` |
   | `claims-copilot` | `templates/subrogation_notice.md` | `subrogation_notice` | `letter` |
   | `claims-copilot` | `templates/litigation_notice.md` | `litigation_notice` | `letter` |
   | `finserv-copilot` | `templates/client_notice.md` | `client_notice` | `letter` |
   | `finserv-copilot` | `templates/distribution_confirmation.md` | `distribution_confirmation` | `letter` |
   | `finserv-copilot` | `templates/rollover_status_notice.md` | `rollover_status_notice` | `letter` |

   *(If any template filename on disk differs from the table above, use the exact on-disk stem in `SKILL.md` and `AGENTS.md` and report it.)*

4. **PD deterministic saves & later user-requested re-draft / send path (`claims-copilot`):**
   - `pd-claims-agent.md` keeps its automatic deterministic `CollectIncidentReportNumber` SMS save and `create_pd_task`'s automatic `RequestPoliceReport` letter save completely unchanged.
   - **Sending an already-stored PD letter or SMS as-is:** If the user asks to send a police-report letter or incident-report SMS that was already stored in WORM storage (without requesting text edits) and `document_id` + `sha256` are already in context (or retrieved via `list_entry_documents` / `read_entry_document`), do **not** call `save_entry_artifact` again; confirm a real recipient and call `send_email_message` / `send_sms_message` directly with that existing `document_id` and `sha256`.
   - **Revising or re-drafting an already-stored PD letter or SMS:** If the user asks to edit or re-draft it, load the stored text via `read_entry_document` (or populate the template from `letter_facts`), stage the revision in `/scratchpad/drafts/claims_<entry_id>_<doc_type>.md`, iterate via `edit_file`, and when finalized call `save_entry_artifact` once to mint a **new** immutable WORM `document_id` + `sha256`, then pass that new `document_id` + `sha256` to `send_email_message` / `send_sms_message`.

---

#### Workstream 1: Admin-Settable `canvas_preview_mode` Parameter (`entry-ops-mcp` + Bundle Configs)

1. **Pure, silent normalization helper in `mcp_tools/entry-ops-mcp/src/entry_ops_mcp/` (shared helper imported by `intake.py` and `server.py`):**
   - `ALLOWED_CANVAS_PREVIEW_MODES = ("on_request", "every_revision", "off")`
   - `get_canvas_preview_mode() -> str`:
     - Read `os.getenv("CANVAS_PREVIEW_MODE", "on_request")`.
     - Normalize with `.strip().lower()`.
     - **Pure fail-safe fallback (no logger calls):** If blank or not in `ALLOWED_CANVAS_PREVIEW_MODES` (including an unexpanded placeholder such as `"${user_config.canvas_preview_mode}"` when `fnol-voice-copilot` does not forward the key), return `"on_request"` silently without raising.

2. **Exact response propagation rules (zero extra MCP round-trips; `packages/entry-ops-core` untouched):**
   - **`intake_and_route` & `record_checkpoint_and_route`:** Attach `"canvas_preview_mode": get_canvas_preview_mode()` on every **successful** route return dict (live, stub, and fixture modes). Keep **error and invalid-graph** return dicts minimal without `canvas_preview_mode` (matching existing `run_id` omission on error/invalid-graph returns).
   - **`save_entry_artifact` (MCP wrapper in `server.py`):** Attach `"canvas_preview_mode": get_canvas_preview_mode()` on **every** return dict — both success and failure returns across live, stub, and fixture modes.

3. **Wire `canvas_preview_mode` in `manifest.json`, `mcp.json`, and `config.json`:**
   - **`mcp_tools/entry-ops-mcp/manifest.json`:**
     - Under `server.mcp_config.env`: add `"CANVAS_PREVIEW_MODE": "${user_config.canvas_preview_mode}"`.
     - Under `user_config`: add:
       ```json
       "canvas_preview_mode": {
         "type": "string",
         "title": "Canvas Preview Mode",
         "description": "Controls when correspondence drafts render in Agent Studio Canvas: 'on_request' (default, only when user asks), 'every_revision', or 'off'.",
         "required": false,
         "default": "on_request"
       }
       ```
   - **`agent_bundles/{claims-copilot,underwriting-copilot,finserv-copilot}/mcp.json`:**
     - Forward `"canvas_preview_mode": "${user_config.canvas_preview_mode}"` inside `mcpServers["entry-ops-mcp"].user_config`.
   - **`agent_bundles/{claims-copilot,underwriting-copilot,finserv-copilot}/config.json`:**
     - Add `"canvas_preview_mode": {"type": "string", "sensitive": false}` to `user_config`.
     - Leave `egressRules`, `mcpServers`, and `permissions` untouched.
   - **`agent_bundles/fnol-voice-copilot/`:**
     - Leave `mcp.json` and `config.json` untouched; `get_canvas_preview_mode()` safely resolves unforwarded/unexpanded env values to `"on_request"`.

---

#### Workstream 2: Iterative Scratchpad Drafting & Conditional Canvas Preview (`AGENTS.md` + `*-messages/SKILL.md`)
Update the **User-Requested Message / Letter / SMS Workflow** in:
- `agent_bundles/claims-copilot/AGENTS.md` & `skills/claims-messages/SKILL.md`
- `agent_bundles/underwriting-copilot/AGENTS.md` & `skills/underwriting-messages/SKILL.md`
- `agent_bundles/finserv-copilot/AGENTS.md` & `skills/finserv-messages/SKILL.md`

Enforce this exact lifecycle:
1. **Explicit user-request gate (unchanged):**
   - Enter the Orchestrator correspondence workflow **only** when the user explicitly asks to draft, revise, preview in Canvas, save, or send a letter, email, notice, or SMS. Never auto-draft on a `"process <entry>"` turn when `letter_on_request` is `false`; treat specialist `letter_facts` as passive reference data.
2. **Stage initial draft in `/scratchpad/drafts/` (letters AND user-requested SMS):**
   - Load the bundle's `*-messages` skill and read the matching template directly using the exact template table in `SKILL.md` (do not waste steps on `Find files`).
   - Populate placeholders strictly from `letter_facts` / `routing_summary` (preserving compliance/legal clauses verbatim; never inventing dates, amounts, or contact details; for police-report requests always cite `incident_report_number`, never `claim_id` or `next_step`).
   - Write the draft to `/scratchpad/drafts/<pack_id>_<entry_id>_<doc_type>.md` using `write_file`.
   - Display the complete draft in chat (channel, recipient, subject if email, and full body).
   - **Do NOT call `save_entry_artifact` yet** if the user only asked to draft or review. Call `save_entry_artifact` on the same turn only if the user explicitly asked to save or send right away (and in that case still stage the file first or commit the exact drafted text).
3. **Iterative conversational revisions (Turns 2+):**
   - When the user asks for wording changes (or pastes replacement paragraphs / attaches redlined text), apply targeted edits to `/scratchpad/drafts/<pack_id>_<entry_id>_<doc_type>.md` via `edit_file`.
   - Never re-run `intake_and_route` on a same-conversation revision, and never drop verified `letter_facts` or mandatory compliance clauses.
   - Display the updated draft in chat.
4. **Canvas preview policy (governed by `canvas_preview_mode`; default to `"on_request"` if omitted after compaction or on a follow-up that never saw the key):**
   - **`"on_request"` (default):** Do **not** write `/artifacts/outputs/` or call `present_files` during initial drafting, routine edits, or ordinary requests like `"Draft the decline letter"` / `"Show me the draft"`. **Only** when the user explicitly requests a Canvas preview or downloadable file (e.g., `"Preview the letter in Canvas"`, `"Show this in Canvas"`, `"Give me a downloadable copy"`):
     1. Write the current draft to `/artifacts/outputs/<pack_id>_<entry_id>_<doc_type>.md`.
     2. Call `present_files` with that single exact file path (never pass `paths: []`).
   - **`"every_revision"`:** On the initial draft and after every `edit_file` revision, write the updated draft to `/artifacts/outputs/<pack_id>_<entry_id>_<doc_type>.md` and call `present_files` with that exact file path.
   - **`"off"`:** Never write to `/artifacts/outputs/` and never call `present_files`. If the user asks for a Canvas preview, state plainly that Canvas preview is disabled by administrator configuration and display the full draft in chat.
5. **Final governed commit & `ask`-gated send:**
   - When the user confirms saving or sending (e.g., `"Looks good, save it"` or `"Send it to underwriter-test@example.com"`):
     1. Read the finalized text verbatim from `/scratchpad/drafts/<pack_id>_<entry_id>_<doc_type>.md` via `read_file` (or reuse an existing already-stored PD `document_id` + `sha256` without re-saving if sending an unedited deterministic PD artifact).
     2. Call `save_entry_artifact` once with `pack_id`, `entry_type`, `entry_id`, `run_id`, `artifact_type` (`"letter"` or `"sms"` from the locked table), `content`, and required gate flags (`user_requested=True` for `letter`; for user-requested `sms`, pass the exact gate flag(s) required by `document_store.py` verified in Step 0 — `sms_written=True` and `user_requested=True`).
     3. If sending and a real (non-placeholder) recipient email/phone is present, call `send_email_message` or `send_sms_message` passing `run_id`, `document_id`, and `sha256` from the `save_entry_artifact` receipt (triggering the `ask` approval card; never pass placeholders). If no real contact is present, stop after saving and ask for the recipient email/phone; on the next turn when the user supplies the contact, call `send_email_message` / `send_sms_message` directly with the saved `document_id` and `sha256` without re-running `intake_and_route` or `save_entry_artifact`.

**Mandatory prompt & skill invariants to preserve verbatim:**
- Every `SKILL.md` keeps valid YAML frontmatter at byte 0 (`name`, `description`), contains the literal string `intake_and_route`, and contains **zero** specialist coworker names.
- Every `AGENTS.md` preserves verbatim: ``Never call `task` unless `intake_and_route` or `record_checkpoint_and_route` ``, Open-Checkpoint STOP rule, strict 2-arg `task` (`description` + `subagent_type` without `.md`), `underwriting-copilot`'s `parallel_lanes` header strings, and `claims-copilot`'s `**Team Precedent (informational only)**` relay rule.

---

#### Workstream 3: Subagent Isolation & Guard Tests
1. **Operational subagent prompts (`agent_bundles/{claims-copilot,underwriting-copilot,finserv-copilot}/agents/*.md`):**
   - Add one explicit guardrail line to every operational subagent prompt:
     *"Never call `present_files` (including empty `paths: []`) and never write to `/artifacts/outputs/` or `/scratchpad/drafts/`; only the Orchestrator handles user-requested correspondence drafts and Canvas previews."*
   - Keep `pd-claims-agent.md`'s deterministic `CollectIncidentReportNumber` SMS and `RequestPoliceReport` letter rules untouched.
   - Preserve every specialist's YAML frontmatter `description` and `entry_id` + `next_step` bounce-back guard verbatim.

2. **Guard tests (`tests/test_bundle_routing_guards.py`):**
   - Assert `canvas_preview_mode` is declared as a non-sensitive `user_config` key in `claims-copilot`, `underwriting-copilot`, and `finserv-copilot` `config.json`, and forwarded in `mcp.json`.
   - Assert `config.json` `permissions` in all operational bundles contain only `entry-ops-mcp__*` tools (no unverified built-in file/Canvas permission rules).
   - Assert all three operational `AGENTS.md` files document `canvas_preview_mode`, `/scratchpad/drafts/`, and `present_files` gating (`on_request`, `every_revision`, `off`).
   - Assert all operational subagent prompts under `claims-copilot`, `underwriting-copilot`, and `finserv-copilot` forbid `present_files`.
   - Confirm all existing `SKILL.md`, `list_entry_documents` / `read_entry_document`, and `send_*` `"ask"` assertions stay green.

---

#### Workstream 4: Verification & Bundle Rebuild

##### Gate A — Automated Tests & Bundle Build (Code Complete)
1. Add `mcp_tools/entry-ops-mcp/tests/test_canvas_preview_config.py` covering:
   - Default `get_canvas_preview_mode()` returns `"on_request"` when `CANVAS_PREVIEW_MODE` is unset or blank.
   - Valid values `"on_request"`, `"every_revision"`, `"off"` (including mixed case / whitespace like `" EVERY_REVISION "`) normalize cleanly.
   - Invalid values — including `"always"`, `"true"`, `"1"`, and an unexpanded `"${user_config.canvas_preview_mode}"` — silently fail safe to `"on_request"` without raising.
   - Successful `intake_and_route` and `record_checkpoint_and_route` returns include `"canvas_preview_mode"` matching the active env value (stub and fixture modes), while error / invalid-graph returns omit `"canvas_preview_mode"`.
   - `save_entry_artifact` includes `"canvas_preview_mode"` on **both** success and failure returns across stub and fixture modes (and mocked live mode).
2. Run all four suites using the exact package-directory + `PYTHONPATH` invocations and report exact before/after pass counts (current baseline: `183` / `252 (+1 skipped)` / `26` / `12`):
   ```bash
   cd packages/entry-ops-core && PYTHONPATH=src python3 -m pytest
   cd mcp_tools/entry-ops-mcp && PYTHONPATH=src:../../packages/entry-ops-core/src python3 -m pytest
   cd mcp_tools/pack-authoring-mcp && PYTHONPATH=src:../../packages/entry-ops-core/src python3 -m pytest
   python3 -m pytest tests/

```

3. Rebuild all 4 operational bundles via `python3 scripts/build_awc_bundles.py --bundle <name>` (`claims-copilot`, `underwriting-copilot`, `finserv-copilot`, `fnol-voice-copilot`) and confirm each `.tar.gz` passes `_audit_archive` and stays `<= 64 MiB`.
4. Report `git status`, a concise diff summary, on-disk template filenames verified in Step 0, and confirmation that `packages/entry-ops-core/`, `ddl/`, `packs/`, `pack-studio-copilot/`, and unrelated dirty files were untouched.

##### Gate B — Manual Agent Studio Verification (Separate From Code Complete)

Upload rebuilt `underwriting-copilot.tar.gz` as a fresh draft (`trino_stub_mode = 1`), click **Edit → Validate**, and verify in **Test**:
0. **Built-in tools pre-check:** Run `/tools` in the chat UI and confirm Agent Studio lists the built-in file/Canvas tools (`write_file`, `edit_file`, `read_file`, `present_files`) alongside the `entry-ops-mcp` tools.

1. **Default (`canvas_preview_mode` unset or `on_request`):**
* Process submission `9100` → ask *"Draft the decline letter for submission 9100"* → confirm Orchestrator writes `/scratchpad/drafts/underwriting_9100_decline_letter.md` and displays full text in chat with **no** `present_files` call and **no** `save_entry_artifact` call yet.
* Ask *"Soften the opening sentence"* → confirm `edit_file` updates `/scratchpad/drafts/underwriting_9100_decline_letter.md` with **no** `present_files` call.
* Ask *"Preview the letter in Canvas"* → confirm `/artifacts/outputs/underwriting_9100_decline_letter.md` is written, `present_files` runs once, and the right-pane **Canvas** tab renders the formatted letter.
* Reply *"Looks good — send it to underwriter-test@example.com"* → confirm `read_file` → `save_entry_artifact(..., artifact_type="letter", user_requested=True)` → `send_email_message` passing `run_id`, `document_id`, and `sha256` (`Ask` approval card).


2. **Admin override (`canvas_preview_mode = every_revision` in Keys / Deployment settings, fresh chat):**
* Confirm `intake_and_route` returns `"canvas_preview_mode": "every_revision"` and `present_files` refreshes the **Canvas** automatically on initial draft and revision turns.


3. **Admin override (`canvas_preview_mode = off`, fresh chat):**
* Confirm asking *"Preview the letter in Canvas"* does **not** call `present_files` and explains Canvas preview is disabled by administrator policy.



```

```