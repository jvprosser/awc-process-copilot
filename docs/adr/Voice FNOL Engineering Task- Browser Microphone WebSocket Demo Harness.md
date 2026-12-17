Here is the reconciled engineering handoff aligned with the session's actual method names (`mcp.intake`, `mcp.batch`, `mcp.write`), stub overlay behavior, single `listen` callback, and test path constraints.

---

### Engineering Task (Reconciled): Browser Microphone WebSocket Demo Harness (`services/fnol-voice-gateway`)

#### Baseline & Hard Invariants

Build a zero-dependency local browser + microphone demo server (`fnol_voice_gateway.browser_harness` + `demo.html`) inside `services/fnol-voice-gateway/` on top of the 302-passing-test baseline (`151` core, `132` MCP, `7` pack-authoring, `5` gateway, `7` repo guards) so `CaiiFnolVoiceSession` can be demonstrated interactively from a laptop browser without Twilio PSTN setup.

* **Confined strictly to `services/fnol-voice-gateway/`:** Do **not** modify any files in `packages/entry-ops-core/`, `mcp_tools/`, `packs/`, `agent_bundles/`, or `scripts/build_awc_bundles.py`.
* **Zero new packages & zero `audioop`:** Use Python stdlib only (`asyncio`, `base64`, `hashlib`, `struct`, `json`, `argparse`, `pathlib`, `sys`). Do **not** add `fastapi`, `uvicorn`, `websockets`, `aiohttp`, or `audioop`. Keep compatibility across Python 3.9 through 3.13.
* **Zero domain tokens in `src/`:** Do **not** hardcode FNOL checkpoint keys (`caller_safe_and_injuries`, `reported_loss_cause`, etc.), allowed enum values (`COLLISION`, `UNDER_500`, `EMERGENCY_911`), or `"api.mistral.ai"` anywhere in `services/fnol-voice-gateway/src/`. Any `--mock-caii` dry-run matcher must read `route["checkpoint_key"]` and `route["voice"]["collectible_checkpoints"]` dynamically from the route payload.
* **Exact session & MCP method contract:** Inspect `services/fnol-voice-gateway/src/fnol_voice_gateway/fnol_session.py` before editing and match the exact methods `CaiiFnolVoiceSession` calls:
* Entry point: `session.start_and_run_call(policy_id, insurable_object_id, fnol_id)` where a cleared FNOL ID is passed as `None` (never `""`), and stub `create_draft_fnol` returns FNOL `89`.
* Media methods: `media.incoming_pcm_16k()`, `media.play_pcm_24k(pcm)` (no sample-rate argument; cache `route["voice"]["sample_rate_hz"]` on the media adapter when a route arrives), `media.clear()` (with `clear_playback_buffer` as alias), and `media.transfer_to_emergency_or_adjuster(call_sid, target, reason)` where `target` is `"+18005550199"` and `reason` is `"emergency"`.
* MCP adapter methods (`LocalEntryOpsMcpAdapter`):
* `mcp.intake(fnol_id)` → `intake_and_route("fnol_voice", "fnol", str(fnol_id))`
* `mcp.batch(fnol_id, updates, run_id)` → `record_checkpoints_and_route(...)` (passing `pack_id="fnol_voice"`, `entry_type="fnol"`, `entry_id=str(fnol_id)`, `updates=updates`, `run_id=run_id`)
* `mcp.write(label, params)` → `named_catalog_mcp.server.run_named_write("fnol_voice", label, params)` (so stub mode dispatches through `apply_fnol_voice_write` and updates the stub overlay on `finalize_fnol_intake` instead of calling `entry_ops_core.named_catalog.execute` directly).





---

#### Workstream 1: Stdlib HTTP + RFC 6455 WebSocket Server & Adapters (`src/fnol_voice_gateway/browser_harness.py`)

1. **Source path bootstrapping for `entry-ops-core` and `entry-ops-mcp`:**
* At module import time in `browser_harness.py` (using `Path(__file__).resolve().parents[3]` to locate the repo root), append `packages/entry-ops-core/src` and `mcp_tools/entry-ops-mcp/src` to `sys.path` if not already present, so both running `python -m fnol_voice_gateway.browser_harness` and running `pytest` from `services/fnol-voice-gateway` resolve `entry_ops_core`, `entry_ops_mcp`, and `named_catalog_mcp` without requiring a new package.


