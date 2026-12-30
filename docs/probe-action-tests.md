# Probe / action test prompts

One chat per playbook **probe → action** pair. Chat the **orchestrator** as a claims handler: one sentence and a claim id. Do not mention tools, catalog labels, `run_id`, or probe ids. The orchestrator calls `task` only after `intake_and_route` or `record_checkpoint_and_route` returns a `coworker`. The specialist prompt owns the write. A playbook `write` of `write_audit_event` is the tool `record_audit_event`. Domain writes stay on `run_named_write`. Pass = intake returns the expected `next_step`, `agent_role`, `coworker`, `write`, `routing_summary`, and `checks`. Probe ids remain in `reason_probe_ids` for audit.

First-match-wins: a later probe only fires if every earlier action’s `when` failed. You cannot test `R1.4` on claim **402**; litigation (`R1.2b` discovery aging) wins first.

Specialist work runs only if that playbook `coworker` has a file under `agent_bundles/claims-copilot/agents/`. Otherwise the orchestrator replies with `routing_summary` (`SiuAgent`, `SettlementAgent`, `DataQualityAgent`, and `HumanReviewOrWait` have no sub-agent). `HumanCitationReview` maps to `human-review-agent`; deny steps map to `deny-agent`.

Citation is **not** auto-deny. Narrative is **not** a YAML probe. `R6.1` is the coded unlawful-operation exclusion (impairment or license `SUSPENDED`/`REVOKED`/`UNLICENSED`).

## Handler chats

| Intent | Say |
|---|---|
| Status only | `What's the status of claim <ID>?` |
| Has an SMS been sent | `Has an SMS been sent for claim <ID>?` |
| Do the next work | `Please process claim <ID>.` |
| FNOL notice | `Please process FNOL 88.` |
| My open claims | `What are my current open claims?` |
| Draft the recommended letter | `Please write the recommended letter for claim <ID>.` |
| Preview the saved draft in Canvas | `Show this in Canvas.` |

Offline: `cd packages/entry-ops-core && pytest tests/test_route_claim.py tests/test_packs.py`.

---

## Claims (`playbook/playbook.yaml`)

