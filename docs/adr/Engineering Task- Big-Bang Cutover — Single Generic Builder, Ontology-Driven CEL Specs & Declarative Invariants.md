All three remaining blockers and the `_checkpoints()` gap are locked in below (with zero other design changes). **Gate 0 still stands:** commit or `git stash -u` the 284 dirty paths on `main` (`18c6fcf`) and cut a clean `cutover/generic-only-core` branch before handing this off for edits.

**What changed in this revision**

* **Blocker 1 (`_BUILTINS`):** Keeps all CEL language names, literals, macros, and built-in functions (`true`, `false`, `null`, `size`, `exists`, `in`, `double`, `string`, `timestamp`, etc.) and removes **only** the 7 pack-specific runtime names (`triangle`, `fnol_exists`, `claim_exists`, `has_policy`, `has_vehicle`, `subro_decision_has_notes`, `net_recoverable_amount`).
* **Blocker 2 (FNOL `coverage_type_codes` + `test_entry_contract.py`):** Declares `coverage_type_code` and `coverage_type_codes` (`default: []`) on both `packs/fnol/` and `packs/fnol_voice/`, adds the `coverage_type_codes` `derived_cel` step so `case["coverage_type_codes"]` is always materialized (`[]` when absent, preserving `test_fnol_builder_and_validation`), and adds `test_entry_contract.py` to Workstream 4.
* **Blocker 3 (`fnol_voice` `loss_cause_code`):** Adds `exclude_keys: [loss_cause_code]` to `packs/fnol_voice/pack.yaml` so `"loss_cause_code" not in case` stays true on stub `89` and `test_voice_fields_unwrap_and_coerce`, while `flatten_case` continues lifting `signals["loss_cause_code"]` onto the CEL root for `F_INTAKE_LOSS_CAUSE`.
* **Smaller lock gap (`_checkpoints`):** Explicitly writes `case["checkpoints"] = _checkpoints(signals)` (dropping `response_notes`) inside `build_pack_case` and puts `"checkpoints"` in `skip_leftovers` so leftover merge cannot overwrite it with raw signal data.

---

### Engineering Task (Final / Locked): Big-Bang Cutover — Single Generic Builder, Ontology-Driven CEL Specs & Declarative Invariants

#### Precondition — Gate 0 (Hard Stop)

1. Confirm `git branch --show-current` is `cutover/generic-only-core` and `git status --short` is empty (all 284 prior dirty paths on `main` committed or stashed with `git stash -u` first, preserving `packs/claims/handlers/`, `has_decline`, `submission_status_code`, underwriting updates, and `net_recoverable_amount` in `validate.py`). **Stop without editing if `git status` is dirty.**
2. Record fresh **before** pytest counts from each package directory before making edits.

#### Goal & Scope

Delete `_NUM_KEYS`, `_BOOL_KEYS`, `_STR_KEYS`, and `_LIST_KEYS` from `cel_rules.py`, delete `build_claim_case` and `build_fnol_case` from `case_json.py`, and replace hardcoded `triangle`/`fnol` branches in `validate_graph.py` and `entry.py` with declarative `graph.invariants`, `graph.derived_cel`, `graph.source_fallbacks`, `graph.id_aliases`, and `graph.exclude_keys`—moving all 6 packs (`claims`, `fnol`, `fnol_voice`, `underwriting`, `retirement_distributions`, `retirement_rollovers`) onto `graph.builder: generic`.

**Explicitly out of scope:**

* Keep `sql_generation.enabled: false` (Mode 2 glossary/typing only) across all 6 packs.


* Leave `named_catalog_mcp` in the wheel, flat `sys.path` sibling imports in `packs/*/handlers/`, duplicate `qualify`/`validate_ident` copies in underwriting/finserv `sql.py`, `agent_bundles/*/config.json`, prompts, `ddl/`, and `docs/` untouched.


* Leave `packs/retirement_rollovers/catalog/catalog.yaml`'s `write_audit_event` (`fixture_write: true`) untouched.
* Keep zero module-level `trino` or `entry_ops_mcp` imports in `packages/entry-ops-core`, and never call `load_pack(pack_id)` inside `eval_cel`, `eval_cel_value`, `flatten_case`, or `route_claim`.


* Keep `pack-authoring-mcp`'s `R-CEL-02` SQL `CAST(... AS DOUBLE|BIGINT|INTEGER|REAL)` check strict on `sql:` reads.



#### Approved Behavior Tightening (Locked)

All missing/`None`/`""` defaults are preserved via explicit ontology `default` + `nullable: false` declarations, with these four intentional hardenings:

