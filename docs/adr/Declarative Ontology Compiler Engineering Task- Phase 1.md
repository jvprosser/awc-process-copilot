Copy-paste this final, standalone Phase 1 engineering specification directly to Grok. It folds in all four final fixes—allowing any valid identifier for `package:` in `R-CAT-01` (with `"fixtures"` as the sole mode that skips `database:`), skipping absent optional files (`templates.yaml`, `exemplars.yaml`, `precedents/`) cleanly in `R-OPT-01`, using `${user_config.trino_host}` in `config.json` `egressRules`, and adding `FNOL Voice Agent` to the forbidden specialist list in `skills/pack_authoring/SKILL.md`.

---

### Final Standalone Engineering Specification: Phase 1 — Declarative Ontology Compiler, `pack-authoring-mcp` & `pack-studio-copilot` Bundle

#### 0. Goal & Hard Invariants

Build a standalone, non-disruptive **Pack Studio Copilot** (`agent_bundles/pack-studio-copilot/`) backed by a dedicated authoring MCPB server (`mcp_tools/pack-authoring-mcp/`) and an ahead-of-time ontology sync/codegen compiler (`entry_ops_core.ontology_sync` + `scripts/sync_pack_ontology.py`) inside the existing monorepo.

1. **Five Bundles, Zero Operational Regressions:**
* Do **not** alter runtime routing behavior or files inside `packs/claims/`, `packs/fnol/`, `packs/fnol_voice/`, `packs/retirement_distributions/`, `packs/retirement_rollovers/`, or `packs/underwriting/`.


* Do **not** vendor `pack-authoring-mcp` into any of the four operational bundles (`claims-copilot`, `underwriting-copilot`, `finserv-copilot`, `fnol-voice-copilot`).


* `scripts/build_awc_bundles.py` must build all **five** `.tar.gz` archives (`claims-copilot`, `underwriting-copilot`, `finserv-copilot`, `fnol-voice-copilot`, `pack-studio-copilot`) cleanly under 64 MiB.


2. **Preserve `entry-ops-core` Trino-Free Contract:**
* `packages/entry-ops-core` must have **zero** module-level `trino` or `entry_ops_mcp` imports. Any checkpoint helper import on the `sql:` path must be lazy inside the function body so the existing Trino-free import test stays green.




3. **One-Way Dependency & Python Bounds:**
* `pack-authoring-mcp` vendors `entry-ops-core` at build time; neither `entry-ops-core` nor `entry-ops-mcp` may import `pack-authoring-mcp`.


* Pin `requires-python = ">=3.10,<3.14"` in `mcp_tools/pack-authoring-mcp/pyproject.toml` (protecting `cel-python` from Python 3.14 `sre_parse` removal) and invoke via `["run", "--directory", ".", "python", "-m", "pack_authoring_mcp.server"]` in `manifest.json` (no `--python` flag).


4. **FastMCP & `user_config` Hygiene:**
* Use plain scalar defaults (`str = ""`, `bool = False`) across all FastMCP tool signatures—never `str | None = None`, shared mutable defaults (`[]` / `{}`), or untyped `dict`.
* Every `user_config` key in `mcp_tools/pack-authoring-mcp/manifest.json` must set `"required": false` so the MCP Broker spawns the server cleanly in offline/fixture mode, and all 8 keys must pass through `mcp.json` and `config.json`.



---

#### Workstream 1: `generic_spine` (`case_exists`), `generic_signals` & `build_pack_case` (`packages/entry-ops-core`)

Eliminate boilerplate Python read wrappers (`handlers/*.py`) for `generic`-builder SQL packs while strictly respecting unwrap and callback resolution order:

1. **Read `case_exists` BEFORE `normalize_spine_payload` (`packages/entry-ops-core/src/entry_ops_core/graph/case_json.py`):**
* `studio_io.normalize_spine_payload` unwraps `payload["spine"]` and discards outer envelope keys.
* Inside `build_pack_case`, inspect the **raw** `spine` argument **before** calling `normalize_spine_payload`:
* If `spine` is a `dict` (or JSON string parsing to a `dict`) and `isinstance(raw_spine.get("case_exists"), bool)`, save `explicit_case_exists = raw_spine["case_exists"]`; otherwise `explicit_case_exists = True`.


