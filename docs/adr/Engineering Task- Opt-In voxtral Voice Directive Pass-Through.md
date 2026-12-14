Both guardrails are now folded directly into the final handoff below—`YES` and `NO` are explicitly double-quoted (`["YES", "NO"]`) in the YAML requirement with a YAML 1.1 boolean-coercion warning, and the `entry_ops_mcp` import restriction is scoped strictly to `case_json.py` and `route_claim.py` so `named_catalog.py`'s three lazy imports remain untouched.

Copy-paste this implementation-ready engineering handoff directly to Grok.

---

### Engineering Task (Final — Ready to Implement): Opt-In `voxtral` Directive Pass-Through, `packs/fnol_voice/`, `fnol-voice-copilot` Bundle & Mistral Voxtral Gateway

#### Scope & Invariants

Add opt-in `voxtral:` speaking-line pass-through and batch checkpoint persistence to the shared platform, create a self-contained interactive voice FNOL pack (`packs/fnol_voice/`), package it into a dedicated **`agent_bundles/fnol-voice-copilot`** archive, and add an async **Mistral Voxtral** media gateway (`services/fnol-voice-gateway/`).

* **Byte-for-byte route compatibility on existing packs:**
* Do **not** add `"voxtral"` to `ROUTE_FIELDS` in `intake.py`. Attach `"voxtral"` conditionally from `decision` onto `route` **only** when `render_voxtral_directive` returns a dict so existing route payloads for `claims`, `fnol`, `underwriting`, `retirement_distributions`, and `retirement_rollovers` stay completely unchanged.
* **Zero cross-pack or existing-bundle drift:** Do **not** modify `packs/claims/`, `packs/fnol/`, `packs/underwriting/`, `packs/retirement_distributions/`, `packs/retirement_rollovers/`, or prompts/`config.json` in `agent_bundles/{claims,underwriting,finserv}-copilot/` (rebuilding bundles will legitimately refresh vendored `tools/entry-ops-mcp/`). Because `fnol-voice-copilot` vendors only `packs/fnol_voice/`, `packs/fnol_voice/handlers/voice_fnol.py` must **never** import from `packs/fnol/` or `iceberg_mcp_server_claims`.
* **Preserve existing platform contracts:** `actions.<id>` stays a YAML list, `intake_and_route` never exposes `spine`, `signals`, or `artifact_path`, `case_json.py` and `route_claim.py` must not import `entry_ops_mcp`, `trino`, or `websockets` (leave the existing lazy `entry_ops_mcp` imports in `named_catalog.py` intact), and `run_named_query`, `run_named_write`, and `record_audit_event` stay off the Orchestrator. No new Trino DDL is permitted.





---

#### Workstream 1: `voxtral` Pass-Through & Conditional `build_fnol_case` Fields (`packages/entry-ops-core`)

1. **Conditional voice fields in `build_fnol_case` (`src/entry_ops_core/graph/case_json.py`):**
* `policy_number`, `fnol_number`, and `loss_date` are already projected onto the FNOL case dict. Do **not** copy `loss_cause_code` inside `build_fnol_case` whenever the spine has it—existing `packs/fnol/` spines already return `loss_cause_code`, and copying it there would alter existing FNOL case documents. Instead, `loss_cause_code` is projected via `packs/fnol_voice` routing signals (where `flatten_case` already lifts signal keys onto the CEL evaluation root, including `""`).


* Inside `build_fnol_case`, after unwrapping the normalized spine (`s` / inner spine dict, **not** the outer `{"spine": ...}` envelope) and normalized signals (`sig`), conditionally copy two keys **only when present** using the local `_as_bool` helper (do **not** import `entry_ops_mcp` in `case_json.py`):
* If `"vehicle_label"` is in the unwrapped spine dict: set `case["vehicle_label"] = str(s["vehicle_label"] or "")`.
* If `"fnol_intake_complete"` is in the unwrapped signals dict (or unwrapped spine dict): set `case["fnol_intake_complete"] = _as_bool(sig["fnol_intake_complete"])` (or `_as_bool(s["fnol_intake_complete"])`).


* When neither key is present in the unwrapped spine/signals (all existing `packs/fnol/` runs and tests), neither key is added to the FNOL case dict.


