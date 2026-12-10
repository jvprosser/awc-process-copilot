# Finserv pattern-pack — status

**Current:** distributions and rollovers run through `entry-ops-mcp`, same as claims and underwriting. The CrewAI Studio tools, `mcp_forks/`, and the separate finserv MCP server are gone.

The bundle is `agent_bundles/finserv-copilot`. Intake is `intake_and_route`.

| `pack_id` | `entry_type` | Lake |
|---|---|---|
| `retirement_distributions` | `distribution` | Trino schema `retirement_distributions`. DDL: `ddl/trino_iceberg/retirement_distributions_*.sql` |
| `retirement_rollovers` | `rollover` | Fixture JSON under `packs/retirement_rollovers/fixtures/`. No Trino |

## Where the code lives

| Piece | Location |
|---|---|
| Pack loader | `packages/entry-ops-core/src/entry_ops_core/pack.py` |
| Paths | `packages/entry-ops-core/src/entry_ops_core/paths.py` and `entry.py` (`resolve_pack`) |
| Generic graph | `packages/entry-ops-core/src/entry_ops_core/graph/build_case_graph.py` |
| Claims graph | `packages/entry-ops-core/src/entry_ops_core/graph/build_claim_graph.py` |
| Validate / route | `validate_graph.py`, `route_claim.py` |
| Cosine | `packages/entry-ops-core/src/entry_ops_core/pre_router/route_text.py` |
| Catalog execution | `packages/entry-ops-core/src/entry_ops_core/named_catalog.py` |
| Distribution handlers | `mcp_tools/entry-ops-mcp/src/iceberg_mcp_server_finserv/tools/` |
| Allow-list | `packs/<id>/catalog/catalog.yaml` |

Sub-agent prompts are `agent_bundles/finserv-copilot/agents/`. The orchestrator prompt is that bundle's `AGENTS.md`.

## Expected routes

| Case | Expected route |
|---|---|
| **7001** | `ProcessDistribution` / `DistributionOpsAgent` |
| **7002** | `RequestSubstantiation` / `ClientCommunicationsAgent` |
| **7003** | `RmdReview` / `RmdOpsAgent` |
| **8001** | `ErisaReview` / `ErisaReviewAgent` |
| **8002** | `ProcessRollover` / `RolloverOpsAgent` |

Lead prompt: `Please process claim 7002.` with `pack_id` `retirement_distributions`.

## Tests

```bash
cd packages/entry-ops-core && python -m pytest tests/test_packs.py -q
cd mcp_tools/entry-ops-mcp && python -m pytest tests-iceberg-mcp-server-finserv -q
```

## Related docs

- [`docs/finserv-pattern-pack.md`](finserv-pattern-pack.md)
- [`docs/architecture.md`](architecture.md)
- [`packs/README.md`](../packs/README.md)