* Set `case["case_exists"] = explicit_case_exists` when initializing `case` **before** the later `case.update(...)` pass (since keys already on `case` are not overwritten, an inner spine column with the same name cannot overwrite `"case_exists"` back to `True`). All existing callers/fixtures that omit `"case_exists"` continue getting `True`.




2. **`shape: generic_spine` (`packages/entry-ops-core/src/entry_ops_core/named_catalog.py`, `sql:` path only):**
* Fixture and stub reads return unchanged before `_shape_rows` runs.


* On the `sql:` execution path, `shape: generic_spine` returns:
`{"entry_id": str(entry_id), "database": database, "case_exists": bool(rows), "spine": dict(rows[0]) if rows else {}}`.


* When `rows` is empty (`[]`), `case_exists` is `False` and `validate_entry_graph` fails closed on the missing entry.


3. **`shape: generic_signals` with Resolved Callback (`named_catalog.py`, `sql:` path only):**
* Fixture and stub payloads return unchanged before `_shape_rows`.


* Pass the **resolved** SQL runner callback (the exact `query_rows` callable inside `_run_sql` *after* the live default is filled in when `execute(..., query_rows=None)` was called—**not** the original `None` argument on `execute`) plus `(database, entry_id, entry_cfg)` into `_shape_rows`.
* On `shape: generic_signals`, lift `sig = dict(rows[0]) if rows else {}` to a top-level dict.


* When `bool(entry_cfg.get("checkpoints"))` is `True`:
* If the resolved `query_rows` callback is present, lazily import `latest_checkpoint_sql` and `checkpoints_from_rows` from `entry_ops_mcp.checkpoint_writer` inside a `try / except ImportError` block inside the function body (falling back to formatting the standard `ROW_NUMBER() OVER (PARTITION BY checkpoint_key ORDER BY created_at DESC)` SQL over validated identifiers if `entry_ops_mcp` is not installed, e.g., during standalone `entry-ops-core` unit tests with a mock `query_rows`), execute via that resolved callback, and set `sig["checkpoints"] = checkpoints_map`.


* Otherwise set `sig.setdefault("checkpoints", {})`.




4. **Unit Tests (`packages/entry-ops-core/tests/test_generic_sql_shapes.py`):**
* Test a 100% Python-handler-free synthetic `generic` pack (`sql:` + `shape: generic_spine` + `shape: generic_signals` + `checkpoints: true`) end-to-end through `named_catalog.execute` -> `build_entry_graph` -> `validate_entry_graph` -> `route_entry`.


* Verify: (a) existing `entry_id` routes cleanly with merged checkpoints via a mock `query_rows` callback; (b) missing `entry_id` (`rows == []`) produces `case["case_exists"] == False` after `normalize_spine_payload` and fails `validate_entry_graph`; (c) inner spine column `"case_exists": True` cannot override an outer `"case_exists": False`.



---

#### Workstream 2: Enriched Ontology Schema & Sync Compiler (`entry_ops_core.ontology_sync` + `scripts/sync_pack_ontology.py`)

Keep each pack's existing ontology JSON file as the single authoritative field schema inside the pack (no extra `fields.yaml` file).

1. **Resolve Ontology Path From `pack.yaml`:**
* Always resolve a pack's ontology file via the `ontology:` path declared in `pack.yaml` (falling back to `ontology/<pack_id>.json` only when `pack.yaml` omits `ontology:`), because `packs/underwriting/pack.yaml` points to `ontology/submissions.json` (not `ontology/underwriting.json`) and `packs/fnol_voice/pack.yaml` points to `ontology/fnol.json`.




2. **Backwards-Compatible v1.1 Schema & Legacy Types:**
* Support v1.1 field types (`"string"`, `"enum"`, `"double"`, `"currency"`, `"integer"`, `"boolean"`, `"date"`) **and** preserve legacy ontology types (`"number"`, `"string[]"`, `"object[]"`) when loading existing ontology files (`claims.json`, `submissions.json`, `fnol.json`, etc.).


* Treat `"number"`, `"double"`, `"currency"`, and `"integer"` as numeric types across both the compiler and validator.


