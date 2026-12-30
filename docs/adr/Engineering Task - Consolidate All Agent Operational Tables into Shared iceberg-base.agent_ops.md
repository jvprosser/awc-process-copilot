All three blockers and the three explicit locks from Grok's check are folded into the final specification below:

1. **Docs & Gate A.4 alignment:** Added `docs/subro-waive-precedent-demo.md` and `docs/Adding a New Domain Pack.md` to Workstream 4 (8 operating/authoring docs total) and scoped Gate A.4's `docs/` grep strictly to those 8 files (leaving `docs/adr/`, `docs/mcp-fork-charter.md`, and `docs/atlas-ranger-integration-plan.md` untouched).
2. **Parent override-reason lookup (`checkpoint_writer.py`):** Explicitly re-pointed the `parent_key` `SELECT` (`subro_override_reason`) to `agent_ops.entry_checkpoint_response` with `WHERE pack_id = ... AND entry_id = ... AND checkpoint_key = ...`.
3. **Plain `SELECT`s in `compile_precedents.py` & `precedent_store.py`:** Locked `WHERE pack_id = ...` on both plain `entry_checkpoint_response` `SELECT` queries in addition to `precedent.py`'s parent/child CTEs and all `checkpoint_precedent` statements.
4. **Voice vs. professional `convert_fnol_to_claim` `entry_id`:** Professional `packs/fnol` keeps writing the converted claim ID (`'80088'`), while `packs/fnol_voice` (`voice_fnol.py`) keeps writing the FNOL ID (`fid`, `'89'`) under `pack_id = 'fnol_voice'`.
5. **`generic_signals` SQL path (`named_catalog.py`):** `_run_sql` / `_shape_rows` / `_checkpoint_map` resolve `pack_id` from the catalog `package` (matching `_run_handler`) instead of reading `bound`.
6. **`audit_writer.get_handlers()`:** Explicitly updated to pass `p["pack_id"]` (failing closed if missing) rather than `database`, with a Gate A test asserting `claims` (`database="car_insurance_claims"`) writes `pack_id = 'claims'`.

Switch Grok to **Agent mode** and paste the brief below.