2. **Strict `render_voxtral_directive` & `_decision` attachment (`src/entry_ops_core/graph/route_claim.py`):**
* Do **not** import `entry_ops_mcp` in `route_claim.py`.
* Allow-listed placeholder names: `SAFE_VOICE_FIELDS = frozenset({"policy_number", "fnol_number", "vehicle_label", "loss_date"})`.
* Implement `render_voxtral_directive(action: dict, case_doc: dict) -> dict | None`:
* If `"voxtral"` is not in `action` or `action["voxtral"] is None`, return `None`. (If `action["voxtral"]` is present and not a `dict`, raise `ValueError`.)
* Scan every template string (`speaking_line`, `reprompt_line`, `filler_line`, and every item in `context_bias`) for `{{...}}` tokens (`re.findall(r"\{\{([^}]*)\}\}", text)`).
* **Fail closed on unknown or malformed placeholders:** If any stripped token name is not in `SAFE_VOICE_FIELDS`, or any unmatched `{{` or `}}` remains after substitution, raise `ValueError(f"Unsupported voxtral placeholder: {token}")`.
* Interpolate allow-listed fields with `str(case_doc.get(field) or "")` (a missing or null allow-listed field renders as `""`), collapse runs of 2+ spaces caused by empty substitutions, and `.strip()`.
* Validate `target_streaming_delay_ms` (default `240`): must be an `int` (reject `bool`) equal to `2400` or in `80..1200` with `val % 80 == 0`; otherwise raise `ValueError`.
* Render `context_bias` list entries, drop empty strings after interpolation, and slice `[:100]`.
* Build the output dict starting with `{"voice_id": str(raw.get("voice_id") or "us_sarah_neutral"), "target_streaming_delay_ms": delay_ms, "barge_in": bool(raw.get("barge_in", True)), "context_bias": bias}`, adding `"speaking_line"`, `"reprompt_line"`, and `"filler_line"` **only** when declared on `raw`.


* In `_decision(...)`, call `vox = render_voxtral_directive(action, case_doc)` and set `decision["voxtral"] = vox` **only if `vox is not None**`.



---

#### Workstream 2: Conditional Compact Route Copy & Batch Checkpoints (`mcp_tools/entry-ops-mcp`)

1. **Conditional `"voxtral"` copy from `decision` onto `route` (`src/entry_ops_mcp/intake.py`):**
* Leave `ROUTE_FIELDS` untouched so existing packs never get `"voxtral": None`.


* `intake_and_route` builds `route` by copying `ROUTE_FIELDS` out of `decision`. Immediately next to the conditional `parallel_lanes` attachment block on `route`, copy `"voxtral"` from `decision` (not `route`):
```python
if isinstance(decision.get("voxtral"), dict):
    route["voxtral"] = decision["voxtral"]

```




2. **Batch checkpoint writer & MCP tool (`checkpoint_writer.py`, `intake.py`, `server.py`, `manifest.json`):**
* In `checkpoint_writer.py`, add `record_checkpoints_batch(pack_id: str, entry_id: str, updates: list[dict], database: str | None = None, run_id: str = "") -> dict`:
* Resolve `database` from the loaded pack's `catalog.yaml` the exact same way `record_checkpoint_and_route` resolves it when `database` is not passed.


* Handle `run_id`: if `not run_id or not run_id.strip()`, mint `f"chk-{pack_id}-{entry_id}-{uuid4().hex[:8]}"`; then validate via existing `validate_run_id(run_id)`.


* **Pre-validate the entire batch before writing anything:**
* Reject empty or non-list `updates` (`{"ok": False, "error": "updates must be a non-empty list"}`).
* Load `allowed = get_allowed_checkpoints(pack_id)`.


* Track `seen_keys: set[str] = set()`. For each item in `updates`:
* Reject if not a dict or missing `checkpoint_key` / `response_value`.
* Reject duplicate `checkpoint_key` within the same batch (`if key in seen_keys: return {"ok": False, "error": f"Duplicate checkpoint_key in batch: {key}"}`).
* Reject if `key not in allowed`.
* If `allowed[key]` is non-empty, reject if `response_value not in allowed[key]`.


* Add `key` to `seen_keys`.




* Execute writes sequentially via `record_checkpoint_input(...)` using the shared `run_id` and resolved `database`. **Stop immediately** and return the failure dict if any `record_checkpoint_input` result does not have `res.get("ok") is True`.




