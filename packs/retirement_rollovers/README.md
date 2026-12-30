# Retirement rollovers (finserv demo)

Thinner ERISA / document-processing pack. Same intake sequence as claims and distributions.

| Case | Story | Route |
|---|---|---|
| **8001** | Direct rollover, missing spousal consent | `ErisaReview` / `ErisaReviewAgent` |
| **8002** | Complete direct rollover | `ProcessRollover` / `RolloverOpsAgent` |

## Bundle

`scripts/build_awc_bundles.py` copies this pack, including `fixtures/`, into `agent_bundles/finserv-copilot`. Intake is `intake_and_route` with `pack_id` `retirement_rollovers` and `entry_type` `rollover`. Do not set `PACK_ROOT`. Fixture reads do not open Trino, including `"iceberg-base"."agent_ops"`.

Check: a specialist calls `run_named_query` with `pack_id` `retirement_rollovers` and `op` `list`. The list must include `get_rollover_spine` and must not include `get_claim_spine`.

Labels: `get_rollover_spine`, `get_rollover_routing_signals`, `get_erisa_review_view`.

Sub-agent prompts are `agent_bundles/finserv-copilot/agents/`.

## Prompt (lead with 8001)

```text
Please process claim 8001.
```

Expect `next_step=ErisaReview`, `lane=ERISA`, `coworker=ERISA Review Agent`, `write=write_audit_event`, probe **R2.1**. The specialist calls `record_audit_event` for that write. The catalog still lists `write_audit_event` as `fixture_write` so a direct `execute()` returns fixture mode. `run_named_write` rejects the label.

After a playbook change, rebuild the bundle with `scripts/build_awc_bundles.py`. Do not point a claims chat at this pack.