```markdown
### Engineering Task (Locked — Execute Now): Consolidate All Agent Operational Tables into Shared `"iceberg-base"."agent_ops"`

#### Goal
Consolidate all five agent operational/control-plane tables out of per-pack application schemas (`car_insurance_claims`, `underwriting`, `retirement_distributions`) into a single shared Trino/Iceberg schema, `"iceberg-base"."agent_ops"`, governed by one setting (`AGENT_OPS_SCHEMA`, default `"agent_ops"`):
1. `"iceberg-base"."agent_ops".agent_run_audit` (`pack_id` added; `claim_id` renamed to `entry_id`; `needs_llm` and `terminal` remain `BOOLEAN`)
2. `"iceberg-base"."agent_ops".agent_run_evidence` (`pack_id` added; `claim_id` renamed to `entry_id`)
3. `"iceberg-base"."agent_ops".entry_checkpoint_response` (`pack_id` added; `reason_code` included directly)
4. `"iceberg-base"."agent_ops".checkpoint_precedent` (`pack_id` partitioned)
5. `"iceberg-base"."agent_ops".entry_document` (`pack_id` + `day(created_at)` partitioned)

Clean-slate rules:
- **No legacy table fallbacks, dual-writes, or migration DDL.**
- **Strict `pack_id` isolation across `claims`, `fnol` (professional), and `fnol_voice` (consumer):** All three continue sharing `"iceberg-base"."car_insurance_claims"` for **application** tables (`claim`, `fnol`, etc.), while every operational read/write in `agent_ops.*` filters and writes its own `pack_id` (`'claims'`, `'fnol'`, `'fnol_voice'`).
- **Fixture packs unchanged:** `retirement_rollovers` (`package: fixtures`) skips Trino/Iceberg.

---

#### Locked Architectural & Codebase Decisions (Follow Verbatim)
1. **1-arg `qualify(schema)` helper:** Keep `qualify(schema)` returning `"<catalog>"."<schema>"` unchanged (in both `entry_ops_mcp.sql_utils` and `pack_authoring_mcp.precedent_store`). Build table references as `f"{qualify(get_agent_ops_schema())}.<table_name>"`. Do **not** call `qualify()` with 3 arguments or invent `trino_db.get_catalog()`.
2. **`BOOLEAN` columns on `agent_run_audit`:** Keep `needs_llm BOOLEAN` and `terminal BOOLEAN` in `01_agent_ops.sql` and keep `audit_writer._sql_bool` emitting `TRUE`/`FALSE`.
3. **Every query in `checkpoint_writer.py` targets `agent_ops` and filters `pack_id`:**
   - `latest_checkpoint_sql(pack_id, entry_id)` (and `_fallback_checkpoint_sql` in `named_catalog.py`) **must** select `checkpoint_key, response_value, response_notes` filtered by `WHERE pack_id = <quoted_pack_id> AND entry_id = <quoted_entry_id>` so Claims' `subro_decision_has_notes` continues working.
   - The live parent override-reason lookup in `checkpoint_writer.py` (`SELECT response_value ... WHERE entry_id = ... AND checkpoint_key = <parent_key> ORDER BY created_at DESC LIMIT 1`) **must also** target `f"{qualify(get_agent_ops_schema())}.entry_checkpoint_response"` and include `WHERE pack_id = {sql_quote(pack_id)} AND entry_id = {sql_quote(str(entry_id))} AND checkpoint_key = {sql_quote(parent_key)}`.
4. **Delete all superseded per-pack operational DDL:** Delete `ddl/trino_iceberg/agent_run_audit_iceberg.sql`, `ddl/trino_iceberg/agent_ops_entry_document.sql`, `ddl/trino_iceberg/entry_checkpoint_response.sql`, and `ddl/trino_iceberg/precedent_memory_migration.sql` (whichever exist on disk), and strip `agent_run_audit` / `agent_run_evidence` `CREATE TABLE` blocks from `ddl/trino_iceberg/underwriting_iceberg.sql` and `ddl/trino_iceberg/retirement_distributions_iceberg.sql`.
5. **Thread `pack_id` through `packs/fnol` and `packs/fnol_voice` (preserving each pack's `entry_id` convention):**
   - In `packs/fnol/handlers/catalog_handlers.py`, thread `bound["pack_id"]` (`"fnol"`) into `get_fnol_routing_signals` and all FNOL write handlers (`deny_fnol`, `close_fnol_incident_only`, `convert_fnol_to_claim`, `review_fnol`). Professional `convert_fnol_to_claim` **keeps** writing the converted claim ID (`str(80000 + int(fnol_id))`, e.g. `'80088'`) as `agent_run_audit.entry_id`; `deny_fnol`, `close_fnol_incident_only`, and `review_fnol` write the FNOL ID.
   - In `packs/fnol_voice/handlers/voice_fnol.py` (and any sibling voice handler files), thread `pack_id` (`"fnol_voice"`) into all reads and writes. Voice `convert_fnol_to_claim` **keeps** writing the FNOL ID (`str(fid)`, e.g. `'89'`) as `agent_run_audit.entry_id` under `pack_id = 'fnol_voice'`. Update `get_fnol_voice_routing_signals`'s intake-complete read from `{database}.agent_run_audit` (`claim_id`) to `f"{qualify(get_agent_ops_schema())}.agent_run_audit"` filtered by `WHERE pack_id = <quoted_pack_id> AND entry_id = <quoted_fnol_id>`.
6. **`named_catalog.py` (`generic_signals` SQL path):** `_run_handler` injects `pack_id` onto `bound`, whereas `_run_sql` does not. Update `_run_sql` / `_shape_rows` / `_checkpoint_map` / `_fallback_checkpoint_sql` in `packages/entry-ops-core/src/entry_ops_core/named_catalog.py` so `pack_id` is taken directly from the catalog `package` (matching `_run_handler`'s `pack_id` resolution) and passed to `latest_checkpoint_sql(pack_id, entry_id)`. Do **not** add new top-level `trino` or `entry_ops_mcp` imports in `entry-ops-core`.
7. **`audit_writer.get_handlers()` must pass `p["pack_id"]`, never `database`:** Because `car_insurance_claims` satisfies `^[a-z][a-z0-9_]{1,48}$`, passing `database` in the old 2nd positional slot would silently record `pack_id = 'car_insurance_claims'`. Update every wrapper in `audit_writer.get_handlers()` (`begin_agent_audit_run`, `promote_audit_run`, `promote_agent_audit_run`, `append_agent_audit_evidence`, `abandon_agent_audit_run`) to pass `p["pack_id"]` (failing closed if `pack_id` is missing/blank) and ignore `p.get("database")`. Return `"database": schema, "schema": schema` (where `schema = get_agent_ops_schema()`) and `"pack_id": pack_id` in all `audit_writer` JSON receipts.
8. **All precedent & compiler `SELECT`s filter `pack_id`:**
   - `precedent.py`: Target `agent_ops` for `entry_checkpoint_response` and `checkpoint_precedent`; add `WHERE pack_id = <quoted_pack_id>` to **both** the `parent` and `child` CTEs and the `checkpoint_precedent` `SELECT`; skip live Trino reads only when `catalog.get("package") == "fixtures"` or `is_stub_mode()` (remove the `schema == "retirement_distributions"` skip).
   - `scripts/compile_precedents.py` **and** `mcp_tools/pack-authoring-mcp/src/pack_authoring_mcp/precedent_store.py`: Target `agent_ops` and add `WHERE pack_id = <quoted_pack_id>` to their plain `SELECT ... FROM ...entry_checkpoint_response` queries (do **not** query by `checkpoint_key` alone!) as well as every `checkpoint_precedent` `SELECT`, `INSERT`, and `UPDATE`.
9. **Operating docs list & Gate A.4 scope (8 named doc files):**
   - Update these **8** operating/authoring docs to `"iceberg-base"."agent_ops"`, `pack_id`, and `entry_id`:
     1. `docs/compile-precedents.md`
     2. `docs/subro-waive-precedent-demo.md`
     3. `docs/Adding a New Domain Pack.md` (note that new packs need **no** per-pack audit/evidence/checkpoint DDL because operational tables live in shared `agent_ops`)
     4. `docs/pd-path-demo.md`
     5. `docs/fnol-path-demo.md`
     6. `docs/deny-path-demo.md`
     7. `docs/named-queries.md`
     8. `docs/architecture.md`
   - Leave `docs/adr/`, `docs/mcp-fork-charter.md`, `docs/atlas-ranger-integration-plan.md`, and `ddl/hive_iceberg/` untouched, and scope Gate A.4's `docs/` grep strictly to the 8 files above.
10. **`CDF_STUB_MODE` & `s3a://` URI rules:** Keep `CDF_STUB_MODE` / `cdf_stub_mode` intact and independent of `TRINO_STUB_MODE`; replace `ENTRY_DOCUMENT_SCHEMA` / `entry_document_schema` with `AGENT_OPS_SCHEMA` / `agent_ops_schema`; accept both `s3://{bucket}/{prefix}/` and `s3a://{bucket}/{prefix}/` in `document_store.validate_content_uri`.