* In `intake.py` / `server.py` (and `manifest.json`), expose `record_checkpoints_and_route(pack_id: str, entry_type: str, entry_id: str, updates: list[dict[str, str]], run_id: str = "") -> dict`:
* Verify `(pack_id, entry_type)` against `pack.yaml` first (fail closed before writing if mismatched).


* Call `record_checkpoints_batch(...)`; if not `ok`, return that error dict without running intake.
* On success, call and return `intake_and_route(pack_id=pack_id, entry_type=entry_type, entry_id=entry_id)`.


* Use `annotations={"readOnlyHint": False, "destructiveHint": False, "idempotentHint": False}`.




3. **Stub fixture for `fnol_voice` (`stub_store.py` & `stub_fixtures/fnol_voice/`):**
* Seed stub FNOL `89` under `pack_id="fnol_voice"` (reset cleanly on `reset_stub_state()`):


* Spine (`get_fnol_voice_spine/89.json`, wrapped in `{"fnol_id": 89, "database": "car_insurance_claims", "spine": {...}}`): `fnol_id: 89`, `fnol_number: "FNOL-2026-00089"`, `triage_status_code: "OPEN"`, `intake_purpose_code: "VOICE_FNOL"`, `estimated_loss_amount: null`, `claim_id: null`, `policy_id: 1001`, `policy_number: "PA-1001"`, `policy_status_code: "ACTIVE"`, `effective_date: "2026-01-01"`, `expiration_date: "2026-12-31"`, `cancellation_date: null`, `insurable_object_id: 201`, `vehicle_label: "2023 Honda CR-V"`, `vehicle_listed_on_policy: true`, `peril_covered: true`, `deductible_amount: 1000.0`, `loss_cause_code: ""`, `loss_date: ""`.


* Signals (`get_fnol_voice_routing_signals/89.json`): **include `loss_cause_code: ""**` alongside `has_injury: false`, `has_third_party_vehicle: false`, `has_unlisted_insured_operator: false`, `fnol_intake_complete: false`, and `checkpoints: {}` so `flatten_case` lifts `loss_cause_code` onto the CEL root and `F_INTAKE_LOSS_CAUSE` evaluates cleanly without throwing in `eval_cel`.




* Support stateful stub mutations in `stub_store.py` when `is_stub_mode()` is true for `fnol_voice` writes (`create_draft_fnol`, `finalize_fnol_intake`, `convert_fnol_to_claim`, `close_fnol_incident_only`, `review_fnol`): `finalize_fnol_intake` reads the latest stub checkpoints for `entry_id` and updates the in-memory stub spine/signals overlay (`loss_date`, `loss_cause_code` on both spine and signals, `estimated_loss_amount`, `has_injury`, `has_third_party_vehicle`, `fnol_intake_complete = True`), and the triage writes update `triage_status_code` and `claim_id = 80000 + int(fnol_id)` (`80089`).





---

#### Workstream 3: Create Self-Contained `packs/fnol_voice/`

1. **`packs/fnol_voice/pack.yaml` & `ontology/fnol.json`:**
* `pack.yaml`: `id: fnol_voice`, `entry_type: fnol`, `case_id_param: claim_id`, `graph: {builder: fnol, case_class: FirstNoticeOfLoss}`, `intake: {spine_label: get_fnol_voice_spine, signals_label: get_fnol_voice_routing_signals}`.


* `ontology/fnol.json`: Copy `packs/fnol/ontology/fnol.json` fields plus `vehicle_label`, `loss_cause_code`, and `fnol_intake_complete`.




2. **Self-contained handlers (`packs/fnol_voice/catalog/catalog.yaml` & `handlers/voice_fnol.py`):**
* `catalog.yaml` sets `database: car_insurance_claims` and `handlers: [handlers/voice_fnol.py]`.


* Every handler in `handlers/voice_fnol.py` takes `params: dict` and returns `json.dumps(...)`, exposes `get_handlers()`, and imports **only** from `entry_ops_mcp` (`trino_db`, `sql_utils`, `audit_writer`, `checkpoint_writer`)—duplicating the FNOL SQL helpers locally and **never** importing from `packs/fnol/` or `iceberg_mcp_server_claims`:


