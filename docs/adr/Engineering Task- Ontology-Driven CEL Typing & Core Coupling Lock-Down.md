All four remaining items are locked in below: explicit case sources for all six existing packs in the route-equality gate, conditional comparison of `blocking_route` / `active_lanes`, `pack-authoring-mcp` `validate.py` called out explicitly as an out-of-scope residual, and invalid JSON returning `{}` in the tolerant ontology reader. This brief is ready to implement as written.

---

### Engineering Task (Final / Ready to Implement): Additive Ontology-Driven Numeric/Boolean CEL Typing & Core Freeze (`cel_rules.py`)

#### Scope & Goal

Eliminate the need to edit `packages/entry-ops-core/src/entry_ops_core/graph/cel_rules.py` when adding **new numeric or boolean fields** to domain packs, and lock down the legacy key sets and case builders in CI—**without** changing routing behavior on any of the 6 existing packs (`claims`, `fnol`, `fnol_voice`, `underwriting`, `retirement_distributions`, `retirement_rollovers`).

**Explicit scope boundary:** This pass covers **numeric and boolean CEL typing only**. `_STR_KEYS` and `_LIST_KEYS` remain unchanged in `cel_rules.py` and are frozen against new additions in CI; migrating string/list defaults to ontology (so missing strings default to `""` without handlers setting e.g. `loss_cause_code: ""`) is a separate follow-up pass.

#### Explicitly Out of Scope (Do Not Change)

* **Do not** alter legacy coercion behavior for existing `_NUM_KEYS`, `_BOOL_KEYS`, `_STR_KEYS`, or `_LIST_KEYS` entries (including missing/`None`/`""` → `False` / `0.0` and `bool` → `0.0` inside the `_NUM_KEYS` loop).
* **Do not** rewrite or migrate `build_claim_case` or `build_fnol_case`.
* **Do not** modify any file under `packs/` (including `ontology/*.json`, `playbook/playbook.yaml`, `catalog/`, `handlers/`, `fixtures/`). Keep `sql_generation.enabled: false` (Mode 2) across all 6 existing packs.
* **Do not** call `load_pack(pack_id)` inside `eval_cel` or `flatten_case`.
* **Do not** add module-level `trino` or `entry_ops_mcp` imports to `packages/entry-ops-core`.
* **Do not** modify prompts or `config.json` in any bundle under `agent_bundles/`.
* **Do not** weaken `pack-authoring-mcp`'s `R-CEL-02` SQL `CAST(... AS DOUBLE|BIGINT|INTEGER|REAL)` check for `sql:` reads.
* **Do not** wire `field_types` into `mcp_tools/pack-authoring-mcp/src/pack_authoring_mcp/validate.py` in this pass (**known residual**: production intake via `route_entry` and checkpoint re-routing via `intake_and_route` are covered; Studio unhit-probe warnings for a new generic pack continue using legacy typing until a follow-up updates `validate.py`).



#### Workstream 1: Tolerant Runtime Ontology Field-Type Reader

Inspect `packages/entry-ops-core/src/entry_ops_core/ontology_sync.py`, `pack.py`, `graph/route_claim.py`, and `graph/cel_rules.py` before editing.

1. **Reuse `ontology_sync.ontology_path` only — do NOT call `ontology_sync.load_ontology`:**
* `load_ontology` raises on missing files, non-object fields, and unknown types; do not use it on the runtime routing path.
* Keep `ontology_sync.ontology_path` so non-default paths declared in `pack.yaml` resolve properly (e.g., `underwriting` → `ontology/submissions.json`, `fnol_voice` → `ontology/fnol.json`).


2. **Add a tolerant helper `load_cel_field_types(pack_root: Path, pack) -> dict[str, str]`** (co-located with `ontology_path` in `ontology_sync.py`, or in `graph/cel_rules.py` importing only `ontology_path`):
* Treat a missing ontology file, invalid JSON (`json.JSONDecodeError` / `OSError`), a non-`dict` root, or a missing/non-`dict` `doc.get("fields")` identically by falling back to `{}` for ontology-sourced fields without raising.
* For each `(name, spec)` in `fields.items()`: skip non-`dict` entries; read `spec.get("type")` (lower-cased string) and map **only**:
* `{"number", "double", "currency", "integer"}` → `"numeric"` (matching `R-CEL-02`)
* `{"boolean"}` → `"boolean"`
* Ignore `"string"`, `"enum"`, `"date"`, `"string[]"`, `"object[]"`, and any unknown/missing type (do not raise; do not add to the map).


* For each field name in `pack.graph.get("booleans")` (when `pack` exposes it and the name is not already classified in `fields`), map it to `"boolean"`.
* Return `{}` gracefully if neither the ontology file nor `graph.booleans` yields entries.





#### Workstream 2: Split Legacy Loops vs. Additive Ontology-Only Coercion (`cel_rules.py`)