---

#### Scope & Boundaries
- **Edit / Add / Delete:**
  - `ddl/trino_iceberg/01_agent_ops.sql` (new)
  - `ddl/trino_iceberg/00_schemas.sql` (verify `"iceberg-base"."agent_ops"` is present)
  - `ddl/trino_iceberg/{underwriting_iceberg.sql,retirement_distributions_iceberg.sql}` (strip `agent_run_audit` and `agent_run_evidence`) + re-point any operational seed rows if present
  - Delete `ddl/trino_iceberg/{agent_run_audit_iceberg.sql,agent_ops_entry_document.sql,entry_checkpoint_response.sql,precedent_memory_migration.sql}`
  - `packages/entry-ops-core/src/entry_ops_core/named_catalog.py` (+ `packages/entry-ops-core/tests/`)
  - `mcp_tools/entry-ops-mcp/src/entry_ops_mcp/{sql_utils.py,audit_writer.py,checkpoint_writer.py,precedent.py,document_store.py,intake.py,server.py,stub_store.py}` and `manifest.json`
  - Pack handlers under `packs/{claims,fnol,fnol_voice,underwriting,retirement_distributions}/` and any `mcp_tools/entry-ops-mcp/src/iceberg_mcp_server_*` modules
  - `scripts/compile_precedents.py`
  - `mcp_tools/pack-authoring-mcp/src/pack_authoring_mcp/precedent_store.py` (+ `manifest.json` for `agent_ops_schema`)
  - `agent_bundles/{claims-copilot,underwriting-copilot,finserv-copilot,fnol-voice-copilot,pack-studio-copilot}/{config.json,mcp.json}`
  - The 8 operating docs listed in Decision 9
  - `tests/test_trino_ddl.py`, `tests/test_compile_precedents.py`, `mcp_tools/entry-ops-mcp/tests/*`, `mcp_tools/pack-authoring-mcp/tests/*`