2. **`StdlibWebSocket` (RFC 6455 over `asyncio.StreamReader` / `StreamWriter`):**
* Handle HTTP/1.1 `Upgrade: websocket` handshake (`Sec-WebSocket-Key` + `258EAFA5-E914-47DA-95CA-C5AB0DC85B11` → SHA-1 → Base64 `Sec-WebSocket-Accept` → `101 Switching Protocols`).
* Support masked client-to-server frames (`7-bit`, `16-bit` length `126`, `64-bit` length `127`), fragmented continuation frames (`0x0` + `0x1`), `Ping` (`0x9` → `Pong` `0xA`), and clean `Close` (`0x8`) / `IncompleteReadError` teardown.
* Serialize outbound server-to-client unmasked UTF-8 JSON frames under an `asyncio.Lock`.
* Serve `demo.html` (`Path(__file__).with_name("demo.html")`) on plain HTTP `GET /` or `/demo.html` (`200 OK`, `text/html; charset=utf-8`); return `404 Not Found` for other non-WebSocket paths.


3. **`BrowserMediaStreamAdapter`:**
* Maintain `self.current_sample_rate_hz = 22050` (updated whenever a route arrives with `route["voice"]["sample_rate_hz"]`).
* Maintain `self._pcm_q: asyncio.Queue[bytes | None]` and `self._text_q: asyncio.Queue[str | None]`.
* Inbound message loop:
* `{"event": "pcm_in", "pcm_b64": "..."}` → decode Base64 PCM bytes and push to `self._pcm_q`.
* `{"event": "text_turn", "text": "..."}` → push `str(msg.get("text", ""))` to `self._text_q`.
* `{"event": "hangup"}` or WebSocket close/EOF → push `None` to both `self._pcm_q` and `self._text_q` so any active turn exits immediately.


* Implement `async def incoming_pcm_16k(self) -> AsyncIterator[bytes]` draining `self._pcm_q` until `None`.
* Implement `async def play_pcm_24k(self, pcm: bytes) -> None` sending `{"event": "pcm_out", "sample_rate_hz": self.current_sample_rate_hz, "pcm_b64": base64.b64encode(pcm).decode("ascii")}`.
* Implement `async def clear(self) -> None` sending `{"event": "clear"}`, with `clear_playback_buffer = clear`.
* Implement `async def transfer_to_emergency_or_adjuster(self, call_sid: str, target: str, reason: str) -> None` sending `{"event": "transfer", "call_sid": call_sid, "target": target, "reason": reason}`.
* Implement `async def emit_telemetry(self, kind: str, data: dict[str, Any]) -> None` sending `{"event": "telemetry", "kind": kind, "data": data}`.


4. **`LocalEntryOpsMcpAdapter`:**
* Expose the exact three methods called by `CaiiFnolVoiceSession`:
* `intake(self, fnol_id: str | int) -> dict[str, Any]`: runs `intake_and_route("fnol_voice", "fnol", str(fnol_id))` via `asyncio.to_thread`, updates `media.current_sample_rate_hz` if `route.get("voice", {}).get("sample_rate_hz")` is set, and emits `"route"` telemetry (`next_step` for FNOL `89` starts at `"CollectCallerSafety"` with 5 `collectible_checkpoints`).
* `batch(self, fnol_id: str | int, updates: list[dict[str, str]], run_id: str = "") -> dict[str, Any]`: emits `"checkpoints_submitted"` telemetry, runs `record_checkpoints_and_route(pack_id="fnol_voice", entry_type="fnol", entry_id=str(fnol_id), updates=updates, run_id=run_id)` via `asyncio.to_thread`, updates `media.current_sample_rate_hz`, and emits `"route"` telemetry.
* `write(self, label: str, params: dict[str, Any]) -> dict[str, Any]`: calls `named_catalog_mcp.server.run_named_write("fnol_voice", label, params)` via `asyncio.to_thread` (never `entry_ops_core.named_catalog.execute` directly, so stub mode dispatches through `apply_fnol_voice_write` and updates the overlay on `finalize_fnol_intake`), parses JSON if returned as `str`, and emits `"write_completed"` telemetry.


* When `is_stub_mode()` is true and `start_call` sets `reset_stub: true`, call `reset_stub_state()` before `start_and_run_call`.


