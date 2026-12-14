### Engineering Task (Final): Deterministic 2-Probe CEL Threshold-Exception Gates for Subrogation Decisions

#### Scope & Goal

Enforce subrogation rationale collection deterministically in CEL (`packs/claims/playbook/playbook.yaml`):

1. **Rule-aligned decisions require no extra reason:**
* `net_recoverable_amount < 1000` + `WAIVE` → proceeds directly to `R4.1b` (`WaiveSubrogation`) without asking for a reason.
* `net_recoverable_amount >= 1000` + `PURSUE` (or unanswered `""`) → proceeds directly to `R4.1` (`OpenSubrogationCase`) without asking for a reason.


2. **Counter-threshold overrides require a reason (`subro_override_reason`):**
* **`R4.1a_pursue_reason`:** `net_recoverable_amount < 1000` and `checkpoints.subro_waiver_approved == 'PURSUE'` without a rationale.
* **`R4.1a_waive_reason`:** `net_recoverable_amount >= 1000` and `checkpoints.subro_waiver_approved == 'WAIVE'` without a rationale.


3. **Single-turn bypass when rationale is supplied upfront (live Trino & `TRINO_STUB_MODE`):** Project `subro_decision_has_notes` (`bool`) from the latest `subro_waiver_approved` checkpoint row in both live routing signals and the stub checkpoint overlay so replying `PURSUE — <reason>` or `WAIVE — <reason>` upfront satisfies the override gate in one turn.

---

#### Workstream 1: Project `subro_decision_has_notes` in Core, Live Signals & Stub Overlay

1. **Project `subro_decision_has_notes` in `build_claim_case` (`packages/entry-ops-core/src/entry_ops_core/graph/case_json.py`):**
* Claims uses `build_claim_case` in `graph/case_json.py` (not `build_pack_case`), and `subro_decision_has_notes` is not in `_BOOL_KEYS`.
* Set `"subro_decision_has_notes": bool(signals.get("subro_decision_has_notes", False))` inside `build_claim_case` so it always defaults to `False` when omitted and never throws an undefined-identifier error in `eval_cel`.


2. **Compute `subro_decision_has_notes` in live signals (`mcp_tools/entry-ops-mcp/src/entry_ops_mcp/checkpoint_writer.py` & `get_claim_routing_signals`):**
* Update the latest-checkpoint query helper in `checkpoint_writer.py` to select `checkpoint_key, response_value, response_notes` where `rn = 1` (keeping `checkpoints` itself as `{checkpoint_key: response_value}` without `response_notes`).
* In `get_claim_routing_signals`, attach `"subro_decision_has_notes": bool((latest_notes.get("subro_waiver_approved") or "").strip())` to the signals dict.


3. **Set `subro_decision_has_notes` on the inner signals dict in the stub overlay (`mcp_tools/entry-ops-mcp/src/entry_ops_mcp/intake.py`):**
* `TRINO_STUB_MODE` intake loads a fixture envelope (`{"signals": {...}}`) and never calls `get_claim_routing_signals`; `normalize_signals_payload` returns `payload["signals"]` and drops any keys placed on the outer envelope.
* Inside `intake._merge_stub_checkpoints`, read the latest `subro_waiver_approved` record using **`get_checkpoint`** (which returns `response_notes`, whereas `get_latest_checkpoints` returns `response_value` only) and write `target["subro_decision_has_notes"] = bool((row.get("response_notes") or "").strip())` onto the **same inner `signals` dict** where `checkpoints` is written.



---

#### Workstream 2: Merge the 2 Threshold-Exception Probes & Actions (`packs/claims/playbook/playbook.yaml`)

1. **Update `priorities` in `packs/claims/playbook/playbook.yaml`:**
* Place `R4.1a_pursue_reason` and `R4.1a_waive_reason` immediately below `R4.1a` and **above both `R4.1b` and `R4.1**`:
```yaml
priorities:
  # ... existing higher-priority probes ...
  - R4.1a
  - R4.1a_pursue_reason
  - R4.1a_waive_reason
  - R4.1b
  - R4.1
  # ... remaining probes ...

```




