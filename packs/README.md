# Packs

Same control plane for every domain. On a process turn the orchestrator calls `intake_and_route` before it calls `task`. On claims and underwriting, a pure factual question about a named id calls `query_view_for_question` and does not route. CEL probes and the playbook decide the lane. The LLM does not decide hardship, RMD, ERISA, underwriting appetite, or whether to waive subrogation.

The server for all of them is `entry-ops-mcp`.

| Pack | Demo | Cases |
|---|---|---|
| [`claims/`](claims/), [`fnol/`](fnol/) | Auto claim and first notice | **401** live seed (case 8801 and recovery 8901) stays on the PD path once police and fault are on file; the offline stub (no case, net $425) asks `RequestSubroDecision`; **402** litigation; **403** closeout; **404** deny; **FNOL 88** record-only |
| [`retirement_distributions/`](retirement_distributions/) | Request classification + exception handling | **7001** clean termination → Distribution Ops; **7002** hardship missing substantiation → Client Communications (`send_client_notice`); **7003** RMD underpaid → RMD Ops; **7011–7017** hardship / ERISA / SECURE 2.0 / QDRO |
| [`retirement_rollovers/`](retirement_rollovers/) | Document processing / ERISA | **8001** missing spousal consent → ERISA Review; **8002** complete direct rollover → Rollover Ops |
| [`underwriting/`](underwriting/) | Submission appetite, inspection, referral, quote | **9100** prohibited NAICS → decline; **9101** OFAC → freeze; **9102** adverse loss history → decline; **9103** SIU → review; **9104** TIV `6000000`, FRAME, no survey → parallel P20 + P30; **9105** protection class `9` → facultative; **9106** TIV `25000001` → senior UW; **9107** no owner → assign, then quote |

## Bundles

`scripts/build_awc_bundles.py` copies each pack into the matching copilot bundle. Do not edit `agent_bundles/*/tools/`.

| Pack | Bundle | `pack_id` | `entry_type` |
|---|---|---|---|
| Claims | `agent_bundles/claims-copilot` | `claims` | `claim` |
| FNOL | `agent_bundles/claims-copilot` | `fnol` | `fnol` |
| Distributions | `agent_bundles/finserv-copilot` | `retirement_distributions` | `distribution` |
| Rollovers | `agent_bundles/finserv-copilot` | `retirement_rollovers` | `rollover` |
| Underwriting | `agent_bundles/underwriting-copilot` | `underwriting` | `submission` |

The orchestrator does not call `task` until `intake_and_route` or `record_checkpoint_and_route` has returned a `coworker` in the current turn. A `query_view_for_question` turn never calls `task`. Each specialist `description` is only that coworker string. A specialist that is missing `entry_id` or `next_step` stops and asks for intake. Loading a skill names the pack. It does not pick a subagent.

Audit rows go through `record_audit_event` (`allow`). `run_named_write` rejects `write_audit_event` and `append_agent_audit_event`. Playbooks still say `write: write_audit_event` as the route hint. Domain writes (`deny_claim`, `create_pd_task`, `promote_audit_run`, and the rest) stay on `run_named_write` (`ask`). On the claims bundle, `record_checkpoint_and_route` is `allow`. Underwriting and finserv keep that tool on `ask`.

When `subrogation_indicator` is true and no subrogation case exists, the waiver gates run before `R4.1`. Net under $1,000 with no answer stops at `R4.1a` `RequestSubroDecision`. A `WAIVE` under $1,000 goes to `R4.1b` `WaiveSubrogation`. A `PURSUE` under $1,000 without notes stops at `R4.1a_pursue_reason`. Net of $1,000 or more with no answer, any `PURSUE` at or above $1,000, or a `PURSUE` that already has notes, opens the case (`R4.1`). A `WAIVE` at or above $1,000 without a reason stops at `R4.1a_waive_reason`. The offline stub for claim **401** is that under-$1,000 gate. The live seed already has case **8801** and recovery **8901**, so a full seed still reaches PD review. `get_checkpoint_precedent` reads `packs/claims/precedents/` and is advisory. It does not change CEL. `scripts/compile_precedents.py` rebuilds those files from scrubbed JSONL.

Claims and FNOL use Trino schema `car_insurance_claims` for application tables. Distributions and underwriting use `retirement_distributions` and `underwriting`. Audit, evidence, checkpoints, precedents, documents, and outbound messages live in shared `"iceberg-base"."agent_ops"` and filter `pack_id` plus `entry_id`. Rollovers read `fixtures/` and do not open Trino. Catalog params still bind the case id as `claim_id`.

Primary customer prompt: intake **7002**. Probe/action chat prompts: [`docs/probe-action-tests.md`](../docs/probe-action-tests.md).

## What each directory and file is for