* **Reads:**
* `get_fnol_voice_spine` (`required: [entry_id]`): Parses integer `fnol_id` via local `_parse_fnol_id` (`89` or `FNOL-2026-00089`), queries `fnol` + `loss_event` + `insurance_policy` + `vehicle` + `policy_insurable_object` + `policy_coverage` (`CAST(deductible_amount AS DOUBLE)`, `CAST(estimated_loss_amount AS DOUBLE)`), computes `vehicle_label` (`TRIM(CONCAT(CAST(model_year AS VARCHAR), ' ', make, ' ', model))` falling back to `vin`), normalizes `loss_cause_code` and `loss_date` to `""` when SQL `NULL`, coerces `vehicle_listed_on_policy` and `peril_covered` via `sql_utils.coerce_bool`, and returns `{"fnol_id": fnol_id, "database": schema, "spine": row}`.


* `get_fnol_voice_routing_signals` (`required: [entry_id]`): Queries `fnol_injury`, `fnol_third_party_vehicle`, and unlisted operator count; merges `checkpoint_writer.latest_checkpoint_sql(schema, str(fnol_id))` via `checkpoints_from_rows`; checks `agent_run_audit` for `event_type = 'FNOL_VOICE_INTAKE_FINALIZED'` on `claim_id = str(fnol_id)` to set `fnol_intake_complete: bool`; **explicitly sets `"loss_cause_code": str(spine.get("loss_cause_code") or "")` on the signals dict** so `flatten_case` exposes `loss_cause_code` to CEL; copies spine fields onto signals with `fnol_exists: bool(spine)`.




* **Writes (do NOT register `deny_fnol`):**
* `create_draft_fnol` (`required: [policy_id, insurable_object_id]`, `optional: [run_id]`): Queries `SELECT COALESCE(MAX(fnol_id), 89) + 1 AS next_id FROM {q}.fnol WHERE fnol_id < 80000` and `SELECT COALESCE(MAX(loss_event_id), 9000) + 1 AS next_le_id FROM {q}.loss_event`, formats `fnol_number = f"FNOL-2026-{fnol_id:05d}"`, inserts shell `loss_event` (`loss_cause_code = NULL`, `loss_date = NULL`) and `fnol` (`triage_status_code = 'OPEN'`, `intake_purpose_code = 'VOICE_FNOL'`, `estimated_loss_amount = NULL`, `claim_id = NULL`), writes `agent_run_audit` (`event_type = 'FNOL_DRAFT_CREATED'`), and returns `{"ok": True, "fnol_id": fnol_id, "fnol_number": fnol_number}`.


* `finalize_fnol_intake` (`required: [run_id, event_json]`): Parses `event_json` (`fnol_id` or `entry_id`, requiring `next_step == "FinalizeFnolIntake"`), loads latest checkpoints for `str(fnol_id)`, fails closed if any of the 5 intake keys (`caller_safe_and_injuries`, `reported_loss_date`, `reported_loss_cause`, `third_party_involved`, `estimated_damage_band`) is empty, maps `estimated_damage_band` (`"UNDER_500" -> 350.0`, `"BAND_500_1000" -> 800.0`, `"OVER_1000" -> 1800.0`, or numeric float string), `UPDATE`s `loss_event` (`loss_cause_code`, `loss_date = CAST(... AS DATE)`) and `fnol` (`estimated_loss_amount`), idempotently inserts `fnol_injury` if `INJURY_REPORTED` and `fnol_third_party_vehicle` if `YES`, and writes `agent_run_audit` (`event_type = 'FNOL_VOICE_INTAKE_FINALIZED'`).


* `convert_fnol_to_claim`, `close_fnol_incident_only`, and `review_fnol` (`required: [run_id, event_json]`): Self-contained duplicates in `handlers/voice_fnol.py` accepting `run_id` + `event_json` (`fnol_id`, `next_step`).








3. **Playbook (`packs/fnol_voice/playbook/playbook.yaml`):**
* Every probe includes `form: ASK`, `title`, `cel`, and full sentence trace text for `when_true` / `when_false`; every `actions.<id>` is a YAML list (`- when: ASK_TRUE`).


* **YAML 1.1 quoting rule:** Double-quote every `allowed_values` string—especially **`["YES", "NO"]`** on `F_INTAKE_THIRD_PARTY` (unquoted `YES` / `NO` are parsed as booleans `True` / `False` by PyYAML under YAML 1.1 rules, which would cause checkpoint validation to reject `"YES"` and `"NO"`).
* `priorities`: `[F0, F_INTAKE_SAFETY, F_INTAKE_LOSS_DATE, F_INTAKE_LOSS_CAUSE, F_INTAKE_THIRD_PARTY, F_INTAKE_ESTIMATE, F_INTAKE_FINALIZE, F1, F2, F3, F4, F5, F4b, F6, F7]`.