2. **Merge into `probes` (do NOT replace existing probe maps or put `ASK_TRUE`/`ASK_FALSE` in trace fields):**
* Preserve all existing metadata keys (`form`, `title`, `when_true`, `when_false`) on `R4.1a` and `R4.1b` and keep the playbook's explicit `== true` / `== false` comparisons.
* On probes, `when_true` and `when_false` become the route trace `detail` string (action matching uses `when: ASK_TRUE` on the action entry). Use descriptive trace sentences for `when_true` and `when_false`:
* Update `probes.R4.1a.cel`:
```yaml
cel: "subrogation_indicator == true && has_subrogation_case == false && net_recoverable_amount < 1000 && checkpoints.subro_waiver_approved == ''"

```


* Add `probes.R4.1a_pursue_reason`:
```yaml
R4.1a_pursue_reason:
  form: ASK
  title: Request subrogation pursuit rationale below threshold
  cel: "subrogation_indicator == true && has_subrogation_case == false && net_recoverable_amount < 1000 && checkpoints.subro_waiver_approved == 'PURSUE' && subro_decision_has_notes == false && checkpoints.subro_override_reason == ''"
  when_true: "Net recoverable amount is under $1,000 and PURSUE was selected without a rationale; request pursuit reason."
  when_false: "No below-threshold pursuit rationale required."

```


* Add `probes.R4.1a_waive_reason`:
```yaml
R4.1a_waive_reason:
  form: ASK
  title: Request subrogation waiver rationale at or above threshold
  cel: "subrogation_indicator == true && has_subrogation_case == false && net_recoverable_amount >= 1000 && checkpoints.subro_waiver_approved == 'WAIVE' && subro_decision_has_notes == false && checkpoints.subro_override_reason == ''"
  when_true: "Net recoverable amount is $1,000 or more and WAIVE was selected without a rationale; request waiver reason."
  when_false: "No above-threshold waiver rationale required."

```


* Keep `probes.R4.1b` intact (`subrogation_indicator == true && has_subrogation_case == false && checkpoints.subro_waiver_approved == 'WAIVE'`).




3. **Merge into `actions` as YAML lists (`- when: ASK_TRUE`):**
* Preserve `lane: PD` and all existing keys on `R4.1a` and `R4.1b`, keeping `"under $1,000"` in `R4.1a.checkpoint_prompt`.
* Omit `allowed_values` on both `R4.1a_pursue_reason` and `R4.1a_waive_reason` so `get_allowed_checkpoints("claims")` stores `None` for `subro_override_reason` and `checkpoint_writer` accepts free text in `response_value`:
```yaml
actions:
  R4.1a:
    - when: ASK_TRUE
      step: RequestSubroDecision
      agent: SubrogationAgent
      coworker: Subrogation Agent
      lane: PD
      terminal: true
      checkpoint_key: subro_waiver_approved
      checkpoint_prompt: "Net recoverable amount is under $1,000. Review the figures above and choose whether to pursue subrogation (PURSUE) or waive it (WAIVE). Include a brief reason if choosing PURSUE."
      allowed_values: ["PURSUE", "WAIVE"]
      checkpoint_context_fields:
        - loss_date
        - paid_loss_amount
        - deductible_amount
        - adverse_fault_percent
        - fault_basis_code
        - net_recoverable_amount
  R4.1a_pursue_reason:
    - when: ASK_TRUE
      step: RequestSubroPursueReason
      agent: SubrogationAgent
      coworker: Subrogation Agent
      lane: PD
      terminal: true
      checkpoint_key: subro_override_reason
      checkpoint_prompt: "Net recoverable amount is under $1,000, which is below the standard pursuit threshold. Please provide a brief reason for pursuing subrogation (e.g., repeat adverse carrier, clear liability, policy precedent)."
      checkpoint_context_fields:
        - loss_date
        - paid_loss_amount
        - deductible_amount
        - adverse_fault_percent
        - fault_basis_code
        - net_recoverable_amount
  R4.1a_waive_reason:
    - when: ASK_TRUE
      step: RequestSubroWaiveReason
      agent: SubrogationAgent
      coworker: Subrogation Agent
      lane: PD
      terminal: true
      checkpoint_key: subro_override_reason
      checkpoint_prompt: "Net recoverable amount is $1,000 or more, which meets the standard pursuit threshold. Please provide a brief reason for waiving subrogation (e.g., uncollectible party, disputed liability, contractual waiver)."
      checkpoint_context_fields:
        - loss_date
        - paid_loss_amount
        - deductible_amount
        - adverse_fault_percent
        - fault_basis_code
        - net_recoverable_amount

```





