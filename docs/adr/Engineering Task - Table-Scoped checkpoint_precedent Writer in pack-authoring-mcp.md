Every blocker and mismatch from the audit is folded into the locked revision below:

* **Explicit ADR supersession:** Supersedes the blanket MCP write ban from the Hybrid Live Precedent Memory task solely for `pack-authoring-mcp` inside `pack-studio-copilot` (`ask`-gated and table-scoped), keeping `entry-ops-mcp` and all operational bundles read-only on `checkpoint_precedent`.
* **`trino` dependency + `trino_readonly.query_rows`:** Adds `trino>=0.328.0` to `mcp_tools/pack-authoring-mcp/pyproject.toml` and adds a `query_rows(sql)` helper to `trino_readonly.py` gated by `validate_readonly_sql`, reading `KNOX_JWT` first (with `TRINO_JWT` fallback) while preserving `introspect_trino_schema`'s offline fallback.
* **Top-level `sys.path` bootstrap in `scripts/compile_precedents.py`:** Adds `packages/entry-ops-core/src` before importing `entry_ops_core.precedent_compile` so `python3 -m pytest tests/` (which loads the script by file path) and direct CLI calls work without setting `PYTHONPATH`, while `entry-ops-mcp` stays lazy inside `--from-trino`.
* **Literal-aware DML scanner & refined PII/ID check:** Strips single-quoted SQL literals (handling `''` escapes and failing closed on unclosed quotes) before checking `;`, `--`, `/*`, `*/`, table prefix, and `WHERE`—allowing legitimate `--` in quoted `summary_text`—and uses digit-bearing ID matching plus playbook-label exemption in `has_pii_or_raw_ids` so uppercase words like `POLICY` and `SUBROGATION` are not misclassified as raw IDs.
* **Baseline dict loading, empty-taxonomy short circuit & `pack-authoring-mcp__` prompt names:** Loads `playbook.yaml` from `baseline/packs/<pack_id>` as a `dict`, short-circuits both `list_precedent_candidates` and `sync_precedent_candidates` before Trino when a pack declares no reason taxonomy, defines `_PACK_ID_RE` directly in `precedent_store.py`, and uses `pack-authoring-mcp__*` tool names in `AGENTS.md`.