* Under `fields.<name>`, v1.1 supports: `group` (`"spine"` | `"signal"`), `type`, `enum` (optional list of allowed string literals), `default`, `source` (`"spine.<col>"` or `"signals.<col>"`), `column_is_native_boolean` (optional bool, default `False`), `description`, and optional `ontology_iri`.


* Validate all Mode 1 `field` names, `table` names, and `key_column` names against `^[A-Za-z_][A-Za-z0-9_]*$` (fail closed with `ValueError`). Reject `one_to_many` joins in `sql_generation` (`tables.spine` and `tables.signals` must bind by `key_column = ${entry_id}`).




3. **Mode 1 — Full Codegen (`sql_generation.enabled: true`):**
* **`pack.yaml`:** Surgically update `graph.case_class`, `graph.booleans` (sorted fields where `type == "boolean"`), and `graph.literals` (sorted non-boolean fields) while preserving `id`, `entry_type`, `case_id_param`, `ontology`, `playbook`, `exemplars`, `graph.builder`, and `intake`.


* **`catalog/sql/get_<id>_spine.sql` & `catalog/sql/get_<id>_routing_signals.sql`:** Emit single-statement Trino ANSI SQL (no semicolons) reading `FROM "{catalog}"."{schema}".<table> WHERE <key_column> = ${entry_id}`:


* `double` / `currency` / `number` -> `COALESCE(CAST(<col> AS DOUBLE), <float_default>) AS <field>`
* `integer` -> `COALESCE(CAST(<col> AS BIGINT), <int_default>) AS <field>`
* `string` / `enum` / `date` -> single-quote-escaped default (`'` doubled to `''`): `COALESCE(CAST(<col> AS VARCHAR), '<escaped_default>') AS <field>`
* `boolean` (VARCHAR-flag safe on Iceberg tables, unquoted `TRUE` / `FALSE` default): if `column_is_native_boolean` is `True`, emit `COALESCE(<col>, <TRUE|FALSE>) AS <field>`; otherwise emit:
`COALESCE(TRY_CAST(<col> AS BOOLEAN), LOWER(TRIM(CAST(<col> AS VARCHAR))) IN ('true', '1', 't', 'yes', 'y'), <TRUE|FALSE>) AS <field>`.




* **`catalog/catalog.yaml`:** Surgically ensure `reads.<spine_label>` (`sql: sql/get_<id>_spine.sql`, `shape: generic_spine`, `required: [entry_id]`) and `reads.<signals_label>` (`sql: sql/get_<id>_routing_signals.sql`, `shape: generic_signals`, `checkpoints: true`, `required: [entry_id]`) are wired while leaving specialist views and `writes:` untouched.


* **`fixtures/<spine_label>/*.json` & `fixtures/<signals_label>/*.json`:** Non-destructively patch missing field `default` values into existing fixture JSONs (inside `"spine"` for spine fixtures; top-level or inside `"signals"` matching the existing fixture envelope for signals fixtures) without overwriting existing case values; emit a `1001.json` skeleton when `--init-fixtures` is passed and no fixtures exist.




4. **Mode 2 — Glossary & Validation Only (`sql_generation.enabled: false` or omitted — default for all 6 existing packs):**
* Never modify `pack.yaml`, `catalog.yaml`, or `sql/*.sql`; expose field types, `enum` domains, and descriptions to `validate_pack_draft`.




5. **CLI (`scripts/sync_pack_ontology.py`):**
* Support `--pack <pack_id>`, `--all`, `--write`, `--check` (exits non-zero on drift), and `--init-fixtures`.





---

#### Workstream 3: `mcp_tools/pack-authoring-mcp` Server, Full Validation Matrix, Read-Only Trino, Simulator & Git PR Gate

Create a new `uv` MCPB v0.4 server at `mcp_tools/pack-authoring-mcp/` with copy-on-write session workspaces under `/tmp/pack_authoring/<workspace_id>/packs/<pack_id>/` seeded from `baseline/packs/` (populated at bundle build time, falling back to repo `packs/` in local dev/tests).

##### 3.1 Complete Validation Rules Matrix (`validate_pack_draft`)

