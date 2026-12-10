Grok caught the last three hidden couplings (`PACKAGES`/`PACKAGE_HANDLERS` in `named_catalog.py`, the three lazy imports in `named_catalog.py`, and the duplicate `audit_tools.py` copies in finserv and underwriting).

Copy-paste this final engineering handoff directly to Grok.

---

### Engineering Task (Final): Zero-Touch Pack Decoupling (`entry-ops-core` & `entry-ops-mcp`)

#### Goal & Scope

Eliminate hard-coded pack allow-lists, handler registries, claims defaults, and cross-pack imports from common code so that adding a new domain pack (SQL-only, fixture-backed, or with pack-local `handlers/`) requires **only** creating `packs/<new_pack>/` and listing it in the bundle map—with **zero edits** to `packages/entry-ops-core` or `mcp_tools/entry-ops-mcp`.

#### Explicitly Out of Scope (Do Not Change)

* **Internal engine symbol names:** Leave `build_claim_graph`, `validate_claim_graph`, `route_claim`, and internal `claim_id` parameter aliases as-is.
* **Bundle/DDL/doc placement:** `agent_bundles/`, `ddl/`, and `docs/` stay outside `packs/`.
* **Offline core boundary:** `packages/entry-ops-core` must never import `trino` at module level; all handler and DB imports must remain lazy.
* **Existing behavior:** Preserve all routing outcomes, parallel lanes, HITL checkpoints, fail-closed SQL safety rules, and `<= 64 MiB` bundle archives.



---

#### Workstream 1: Extract Shared Platform Modules into `entry_ops_mcp`

Consolidate shared Trino, SQL, audit, and checkpoint helpers under `mcp_tools/entry-ops-mcp/src/entry_ops_mcp/` so neither `entry_ops_core`, `entry_ops_mcp`, nor any non-claims pack imports from `iceberg_mcp_server_claims`:

1. **Unified Trino client (`entry_ops_mcp/trino_db.py`):**
* Fold `named_catalog_mcp/trino_client.py` (Knox JWT + `connect`) and all three `impala_tools.py` wrappers (claims, finserv, underwriting) into `entry_ops_mcp/trino_db.py`.
* Update claims, finserv, underwriting, and FNOL handlers to import from `entry_ops_mcp.trino_db`.


2. **Shared SQL utilities (`entry_ops_mcp/sql_utils.py`):**
* Extract `validate_ident`, `qualify`, `sql_quote`, `coerce_bool`, and `sql_bool_truthy` out of `iceberg_mcp_server_claims/tools/claim_sql.py` into `entry_ops_mcp/sql_utils.py`. Leave the claim spine SQL statements in `iceberg_mcp_server_claims`.


3. **Shared audit writer (`entry_ops_mcp/audit_writer.py`):**
* Extract generic `agent_run_audit` insert/promote helpers out of `iceberg_mcp_server_claims/tools/audit_tools.py` into `entry_ops_mcp/audit_writer.py` (exposing `get_handlers()` for audit labels).
* Point claims, underwriting, and distributions catalogs at `entry_ops_mcp.audit_writer` and **delete** the private `audit_tools.py` copies in finserv and underwriting in the same pass.


4. **Shared checkpoint writer (`entry_ops_mcp/checkpoint_writer.py`):**
* Move `record_checkpoint_input`, `latest_checkpoint_sql`, and `checkpoints_from_rows` out of `iceberg_mcp_server_claims/tools/checkpoint_tools.py` into `entry_ops_mcp/checkpoint_writer.py`, importing only from `entry_ops_mcp.{trino_db,sql_utils,audit_writer}`.
* Require `pack_id` explicitly (remove the `"underwriting"` default when `pack_id` is absent).
* Update `entry_ops_mcp/intake.py` and the claims, FNOL, and underwriting routing-signal handlers to import from `entry_ops_mcp.checkpoint_writer`.



---

#### Workstream 2: Drive Intake, Queues, Builders, and Validators Strictly from `pack.yaml`

Extend each pack's `packs/<pack_id>/pack.yaml` (`claims`, `fnol`, `underwriting`, `retirement_distributions`, `retirement_rollovers`) with explicit intake metadata (`graph.builder` is already present on all five packs):

