Copy-paste this final, execution-ready engineering handoff to Grok.

---

# Engineering Task (Final — Ready to Execute): Move Legacy `iceberg_mcp_server_*` Handlers into `packs/<id>/handlers/`

## Goal & Explicit Locks

Move the three leftover fork packages (`iceberg_mcp_server_claims`, `iceberg_mcp_server_underwriting`, `iceberg_mcp_server_finserv`) out of `mcp_tools/entry-ops-mcp/src/` into `packs/<id>/handlers/`, matching `packs/fnol/` and `packs/fnol_voice/`.

**Hard locks (do not deviate):**

1. **Keep `named_catalog_mcp`:** Delete only the three `iceberg_mcp_server_*` packages. Keep `src/named_catalog_mcp/`. Set Hatch wheel `packages` to `["src/entry_ops_mcp", "src/named_catalog_mcp"]`.
2. **Flat pack layout (`.py` handler modules only):** Flatten each pack's handlers directly into `packs/<id>/handlers/*.py` with one catalog entrypoint `handlers/handlers.py`. Leave package `__init__.py` files and `iceberg_mcp_server_claims/.DS_Store` behind.
3. **FNOL sibling-import pattern:** Insert `Path(__file__).resolve().parent` onto `sys.path` **once** in each pack's `handlers/handlers.py` entrypoint; sibling modules import each other directly (e.g., `import claim_sql`) without each inserting `sys.path`. Leave `_import_handler_module` in `packages/entry-ops-core/src/entry_ops_core/named_catalog.py` unchanged.
4. **Preserve handler signatures & local SQL helpers:** Keep `get_handlers()` returning `params: dict -> str` callables at the registry boundary. Do not rewrite inner handler signatures or underwriting/finserv `sql.py` `qualify` / `validate_ident` helpers.
5. **Operational bundle scope:** Rebuild and verify the **four operational bundles** via `--bundle` flags. Treat `pack-studio-copilot` as out of scope. Do not hand-edit `agent_bundles/*/tools/`.

---

## Workstream 1: Relocate Pack Handlers into `packs/<id>/handlers/`

1. **Flatten and copy `.py` handler modules only (skip `__init__.py` and `.DS_Store`):**
* `mcp_tools/entry-ops-mcp/src/iceberg_mcp_server_claims/{handlers.py, tools/*.py}` → `packs/claims/handlers/`
* Keep `checkpoint_tools.py` in `packs/claims/handlers/` (owns claims-only `subrogation_amounts_sql`).
* Drop the `audit_tools.py` shim (re-point `test_audit_tools.py` to `entry_ops_mcp.audit_writer`).


* `mcp_tools/entry-ops-mcp/src/iceberg_mcp_server_underwriting/{handlers.py, tools/*.py}` → `packs/underwriting/handlers/`
* `mcp_tools/entry-ops-mcp/src/iceberg_mcp_server_finserv/{handlers.py, tools/*.py}` → `packs/retirement_distributions/handlers/`


2. **Rewrite imports inside the moved files:**
* Platform helpers come from `entry_ops_mcp` (`trino_db`, `sql_utils`, `audit_writer`, `checkpoint_writer`).
* Each pack's `handlers/handlers.py` inserts `Path(__file__).resolve().parent` onto `sys.path` once; sibling modules import each other directly.
* Zero imports from `iceberg_mcp_server_*` or from another pack.


3. **Update `catalog.yaml` in all three packs:**
* Replace `iceberg_mcp_server_*.handlers` with `handlers/handlers.py` while keeping `entry_ops_mcp.audit_writer` in:
* `packs/claims/catalog/catalog.yaml`
* `packs/underwriting/catalog/catalog.yaml`
* `packs/retirement_distributions/catalog/catalog.yaml`


* Update the header comments in **all three** catalogs (including `packs/claims/catalog/catalog.yaml`, which currently says `Handlers run in entry-ops-mcp.`, plus underwriting and retirement_distributions).



---

## Workstream 2: Delete Legacy Packages, Update Tests & Update Docs