Return `{valid: bool, governance_tier: str, errors: list[dict], warnings: list[dict], diff_stats: dict}` where **`valid` is `True` iff `len(errors) == 0**` (warnings never set `valid: False`). Always resolve the pack's ontology file from `pack.yaml`'s `ontology:` path.

* **Manifest Rules (`pack.yaml`):**
* `R-MANIFEST-01` (`ERROR`): Reject hallucinated keys (`pack_id`, `literal_fields`, `numeric_fields`, `boolean_fields`). Require non-empty `entry_type` matching `^[a-z][a-z0-9_]{1,48}$`; if `id` is present, it must match `pack_id`.


* `R-MANIFEST-02` (`ERROR`): `graph.builder` is omitted or in `{"generic", "triangle", "fnol"}`; `graph.literals` and `graph.booleans` are string lists with zero overlap.


* `R-MANIFEST-03` (`ERROR`): `intake.spine_label` and `intake.signals_label` are non-empty and exist under `reads:` in `catalog/catalog.yaml`; if `intake.queue_label` is set, it exists under `reads:` and declares `party_id` in `required`.




* **Catalog & Fixture Rules (`catalog/catalog.yaml`, `fixtures/`):**
* `R-CAT-01` (`ERROR`): Top-level sections use `reads:` and `writes:` (reject `queries:`). If `package:` is present, it must be a non-empty valid identifier matching `^[A-Za-z_][A-Za-z0-9_]*$` (e.g., `claims`, `fnol`, `underwriting`, `finserv`, `fixtures` are all legal — `package` is not a fixed allow-list, and `"fixtures"` is the **only** value that enters fixture mode and skips `database:`). Whenever `package != "fixtures"`, `database:` is required and must match `^[A-Za-z_][A-Za-z0-9_-]*$`.


* `R-CAT-02` (`ERROR`): Each `reads:` entry sets **exactly one** of `{sql, handler, fixture}`; each `writes:` entry sets **exactly one** of `{sql, handler, fixture_write}`. Reject `params:` (must use `required` / `optional` / `binds`).


* `R-CAT-03` (`ERROR`): `writes:` must **not** declare `record_checkpoint_input`, `write_audit_event`, or `append_agent_audit_event` (except `write_audit_event` with `fixture_write: true` when `package == "fixtures"` as kept on `retirement_rollovers` for direct `execute()` tests; `promote_audit_run` remains allowed).


* `R-CAT-04` (`ERROR`): When `graph.builder` is `"generic"` (or omitted) and `reads.<spine_label>` uses `sql:`, the label **must** set `shape: generic_spine`.


* `R-CAT-05` (`ERROR`): Every `fixture:` directory exists under `packs/<pack_id>/` and every `*.json` file inside parses as valid JSON.




* **Trino ANSI SQL Rules (`catalog/sql/*.sql`):**
* `R-SQL-01` (`ERROR`): Referenced SQL file exists, contains **one statement**, **no semicolons**, no `REFRESH` or `INVALIDATE METADATA`, no Impala `${var:...}` or `CURRENT_TIMESTAMP()`. `reads:` SQL starts with `SELECT`, `WITH`, `SHOW`, or `DESCRIBE`; `writes:` SQL starts with `INSERT`, `UPDATE`, or `DELETE`.


* `R-SQL-02` (`ERROR`): Table qualification uses `"{catalog}"."{schema}"` (reject `"${catalog}"` and `"${database}"`). Every `${param}` placeholder appears in `required` or `optional`; bare `?` is rejected unless `binds:` is explicitly declared with matching count.




* **Playbook Rules (`playbook/playbook.yaml`):**
* `R-PB-01` (`ERROR`): Every `actions.<probe_id>` is a non-empty **YAML list**, and **every** probe declared in `probes` (including `exception_probes`) has an `actions.<probe_id>` entry.


* `R-PB-02` (`ERROR`): When `routing_mode: parallel_lanes`, validate presence of `exception_probes`, `blocking_priorities`, `lanes`, and `exception_review`, and ensure no probe ID appears in more than one tier or lane.