```yaml
entry_type: claim               # claim | fnol | submission | distribution | rollover
graph:
  builder: triangle             # triangle | fnol | generic (default: generic when omitted)
intake:
  spine_label: get_claim_spine
  signals_label: get_claim_routing_signals
  queue_label: list_adjuster_open_claims   # optional; omit if pack has no queue

```

1. **Decouple `mcp_tools/entry-ops-mcp/src/entry_ops_mcp/intake.py`:**
* Delete the hard-coded `(pack_id, entry_type) -> (spine_label, signals_label)` map and queue label map.
* Load `entry_type`, `intake.spine_label`, `intake.signals_label`, and `intake.queue_label` from `pack.yaml` via `entry_ops_core.pack`.
* Preserve fail-closed `(pack_id, entry_type)` mismatch rejection and return `"no queue for this pack"` from `list_open_entries` when `intake.queue_label` is omitted.




2. **Finish builder & validator decoupling in `packages/entry-ops-core`:**
* Change the fallback when `graph.builder` is omitted from `triangle` to `generic`.
* Remove the remaining FNOL sniffs (`entry_type == "fnol"` in `entry.py` and `case.get("fnol_exists")` in `validate_graph.py`) and dispatch strictly on `graph.builder` (`triangle`, `fnol`, `generic`).



---

#### Workstream 3: Remove Package Allow-List & Replace All Handler Registries in `named_catalog.py`

1. **Remove the `PACKAGES` allow-list and all four handler registries in `packages/entry-ops-core/src/entry_ops_core/named_catalog.py`:**
* Delete `PACKAGES`, `PACKAGE_HANDLERS`, `_handlers_for`, `_default_handlers()`, `_finserv_handlers()`, `_underwriting_handlers()`, and `_audit_handlers()`.
* Keep `package: fixtures` as the **only** special case; stop defaulting a missing `package` to `"claims"`.
* Preserve `_run_handler`'s `bound["pack_id"] = package` binding (when `package` is set) so distributions checkpoints continue to store `finserv` without changing existing row keys.


2. **Update the three lazy imports in `named_catalog.py`:**
* Point `_default_query_rows` and `_default_execute_dml` at `entry_ops_mcp.trino_db` (instead of `iceberg_mcp_server_claims.tools.impala_tools`). (`get_schema` is already `sql/get_schema.sql` and needs no Python handler.)
* Point `_record_checkpoint` at `entry_ops_mcp.checkpoint_writer` and require `pack_id` instead of defaulting to `"underwriting"`.


3. **Lazy `handlers:` discovery in `catalog.yaml`:**
* Support an optional `handlers:` field (string or list of strings) in `catalog.yaml` accepting either:
* a pack-local relative `.py` path (e.g., `handlers/catalog_handlers.py`, loaded relative to the pack root via `importlib`), or
* a dotted Python module path.


* Each declared handler module exposes `get_handlers() -> dict[str, Callable]` (or `HANDLERS`).
* **Lazy import requirement:** Load handler modules only when a Python handler label is actually invoked—never at `entry_ops_core` import time.
* SQL-only (`catalog/sql/*.sql`) and `package: fixtures` packs require no `handlers:` entry.


4. **Wire all existing Python-backed packs in the same change:**
* Add `get_handlers()` aggregator modules/functions for claims, underwriting, and finserv/distributions, and declare them (alongside `entry_ops_mcp.audit_writer`) under `handlers:` in `packs/claims/catalog/catalog.yaml`, `packs/underwriting/catalog/catalog.yaml`, and `packs/retirement_distributions/catalog/catalog.yaml`.
* Move `fnol_tools.py` and `fnol_writes.py` out of `iceberg_mcp_server_claims/tools/` into `packs/fnol/handlers/`, re-pointing their imports to `entry_ops_mcp.{trino_db,sql_utils,audit_writer,checkpoint_writer}`, and wire them via a pack-local `handlers:` path in `packs/fnol/catalog/catalog.yaml`.



---

#### Workstream 4: Remove Claims Fallbacks, Baked-In Exemplars, and Dead `mcp_facade` Code

1. **Remove `car_insurance_claims` fallbacks:**
* Remove the `car_insurance_claims` fallback strings in `named_catalog.py` and `graph/case_json.py`. Fail closed if `catalog.yaml` omits `database:` on a non-fixture pack.