1. **Numeric `bool` and unparseable strings fail visible:** On ontology-typed numeric fields, `bool` values (`True`/`False`) and unparseable strings (e.g., `"N/A"`) are **left untouched** instead of silently coercing to `0.0`. Update `test_cel_ontology_typing.py::test_legacy_defaults_preserved_without_field_types`.
2. **Tri-state booleans on explicit `None`:** On `nullable: true` boolean fields (the 5 FNOL optional booleans and Claims `policy_covers_vehicle`), **both** omitted keys and explicit `None` / `""` stay unset (do not coerce explicit `None` to `False`).
3. **`claims` `triangle` uses coerced boolean `policy_covers_vehicle`:** Fixes the legacy bug where raw string `"false"` evaluated truthy in `bool("false")`.
4. **Strict string-to-bool map:** Keep `{"true", "1", "yes"}` → `True` and `{"false", "0", "no"}` → `False`; unrecognized strings stay untouched (do **not** add `y`/`t`/`n`/`f` to `cel_rules.py`).

#### Additional Locked Simplifications

* **FNOL `claim_status_code`:** Unused by FNOL playbook and tests; omit from FNOL `ontology/fnol.json` and `derived_cel` (no special-casing).
* **Claims `offers` synthesis:** Unused by Claims CEL (which reads derived offer flags); drop legacy synthetic offer row creation completely.
* **Claims `insured_operators` normalization:** Keep `_as_bool` and `license_status_code` stringification inside `packs/claims/handlers/` for live Trino; ensure `stub_fixtures/claims/{401,402}` and Studio test JSONs store native booleans (do not reintroduce operator mutation into `build_pack_case`).
* **Claims `roles` non-dict entries:** Filter non-dict rows inside `packs/claims/handlers/` (live Trino never emits non-dict rows).

---

#### Workstream 1: Domain-Agnostic Core Primitives (`packages/entry-ops-core`)

##### 1.1 Tolerant Ontology Field-Spec Reader (`ontology_sync.py`)

* Reuse `ontology_sync.ontology_path` (never call strict `ontology_sync.load_ontology` on the runtime path).
* Replace `load_cel_field_types` with `load_cel_field_specs(pack_root: Path, pack) -> dict[str, dict[str, Any]]` returning `{field_name: {"kind": "numeric"|"boolean"|"string"|"list", "has_default": bool, "default": Any, "nullable": bool}}`:
* Missing file, invalid JSON (`json.JSONDecodeError`/`OSError`), non-`dict` root, or missing/non-`dict` `fields` falls back to `{}` **without returning early**, so `pack.yaml` `graph.optional_booleans` and `graph.booleans` are still processed.
* Type mapping (case-insensitive; skip unknown types and non-`dict` entries):
* `{"number", "double", "currency", "integer"}` → `"numeric"`


* `{"boolean"}` → `"boolean"`


* `{"string", "enum", "date"}` → `"string"`


* `{"string[]", "object[]", "list"}` → `"list"`




* Set `"has_default": "default" in spec`, `"default": spec.get("default")`, `"nullable": bool(spec.get("nullable", False))`.
* Register `pack.graph.get("optional_booleans")` (when not already in `fields`) as `{"kind": "boolean", "has_default": False, "default": None, "nullable": True}`.
* Register `pack.graph.get("booleans")` (when not already in `fields` or `optional_booleans`) as `{"kind": "boolean", "has_default": True, "default": False, "nullable": False}`.



##### 1.2 Zero-Hardcode `cel_rules.py` & Raw Evaluator (`eval_cel_value`)

* Delete `_NUM_KEYS`, `_BOOL_KEYS`, `_STR_KEYS`, and `_LIST_KEYS` completely.
* Export shared strict helper `coerce_optional_bool(value: Any) -> Any`:
* `bool` → unchanged; `int` (not `bool`) `1`/`0` → `True`/`False`; `str` stripped/lowered in `{"true", "1", "yes"}` → `True`, `{"false", "0", "no"}` → `False`; anything else (other ints, unrecognized strings) → returned unchanged.


* Update `flatten_case(case, field_specs=None)` (remove `field_types` everywhere):
1. **Preserve signals-lift precedence verbatim:** Copy all root keys except `signals`; if `case["signals"]` is a dict, unwrap `signals["signals"]` if dict else outer `signals`; lift inner keys except `"signals"` using the exact current emptiness/None precedence rules.
2. **Work on a copy (`out`)** and **never coerce nested `checkpoints.<key>`** values.
3. **Apply `field_specs` coercion (when `field_specs is None`, perform zero field-name coercion):**
* **`list`:** If `not isinstance(out.get(k), list)`: if `has_default and not nullable`, set `list(spec["default"])` (fresh copy); else leave untouched.
* **`string`:** If `k` missing or `out[k] is None`: if `has_default and not nullable`, set `str(spec["default"])`; else leave untouched. Else if `isinstance(out[k], datetime)`: set `out[k].date().isoformat()`. Else if `isinstance(out[k], date)`: set `out[k].isoformat()`. Else if `not isinstance(out[k], (list, dict, bool))`: set `str(out[k]).strip()`.
* **`numeric`:** If `k` missing, `out[k] is None`, or `out[k] == ""`: if `has_default and not nullable`, set `float(spec["default"])`; else leave untouched. Else if `isinstance(out[k], bool)`: **leave untouched**. Else if `isinstance(out[k], (int, float))`: set `float(out[k])`. Else if `isinstance(out[k], str)`: try `float(out[k].strip())`, leaving untouched on `ValueError`.
* **`boolean`:** If `k` missing, `out[k] is None`, or `out[k] == ""`: if `has_default and not nullable`, set `bool(spec["default"])`; else **leave untouched** (tri-state). Else set `coerce_optional_bool(out[k])`.


