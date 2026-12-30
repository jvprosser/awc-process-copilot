Those five blockers and design gaps are resolved in the locked revision below:

* **Single shared reader (`precedent.py`):** Both `intake_and_route` (`route["checkpoint_precedent"]`) and `get_checkpoint_precedent` call `read_checkpoint_precedent(pack_id, checkpoint_key)` in `mcp_tools/entry-ops-mcp/src/entry_ops_mcp/precedent.py`, and child reason-capture keys (`subro_override_reason`) short-circuit with `found: False` so precedent attaches only on decision gates (`R4.1a`).


* **Safe file fallback & real demo claims:** Live mode defaults to `PRECEDENT_FILE_FALLBACK=1`, falling back to bundled `packs/<pack_id>/precedents/<checkpoint_key>.md` only when Trino has zero curated rows (`APPROVED`/`REJECTED`/`GRADUATED`) and zero qualifying live `reason_code` clusters (or before the migration runs), keeping live claim **411** and stub claim **401** working out of the box while still letting a `REJECTED` or `GRADUATED` row suppress a bullet.


* **Full write-path threading & strict parent-decision validation:** `reason_code` threads through `server.py` → `intake.py` → `checkpoint_writer.py` (`record_checkpoint_input` and `record_checkpoints_batch`), stays off `ROUTE_FIELDS` and `case_json`, and validates two-turn `subro_override_reason` codes strictly against the entry's latest parent `subro_waiver_approved` decision (`PURSUE` vs. `WAIVE`).


* **Explicit publication governance, top-level DDL lint & prompt alignment:** Structured `playbook.yaml` enum labels are explicitly allowed to surface at `>= 3` distinct `entry_id`s under `PRECEDENT_AUTO_PUBLISH_CODES=1` (toggleable to `"0"` for strict `APPROVED`-only mode), free-text/`OTHER` prose always stays `CANDIDATE` until `APPROVED`, `ddl/trino_iceberg/precedent_memory_migration.sql` sits directly in `ddl/trino_iceberg/*.sql` so `tests/test_trino_ddl.py` lints it, `subrogation-agent.md` stays untouched, and all five bundles (including `pack-studio-copilot`) are rebuilt.



