### Engineering Task (Final): AWC Bundle Packaging, MCP Startup & HITL Checkpoint Hardening

#### Scope & Goal

Fix the runtime, schema, and bundle packaging issues identified during AWC Agent Studio 2.0 test-harness validation across `packages/entry-ops-core`, `mcp_tools/entry-ops-mcp`, `scripts/build_awc_bundles.py`, and all three bundles (`claims-copilot`, `underwriting-copilot`, `finserv-copilot`) while preserving live Trino deployments, underwriting `blocking_route` → `active_lanes` ordering, and clean staged bundle trees.

---

#### Workstream 1: Python Version Ceiling & MCP Manifest (`packages/entry-ops-core`, `mcp_tools/entry-ops-mcp`)

1. **Cap Python `<3.14` in `pyproject.toml`:**
* Set `requires-python = ">=3.9,<3.14"` in `packages/entry-ops-core/pyproject.toml` and `requires-python = ">=3.10,<3.14"` in `mcp_tools/entry-ops-mcp/pyproject.toml` so `uv` never selects Python 3.14+, where `sre_parse` is removed and `cel-python` fails on import.
* Keep `mcp_tools/entry-ops-mcp/manifest.json` `server.mcp_config.args` strictly as:
```json
["run", "--directory", ".", "python", "-m", "entry_ops_mcp.server"]

```


Do **not** add `--python 3.12`.


2. **Make `knox_jwt` and `trino_host` optional in `mcp_tools/entry-ops-mcp/manifest.json`:**
* Change `"required": true` to `"required": false` on both `knox_jwt` and `trino_host` in `manifest.json` `user_config` (`connect()` already fails closed on a live call when missing, and stub mode returns before that check, whereas `"required": true` blocks the broker from starting a stub draft).
* Keep `"TRINO_STUB_MODE": "${user_config.trino_stub_mode}"` in `manifest.json` `env` with `"default": "0"` in `user_config`.



---

#### Workstream 2: `run_id` Generation & `response_notes` Schema (`mcp_tools/entry-ops-mcp`)

1. **Emit `run_id` on the `intake_and_route` success payload (`src/entry_ops_mcp/intake.py`):**
* Add `"run_id": f"run-{pack_id}-{entry_id}-{uuid4().hex[:8]}"` directly on the success dict returned by `intake_and_route` (next to `pack_id`), **not** in `ROUTE_FIELDS` and **not** on `route_claim`.
* Leave error and invalid-graph returns without `run_id`.


2. **Fix FastMCP schema and blank `run_id` handling (`src/entry_ops_mcp/server.py`, `intake.py`, `checkpoint_writer.py`):**
* In `server.py` (which FastMCP reads for the tool JSON schema) and the `intake.py` wrapper, change `record_checkpoint_and_route` defaults to `run_id: str = ""` and `response_notes: str = ""` (plain `str`, not `str | None`, so FastMCP emits `"type": "string"` instead of `anyOf: [string, null]`).
* Inside `record_checkpoint_input` (`checkpoint_writer.py`), if `run_id` is empty or whitespace (`not run_id or not run_id.strip()`), generate `f"chk-{pack_id}-{entry_id}-{uuid4().hex[:8]}"` **before** calling `validate_run_id(run_id)`. Non-empty caller-supplied values such as `"demo-401"` remain unchanged, and malformed values such as `"../bad"` still fail `validate_run_id`.
* Keep the two IDs distinct: `record_checkpoint_and_route` persists the checkpoint row with the checkpoint ID (`chk-...` or caller-supplied ID) and then calls `intake_and_route`, which mints its own `run-...` ID on the returned route dict. Do **not** copy the checkpoint ID onto the returned route.
* Extend `record_checkpoint_input`'s blank-notes normalization so whitespace-only `response_notes` (in addition to `None` and `""`) maps to `None` (producing SQL `NULL` via `sql_utils.sql_quote(None)`), while non-empty notes are stored verbatim.



---

#### Workstream 3: Bundle Config & Pack-Specific Checkpoint Dispatch (`agent_bundles/*`)

1. **Wire `trino_stub_mode` in `config.json` and `mcp.json` across all three bundles (`claims-copilot`, `underwriting-copilot`, `finserv-copilot`):**
* Keep `config.json` `egressRules` as `{"host": "${user_config.trino_host}"}`—do **not** hardcode a lab hostname, and do **not** add `max_steps` to `config.json`.
* In `config.json` `user_config`, add:
```json
"trino_stub_mode": {"type": "string", "sensitive": false}

```


* In `mcp.json` `mcpServers["entry-ops-mcp"].user_config`, add:
```json
"trino_stub_mode": "${user_config.trino_stub_mode}"

```




2. **Update checkpoint reply instructions in `AGENTS.md` (preserving underwriting branch order):**
* **All three bundles (`claims-copilot`, `underwriting-copilot`, `finserv-copilot`):**
* Forward `run_id` from the earlier `intake_and_route` output and pass any rationale the user provided as `response_notes` when calling `record_checkpoint_and_route`.
* Call `record_checkpoint_and_route` **once** per checkpoint reply—never call `record_checkpoint_and_route` twice, and never follow it with `intake_and_route` (the tool already runs intake again).


* **`agent_bundles/underwriting-copilot/AGENTS.md` (edit steps 1 and 5–7 only; preserve existing evaluation order):**
* Keep `blocking_route` first (including `blocking_route.checkpoint_prompt` and a null `blocking_route.coworker`, which replies with `routing_summary`), then `active_lanes` fan-out, then top-level `coworker` / `routing_summary`. Do **not** add a top-level `checkpoint_prompt` check ahead of `active_lanes`.