4. **Always inject `eval_date` after coercion:** `out["eval_date"] = date.today().isoformat()` (even when `field_specs is None`).


* Split raw vs boolean evaluation:
* Add `eval_cel_value(expr: str, case: Mapping[str, Any], *, field_specs=None) -> Any` calling `flatten_case(case, field_specs=field_specs)`, evaluating the compiled `celpy` program, and converting the `celpy` result back to native Python (`bool`, `int`, `float`, `str`, `list`, `dict`, or `None`) **without** `bool(...)`.
* Implement `eval_cel(expr: str, case: Mapping[str, Any], *, field_specs=None) -> bool` as `bool(eval_cel_value(expr, case, field_specs=field_specs))`.


* Keep `route_claim(case, claim_id, *, playbook_path=None, field_specs=None)` and thread `field_specs` explicitly from **every** caller: `route_entry`, `simulate.py`, `validate.py` `_unhit`, and all test files in Workstream 4.

##### 1.3 Single Generic Builder (`case_json.py`, `pack.py`) & `build_claim_graph`

* Delete `build_claim_case` and `build_fnol_case`.
* **Preserve `build_pack_case` positional signature order** (do NOT invert `case_id` and `pack`):
`build_pack_case(case_id, *, pack=None, spine=None, signals=None, field_specs=None)`.
* Execute `build_pack_case` in this exact order:
1. Capture `explicit_case_exists` from the raw outer `spine` envelope **before** `normalize_spine_payload` unwraps `spine` (default `True` when absent/non-bool).


2. Normalize `spine` and `signals` via `normalize_spine_payload` / `normalize_signals_payload`.
3. Build base dict:
* `"claim_id": str(case_id)` (preserved alias)
* `"case_id": str(case_id)`
* `pack.case_id_param: str(case_id)` (no-op if `"claim_id"`)
* For each alias in `pack.graph.get("id_aliases") or []`: `case[alias] = str(case_id)` (writes `entry_id` and `fnol_id` on `fnol` and `fnol_voice` even when `case_id_param` is `claim_id`).
* `"case_exists": explicit_case_exists`
* `"case_class": str(pack.graph.get("case_class") or "Case")`
* `"checkpoints": _checkpoints(signals)` (reusing the existing helper on normalized `signals` so `response_notes` is always stripped and only `{checkpoint_key: response_value}` is stored)


4. Initialize `exclude_keys = set(pack.graph.get("exclude_keys") or [])` and `skip_leftovers: set[str] = {"checkpoints"}`.
* Copy `graph.literals` from `merged` (skipping keys in `exclude_keys` and `"checkpoints"`).
* Copy `graph.booleans` (coercing non-null values via `coerce_optional_bool`; missing/`None`/`""` → `False`).
* For each `k` in `graph.optional_booleans`: if `k in merged` and `merged[k] is not None` and `merged[k] != ""`: set `case[k] = coerce_optional_bool(merged[k])`; else omit `k` and add `k` to `skip_leftovers`.


5. **Evaluate `graph.source_fallbacks` in declared order** over raw normalized `(spine, signals)` (pure Python—avoids `celpy` missing-`signals` and `IntType != None` errors). Each entry is `{"name": <str>, "from": [<"signals.<k>" | "spine.<k>", ...>], "coerce": "id_str" | "optional_bool"}`:
* Skip if `name` is already on `case` with value not `None` and not `""`.
* Walk `from` paths in order, picking the first value that is present, not `None`, and not `""`.
* If `coerce == "id_str"`: set `case[name] = str(val).strip()` if found, else `""`. Add `name` to `skip_leftovers`.
* If `coerce == "optional_bool"`: if found, set `case[name] = coerce_optional_bool(val)`; if not found, **omit `name` from `case`**. Add `name` to `skip_leftovers`.


6. Attach `case["spine"] = spine`, `case["signals"] = signals`, then:
`case.update({k: v for k, v in merged.items() if k not in case and k not in skip_leftovers and k not in exclude_keys})`
*(Inner columns cannot overwrite `case_exists: False` or sanitized `checkpoints`, omitted optional booleans are not re-added as `None`, and `exclude_keys` such as `loss_cause_code` never leak onto root `case`—they remain inside `case["spine"]`/`case["signals"]`.)*
7. **Boolean coercion-on-write for present case keys:** For every key `k` currently in `case` where `(field_specs or {}).get(k, {}).get("kind") == "boolean"`:
* If `case[k] is None` or `case[k] == ""`: if `nullable`, `del case[k]`; elif `has_default`, set `bool(spec["default"])`.
* Else set `case[k] = coerce_optional_bool(case[k])`. *(Guarantees `case["fnol_intake_complete"] is True` after `"yes"` and `case["policy_covers_vehicle"] is False` after `"false"`, while leaving absent non-`graph.booleans` keys omitted on `case`.)*