- **Do NOT edit:**
  - `ddl/hive_iceberg/`, `docs/adr/`, `docs/mcp-fork-charter.md`, `docs/atlas-ranger-integration-plan.md`
  - Any `packs/*/playbook/playbook.yaml`
  - Any `AGENTS.md`, `agents/*.md`, or `SKILL.md` files
  - Hand-edited files under `agent_bundles/*/tools/` (rebuild via `scripts/build_awc_bundles.py`)
  - Unrelated dirty files on the branch

---

#### Workstream 1: Unified Trino DDL (`ddl/trino_iceberg/01_agent_ops.sql`) & Cleanup
1. Create `ddl/trino_iceberg/01_agent_ops.sql`:
   ```sql
   CREATE SCHEMA IF NOT EXISTS "iceberg-base"."agent_ops";

   CREATE TABLE IF NOT EXISTS "iceberg-base"."agent_ops".agent_run_audit (
     run_id           VARCHAR,
     event_ts         TIMESTAMP(6),
     pack_id          VARCHAR,
     entry_id         VARCHAR,
     event_type       VARCHAR,
     next_step        VARCHAR,
     agent_role       VARCHAR,
     lane             VARCHAR,
     needs_llm        BOOLEAN,
     terminal         BOOLEAN,
     reason_probe_ids VARCHAR,
     payload_json     VARCHAR
   ) WITH (
     format = 'PARQUET',
     format_version = 2,
     partitioning = ARRAY['pack_id', 'day(event_ts)']
   );

   CREATE TABLE IF NOT EXISTS "iceberg-base"."agent_ops".agent_run_evidence (
     run_id         VARCHAR,
     evidence_ts    TIMESTAMP(6),
     pack_id        VARCHAR,
     entry_id       VARCHAR,
     evidence_type  VARCHAR,
     probe_id       VARCHAR,
     content_format VARCHAR,
     content_text   VARCHAR,
     content_uri    VARCHAR
   ) WITH (
     format = 'PARQUET',
     format_version = 2,
     partitioning = ARRAY['pack_id', 'day(evidence_ts)']
   );

   CREATE TABLE IF NOT EXISTS "iceberg-base"."agent_ops".entry_checkpoint_response (
     checkpoint_id  VARCHAR,
     pack_id        VARCHAR,
     entry_id       VARCHAR,
     checkpoint_key VARCHAR,
     response_value VARCHAR,
     response_notes VARCHAR,
     reason_code    VARCHAR,
     responded_by   VARCHAR,
     run_id         VARCHAR,
     created_at     TIMESTAMP(6)
   ) WITH (
     format = 'PARQUET',
     format_version = 2,
     partitioning = ARRAY['pack_id', 'day(created_at)']
   );

   CREATE TABLE IF NOT EXISTS "iceberg-base"."agent_ops".checkpoint_precedent (
     precedent_id          VARCHAR,
     pack_id               VARCHAR,
     checkpoint_key        VARCHAR,
     decision_value        VARCHAR,
     reason_code           VARCHAR,
     source_type           VARCHAR,
     summary_text          VARCHAR,
     citation_count        INTEGER,
     source_checkpoint_ids VARCHAR,
     role_bucket           VARCHAR,
     status                VARCHAR,
     date_start            TIMESTAMP(6),
     date_end              TIMESTAMP(6),
     reviewed_by           VARCHAR,
     reviewed_at           TIMESTAMP(6),
     updated_at            TIMESTAMP(6)
   ) WITH (
     format = 'PARQUET',
     format_version = 2,
     partitioning = ARRAY['pack_id']
   );

   CREATE TABLE IF NOT EXISTS "iceberg-base"."agent_ops".entry_document (
     document_id        VARCHAR,
     event_id           VARCHAR,
     pack_id            VARCHAR,
     entry_type         VARCHAR,
     entry_id           VARCHAR,
     run_id             VARCHAR,
     direction          VARCHAR,
     doc_type           VARCHAR,
     mime_type          VARCHAR,
     content_uri        VARCHAR,
     object_version_id  VARCHAR,
     sha256             VARCHAR,
     byte_size          BIGINT,
     ocr_confidence     DOUBLE,
     source_system      VARCHAR,
     created_by         VARCHAR,
     created_at         TIMESTAMP(6),
     metadata_json      VARCHAR
   ) WITH (
     format = 'PARQUET',
     format_version = 2,
     partitioning = ARRAY['pack_id', 'day(created_at)']
   );

```