```markdown
# Engineering Task (Locked, No-Migration): Table-Scoped `checkpoint_precedent` Writer in `pack-authoring-mcp`

## ADR Supersession Notice
This task **explicitly supersedes** the blanket statement in the *Hybrid Live Precedent Memory* task that no MCP tool may mutate `checkpoint_precedent`, replacing it with this split governance boundary:
- **Operational runtime (`entry-ops-mcp` and `claims` / `underwriting` / `finserv` / `fnol-voice` bundles):** Still strictly prohibited from writing `checkpoint_precedent`; no `writes:` catalog label or operational MCP tool may mutate `checkpoint_precedent`.
- **Authoring & governance (`pack-authoring-mcp` in `pack-studio-copilot` only):** Permitted to execute `ask`-gated, table-scoped `INSERT` / `UPDATE` statements strictly against `<catalog>.<schema>.checkpoint_precedent` via `sync_precedent_candidates` and `review_precedent`, authenticated with the caller's `KNOX_JWT` and authorized server-side by Apache Ranger.

## Goal
Bring the live `entry_checkpoint_response` → `checkpoint_precedent` review workflow inside `pack-studio-copilot` with a minimal footprint:
1. Extract the pure live-compile helpers (stdlib only) from `scripts/compile_precedents.py` into `packages/entry-ops-core/src/entry_ops_core/precedent_compile.py`, fixing the per-cluster `OTHER` bug and bootstrapping `entry-ops-core` on `sys.path` at the top of `scripts/compile_precedents.py`.
2. Add `"trino>=0.328.0"` to `mcp_tools/pack-authoring-mcp/pyproject.toml`, add a `validate_readonly_sql`-gated `query_rows(sql)` helper to `trino_readonly.py` (keeping `trino_readonly.py` DML-free), and implement a table-scoped `precedent_store.py`.
3. Expose 3 FastMCP tools in `pack-authoring-mcp` (`list_precedent_candidates` on `allow`; `sync_precedent_candidates` and `review_precedent` on `ask`) and wire them into `agent_bundles/pack-studio-copilot/`.

## Explicitly Excluded (Do Not Add)
- **No migration / legacy compatibility branches:** Assume `entry_checkpoint_response.reason_code` and `checkpoint_precedent` exist in Trino. Do not add `TABLE_NOT_FOUND` fallbacks, migration hints, or bundled-file fallbacks.
- **No legacy JSONL→Markdown extraction:** Leave `load_jsonl`, `compile_records`, `_bullets`, `_markdown`, and `_manifest` in `scripts/compile_precedents.py`.
- **No extra metadata or doc edits:** Omit per-status upsert counters, `cache_note`, and `graduation_note`, and do not edit `docs/compile-precedents.md`.

## Hard Invariants & Security Boundaries
- **Keep `trino_readonly.py` DML-free:** `trino_readonly.py` executes `SELECT` / `WITH` / `SHOW` / `DESCRIBE` only via `validate_readonly_sql`. All DML lives in `precedent_store.py`.
- **Quote-aware single-table DML confinement:** `precedent_store.py` validates every statement after stripping single-quoted literals (failing closed on unclosed quotes), rejecting `;`, `--`, `/*`, `*/`, `UPDATE` without `WHERE`, any verb other than `INSERT INTO` or `UPDATE`, and any target table other than `"<catalog>"."<schema>".checkpoint_precedent`. No tool accepts raw SQL.
- **One-way package dependencies:** `entry_ops_core.precedent_compile` uses Python stdlib only. `pack-authoring-mcp` depends on `entry-ops-core` and `trino`, and must not import `entry_ops_mcp`.
- **Zero operational-bundle impact:** Do not modify `agent_bundles/{claims,underwriting,finserv,fnol-voice}-copilot/`, `packs/*/playbook/playbook.yaml`, `packs/*/catalog/`, `ddl/`, or `mcp_tools/entry-ops-mcp/`.
- **Authoritative `reviewed_by` & privacy:** `review_precedent` takes no `reviewed_by` parameter; it extracts `sub` from `KNOX_JWT` (with `TRINO_JWT` fallback). `list_precedent_candidates` omits raw `response_notes`, `entry_id`, and `responded_by`. `review_precedent` rejects `summary_text` containing PII or digit-bearing raw IDs unless it matches an exempt playbook label.
- **Fail closed:** When `TRINO_STUB_MODE` is on (`1`/`true`/`yes`) or `TRINO_HOST` / JWT is missing (after the empty-taxonomy short circuit), tools return `{"ok": False, "error": ...}` with no fabricated rows or fake writes.
- **FastMCP & branch hygiene:** Plain scalar defaults only (`str = ""`, `int = 3`; no `str | None`). Keep `requires-python = ">=3.10,<3.14"` and `"required": false` on `user_config` keys. Do not touch unrelated dirty files on the branch.

---

## Step 0 — Read-Only Inspection Before Coding
1. `scripts/compile_precedents.py` and `tests/test_compile_precedents.py` — verify how `test_compile_precedents.py` loads the script by file path and confirm the lines to extract.
2. `mcp_tools/pack-authoring-mcp/` — inspect `pyproject.toml` (and check whether `uv.lock` exists), `src/pack_authoring_mcp/trino_readonly.py` (`validate_readonly_sql`, env vars, `introspect_trino_schema` offline behavior), `src/pack_authoring_mcp/workspace.py` (baseline pack path resolution and `_safe_id`), `src/pack_authoring_mcp/server.py`, and `manifest.json`.
3. `agent_bundles/pack-studio-copilot/{config.json,AGENTS.md,skills/pack_authoring/SKILL.md}` — confirm `pack-authoring-mcp__` tool naming and permissions.
4. Record fresh **before** pytest counts across `packages/entry-ops-core`, `mcp_tools/entry-ops-mcp`, `mcp_tools/pack-authoring-mcp`, and `tests/`.

---

## Workstream 1: Extract Live-Compile Helpers (`packages/entry-ops-core` & `scripts/compile_precedents.py`)
1. **Create `packages/entry-ops-core/src/entry_ops_core/precedent_compile.py`** (stdlib only):
   - Move: `GRADUATION_MIN = 5`, `role_bucket`, `scrub_text`, `cluster_key`, `precedent_id`, `_stamp`, `_latest_by_entry`, `pair_checkpoint_rows`, `compile_trino_candidates`, and `write_candidates` (keeping `scrub_text` regexes unchanged so clustering behavior stays identical).
   - **Fix the per-cluster `OTHER` bug in `compile_trino_candidates`:** track `"has_other": False` on each prose cluster `bucket`, set `bucket["has_other"] = True` when `str(row.get("reason_code") or "").strip().upper() == "OTHER"`, and emit `"reason_code": "OTHER" if bucket["has_other"] else ""` instead of checking `records` across the entire `(key, decision)` group.
   - Keep `write_candidates` using injected `execute_dml`, `sql_quote`, and `qualify` callbacks, `CURRENT_TIMESTAMP` (no `()`), no semicolons, and existing status rules (`CANDIDATE` insert/refresh, `APPROVED` counts/dates/`source_checkpoint_ids` only, `REJECTED`/`GRADUATED` skipped).
   - Add `has_pii_or_raw_ids(text: str, exempt_labels: Collection[str] = ()) -> bool`:
     - Normalize whitespace (`norm = re.sub(r"\s+", " ", text or "").strip()`). If `not norm` or `norm in {re.sub(r"\s+", " ", s).strip() for s in exempt_labels}`, return `False`.
     - Return `True` if `norm` matches any of `_EMAIL`, `_PHONE`, `_SSN`, `_VIN`, `_CLAIM_NUM`, `_TITLE_NAME`, `_ROLE_NAME`, or a **digit-bearing** raw-ID regex `_RAW_POLICY_OR_CLAIM_ID = re.compile(r"\b(?:POL|CLM|FNOL|SUB)-?[A-Z0-9-]*\d[A-Z0-9-]*\b")` (so uppercase English words like `POLICY`, `SUBROGATION`, `SUBMIT`, or `CLAIMANT` return `False`, while `POL-10001`, `CLM401`, `SUB-99`, `claim 401`, VINs, emails, phones, SSNs, and names return `True`, and `[id]` / `[name]` tokens return `False`).
2. **Bootstrap `sys.path` at top level in `scripts/compile_precedents.py`:**
   - Immediately after stdlib imports—**before** `from entry_ops_core.precedent_compile import ...`—insert `<repo_root>/packages/entry-ops-core/src` onto `sys.path` if missing (`Path(__file__).resolve().parents[1] / "packages" / "entry-ops-core" / "src"`).
   - Keep `<repo_root>/mcp_tools/entry-ops-mcp/src` inside `_bootstrap_trino()` (lazy for `--from-trino` only).
   - Re-export the moved symbols in `scripts/compile_precedents.py` and keep `load_jsonl`, `compile_records`, `_bullets`, `_markdown`, `_manifest`, and CLI flags unchanged.

---

## Workstream 2: `trino` Dependency, `trino_readonly.query_rows` & `precedent_store.py` (`mcp_tools/pack-authoring-mcp`)
1. **`mcp_tools/pack-authoring-mcp/pyproject.toml`:**
   - Add `"trino>=0.328.0"` to `dependencies` (keep `requires-python = ">=3.10,<3.14"`). If `mcp_tools/pack-authoring-mcp/uv.lock` exists on disk, refresh it with `uv lock`.
2. **`mcp_tools/pack-authoring-mcp/src/pack_authoring_mcp/trino_readonly.py`:**
   - Keep `introspect_trino_schema`'s existing offline fallback untouched when Trino is unconfigured or in stub mode.
   - Add `query_rows(sql: str) -> list[dict[str, Any]]`:
     - Call `validate_readonly_sql(sql)` first (preserving the strict `SELECT` / `WITH` / `SHOW` / `DESCRIBE` allow-list and `;` rejection).
     - Fail closed (`RuntimeError`) if `TRINO_STUB_MODE` is in `{"1", "true", "yes"}` or if `TRINO_HOST` or `(os.getenv("KNOX_JWT") or os.getenv("TRINO_JWT") or "").strip()` is empty.
     - Execute via `trino.dbapi.connect(...)` (using `KNOX_JWT` with `TRINO_JWT` fallback, `TRINO_CATALOG` default `"iceberg-base"`, `TRINO_PORT` default `443`, `TRINO_HTTP_SCHEME` default `"https"`, and optional `TRINO_JWT_AUDIENCE`), and return `[dict(zip(cols, row)) for row in rows]`.
3. **Create `mcp_tools/pack-authoring-mcp/src/pack_authoring_mcp/precedent_store.py`:**
   - **Pack & baseline resolution:**
     - Validate `pack_id` against `_PACK_ID_RE = re.compile(r"^[a-z][a-z0-9_]{1,48}$")` and resolve `pack_dir` from `pack-authoring-mcp`'s baseline packs directory (via `workspace.py`'s baseline path helper + `_safe_id`, falling back to repo `packs/` in local dev the same way `workspace.py` does).
     - Load `catalog_dict = yaml.safe_load((pack_dir / "catalog" / "catalog.yaml").read_text(encoding="utf-8")) or {}`; fail closed if `catalog_dict.get("package") == "fixtures"` or `database` is missing.
     - Validate `schema` (`^[A-Za-z_][A-Za-z0-9_]*$`) and `catalog` (`TRINO_CATALOG`, default `"iceberg-base"`, `^[A-Za-z_][A-Za-z0-9_-]*$`).
     - Load `playbook_dict = yaml.safe_load((pack_dir / "playbook" / "playbook.yaml").read_text(encoding="utf-8")) or {}` and pass **`playbook_dict` (never the `pack_id` string)** into `get_allowed_reason_codes(playbook_dict)` and `get_checkpoint_override_parents(playbook_dict)`.
     - Build `qualify(schema) = f'"{catalog}"."{schema}"'`, `expected_table = f"{qualify(schema)}.checkpoint_precedent"`, and local `sql_quote(value)` (`NULL` for `None`, integer for `int` rejecting `bool`, single-quote-escaped string `'...'` with `'` → `''`).
   - **Quote-aware single-table DML guard (`_strip_quoted_literals` + `_execute_precedent_dml`):**
     - `_strip_quoted_literals(sql: str) -> str`: scan `sql` character-by-character, replacing every `'...'` literal (handling `''` escaped quotes inside literals) with `'?'`; raise `ValueError("unclosed SQL string literal")` if a quote remains open at EOF.
     - Validate against `skeleton = _strip_quoted_literals(sql).strip()`:
       - Reject if `";"`, `"--"`, `"/*"`, or `"*/"` appears in `skeleton` (allowing `--` or `;` safely inside quoted `summary_text` while blocking comments and multi-statements outside literals).
       - Require `skeleton.startswith(f"INSERT INTO {expected_table} ")` or (`skeleton.startswith(f"UPDATE {expected_table} SET ")` and `" WHERE "` in `skeleton`); otherwise raise `ValueError`.
     - Fail closed (`RuntimeError`) if `TRINO_STUB_MODE` is on or `TRINO_HOST` / `(KNOX_JWT or TRINO_JWT)` is missing, then execute via `trino.dbapi.connect(..., auth=JWTAuthentication(jwt))` and return `"ok"`. Support injectable `query_fn` and `execute_dml_fn` for unit tests.
   - **JWT `sub` extractor (`_caller_jwt_sub`):**
     - Read `(os.getenv("KNOX_JWT") or os.getenv("TRINO_JWT") or "").strip()`, base64url-decode payload segment, require non-empty string `sub` (`<= 256` chars); raise `RuntimeError` otherwise.
   - **Input checks & empty-taxonomy short circuit:**
     - Require `min_citations >= 1` (default `3`).
     - If `checkpoint_key` is non-empty, require it matches `^[A-Za-z0-9_.-]{1,64}$` and is in `set(labels) | set(parents.values())`.
     - **Shared empty-taxonomy short circuit (before opening Trino):** If `not labels and not parents`:
       - `list_precedent_candidates` returns `{"ok": True, "pack_id": pack_id, "schema": schema, "candidates": [], "existing_precedents": []}`.
       - `sync_precedent_candidates` returns `{"ok": True, "pack_id": pack_id, "schema": schema, "statements_executed": 0, "candidates": []}`.
   - **Three service functions (catching `ValueError` / `RuntimeError` / Trino exceptions and returning `{"ok": False, "error": str(exc)}` cleanly):**
     - `list_precedent_candidates(pack_id, checkpoint_key="", min_citations=3)`:
       - Read `entry_checkpoint_response` (target parent keys + paired child keys) and `checkpoint_precedent` (`WHERE pack_id = ...` + optional `checkpoint_key`) via `trino_readonly.query_rows`.
       - Run `compile_trino_candidates(pack_id, rows, min_citations=min_citations, labels=labels, parents=parents)`.
       - Attach `current_status`, `current_summary_text`, and `"graduation_ready": item["citation_count"] >= GRADUATION_MIN` onto each candidate.
       - Return `{"ok": True, "pack_id": pack_id, "schema": schema, "candidates": candidates, "existing_precedents": existing}` (never returning raw `response_notes`, `entry_id`, or `responded_by`).
     - `sync_precedent_candidates(pack_id, checkpoint_key="", min_citations=3)`:
       - Require `_caller_jwt_sub()` when taxonomy is non-empty, read both tables via `trino_readonly.query_rows`, compute `candidates`, and run `write_candidates(..., execute_dml=..., sql_quote=sql_quote, qualify=qualify)`.
       - Return `{"ok": True, "pack_id": pack_id, "schema": schema, "statements_executed": len(stmts), "candidates": candidates}`.
     - `review_precedent(pack_id, precedent_id, decision, summary_text="")`:
       - Validate `precedent_id` (`^[a-f0-9]{16}$`), `decision_upper in {"APPROVED", "REJECTED", "GRADUATED"}`, and `reviewer = _caller_jwt_sub()`.
       - Query existing row (`WHERE pack_id = ... AND precedent_id = ... LIMIT 1`) via `trino_readonly.query_rows`; fail closed if missing.
       - Collect `exempt_labels` = all declared playbook enum label strings for `row["checkpoint_key"]` (plus `row["summary_text"]` when `summary_text.strip() == ""`).
       - If `summary_text.strip()` is non-empty: reject NUL/control characters (`\x00`), check `has_pii_or_raw_ids(summary_text, exempt_labels=exempt_labels)` → if `True`, return `{"ok": False, "error": "summary_text contains PII or raw identifiers; redact before approving", "scrubbed_preview": scrub_text(summary_text)}`.
       - If `summary_text.strip()` is blank: keep `row["summary_text"]` (fail closed if `decision_upper == "APPROVED"` and `row["summary_text"]` is blank).
       - Execute single-statement `UPDATE` via `_execute_precedent_dml` (`APPROVED` updates `status`, `summary_text`, `reviewed_by`, `reviewed_at = CURRENT_TIMESTAMP`, `updated_at = CURRENT_TIMESTAMP`; `REJECTED`/`GRADUATED` updates `status`, `reviewed_by`, `reviewed_at = CURRENT_TIMESTAMP`, `updated_at = CURRENT_TIMESTAMP` preserving `summary_text`).
       - Return `{"ok": True, "pack_id": pack_id, "schema": schema, "precedent_id": precedent_id, "previous_status": row["status"], "new_status": decision_upper, "summary_text": final_summary, "reviewed_by": reviewer}`.

