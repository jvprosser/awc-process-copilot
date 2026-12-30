# Finserv pattern packs

Retirement distributions and rollovers use the same control plane as claims. The orchestrator calls `intake_and_route` for a named id. These packs have no `view_qa_exemplars`, so `query_view_for_question` returns `supported: false`. The playbook chooses the lane. A specialist calls `run_named_query` and `run_named_write`.

The server is `entry-ops-mcp` for every pack. Distributions use Trino schema `retirement_distributions` for application tables. Audit, evidence, checkpoints, documents, and outbound messages live in shared `"iceberg-base"."agent_ops"` with `pack_id` `retirement_distributions`. Rollovers are `package: fixtures` and do not open Trino. The bundle is `agent_bundles/finserv-copilot`.

Control-plane architecture: [`architecture.md`](architecture.md). Pack layout: [`packs/README.md`](../packs/README.md).

## What stays the same

- The orchestrator does not call `run_named_query` or `run_named_write`.
- `intake_and_route` reads spine and signals, builds the case, validates it, and routes it. The model does not see the lake rows.
- After the route, the orchestrator calls `task` once for the sub-agent filename. If `coworker` is omitted and no checkpoint is open, it replies with `routing_summary`.
- CEL probes and the Git playbook are authoritative. Cosine is NL triage only.

## What a pack replaces

A pack is a directory under `packs/`. File-by-file legend: [`packs/README.md`](../packs/README.md#what-each-directory-and-file-is-for).

- Schema JSON (`ontology/`, `pack.yaml`)
- YAML playbook with CEL probes (`playbook/`)
- Catalog allow-list (`catalog/catalog.yaml`)
- Fixture JSON for named reads (`fixtures/`) — canned lake payloads, not routing rules
- Cosine `exemplars.yaml`

`entry_id` is still passed in the claim-shaped `claim_id` field where the catalog requires it.

## Demo packs

- **Distributions** — classification and exceptions (hardship substantiation, RMD, hold/AML). `pack_id` `retirement_distributions`.
- **Rollovers** — ERISA / document completeness (spousal consent). `pack_id` `retirement_rollovers`.

Claims and FNOL stay in `packs/claims/` and `packs/fnol/`, served by `agent_bundles/claims-copilot`.

## Runtime env

| Variable | Role |
|---|---|
| `TRINO_HOST`, `KNOX_JWT` / `TRINO_JWT` | Trino connection on `entry-ops-mcp`. Catalog defaults to `iceberg-base`. |
| `ENTRY_PACKS_ROOT` | Optional override for the `packs/` tree. The bundle build copies each bundle's packs into the tool directory. |
| `ENTRY_SESSION_DIR` | Per-run case JSON and letter or SMS artifacts. |

Do not set `PACK_ROOT`. Rollover fixtures are read from the pack directory the catalog file lives in.
