Copy-paste this revised engineering handoff directly to Grok. It bakes in all five fixes: single letter ownership (specialist prompt cleanup), real-recipient gating before `send_email_message` / `send_sms_message`, the new-chat `SubmissionAlreadyDeclined` read-only path, the corrected `SKILL.md` count (6 → 9), and scoping the build gate to the three operational archives.

---

### Engineering Task (Revised): Cross-Pack Skill Message Templates, Orchestrator `save_entry_artifact`, Gated Dummy Send Tools & `SubmissionAlreadyDeclined` Fix

#### Scope & Invariants

Roll out a unified, editable outbound messaging architecture across all **three operational bundles** (`agent_bundles/underwriting-copilot`, `agent_bundles/claims-copilot`, and `agent_bundles/finserv-copilot`):

1. Store editable Markdown message templates inside AWC **Skills** (`skills/*-messages/templates/*.md`) so business/ops users can edit templates in the AWC Skill Catalog without code changes or bundle rebuilds.
2. Expose `save_entry_artifact` (`allow`) and two new dummy outbound delivery tools—`send_email_message` (`ask`) and `send_sms_message` (`ask`)—at the **Orchestrator** level, making the Orchestrator the **sole owner** of user-requested letter/message drafting and sending.
3. Require the Orchestrator to **display the full drafted message** to the user and invoke `send_email_message` or `send_sms_message` (triggering an **AWC `Ask` approval card**) only when a real recipient email/phone is available.
4. Fix the new-chat catch-22 on `SubmissionAlreadyDeclined` so asking for a decline letter in a fresh conversation can fetch `letter_facts` read-only without re-declining.

* **Out of scope / untouched bundles:** Do **not** modify `agent_bundles/fnol-voice-copilot/` or `agent_bundles/pack-studio-copilot/`, do **not** add new Trino DDL, and do **not** expose `run_named_query`, `run_named_write`, or `record_audit_event` on any Orchestrator.
* **Keep all Trino/data tools on `allow`:** All existing `entry-ops-mcp` data, checkpoint, and audit tools remain `"action": "allow"` across operational bundles; **only** `send_email_message` and `send_sms_message` use `"action": "ask"`.
* **Preserve deterministic specialist side effects:** Keep existing automatic system artifacts intact on `pd-claims-agent.md` (`CollectIncidentReportNumber` SMS when `sms_written` is true, and `RequestPoliceReport`).



---

#### Workstream 1: Add Dummy Outbound Send Tools (`mcp_tools/entry-ops-mcp`)

Add two dummy outbound delivery tools to `mcp_tools/entry-ops-mcp/src/entry_ops_mcp/server.py` (plain `str` arguments and `str = ""` defaults—no `Optional` / `anyOf` unions):

1. **`send_email_message`:**
* **Signature:** `send_email_message(pack_id: str, entry_id: str, to: str, subject: str, body: str, run_id: str = "") -> dict`
* **Annotations:** `readOnlyHint=False`, `idempotentHint=False`, `destructiveHint=True`
* **Validation (fail closed):** Reject empty/whitespace `pack_id`, `entry_id`, `to`, `subject`, or `body`, and reject obvious placeholder recipients (e.g., `to` containing `[` / `]` or lacking `@`), returning `{"ok": False, "error": "..."}`.
* **Dummy behavior (no external SMTP/egress):** Generate `f"email-{pack_id}-{entry_id}-{uuid4().hex[:8]}"` and return:
```json
{
  "ok": true,
  "sent": true,
  "dummy": true,
  "channel": "email",
  "message_id": "email-underwriting-9100-a1b2c3d4",
  "pack_id": "underwriting",
  "entry_id": "9100",
  "run_id": "",
  "to": "broker@example.com",
  "subject": "Notice of Declination — Submission 9100",
  "body_preview": "..."
}

```