---

## Workstream 3: FastMCP Surface, Config & Prompt (`pack-authoring-mcp` & `pack-studio-copilot`)
1. **`mcp_tools/pack-authoring-mcp/src/pack_authoring_mcp/server.py` & `manifest.json`:**
   - Register with plain scalar defaults (`str = ""`, `int = 3`) and append to `manifest.json` `"tools"`:
     - `list_precedent_candidates(pack_id: str, checkpoint_key: str = "", min_citations: int = 3) -> dict` (`readOnlyHint=True, destructiveHint=False`)
     - `sync_precedent_candidates(pack_id: str, checkpoint_key: str = "", min_citations: int = 3) -> dict` (`readOnlyHint=False, destructiveHint=True`)
     - `review_precedent(pack_id: str, precedent_id: str, decision: str, summary_text: str = "") -> dict` (`readOnlyHint=False, destructiveHint=True`)
2. **`agent_bundles/pack-studio-copilot/config.json`:**
   - Append the 3 tool names to `mcpServers[0].tools` and append permissions:
     - `{"action": "allow", "tool": "pack-authoring-mcp__list_precedent_candidates"}`
     - `{"action": "ask",   "tool": "pack-authoring-mcp__sync_precedent_candidates"}`
     - `{"action": "ask",   "tool": "pack-authoring-mcp__review_precedent"}`