8. Build `flat = flatten_case(case, field_specs=field_specs)`.
9. **Evaluate `graph.derived_cel` in declared list order** (`{"name": <str>, "cel": <expr>, "when_missing": <bool, default False>, "skip_if_null": <bool, default False>}`):
* If `when_missing` and `name in flat` and `flat[name] is not None` and `flat[name] != ""`: keep existing value (preserves explicit `False`, `0`, `0.0`).
* Else evaluate `val = eval_cel_value(entry["cel"], flat, field_specs=None)` (never references `signals.*`, never uses `!= null`).
* If `skip_if_null` and `val is None`: leave `name` unset on both `case` and `flat`.
* Else write `case[name] = val` and `flat[name] = val`.




* Update `build_claim_graph(claim_id, *, spine=None, signals=None, pack=None, pack_root=None)`:
* Delete the `if "fnol_id" in spine: build_fnol_case(...)` branch.
* Require `pack is not None` (raise `ValueError("pack is required — no implicit claims fallback")`).
* Load `field_specs = load_cel_field_specs(pack_root, pack)` when `pack_root` is provided (or `None` if omitted), and delegate directly to `build_pack_case(claim_id, pack=pack, spine=spine, signals=signals, field_specs=field_specs)`.
* Update callers: `entry.py`, `tests/test_route_claim.py`, `tests/test_studio_io.py` (keep `graph/__init__.py` and `graph/build_claim_graph.py` re-exports).


* Validate `graph.builder` (omitted or `"generic"` only), `graph.optional_booleans`, `graph.id_aliases`, `graph.exclude_keys`, `graph.source_fallbacks`, `graph.derived_cel`, and `graph.invariants` fail-closed in `pack.py` at load time.

##### 1.4 Declarative Validation (`validate_graph.py`, `entry.py`)

* `entry.py`: dispatch strictly through `build_pack_case` for every pack (remove `triangle` and `fnol` builder branches).
* `validate_claim_graph(case, claim_id, *, pack=None)`:
* Remove all hardcoded `triangle` and `fnol` branches.
* Resolve `active_pack = pack if pack is not None else current_pack()` (purely declarative `graph.invariants` / `graph.id_aliases`—zero hardcoded claims/FNOL names).
* **Mandatory explicit pack callers:** `validate_entry_graph`, `simulate.py`, and `validate.py` `_unhit` **must** pass `pack=<loaded_pack>` explicitly so draft/staged packs never depend on `PACK_ROOT`.
* Evaluate `active_pack.graph.get("invariants")` (default when omitted: `[{"id": "case_exists", "cel": "case_exists == true", "message": "Case record does not exist."}]`) using `eval_cel(inv["cel"], case, field_specs=None)`.
* Return keys: `claim_id`, `passed`, `checks` (exact invariant `id`s), plus every alias in `active_pack.graph.get("id_aliases") or []` set to `str(claim_id)`.
* `validate_entry_graph` continues adding `pack_id`, `entry_id`, `valid`.



---

#### Workstream 2: Exact Per-Pack Field Maps, Derivations & Stub Parity (All 6 Packs)

All 96 legacy keys from the Step 0 dump are accounted for below (Mode 2: `sql_generation.enabled: false`). Resolve every ontology path from `pack.yaml` `ontology:`.

##### 1. `packs/claims/` (`ontology/claims.json`, `case_id_param: claim_id`, `graph.builder: generic`, `case_class: AutoClaim`)