1. **Update `flatten_case` and `eval_cel` in `packages/entry-ops-core/src/entry_ops_core/graph/cel_rules.py`:**
* Add optional parameter `field_types: Mapping[str, str] | None = None` (default `None` preserves full backwards compatibility for direct callers).
* Keep `_NUM_KEYS`, `_BOOL_KEYS`, `_STR_KEYS`, and `_LIST_KEYS` untouched (and `frozenset` if not already immutable).
* **Step A — Frozen legacy inline loops (exact existing behavior, unchanged):**
* `_NUM_KEYS` keeps its exact current inline logic: `isinstance(raw, bool) or raw in (None, "")` → `0.0`, otherwise existing numeric conversion. (`test_flatten_defaults_pending_court_orders` and Underwriting `U0` `has_underwriter == false` stay byte-for-byte identical.)
* `_BOOL_KEYS` keeps its exact current inline logic: `value in (None, "")` → `False`, and when `not isinstance(value, bool)`, `str(value).strip().lower() in {"true", "1", "yes"}`.
* `_STR_KEYS` and `_LIST_KEYS` keep their exact current inline logic.


* **Step B — Additive ontology-only loops (keys NOT in frozen legacy sets):**
* Compute:
* `extra_num_keys = {k for k, t in (field_types or {}).items() if t == "numeric"} - _NUM_KEYS`
* `extra_bool_keys = {k for k, t in (field_types or {}).items() if t == "boolean"} - _BOOL_KEYS`


* **Never overwrite nested `checkpoints.<key>`** or synthesize missing keys.
* **For `k in extra_num_keys`:**
* If `k not in out` or `out[k] is None` or `out[k] == ""`: **leave untouched** (do not turn missing into `0.0`).
* If `isinstance(out[k], bool)`: **leave untouched** (never coerce `bool` to `0.0` or `1.0`).
* If `isinstance(out[k], (int, float))`: keep numeric (`float(out[k])` or leave as-is for CEL numeric comparisons).
* If `isinstance(out[k], str)`: try `float(out[k].strip())`; on `ValueError`, **leave untouched** so malformed strings fail visibly in CEL instead of silently becoming `0.0`.


* **For `k in extra_bool_keys` (tri-state safe):**
* If `k not in out` or `out[k] is None` or `out[k] == ""`: **leave untouched** (preserves absent/`None` for optional flags like FNOL `vehicle_listed_on_policy` and future optional underwriting flags).
* If `isinstance(out[k], bool)`: leave as-is.
* If `isinstance(out[k], str)`: `s = out[k].strip().lower()`; map `{"true", "1", "yes"}` → `True`, `{"false", "0", "no"}` → `False`, else **leave untouched**.
* If `isinstance(out[k], int)` (and not `bool`): map `1` → `True`, `0` → `False`, else **leave untouched**.






2. **Thread `field_types` through `route_entry` / `route_claim` (including existing packs):**
* **Locked decision for existing packs:** `route_entry` loads `field_types = load_cel_field_types(pack_root, pack)` once from the pack root already in scope and passes it through `route_claim` → `eval_cel` for every probe evaluation (`first_match` and `parallel_lanes`, including `exception_probes` and `blocking_priorities`).
* Because ontology-only keys are strictly additive and leave `None`/missing/`""` untouched, existing packs keep current defaults on frozen keys and safely coerce only present non-legacy values (proven by the route-equality gate in Workstream 4).
* Confirm `simulate_pack_diff` (which loads the staged pack and calls `route_claim`) passes the staged pack's `field_types` without touching any global pack lookup.
* Leave `mcp_tools/pack-authoring-mcp/src/pack_authoring_mcp/validate.py` calling `route_claim` without `field_types` in this pass (tracked as a known residual for Studio unhit-probe warnings on new generic packs).





#### Workstream 3: Extend Existing CI Zero-Touch Guards

Extend `packages/entry-ops-core/tests/test_zero_touch_pack.py` (do **not** create a duplicate guard file; keep all existing checks there and in `mcp_tools/entry-ops-mcp/tests/test_zero_touch_intake.py` intact):

1. **Subset freeze on all four legacy key sets in `cel_rules.py`:**
* Inspect actual contents of `_NUM_KEYS`, `_BOOL_KEYS`, `_STR_KEYS`, and `_LIST_KEYS` on disk and pin them as `FROZEN_NUM_KEYS`, `FROZEN_BOOL_KEYS`, `FROZEN_STR_KEYS`, and `FROZEN_LIST_KEYS`.
* Assert each current set is a subset (`<=`) of its frozen constant (removing migrated legacy keys is allowed; **adding** any key fails CI with: `"New numeric/boolean pack fields must be typed in packs/<id>/ontology/*.json (or graph.booleans), not added to cel_rules.py."` — and for string/list keys: `"_STR_KEYS/_LIST_KEYS are frozen; emit defaults in pack SQL or handlers."`).


