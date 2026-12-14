### Engineering Task (Locked): Add `TRINO_STUB_MODE=1` Offline Stub with Stateful HITL Checkpoints

#### Goal & Guardrails

Enable end-to-end offline testing of `mcp_tools/entry-ops-mcp`—`intake_and_route`, `record_checkpoint_and_route`, `list_open_entries`, `run_named_query`, and `run_named_write`—when Trino is unreachable, without modifying any pack playbooks, catalogs, SQL files, handlers, or `entry-ops-core`.

* **Zero edits to `packs/` or `packages/entry-ops-core/`:** All real builders, validators, `get_allowed_checkpoints`, and CEL routing (`route_claim`) execute unmodified against stubbed payloads.
* **Off by default:** `TRINO_STUB_MODE` unset or `"0"` keeps live Trino behavior, Knox JWT checks, and all existing tests unchanged. `is_stub_mode()` treats `"1"`, `"true"`, and `"yes"` (case-insensitive) as enabled.
* **No `packs/` fixture fallback:** All stub JSON files live strictly under `entry_ops_mcp/stub_fixtures/`.

---

#### Workstream 1: Stub Store & Trino Connection Guard (`mcp_tools/entry-ops-mcp/src/entry_ops_mcp/`)

1. **Create `entry_ops_mcp/stub_store.py`:**
* Expose `is_stub_mode() -> bool` (`os.getenv("TRINO_STUB_MODE", "").strip().lower() in {"1", "true", "yes"}`).
* **Read fixture lookup:** Resolve `entry_ops_mcp/stub_fixtures/<pack_id>/<label>/<key>.json` where `<key>` is the entry ID for entry labels and `party_id` for queue labels (`list_adjuster_open_claims/<party_id>.json`, `list_underwriter_open_submissions/<party_id>.json`). **No `default.json` fallback.** If a fixture is missing, return `{"ok": False, "error": f"stub fixture not found: ..."}` (do **not** raise `KeyError`, which intake does not catch).
* **Stateful checkpoint store & write log:** Maintain an in-memory map keyed by `(pack_id, str(entry_id), checkpoint_key)` storing `{checkpoint_id, entry_id, checkpoint_key, response_value, response_notes, responded_by, run_id, created_at}` (latest write wins) plus an in-memory write log list.
* **Explicit persistence only:** Persist/reload JSON state **only** when `TRINO_STUB_STATE_PATH` is explicitly set. Do **not** fall back to `ENTRY_SESSION_DIR/trino_stub_state.json` (intake tests set `ENTRY_SESSION_DIR` for case files and a file there leaks state across tests). Expose `reset_stub_state()` for pytest isolation.


2. **Guard `entry_ops_mcp/trino_db.py`:**
* Make `if is_stub_mode(): raise RuntimeError("TRINO_STUB_MODE=1: live Trino connection blocked")` the **very first line** of `connect()`, before `TRINO_HOST` and Knox JWT checks.



---

#### Workstream 2: Catalog Seam (Bypass `execute()`), Stateful Checkpoints & Playground Toggle

1. **Intercept reads & writes in `named_catalog_mcp/server.py` (do NOT call `execute()` in stub mode):**
* Because `execute()` validates the label/params and immediately runs the handler or SQL file—and queue labels (`list_adjuster_open_claims`, `list_underwriter_open_submissions`) are `sql:` labels—calling `execute()` in stub mode will hit `connect()` and raise before the fixture is read.
* **`op == "list"`:** Does not touch Trino; keep calling `execute()`.
* **`run_named_query` (`op == "query"`):** When `is_stub_mode()` is true, do **not** call `execute()`. Perform the catalog allow-list check (known `pack_id`, label declared under `reads:`, all `required` params present, no undeclared params) directly in `server.py`, then return the JSON fixture from `stub_store` (or `{"ok": False, "error": ...}` if missing).
* **`run_named_write` (`op == "write"`):** Keep the existing rejection of `record_checkpoint_input` first. When `is_stub_mode()` is true, do **not** call `execute()`. Perform the catalog allow-list and required-param check (e.g., `write_audit_event` requires `run_id` and `event_json`; missing required params must fail closed), then append `{pack_id, label, params}` to `stub_store`'s write log and return `{"ok": True, "stub": True, "label": label}`.


2. **Stateful checkpoint branch in `entry_ops_mcp/checkpoint_writer.py`:**
* Place the `is_stub_mode()` branch **after** the existing `checkpoint_key` / `allowed_values` fail-closed validation and **before** `execute_dml`.
* Write the checkpoint record (including `response_notes`, `entry_id` as `str`, `responded_by="stub_user"`) to `stub_store` and append a `CHECKPOINT_RECORDED` entry to the stub write log.


3. **Merge checkpoints onto the inner `signals` dict in `entry_ops_mcp/intake.py`:**
* In `intake_and_route`, right after reading the signals payload and when `is_stub_mode()` is true, merge `stub_store.get_latest_checkpoints(pack_id, entry_id)` (`checkpoint_key -> response_value` only; never `response_notes`) into the **inner** `signals["checkpoints"]` dict when the payload uses the live envelope (`{"claim_id": ..., "signals": {...}, ...}`), or into top-level `checkpoints` if no outer `"signals"` dict exists.


4. **Playground toggle in `mcp_tools/entry-ops-mcp/manifest.json`:**
* Add a `user_config` entry matching the existing entries' schema: `type: "string"`, `title`, `description`, `required: false`, `default: "0"`, and not sensitive (do not set `sensitive: true`). Map `TRINO_STUB_MODE` to `${user_config.trino_stub_mode}`. Leave `config.json` unchanged.



