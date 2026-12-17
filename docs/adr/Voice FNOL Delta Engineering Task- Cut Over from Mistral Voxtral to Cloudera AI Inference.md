---

### Engineering Task (Final — Locked): Complete CAII HTTP Cutover (`voice:` Directive, Playbook-Driven Multi-Slot Extraction, Sub-Frame TTS Cancel & Mistral Removal)

#### Current Tree Baseline & Architecture Rules

Apply this cutover against the current tree (`render_voxtral_directive` at `route_claim.py` line 734, `intake.py` copying only `voxtral`, 15 `voxtral:` blocks in `packs/fnol_voice/playbook/playbook.yaml`, `api.mistral.ai` in `fnol-voice-copilot/config.json`, `VoxtralFnolVoiceSession` requiring an injected `listen` and dialing `+1911`, and 3 tests in `services/fnol-voice-gateway/tests/test_gateway.py`).

Keep the landed **zero-dependency stdlib HTTP NIM speech transport**:

* **STT:** One-shot `POST {CAII_STT_BASE_URL}/audio/transcriptions` (`ParakeetSTT.transcribe`) sending 16-bit mono 16 kHz WAV with `language=en-US` and **no `model` form field** (`Bearer` from `KNOX_JWT` or `CDP_TOKEN`).
* **TTS:** `POST {CAII_TTS_BASE_URL}/audio/synthesize` (`MagpieTTSClient.speak`) as `LINEAR_PCM`, extracting the WAV `data` chunk (`Bearer` from `KNOX_JWT` or `CDP_TOKEN`), passing through any voice starting with `Magpie-Multilingual.` and mapping `us_sarah_neutral` to `Magpie-Multilingual.EN-US.Aria.Neutral`.
* **No new packages:** Do **not** add `nvidia-riva-client`, `grpcio`, `httpx`, `openai`, or `audioop`.
* **Zero domain tokens in Python:** Neither `services/fnol-voice-gateway/src/` nor `entry-ops-core` may hardcode FNOL checkpoint keys (`caller_safe_and_injuries`, `reported_loss_cause`, etc.), allowed enum values (`COLLISION`, `UNDER_500`, `EMERGENCY_911`), or FNOL-specific extraction prompts. All slot schemas, extraction hints, and emergency-escalation triggers come dynamically from `playbook.yaml` via `route["voice"]`.
* **Preserve existing packs & bundles:** Leave `ROUTE_FIELDS` in `intake.py` untouched. Do **not** modify `packs/claims/`, `packs/fnol/`, `packs/underwriting/`, `packs/retirement_distributions/`, `packs/retirement_rollovers/`, or prompts/`config.json` in `claims-copilot`, `underwriting-copilot`, `finserv-copilot`, or `pack-studio-copilot`. Keep `case_json.py` and `route_claim.py` free of `entry_ops_mcp` imports (leaving `named_catalog.py` lazy imports intact).



---

#### Workstream 1: `voice:` Renderer, Dynamic `collectible_checkpoints` & Authoring Validator (`entry-ops-core`, `entry-ops-mcp`, `pack-authoring-mcp`)

1. **`collect_open_playbook_checkpoints` & `render_voice_directive` (`packages/entry-ops-core/src/entry_ops_core/graph/route_claim.py`):**
* Keep `render_voxtral_directive` at line 734 intact so existing `voxtral` unit tests continue to pass.
* Define `MAGPIE_PCM_SAMPLE_RATES = frozenset({8000, 16000, 22050, 44100, 48000})` (rejecting `24000` and `bool`, accepting `48000`) and reuse `SAFE_VOICE_FIELDS = frozenset({"policy_number", "fnol_number", "vehicle_label", "loss_date"})`.
* Implement `collect_open_playbook_checkpoints(playbook: dict, case_doc: dict, active_checkpoint_key: str | None = None) -> list[dict]`:
* Walk `playbook.get("priorities") or list((playbook.get("actions") or {}).keys())` in priority order and inspect each action item `act` in `(playbook.get("actions") or {}).get(probe_id) or []`.


