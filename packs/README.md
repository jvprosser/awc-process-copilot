# Packs

Same control plane as car-insurance claims. The orchestrator calls `intake_and_route`. CEL probes and the playbook decide the lane. The LLM does not decide hardship, RMD, ERISA, or underwriting appetite.

Claims and FNOL live in `packs/claims/` and `packs/fnol/`. This page covers the other packs. The server for all of them is `entry-ops-mcp`.

| Pack | Demo | Cases |
|---|---|---|
| [`retirement_distributions/`](retirement_distributions/) | Request classification + exception handling | **7001** clean termination → Distribution Ops; **7002** hardship missing substantiation → Client Communications (`send_client_notice`); **7003** RMD underpaid → RMD Ops; **7011–7017** hardship / ERISA / SECURE 2.0 / QDRO |
| [`retirement_rollovers/`](retirement_rollovers/) | Document processing / ERISA | **8001** missing spousal consent → ERISA Review; **8002** complete direct rollover → Rollover Ops |
| [`underwriting/`](underwriting/) | Submission appetite, inspection, referral, quote | **9100** prohibited class → decline; **9101** TIV `2000001` → inspection; **9103** TIV `1999999` → straight-through quote; **9102** survey, then flood referral after inspection |

## Bundles

`scripts/build_awc_bundles.py` copies each pack into the matching copilot bundle. Do not edit `agent_bundles/*/tools/`.

| Pack | Bundle | `pack_id` |
|---|---|---|
| Distributions | `agent_bundles/finserv-copilot` | `retirement_distributions` |
| Rollovers | `agent_bundles/finserv-copilot` | `retirement_rollovers` |
| Underwriting | `agent_bundles/underwriting-copilot` | `underwriting` |

Distributions and underwriting use Trino (`retirement_distributions`, `underwriting`). Rollovers read `fixtures/` and do not open Trino. The catalog `claim_id` for a submission is the numeric id (`9200`).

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
  fixtures/                 # Canned lake JSON (rollovers, and golden tests)
```

| Path | Purpose | Who reads it |
|---|---|---|
| `README.md` | Cases and expected routes | Humans |
| `pack.yaml` | Pack `id`, paths to schema/playbook/exemplars, `graph.builder: generic`, JSON field lists | `entry_ops_core.pack.load_pack` |
| `exemplars.yaml` | Unstructured phrases, `labels`, `dispatch` | `pre_route_text`. Advisory only; an entry id still goes through `intake_and_route` |
| `catalog/catalog.yaml` | Allow-list (`package` selects finserv, underwriting, or fixtures) | `entry_ops_core.named_catalog.execute` |
| `ontology/*.json` | Case field schema (JSON, not Turtle) | The case builder |
| `playbook/playbook.yaml` | Probe CEL + actions (`step`, `agent`, `coworker`, `write`, `lane`) | `route_entry` |
| `fixtures/<label>/<id>.json` | Fake lake payload for that named query and case | Rollover catalog when `package` is `fixtures`. Distributions and underwriting keep these as golden tests |

Sub-agent prompts are `agent_bundles/<bundle>/agents/`, not inside the pack. The build script does not copy a pack `agents/` directory.

### `pack.yaml` fields (short)

| Field | Meaning |
|---|---|
| `id` | Pack name (`retirement_distributions`, `retirement_rollovers`) |
| `case_id_param` | Still `claim_id` so catalog labels stay unchanged |
| `graph.builder` | `generic` → `build_case_graph`; claims 402 uses the triangle builder instead |
| `graph.case_class` | Label on the case JSON (`DistributionRequest`, `RolloverRequest`) |
| `graph.literals` / `booleans` | Spine/signal JSON keys copied onto the case document |
| `catalog` | Label notes. Distributions and underwriting run through `entry-ops-mcp` against Trino. Fixture dirs remain golden for tests. |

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

Writes (`write_audit_event`, `promote_audit_run`) have no fixture files. A rollover `fixture_write` label returns `{ "ok": true, "fixture": true }` and does not open Trino.