---

#### Workstream 3: Complete Seed Fixtures (`entry_ops_mcp/stub_fixtures/`)

Copy domain shapes strictly into `entry_ops_mcp/stub_fixtures/`:

* **`claims` — Conditional HITL Subrogation (`401` → `R4.1a` → `R4.1b` / `R4.1`):**
* `get_claim_spine/401.json`: Complete triangle (`policy_id`, `insurable_object_id`, `policy_covers_vehicle: true`), `claim_status_code: "OPEN"`, `litigation_indicator: false`, `subrogation_indicator: true`, and `loss_date: "2026-01-15"` (on the spine, not signals).
* `get_claim_routing_signals/401.json`: Live envelope (`{"claim_id": 401, "signals": {...}, "injury_ids": [], "offers": [], "insured_operators": []}`) whose inner `signals` sets `has_subrogation_case: false`, `has_police_report: true`, `has_fault_determination: true`, `paid_loss_amount: 600.0`, `deductible_amount: 250.0`, `adverse_fault_percent: 50.0`, `fault_basis_code: "POLICE_REPORT"`, `checkpoints: {}`. Do **not** set `net_recoverable_amount` (builder computes `(600 + 250) * 0.50 = 425.0`).
* `get_subrogation_view/401.json`: Specialist view payload for `R4.1b` / `R4.1`.


* **`claims` — Litigation Discovery Control (`402` → `R1.2b` `EscalateDiscovery`):**
* `get_claim_spine/402.json`: Complete triangle (`policy_id`, `insurable_object_id`, `policy_covers_vehicle: true`), `claim_status_code: "OPEN"`, `litigation_indicator: true`, `subrogation_indicator: false`.
* `get_claim_routing_signals/402.json`: Envelope whose inner `signals` clears `R1.2a` and triggers `R1.2b` (strict `<`: `filed_date + 2160h < eval_date`)—docket number, counsel, `litigation_status_code: "IN_DISCOVERY"`, empty/null `closed_date`, and `filed_date: "2025-08-01"`.
* `get_litigation_view/402.json` and `list_adjuster_open_claims/<party_id>.json` (exact `party_id`, no `default.json`).


* **`underwriting` — Two-Lane Parallel Smoke (`9104` → `risk_engineering` + `senior_uw`):**
* Copy `9104` (TIV $6M, `FRAME`, no survey) into `get_submission_spine/9104.json` and `get_submission_routing_signals/9104.json`, plus `list_underwriter_open_submissions/<party_id>.json` (exact `party_id`, no `default.json`).



---

#### Workstream 4: Verification & Acceptance Criteria

Run and report exact pass/fail counts:

1. **New pytest suite (`mcp_tools/entry-ops-mcp/tests/test_trino_stub_mode.py`):**
* Call `reset_stub_state()` at the start of every test; unset `TRINO_HOST`, `knox_jwt`, and `TRINO_STUB_STATE_PATH` (and verify setting `ENTRY_SESSION_DIR` does not leak state between tests).
* `intake_and_route("claims", "claim", "401")` hits `R4.1a` (`RequestSubroDecision`) with `checkpoint_key="subro_waiver_approved"`, `allowed_values=["PURSUE", "WAIVE"]`, `checkpoint_context["loss_date"] == "2026-01-15"`, and `checkpoint_context["net_recoverable_amount"] == 425.0`.
* `record_checkpoint_and_route` rejects unknown `checkpoint_key` and disallowed `response_value` (`"MAYBE"`).
* `record_checkpoint_and_route(..., response_value="WAIVE", response_notes="Uneconomical under $500")` stores `response_notes` in `stub_store`, excludes `response_notes` from inner `signals["checkpoints"]`, and re-routes `401` to `R4.1b` (`WaiveSubrogation`, coworker `Subrogation Agent`).
* Updating the same checkpoint to `"PURSUE"` re-routes `401` to `R4.1` (`OpenSubrogationCase`).
* `intake_and_route("claims", "claim", "402")` routes to `R1.2b` (`EscalateDiscovery`).
* `intake_and_route("underwriting", "submission", "9104")` returns `routing_mode == "parallel_lanes"`, `active_lanes` containing **both** `risk_engineering` (`P20`) and `senior_uw` (`P30`) in order, and top-level `next_step == "ORDER_RISK_ENGINEERING_SURVEY"`.
* `list_open_entries` serves both `list_adjuster_open_claims/<party_id>.json` and `list_underwriter_open_submissions/<party_id>.json` (bypassing `execute()` SQL) and returns `{"ok": False, "error": ...}` for an unknown `party_id`.
* `run_named_query` serves `get_subrogation_view` / `get_litigation_view` and returns `{"ok": False, "error": ...}` on missing fixtures; `op="list"` still succeeds.
* `run_named_write` rejects `record_checkpoint_input`, fails closed when required params are missing (e.g., `write_audit_event` without `run_id` / `event_json`), and returns `{"ok": True, "stub": True, "label": ...}` when valid params are supplied.


2. **Full regression & bundle build:**
* `packages/entry-ops-core`, `mcp_tools/entry-ops-mcp`, and `tests/test_trino_ddl.py` all pass.
* `scripts/build_awc_bundles.py` rebuilds `claims-copilot.tar.gz`, `underwriting-copilot.tar.gz`, and `finserv-copilot.tar.gz`, each `<= 64 MiB`.