* **Slot-collection probes** (`coworker` omitted, `terminal: true`, `voxtral` block declared):
* `F_INTAKE_SAFETY`: `triage_status_code == 'OPEN' && checkpoints.caller_safe_and_injuries == ''` (`allowed_values: ["NO_INJURY", "INJURY_REPORTED", "EMERGENCY_911"]`).
* `F_INTAKE_LOSS_DATE`: `triage_status_code == 'OPEN' && loss_date == '' && checkpoints.reported_loss_date == ''` (`allowed_values` omitted so ISO dates validate).
* `F_INTAKE_LOSS_CAUSE`: `triage_status_code == 'OPEN' && loss_cause_code == '' && checkpoints.reported_loss_cause == ''` (`allowed_values: ["COLLISION", "COMPREHENSIVE", "WEATHER", "THEFT", "GLASS", "OTHER"]`).
* `F_INTAKE_THIRD_PARTY`: `triage_status_code == 'OPEN' && checkpoints.third_party_involved == ''` (`allowed_values: ["YES", "NO"]` — **must stay quoted**).
* `F_INTAKE_ESTIMATE`: `triage_status_code == 'OPEN' && checkpoints.estimated_damage_band == ''` (`allowed_values: ["UNDER_500", "BAND_500_1000", "OVER_1000"]`).


* **Materialization probe (`F_INTAKE_FINALIZE`):**
* `cel`: `triage_status_code == 'OPEN' && fnol_intake_complete == false` → `step: FinalizeFnolIntake`, `agent: FnolVoiceAgent`, `coworker: FNOL Voice Agent`, `write: finalize_fnol_intake`, `lane: FNOL`, `voxtral.filler_line: "Thank you. Give me just a moment while I check your policy {{policy_number}}."`


* **Post-intake triage probes (`F0` and `F1`–`F7`):**
* `F0`: `triage_status_code != 'OPEN'` → `step: FnolAlreadyTriaged`, `agent: FnolVoiceAgent` (**omit `coworker**`).


* `F1` (policy not in force) & `F3` (unlisted vehicle or uncovered peril) & `F4` (unlisted operator) & `F4b` (`deductible_amount > 0 && estimated_loss_amount >= (0.6 * deductible_amount) && estimated_loss_amount <= (1.1 * deductible_amount)`) & `F7` (leftover `OPEN`) → `step: FnolAdjusterReview`, `coworker: FNOL Voice Agent`, `write: review_fnol`.


* `F2` (`has_injury == true || has_third_party_vehicle == true`) & `F5` (`deductible_amount > 0 && estimated_loss_amount > deductible_amount`) → `step: ConvertFnolToClaim`, `coworker: FNOL Voice Agent`, `write: convert_fnol_to_claim`.


* `F6` (no `intake_purpose_code` check): `has_injury == false && has_third_party_vehicle == false && vehicle_listed_on_policy == true && peril_covered == true && deductible_amount > 0 && estimated_loss_amount > 0 && estimated_loss_amount < (0.6 * deductible_amount)` → `step: ConvertFnolToIncidentOnly`, `coworker: FNOL Voice Agent`, `write: close_fnol_incident_only`.







---

#### Workstream 4: Create `agent_bundles/fnol-voice-copilot/` & Update Build / Guard Tests

1. **Bundle files (`agent_bundles/fnol-voice-copilot/`):**
* `config.json` (`specVersion: "1.2.0"`): `user_config` (`trino_host`, `knox_jwt`, `trino_catalog`, `trino_stub_mode` non-sensitive), `egressRules` (`${user_config.trino_host}`, `api.mistral.ai`, `pypi.org`, `files.pythonhosted.org`), and `mcpServers[0].tools` + `permissions` setting `"allow"` on `intake_and_route`, `record_checkpoint_and_route`, `record_checkpoints_and_route`, `pre_route_text`, `list_open_entries`, `run_named_query`, `run_named_write`, `record_audit_event`, and `save_entry_artifact` in this bundle only.


* `mcp.json` & `guardrails.yaml`: Local `tools/entry-ops-mcp` config and voice-FNOL-scoped ingress/egress PII guardrails.


* `skills/fnol_voice/SKILL.md`: YAML frontmatter at byte 0 (`name`, `description`), names `(pack_id="fnol_voice", entry_type="fnol")`, requires `intake_and_route` first, and mentions **zero** specialist role names.