2. Apply Decision 4 deletions/strips and update `tests/test_trino_ddl.py` accordingly.

---

#### Workstream 2: `AGENT_OPS_SCHEMA`, `audit_writer.py`, `document_store.py` & Domain Write Handlers

1. Add `get_agent_ops_schema() -> str` (reading `AGENT_OPS_SCHEMA`, default `"agent_ops"`, validated against `^[A-Za-z_][A-Za-z0-9_]*$`) in `entry_ops_mcp.sql_utils` (and an equivalent helper in `pack_authoring_mcp.precedent_store`).
2. Refactor `audit_writer.py` per Decisions 1, 2, and 7:
* Target `f"{qualify(get_agent_ops_schema())}.agent_run_audit"` and `f"{qualify(get_agent_ops_schema())}.agent_run_evidence"`.
* Write `pack_id` and `entry_id` (`VARCHAR`, extracted from `entry_id` falling back to `claim_id`, `submission_id`, `fnol_id`, `case_id`).
* Scope `abandon_agent_audit_run` `DELETE`s by `WHERE pack_id = <quoted_pack_id> AND run_id = <quoted_run_id>`.
* Update `get_handlers()` to pass `p["pack_id"]` (failing closed if missing/blank), never `database`.


3. Update `document_store.py`, `server.py`, and all pack domain write handlers (`claims`, `fnol`, `fnol_voice`, `underwriting`, `retirement_distributions`) per Decisions 5, 8, and 10.

---

#### Workstream 3: Checkpoints, Routing Signals & Precedent Consolidation

1. Update `checkpoint_writer.py` (insert, `latest_checkpoint_sql`, **and** parent override-reason `SELECT`) and `packages/entry-ops-core/src/entry_ops_core/named_catalog.py` (`_run_sql` / `_shape_rows` / `_checkpoint_map` / `_fallback_checkpoint_sql`) per Decisions 3 and 6. Use deterministic `checkpoint_id` hashed over `run_id:pack_id:entry_id:checkpoint_key`.
2. Update all pack `get_*_routing_signals` handlers (`claims`, `fnol`, `fnol_voice`, `underwriting`, `retirement_distributions`) per Decision 5, including `fnol_voice`'s intake-complete read against `agent_ops.agent_run_audit` (`WHERE pack_id = 'fnol_voice' AND entry_id = ...`).
3. Update `precedent.py`, `scripts/compile_precedents.py`, and `mcp_tools/pack-authoring-mcp/src/pack_authoring_mcp/precedent_store.py` per Decision 8.

---

#### Workstream 4: Bundle Configs & Operating Docs

1. Replace `entry_document_schema` / `ENTRY_DOCUMENT_SCHEMA` with `agent_ops_schema` / `AGENT_OPS_SCHEMA` (`"required": false`, `"default": "agent_ops"`, `"sensitive": false`) in `mcp_tools/entry-ops-mcp/manifest.json` and the 4 operational bundles' `{config.json,mcp.json}` (keeping `cdf_stub_mode` / `CDF_STUB_MODE` intact).
2. Add `agent_ops_schema` / `AGENT_OPS_SCHEMA` (`"required": false`, `"default": "agent_ops"`, `"sensitive": false`) to `mcp_tools/pack-authoring-mcp/manifest.json` and `agent_bundles/pack-studio-copilot/{config.json,mcp.json}`.
3. Update the **8** operating/authoring docs named in Decision 9.

---

#### Workstream 5: Verification & Acceptance Gate

##### Gate A — Automated In-Repo Verification