3. **`agent_bundles/pack-studio-copilot/AGENTS.md`** (and `skills/pack_authoring/SKILL.md` only if it lists tools; include zero specialist role names):
   - Add a concise **"Precedent Review Loop"** using exact prefixed names (`pack-authoring-mcp__list_precedent_candidates`, `pack-authoring-mcp__sync_precedent_candidates`, `pack-authoring-mcp__review_precedent`):
     1. Call `pack-authoring-mcp__list_precedent_candidates` first to preview scrubbed clusters, `precedent_id`s, statuses, and `graduation_ready` flags (`>= 5` citations).
     2. Call `pack-authoring-mcp__sync_precedent_candidates` (`ask` card) only when asked to save or refresh `CANDIDATE` rows.
     3. Call `pack-authoring-mcp__review_precedent` (`ask` card) only with an exact `precedent_id` from preview/sync and an explicit user choice (`APPROVED`, `REJECTED`, or `GRADUATED`); never invent IDs, auto-approve, or include PII/raw IDs in `summary_text`.
     4. Use `GRADUATED` only after the matching CEL rule PR has landed via `pack-authoring-mcp__stage_pack_files` → `pack-authoring-mcp__validate_pack_draft` → `pack-authoring-mcp__simulate_pack_diff` → `pack-authoring-mcp__create_pack_pull_request`. Note the 60-second operational cache TTL (no bundle rebuild) and Ranger Policy Lead write RBAC.