* `agents/fnol-voice-agent.md`:
* Frontmatter `description`: `"Internal target for coworker='FNOL Voice Agent'. Invoke ONLY after intake_and_route or record_checkpoint_and_route returns this exact coworker value. Never invoke directly from user text."`


* Frontmatter `mcpServers` tools: `run_named_query`, `run_named_write`, `record_audit_event`.


* Top-level bounce-back guard checking `entry_id` and `next_step` (never requiring `routing_summary`) and returning `"Missing route payload — run intake_and_route first."` without calling any tool if either is missing.




* `AGENTS.md`:
* Include the exact coworker mapping table row:
```markdown
| Coworker | Sub-agent |
|---|---|
| FNOL Voice Agent | fnol-voice-agent |

```


* **Exact gate substring required by `tests/test_bundle_routing_guards.py**` (keep this exact substring verbatim—no parenthetical inside it and no `entry-ops-mcp__` prefix):
> Never call `task` unless `intake_and_route` or `record_checkpoint_and_route` has executed in the current turn and returned a non-null `coworker`. For multi-slot voice turns, `record_checkpoints_and_route` satisfies this same checkpoint-and-route gate when it returns a non-null `coworker`.


* Document the strict **write slots → finalize write → intake once** order: `record_checkpoints_and_route` writes the batch and already runs intake once; when it returns `FinalizeFnolIntake`, delegate to `fnol-voice-agent` to execute `finalize_fnol_intake`, and call `intake_and_route` once **only after** `finalize_fnol_intake` returns `ok: true` to run the final `F1`–`F7` triage write.




2. **Build & prompt-hygiene updates (`scripts/build_awc_bundles.py`, `tests/test_bundle_routing_guards.py`):**
* Add `"fnol-voice-copilot": ["fnol_voice"]` to `BUNDLES` in `scripts/build_awc_bundles.py`.


* In `tests/test_bundle_routing_guards.py`, add `"fnol-voice-copilot"` to the bundle tuple and update the asserted skill count from `5` to `6`.



---

#### Workstream 5: Concrete Mistral Voxtral Gateway (`services/fnol-voice-gateway/`)

Create `services/fnol-voice-gateway/` (`pyproject.toml`, `src/fnol_voice_gateway/`) with concrete telephony WebSocket framing, draft bootstrap, finalize-then-intake orchestration, and emergency transfer handling:

1. **`voxtral_clients.py`:**
* `VoxtralConfig` supporting Path A (`voxtral-mini-transcribe-realtime-3-0`, `voxtral-mini-tts-3-0`, `mistral-small-2603`) and Path B (CAII / `vLLM`: `mistralai/Voxtral-Small-24B-2507` `UserMessage`-only audio-direct tool call with `temperature=0.2, top_p=0.95` and `mistralai/Voxtral-4B-TTS-2603` over `/v1/audio/speech` with inline bracket tags stripped).
* `VoxtralRealtimeSTT` (`pcm_s16le` @ `16000` Hz, `target_streaming_delay_ms`, `context_bias[:100]`, server `turn_detection` with `diarize` omitted, delta concatenation, `>= 3`-char barge-in trigger), `VoxtralTTSClient` (emoji stripping, `"voice"` on WebSocket `session.update` @ `24000` Hz, instant `cancel_event` stop), and `VoxtralSlotExtractor` (`submit_fnol_checkpoints`).


2. **`telephony_ws.py` & `fnol_session.py`:**
* `TwilioMediaStreamAdapter`: Decodes inbound `"media"` events into an `asyncio.Queue[bytes | None]` for `incoming_pcm_16k()`, handles `"stop"`, sends outbound audio frames, emits `"clear"` on barge-in, and implements `transfer_to_emergency_or_adjuster(call_sid, target_e164, reason)` via an injectable `CallControlClient` (`POST`ing `<Response><Dial>{target_e164}</Dial></Response>`).
* `VoxtralFnolVoiceSession.start_and_run_call(policy_id, insurable_object_id, fnol_id=None)`: Calls `create_draft_fnol` when `fnol_id` is `None` → `intake_and_route` → loops over open `checkpoint_key` prompts with barge-in, reprompting on `needs_clarification`, transferring immediately on `EMERGENCY_911`, and persisting slots via `record_checkpoints_and_route` → runs `finalize_fnol_intake` when `next_step == "FinalizeFnolIntake"` → calls `intake_and_route` **once after `finalize_fnol_intake` succeeds** → executes the final triage write (`convert_fnol_to_claim`, `close_fnol_incident_only`, or `review_fnol`) and speaks the closing disposition.