```markdown
# Engineering Task (Locked): Hybrid Live Precedent Memory — Controlled `reason_code` + Curated `checkpoint_precedent` Table

## Goal
Decouple runtime precedent updates from `.tar.gz` bundle rebuilds and free-text phrase clustering by:
1. Adding an optional, validated `reason_code` column on `entry_checkpoint_response` and live `COUNT(DISTINCT entry_id) >= 3` aggregation across 1-turn (`subro_waiver_approved`) and 2-turn (`subro_override_reason`) overrides.
2. Adding a curated Iceberg table `checkpoint_precedent` (`CANDIDATE` | `APPROVED` | `REJECTED` | `GRADUATED`) updated only by an offline sync job and human lead SQL—never by runtime agents.
3. Upgrading the single shared reader `read_checkpoint_precedent(pack_id, checkpoint_key)` in `mcp_tools/entry-ops-mcp/src/entry_ops_mcp/precedent.py` so **both** `intake_and_route` (`route["checkpoint_precedent"]`) and `get_checkpoint_precedent` serve live Trino precedents with a documented file fallback and TTL cache.

## Hard Invariants & Architectural Boundaries
- **Zero CEL or playbook-routing changes:** Do **not** modify `priorities`, `probes`, `actions`, `ROUTE_FIELDS`, or `route_claim`. Playbook action `reason_code` in `ROUTE_FIELDS` is unrelated—checkpoint `reason_code` must stay strictly on the checkpoint write path and database tables, out of `signals`, `case_json["checkpoints"]`, and compact route JSON. `subro_decision_has_notes` continues reading `response_notes` only.
- **Explicit publication governance:**
  - **Structured codes (`reason_code != 'OTHER'`):** Display labels come solely from Git-reviewed `checkpoint_reason_codes` in `playbook.yaml` (no user prose). Controlled by `PRECEDENT_AUTO_PUBLISH_CODES` (default `"1"`): when `"1"`, structured codes surface once `COUNT(DISTINCT entry_id) >= PRECEDENT_MIN_CITATIONS` (`3`) unless marked `REJECTED` or `GRADUATED` in `checkpoint_precedent` (and `APPROVED` overrides `summary_text`). When `"0"`, only `APPROVED` rows in `checkpoint_precedent` surface (live counts still refresh `citation_count`/`date_end` on matching `APPROVED` rows).
  - **Free-text / `OTHER` (`CURATED_PROSE`):** Never auto-publishes under any flag; enters `checkpoint_precedent` only as PII-scrubbed `CANDIDATE` via `scripts/compile_precedents.py` and surfaces only when `status = 'APPROVED'`.
  - **`GRADUATED` semantics:** Retires an advisory bullet in `checkpoint_precedent` *after* an engineering PR has codified the rule in `playbook.yaml`; it does not mutate CEL.
  - **Taxonomy rebuild boundary:** Live row counts, candidate syncs, and `APPROVED`/`REJECTED`/`GRADUATED` edits take effect without rebuilding bundles; adding or renaming enum keys in `playbook.yaml` still ships via a bundle rebuild.
- **Zero runtime LLM writes to `checkpoint_precedent`:** Register no MCP tool or `writes:` catalog label that mutates `checkpoint_precedent`.
- **Keep `packages/entry-ops-core` Trino-free** and **do not edit `config.json` or `subrogation-agent.md`**.
- **Branch hygiene:** Do not revert or touch unrelated uncommitted edits on the current branch; scope `git diff` assertions strictly to files listed in this task.

---

## Step 0 — Read-Only Inspection Before Coding
Verify and record exact signatures/lines before making edits:
1. `ddl/trino_iceberg/*.sql` and `tests/test_trino_ddl.py` — inspect current `entry_checkpoint_response` DDL in `"iceberg-base"."car_insurance_claims"` and `"iceberg-base"."underwriting"`, check the `.sql` glob in `tests/test_trino_ddl.py`, and run a quick `sqlglot.parse(..., read="trino")` check on `ALTER TABLE "iceberg-base"."car_insurance_claims".entry_checkpoint_response ADD COLUMN IF NOT EXISTS reason_code VARCHAR` with the installed `sqlglot` version.
2. `packages/entry-ops-core/src/entry_ops_core/` — inspect `get_allowed_checkpoints` and `ROUTE_FIELDS`.
3. `mcp_tools/pack-authoring-mcp/src/pack_authoring_mcp/validate.py` — inspect `R-PB-04` and `R-OPT-01`.
4. `mcp_tools/entry-ops-mcp/src/entry_ops_mcp/` — inspect `precedent.py` (`read_checkpoint_precedent`), `intake.py` (`intake_and_route`, `record_checkpoint_and_route`, `record_checkpoints_and_route` if present), `checkpoint_writer.py` (`record_checkpoint_input`, `record_checkpoints_batch`, pack-to-schema resolution, `sql_utils` usage), `stub_store.py`, and `server.py` (+ `manifest.json`).
5. `scripts/compile_precedents.py`, `agent_bundles/claims-copilot/AGENTS.md`, `agent_bundles/claims-copilot/agents/subrogation-agent.md`, and `docs/subro-waive-precedent-demo.md`.

---

## Workstream 1: Trino Iceberg DDL & Top-Level Migration (`ddl/trino_iceberg/` & `tests/test_trino_ddl.py`)
Do **not** touch `ddl/hive_iceberg/`. Use Trino Iceberg syntax only (`"iceberg-base"."<schema>"`, `VARCHAR`, `INTEGER`, `TIMESTAMP(6)`, `WITH (format = 'PARQUET', format_version = 2)`, zero banned Impala tokens).

1. **Update canonical `entry_checkpoint_response` `CREATE TABLE IF NOT EXISTS`** in the existing `ddl/trino_iceberg/` schema files for `"iceberg-base"."car_insurance_claims"` and `"iceberg-base"."underwriting"` to add `reason_code VARCHAR` (nullable, after `response_notes`).
2. **Add `checkpoint_precedent` `CREATE TABLE IF NOT EXISTS`** in both `"iceberg-base"."car_insurance_claims"` and `"iceberg-base"."underwriting"` base DDL files:
   ```sql
   CREATE TABLE IF NOT EXISTS "iceberg-base"."<schema>".checkpoint_precedent (
     precedent_id          VARCHAR,
     pack_id               VARCHAR,
     checkpoint_key        VARCHAR,
     decision_value        VARCHAR,
     reason_code           VARCHAR,
     summary_text          VARCHAR,
     source_type           VARCHAR,
     citation_count        INTEGER,
     source_checkpoint_ids VARCHAR,
     role_bucket           VARCHAR,
     date_start            TIMESTAMP(6),
     date_end              TIMESTAMP(6),
     status                VARCHAR,
     reviewed_by           VARCHAR,
     reviewed_at           TIMESTAMP(6),
     updated_at            TIMESTAMP(6)
   ) WITH (format = 'PARQUET', format_version = 2);
   ```
   - `source_type`: `'STRUCTURED_CODE' | 'CURATED_PROSE'`
   - `status`: `'CANDIDATE' | 'APPROVED' | 'REJECTED' | 'GRADUATED'`
3. **Add top-level live upgrade script `ddl/trino_iceberg/precedent_memory_migration.sql`** (placed directly in `ddl/trino_iceberg/` so `tests/test_trino_ddl.py`'s `ddl/trino_iceberg/*.sql` glob lints it automatically):
   - `ALTER TABLE "iceberg-base"."car_insurance_claims".entry_checkpoint_response ADD COLUMN IF NOT EXISTS reason_code VARCHAR;`
   - `ALTER TABLE "iceberg-base"."underwriting".entry_checkpoint_response ADD COLUMN IF NOT EXISTS reason_code VARCHAR;`
   -*(If Step 0 finds the pinned `sqlglot` Trino parser rejects `IF NOT EXISTS` inside `ADD COLUMN`, use the exact Trino `ALTER TABLE ... ADD COLUMN` form that passes both Trino Iceberg and `sqlglot.parse(..., read="trino")`, and note the live idempotency instruction in `docs/subro-waive-precedent-demo.md`.)*
   - `CREATE TABLE IF NOT EXISTS` for `"iceberg-base"."car_insurance_claims".checkpoint_precedent` and `"iceberg-base"."underwriting".checkpoint_precedent`.
4. **Update `tests/test_trino_ddl.py`:**
   - Assert `reason_code` is declared on `entry_checkpoint_response` and `checkpoint_precedent` exists in both `"car_insurance_claims"` and `"underwriting"` (and remains absent from `"retirement_distributions"`).
   - Confirm `precedent_memory_migration.sql` is covered by the SQL parse + banned-token loop.

---

## Workstream 2: Declarative `checkpoint_reason_codes` & Parent Mapping (`packs/claims/playbook/playbook.yaml`, `entry-ops-core`, `pack-authoring-mcp`)
1. **Add top-level `checkpoint_override_parents` and `checkpoint_reason_codes` to `packs/claims/playbook/playbook.yaml`** (leaving `priorities`, `probes`, and `actions` untouched):
   ```yaml
   checkpoint_override_parents:
     subro_override_reason: subro_waiver_approved

   checkpoint_reason_codes:
     subro_waiver_approved:
       PURSUE:
         REPEAT_ADVERSE_CARRIER: "Repeat adverse carrier (batch recovery potential)"
         CLEAR_LIABILITY: "Clear liability / strong police or witness evidence"
         POLICY_PRECEDENT: "Policy or portfolio precedent"
         BATCH_RECOVERY: "Bundle with open demands against same carrier"
         OTHER: "Other pursuit rationale (see notes)"
       WAIVE:
         UNECONOMICAL_RECOVERY: "Uneconomical recovery vs. handling/arbitration cost"
         UNCOLLECTIBLE_PARTY: "Uninsured or uncollectible adverse party"
         DISPUTED_LIABILITY: "Weak or disputed liability"
         CONTRACTUAL_WAIVER: "Contractual waiver of subrogation"
         STATUTORY_OR_SOL_BAR: "Statutory, made-whole, or SOL bar"
         SAME_CARRIER_ANTI_SUBRO: "Same-carrier / anti-subrogation rule"
         OTHER: "Other waiver rationale (see notes)"
   ```
2. **Add helpers in `packages/entry-ops-core` (beside `get_allowed_checkpoints`):**
   - `get_checkpoint_override_parents(playbook_or_pack_id) -> dict[str, str]`:
     - Returns `{child_checkpoint_key: parent_checkpoint_key}` (or `{}` when omitted).
     - Fails closed (`ValueError`) if `child_key == parent_key`, if either key is missing from `get_allowed_checkpoints`, or if `parent_key` itself is another child key (no chains/cycles).
   - `resolve_reason_parent(playbook_or_pack_id, checkpoint_key: str) -> str`:
     - Returns `parents.get(checkpoint_key, checkpoint_key)`.
   - `get_allowed_reason_codes(playbook_or_pack_id) -> dict[str, dict[str, dict[str, str]]]`:
     - Returns `{checkpoint_key: {DECISION_UPPER: {CODE_UPPER: label_str}}}` (or `{}` when omitted).
     - Fails closed (`ValueError`) if:
       - `checkpoint_key` is not in `get_allowed_checkpoints` or is declared as a child key in `checkpoint_override_parents` (codes live on the parent decision key only),
       - a decision bucket key is not in that `checkpoint_key`'s non-empty `allowed_values`,
       - any code fails `^[A-Z0-9_]{2,64}$` or has an empty non-string label.
3. **Extend `R-PB-04` in `mcp_tools/pack-authoring-mcp/src/pack_authoring_mcp/validate.py`:**
   - Call `get_checkpoint_override_parents` and `get_allowed_reason_codes` on the loaded playbook dict and emit an `R-PB-04` `ERROR` if either raises `ValueError`. Packs without those keys remain valid.

---

## Workstream 3: Full Write-Path Threading & Strict Parent-Decision Validation (`server.py`, `intake.py`, `checkpoint_writer.py`, `stub_store.py`)
1. **Thread `reason_code: str = ""` across all entry points:**
   - `mcp_tools/entry-ops-mcp/src/entry_ops_mcp/server.py`:
     - `record_checkpoint_and_route(..., response_notes: str = "", reason_code: str = "")` — plain `str = ""` default (no `str | None`, avoiding `anyOf` in JSON Schema). Forward `reason_code=reason_code` to `intake.record_checkpoint_and_route`.
     - `record_checkpoints_and_route(..., updates: list[dict[str, str]], run_id: str = "")` — update docstring/description noting each item dict in `updates` accepts optional `"reason_code": str` alongside `"checkpoint_key"`, `"response_value"`, and `"response_notes"`.
     - Update `manifest.json` tool descriptions if tool parameters are documented there.
   - `mcp_tools/entry-ops-mcp/src/entry_ops_mcp/intake.py`:
     - `record_checkpoint_and_route(..., response_notes: str = "", reason_code: str = "")` → forward `reason_code=reason_code` into `record_checkpoint_input(...)`. Do **not** attach `reason_code` to the returned route dict.
     - Ensure batch wrapper (if routed through `intake.py`) preserves `"reason_code"` on each item in `updates`.
2. **Validate & persist `reason_code` in `checkpoint_writer.py`:**
   - `record_checkpoint_input(..., response_notes: str = "", reason_code: str = "", _parent_decision_override: str | None = None)`:
     - `normalized_code = (reason_code or "").strip().upper()`
     - If `normalized_code == ""`: store `None` (`sql_quote(None)` → SQL `NULL`). Do **not** run any extra parent-lookup SELECT when `normalized_code` is blank (keeps all existing `execute_dml`-mocked unit tests passing without extra query mocks).
     - If `normalized_code != ""`:
       - Load `allowed_codes = get_allowed_reason_codes(pack_id)` and `parents = get_checkpoint_override_parents(pack_id)`.
       - **Case A (`checkpoint_key` is a direct decision key, not in `parents`):**
         - Require `checkpoint_key in allowed_codes`, `response_value.strip().upper() in allowed_codes[checkpoint_key]`, and `normalized_code in allowed_codes[checkpoint_key][response_value.strip().upper()]`; otherwise fail closed (matching `record_checkpoint_input`'s existing error/exception contract for disallowed `response_value`).
       - **Case B (`checkpoint_key` is a child override key, `parent_key = parents[checkpoint_key]`):**
         - Determine the entry's latest parent decision value (`parent_decision`):
           1. Use `_parent_decision_override` if provided by `record_checkpoints_batch` from an earlier item in the same batch;
           2. Else in stub mode (`is_stub_mode()`), read `stub_store.get_checkpoint(pack_id, str(entry_id), parent_key)` → `row.get("response_value")`;
           3. Else in live Trino mode, run:
              `SELECT response_value FROM <qualified_entry_checkpoint_response> WHERE entry_id = <sql_quote(str(entry_id))> AND checkpoint_key = <sql_quote(parent_key)> ORDER BY created_at DESC LIMIT 1`.
         - Normalize `parent_val = (parent_decision or "").strip().upper()`.
         - If `not parent_val` or `parent_val not in allowed_codes.get(parent_key, {})` or `normalized_code not in allowed_codes[parent_key][parent_val]`: **fail closed** (a `WAIVE` reason code on a `PURSUE` decision—or an orphan child reason with no parent decision—must be rejected).
     - **Stub branch:** Store `"reason_code": normalized_code or None` in `stub_store` record; keep `get_latest_checkpoints` returning `{checkpoint_key: response_value}` only.
     - **Live Trino branch:** Insert `(checkpoint_id, entry_id, checkpoint_key, response_value, response_notes, reason_code, responded_by, run_id, created_at)` with `sql_quote(normalized_code or None)`.
     - **Cache invalidation:** On successful checkpoint write (live or stub), call `invalidate_precedent_cache(pack_id)` so subsequent `intake_and_route` calls see newly reached thresholds immediately.
   - `record_checkpoints_batch(pack_id, entry_id, updates, run_id="")`:
     - Pre-validate **every** item (including `reason_code`, tracking any parent decision set earlier in `updates` via an in-batch map `{item_key: item_val}` passed as `_parent_decision_override`) **before** writing any row so partial invalid batches fail closed with zero writes.

---

## Workstream 4: Unified Shared Reader in `mcp_tools/entry-ops-mcp/src/entry_ops_mcp/precedent.py`
Keep `intake.py` calling `read_checkpoint_precedent(pack_id, checkpoint_key.strip())` and `server.py`'s `get_checkpoint_precedent` calling the same `read_checkpoint_precedent(pack_id, checkpoint_key)` so Studio routes and direct MCP calls share one codepath.

1. **Environment controls & cache helpers in `precedent.py`:**
   - `PRECEDENT_SOURCE`: `"trino"` (default when not in stub mode) | `"file"` (forces bundled Markdown).
   - `PRECEDENT_AUTO_PUBLISH_CODES`: `"1"` (default) | `"0"` (`"0"` restricts output to `APPROVED` rows in `checkpoint_precedent`).
   - `PRECEDENT_FILE_FALLBACK`: `"1"` (default) | `"0"`.
   - `PRECEDENT_MIN_CITATIONS`: int, default `3`.
   - `PRECEDENT_GRADUATION_CITATIONS`: int, default `5`.
   - `PRECEDENT_CACHE_TTL_SECONDS`: int, default `60`.
   - Expose `clear_precedent_cache()` and `invalidate_precedent_cache(pack_id: str | None = None)`.
2. **Fail-closed input & pack/schema resolution:**
   - Validate `pack_id` and confirm `checkpoint_key` is in `get_allowed_checkpoints(pack_id)` and contains no `/`, `\`, or `..` (preserve exact existing error return on invalid/undeclared keys).
   - **Short-circuit child override keys:** If `checkpoint_key in get_checkpoint_override_parents(pack_id)` (e.g. `subro_override_reason`), return `{"ok": True, "found": False, "pack_id": pack_id, "checkpoint_key": checkpoint_key, "precedent_markdown": "", "bullets": [], "source": "none"}` immediately without opening Trino (preserving current `intake_and_route` behavior where `route["checkpoint_precedent"]` attaches on `R4.1a` and is omitted on `R4.1a_pursue_reason` / `R4.1a_waive_reason`).
   - **Resolve pack Trino schema:** Read the pack's `catalog/catalog.yaml`. If `package == "fixtures"` or `database` is absent, or `database` is `"retirement_distributions"` (no checkpoint tables), skip Trino and use the file reader (`_read_bundled_file(...)`). (Note: `claims` and `fnol` both map to `"car_insurance_claims"`.)
3. **Stub / file mode (`is_stub_mode()` or `PRECEDENT_SOURCE == "file"`):**
   - Preserve exact existing bundled file behavior (`packs/<pack_id>/precedents/<checkpoint_key>.md` via `resolve_pack(pack_id)`), adding `"source": "file"`.
4. **Live Trino mode (`not is_stub_mode()` and `PRECEDENT_SOURCE == "trino"`):**
   - Return cached entry (`"cached": True`) if fresh within `PRECEDENT_CACHE_TTL_SECONDS`.
   - Identify child override keys for `(pack_id, checkpoint_key)`: `child_keys = [k for k, parent in get_checkpoint_override_parents(pack_id).items() if parent == checkpoint_key]`.
   - **Query A (`checkpoint_precedent`):**
     ```sql
     SELECT precedent_id, decision_value, reason_code, summary_text, source_type,
            CAST(citation_count AS INTEGER) AS citation_count, role_bucket,
            date_start, date_end, status
     FROM <qualify(schema, "checkpoint_precedent")>
     WHERE pack_id = <q(pack_id)>
       AND checkpoint_key = <q(checkpoint_key)>
       AND status IN ('APPROVED', 'REJECTED', 'GRADUATED')
     ```
     *(If Query A fails specifically because `checkpoint_precedent` table does not exist yet on an unmigrated cluster, treat curated rows as `[]` rather than aborting Query B.)*
   - **Query B (`entry_checkpoint_response` live `reason_code` counts):**
     - Deduplicate latest parent row per `entry_id` (`WHERE checkpoint_key = <q(checkpoint_key)>`, `ROW_NUMBER() OVER (PARTITION BY entry_id ORDER BY created_at DESC) = 1`).
     - If `child_keys` is non-empty, `LEFT JOIN` latest child row per `entry_id` (`WHERE checkpoint_key IN (...)`, `rn = 1`) **with `child.created_at >= parent.created_at`** so stale override rows from an earlier flipped decision are ignored.
     - `effective_reason_code = CASE WHEN child.reason_code IS NOT NULL AND TRIM(child.reason_code) <> '' THEN UPPER(TRIM(child.reason_code)) ELSE UPPER(TRIM(COALESCE(parent.reason_code, ''))) END`.
     - Filter `effective_reason_code <> '' AND effective_reason_code <> 'OTHER'`.
     - Group by `UPPER(TRIM(parent.response_value)) AS decision_value, effective_reason_code AS reason_code`, selecting `CAST(COUNT(DISTINCT parent.entry_id) AS INTEGER) AS citation_count`, `MIN(COALESCE(child.created_at, parent.created_at)) AS date_start`, `MAX(COALESCE(child.created_at, parent.created_at)) AS date_end`, with `HAVING COUNT(DISTINCT parent.entry_id) >= <PRECEDENT_MIN_CITATIONS>`.
   - **Merge & fallback rules:**
     - `has_curated_decisions = len(curated_rows) > 0` (any `APPROVED`, `REJECTED`, or `GRADUATED` row exists for `(pack_id, checkpoint_key)`).
     - `suppressed = {(r.decision_value.upper(), (r.reason_code or "").upper()) for r in curated_rows if r.status in ("REJECTED", "GRADUATED")}`.
     - Build merged bullets (sorted by `citation_count DESC, decision_value ASC, id ASC`):
       1. For `APPROVED` `STRUCTURED_CODE` rows not in `suppressed`: emit curated `summary_text` with `max(curated.citation_count, live_count)` and latest `date_end`.
       2. When `PRECEDENT_AUTO_PUBLISH_CODES == "1"`: for live Query B rows whose `(decision_value, reason_code)` is not in `suppressed` and not already emitted in (1), emit using the `playbook.yaml` `checkpoint_reason_codes` label (role bucket: `"adjuster"` for `claims`/`fnol`, `"underwriter"` for `underwriting`, `"specialist"` otherwise).
       3. For `APPROVED` `CURATED_PROSE` rows with `citation_count >= PRECEDENT_MIN_CITATIONS`: emit curated `summary_text`.
     - **Documented file fallback (`PRECEDENT_FILE_FALLBACK == "1"`):**
       - If merged bullets is empty **and** `not has_curated_decisions` (no `APPROVED`/`REJECTED`/`GRADUATED` rows exist in Trino and live `reason_code` has not reached 3 citations yet), fall back to `_read_bundled_file(pack_id, checkpoint_key)` with `"source": "file_fallback"` so demo claims (`411`, `401`) keep their compiled precedent until Trino precedent rows exist.
       - If `has_curated_decisions` is `True` (e.g., a lead `REJECTED` or `GRADUATED` the bullet) or `PRECEDENT_FILE_FALLBACK == "0"`, do **not** fall back to the file; return `{"ok": True, "found": False, "pack_id": pack_id, "checkpoint_key": checkpoint_key, "precedent_markdown": "", "bullets": [], "source": "trino"}`.
   - **Error handling (never crash `intake_and_route`):**
     - If Trino is unconfigured (`TRINO_HOST` / `knox_jwt` missing in offline unit tests) or raises table/column-not-found (`SCHEMA_NOT_FOUND` / `TABLE_NOT_FOUND` / `COLUMN_NOT_FOUND` before DDL migration) and `PRECEDENT_FILE_FALLBACK == "1"`, return `_read_bundled_file(...)` (`"source": "file_fallback"`), uncached.
     - On any other Trino error (or when `PRECEDENT_FILE_FALLBACK == "0"`), return `{"ok": False, "found": False, "error": str(exc), "pack_id": pack_id, "checkpoint_key": checkpoint_key, "precedent_markdown": "", "bullets": [], "source": "trino"}` without raising and without caching.
5. **Markdown renderer format (matches current `AGENTS.md` relay contract):**
   ```markdown
   # Team Precedent: subro_waiver_approved

   Pack `claims`. Advisory only. This does not change CEL routing.

   ## Team Precedent

   - **pursue-repeat-adverse-carrier** `PURSUE` (3 citations, adjuster, 2026-12-17T18:00:00Z to 2026-12-27T18:10:00Z): Repeat adverse carrier (batch recovery potential)

   ## Rule Graduation Candidates

   None.
   ```
   - Bullets with `citation_count >= PRECEDENT_GRADUATION_CITATIONS` (`5`) also render under `## Rule Graduation Candidates`.

---

## Workstream 5: Offline Candidate Sync (`scripts/compile_precedents.py`)
1. Make `--input-file` and `--from-trino` a **mutually exclusive required argparse group** so existing `python scripts/compile_precedents.py --input-file ...` works identically. Require `--pack-id <id>` when `--from-trino` is selected; add `--write-candidates` and `--dry-run`.
2. Bootstrap `sys.path` lazily inside `--from-trino` only (`packages/entry-ops-core/src` and `mcp_tools/entry-ops-mcp/src`) so `--input-file` offline runs stay Trino-free.
3. In `--from-trino` mode:
   - Query `entry_checkpoint_response` in `"iceberg-base"."<pack_database>"`, pair child override rows (`subro_override_reason`, `child.created_at >= parent.created_at`) with latest parent decision rows per `entry_id`.
   - Group structured codes (`reason_code` present and `!= 'OTHER'`) by `(decision_value, reason_code)` with `COUNT(DISTINCT entry_id) >= min_citations` (`source_type = 'STRUCTURED_CODE'`, seeded with the `playbook.yaml` enum label).
   - Group `OTHER` and blank-`reason_code` rows with non-empty `response_notes` using the existing deterministic PII scrubber + canonical normalizer + role-bucket mapper with `COUNT(DISTINCT entry_id) >= min_citations` (`source_type = 'CURATED_PROSE'`).
4. When `--write-candidates` is passed (and not `--dry-run`):
   - Deterministic `precedent_id` = short SHA-256 slug of `f"{pack_id}:{checkpoint_key}:{decision_value}:{reason_code_or_pattern_hash}"`.
   - Read existing rows in `checkpoint_precedent` for `(pack_id, checkpoint_key)`:
     - Missing → `INSERT` with `status = 'CANDIDATE'`, `reviewed_by = NULL`, `reviewed_at = NULL`.
     - Existing `status == 'CANDIDATE'` → update `citation_count`, `source_checkpoint_ids`, `date_start`, `date_end`, `summary_text`, `updated_at`.
     - Existing `status in ('APPROVED', 'REJECTED', 'GRADUATED')` → **never** overwrite `status`, `summary_text`, `reviewed_by`, or `reviewed_at` (for `APPROVED`, refresh only `citation_count`, `source_checkpoint_ids`, `date_end`, `updated_at`).

---

## Workstream 6: Minimal Prompt Update & Runbook (`AGENTS.md` & `docs/subro-waive-precedent-demo.md`)
1. **Do NOT edit `agent_bundles/claims-copilot/agents/subrogation-agent.md`** and **do NOT touch `packs/claims/precedents/subro_waiver_approved.md`** on disk.
2. **`agent_bundles/claims-copilot/AGENTS.md`:**
   - Leave the current orchestrator `checkpoint_precedent` route-JSON relay rule, Open-Checkpoint STOP rule, hard pre-delegation gate (`Never call task unless intake_and_route or record_checkpoint_and_route...`), two-arg `task` rule, and `query_view_for_question` routing untouched.
   - Update **Step 1 (checkpoint replies)** only: when calling `record_checkpoint_and_route` on `subro_waiver_approved` or `subro_override_reason` with a user rationale, also pass `reason_code` mapped to the closest declared code (`PURSUE`: `REPEAT_ADVERSE_CARRIER`, `CLEAR_LIABILITY`, `POLICY_PRECEDENT`, `BATCH_RECOVERY`, `OTHER`; `WAIVE`: `UNECONOMICAL_RECOVERY`, `UNCOLLECTIBLE_PARTY`, `DISPUTED_LIABILITY`, `CONTRACTUAL_WAIVER`, `STATUTORY_OR_SOL_BAR`, `SAME_CARRIER_ANTI_SUBRO`, `OTHER`), or `""` when the user gave no rationale. Continue passing verbatim rationale text in `response_notes`.
3. **`docs/subro-waive-precedent-demo.md`:**
   - Document the live Trino migration (`ddl/trino_iceberg/precedent_memory_migration.sql`), backfilling `reason_code = 'REPEAT_ADVERSE_CARRIER'` on demo claims `411`, `412`, `413`, running `compile_precedents.py --from-trino --pack-id claims --write-candidates --dry-run`, approving/rejecting/graduating rows in `checkpoint_precedent` (noting `GRADUATED` is set only after a `playbook.yaml` CEL rule lands), and note the new live bullet label `Repeat adverse carrier (batch recovery potential)` vs. the bundled fallback bullet `repeat adverse carrier`.

---

## Workstream 7: In-Repo Verification, Unconditional 5-Bundle Rebuild & Split Smoke Plan

### Part A — In-Repo Automated Gates (Required for Code Complete)
1. **Add/run unit tests across all packages (no live Trino required):**
   - `packages/entry-ops-core`: `get_checkpoint_override_parents`, `resolve_reason_parent`, `get_allowed_reason_codes` (valid `claims`, empty on other packs, fail-closed on bad code/bucket/cycle), and zero leakage into `case_json` or `ROUTE_FIELDS`.
   - `mcp_tools/entry-ops-mcp`:
     - Full threading test: `server.record_checkpoint_and_route` → `intake.record_checkpoint_and_route` → `checkpoint_writer.record_checkpoint_input` persists `reason_code` (and SQL `NULL` when blank) and omits `reason_code` from returned route JSON; `record_checkpoints_batch` threads and pre-validates `reason_code` atomically (including in-batch parent + child pair).
     - Strict two-turn validation: `subro_override_reason` rejects `WAIVE` code when latest `subro_waiver_approved` is `PURSUE`, rejects `PURSUE` code when latest is `WAIVE`, and rejects non-empty `reason_code` when no parent decision exists.
     - Shared reader parity: `intake_and_route` (`route["checkpoint_precedent"]`) and `get_checkpoint_precedent` both reflect live mocked Trino `query_rows` results on `R4.1a` (`subro_waiver_approved`) and omit `checkpoint_precedent` on `R4.1a_pursue_reason` (`subro_override_reason`).
     - Governance & fallback matrix: Option 1 `>= 3` distinct `entry_id`s surfaces (same `entry_id` x3 stays count 1; `OTHER` excluded; stale `child.created_at < parent.created_at` ignored); `PRECEDENT_AUTO_PUBLISH_CODES="0"` hides unapproved live counts; `APPROVED` overrides `summary_text` and surfaces `CURATED_PROSE`; `REJECTED` and `GRADUATED` suppress live counts **without** falling back to bundled `.md`; empty Trino with zero curated rows falls back to bundled `.md` when `PRECEDENT_FILE_FALLBACK="1"` and returns `found: False` when `"0"`; Trino errors return `ok: False, found: False` without crashing `intake_and_route`; TTL cache + write invalidation work.
   - `mcp_tools/pack-authoring-mcp`: `validate_pack_draft(Path("packs/claims"))` passes and invalid `checkpoint_reason_codes` triggers `R-PB-04`.
   - Root `tests/`: `test_compile_precedents.py` (existing `--input-file` tests + mocked `--from-trino --write-candidates` preserving `APPROVED`/`REJECTED`/`GRADUATED`), `test_trino_ddl.py` (including `precedent_memory_migration.sql`), and `test_bundle_routing_guards.py`.
2. **Execute suites and report exact pass counts:**
   ```bash
   cd packages/entry-ops-core && PYTHONPATH=src python3 -m pytest
   cd mcp_tools/entry-ops-mcp && PYTHONPATH=src:../../packages/entry-ops-core/src python3 -m pytest
   cd mcp_tools/pack-authoring-mcp && PYTHONPATH=src:../../packages/entry-ops-core/src python3 -m pytest
   python3 -m pytest tests/
   ```
3. **Rebuild all 5 bundles unconditionally** (all operational bundles vendor `entry-ops-mcp`, and `pack-studio-copilot` vendors `entry-ops-core` + `pack-authoring-mcp`):
   ```bash
   python3 scripts/build_awc_bundles.py --bundle claims-copilot
   python3 scripts/build_awc_bundles.py --bundle underwriting-copilot
   python3 scripts/build_awc_bundles.py --bundle finserv-copilot
   python3 scripts/build_awc_bundles.py --bundle fnol-voice-copilot
   python3 scripts/build_awc_bundles.py --bundle pack-studio-copilot
   ```
   Confirm every `.tar.gz` passes the tar audit and is `<= 64 MiB`, and confirm this task's edits leave `config.json` and `subrogation-agent.md` untouched.

### Part B — Human / Authoring Playground Verification (Post-Upload, Not Blocked In-Repo)
- **Check A (Offline Stub Parity — `trino_stub_mode=1`, Claim `401`):** `Please process claim 401.` stops at `RequestSubroDecision` and displays the bundled `pursue-1` precedent via `route["checkpoint_precedent"]`.
- **Check B (Live Fallback Parity — `trino_stub_mode=0`, Claim `411` cleared of checkpoints, before backfill):** `Please process claim 411.` stops at `RequestSubroDecision` and still displays the fallback precedent rather than blanking out.
- **Check C (Live Option 1 + Option 2 — `trino_stub_mode=0`, after running `precedent_memory_migration.sql` and setting `reason_code = 'REPEAT_ADVERSE_CARRIER'` on 3 distinct claims):** `Please process claim 411.` (with `411`'s own checkpoint cleared or using another `< $1,000` subro demo claim while 3 distinct `entry_id`s hold `REPEAT_ADVERSE_CARRIER`) displays `Repeat adverse carrier (batch recovery potential)` from Trino; updating `checkpoint_precedent` `summary_text` with `status = 'APPROVED'` updates the next chat after `60s` with **no bundle rebuild**.

```