---

## Workstream 4: Tests, 5-Bundle Rebuild & Unpacked `tools/list` Check
1. **`packages/entry-ops-core/tests/test_precedent_compile.py`:**
   - Tests `scrub_text`, `cluster_key`, `role_bucket`, `precedent_id`, `pair_checkpoint_rows`, `write_candidates`, and **per-cluster `OTHER` isolation** (an `OTHER` cluster and a blank-code cluster under the same `(key, decision)` get `"OTHER"` and `""` respectively).
   - Tests `has_pii_or_raw_ids`: confirms `"POLICY PRECEDENT — SUBROGATION THRESHOLD"` and `[id]` return `False` (plus exempt playbook labels return `False`), while `"POL-10001"`, `"CLM401"`, `"claim #401"`, `"1HGCM82633A004352"`, `"jane@example.com"`, `"555-123-4567"`, `"123-45-6789"`, `"Mr. John Smith"`, and `"insured Jane Doe"` return `True`.
   - Asserts zero `trino`, `entry_ops_mcp`, or `pack_authoring_mcp` imports in `entry_ops_core.precedent_compile`.
2. **Root `tests/test_compile_precedents.py` + CLI invocation check:**
   - Run `python3 -m pytest tests/` **without** setting `PYTHONPATH` to verify `scripts/compile_precedents.py`'s top-level `sys.path` bootstrap works when loaded by file path, and verify `python3 scripts/compile_precedents.py --help` succeeds from repo root.