---

#### Workstream 3: Non-Destructive Checkpoint Registration & Bundle Routing (`mcp_tools/entry-ops-mcp`, `agent_bundles/claims-copilot`)

1. **Split `record_checkpoint_and_route` annotation & allow in `claims-copilot`:**
* In `mcp_tools/entry-ops-mcp/src/entry_ops_mcp/server.py`, split `record_checkpoint_and_route` off the shared `destructive` dict onto its own annotations dict with `destructiveHint=False` (`readOnlyHint=False`, `idempotentHint=False`), leaving `run_named_write` on `destructiveHint=True`. Remove `"Requires approval."` from `record_checkpoint_and_route`'s docstring and remove `"Requires human approval."` from its description in `manifest.json`.
* In `agent_bundles/claims-copilot/config.json`, change `entry-ops-mcp__record_checkpoint_and_route` from `"ask"` to `"allow"` (keep `entry-ops-mcp__run_named_write` on `"ask"`, and leave `underwriting-copilot` and `finserv-copilot` `config.json` unchanged).


2. **Update `agent_bundles/claims-copilot/AGENTS.md` (Step 1 checkpoint reply & direct waiver overrides):**
* Keep Step 1 at the top of `AGENTS.md` (ahead of `pre_route_text` cosine routing and new-entry `intake_and_route`), with the explicit guards:
* Always pass `pack_id="claims"` and `entry_type="claim"` on every `record_checkpoint_and_route` call.
* Never call `record_checkpoint_and_route` twice, never follow it with `intake_and_route`, and never call `pre_route_text` or start a new entry on a checkpoint reply.


* Handle checkpoint replies and explicit waiver commands as follows:
* **When `checkpoint_key == "subro_waiver_approved"`:** Normalize `response_value` to exact `"PURSUE"` or `"WAIVE"`, pass any rationale the user provided verbatim in `response_notes` (or `""` if none), call `record_checkpoint_and_route` once with `pack_id="claims"`, `entry_type="claim"`, the prior `entry_id`, and forwarded `run_id`, then delegate the returned route to `coworker` (`Subrogation Agent`—which raises `RequestSubroPursueReason` / `RequestSubroWaiveReason` if a counter-threshold reason is still needed, or executes `WaiveSubrogation` / `OpenSubrogationCase` immediately).
* **When `checkpoint_key == "subro_override_reason"`:** Pass the user's free-text reason in **both** `response_value` and `response_notes` (notes alone leave `checkpoints.subro_override_reason == ''` so the gate would stay open, while `response_notes` feeds Stage 3 precedent compilation), call `record_checkpoint_and_route` once with `pack_id="claims"`, `entry_type="claim"`, the prior `entry_id`, and forwarded `run_id`, then delegate the resulting `R4.1` (`OpenSubrogationCase`) or `R4.1b` (`WaiveSubrogation`) route to `Subrogation Agent`.
* **Direct waiver instruction (when no gate was open, e.g., *"Waive subrogation on claim 405"* or *"Waive subrogation on claim 405 — contractual waiver"*):** Call `record_checkpoint_and_route(pack_id="claims", entry_type="claim", entry_id=..., checkpoint_key="subro_waiver_approved", response_value="WAIVE", response_notes=<reason or "">)` once, then dispatch the returned route to `Subrogation Agent` (so `R4.1a_waive_reason` deterministically enforces a reason after the write if `net_recoverable_amount >= 1000` and no reason was given).