2. **`send_sms_message`:**
* **Signature:** `send_sms_message(pack_id: str, entry_id: str, to: str, message: str, run_id: str = "") -> dict`
* **Annotations:** `readOnlyHint=False`, `idempotentHint=False`, `destructiveHint=True`
* **Validation (fail closed):** Reject empty/whitespace `pack_id`, `entry_id`, `to`, or `message`, and reject placeholder `to` values containing `[` / `]` or no digits.
* **Dummy behavior (no external SMS/egress):** Generate `f"sms-{pack_id}-{entry_id}-{uuid4().hex[:8]}"` and return:
```json
{
  "ok": true,
  "sent": true,
  "dummy": true,
  "channel": "sms",
  "message_id": "sms-claims-401-e5f6g7h8",
  "pack_id": "claims",
  "entry_id": "401",
  "run_id": "",
  "to": "+15550100",
  "message_preview": "..."
}

```





---

#### Workstream 2: Fix New-Chat Catch-22 on `SubmissionAlreadyDeclined` (`packs/underwriting/playbook/playbook.yaml`)

Mirror the claims `DenyAudit` pattern so a user asking *"write the decline letter for 9100"* in a brand-new conversation (with no Turn 1 `letter_facts` in memory) can retrieve facts read-only without re-declining:

1. In `packs/underwriting/playbook/playbook.yaml`, update `actions.SubmissionAlreadyDeclined` (keeping it as a YAML list) to include:
* `coworker: Underwriting Intake Specialist`
* `write: null` (or omit `write` so no duplicate decline write is ever triggered)
* `letter_on_request: true`


2. Update any existing unit test in `packages/entry-ops-core/tests/` that asserted `SubmissionAlreadyDeclined` had `coworker is None` or `letter_on_request is False`.

---

#### Workstream 3: Editable Message-Template Skills Across All Three Operational Bundles

Create one message-template Skill folder inside each operational bundle with a `SKILL.md` and editable Markdown templates under `templates/`:

1. **`agent_bundles/underwriting-copilot/skills/underwriting-messages/`**
* `SKILL.md`
* `templates/decline_letter.md` (`{{entry_id}}`, `{{decision_id}}`, `{{recipient_name}}`, `{{reason}}`, `{{effective_date}}`)
* `templates/referral_notice.md`
* `templates/quote_binder_notice.md`


2. **`agent_bundles/claims-copilot/skills/claims-messages/`**
* `SKILL.md`
* `templates/deny_letter.md`
* `templates/police_report_request.md`
* `templates/incident_report_sms.md`
* `templates/subrogation_notice.md`
* `templates/litigation_notice.md`


3. **`agent_bundles/finserv-copilot/skills/finserv-messages/`**
* `SKILL.md`
* `templates/client_notice.md`
* `templates/distribution_confirmation.md`
* `templates/rollover_status_notice.md`



**Mandatory Skill Hygiene (for `tests/test_bundle_routing_guards.py`):**

* Start every `SKILL.md` with valid YAML frontmatter at byte 0 (`name`, `description`).
* Include the literal string `intake_and_route` in every `SKILL.md` (e.g., *"Load this skill only after `intake_and_route` has already routed the entry..."*).


* Include **zero** specialist role names anywhere in the new `SKILL.md` files (including all 21 operational coworkers and `FNOL Voice Agent`).


* Instruct the agent to preserve compliance/legal clauses verbatim, fill `{{placeholders}}` strictly from `letter_facts` / `routing_summary` (never invent contact info, dates, or amounts), save via `save_entry_artifact`, display the full message in chat, and only call `send_email_message` / `send_sms_message` once a real recipient email/phone is known.

---

#### Workstream 4: Bundle Permissions, Orchestrator Flow & Specialist Prompt Cleanup

Apply across `agent_bundles/underwriting-copilot/`, `agent_bundles/claims-copilot/`, and `agent_bundles/finserv-copilot/`:

1. **`config.json` (all 3 bundles):**
* Ensure `"save_entry_artifact"`, `"send_email_message"`, and `"send_sms_message"` are listed in `mcpServers[0].tools`.
* In `permissions`:
* `{"action": "allow", "tool": "entry-ops-mcp__save_entry_artifact"}`
* `{"action": "ask", "tool": "entry-ops-mcp__send_email_message"}`
* `{"action": "ask", "tool": "entry-ops-mcp__send_sms_message"}`
* Keep all Trino/data/checkpoint/audit tools on `"allow"`.