3. **`mcp_tools/pack-authoring-mcp/tests/test_precedent_store.py`:**
   - `trino_readonly.query_rows` enforces `validate_readonly_sql` (rejects `INSERT`/`UPDATE`/`DELETE`/`;`) and fails closed on stub mode or missing `TRINO_HOST` / `KNOX_JWT`.
   - `_execute_precedent_dml` **allows** quoted `--` and `;` inside `summary_text` (e.g. `'Waive -- carrier in receivership; verify notice'`) while **rejecting** unclosed quotes, unquoted `--` / `/*` / `;`, `DELETE` / `DROP` / `ALTER` / `MERGE`, `UPDATE` without `WHERE`, `" WHERE "` spoofed only inside a quoted string literal, and any table other than `checkpoint_precedent`.
   - Confirms `KNOX_JWT` alone satisfies both `query_rows` and `precedent_store` writes (`_caller_jwt_sub`).
   - Confirms `underwriting` (empty reason taxonomy) short-circuits both `list_precedent_candidates` and `sync_precedent_candidates` (`statements_executed == 0`) without opening Trino, and fixture packs (`retirement_rollovers`) fail closed.
   - Confirms baseline `playbook.yaml` dict loading (does not call `resolve_pack(pack_id)`), privacy exclusion (`response_notes`, `entry_id`, `responded_by` absent), uppercase `"POLICY / SUBROGATION"` allowed in `review_precedent`, PII/digit-bearing IDs rejected in `review_precedent`, and all 13 tools registered with plain scalar schemas + matching `config.json` `allow`/`ask` rules.