* For each unique `key = act.get("checkpoint_key")`:
* If `act.get("opportunistic_extract") is False` and `key != active_checkpoint_key`, skip `key`.
* If `str((case_doc.get("checkpoints") or {}).get(key) or "") == ""`:
* Read optional `extractor_hint = ((act.get("voice") or {}) if isinstance(act.get("voice"), dict) else {}).get("extractor_hint")` (so normalization guidance like `"Format as YYYY-MM-DD."` lives under `voice.extractor_hint` without mutating the route's top-level `checkpoint_prompt`).
* Append item:
```python
item = {
    "checkpoint_key": key,
    "allowed_values": act.get("allowed_values"),
    "checkpoint_prompt": str(act.get("checkpoint_prompt") or ""),
}
if extractor_hint:
    item["extractor_hint"] = str(extractor_hint)

```








* Implement `render_voice_directive(action: dict, case_doc: dict, playbook: dict | None = None) -> dict | None`:
* If `"voice"` is not in `action` or `action["voice"] is None`, return `None` (raise `ValueError` if non-dict).
* Validate `language_code` (default `"en-US"`, non-empty `str`) and `voice_name` (default `"Magpie-Multilingual.EN-US.Aria.Neutral"`, non-empty `str`).
* Validate `sample_rate_hz` (default `22050`): must be an `int` (not `bool`) in `MAGPIE_PCM_SAMPLE_RATES`; otherwise raise `ValueError`.
* Validate `boost_score` (default `20.0`): must be `int` or `float` (not `bool`) in `0.0..100.0`; render `boost_phrases` through `SAFE_VOICE_FIELDS`, drop empty strings, and slice `[:100]` (kept on the route contract; not sent to offline HTTP Parakeet).
* Render optional `speaking_line`, `reprompt_line`, `filler_line`, and `emergency_speaking_line` using `SAFE_VOICE_FIELDS` (fail closed with `ValueError` on unknown or unclosed `{{...}}` placeholders; missing allow-listed fields render as `""` with runs of 2+ spaces collapsed).
* Reject `[pace=...]` and `[emotion=...]` bracket tags on `voice:` strings with `ValueError`, and enforce post-interpolation length `<= 1800` characters (`ValueError` if exceeded).
* Build result dict:
```python
out = {
    "language_code": language_code,
    "voice_name": voice_name,
    "sample_rate_hz": sample_rate_hz,
    "barge_in": bool(raw.get("barge_in", True)),
    "boost_score": float(boost_score),
    "boost_phrases": boost_phrases,
}

```


Attach optional `"speaking_line"`, `"reprompt_line"`, `"filler_line"`, `"emergency_speaking_line"`, `"extractor_instructions"` (`str`), `"extractor_hint"` (`str`), and `"emergency_values"` (`list[str]`) **only** when declared on `raw`.
* Let `active_key = action.get("checkpoint_key")`. When `active_key` is set and `isinstance(playbook, dict)`, attach:
```python
out["collectible_checkpoints"] = collect_open_playbook_checkpoints(
    playbook, case_doc, active_checkpoint_key=active_key
)

```




* **Thread `playbook` through `_decision` and `_exception_decision`:**
* Add `playbook: dict | None = None` to `_decision(...)` (and `_exception_decision(...)` where it delegates to `_decision`), and pass the loaded `playbook` dict at every call site inside `route_claim` (both `first_match` and `parallel_lanes` paths, including `default_action`).


* Inside `_decision(...)`, call `vox = render_voice_directive(action, case_doc, playbook=playbook)` and set `decision["voice"] = vox` **only when `vox is not None**` (alongside the existing `decision["voxtral"]` check).




2. **Forward `"voice"` in `mcp_tools/entry-ops-mcp/src/entry_ops_mcp/intake.py`:**
* Leave `ROUTE_FIELDS` untouched. Right next to `if isinstance(decision.get("voxtral"), dict):`, add:
```python
if isinstance(decision.get("voice"), dict):
    route["voice"] = decision["voice"]

```




3. **Extend `R-PB-04` in `mcp_tools/pack-authoring-mcp/src/pack_authoring_mcp/validate.py`:**
* Alongside the existing `voxtral` loop in `R-PB-04`, check every action that declares `"voice"`: verify `act["voice"]` is a `dict` and call `render_voice_directive(act, dummy_case_doc, playbook=pb)` (recording an `R-PB-04` `ERROR` if `ValueError` is raised) so `validate_pack_draft("fnol_voice")` validates all 15 `voice:` blocks.





---

#### Workstream 2: Migrate `packs/fnol_voice/` Playbook (15 Blocks) & Clean Up Bundle Egress

1. **Migrate all 15 `voxtral:` blocks in `packs/fnol_voice/playbook/playbook.yaml` to `voice:`:**
* Replace every `voxtral:` key with `voice:`, removing `voice_id`, `target_streaming_delay_ms`, `context_bias`, and all `[pace=...]` / `[emotion=...]` tags.
* **Keep every existing `checkpoint_prompt` string unchanged** (e.g., `F_INTAKE_LOSS_DATE` keeps `"What date did the loss happen?"` so the top-level route `checkpoint_prompt` field does not drift). Put format normalization notes under `voice.extractor_hint` where needed (e.g., on `F_INTAKE_LOSS_DATE`, add `extractor_hint: "Normalize spoken date to YYYY-MM-DD."`).
* Set `language_code: "en-US"`, `sample_rate_hz: 22050`, `boost_score: 20.0`, and `boost_phrases:` (preserving `{{policy_number}}`, `{{vehicle_label}}`, and domain terms).
* Set `voice_name: "Magpie-Multilingual.EN-US.Aria.Calm"` on `F_INTAKE_SAFETY`, and `voice_name: "Magpie-Multilingual.EN-US.Aria.Neutral"` on the remaining 14 actions.
* Declare emergency-transfer behavior on `F_INTAKE_SAFETY` under `voice:`:
```yaml
emergency_values: ["EMERGENCY_911"]
emergency_speaking_line: "Please hang up and dial 9-1-1 if anyone needs immediate medical attention, or stay on the line while I transfer you to an emergency specialist."

```


* Keep `F_INTAKE_FINALIZE` `filler_line` as plain spoken text (`"Thank you. Give me just a moment while I check your policy {{policy_number}}."`, while allowing YAML authors to opt into `<speak>...</speak>` SSML without code edits).
* Keep `allowed_values: ["YES", "NO"]` double-quoted on `F_INTAKE_THIRD_PARTY`, and keep all CEL expressions, priorities, and write labels unchanged.


2. **Remove `api.mistral.ai` from `agent_bundles/fnol-voice-copilot/config.json`:**
* Delete `{"host": "api.mistral.ai"}` from `egressRules`, keeping `${user_config.trino_host}`, `${user_config.caii_host}`, `pypi.org`, and `files.pythonhosted.org`.





---

#### Workstream 3: Wire Live CAII HTTP Clients & Pack-Agnostic Slot Extraction (`services/fnol-voice-gateway/`)

Update `voxtral_clients.py` (or `caii_clients.py` with backwards-compatible symbol re-exports in `voxtral_clients.py`), `telephony_ws.py`, and `fnol_session.py` using **only Python stdlib** (no `audioop`, no `httpx`, no `openai`, no `riva`):

1. **`MagpieTTSClient.speak` — Route-Resolved Params, Chunking & Sub-Frame Cancel:**
* Pass route-resolved `language_code` (default `"en-US"`), `sample_rate_hz` (default `22050`, validated against `{8000, 16000, 22050, 44100, 48000}`), and `voice_name` (passing `Magpie-Multilingual.*` unchanged; mapping `us_sarah_neutral` → `Magpie-Multilingual.EN-US.Aria.Neutral`) in the multipart/form POST to `{CAII_TTS_BASE_URL}/audio/synthesize`.
* Keep emoji stripping and defensive `[pace=...]` / `[emotion=...]` stripping at speak time (leaving `<...>` XML intact if YAML opts into SSML).
* Split long inputs (`> 1800` chars) on sentence boundaries outside `<...>` tags into `<= 1800`-char chunks (re-wrapping split `<speak>...</speak>` segments if wrapped in `<speak>`).
* **Sub-frame playback & mid-chunk cancellation:** Slice the extracted WAV `data` PCM bytes into even-byte-aligned sub-frames (e.g., `100 ms` frames = `(sample_rate_hz // 10) * 2` bytes). Check `cancel_event.is_set()` before each HTTP request and before sending each PCM sub-frame to `media`; if set, break immediately and call Twilio's existing `await media.clear()` (keep `clear()` as the primary method on `TwilioMediaStreamAdapter`, adding `clear_playback_buffer` only as an alias).


2. **`ParakeetSTT` + Pure-Stdlib RMS Utterance Framing:**
* Keep `ParakeetSTT.transcribe(pcm_16k_bytes, language="en-US")` wrapping 16-bit mono 16 kHz WAV and posting to `{CAII_STT_BASE_URL}/audio/transcriptions` with `language` and **no `model` form field**.
* Add a pure-stdlib 16-bit signed little-endian PCM RMS framing helper (`struct.unpack_from` or `array('h')` with big-endian byteswap guard; **no `audioop**`) to drain `media.incoming_pcm_16k()`:
* Start capturing once frame RMS `>= silence_rms_threshold` (default `350`), stop after `end_silence_ms` (default `750` ms) of trailing silence after speech (or stream EOF / `None`), and pass the captured utterance bytes to `ParakeetSTT.transcribe(...)`.


* **Post-Parakeet barge-in:** Run TTS sub-frame playback concurrently with utterance framing + `ParakeetSTT.transcribe`. Once Parakeet returns, if `barge_in` is `True` and `len(transcript.strip()) >= 3`, set `cancel_event.set()` and call `await media.clear()` to cancel any remaining TTS sub-frames and flush Twilio's outbound buffer. When `barge_in` is `False` or `len(transcript.strip()) < 3`, do neither.


3. **Domain-Agnostic `CaiiSlotExtractor` (Delete `mistralai/Voxtral-Small-24B-2507` & `submit_fnol_checkpoints`):**
* Delete the unused Mistral Voxtral request body (`mistralai/Voxtral-Small-24B-2507`, `temperature=0.2`, user-only audio payload, and `submit_fnol_checkpoints`) completely (keep `VoxtralSlotExtractor = CaiiSlotExtractor` class alias only if imported).
* Build the function tool (`name: "submit_checkpoints"`) and `system` message dynamically from `route`:
* Read `specs = (route.get("voice") or {}).get("collectible_checkpoints") or [{"checkpoint_key": route["checkpoint_key"], "allowed_values": route.get("allowed_values"), "checkpoint_prompt": route.get("checkpoint_prompt", "")}]`.
* Set `checkpoint_key.enum` to `[s["checkpoint_key"] for s in specs]`.
* Render each collectible slot line from `s["checkpoint_key"]`, `s.get("allowed_values")`, `s.get("checkpoint_prompt")`, and optional `s.get("extractor_hint")`, prefixed by `(route.get("voice") or {}).get("extractor_instructions")` or generic domain-free copy (*"Extract the active checkpoint answer and any other listed checkpoints explicitly stated by the caller. Put verbatim supporting caller text in response_notes. Set needs_clarification=true if the active checkpoint was not answered."*).


* Return `{"updates": [], "needs_clarification": True}` immediately on empty/whitespace `transcript`.
* Otherwise send a stdlib `urllib.request` `POST` to `{CAII_LLM_BASE_URL}/chat/completions` (`CAII_LLM_BASE_URL` already ends in `/v1`), `Authorization: Bearer <KNOX_JWT CDP_TOKEN or>`, `model` from config/env `CAII_EXTRACTOR_MODEL` (default `"nvidia/nemotron-3-super-120b-a12b"`), `temperature: 0.0`, `messages: [{"role": "system", ...}, {"role": "user", "content": transcript}]`, `tools: [tool_schema]`, `tool_choice: {"type": "function", "function": {"name": "submit_checkpoints"}}`, and parse `choices[0].message.tool_calls[0].function.arguments` (with JSON `message.content` fallback).


4. **Session Loop Update (`CaiiFnolVoiceSession` / `VoxtralFnolVoiceSession` in `fnol_session.py`):**
* Read `voice = route.get("voice") or route.get("voxtral") or {}`.
* Resolve `voice_name = voice.get("voice_name") or voice.get("voice_id") or "Magpie-Multilingual.EN-US.Aria.Neutral"`, `language_code = voice.get("language_code", "en-US")`, `sample_rate_hz = int(voice.get("sample_rate_hz", 22050))`, and `barge_in = bool(voice.get("barge_in", True))`, passing them to `MagpieTTSClient.speak(...)`.
* Make `listen: Callable | None = None` optional: when omitted, execute the default live pipeline (`incoming_pcm_16k` RMS framing → `ParakeetSTT.transcribe` → post-transcribe `barge_in` check + `media.clear()` → `CaiiSlotExtractor.extract_from_transcript(transcript, route)`).
* Change default `emergency_transfer_e164` from `"+1911"` to `"+18005550199"`. Check `emergency_triggers = set(voice.get("emergency_values") or [])` (no hardcoded `"EMERGENCY_911"` fallback in Python—the playbook declaration on `F_INTAKE_SAFETY` owns the trigger); when any update's `response_value` is in `emergency_triggers`, speak `voice.get("emergency_speaking_line")` (if set) and transfer to `emergency_transfer_e164`.
* Preserve the exact call order: `create_draft_fnol` → `intake_and_route` → checkpoint loop → emergency transfer → `finalize_fnol_intake` → single post-write `intake_and_route` → triage write → closing line.



---

#### Workstream 4: Verification, Test Updates & 5-Bundle Build

Run and report exact pass/fail counts across all suites:

1. **`packages/entry-ops-core` (149 baseline + new tests):**
* All 149 existing tests pass.
* New tests verify `render_voice_directive` and `collect_open_playbook_checkpoints(playbook, case_doc, active_checkpoint_key=...)`:
* Accepts Magpie sample rates `{8000, 16000, 22050, 44100, 48000}`, rejects `24000` and `bool`, rejects `[pace=slow]` bracket tags, `> 1800`-char lines, and unknown `{{placeholders}}`, and omits `"voice"` when undeclared.
* `collectible_checkpoints` contains all 5 open slots on Turn 0, shrinks to 2 slots when 3 keys are populated in `case_doc["checkpoints"]`, and skips an action with `opportunistic_extract: false` **unless** its `checkpoint_key == active_checkpoint_key` (verifying `_decision` threads both `playbook` and the winning `checkpoint_key` into the collector).




2. **`mcp_tools/entry-ops-mcp` (132 baseline + new tests) & `mcp_tools/pack-authoring-mcp` (6 baseline + new tests):**
* `intake_and_route("fnol_voice", "fnol", "89")` returns `route["voice"]` (no `"voxtral"` key) with `Magpie-Multilingual.EN-US.Aria.Calm`, `emergency_values: ["EMERGENCY_911"]`, 5 items in `collectible_checkpoints` (shrinking to 2 after a 3-slot batch write), and unchanged `checkpoint_prompt` text on `F_INTAKE_LOSS_DATE` (`"What date did the loss happen?"`) with `"extractor_hint"` carried inside `collectible_checkpoints`; existing operational packs emit neither `"voice"` nor `"voxtral"`.
* `pack-authoring-mcp`: `validate_pack_draft("fnol_voice")` returns `valid: True`, and staging an invalid `voice:` block (`sample_rate_hz: 24000` or `{{bad_field}}`) fails with `R-PB-04`.




3. **`services/fnol-voice-gateway` (`tests/test_gateway.py` updates + expanded HTTP tests):**
* **Update existing `tests/test_gateway.py` assertions:**
* Update the slot-extractor test from `submit_fnol_checkpoints`, `temperature=0.2`, and the user-only Voxtral payload to assert `POST .../chat/completions` with tool name `"submit_checkpoints"`, `model="nvidia/nemotron-3-super-120b-a12b"`, `temperature=0.0`, `system` + `user` messages, and dynamic `checkpoint_key` enum derived from `route["voice"]["collectible_checkpoints"]`.
* Update the emergency transfer test from `<Dial>+1911</Dial>` to `<Dial>+18005550199</Dial>` (with `emergency_values: ["EMERGENCY_911"]` supplied on `route["voice"]`).


* Add new mocked-HTTP tests covering:
* Default live turn loop with **no** injected `listen`: 16 kHz speech + silence PCM frames → RMS framing → `ParakeetSTT.transcribe` (`language=en-US`, **no `model` field**) → `CaiiSlotExtractor` → `record_checkpoints_and_route`.
* Route-resolved `sample_rate_hz` (`48000`) and `language_code` sent by `MagpieTTSClient.speak`, `> 1800`-char sentence chunking, sub-frame mid-playback stop on `cancel_event`, and `barge_in=True` (`media.clear()` called on `>= 3` chars) vs. `barge_in=False` (no `media.clear()`).




4. **Static Sweep, Repo Guards & 5-Bundle Build:**
* Grep confirms zero occurrences of `"api.mistral.ai"`, `"Voxtral-Small-24B"`, `"submit_fnol_checkpoints"`, `"EMERGENCY_911"`, or hardcoded FNOL slot names (`"caller_safe_and_injuries"`, `"reported_loss_cause"`) inside `services/fnol-voice-gateway/src/`.
* `tests/test_bundle_routing_guards.py`, `tests/test_compile_precedents.py`, and `tests/test_trino_ddl.py` pass.


* `python scripts/build_awc_bundles.py` cleanly builds all 5 `.tar.gz` archives (`claims-copilot`, `underwriting-copilot`, `finserv-copilot`, `fnol-voice-copilot`, `pack-studio-copilot`) under 64 MiB with clean tar audits.