1. **Remove legacy packages from `mcp_tools/entry-ops-mcp/`:**
* Delete `src/iceberg_mcp_server_claims/`, `src/iceberg_mcp_server_underwriting/`, and `src/iceberg_mcp_server_finserv/`.
* Update `mcp_tools/entry-ops-mcp/pyproject.toml` `[tool.hatch.build.targets.wheel]` to:
```toml
packages = [
  "src/entry_ops_mcp",
  "src/named_catalog_mcp",
]

```




2. **Re-point all tests that directly import the old packages (FNOL-style `sys.path` insert):**
* For tests that import pack handler or sibling modules directly, insert the target `packs/<id>/handlers` directory onto `sys.path` (matching the existing FNOL tests):
* `mcp_tools/entry-ops-mcp/tests/test_trino_stub_mode.py`
* `mcp_tools/entry-ops-mcp/tests/test_intake_view_decline.py`
* `mcp_tools/entry-ops-mcp/tests-iceberg-mcp-server-claims/` (except FNOL tests; point `test_audit_tools.py` at `entry_ops_mcp.audit_writer` and `test_checkpoint_tools.py` at `packs/claims/handlers/checkpoint_tools.py`)
* `mcp_tools/entry-ops-mcp/tests-iceberg-mcp-server-underwriting/`
* `mcp_tools/entry-ops-mcp/tests-iceberg-mcp-server-finserv/` (except `test_audit_tools.py`, which already imports `entry_ops_mcp.audit_writer`)


* Update `packages/entry-ops-core/tests/test_named_catalog.py` assertions from `"iceberg_mcp_server_finserv.handlers"` and `"iceberg_mcp_server_underwriting.handlers"` to `"handlers/handlers.py"`.


3. **Add static no-regression guard:**
* Add a test asserting zero occurrences of `iceberg_mcp_server_` across `packages/entry-ops-core/src/`, `mcp_tools/entry-ops-mcp/src/`, and `packs/`.


4. **Update stale docs:**
* Update `docs/architecture.md`, `docs/named-queries.md`, `docs/finserv-pattern-pack-status.md`, and `docs/mcp-fork-charter.md` (if present) to reference `packs/<id>/handlers/` instead of `src/iceberg_mcp_server_*/tools/`.



---

## Workstream 3: Verification & Operational Bundle Audit

Run each command from its exact working directory and report pass/fail counts and archive sizes:

1. **`packages/entry-ops-core`:**
```bash
(cd packages/entry-ops-core && python3 -m pytest)

```


2. **`mcp_tools/entry-ops-mcp`:**
```bash
(cd mcp_tools/entry-ops-mcp && PYTHONPATH=src:../../packages/entry-ops-core/src python3 -m pytest)

```


3. **`mcp_tools/pack-authoring-mcp` & path-based pack validation:**
```bash
(cd mcp_tools/pack-authoring-mcp && python3 -m pytest)
(cd mcp_tools/pack-authoring-mcp && PYTHONPATH=src:../../packages/entry-ops-core/src python3 -c '
from pathlib import Path
from pack_authoring_mcp.validate import validate_pack_draft
for pid in ("claims", "underwriting", "retirement_distributions"):
    res = validate_pack_draft(Path("../../packs") / pid)
    assert res["valid"], f"{pid} failed: {res}"
    print(pid, "valid:", res["valid"])
')

```


4. **Repo root tests:**
```bash
python3 -m pytest tests/

```


5. **Rebuild & audit the four operational bundles (`<= 64 MiB` each):**
```bash
python3 scripts/build_awc_bundles.py --bundle claims-copilot
python3 scripts/build_awc_bundles.py --bundle underwriting-copilot
python3 scripts/build_awc_bundles.py --bundle finserv-copilot
python3 scripts/build_awc_bundles.py --bundle fnol-voice-copilot

```


Verify via `tar -tzf` that:
* Zero `iceberg_mcp_server_*` files appear in any archive.
* `claims-copilot.tar.gz` contains `packs/claims/handlers/` and `packs/fnol/handlers/`, and no underwriting or finserv handlers.
* `underwriting-copilot.tar.gz` contains `packs/underwriting/handlers/`, and no claims or finserv handlers.
* `finserv-copilot.tar.gz` contains `packs/retirement_distributions/handlers/`, and no claims or underwriting handlers.
* `fnol-voice-copilot.tar.gz` contains only `packs/fnol_voice/handlers/`.