4. **Run all 4 suites and report exact before/after counts:**
   ```bash
   cd packages/entry-ops-core && PYTHONPATH=src python3 -m pytest
   cd mcp_tools/entry-ops-mcp && PYTHONPATH=src:../../packages/entry-ops-core/src python3 -m pytest
   cd mcp_tools/pack-authoring-mcp && PYTHONPATH=src:../../packages/entry-ops-core/src python3 -m pytest
   python3 -m pytest tests/
   ```
5. **Rebuild all 5 bundles** (`--bundle` for `claims-copilot`, `underwriting-copilot`, `finserv-copilot`, `fnol-voice-copilot`, `pack-studio-copilot`), confirm tar audit passes (`<= 64 MiB`), and run the unpacked `tools/list` check outside the repo confirming `trino` installs and all 13 tools list cleanly:
   ```bash
   rm -rf /tmp/check_ps && mkdir -p /tmp/check_ps
   tar -xzf agent_bundles/pack-studio-copilot.tar.gz -C /tmp/check_ps
   printf '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2024-11-05","capabilities":{},"clientInfo":{"name":"t","version":"1"}}}\n{"jsonrpc":"2.0","method":"notifications/initialized"}\n{"jsonrpc":"2.0","id":2,"method":"tools/list","params":{}}\n' \
     | TRINO_STUB_MODE=1 uv run --directory /tmp/check_ps/tools/pack-authoring-mcp python -m pack_authoring_mcp.server
   ```

```