* `R-PB-03` (`WARN`): In `parallel_lanes`, emit a `WARN` (never `ERROR`) when any probe in `blocking_priorities` appears *after* the first lane probe ID in `priorities` (identifying it as late-blocking). Also emit `WARN` if a probe matches 0 cases across available pack fixtures.
* `R-PB-04` (`ERROR`): Every `checkpoint_key` matches `^[A-Za-z0-9_.-]{1,64}$` and has non-conflicting `allowed_values` across the playbook (via `get_allowed_checkpoints`). If `voxtral` is present on an action, it must be a `dict` and pass `render_voxtral_directive` placeholder validation (`SAFE_VOICE_FIELDS`).
* `R-PB-05` (`ERROR`): Every non-null action `write:` is either `"write_audit_event"` or exists under `writes:` in `catalog/catalog.yaml`.




* **CEL, Numeric Cast & Enum Rules (`playbook.yaml` <-> `pack.yaml` <-> `ontology`):**
* `R-CEL-01` (`ERROR`): Compile every probe's `cel:` expression with `cel-python` and verify referenced identifiers exist in `pack.yaml` (`graph.literals` / `graph.booleans`), ontology fields, `checkpoints.<declared_key>`, or builder-derived flags (`case_exists`, triangle/FNOL flags, `subro_decision_has_notes`). Allow legacy `"string[]"` and `"object[]"` ontology fields without error.