* **Lists (`default: []`, `nullable: false`):** `coverage_type_codes`, `insured_operators`, `offers`, `roles`, `injury_ids`, `payment_ids`, `recovery_ids`
* **Strings (`default: ""`, `nullable: false`):** `docket_number`, `filed_date`, `closed_date`, `served_date`, `litigation_status_code`, `incident_report_number`, `fault_basis_code`, `loss_date`, `effective_date`, `expiration_date`, `cancellation_date`, `policy_status_code`, `defense_counsel_party_id`, `plaintiff_counsel_party_id`, `coverage_type_code`, `policy_id`, `insurable_object_id`, `police_report_id`, `subrogation_case_id`, `litigation_case_id`, `fraud_outcome_code`
* **Numerics (`default: 0.0`, `nullable: false`):** `paid_loss_amount`, `deductible_amount`, `adverse_fault_percent`; **`net_recoverable_amount`** (`"currency"`, `"nullable": true`, **NO `default`**)
* **Booleans (`default: false`, `nullable: false`):** `claim_exists`, `fnol_exists`, `has_policy`, `has_vehicle`, `triangle`, `has_police_report`, `has_fault_determination`, `has_injury`, `has_subrogation_case`, `has_recovery`, `has_collect_incident_sms`, `has_litigation_case`, `has_incident_report_number`, `has_adjuster`, `has_extended_offer`, `has_accepted_offer`, `has_unresolved_offer`, `has_offer`, `has_loss_payment`, `has_siu_suspected`, `subro_decision_has_notes`, `litigation_indicator`, `subrogation_indicator`, `fraudulent_claim_indicator`, `total_loss_indicator` *(audit every boolean in `packs/claims/playbook/playbook.yaml` CEL so none are missed)*
* **Optional boolean (`"boolean"`, `"nullable": true`, NO `default`, listed in `graph.optional_booleans`):** `policy_covers_vehicle`
* **`graph.derived_cel` (exact order — zero `signals.*`, zero `!= null`):**
1. `claim_exists`: `"case_exists"`
2. `fnol_exists`: `"false"`
3. `has_policy`: `"policy_id != ''"`
4. `has_vehicle`: `"insurable_object_id != ''"`
5. `policy_covers_vehicle` (`when_missing: true`): `"has_policy && has_vehicle"` *(uses `insurable_object_id`, NOT `vehicle_id`)*
6. `triangle`: `"has_policy && has_vehicle && policy_covers_vehicle"`
7. `coverage_type_codes`: `"(coverage_type_code != '' && !(coverage_type_code in coverage_type_codes)) ? ([coverage_type_code] + coverage_type_codes) : coverage_type_codes"`
8. `has_police_report`: `"has_police_report || police_report_id != ''"`
9. `has_injury`: `"has_injury || injury_ids.size() > 0"`
10. `has_loss_payment`: `"has_loss_payment || payment_ids.size() > 0"`
11. `has_recovery`: `"has_recovery || recovery_ids.size() > 0"`
12. `has_subrogation_case`: `"has_subrogation_case || subrogation_case_id != ''"`
13. `has_litigation_case`: `"has_litigation_case || litigation_case_id != ''"`
14. `has_incident_report_number`: `"has_incident_report_number || incident_report_number != ''"`
15. `has_adjuster`: `"roles.exists(r, 'role_type_code' in r && string(r.role_type_code).matches('(?i)^ADJUSTER$'))"` *(locked strictly to `roles`, matching `build_claim_case`)*
16. `has_extended_offer`: `"(offers.size() > 0) ? offers.exists(o, 'offer_status_code' in o && string(o.offer_status_code) == 'EXTENDED') : has_unresolved_offer"`
17. `has_accepted_offer`: `"(offers.size() > 0) ? offers.exists(o, 'offer_status_code' in o && string(o.offer_status_code) == 'ACCEPTED') : (has_unresolved_offer ? false : has_accepted_offer)"`
18. `fraud_outcome_code`: `"(fraud_outcome_code == '' && has_siu_suspected) ? 'SUSPECTED' : fraud_outcome_code"`
19. `has_siu_suspected`: `"fraud_outcome_code in ['SUSPECTED', 'PENDING']"`
20. `net_recoverable_amount` (`when_missing: true`): `"(double(paid_loss_amount) + double(deductible_amount)) * (double(adverse_fault_percent) / 100.0)"`


* **`graph.invariants`:** `claim_exists` (`claim_exists == true`), `has_policy` (`has_policy == true`), `has_vehicle` (`has_vehicle == true`), `triangle` (`triangle == true`).
* **Handlers & Stub parity:** Keep `insured_operators` normalization, non-dict `roles` filtering, and date stringification in `packs/claims/handlers/`. Verify `stub_fixtures/claims/{401,402}` have native boolean operator indicators, omit `net_recoverable_amount` from `401` (so `derived_cel` computes `425.0`), and keep `intake._merge_stub_checkpoints` setting `subro_decision_has_notes`.

##### 2. `packs/fnol/` (`ontology/fnol.json` — separate inode, `case_id_param: fnol_id`, `graph.builder: generic`, `case_class: FnolNotice`, `graph.id_aliases: [entry_id, fnol_id]`, `graph.exclude_keys: [loss_cause_code, vehicle_label, fnol_intake_complete]`)

* **Keep `get_fnol_spine` as SQL** (`catalog/sql/get_fnol_spine.sql`).