5. **Unified `listen` Callback (Live Audio + Typed Text + `--mock-caii`):**
* Because passing a custom `listen` callback to `CaiiFnolVoiceSession` replaces the session's default `_live_listen` pipeline, build a single `listen(route, cancel_event)` coroutine inside `browser_harness.py` that handles both typed text turns and microphone PCM in both live CAII mode and `--mock-caii` mode:
* Race waiting on `media._text_q.get()` against draining `media._pcm_q` through the session's 750 ms trailing-silence RMS utterance framer (`read_utterance`).
* **When a `text_turn` string arrives:** emit `"transcript"` telemetry (`{"text": text, "source": "text"}`). If `not mock_caii`, call the session's slot extractor on `text` and return the extracted updates. If `mock_caii`, match `text` dynamically against `route["checkpoint_key"]` and `route["voice"]["collectible_checkpoints"]` (checking any `allowed_values` token case-insensitively first; falling back to `text.strip()` for slots without `allowed_values`) with zero hardcoded domain strings.
* **When a PCM utterance is framed:**
* In live CAII mode (`not mock_caii`): call `stt.transcribe(utterance_pcm, language=voice.get("language_code", "en-US"))`, emit `"transcript"` telemetry (`{"text": transcript, "source": "mic"}`), apply barge-in (`cancel_event.set()` and `await media.clear()` when `voice.get("barge_in", True)` and `len(transcript.strip()) >= 3`), and pass `transcript` to the session's slot extractor.
* In `--mock-caii` mode: because raw PCM has no transcript text to match against `allowed_values`, emit `"transcript"` telemetry (`{"text": "[mock-mic utterance]", "source": "mic"}`) and return `{"updates": [], "needs_clarification": True}` so the session speaks `reprompt_line` / prompts for text or another utterance without guessing enum values from silent/raw audio.






6. **CLI Entrypoint (`python -m fnol_voice_gateway.browser_harness`):**
* Support `--host` (default `"127.0.0.1"`), `--port` (default `8765`), `--stub-trino` (sets `os.environ["TRINO_STUB_MODE"] = "1"`), and `--mock-caii` (skips live CAII HTTP calls).



---

#### Workstream 2: Single-File Browser Client (`src/fnol_voice_gateway/demo.html`)

Serve `demo.html` from `src/fnol_voice_gateway/demo.html`:

* **Start Call payload:** Read `fnolId = document.getElementById("fnolId").value.trim()`. Send `{"event": "start_call", "fnol_id": fnolId || null, "reset_stub": resetChecked}` (passing `null` when cleared so `start_and_run_call` receives `fnol_id=None`).
* **Push-to-Talk & AudioWorklet (`16000` Hz mono `s16le`):** Stream 100 ms (`1600`-sample) `pcm_in` frames via `AudioWorkletProcessor`. When Push-to-Talk is checked and released (after a turn or at rest), continue sending silent `Int16Array(1600)` frames (~8 frames = 800 ms > 750 ms) so the server's 750 ms trailing-silence detector finalizes the utterance promptly.
* **Typed Utterance input:** Send `{"event": "text_turn", "text": ...}` over the WebSocket.
* **Playback & `"clear"`:** Play `pcm_out` chunks at `msg.sample_rate_hz` (`22050` default) via `AudioBufferSourceNode`; on `{"event": "clear"}`, stop active buffer nodes immediately and reset `nextPlayTime`.
* **Live Telemetry & Transfer Banner:** Display `next_step` (e.g., `CollectCallerSafety`), `checkpoint_key`, `coworker`, `voice.speaking_line` / `filler_line`, `collectible_checkpoints`, transcripts, and render a prominent banner on `{"event": "transfer"}` showing `target` (`+18005550199`) and `reason` (`"emergency"`).

---

#### Workstream 3: Browser Harness Tests & Full Suite Non-Regression (`services/fnol-voice-gateway/tests/test_browser_harness.py`)

Write deterministic async tests on `127.0.0.1` port `0` (zero live CAII or Trino network calls; adding `packages/entry-ops-core/src` and `mcp_tools/entry-ops-mcp/src` to `sys.path` inside the test module):

1. `GET /` returns `200` with `demo.html`, and an RFC 6455 WebSocket client completes the `101 Switching Protocols` handshake and exchanges masked frames (`< 126` bytes and `>= 126` bytes) plus `Ping`/`Pong`.
2. Stub mode (`TRINO_STUB_MODE=1` with `reset_stub_state()`): `start_call` with `fnol_id="89"` (and with `fnol_id=null` exercising `create_draft_fnol` → `89`) streams initial `route` telemetry (`next_step == "CollectCallerSafety"`, 5 `collectible_checkpoints`) and `pcm_out` frames, advances through checkpoints via `text_turn` / mock slot extraction and `finalize_fnol_intake` (through `mcp.write`), re-intakes once, and completes triage (`ConvertFnolToIncidentOnly` or `ConvertFnolToClaim`).
3. Barge-in (`>= 3`-char transcript with `barge_in=True`) emits `{"event": "clear"}`, and an emergency value in `route["voice"]["emergency_values"]` emits `{"event": "transfer", "target": "+18005550199", "reason": "emergency"}`.
4. Confirm `git status` is limited to `services/fnol-voice-gateway/`, confirm zero banned/domain tokens appear in `services/fnol-voice-gateway/src/`, and report pass counts across `entry-ops-core` (151), `entry-ops-mcp` (132), `pack-authoring-mcp` (7), `fnol-voice-gateway` (5 existing + new browser harness tests), and repo guards (7).