2. **Orchestrator (`AGENTS.md`, all 3 bundles):**
* Add `entry-ops-mcp__save_entry_artifact`, `entry-ops-mcp__send_email_message`, and `entry-ops-mcp__send_sms_message` to the Orchestrator's permitted tools (keep `run_named_query`, `run_named_write`, and `record_audit_event` off the Orchestrator).


* Add a **User-Requested Message / Letter / SMS Workflow** section:
1. **Same-conversation follow-up** (entry already routed in this chat, e.g., *"yes, write the decline letter"*): **do NOT re-run `intake_and_route`**.
2. **Fresh-conversation request** (entry not yet routed in this chat, e.g., *"write the decline letter for 9100"*): run `intake_and_route` first; if it returns a read-only `letter_on_request: true` route with a `coworker` (such as `SubmissionAlreadyDeclined` → `Underwriting Intake Specialist`), delegate once to retrieve `letter_facts`.
3. Load the bundle's message-template Skill (`underwriting-messages`, `claims-messages`, or `finserv-messages`) and read the matching `templates/*.md` file.
4. Populate the template from `letter_facts` (or `routing_summary`), call `save_entry_artifact(pack_id=..., entry_id=..., artifact_type="letter"|"sms", content=..., user_requested=True)` (`allow`), and **display the complete drafted message** in chat (channel, recipient, subject if email, and full body).
5. **Recipient check before send:**
* If a real recipient email or phone number (`to`) is present in `letter_facts` or user text, immediately call `send_email_message` or `send_sms_message` so AWC displays the **`Ask` approval card**.
* If no real email/phone is available (e.g., seed `9100` only has `producer_id: PRD-100`), **do NOT pass a placeholder to `send_email_message` / `send_sms_message`**—stop after displaying the saved draft and ask the user for the recipient email/phone. When the user replies with the address/number on the next turn, call `send_email_message` / `send_sms_message` directly (without re-running `intake_and_route`) to trigger the **`Ask` approval card**.






3. **Specialist Prompt Cleanup (`agents/*.md`, all 3 bundles — remove split ownership):**
* **Single ownership of user-requested letters:** Remove legacy user-requested letter-drafting / `save_entry_artifact` paragraphs from `underwriting-intake-specialist.md`, `deny-agent.md`, `litigation-agent.md`, and any other specialist prompt that previously handled `letter_on_request` drafting. Keep `save_entry_artifact` **only** on `pd-claims-agent.md` for automatic deterministic system artifacts (`CollectIncidentReportNumber` SMS when `sms_written` is true, and `RequestPoliceReport`).


* **Clean up conflicting *"do not send mail"* lines:** Replace any blanket *"do not send mail"* phrasing in specialist prompts with a clear boundary: *"Specialists never send outbound email or SMS; return `letter_facts` so the Orchestrator handles template drafting, saving, display, and gated sending."* Do **not** grant `send_email_message` or `send_sms_message` to any subagent.
* **Return `letter_facts` on decision/write turns:** Update `underwriting-intake-specialist.md`, `underwriting-review-agent.md`, `rating-specialist.md`, `deny-agent.md`, `pd-claims-agent.md`, `subrogation-agent.md`, `litigation-agent.md`, `client-communications-agent.md`, `distribution-copilot.md`, and `rollover-copilot.md` (using exact on-disk finserv filenames) to include a compact **`letter_facts`** block (`entry_id`, `decision_id` / `run_id`, `reason`, `recipient_name`, `recipient_contact`, `effective_date` / `key_amounts`—from their permitted view only, never raw spine dumps).


* **`SubmissionAlreadyDeclined` branch (`underwriting-intake-specialist.md`):** On `next_step == "SubmissionAlreadyDeclined"`, do **not** call `run_named_write`; query `get_intake_view` and return `letter_facts` (including the existing `decline_id`, `producer_id`, and decline reason) so the Orchestrator can draft and display the letter.
* Preserve every specialist's existing YAML frontmatter `description` (`Internal target for coworker='...'`) and top-level `entry_id` + `next_step` bounce-back guard.