* **`agent_bundles/claims-copilot/AGENTS.md` & `agent_bundles/finserv-copilot/AGENTS.md`:**
* Dispatch from the returned route using the simpler ladder: if `checkpoint_prompt` is set, present `checkpoint_context`, `checkpoint_prompt`, and `allowed_values` and stop; else if `coworker` is set, delegate one task to `coworker`; else reply directly with `routing_summary`.





---

#### Workstream 4: Clean Staged Trees & Post-Pack Tar Audit (`scripts/build_awc_bundles.py`)

1. **Exclude `*.pyc` and `.DS_Store` in all copy paths as well as `_skip_member`:**
* `_ignore` and `_skip_member` already skip `.venv`, `__pycache__`, and `.pytest_cache`. Add `*.pyc` and `.DS_Store` to `_ignore`, `_skip_member`, **and** the `ignore_patterns` used by both the vendor copy and the pack copy (`copytree` calls into `agent_bundles/*/tools/`) so neither the staged directories nor the tarballs contain leftover bytecode or macOS metadata files.


2. **Enforce root-layout, relative-link, and size checks in the post-pack tar audit:**
* Keep `_pack`'s existing root-relative `arcname` layout and size check, and inspect every `TarInfo` member after writing each `.tar.gz` so the build fails if:
* `AGENTS.md` or `config.json` is missing from the archive root.
* Any member path contains `.venv`, `__pycache__`, or `.pytest_cache`, or ends with `.pyc` or `.DS_Store`.
* Any symlink or hardlink target (`linkname`) starts with `/` or contains `..`.
* Archive size exceeds `64 MiB`.





---

#### Workstream 5: Verification & Acceptance Criteria

Run and report exact pass/fail counts for:

1. **`packages/entry-ops-core` pytest suite:** All existing tests pass.
2. **`mcp_tools/entry-ops-mcp` pytest suite:** All existing tests pass, plus new unit tests verifying:
* `intake_and_route` returns a `run_id` matching `^run-` (and `validate_run_id`) on success, omits it on error/invalid-graph returns, and exposes no raw spine or signals.
* `record_checkpoint_and_route` with `run_id=""` writes a checkpoint row with `chk-{pack_id}-{entry_id}-{8 hex chars}` while the returned route's `run_id` separately matches `^run-`; caller-supplied `run_id` (e.g., `"demo-401"`) is preserved; malformed `run_id` (e.g., `"../bad"`) still fails.
* Calling `record_checkpoint_input` directly with `execute_dml` mocked and `TRINO_STUB_MODE` off (`"0"`) emits an `INSERT` containing `NULL` for empty/whitespace `response_notes` and stores non-empty `response_notes` verbatim.


3. **`tests/test_trino_ddl.py`:** All tests pass.
4. **`scripts/build_awc_bundles.py`:** Rebuilds `claims-copilot.tar.gz`, `underwriting-copilot.tar.gz`, and `finserv-copilot.tar.gz` with clean staged trees and passes all root-file, excluded-artifact, relative-link, and `<= 64 MiB` checks.


Grok:
The three copilot archives now start without a Knox JWT or a Trino host, return a `run_id` on every successful intake, and fail the build if the tar is missing its root files or contains cache junk.

Python is capped at `>=3.9,<3.14` in `entry-ops-core` and `>=3.10,<3.14` in `entry-ops-mcp`. The uv args are unchanged. `knox_jwt` and `trino_host` are optional in the manifest, so a stub draft can spawn. A live connection still fails closed inside `connect()` when either value is missing.

A successful `intake_and_route` adds `run_id` as `run-{pack_id}-{entry_id}-{8 hex chars}`. Error and invalid-graph results do not. `record_checkpoint_and_route` accepts a blank `run_id` and blank `response_notes` as plain strings. On the tool schema, `checkpoint_key` and `response_value` stay required; `run_id` and `response_notes` sit after them so FastMCP does not mark the key and value optional. The Python wrapper keeps the old argument order, so existing callers that pass `run_id` fourth still work. A blank id is filled in as `chk-…` before validation, and that id is what gets stored. The route returned afterward has its own `run-…` id. `../bad` is still rejected. Empty and whitespace notes are stored as SQL `NULL`.

Each bundle's `config.json` and `mcp.json` pass `trino_stub_mode` through, with `sensitive: false`. Egress is still `${user_config.trino_host}`. The checkpoint instructions tell the orchestrator to forward `run_id` and `response_notes`, call the checkpoint tool once, and not call intake again. Underwriting still checks `blocking_route` before `active_lanes`.

The build skips `*.pyc` and `.DS_Store` on every copy into the bundle, then rejects an archive that is missing root `AGENTS.md` or `config.json`, contains `.venv`, `__pycache__`, `.pytest_cache`, `.pyc`, or `.DS_Store`, or has an absolute or `..` link.

| Suite | Result |
| --- | --- |
| `packages/entry-ops-core` | 133 passed |
| `mcp_tools/entry-ops-mcp` | 117 passed |
| `tests/test_trino_ddl.py` | 2 passed |

Rebuilt archives, all under 64 MiB: `claims-copilot.tar.gz` 88432 bytes, `underwriting-copilot.tar.gz` 83815 bytes, `finserv-copilot.tar.gz` 84617 bytes. Staged trees have no bytecode or `.DS_Store` files.