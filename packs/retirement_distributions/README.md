# Retirement distributions (finserv demo)

Classification and exception handling for plan distributions. Deterministic probes — not an LLM policy engine.

Live lake: `ddl/trino_iceberg/retirement_distributions_*.sql` for application tables. Shared operational tables: `ddl/trino_iceberg/01_agent_ops.sql`. Audit, evidence, document, and outbound-message rows use `pack_id` `retirement_distributions` and `entry_id` equal to the distribution request id. The bundle is `agent_bundles/finserv-copilot`. Its MCP server is `entry-ops-mcp`. Fixture JSON stays golden for `packages/entry-ops-core/tests/test_packs.py`.

| Case | Story | Route |
|---|---|---|
| **7001** | Termination, documents complete | `ProcessDistribution` / `DistributionOpsAgent` |
| **7002** | Hardship, substantiation missing | `RequestSubstantiation` / `ClientCommunicationsAgent` |
| **7003** | RMD underpaid | `RmdReview` / `RmdOpsAgent` |
| **7011** | Hardship, invalid Safe Harbor category (`VACATION`) | `HardshipCategoryReview` / `ExceptionQueueAgent` |
| **7012** | Hardship amount exceeds documented need | `ExcessAmountAudit` / `ExceptionQueueAgent` |
| **7013** | Hardship missing self-certification | `RequestSelfCertification` / `ClientCommunicationsAgent` |
| **7014** | QJSA plan, married, no spousal consent | `SpousalConsentValidation` / `ComplianceOpsAgent` |
| **7015** | Plan mandates loan exhaustion; capacity remains | `PlanLoanPrecheck` / `ExceptionQueueAgent` |
| **7016** | SECURE 2.0 emergency over $1,000 | `EmergencyLimitCapReview` / `ExceptionQueueAgent` |
| **7017** | Termination with active QDRO + pending court order | `LegalQdroReview` / `ComplianceOpsAgent` |

## Bundle

`scripts/build_awc_bundles.py` copies this pack into `agent_bundles/finserv-copilot`. Intake is `intake_and_route` with `pack_id` `retirement_distributions` and `entry_type` `distribution`. Do not set `PACK_ROOT`. Trino auth is `knox_jwt` and `trino_host` on `entry-ops-mcp`. The catalog database is `retirement_distributions`.

## Catalog labels

Read: `get_distribution_spine`, `get_distribution_routing_signals`, `get_distribution_exception_view`, `get_rmd_view`, `get_compliance_view`, `get_loan_summary_view`, `get_qdro_details_view`, `get_schema`.

Write: `promote_audit_run`, `begin_agent_audit_run`, `append_agent_audit_evidence`, `abandon_agent_audit_run`, `send_client_notice`. Audit inserts are `record_audit_event`, not a catalog label. Playbooks still say `write: write_audit_event`.

`entry_id` is `distribution_request.distribution_request_id` (seed **7001**, **7002**, **7003**, **7011–7017**). The catalog still names that field `claim_id`.

Check: a specialist calls `run_named_query` with `pack_id` `retirement_distributions` and `op` `list`. The list must include `get_distribution_spine` and must not include `get_claim_spine`.

Sub-agent prompts are `agent_bundles/finserv-copilot/agents/`.

## Prompt (lead with 7002)

```text
Please process claim 7002.
```

Expect `next_step=RequestSubstantiation`, `lane=CUSTOMER_REMEDIATION`, `coworker=Client Communications Agent`, `write=send_client_notice`, probe **R2.2**. Catalog notice copy lists medical bills and hardship attestation from `required_docs`. `send_client_notice` saves the letter on `"iceberg-base"."agent_ops".entry_document` and inserts `"iceberg-base"."agent_ops".outbound_message` with `purpose_code = 'REQUEST_SUBSTANTIATION'`.

```sql
SELECT message_id, purpose_code, channel_code, document_id, run_id
FROM "iceberg-base"."agent_ops".outbound_message
WHERE pack_id = 'retirement_distributions' AND entry_id = '7002'
ORDER BY created_at DESC
LIMIT 1;

SELECT document_id, doc_type, content_uri, sha256
FROM "iceberg-base"."agent_ops".entry_document
WHERE pack_id = 'retirement_distributions' AND entry_id = '7002' AND doc_type = 'letter'
ORDER BY created_at DESC
LIMIT 1;
```

The process turn saves the notice and does not open Canvas. To preview that draft:

```text
Show this in Canvas.
```

After a playbook change, rebuild the bundle with `scripts/build_awc_bundles.py`. Do not point this bundle at the claims pack.