Each pack uses the same layout. Paths below are relative to `packs/<id>/` (for example `packs/retirement_distributions/`).

```text
packs/<id>/
  README.md                 # This pack’s cases and expected routes
  pack.yaml                 # Pack identity + schema/playbook paths
  exemplars.yaml            # Cosine NL triage texts + dispatch
  catalog/                  # entry-ops-mcp allow-list
  ontology/                 # Case field schema JSON
  playbook/                 # Probe order, CEL, next_step, coworker / write
  handlers/                 # Optional. Loaded only when catalog.yaml names it
  precedents/               # Optional compiled notes (claims). Advisory only
  fixtures/                 # Canned lake JSON (rollovers, and golden tests)
```

| Path | Purpose | Who reads it |
|---|---|---|
| `README.md` | Cases and expected routes | Humans |
| `pack.yaml` | Pack `id`, `entry_type`, intake labels, schema/playbook/exemplars, graph builder | `entry_ops_core.pack.load_pack` |
| `exemplars.yaml` | Unstructured phrases, `labels`, `dispatch`. Claims and underwriting also `view_qa_exemplars` | `pre_route_text` for notes with no id. `query_view_for_question` for claims/underwriting factual questions. Process turns with an id still go through `intake_and_route` |
| `catalog/catalog.yaml` | Allow-list. `package: fixtures` is the only special case. `handlers:` is an optional module path | `entry_ops_core.named_catalog.execute` |
| `ontology/*.json` | Case field schema (JSON, not Turtle) | The case builder |
| `playbook/playbook.yaml` | Probe CEL + actions (`step`, `agent`, `coworker`, `write`, `lane`) | `route_entry` |
| `precedents/<checkpoint_key>.md` | Reviewed Team Precedent. `.claims/` holds the citation sidecar | `get_checkpoint_precedent` |
| `fixtures/<label>/<id>.json` | Fake lake payload for that named query and case | Rollover catalog when `package` is `fixtures`. Other packs keep these as golden tests |

Sub-agent prompts are `agent_bundles/<bundle>/agents/`, not inside the pack. The build script does not copy a pack `agents/` directory.

### `pack.yaml` fields (short)

| Field | Meaning |
|---|---|
| `id` | Pack name (`claims`, `fnol`, `retirement_distributions`, `retirement_rollovers`, `underwriting`) |
| `entry_type` | Paired with `pack_id` on intake (`claim`, `fnol`, `distribution`, `rollover`, `submission`) |
| `case_id_param` | Still `claim_id` so catalog labels stay unchanged |
| `graph.builder` | `triangle` for claims, `fnol` for notices, `generic` for the other packs |
| `graph.case_class` | Label on the case JSON (`AutoClaim`, `DistributionRequest`, `RolloverRequest`) |
| `graph.literals` / `booleans` | Spine/signal JSON keys copied onto the case document (generic builder) |
| `catalog` | Label notes. Trino packs run through `entry-ops-mcp`. `package: fixtures` does not open Trino. |

### Fixture folders

Each subdirectory matches one catalog **label**. The filename is the case id.

**Distributions**

| Folder | Label | Role |
|---|---|---|
| `fixtures/get_distribution_spine/` | `get_distribution_spine` | Request status, type, plan, participant, requested amount |
| `fixtures/get_distribution_routing_signals/` | `get_distribution_routing_signals` | Hold flag, hardship/ERISA/RMD ingredients for CEL |
| `fixtures/get_distribution_exception_view/` | `get_distribution_exception_view` | Post-route view for Exception Queue (**7002**) |
| `fixtures/get_rmd_view/` | `get_rmd_view` | Post-route view for RMD Ops (**7003**) |
| `fixtures/get_compliance_view/` | `get_compliance_view` | QJSA / spousal consent (**7014**) |
| `fixtures/get_loan_summary_view/` | `get_loan_summary_view` | Plan loan capacity (**7015**) |
| `fixtures/get_qdro_details_view/` | `get_qdro_details_view` | QDRO holds and pending court orders (**7017**) |

**Rollovers**

| Folder | Label | Role |
|---|---|---|
| `fixtures/get_rollover_spine/` | `get_rollover_spine` | Rollover request spine |
| `fixtures/get_rollover_routing_signals/` | `get_rollover_routing_signals` | Spousal consent / missing-docs flags |
| `fixtures/get_erisa_review_view/` | `get_erisa_review_view` | Post-route view for ERISA Review (**8001**) |

`promote_audit_run` has no fixture file. Rollovers keep `write_audit_event` as `fixture_write: true` so a direct `execute()` returns `{ "ok": true, "fixture": true }` and does not open Trino. `run_named_write` still rejects that label. `record_audit_event` on a fixture pack returns `mode: fixture` without Trino.