2. **Pack-relative templates (`claim_templates.py`):**
* Resolve `packs/<pack_id>/templates.yaml` from the active pack root instead of hard-coding `packs/claims/templates.yaml`. Handle missing `templates.yaml` cleanly.


3. **Remove baked-in claims exemplars (`pre_router/`):**
* Update `pre_route_text` so that when `packs/<pack_id>/exemplars.yaml` does not exist, it returns `{"needs_llm": True, "reason": "no_exemplars_for_pack", ...}` instead of raising `FileNotFoundError`.
* Update any callers/tests that omit the exemplars path, then delete `pre_router/exemplars.yaml`.


4. **Delete dead legacy `mcp_facade` claims client:**
* Delete `mcp_facade/iceberg_client.py`, `mcp_facade/iceberg_sql.py`, `tests/test_iceberg_fallback.py`, and dead exports in `mcp_facade/__init__.py`.
* Drop the unused optional `IcebergFacade` parameter from `build_claim_graph` and remove the `fnol_spine_sql` import from `tests/test_route_claim.py`.



---

#### Workstream 5: Verification & Zero-Touch Acceptance Criteria

Run and report exact pass/fail counts for:

1. **Zero-Touch Synthetic Pack Tests (New Pytests — Required Gate):**
* **`packages/entry-ops-core`:** Create a temporary synthetic pack (`tmp_path/packs/demo_widget/`) with `pack.yaml` (omitting `graph.builder` to verify `generic` default), `playbook/playbook.yaml`, `catalog/catalog.yaml` (no `package` key), `catalog/sql/`, and a stub pack-local `handlers/` module that does **not** import `trino`. Assert `named_catalog` resolves both SQL and stub pack-local handlers without hitting `unknown package`, `pre_route_text` returns `needs_llm: true` (`reason: "no_exemplars_for_pack"`), and `entry_ops_core` imports cleanly without `trino`.
* **`mcp_tools/entry-ops-mcp`:** Assert `intake_and_route`, `record_checkpoint_and_route`, and `list_open_entries` (returning `"no queue for this pack"`) execute cleanly against a synthetic pack with zero edits to `entry-ops-mcp`.


2. **No-Coupling Static Checks:**
* Zero references to `car_insurance_claims` inside `packages/entry-ops-core/src/`.
* Zero imports of `iceberg_mcp_server_claims` inside `packages/entry-ops-core/src/`, `mcp_tools/entry-ops-mcp/src/entry_ops_mcp/`, or `packs/fnol/`.


3. **Full Regression & Bundle Build:**
* `packages/entry-ops-core`: all tests passing.
* `mcp_tools/entry-ops-mcp`: all tests passing (including `packs/fnol/handlers/`).
* `tests/test_trino_ddl.py`: passing.
* `scripts/build_awc_bundles.py`: rebuilds `claims-copilot.tar.gz`, `underwriting-copilot.tar.gz`, and `finserv-copilot.tar.gz`, each `<= 64 MiB`.


Grok:
A new SQL, fixture, or pack-local-handler domain now needs only `packs/<id>/` and a line in the bundle map. `entry-ops-core` and `entry-ops-mcp` no longer carry a pack allow-list, a claims database default, or a claims handler registry.

Intake, queues, and graph building read `entry_type`, `intake`, and `graph.builder` from `pack.yaml`. An omitted builder is `generic`. Handler labels load lazily from each catalog's `handlers:` field. FNOL handlers live in `packs/fnol/handlers/`. Shared Trino, SQL quoting, audit, and checkpoint code lives under `entry_ops_mcp`. The claims Iceberg facade and the baked-in claims exemplar file are gone.

| Suite | Result |
|---|---|
| `packages/entry-ops-core` | 133 passed |
| `mcp_tools/entry-ops-mcp` | 104 passed |
| `tests/test_trino_ddl.py` | 2 passed |
| Bundle archives | `claims-copilot.tar.gz` 85,772 bytes, `underwriting-copilot.tar.gz` 81,112 bytes, `finserv-copilot.tar.gz` 81,830 bytes |

The synthetic-pack tests cover SQL plus a local handler, `needs_llm` when a pack has no exemplars, intake, a checkpoint write, and `"no queue for this pack"`.