* `R-CEL-02` (`ERROR`): Walk the CEL AST for numeric ordering (`<`, `<=`, `>`, `>=`) and arithmetic (`+`, `-`, `*`, `/`) and string equality (`==`, `!=`, `in`):
* Treat ontology types `"number"`, `"double"`, `"currency"`, and `"integer"` (plus `flatten_case`'s built-in coerced numeric keys) as numeric; flag `ERROR` if numeric ordering/arithmetic targets a field typed as `"string"`, `"enum"`, `"boolean"`, or `"date"`.


* **SQL `CAST` check (`sql:` reads only):** Require `CAST(... AS DOUBLE|BIGINT|INTEGER|REAL)` in the SQL file **only** when the field's intake read label (`spine_label` or `signals_label`) uses `sql:` in `catalog.yaml`. When the read uses `handler:` (e.g., `underwriting`, `claims`, `fnol`, `retirement_distributions`) or `fixture:` (`retirement_rollovers`), absence of `.sql` is **not** an error—instead verify any present fixture JSON values for that field are JSON numbers (`int`/`float`, not `str`). When `check_trino_types=True` and live Trino is configured, flag `ERROR` if a `sql:` query returns an uncast `DECIMAL`.


* **Enum literal check:** When ontology declares `"enum": [...]` on a field, flag `ERROR` if CEL compares that field against a string literal not in `enum`.






* **Bundle Parity, Optional Assets & Governance Tiering:**
* `R-BND-01` (`ERROR`): When `target_bundle` is supplied (or resolved via pack ownership in `baseline/bundle_registry.json`), every non-null `coworker:` in `playbook.yaml` and `exemplars.yaml` must match one of the bundle's **display `coworker` strings** in `bundle_registry.json` (extracted from `Internal target for coworker='<Display Name>'` in `agents/*.md` frontmatter / left-hand column of the `AGENTS.md` table, e.g., `"Subrogation Agent"`, `"Distribution Ops Agent"`, `"Senior Underwriter"`, `"FNOL Voice Agent"`—**not** the `.md` filename).


* `R-OPT-01` (`ERROR`, **strictly conditional on each file existing**): Each optional pack asset check runs **only when that file/directory exists on disk** inside `packs/<pack_id>/` (missing `exemplars.yaml`, missing `templates.yaml` as on `underwriting`, or missing `precedents/` is a **no-op skip**, never an error or warning):


* *If* `exemplars.yaml` (or the `exemplars:` path in `pack.yaml`) exists: load/score a smoke phrase via `pre_route_text` to verify YAML schema validity.


* *If* `templates.yaml` exists: parse template entries and verify YAML structure and `{placeholder}` formatting without calling claims-specific paths when the file is absent.


* *If* `precedents/` exists: verify every `<key>.md` stem is a declared `checkpoint_key` in `playbook.yaml` and scan the Markdown text for unredacted PII patterns (SSNs, emails, phone numbers, 17-char VINs).




* `R-GOV-01` (Classification): Set `governance_tier = "TIER_1_SELF_SERVICE"` if diffs vs. `baseline/packs/<pack_id>/` touch only `ontology/*.json`, `pack.yaml`, `playbook/playbook.yaml`, `catalog/catalog.yaml` (SQL/fixture wiring only), `catalog/sql/*.sql`, `exemplars.yaml`, `templates.yaml`, or `fixtures/**`. Set `"TIER_2_ENGINEERING_REQUIRED"` if diffs add/modify `handlers/*.py` (validate syntax/exports via `ast.parse` **only**—never `import` user-staged `.py` files!), reference an unregistered `handlers:` module, introduce a `coworker:` missing from `bundle_registry.json`, or create a brand-new `pack_id`.





##### 3.2 Read-Only Trino Client (`trino_readonly.py`)

* Connect via `trino-python-client` with `JWTAuthentication(knox_jwt)` using `trino_host`, `trino_catalog` (default `"iceberg-base"`), and optional `trino_jwt_audience`.


* **Hard Read-Only Allow-List:** Strip SQL comments/whitespace, reject `;`, and reject any statement whose first keyword is not `SELECT`, `WITH`, `SHOW`, or `DESCRIBE` (no `execute_dml` exists in `pack-authoring-mcp`).


* Support offline / `trino_stub_mode` cleanly when `trino_host` or `knox_jwt` is empty.



##### 3.3 PII-Safe Behavioral Simulator (`simulate_pack_diff`)

* Evaluate `baseline/packs/<pack_id>` vs. staged `/tmp/pack_authoring/<workspace_id>/packs/<pack_id>` side-by-side in memory through `entry-ops-core` (`build` -> `validate` -> `route`) across `source="fixtures"` (default), `inline_cases_json`, or read-only `source="trino"` (capped at 50 `entry_id`s; block live execution of unreviewed Tier-2 draft `handlers/*.py`).


* **Privacy Boundary (No Raw Rows):** Never return raw spine or signal dicts in tool output. Return only `{total_cases, unchanged_count, changed_count, transition_matrix, case_diffs}` where each `case_diff` contains `entry_id`, `changed`, `baseline_route`, and `draft_route` (`next_step`, `coworker`, `write`, `lane`, `active_lanes`, `disposition`, `checkpoint_key`, `reason_probe_ids`, `validation_errors`).



##### 3.4 Path-Confined Git PR Bridge (`git_bridge.py`)

* Before opening a PR, `create_pack_pull_request` **must** re-run `validate_pack_draft` in-process and refuse if `errors` is non-empty.


* **Strict Path Confinement:** Refuse any staged or deleted path outside `packs/<pack_id>/` (enforced via `Path.resolve()` relative containment; reject `..`, absolute paths, and symlinks).
* When `git_api_host`, `git_repo`, and `git_token` are configured, create the branch, commit changed files under `packs/<pack_id>/`, and open a GitHub/GitLab PR labeled `tier-1-policy` or `tier-2-engineering`; when unconfigured, return `{"ok": false, "reason": "git_not_configured", "hint": "Use export_pack_patch to download the unified diff."}`.



##### 3.5 FastMCP Tool Surface (`server.py`) & `user_config` Wiring

Expose these 10 tools using plain scalar defaults (`str = ""`, `bool = False`):

1. `list_packs_and_bundles(git_ref: str = "")` (`readOnlyHint=True`)
2. `inspect_pack(pack_id: str, workspace_id: str = "default", git_ref: str = "", include_files_csv: str = "")` (`readOnlyHint=True`)
3. `stage_pack_files(pack_id: str, files_json: str, delete_paths_csv: str = "", workspace_id: str = "default")` (`readOnlyHint=False`, `destructiveHint=False`)
4. `sync_ontology_in_workspace(pack_id: str, init_fixtures: bool = False, workspace_id: str = "default")` (`readOnlyHint=False`, `destructiveHint=False`)
5. `introspect_trino_schema(schema_name: str, table_name: str = "")` (`readOnlyHint=True`)
6. `preview_pack_read(pack_id: str, label: str, entry_id: str = "", params_json: str = "{}", workspace_id: str = "default")` (`readOnlyHint=True`, max 5 rows, PII-redacted)
7. `validate_pack_draft(pack_id: str, target_bundle: str = "", check_trino_types: bool = False, workspace_id: str = "default")` (`readOnlyHint=True`)
8. `simulate_pack_diff(pack_id: str, entry_ids_csv: str = "", inline_cases_json: str = "[]", source: str = "fixtures", workspace_id: str = "default")` (`readOnlyHint=True`)
9. `export_pack_patch(pack_id: str, workspace_id: str = "default")` (`readOnlyHint=True`; returns unified `.patch` diff + generated regression test case JSON)
10. `create_pack_pull_request(pack_id: str, branch_name: str, pr_title: str, pr_body: str, base_branch: str = "main", workspace_id: str = "default")` (`readOnlyHint=False`, `destructiveHint=True`)

Wire all 8 `user_config` keys (`trino_host`, `trino_catalog`, `trino_jwt_audience`, `knox_jwt`, `trino_stub_mode`, `git_api_host`, `git_repo`, `git_token`) with `"required": false` in `manifest.json`, pass `"${user_config.<key>}"` for all 8 in `agent_bundles/pack-studio-copilot/mcp.json`, and declare all 8 in `agent_bundles/pack-studio-copilot/config.json` (`knox_jwt` and `git_token` `"sensitive": true`; the rest `"sensitive": false`).

---

#### Workstream 4: `agent_bundles/pack-studio-copilot`, `build_awc_bundles.py` (5 Archives) & Guard Tests

1. **Bundle Configuration (`agent_bundles/pack-studio-copilot/`):**
* Single-agent bundle (no `agents/` directory).
* `config.json` (`specVersion: "1.2.0"`): Declare `egressRules` using `${user_config.trino_host}` (matching the operational bundles, **not** a hardcoded hostname), `${user_config.git_api_host}`, `pypi.org`, and `files.pythonhosted.org`; set `allow` on tools 1–9 above and **`ask`** on `pack-authoring-mcp__create_pack_pull_request`.


* `mcp.json`: Reference `./tools/pack-authoring-mcp` with all 8 `user_config` passthrough mappings.


* `guardrails.yaml`: Enable PII masking on user-visible ingress/egress transcripts and scope intent routing to domain pack inspection, policy/threshold tuning, ontology/SQL mapping, simulation, and patch/PR export.


* `AGENTS.md`: Enforce the **5-Step Conversational Compiler Loop**:
1. **Clarify Intent:** Accept plain-English policy, threshold, checkpoint, template, or schema requests.
2. **Ground on Current Pack:** Call `inspect_pack` (and `list_packs_and_bundles` / `introspect_trino_schema` when needed) and explain current behavior in business terms, hiding raw YAML/CEL unless requested.
3. **Silent Stage & Compile:** Apply edits via `stage_pack_files` / `sync_ontology_in_workspace` and run `validate_pack_draft`—self-correcting any schema, CEL, enum, SQL cast, or coworker error before speaking to the user.
4. **Before-vs-After Impact Receipt:** Run `simulate_pack_diff` and present a clear routing transition summary + `governance_tier` (`TIER_1_SELF_SERVICE` vs. `TIER_2_ENGINEERING_REQUIRED`) without exposing raw customer rows.
5. **Explicit Confirmation Gate:** Wait for user confirmation before calling `export_pack_patch` or the `Ask`-gated `create_pack_pull_request`.


* `skills/pack_authoring/SKILL.md`: Codify `pack.yaml`, ontology v1.1, `first_match` vs. `parallel_lanes`, 2-probe HITL checkpoint conventions, and Trino ANSI SQL rules.


* **Critical Guard Compliance (`test_skills_require_intake_and_do_not_name_specialists`):** This test scans **every** `SKILL.md` under `agent_bundles/` (including `fnol-voice-copilot`) and asserts two things: (a) the text `"intake_and_route"` appears in the skill, and (b) **zero** live operational specialist role names (`PD Claims Agent`, `BI Claims Agent`, `Litigation Agent`, `Subrogation Agent`, `Closeout Agent`, `Deny Agent`, `Human Review Agent`, `FNOL Agent`, `FNOL Voice Agent`, `Underwriting Review Agent`, `Underwriting Intake Specialist`, `Risk Engineering Specialist`, `Senior Underwriter`, `Rating Specialist`, `Distribution Ops Agent`, `RMD Ops Agent`, `Exception Queue Agent`, `Client Communications Agent`, `Compliance Ops Agent`, `ERISA Review Agent`, `Rollover Ops Agent`) appear anywhere in the file. Explicitly explain inside `skills/pack_authoring/SKILL.md` how operational bundles invoke `intake_and_route` against `pack.yaml`'s `intake.spine_label` and `intake.signals_label`, and use neutral placeholder coworker examples like `Example Review Specialist`!






2. **Update `tests/test_bundle_routing_guards.py`:**
* Exclude `pack-studio-copilot` from the operational subagent/orchestrator tuple (since it has no `agents/*.md` and does not run operational `intake_and_route`), while bumping the expected `SKILL.md` count across `agent_bundles/` from `6` to `7` so `skills/pack_authoring/SKILL.md` passes `test_skills_require_intake_and_do_not_name_specialists`.




3. **Update `scripts/build_awc_bundles.py` (5 Archives):**
* Build all **5** bundles (`claims-copilot`, `underwriting-copilot`, `finserv-copilot`, `fnol-voice-copilot`, `pack-studio-copilot`), with an optional `--bundle <name>` filter defaulting to all 5.
* For `pack-studio-copilot`, vendor `entry-ops-core` into `tools/pack-authoring-mcp/`, copy repo `packs/` into `tools/pack-authoring-mcp/baseline/packs/`, generate `tools/pack-authoring-mcp/baseline/bundle_registry.json` containing each operational bundle's packs and exact display `coworker` strings (`coworker='<Display Name>'` from `agents/*.md` frontmatter / left-hand column of `AGENTS.md` table), strip `.venv`/`__pycache__`/`*.pyc`/`.DS_Store`, and assert archive size `<= 64 MiB`.





---

#### Workstream 5: Verification & Acceptance Gate

Run and report exact pass/fail counts and archive sizes:

1. `pytest packages/entry-ops-core` — all existing tests + `test_generic_sql_shapes.py` (verifying `case_exists == False` survives `normalize_spine_payload` on empty spine rows and `checkpoints: true` invokes the resolved `_run_sql` callback) + `test_ontology_sync.py` (`pack.yaml` `ontology:` path resolution including `submissions.json`, VARCHAR-safe boolean SQL, legacy `"number"`/`"string[]"`/`"object[]"` loading, non-identifier rejection, non-destructive fixture patching, and `--check` drift detection).
2. `pytest mcp_tools/pack-authoring-mcp` — positive & negative unit tests for every rule (`R-MANIFEST-01..03`, `R-CAT-01..05` including `package: underwriting` / `package: finserv` passing and `package: fixtures` skipping `database:`, `R-SQL-01..02`, `R-PB-01..05`, `R-CEL-01..02`, `R-BND-01`, `R-OPT-01` skipping absent `templates.yaml` / `precedents/`, `R-GOV-01`); end-to-end workspace test staging a threshold edit on `underwriting` (`package: underwriting`, `ontology/submissions.json`, no `templates.yaml`, handler-backed reads, `"number"` types, `R-PB-03` warning -> `valid == True`, `TIER_1_SELF_SERVICE`), simulating route transitions via `simulate_pack_diff` with zero raw row leakage, and exporting a unified `.patch`; security tests verifying path traversal (`../`) rejection, DML/semicolon rejection in `trino_readonly.py`, and PR refusal on invalid drafts or paths outside `packs/<pack_id>/`.
3. `pytest mcp_tools/entry-ops-mcp tests/test_bundle_routing_guards.py tests/test_compile_precedents.py tests/test_trino_ddl.py` — confirm **zero regressions** across all existing suites.
4. `python scripts/build_awc_bundles.py` — confirm all **5** `.tar.gz` archives (`claims-copilot`, `underwriting-copilot`, `finserv-copilot`, `fnol-voice-copilot`, `pack-studio-copilot`) build cleanly under 64 MiB and pass the tar audit.