* **Lists (`default: []`, `nullable: false`):** `coverage_type_codes`
* **Strings (`default: ""`, `nullable: false`):** `triage_status_code`, `policy_status_code`, `effective_date`, `loss_date`, `expiration_date`, `cancellation_date`, `intake_purpose_code`, `fnol_number`, `policy_id`, `insurable_object_id`, `converted_claim_id`, `coverage_type_code`
* **Numerics (`default: 0.0`, `nullable: false`):** `estimated_loss_amount`, `deductible_amount`
* **Booleans (`default: false`, `nullable: false`):** `fnol_exists`, `claim_exists`, `has_policy`, `has_vehicle`
* **All 5 optional booleans (`"boolean"`, `"nullable": true`, NO `default`, listed in `graph.optional_booleans`):** `vehicle_listed_on_policy`, `peril_covered`, `has_injury`, `has_third_party_vehicle`, `has_unlisted_insured_operator` *(plus `policy_covers_vehicle` as `nullable: true`, no default)*
* **`graph.source_fallbacks`:**
```yaml
- name: converted_claim_id
  from: [signals.claim_id, spine.claim_id]
  coerce: id_str
- name: vehicle_listed_on_policy
  from: [signals.vehicle_listed_on_policy, spine.vehicle_listed_on_policy, signals.policy_covers_vehicle, spine.policy_covers_vehicle]
  coerce: optional_bool

```


* **`graph.derived_cel`:**
1. `fnol_exists`: `"case_exists"`
2. `claim_exists`: `"false"`
3. `has_policy`: `"policy_id != ''"`
4. `has_vehicle`: `"insurable_object_id != ''"`
5. `coverage_type_codes`: `"(coverage_type_code != '' && !(coverage_type_code in coverage_type_codes)) ? ([coverage_type_code] + coverage_type_codes) : coverage_type_codes"` *(materializes `case["coverage_type_codes"] = []` when absent, preserving `test_fnol_builder_and_validation`)*


* **`graph.invariants`:** `fnol_exists`, `has_policy`, `has_vehicle` *(emits `entry_id` and `fnol_id` via `graph.id_aliases`)*.

##### 3. `packs/fnol_voice/` (`ontology/fnol.json` — separate inode, `case_id_param: claim_id`, `graph.builder: generic`, `case_class: FirstNoticeOfLoss`, `graph.id_aliases: [entry_id, fnol_id]`, `graph.exclude_keys: [loss_cause_code]`)