---

#### Workstream 6: Verification & Acceptance Criteria

Run and report exact pass/fail counts across every suite:

1. **`packages/entry-ops-core` (135 existing + new tests):**
* All 135 existing tests pass unchanged.
* Actions without `voxtral:` omit `"voxtral"`; existing `packs/fnol` cases built via `build_fnol_case` do **not** gain `vehicle_label`, `fnol_intake_complete`, or `loss_cause_code` keys.
* `build_fnol_case` unwraps the `{"spine": ...}` envelope before checking `vehicle_label` and coerces `fnol_intake_complete` via `_as_bool` without importing `entry_ops_mcp`.
* `get_allowed_checkpoints("fnol_voice")["third_party_involved"]` equals `["YES", "NO"]` (`str` items, not `bool`s).
* `render_voxtral_directive` renders allow-listed fields (missing allow-listed field → `""`), raises `ValueError` on unknown placeholders (`{{ssn}}`) and invalid delays (`250`), accepts `240` and `2400`, drops empties from `context_bias`, and caps at `100`.
* Post-finalize routing on `packs/fnol_voice` hits `F6` (`350.0` vs `1000.0`), `F4b` (`800.0` vs `1000.0`), `F5` (`1800.0` vs `1000.0`), `F2` (injury/third-party), and `F1`/`F3` (`FnolAdjusterReview`, never `DenyFnol*`).




2. **`mcp_tools/entry-ops-mcp` (128 existing + new tests):**
* All 128 existing tests pass unchanged, and existing compact route dicts (`claims` 401, `fnol` 88, `underwriting` 9101, `retirement_distributions` 7002, `retirement_rollovers` 8001) do **not** contain `"voxtral"`, while `intake_and_route("fnol_voice", "fnol", "89")` **does** return `"voxtral"` copied from `decision`.


* `record_checkpoints_and_route` resolves `database` from the pack, accepts string `"YES"` and `"NO"` on `third_party_involved`, rejects empty batches, duplicate `checkpoint_key` entries, unknown keys, disallowed values, and invalid `run_id` with zero partial writes, and stops immediately if `record_checkpoint_input` returns `ok: False`.
* Full stub simulation (`TRINO_STUB_MODE=1`) on `89`: Turn 0 (`F_INTAKE_SAFETY`) → Batch 1 (`NO_INJURY` + `2026-12-14` + `COLLISION` → evaluates `loss_cause_code == ''` cleanly on `F_INTAKE_LOSS_CAUSE` and lands on `F_INTAKE_THIRD_PARTY`) → Batch 2 (`"NO"` + `"UNDER_500"` → `FinalizeFnolIntake`) → `finalize_fnol_intake` write → single `intake_and_route` → `ConvertFnolToIncidentOnly` (`F6`), plus `BAND_500_1000` → `FnolAdjusterReview` (`F4b`) and `OVER_1000` → `ConvertFnolToClaim` (`F5`, `claim_id = 80089`).




3. **`services/fnol-voice-gateway` pytest suite:**
* Passes mocked WebSocket/telephony tests for `TwilioMediaStreamAdapter` audio queueing, barge-in `"clear"`, `EMERGENCY_911` `CallControlClient` transfer, `create_draft_fnol` bootstrap, finalize-write-before-re-intake order, and Path A / Path B Voxtral payloads.


4. **Static coupling, repo guards & 4-bundle build:**
* Zero imports of `entry_ops_mcp` in `packages/entry-ops-core/src/entry_ops_core/graph/case_json.py` or `route_claim.py` (leaving `named_catalog.py`'s existing lazy imports untouched), and zero imports of `iceberg_mcp_server_claims` or `packs.fnol` in `packs/fnol_voice/`.


* `tests/test_bundle_routing_guards.py` (4 bundles, 6 skills), `tests/test_compile_precedents.py` (2/2), and `tests/test_trino_ddl.py` (2/2) all pass.


* `python scripts/build_awc_bundles.py` builds all 4 `.tar.gz` bundles cleanly (`<= 64 MiB`, clean tar audit) with zero prompt or `config.json` changes in the 3 existing bundles.