2. **No new pack-specific builders in `case_json.py`:**
* Parse `packages/entry-ops-core/src/entry_ops_core/graph/case_json.py` with `ast.parse` and assert the set of `build_*_case` function definitions is a subset of `{"build_claim_case", "build_fnol_case", "build_pack_case"}`.



#### Workstream 4: Unit Tests, Route-Equality Proof & Verification Gate

1. **New unit tests (`packages/entry-ops-core/tests/test_cel_ontology_typing.py`):**
* **Legacy defaults preserved:** `flatten_case` with `field_types=None` still turns missing `_BOOL_KEYS` (e.g., `has_participant_self_certified`) into `False`, missing `_NUM_KEYS` into `0.0`, and `bool` in `_NUM_KEYS` into `0.0`.
* **New pack zero-touch typing:** Synthetic `tmp_path/packs/demo_widget/` (`graph.builder: generic`, non-default `ontology: ontology/widgets.json`) declaring `widget_risk_score` (`"currency"`) and `widget_flag` (`"boolean"`), neither in `_NUM_KEYS`/`_BOOL_KEYS`. Assert `"125.50"` coerces for `widget_risk_score > 100.0` and `"true"`/`"false"` coerce for `widget_flag == true` / `== false` with zero edits to `cel_rules.py`.
* **Additive safety checks:** For ontology-only keys (`widget_risk_score`, `widget_flag`):
* `None`, absent key, and `""` stay untouched (never coerced to `False` or `0.0`).
* `True`/`False` passed to `widget_risk_score` is **not** coerced to `0.0` or `1.0`.
* Non-numeric string `"N/A"` passed to `widget_risk_score` stays `"N/A"` (not silently turned into `0.0`); unrecognized string `"maybe"` passed to `widget_flag` stays `"maybe"`.


* **Tolerant reader:** Missing ontology file, **invalid JSON** (malformed syntax), non-`dict` JSON root, legacy JSON without `fields`, `"number"`, `"string[]"`, `"object[]"`, and unknown field types all return gracefully without raising.
* **Existing-pack route-equality gate (exact case sources — all 4 required):**
Assert routing with `field_types=None` vs. `field_types=load_cel_field_types(pack_root, pack)` matches on `next_step`, `coworker`, `write`, and `checks`, and matches on `blocking_route` and `active_lanes` **when present** (`parallel_lanes` only; `first_match` omits them):
1. **Generic packs (`underwriting`, `retirement_distributions`, `retirement_rollovers`):** Load every available case pair under `packs/<id>/fixtures/<spine_label>/` and `packs/<id>/fixtures/<signals_label>/` (resolving labels from each pack's `pack.yaml` `intake`).
2. **`claims`:** Load stub fixtures `401` and `402` from `mcp_tools/entry-ops-mcp/src/entry_ops_mcp/stub_fixtures/claims/` and build them via `build_claim_case`.
3. **`fnol` and `fnol_voice`:** Construct `build_fnol_case` test cases directly (explicitly including a case with `vehicle_listed_on_policy` omitted so optional/`null` boolean preservation is verified), plus the `fnol_voice` stub fixture `89` (verify exact subdirectory under `mcp_tools/entry-ops-mcp/src/entry_ops_mcp/stub_fixtures/` on disk).
4. **Partial `route_claim` dicts:** Reuse the existing partial `route_claim` dict cases already tested in `packages/entry-ops-core/tests/test_route_claim.py`.


* **Staged generic draft test (`simulate_pack_diff`):** Explicitly test a **`generic`-builder** draft pack (`graph.builder: generic`, not claims/FNOL, since `simulate_pack_diff` uses `build_pack_case`) confirming staged `ontology/*.json` types apply without hitting global packs.
* **CI freeze tripwire:** Using `monkeypatch`, verify adding a key to any of `_NUM_KEYS`, `_BOOL_KEYS`, `_STR_KEYS`, or `_LIST_KEYS` fails the subset-freeze test.




2. **Record fresh before/after pytest pass/fail counts for exact paths** (running from each package directory with its existing `PYTHONPATH` convention where needed):


* `pytest packages/entry-ops-core` *(last collected: 154 passed — record fresh before count)*
* `pytest mcp_tools/entry-ops-mcp` *(last collected: 150 total across whole tree)*
* `pytest mcp_tools/entry-ops-mcp/tests` *(last collected: 64 under `tests/`)*
* `pytest mcp_tools/pack-authoring-mcp` *(last collected: 7 collected)*
* `pytest tests/` *(last collected: 9 collected)*


3. **Rebuild all 5 bundles (since `entry-ops-core` is vendored into every archive):**
* `python scripts/build_awc_bundles.py` — verify all 5 archives (`claims-copilot`, `underwriting-copilot`, `finserv-copilot`, `fnol-voice-copilot`, `pack-studio-copilot`) pass the tar audit and are `<= 64 MiB`.


* Confirm `git diff` touches zero files under `packs/` and zero prompt/`config.json` files under `agent_bundles/`.