---

#### Workstream 5: Guard Tests, Unit Tests & Operational Bundle Build

1. **`scripts/build_awc_bundles.py`:**
* Confirm the packager recursively includes `skills/*/templates/*.md` in the `.tar.gz` archives and passes the post-pack tar audit.


2. **`tests/test_bundle_routing_guards.py`:**
* Update the `SKILL.md` guard from the stale count (`7`) to match the actual **9** `SKILL.md` files (the 6 existing files + `underwriting-messages`, `claims-messages`, `finserv-messages`)—or assert the exact expected set of 9 `SKILL.md` paths—keeping `intake_and_route` and specialist-free checks active across all 9.


* Update the operational bundle permission check so all Trino/data/checkpoint/audit `entry-ops-mcp__*` tools plus `save_entry_artifact` remain `"allow"`, while `entry-ops-mcp__send_email_message` and `entry-ops-mcp__send_sms_message` are explicitly asserted to be **`"ask"`** in `claims-copilot`, `underwriting-copilot`, and `finserv-copilot`.


3. **Unit Tests (`mcp_tools/entry-ops-mcp/tests/`):**
* Verify `send_email_message` and `send_sms_message` register in MCP `tools/list` with `destructiveHint=True` and `readOnlyHint=False`, use plain `str` schemas, fail closed on blank or placeholder `to` values (e.g., `"[Recipient Email Required]"`), and return valid dummy delivery receipts without opening Trino or external sockets.


4. **Full Verification & Operational Archive Build (do NOT gate on `pack-studio-copilot`):**
* Run and report exact pass/fail counts for:
* `pytest packages/entry-ops-core`
* `pytest mcp_tools/entry-ops-mcp`
* `pytest tests/` (`test_bundle_routing_guards.py`, `test_compile_precedents.py`, `test_trino_ddl.py`)


* Rebuild and tar-audit the **three operational archives** (`claims-copilot.tar.gz`, `underwriting-copilot.tar.gz`, `finserv-copilot.tar.gz`), confirming each is `<= 64 MiB` and contains `skills/*-messages/templates/*.md` (skip or ignore `pack-studio-copilot` if it is currently missing `AGENTS.md`/`config.json`).


#### Final Implementation Addendum (3 Required Patches)
1. **`get_intake_view` decline fields (`uw_tools.py` + stub mode):**
   - Extend `get_intake_view` (over existing `"iceberg-base"."underwriting"` tables, no new DDL) to look up the latest decline row for `submission_id` and include `decline_id`, `reason_code`, and any stored decline reason/timestamp fields (`null` when not declined). Mirror this in stub mode so `SubmissionAlreadyDeclined` has full `letter_facts` in a fresh chat.
   - Add a unit test in `mcp_tools/entry-ops-mcp/tests/` confirming `get_intake_view` returns `decline_id` and `reason_code` for a declined submission.
2. **Strict no-write guard on `SubmissionAlreadyDeclined` (`underwriting-intake-specialist.md`):**
   - Place the `next_step == "SubmissionAlreadyDeclined"` branch **before** the generic Mode A Blocking write rule.
   - Explicitly state in Mode A: invoke `run_named_write` **only** when `write` is non-null AND `next_step != "SubmissionAlreadyDeclined"`. On `SubmissionAlreadyDeclined`, refuse `write_submission_decline`, query `get_intake_view`, and return `letter_facts` (including `decline_id`, `producer_id`, and `reason_code`) read-only.
3. **4-bundle split in `test_operational_bundles_allow_every_entry_ops_tool` (`tests/test_bundle_routing_guards.py`):**
   - Keep `fnol-voice-copilot` asserting `"action": "allow"` for every `entry-ops-mcp__*` tool (no send tools added to `fnol-voice-copilot`).
   - For `claims-copilot`, `underwriting-copilot`, and `finserv-copilot`, assert `"action": "allow"` for every `entry-ops-mcp__*` tool **except** `entry-ops-mcp__send_email_message` and `entry-ops-mcp__send_sms_message`, which must be `"action": "ask"`.