1. Update existing tests and add consolidation tests covering:
* **`test_trino_ddl.py`:** All `.sql` files in `ddl/trino_iceberg/` parse cleanly under `sqlglot.parse(..., read="trino")`; all 5 operational tables live solely in `"agent_ops"` (`needs_llm BOOLEAN`, `terminal BOOLEAN`, `pack_id`, `entry_id`, zero `claim_id`); zero operational tables remain in application schemas.
* **`audit_writer.get_handlers()` vs. `database` guard:** Calling `append_agent_audit_evidence`, `abandon_agent_audit_run`, and `promote_audit_run` via `named_catalog.execute` on `claims` (`database="car_insurance_claims"`, `pack_id="claims"`) writes/deletes `pack_id = 'claims'` (never `'car_insurance_claims'`).
* **`generic_signals` + `checkpoints: true` (`entry-ops-core`):** Executing a `sql:` read with `shape: generic_signals` and `checkpoints: true` passes the catalog's `pack_id` (from `package`) and `entry_id` to the checkpoint SQL builder and preserves `response_notes`.
* **Parent override-reason lookup & `latest_checkpoint_sql`:** `subro_override_reason` parent decision lookup in `checkpoint_writer.py` queries `"iceberg-base"."agent_ops".entry_checkpoint_response` with `WHERE pack_id = 'claims' AND entry_id = ... AND checkpoint_key = 'subro_waiver_approved'`, and `latest_checkpoint_sql` returns `response_notes` so `subro_decision_has_notes` works unchanged.
* **`fnol` vs `fnol_voice` isolation & `convert_fnol_to_claim` `entry_id`:**
* Checkpoints and writes on notice `89` under `fnol` vs `fnol_voice` stay isolated by `pack_id` in both stub mode and live SQL (including `get_fnol_voice_routing_signals`'s `agent_ops.agent_run_audit` intake-complete check).
* Professional `fnol` `convert_fnol_to_claim` writes audit `entry_id = '80088'` (`pack_id = 'fnol'`), while `fnol_voice` `convert_fnol_to_claim` writes audit `entry_id = '89'` (`pack_id = 'fnol_voice'`).


* **Precedent plain `SELECT`s & CTEs:** Asserts `WHERE pack_id = ...` appears on `precedent.py`'s parent and child CTEs, `scripts/compile_precedents.py`'s `entry_checkpoint_response` `SELECT`, and `pack_authoring_mcp.precedent_store`'s `entry_checkpoint_response` `SELECT`, all targeting `"iceberg-base"."agent_ops"`.
* **`s3://` + `s3a://` URI validation, `CDF_STUB_MODE` independence, and `AGENT_OPS_SCHEMA` override/fail-closed check.**


2. Run all four pytest suites and report exact before/after pass counts:
```bash
cd packages/entry-ops-core && PYTHONPATH=src python3 -m pytest
cd mcp_tools/entry-ops-mcp && PYTHONPATH=src:../../packages/entry-ops-core/src python3 -m pytest
cd mcp_tools/pack-authoring-mcp && PYTHONPATH=src:../../packages/entry-ops-core/src python3 -m pytest
python3 -m pytest tests/

```


3. Rebuild **all 5** bundles (`claims-copilot`, `underwriting-copilot`, `finserv-copilot`, `fnol-voice-copilot`, `pack-studio-copilot`) via `python3 scripts/build_awc_bundles.py` and confirm every `.tar.gz` archive passes `_audit_archive` and stays `<= 64 MiB`.
4. Run a final grep across `ddl/trino_iceberg/`, `packages/`, `mcp_tools/`, `packs/`, `scripts/`, `agent_bundles/`, `tests/`, and the **8** named operating docs (`docs/{compile-precedents.md,subro-waive-precedent-demo.md,Adding a New Domain Pack.md,pd-path-demo.md,fnol-path-demo.md,deny-path-demo.md,named-queries.md,architecture.md}`) confirming zero remaining `<app_schema>.agent_run_audit`, `<app_schema>.agent_run_evidence`, `<app_schema>.entry_checkpoint_response`, or `<app_schema>.checkpoint_precedent` references, then report `git status` and a concise diff summary.

##### Gate B — Pre-Live Trino Cutover Checklist (Operator Step)

1. Apply `ddl/trino_iceberg/01_agent_ops.sql` on Trino (`"iceberg-base"."agent_ops"`).
2. Grant Ranger / Trino privileges on `"iceberg-base"."agent_ops"` (`SELECT, INSERT` on `agent_run_audit`, `agent_run_evidence`, `entry_checkpoint_response`, `entry_document` and `SELECT` on `checkpoint_precedent` for `entry-ops-mcp`; `SELECT, INSERT` on `entry_document` for CDF/NiFi; `SELECT` on `entry_checkpoint_response` and `SELECT, INSERT, UPDATE` on `checkpoint_precedent` for policy leads / `pack-authoring-mcp`).
3. Drop retired per-pack operational tables from `car_insurance_claims`, `underwriting`, and `retirement_distributions`.

```

```