Bundle: `agent_bundles/claims-copilot`. Playbook and schema: `packs/claims/` and `packs/fnol/`. Proven e2e: **402** (Litigation), **403** (Closeout). Live seed **401** is the PD path and already has subrogation case **8801** and recovery **8901**. The offline stub for **401** has no case and net recoverable $425, so it asks the waiver gate. Seed **404** is deny (`PA-1003`). Seed **FNOL 88** is RECORD_ONLY STP. Repeatable PD demo: [pd-path-demo.md](pd-path-demo.md). Repeatable DENIED demo: [deny-path-demo.md](deny-path-demo.md). Repeatable FNOL demo: [fnol-path-demo.md](fnol-path-demo.md). Snapshot-by-snapshot PD path (case JSON → `next_step`): [architecture.md — typical PD path](architecture.md#typical-pd-path-separate-calls).

| Probe | When | `next_step` / `agent_role` / lane | How to fire | Studio id |
|---|---|---|---|---|
| F0 | ASK_TRUE already triaged | `FnolAlreadyTriaged` / `FnolAgent` / FNOL | `triage_status_code` not OPEN | pytest `test_route_fnol_already_converted` |
| F1 | ASK_TRUE policy not in force | `DenyFnolNoCoverage` / `DenyAgent` / DENY | FNOL policy LAPSED/CANCELLED/EXPIRED or DOL outside term | pytest `test_route_fnol_lapsed_denies` |
| F2 | ASK_TRUE injury or third-party vehicle | `ConvertFnolToClaim` / `FnolAgent` / FNOL | `has_injury` or `has_third_party_vehicle` | pytest `test_route_fnol_injury_converts` |
| F3 | ASK_TRUE unlisted asset or uncovered peril | `DenyFnolExcludedPeril` / `DenyAgent` / DENY | `vehicle_listed_on_policy` false or `peril_covered` false | inject flags |
| F4 | ASK_TRUE unlisted insured operator | `FnolAdjusterReview` / `HumanReviewAgent` / GENERAL | `has_unlisted_insured_operator` | inject flag |
| F5 | ASK_TRUE loss > deductible | `ConvertFnolToClaim` / `FnolAgent` / FNOL | estimated 1500 vs deductible 1000 | pytest `test_route_fnol_over_deductible_converts` |
| F4b | ASK_TRUE 60–110% of deductible | `FnolAdjusterReview` / `HumanReviewAgent` / GENERAL | estimated 800 vs deductible 1000 | pytest `test_route_fnol_grey_band_human_review` |
| F6 | ASK_TRUE STP record-only | `ConvertFnolToIncidentOnly` / `FnolAgent` / FNOL | seed **88** garage scrape | pytest `test_route_fnol_88_incident_only`; live **FNOL 88** |
| F7 | ASK_TRUE leftover FNOL | `FnolAdjusterReview` / `HumanReviewAgent` / GENERAL | open notice, no earlier F* | opt-in missing / other boundary |
| R0.1 | ASK_FALSE | `FixDataQuality` / `DataQualityAgent` / DATA_QUALITY | Graph has no `AutoClaim` at the claim IRI (builder usually prevents this) | none |
| R0.4 | ASK_FALSE | `FixDataQuality` / `DataQualityAgent` / DATA_QUALITY | Claim exists but triangle broken (no policy↔vehicle) | none |
| R1.1 | ASK_TRUE `claim_status_code == "CLOSED"` | `CloseoutAudit` / `CloseoutAgent` / CLOSEOUT | Status CLOSED | **403** |
| R1.1d | ASK_TRUE `claim_status_code == "DENIED"` | `DenyAudit` / `DenyAgent` / DENY | Status DENIED; letter on request; no `deny_claim` | pytest `test_route_denied_terminal`; live **404** after a deny write |
| R5.2 | ASK_TRUE | `HumanCitationReview` / `HumanReviewAgent` / GENERAL | Insured operator `was_cited_indicator`; do not use police `citation_issued_indicator` | pytest `test_route_insured_cited_human_review`; live **401** flip only |
| R6.1 | ASK_TRUE | `DenyUnlawfulOperation` / `DenyAgent` / DENY | Insured impairment or license SUSPENDED/REVOKED/UNLICENSED | pytest `test_route_unlawful_operation_deny`; live **404** flip only |
| R6.2 | ASK_TRUE | `DenyExcludedDriver` / `DenyAgent` / DENY | Insured operator excluded or unlisted (skip PERMISSIVE_USER) | pytest `test_route_excluded_operator_deny`; live **404** / `PA-1003` flip only |
| R6.3 | ASK_TRUE | `DenyLapsedPolicy` / `DenyAgent` / DENY | Policy LAPSED/CANCELLED/EXPIRED, loss outside term, or cancellation ≤ loss | pytest `test_route_lapsed_policy_deny`; live **404** / `PA-1003` flip only |
| R1.2a | ASK_TRUE | `CompleteLitigationFile` / `LitigationAgent` / LITIGATION | Litigated claim missing docket or both counsel ids | pytest `test_route_litigation` |
| R1.2b | ASK_TRUE | `EscalateDiscovery` / `LitigationAgent` / LITIGATION | IN_DISCOVERY, closed_date null, filed_date > 90 days | **402** |
| R1.2 | ASK_TRUE | `LitigationSupport` / `LitigationAgent` / LITIGATION | Remaining litigation (file complete, not aging); `letter_on_request`; draft via `save_entry_artifact` only when the user asks | pytest `test_route_litigation_support_letter`; email smoke **402** (skip intake, ask to write) |
| R5.1 | ASK_TRUE | `SiuInvestigation` / `SiuAgent` / SIU | SIU / fraud suspected | pytest `test_route_siu_suspected` |
| R2.3 | ASK_TRUE | `AssignAdjuster` / `DataQualityAgent` / DATA_QUALITY | No ADJUSTER party role | none |
| R2.0 | ASK_TRUE | `CollectIncidentReportNumber` / `PdClaimsAgent` / PD | No police, no incident number, no collect SMS | pytest `test_route_collect_incident_report_number`; live **401** A0 |
| R2.0b | ASK_TRUE | `WaitForIncidentNumber` / `PdClaimsAgent` / PD | No police, no incident number, collect SMS already sent | pytest `test_route_wait_for_incident_number_after_sms`; live **401** A0b |
| R2.1 | ASK_TRUE | `RequestPoliceReport` / `PdClaimsAgent` / PD | No police report; earlier probes miss | pytest `test_route_missing_police_report` |
| R2.2 | ASK_TRUE | `DetermineFault` / `PdClaimsAgent` / PD | Police present, no fault determination | pytest `test_route_determine_fault` |
| R2.5 | ASK_TRUE | `CaptureInjuryDetails` / `BiClaimsAgent` / BI | BI_LIABILITY coverage, no injury | none |
| R3.2 | ASK_TRUE | `FollowUpOffer` / `SettlementAgent` / GENERAL | Unresolved (EXTENDED) offer | pytest `test_route_unresolved_offer` |
| R3.4 | ASK_TRUE | `IssuePayment` / `SettlementAgent` / GENERAL | ACCEPTED offer, no payment | none |
| R4.1a | ASK_TRUE | `RequestSubroDecision` / `SubrogationAgent` / PD | Subro indicator, no case, net under $1,000, `subro_waiver_approved` empty | pytest `test_route_subro_waiver_gate_asks_then_waives_or_opens`; stub `test_claim_401_asks_for_the_subro_gate` |
| R4.1a_pursue_reason | ASK_TRUE | `RequestSubroPursueReason` / `SubrogationAgent` / PD | Net under $1,000, `PURSUE`, no notes, `subro_override_reason` empty | pytest `test_subro_threshold_exception_matrix` |
| R4.1a_waive_reason | ASK_TRUE | `RequestSubroWaiveReason` / `SubrogationAgent` / PD | Net $1,000 or more, `WAIVE`, no notes, `subro_override_reason` empty | pytest `test_subro_threshold_exception_matrix` |
| R4.1b | ASK_TRUE | `WaiveSubrogation` / `SubrogationAgent` / PD | `WAIVE` after the reason gate misses (under $1,000, or a reason already on file) | pytest `test_route_subro_waiver_gate_asks_then_waives_or_opens` |
| R4.1 | ASK_TRUE | `OpenSubrogationCase` / `SubrogationAgent` / PD | Subro indicator, no case, and the waiver gates miss (net $1,000 or more unanswered, or `PURSUE` with notes or an override reason) | pytest `test_route_subrogation_gap` |
| R4.3 | ASK_TRUE | `PursueSubrogationRecovery` / `SubrogationAgent` / PD | Open/negotiating/demanded subro case, no recovery | none |
| R1.3 | ASK_TRUE | `BiClaimsReview` / `BiClaimsAgent` / BI | Injury or BI_LIABILITY; no earlier hit | none |
| R1.4 | ASK_TRUE | `PdClaimsReview` / `PdClaimsAgent` / PD | COLLISION/COMPREHENSIVE; no earlier hit | pytest `test_route_pd_lane`; live **401** with case 8801 and recovery 8901 |
| default | no match | `HumanReviewOrWait` / `HumanReviewAgent` / GENERAL | Survives all probes (no PD/BI coverage, no gaps/flags) | none |

### R0.1 ASK_FALSE — FixDataQuality

```text
What's the status of claim 999001?
```

Expect `FixDataQuality` / `DataQualityAgent` (R0.1). Only passes if the session graph has no `ex:AutoClaim` at that IRI. A successful `build_claim_graph` usually makes R0.1 true.

### R0.4 ASK_FALSE — FixDataQuality (triangle)

```text
What's the status of claim 999004?
```

Expect `FixDataQuality` / `DataQualityAgent` (R0.4). Needs a claim row whose spine omits policy or vehicle (or `policy_covers_vehicle` false) so the triangle ASK is false while R0.1 is true.

### R1.1 ASK_TRUE CLOSED — CloseoutAudit (403)

```text
Please process claim 403.
```

Expect `CloseoutAudit` / `CloseoutAgent` (R1.1), then audit write + promote.

### R1.1d ASK_TRUE DENIED — DenyAudit

Offline: `pytest tests/test_route_claim.py::test_route_denied_terminal`.

Live: after an R6.* deny write on **404**, chat again. Expect `DenyAudit` / `DenyAgent` (no second status UPDATE). Full runbook: [deny-path-demo.md](deny-path-demo.md). Restore **404** to OPEN afterward.

```text
Please process claim 404.
```

### R5.2 ASK_TRUE — HumanCitationReview (401 smoke)

Insured `loss_driver.was_cited_indicator` only. Do **not** set police `citation_issued_indicator` (seed 401 is already true for adverse speeding).

```sql
-- 401 only. Restore after.
UPDATE "iceberg-base"."car_insurance_claims".loss_driver
SET was_cited_indicator = TRUE
WHERE claim_id = 401 AND driver_role_code = 'INSURED_OPERATOR';
```

```text
Please process claim 401.
```

Expect `HumanCitationReview` / `HumanReviewAgent` (R5.2). Status stays OPEN. Do not deny. Restore: `was_cited_indicator = FALSE` for that 401 insured operator row.

### R6.1 ASK_TRUE — DenyUnlawfulOperation (404 smoke)

```sql
-- 404 only. Rewrite the row (do not UPDATE). Restore after. Do not flip 401/402/403.
DELETE FROM "iceberg-base"."car_insurance_claims".loss_driver
WHERE claim_id = 404 AND driver_role_code = 'INSURED_OPERATOR';
INSERT INTO "iceberg-base"."car_insurance_claims".loss_driver
SELECT CAST(5204 AS BIGINT), CAST(303 AS BIGINT), CAST(501 AS BIGINT),
       CAST(404 AS BIGINT), CAST(204 AS BIGINT), 'INSURED_OPERATOR',
       FALSE, TRUE, TIMESTAMP '2025-07-08 22:10:00.000000';
```

```text
Please process claim 404.
```

Expect `DenyUnlawfulOperation` / `DenyAgent` (R6.1) and `claim_status_code=DENIED`. Full runbook: [deny-path-demo.md](deny-path-demo.md).

Optional letter:

```text
Please write the recommended letter for claim 404.
```

Then preview the draft:

```text
Show this in Canvas.
```

Restore 404: `impairment_suspected_indicator = FALSE` and `claim_status_code = 'OPEN'`.

### R6.2 ASK_TRUE — DenyExcludedDriver

Offline: `pytest tests/test_route_claim.py::test_route_excluded_operator_deny`.

Live **404**: set `policy_driver.is_excluded_driver = TRUE` for policy **1003** / driver 501 (or expire that listing). Do **not** flip PA-1001. Same chat as R6.1. Expect `DenyExcludedDriver`. Restore listing and OPEN.

### R6.3 ASK_TRUE — DenyLapsedPolicy

Offline: `pytest tests/test_route_claim.py::test_route_lapsed_policy_deny`.

Live **404**: set policy **1003** `policy_status_code = 'LAPSED'` (or `cancellation_date` ≤ loss date). Do **not** lapse PA-1001. Same chat as R6.1. Expect `DenyLapsedPolicy`. Restore `ACTIVE` and OPEN.

### R1.2a ASK_TRUE — CompleteLitigationFile

```text
Please process claim 99912a.
```

Expect `CompleteLitigationFile` / `LitigationAgent` (R1.2a). Offline: `pytest tests/test_route_claim.py::test_route_litigation` (litigation indicator, empty signals).

### R1.2b ASK_TRUE — EscalateDiscovery (402)

```text
Please process claim 402.
```

Expect `EscalateDiscovery` / `LitigationAgent` (R1.2b). Offline: `pytest tests/test_route_claim.py::test_route_litigation_discovery_aging`.

### R1.2 ASK_TRUE — LitigationSupport (letter on request)

No live seed today. Seed **402** is R1.2b (`EscalateDiscovery`), not this probe. To fire R1.2 you need a litigated claim with docket + counsel and discovery **not** aging (not `IN_DISCOVERY` with `filed_date` older than 90 days and `closed_date` null). Intake reports that a letter is recommended. It does **not** draft the letter unless you ask.

```text
Please process claim <ID>.
```

Expect `LitigationSupport` / `LitigationAgent` (R1.2), `letter_on_request` true. Then, to draft:

```text
Please write the recommended letter for claim <ID>.
```

Then preview the draft:

```text
Show this in Canvas.
```

Offline: `pytest tests/test_route_claim.py::test_route_litigation_support_letter` (route only).

### Generate litigation hold/status email (letter artifact)

Use this when you want the saved letter, including on seed **402** (402 would otherwise route to R1.2b and would not recommend a letter). `save_entry_artifact` writes `"iceberg-base"."agent_ops".entry_document` with `pack_id = 'claims'` and `entry_id = '402'`; it does not send mail.

```text
Please write a litigation hold letter for claim 402.
```

Then preview the draft:

```text
Show this in Canvas.
```

Pass = `save_entry_artifact` returns a `document_id` and a matching `entry_document` row exists for claim 402.

### R5.1 ASK_TRUE — SiuInvestigation

```text
What's the status of claim 999501?
```

Expect `SiuInvestigation` / `SiuAgent` / SIU (R5.1). There is no SIU sub-agent — `routing_summary` is enough. The lake needs a record with SIU/fraud suspected and no litigation/CLOSED. Offline: `pytest tests/test_route_claim.py::test_route_siu_suspected` from `packages/entry-ops-core`.

### R2.3 ASK_TRUE — AssignAdjuster

```text
What's the status of claim 999203?
```

Expect `AssignAdjuster` / `DataQualityAgent` (R2.3). Needs OPEN, not litigation/SIU, and no ADJUSTER role on the claim.

### R2.0 ASK_TRUE — CollectIncidentReportNumber

```text
Please process claim 401.
```

Expect `CollectIncidentReportNumber` / `PdClaimsAgent` (R2.0). An SMS is written to `"iceberg-base"."agent_ops".outbound_message` (no carrier) and, when `sms_written` is true, a document row is saved to `"iceberg-base"."agent_ops".entry_document`. The process turn does not open Canvas; preview with `Show this in Canvas.` Offline: `pytest tests/test_route_claim.py::test_route_collect_incident_report_number`. Needs no `police_report` row (no incident number on file) and no collect SMS. Live PD path: [pd-path-demo.md](pd-path-demo.md).

### R2.0b ASK_TRUE — WaitForIncidentNumber

```text
Please process claim 401.
```

Expect `WaitForIncidentNumber` / `PdClaimsAgent` (R2.0b), write `write_audit_event` (no second SMS). Offline: `pytest tests/test_route_claim.py::test_route_wait_for_incident_number_after_sms`. Needs no police, no intake number, and an `"iceberg-base"."agent_ops".outbound_message` row with `pack_id = 'claims'`, `entry_id = '401'`, and `purpose_code=COLLECT_INCIDENT_REPORT_NUMBER`. Status: `Has an SMS been sent for claim 401?` (no specialist write). Live PD path: [pd-path-demo.md](pd-path-demo.md) snapshot A0b.

### R2.1 ASK_TRUE — RequestPoliceReport

```text
Please process claim 401.
```

Expect `RequestPoliceReport` / `PdClaimsAgent` (R2.1). The police-report letter is written on this step for the **incident report number** (not claim id) and saved on `"iceberg-base"."agent_ops".entry_document`. The process turn does not open Canvas; preview with `Show this in Canvas.` Offline: `pytest tests/test_route_claim.py::test_route_missing_police_report`. Apply `01_agent_ops.sql` before the live write. Needs a `"iceberg-base"."car_insurance_claims".police_report` stub with `report_number` on file and official-report details still `NULL` (`narrative_summary` and `report_datetime`). Live PD path: [pd-path-demo.md](pd-path-demo.md).

### R2.2 ASK_TRUE — DetermineFault

```text
Please process claim 999202.
```

Expect `DetermineFault` / `PdClaimsAgent` (R2.2). Needs police report present, no fault determination, and no earlier hit. Offline: `pytest tests/test_route_claim.py::test_route_determine_fault`.

### R2.5 ASK_TRUE — CaptureInjuryDetails

```text
Please process claim 999205.
```

Expect `CaptureInjuryDetails` / `BiClaimsAgent` (R2.5). Needs BI_LIABILITY coverage and no `hasInjury`.

### R3.2 ASK_TRUE — FollowUpOffer

```text
What's the status of claim 999302?
```

Expect `FollowUpOffer` / `SettlementAgent` (R3.2). There is no settlement sub-agent — `routing_summary` is enough. Offline: `pytest tests/test_route_claim.py::test_route_unresolved_offer` from `packages/entry-ops-core`.

### R3.4 ASK_TRUE — IssuePayment

```text
What's the status of claim 999304?
```

Expect `IssuePayment` / `SettlementAgent` (R3.4). Needs an ACCEPTED offer and no loss payment; gaps and SIU/litigation must miss.

### R4.1a ASK_TRUE — RequestSubroDecision

Offline stub for claim **401** (police and fault on file, no subrogation case, net recoverable $425, no waiver checkpoint):

```text
Please process claim 401.
```

Expect `RequestSubroDecision` / `Subrogation Agent` (R4.1a). The specialist calls `get_checkpoint_precedent` for `subro_waiver_approved` and does not write. Reply `WAIVE` to reach `WaiveSubrogation` (R4.1b). Reply `PURSUE` with no reason to reach `RequestSubroPursueReason`. A live seed that still has case **8801** and recovery **8901** does not stop here.

### R4.1 ASK_TRUE — OpenSubrogationCase

```text
Please process claim 401.
```

On the full live seed, expect `PdClaimsReview` / `PdClaimsAgent` (R1.4), because case **8801** and recovery **8901** are already on file. `OpenSubrogationCase` / `SubrogationAgent` (R4.1) is the no-case path after the waiver gates miss: net of $1,000 or more with no answer, or `PURSUE` with notes or `subro_override_reason`. Injected pytest: `test_route_subrogation_gap`. A missing case on the under-$1,000 stub is `RequestSubroDecision`, not this step.

### R4.3 ASK_TRUE — PursueSubrogationRecovery

```text
Please process claim 999403.
```

Expect `PursueSubrogationRecovery` / `SubrogationAgent` (R4.3). Needs an OPEN/NEGOTIATING/DEMANDED subrogation case and no recovery. R4.1 must not fire (case already exists).

### R1.3 ASK_TRUE — BiClaimsReview

```text
Please process claim 999103.
```

Expect `BiClaimsReview` / `BiClaimsAgent` (R1.3). Needs injury or BI_LIABILITY, and no R2.5 (injury already present) or earlier hits.

### R1.4 ASK_TRUE — PdClaimsReview

```text
Please process claim 401.
```

Expect `PdClaimsReview` / `PdClaimsAgent` (R1.4) when police, fault, and subro gaps are already filled. Offline: `pytest tests/test_route_claim.py::test_route_pd_lane`.

### default_action — HumanReviewOrWait

```text
What's the status of claim 999000?
```

Expect `HumanReviewOrWait` / `HumanReviewAgent`, terminal. Needs a valid triangle claim that matches **no** action `when` (no CLOSED/litigation/SIU/gaps/offers/subro/BI/PD coverage). No seed today.

---

## Distributions (`packs/retirement_distributions/playbook/playbook.yaml`)

Bundle: `agent_bundles/finserv-copilot`. Cases: **7001**, **7002**, **7003**, **7011–7017**. Intake is `intake_and_route` with `pack_id` `retirement_distributions`. Sub-agents are the files in that bundle's `agents/`.

| Probe | When | `next_step` / `agent_role` / `coworker` | Studio id |
|---|---|---|---|
| R0.1 | ASK_FALSE | `FixDataQuality` / `DataQualityAgent` / omit | none (unknown id **7999**) |
| R1.1 | ASK_TRUE CLOSED | `CloseoutAudit` / `CloseoutAgent` / `Closeout Agent` | none (add CLOSED fixture) |
| R2.1 | ASK_TRUE | `HoldReview` / `ExceptionQueueAgent` / `Exception Queue Agent` | none (add `hold_or_aml_flag`) |
| R2.10 | ASK_TRUE | `LegalQdroReview` / `ComplianceOpsAgent` / `Compliance Ops Agent` | **7017** |
| R2.7 | ASK_TRUE | `SpousalConsentValidation` / `ComplianceOpsAgent` / `Compliance Ops Agent` | **7014** |
| R2.4 | ASK_TRUE | `HardshipCategoryReview` / `ExceptionQueueAgent` / `Exception Queue Agent` | **7011** |
| R2.5 | ASK_TRUE | `ExcessAmountAudit` / `ExceptionQueueAgent` / `Exception Queue Agent` | **7012** |
| R2.6 | ASK_TRUE | `RequestSelfCertification` / `ClientCommunicationsAgent` / `Client Communications Agent` | **7013** |
| R2.8 | ASK_TRUE | `PlanLoanPrecheck` / `ExceptionQueueAgent` / `Exception Queue Agent` | **7015** |
| R2.9 | ASK_TRUE | `EmergencyLimitCapReview` / `ExceptionQueueAgent` / `Exception Queue Agent` | **7016** |
| R2.2 | ASK_TRUE | `RequestSubstantiation` / `ClientCommunicationsAgent` / `Client Communications Agent` | **7002** |
| R2.3 | ASK_TRUE | `RmdReview` / `RmdOpsAgent` / `RMD Ops Agent` | **7003** |
| default | no match | `ProcessDistribution` / `DistributionOpsAgent` / `Distribution Ops Agent` | **7001** |

### R0.1 ASK_FALSE

```text
What's the status of claim 7999?
```

Expect `FixDataQuality` / `DataQualityAgent` (R0.1). Do not use **7009** (reserved).

### R1.1 ASK_TRUE CLOSED

```text
Please process claim 7004.
```

Expect `CloseoutAudit` / `CloseoutAgent` (R1.1). Needs a fixture spine with `request_status_code: CLOSED` before this chat is valid.

### R2.1 ASK_TRUE — HoldReview

```text
Please process claim 7005.
```

Expect `HoldReview` / `ExceptionQueueAgent` (R2.1). Needs `hold_or_aml_flag: true` and not CLOSED.

### R2.10 ASK_TRUE — LegalQdroReview (7017)

```text
Please process claim 7017.
```

Expect `LegalQdroReview` / `Compliance Ops Agent` (R2.10). Offline: `pytest tests/test_packs.py::test_distribution_7017_qdro`.

### R2.7 ASK_TRUE — SpousalConsentValidation (7014)

```text
Please process claim 7014.
```

Expect `SpousalConsentValidation` / `Compliance Ops Agent` (R2.7). Offline: `pytest tests/test_packs.py::test_distribution_7014_qjsa`.

### R2.4 ASK_TRUE — HardshipCategoryReview (7011)

```text
Please process claim 7011.
```

Expect `HardshipCategoryReview` / `Exception Queue Agent` (R2.4). Offline: `pytest tests/test_packs.py::test_distribution_7011_invalid_category`.

### R2.5 ASK_TRUE — ExcessAmountAudit (7012)

```text
Please process claim 7012.
```

Expect `ExcessAmountAudit` / `Exception Queue Agent` (R2.5). Offline: `pytest tests/test_packs.py::test_distribution_7012_excess_amount`.

### R2.6 ASK_TRUE — RequestSelfCertification (7013)

```text
Please process claim 7013.
```

Expect `RequestSelfCertification` / `Client Communications Agent`, write `send_client_notice` (R2.6). The notice lands on `"iceberg-base"."agent_ops".outbound_message` with `pack_id = 'retirement_distributions'` and `entry_id = '7013'`; the letter body is saved on `"iceberg-base"."agent_ops".entry_document`. The process turn does not open Canvas; preview with `Show this in Canvas.` Offline: `pytest tests/test_packs.py::test_distribution_7013_self_cert`.

### R2.8 ASK_TRUE — PlanLoanPrecheck (7015)

```text
Please process claim 7015.
```

Expect `PlanLoanPrecheck` / `Exception Queue Agent` (R2.8). Offline: `pytest tests/test_packs.py::test_distribution_7015_loan_precheck`.

### R2.9 ASK_TRUE — EmergencyLimitCapReview (7016)

```text
Please process claim 7016.
```

Expect `EmergencyLimitCapReview` / `Exception Queue Agent` (R2.9). Offline: `pytest tests/test_packs.py::test_distribution_7016_emergency_cap`.

### R2.2 ASK_TRUE — RequestSubstantiation (7002)

```text
Please process claim 7002.
```

Expect `RequestSubstantiation` / `Client Communications Agent`, write `send_client_notice` (R2.2). The notice lands on `"iceberg-base"."agent_ops".outbound_message` with `pack_id = 'retirement_distributions'` and `entry_id = '7002'`; the letter body is saved on `"iceberg-base"."agent_ops".entry_document`. The process turn does not open Canvas; preview with `Show this in Canvas.` Offline: `pytest tests/test_packs.py::test_distribution_7002_exception`. **7002** uses a valid `MEDICAL` category, matching need, self-cert on file, and `requires_substantiation_audit` so R2.4–R2.6 do not steal this route. Notice body lists medical bills and hardship attestation from lake `required_docs`.

### R2.3 ASK_TRUE — RmdReview (7003)

```text
Please process claim 7003.
```

Expect `RmdReview` / `RmdOpsAgent` (R2.3). Offline: `pytest tests/test_packs.py::test_distribution_7003_rmd`.

### default — ProcessDistribution (7001)

```text
Please process claim 7001.
```

Expect `ProcessDistribution` / `DistributionOpsAgent`. Offline: `pytest tests/test_packs.py::test_distribution_7001_ops`. Plan `401k-alpha` is not QJSA and does not mandate loan exhaustion.

---

## Rollovers (`packs/retirement_rollovers/playbook/playbook.yaml`)

Same `finserv-copilot` bundle. Fixture cases: **8001**, **8002**. Intake uses `pack_id` `retirement_rollovers`. No Trino.

| Probe | When | `next_step` / `agent_role` / `coworker` | Studio id |
|---|---|---|---|
| R0.1 | ASK_FALSE | `FixDataQuality` / `DataQualityAgent` / omit | none |
| R1.1 | ASK_TRUE CLOSED | `CloseoutAudit` / `CloseoutAgent` / `Closeout Agent` | none (add CLOSED fixture) |
| R2.1 | ASK_TRUE | `ErisaReview` / `ErisaReviewAgent` / `ERISA Review Agent` | **8001** |
| R2.2 | ASK_TRUE | `RequestDocuments` / `ExceptionQueueAgent` / `Exception Queue Agent` | none (add `missing_required_docs`) |
| default | no match | `ProcessRollover` / `RolloverOpsAgent` / `Rollover Ops Agent` | **8002** |

### R0.1 ASK_FALSE

```text
What's the status of claim 8009?
```

Expect `FixDataQuality` / `DataQualityAgent` (R0.1).

### R1.1 ASK_TRUE CLOSED

```text
Please process claim 8004.
```

Expect `CloseoutAudit` / `CloseoutAgent` (R1.1). Needs a CLOSED rollover fixture.

### R2.1 ASK_TRUE — ErisaReview (8001)

```text
Please process claim 8001.
```

Expect `ErisaReview` / `ErisaReviewAgent` (R2.1). Offline: `pytest tests/test_packs.py::test_rollover_8001_erisa`.

### R2.2 ASK_TRUE — RequestDocuments

```text
Please process claim 8003.
```

Expect `RequestDocuments` / `ExceptionQueueAgent` (R2.2). Needs `missing_required_docs: true` and `missing_spousal_consent: false` (else R2.1 wins).

### default — ProcessRollover (8002)

```text
Please process claim 8002.
```

Expect `ProcessRollover` / `RolloverOpsAgent`. Offline: `pytest tests/test_packs.py::test_rollover_8002_ops`.