3. **Ensure `agent_bundles/claims-copilot/agents/subrogation-agent.md` handles all `RequestSubro*` gates first:**
* Verify the `checkpoint_prompt` gate branch runs first for any `RequestSubro*` step (`RequestSubroDecision`, `RequestSubroPursueReason`, `RequestSubroWaiveReason`), queries `get_subrogation_view`, calls `get_checkpoint_precedent(pack_id="claims", checkpoint_key="subro_waiver_approved")` when on `subro_waiver_approved`, displays the six `checkpoint_context` figures + `checkpoint_prompt`, and stops without calling `record_audit_event`.



---

#### Workstream 4: Verification & Bundle Rebuild

Run and report exact pass/fail counts for:

1. **`packages/entry-ops-core` pytest suite:**
* Verify `build_claim_case` defaults `subro_decision_has_notes` to `False` when omitted and coerces truthy values to `bool`.
* Cover all threshold-exception matrix cells:
1. `net_recoverable_amount < 1000` + `WAIVE` (no notes) → routes directly to `R4.1b` (`WaiveSubrogation`).
2. `net_recoverable_amount < 1000` + `PURSUE` (`subro_decision_has_notes=False`, `subro_override_reason=""`) → fires `R4.1a_pursue_reason` (`RequestSubroPursueReason`), then providing `subro_override_reason` → routes to `R4.1` (`OpenSubrogationCase`).
3. `net_recoverable_amount < 1000` + `PURSUE` (`subro_decision_has_notes=True`) → bypasses `R4.1a_pursue_reason` and routes directly to `R4.1` (`OpenSubrogationCase`).
4. `net_recoverable_amount >= 1000` + unanswered `""` → falls through directly to `R4.1` (`OpenSubrogationCase`).
5. `net_recoverable_amount >= 1000` + `WAIVE` (`subro_decision_has_notes=False`, `subro_override_reason=""`) → fires `R4.1a_waive_reason` (`RequestSubroWaiveReason`), then providing `subro_override_reason` (or `subro_decision_has_notes=True`) → routes to `R4.1b` (`WaiveSubrogation`).




2. **`mcp_tools/entry-ops-mcp` pytest suite:**
* Update `test_waive_then_pursue_reroutes_without_notes_on_the_case` (where Claim `401` has `net_recoverable_amount = 425`): assert `WAIVE` still routes to `WaiveSubrogation`, `PURSUE` with no notes now routes to `RequestSubroPursueReason`, and recording `subro_override_reason` (or `PURSUE` with upfront `response_notes` in `TRINO_STUB_MODE`) routes to `OpenSubrogationCase`.
* Assert `record_checkpoint_and_route` has `destructiveHint is False` (and `run_named_write` keeps `destructiveHint is True`).
* Assert `get_claim_routing_signals` (live query rows) and `intake._merge_stub_checkpoints` (inner `signals` dict via `get_checkpoint`) both set `subro_decision_has_notes=True` when `subro_waiver_approved` has non-empty `response_notes` and `False` when blank/absent.


3. **`tests/test_compile_precedents.py` & `tests/test_trino_ddl.py`:** Both pass (`2 passed` each).
4. **`scripts/build_awc_bundles.py`:** Rebuilds `claims-copilot.tar.gz`, `underwriting-copilot.tar.gz`, and `finserv-copilot.tar.gz` cleanly (`<= 64 MiB`, clean tar audit).