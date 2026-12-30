# Underwriting (submission routing)

Same control plane as claims and retirement distributions. The playbook decides whether to decline, order an inspection, refer to a senior underwriter, issue an indicative quote, or wait for a human. The LLM does not invent appetite or price.

`intake_and_route` uses `pack_id` `underwriting` and `entry_type` `submission`. `entry_id` is the numeric submission id (`9200`). A pure factual question about a named submission, such as `Does submission 9104 have a risk engineering survey on file?`, calls `query_view_for_question` and does not route. Process, triage, and next-step turns still call `intake_and_route`.

Live lake: `ddl/trino_iceberg/underwriting_iceberg.sql` and `ddl/trino_iceberg/underwriting_seed_data.sql` for application tables. Shared operational tables: `ddl/trino_iceberg/01_agent_ops.sql`. Audit, checkpoint, and document rows use `pack_id` `underwriting` and `entry_id` equal to the submission id. The bundle is `agent_bundles/underwriting-copilot`. Its MCP server is `entry-ops-mcp`. Fixture JSON stays golden for `packages/entry-ops-core/tests/test_underwriting_pack.py`.

| Case | Story | Route |
|---|---|---|
| **9100** | NAICS `325120` | `DECLINE_UNINSURABLE_CLASS` / `Underwriting Intake Specialist` (P00) |
| **9101** | OFAC match | `HOLD_COMPLIANCE_FREEZE` / `Underwriting Review Agent` (P01) |
| **9102** | 3 property losses in 36 months | `DECLINE_ADVERSE_LOSS_HISTORY` / `Underwriting Intake Specialist` (P02) |
| **9103** | SIU score `90` | `REFER_TO_SPECIAL_INVESTIGATIONS` / `Underwriting Review Agent` (P10) |
| **9104** | TIV `6000000`, no survey | `ORDER_RISK_ENGINEERING_SURVEY` / `Risk Engineering Specialist` (P20) |
| **9105** | Protection class `9` | `REFER_PROPERTY_FACULTATIVE_DESK` / `Senior Underwriter` (P31) |
| **9106** | TIV `25000001`, survey on file | `REFER_SENIOR_PROPERTY_UW` / `Senior Underwriter` (P30) |
| **9107** | Clean file, no owner | `AssignUnderwriter`. After party 14 is assigned, the same prompt quotes (P40) |

Quote premium is computed in the catalog (cents per $100 of TIV): tier A `15`, B `25`, C `40`, anything else `STANDARD` at `30`. `premium_cents = total_insured_value * rate // 100`. **9103** (tier B) is `499999` cents. The agent does not pass a premium.

## Bundle

`scripts/build_awc_bundles.py` copies this pack into `agent_bundles/underwriting-copilot/tools/entry-ops-mcp/packs/underwriting/`. Trino auth is `knox_jwt` and `trino_host` on that server. Do not set `PACK_ROOT`.

Check: a specialist calls `run_named_query` with `pack_id` `underwriting` and `op` `list`. The list must include `get_submission_spine` and must not include `get_claim_spine`.

Sub-agent prompts are `agent_bundles/underwriting-copilot/agents/`. Decline letters use `save_entry_artifact` with `user_requested`.

## Prompt

```text
Please evaluate submission 9104.
```

Expect `ORDER_RISK_ENGINEERING_SURVEY`, `Risk Engineering Specialist`, `write_data_enrichment_request`.

After the survey is on file, flip the lake row and send the same sentence again:

```sql
UPDATE underwriting.property_risk_scores
SET has_survey_on_file = TRUE,
    survey_age_months = 12
WHERE submission_id = 9104;
```

TIV stays at `6000000`, so the next chat is `REFER_SENIOR_PROPERTY_UW` / `Senior Underwriter` / `write_referral_queue`.

## Assignment

Party **14** (Riley Cho) is the current `UNDERWRITER` on **9100** through **9106**. **9107** has no role, so evaluation stops at `AssignUnderwriter` (no coworker; the agent does not pick a person). Insert the role, then send the same sentence again:

```sql
INSERT INTO TABLE underwriting.submission_party_role
SELECT 'SPR-9107' AS submission_party_role_id,
       CAST(9107 AS BIGINT) AS submission_id,
       CAST(14 AS BIGINT) AS party_id,
       'UNDERWRITER' AS role_type_code,
       CAST('2026-11-04 11:00:00' AS TIMESTAMP) AS assigned_at,
       CAST(NULL AS TIMESTAMP) AS unassigned_at,
       TRUE AS is_current_assignment,
       CAST('2026-11-04 11:00:00' AS TIMESTAMP) AS created_at;
```

Expect `EXECUTE_AUTOMATED_BIND_AND_QUOTE`. A prohibited NAICS still declines with no owner (P00 before U0).

Open queue (DECLINED and QUOTED omitted):

```text
What are my current open submissions?
```

Expect **9100** through **9106** for party 14.
