Copy-paste this final engineering handoff directly to Grok.

---

# Engineering Task (Final): `"iceberg-base"` Catalog, `trino_host` Wiring, Handler Quoting & Trino DDL

## Scope & Current Baseline

The 3-bundle split (`claims-ops-agent`, `underwriting-ops-agent`, `finserv-ops-agent`) and test-set split (`evaluations/test_sets/claims-ops.json`, `underwriting-ops.json`) are **complete—do not redo them**. `adjuster_gui/` is already removed. Execute the three workstreams below in order.

---

## Workstream 1: `"iceberg-base"` Catalog, `trino_host` Wiring & Handler Quoting

1. **Widen catalog regex only & set default (`packages/entry-ops-core` + `mcp_tools/named-catalog-mcp`):**
* In `packages/entry-ops-core/src/entry_ops_core/named_catalog.py` (`prepare_sql`), `trino_client.py`, and the claims, finserv, and underwriting SQL helpers:
* Widen **only** the catalog identifier check to `^[A-Za-z_][A-Za-z0-9_-]*$`.
* Keep schema (`database`) and table identifier checks on `^[A-Za-z_][A-Za-z0-9_]*$`. Spaces, semicolons, and quotes still fail closed.


* Change default `TRINO_CATALOG` from `iceberg` to `iceberg-base` in `named_catalog.py`, `trino_client.py`, and `mcp_tools/named-catalog-mcp/manifest.json`.


2. **Wire `trino_host` end-to-end (reuse existing `config.json` key):**
* In each bundle's `mcp.json` (`claims-ops-agent`, `underwriting-ops-agent`, `finserv-ops-agent`), add `"trino_host": "${user_config.trino_host}"` alongside `knox_jwt` and `trino_jwt_audience`.
* In `mcp_tools/named-catalog-mcp/manifest.json`, map `"TRINO_HOST": "${user_config.trino_host}"`.
* Keep `TRINO_PORT` (`443`) and `TRINO_HTTP_SCHEME` (`https`) as optional manifest defaults (already defaulted in `connect()`), not required prompts.


3. **Quote catalog and schema in Python handlers:**
* Update the claims, finserv, and underwriting Python handlers to emit `"{catalog}"."{schema}".<table>` (e.g., `"iceberg-base"."car_insurance_claims".claim`) instead of unquoted `schema.table`.
* Leave existing value escaping/binding as-is in this pass.
* Update the `mcp_tools/named-catalog-mcp` test assertions that lock old unquoted `schema.table` text. Assert `"iceberg-base"` as a **whole token** (do not match substring `"iceberg"`).


4. **Rebuild bundles & tar size check:**
* Re-run `scripts/build_awc_bundles.py` so vendored tool copies pick up the `entry-ops-core` and `named-catalog-mcp` changes.
* Add `.tar.gz` packaging + a `<= 64 MiB` size check for all three bundles.





---

## Workstream 2: Trino Iceberg DDL & Seeds (`ddl/trino_iceberg/`)

Create `ddl/trino_iceberg/` for `"iceberg-base"`. **Do NOT delete `ddl/hive_iceberg/**` until these scripts have been applied to an empty `iceberg-base` catalog on Trino and all seed rows are selected back.

1. **Schemas & per-pack audit tables:**
* Create `"iceberg-base"."car_insurance_claims"` (shared by `claims` and `fnol`), `"iceberg-base"."underwriting"`, and `"iceberg-base"."retirement_distributions"`.
* Provision `agent_run_audit` and `agent_run_evidence` inside **each** schema with `WITH (format = 'PARQUET', format_version = 2, partitioning = ARRAY['run_id'])` (`run_id VARCHAR` in the column list; add a SQL comment noting that high-volume production should partition by day or hour).


2. **Hive/Impala → Trino SQL translation:**
* `STORED BY ICEBERG` / `TBLPROPERTIES ('format-version'='2')` → `WITH (format = 'PARQUET', format_version = 2)`
* `STRING` → `VARCHAR`; `INT` → `INTEGER`; `TIMESTAMP` → `TIMESTAMP(6)`
* **Preserve indicator types:** Keep `VARCHAR` where Hive used `STRING` and readers/CEL expect `'Y'` or `'true'`; use `BOOLEAN` only where Hive DDL and readers already expect a boolean.
* `INSERT INTO TABLE db.tbl ...` → `INSERT INTO "iceberg-base"."<schema>".tbl ...`
* `CAST('2025-07-08 22:10:00' AS TIMESTAMP)` → `TIMESTAMP '2025-07-08 22:10:00.000000'`; `CURRENT_TIMESTAMP()` → `CURRENT_TIMESTAMP`
* Remove all `INVALIDATE METADATA`, `REFRESH`, `SET VAR:...`, and `${var:...}` syntax.


3. **Complete seed coverage:**
* Port all existing seeds from `ddl/hive_iceberg/`: claims `401`–`404`, FNOL `88`, underwriting **`9100`–`9107**` (including `9104`–`9107`), and distributions `7001`–`7003` and `7011`–`7017`.


* Rollovers `8001`–`8002` stay fixture-only (no Trino DDL/seeds).




4. **Update docs & runbooks:**
* Update `docs/pd-path-demo.md`, `docs/deny-path-demo.md`, and `docs/fnol-path-demo.md` to Trino ANSI SQL against `"iceberg-base"."car_insurance_claims"`.


* Update `docs/adr/Architecture & Migration Specification v3.md` to record `"iceberg-base"`, the 3-bundle topology, and `ddl/trino_iceberg/` (noting `ddl/hive_iceberg/` stays until live Trino apply is verified).



---

## Workstream 3: Verification & Acceptance Criteria

Run and report exact pass/fail counts for:

1. **`packages/entry-ops-core`:** Full `pytest` suite passing (121+ tests), including `TRINO_CATALOG="iceberg-base"` acceptance, rejection of hyphens in schema/table names, and rejection of spaces, semicolons, and quotes.
2. **`mcp_tools/named-catalog-mcp`:** Full `pytest` suite passing (120+ tests) with updated whole-token `"iceberg-base"."<schema>".<table>` assertions.
3. **Trino DDL lint (`tests/test_trino_ddl.py`):**
* Create top-level `tests/test_trino_ddl.py` and add `sqlglot` as a dev/lint-only dependency.
* Parse every `.sql` file under `ddl/trino_iceberg/` with `sqlglot.parse(..., read="trino")` and assert zero parse errors.
* Strip SQL comments (or inspect parsed statements) before asserting zero occurrences of `STORED BY ICEBERG`, `TBLPROPERTIES`, `INSERT INTO TABLE`, `INVALIDATE METADATA`, Impala `REFRESH` statements, `CURRENT_TIMESTAMP()`, or `${var:` (comments mentioning the word "refresh" must not fail).
* Assert `agent_run_audit` and `agent_run_evidence` exist in all three schemas and underwriting seeds `9100`–`9107` are present.


4. **Bundle build:** Confirm `scripts/build_awc_bundles.py` builds all three `.tar.gz` archives (`claims-ops-agent`, `underwriting-ops-agent`, `finserv-ops-agent`) cleanly and each is `<= 64 MiB`.