* Same lists (`coverage_type_codes`), strings (including `coverage_type_code`), numerics (`estimated_loss_amount`/`deductible_amount` `default: 0.0` so stub `89`'s `null` stays `0.0`), 5 optional nullable booleans, `source_fallbacks`, `derived_cel` (including `coverage_type_codes`), and `invariants` as `packs/fnol/`.
* **Voice-only ontology fields (`packs/fnol_voice/ontology/fnol.json`):** `vehicle_label` (`"string"`, `default: ""`, `nullable: false`), `loss_cause_code` (`"string"`, `default: ""`, `nullable: false`), `fnol_intake_complete` (`"boolean"`, `default: false`, `nullable: false`).
* `loss_cause_code` is in **`graph.exclude_keys`** so `"loss_cause_code" not in case` stays `True` on stub `89` and `test_voice_fields_unwrap_and_coerce` even when spine/signals pass `loss_cause_code: ""`—while `flatten_case` continues lifting `signals["loss_cause_code"]` onto the CEL root for `F_INTAKE_LOSS_CAUSE`.


* Do **not** put `vehicle_label` or `fnol_intake_complete` in `graph.exclude_keys`, `graph.literals`, or `graph.booleans`, so absent keys stay off raw `case`, while present `"yes"` coerces to `True` on `case` via Step 7 and missing keys default cleanly inside `flatten_case`.


* Keep `voice_fnol.py` self-contained and verify `stub_fixtures/fnol_voice/89` (`claim_id: null` → `converted_claim_id == ""`, `estimated_loss_amount: null` → `0.0`). *(No `stub_fixtures/fnol/` exists.)*

##### 4. `packs/underwriting/` (`ontology/submissions.json`, `case_id_param: claim_id`, `graph.builder: generic`, `case_class: Submission`)

* **Strings (14, `default: ""`, `nullable: false`):** `line_of_business`, `class_code`, `naics_code`, `financial_stability_tier`, `construction_type`, `protection_class`, `flood_zone`, `low_ocr_spans`, `rental_review_detail`, `four_point_review_detail`, `loss_run_review_detail`, `large_loss_review_detail`, `tenant_roster_review_detail`, `submission_status_code`
* **Numerics (12, `default: 0.0`, `nullable: false`):** `total_insured_value`, `prior_claims_count`, `claims_count_36m`, `total_incurred_36m`, `siu_score`, `survey_age_months`, `wind_tier`, `year_built`, `square_footage`, `financial_score`, `min_ocr_confidence`, `sov_min_coinsurance_pct`
* **Booleans (24, `default: false`, `nullable: false`):** `is_in_flood_plain`, `has_open_loss_past_36m`, `inspection_completed`, `has_underwriter`, `has_ofac_match`, `tax_lien_unresolved`, `has_survey_on_file`, `has_recent_cat_run`, `wiring_updated`, `has_sprinklers`, `ocr_document_present`, `sov_present`, `sov_schedule_incomplete`, `rental_worksheet_present`, `rental_needs_review`, `four_point_present`, `four_point_needs_review`, `loss_run_present`, `loss_run_needs_review`, `large_loss_present`, `large_loss_needs_review`, `tenant_roster_present`, `tenant_roster_needs_review`, `has_decline`
* Leave `graph.invariants` omitted (defaults to `case_exists`).

##### 5. `packs/retirement_distributions/` (`ontology/distributions.json`, `case_id_param: claim_id`, `graph.builder: generic`, `case_class: DistributionRequest`)

* **Lists (2, `default: []`, `nullable: false`):** `hardship_reason_codes`, `pending_court_orders`
* **Strings (4, `default: ""`, `nullable: false`):** `hardship_category`, `participant_marital_status`, `distribution_type_code`, `request_status_code`
* **Numerics (6, `default: 0.0`, `nullable: false`):** `rmd_shortfall_amount`, `requested_amount`, `documented_financial_need_amount`, `estimated_tax_withholding_amount`, `available_plan_loan_capacity`, `prior_emergency_distributions_this_year`
* **Booleans (7, `default: false`, `nullable: false`):** `hold_or_aml_flag`, `has_participant_self_certified`, `requires_substantiation_audit`, `plan_subject_to_qjsa`, `plan_mandates_loan_exhaustion`, `spousal_consent_verified`, `has_active_qdro_hold`
* Leave `graph.invariants` omitted (defaults to `case_exists`).

##### 6. `packs/retirement_rollovers/` (`ontology/rollovers.json`, `case_id_param: claim_id`, `graph.builder: generic`, `case_class: RolloverRequest`)

* **Strings (1, `default: ""`, `nullable: false`):** `request_status_code`
* Keep `missing_spousal_consent` / `missing_required_docs` as `graph.booleans` (`default: false`, `nullable: false`), keep `package: fixtures`, and keep `write_audit_event` (`fixture_write: true`).

---

#### Workstream 3: `pack-authoring-mcp` & CI Zero-Touch Guards

1. **Fix `export_pack_patch`:** Skip `__pycache__`, `*.pyc`, `.DS_Store`, and non-UTF-8 binary files when walking/diffing pack trees (clears the existing `packs/underwriting/handlers/__pycache__/*.pyc` error).
2. **Update `mcp_tools/pack-authoring-mcp/src/pack_authoring_mcp/validate.py` and `simulate.py`:**
* Load `field_specs = load_cel_field_specs(pack_root, pack)` and pass `field_specs` into `build_pack_case` and `route_claim` in both `simulate.py` and `validate.py` `_unhit`.
* Pass `pack=<draft_pack>` (and `pack=<base_pack>` for baseline) explicitly into `validate_claim_graph`.
* **Update `_BUILTINS` cleanly (do NOT delete CEL language names):** Inspect `_BUILTINS` on disk, **preserve every CEL language literal, keyword, macro, and built-in function** (`true`, `false`, `null`, `in`, `size`, `exists`, `all`, `double`, `string`, `int`, `timestamp`, `duration`, `has`, `matches`, etc.) **plus** the 5 universal runtime identifiers (`case_exists`, `eval_date`, `claim_id`, `case_id`, `entry_id`), and remove **only** the 7 pack-specific runtime names (`triangle`, `fnol_exists`, `claim_exists`, `has_policy`, `has_vehicle`, `subro_decision_has_notes`, `net_recoverable_amount`).
* **`R-MANIFEST-02`:** Allow only omitted or `"generic"` for `graph.builder`, and validate `graph.optional_booleans` (disjoint from `booleans`/`literals`), `graph.id_aliases`, `graph.exclude_keys`, `graph.source_fallbacks`, `graph.derived_cel`, and `graph.invariants`.
* **`R-CEL-01`:** Derive legal identifiers strictly from the active pack's `ontology/*.json`, `pack.yaml` (`graph.literals`, `graph.booleans`, `graph.optional_booleans`, `graph.source_fallbacks`, `graph.derived_cel`), declared `checkpoints.<key>`, and `_BUILTINS` (CEL language names + the 5 universal runtime names).
* **`R-CEL-02`:** Check numeric typing purely from `ontology/*.json` (remove legacy builtin list references) while keeping SQL `CAST(... AS DOUBLE|BIGINT|INTEGER|REAL)` strict on `sql:` reads.




3. **Upgrade `packages/entry-ops-core/tests/test_zero_touch_pack.py`:**
* Assert via `ast.parse` that `_NUM_KEYS`, `_BOOL_KEYS`, `_STR_KEYS`, and `_LIST_KEYS` do **not** exist in `cel_rules.py`.
* Assert via `ast.parse` that `build_*_case` definitions in `case_json.py` equal **exactly** `{"build_pack_case"}`.
* Assert via `ast.parse` that `validate_graph.py` contains **no** `builder == "triangle"` / `"fnol"` comparisons and **no** hardcoded `"triangle"`, `"fnol_exists"`, or `"claim_exists"` invariant check strings (allowing `pack.case_id_param`, `pack.graph.get("id_aliases")`, and default `"case_exists"`).
* Keep all existing static checks (`car_insurance_claims`, module-level `trino` imports, `iceberg_mcp_server_claims`) intact.



---

#### Workstream 4: Complete Caller Updates & Verification Gate

1. **Update every direct caller to pass `field_specs` (and preserve `build_pack_case` signature):**
* `packages/entry-ops-core/tests/`: `test_route_claim.py`, `test_underwriting_pack.py`, `test_packs.py`, `test_parallel_lanes.py`, `test_voxtral_fnol_voice.py`, `test_cel_rules.py`, `test_studio_io.py`, `test_generic_sql_shapes.py`, `test_entry_contract.py`, `test_cel_ontology_typing.py` (update `test_legacy_defaults_preserved_without_field_types`).
* Production/tool callers: `entry.py`, `build_case_graph`, `simulate.py`, `validate.py` `_unhit`.


2. **Required unit assertions covering every blocker:**
* **Claims:** `test_route_pd_lane` (`coverage_type_code: "COLLISION"` → `coverage_type_codes: ["COLLISION"]`); omitted `policy_covers_vehicle` with `policy_id` + `insurable_object_id` (no `vehicle_id`) → `True` and `triangle: True`; string `"false"` `policy_covers_vehicle` → `False` and `triangle: False`; `test_police_report_id_counts_as_report_on_file` (`has_police_report: False` + `police_report_id: 5301` → `True`); all remaining ID-to-flag fallbacks (`injury_ids`, `payment_ids`, `recovery_ids`, `subrogation_case_id`, `litigation_case_id`, `incident_report_number`); undeclared-in-payload `has_police_report`, `has_fault_determination`, `has_injury`, `has_subrogation_case`, `has_recovery`, `has_collect_incident_sms` default `False`; `has_adjuster` via `roles` (including `ADJUSTER`, `adjuster`, `None`, missing `role_type_code`, `"INSURED"`); `401` omitted `net_recoverable_amount` → `425.0`; `402` `eval_date` aging; `case["checkpoints"]` strips `response_notes` even when present in raw `signals["checkpoints"]`.
* **FNOL & Voice:** `test_fnol_builder_and_validation` (`case["coverage_type_codes"] == []` when spine omits coverage code); `converted_claim_id` with `spine.claim_id: null` → `""` (never `"None"` or `"89"`), `spine.claim_id: 80088` → `"80088"`; `vehicle_listed_on_policy` fallback from `policy_covers_vehicle` and omitted when all 4 absent/`None`; all 5 optional booleans omitted and explicit `None` staying unset; `fnol_voice` `89` with `estimated_loss_amount: null` → `0.0`; `test_voice_fields_unwrap_and_coerce` (`fnol_intake_complete: "yes"` → `case["fnol_intake_complete"] is True`, and `"loss_cause_code" not in case` even when spine/signals pass `loss_cause_code: ""`, while `flatten_case` still lifts `signals["loss_cause_code"]` for `F_INTAKE_LOSS_CAUSE`); plain `fnol` case does **not** have root `loss_cause_code`; `fnol_voice` validation and case both include `entry_id` and `fnol_id`.
* **Validation & Simulation:** Empty spine `case_exists: False` → `claim_exists: False` / `fnol_exists: False` with exact invariant IDs; `simulate_pack_diff` works on `claims`, `fnol_voice`, and `underwriting` without setting `PACK_ROOT`; `validate_pack_draft` passes on all 6 packs (including `size(docket_number)` and `== true`/`== false` via preserved CEL language names in `_BUILTINS`).


3. **Run all suites from their package directories and report exact before/after counts:**
* `cd packages/entry-ops-core && python3 -m pytest`
* `cd mcp_tools/entry-ops-mcp && PYTHONPATH=src:../../packages/entry-ops-core/src python3 -m pytest`
* `cd mcp_tools/pack-authoring-mcp && python3 -m pytest` *(target: **0 failed**)*
* `python3 -m pytest tests/` from repo root
* Call `pack_authoring_mcp.validate.validate_pack_draft(pack_root)` on all 6 packs and confirm `valid == True` (expected warnings like underwriting `R-PB-03` allowed).




4. **Rebuild all 5 bundles & final audit:**
* Run `python3 scripts/build_awc_bundles.py` and verify all 5 archives (`claims-copilot`, `underwriting-copilot`, `finserv-copilot`, `fnol-voice-copilot`, `pack-studio-copilot`) pass the tar audit and are `<= 64 MiB`.


* Confirm zero remaining references to `build_claim_case`, `build_fnol_case`, `_NUM_KEYS`, `_BOOL_KEYS`, `_STR_KEYS`, or `_LIST_KEYS` in `packages/`, `mcp_tools/`, `packs/`, or `tests/`.
* Confirm zero edits to `agent_bundles/*/config.json`, `AGENTS.md`, `agents/*.md`, or `skills/*/SKILL.md` (only vendored `tools/` copies refreshed).