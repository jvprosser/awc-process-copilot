# Architecture and patterns

High-level view for data engineers. This stack routes operational cases (auto claims, FNOL, retirement distributions and rollovers, and underwriting submissions) on Cloudera: Iceberg via Trino, a Git-reviewed JSON case schema + YAML playbook, and one MCP server, `entry-ops-mcp`. The LLM is the NL front door. It is not the rules engine.

Related: [unified tool surface](adr/Unified%20Tool%20Surface%20LangGraph.md), [finserv packs](finserv-pattern-pack.md), [probe/action test prompts](probe-action-tests.md).

## Problem split

Three different jobs are easy to collapse. They are kept separate on purpose.

| Job | Question | Owner |
|---|---|---|
| Lake I/O | What rows exist for this id, and what may we write? | Iceberg + Trino + a **named-query catalog** (`entry-ops-mcp` `run_named_query` / `run_named_write`) |
| Instance meaning | What is this case, and is the spine intact? | In-memory case JSON + field checks |
| Next work | Which lane and specialist run next? | Git playbook + CEL probes |

Atlas (deferred) would answer “what *is* this table/column in the ontology?” Ranger (deferred) would answer “who may see or change it?” Neither stores the per-run graph or chooses `next_step`.

## Runtime topology

```text
User
  └─ Orchestrator          intake_and_route, record_checkpoint_and_route, pre_route_text, list_open_entries
       └─ Specialist       run_named_query, run_named_write, save_entry_artifact
```

One process, `mcp_tools/entry-ops-mcp`, serves every pack. `intake_and_route` reads the spine and routing signals, builds the case, validates it, and routes it. The model does not see the lake rows. Specialists call catalog labels. They do not build or route.

**Structured intake** (user supplies an entry id):

1. Orchestrator calls `intake_and_route(pack_id, entry_type, entry_id)` once.
2. That call runs the pack’s spine label, then its routing-signals label, then `build_entry_graph` → `validate_entry_graph` → `route_entry`.
3. If validation fails, the tool returns the report and does not invent a route.
4. Orchestrator calls `task` once with the sub-agent filename for playbook `coworker`. If `coworker` is omitted and no checkpoint is open, it replies with `routing_summary`.
5. The specialist may run one view label, then the playbook write (`create_litigation_task`, `create_pd_task`, `deny_claim`, or `write_audit_event`; Closeout and `DenyAudit` also `promote_audit_run`). `CollectIncidentReportNumber` saves an SMS artifact when `sms_written` is true. `WaitForIncidentNumber` audits only (SMS already sent). `RequestPoliceReport` writes the police-report letter on that step from the incident report number. Letters marked `letter_on_request` are saved only when the user asks.

Unstructured notes with no entry id go to `pre_route_text` (TF-IDF cosine). An entry id still wins. Cosine does not override playbook probes. An open checkpoint is answered with `record_checkpoint_and_route`, not a new intake.

## Pattern: allow-listed lake access (not free SQL)

`entry-ops-mcp` registers seven tools: `intake_and_route`, `record_checkpoint_and_route`, `pre_route_text`, `list_open_entries`, `run_named_query`, `run_named_write`, and `save_entry_artifact`. `execute_query` is not registered. `run_named_write` rejects `record_checkpoint_input`.

The **catalog** is `packs/<pack_id>/catalog/catalog.yaml`. Each label has required/optional params and exactly one of a Python handler, one SQL file, or a fixture. `package` selects the handler module inside `entry-ops-mcp`. Agents pass `op` `list` or `query` to `run_named_query`, or a write label to `run_named_write`. Invented SQL or unknown labels fail closed.

Claims labels (live lake): `get_claim_spine`, `get_claim_routing_signals`, `get_fnol_spine`, `get_fnol_routing_signals`, `list_adjuster_open_claims`, specialist views (`get_litigation_view`, `get_bi_view`, `get_subrogation_view`, `get_pd_view`, `get_deny_view`), `get_schema`, audit writes (`write_audit_event`, `promote_audit_run`, …), `create_litigation_task`, `create_pd_task`, `deny_claim`, and FNOL writes (`deny_fnol`, `close_fnol_incident_only`, `convert_fnol_to_claim`, `review_fnol`).

Audit lands in Iceberg (`agent_run_audit` / `agent_run_evidence`), partitioned by `run_id`. Writes are table-append through Trino; `promote_audit_run` is a no-op success (`mode=table_append`).

Think of the catalog as a **published data product API** over the same tables you would otherwise expose as views. The consumer is an agent, and the contract is the Git-reviewed `catalog.yaml`.

| `package` | What a label runs |
|---|---|
| `claims`, `fnol` | `handler:` calls `iceberg_mcp_server_claims.tools`, or `sql:` runs one file under `catalog/sql` |
| `finserv` | `handler:` calls `iceberg_mcp_server_finserv.tools` |
| `underwriting` | `handler:` calls `iceberg_mcp_server_underwriting.tools` |
| `fixtures` | `fixture:` / `fixture_write:` reads or stubs JSON under the pack `fixtures/`. No Trino |

Each label has exactly one of `handler`, `sql`, or `fixture` / `fixture_write`. Unknown labels, unknown params, and a label in the wrong `reads` / `writes` section fail closed. A `sql:` file is one statement. `${name}` is replaced only from bound params (`database` must match `^[A-Za-z_][A-Za-z0-9_]*$`). A semicolon or an unbound placeholder is rejected. Reads must start with `SELECT`, `WITH`, `SHOW`, or `DESCRIBE`. Writes must start with `INSERT`, `UPDATE`, or `DELETE`. `claim_id`, `case_id`, `fnol_id`, `party_id`, and `submission_id` alias onto each other so one server serves claims, notices, submissions, and distributions. An FNOL id may be `88` or `FNOL-2026-00088`.

Trino auth is a Knox JWT (`TRINO_JWT` or `KNOX_JWT`) on the `entry-ops-mcp` process, plus `TRINO_HOST`. The catalog name defaults to `iceberg-base`. Fixture labels do not open Trino.

## Pattern: session case JSON, Git schema

The schema is JSON in Git (`packs/<id>/ontology/*.json`). It is not stored in Atlas and not queried as a lake table.

`build_entry_graph` materializes **this run’s** case document: claim/policy/vehicle triangle fields (claims) or mapped literals/booleans (generic packs). A case file may be written under `ENTRY_SESSION_DIR`. It is not written back to Iceberg, and `intake_and_route` does not return the path or the lake rows.

`validate_entry_graph` checks required fields on that JSON (claims: exists / policy / vehicle / triangle). It is instance quality for routing, not a table-level ODCS contract.

Mapping from lake JSON → case JSON is code (claims builder) or `pack.yaml` field maps (generic builder). There is no runtime join from Atlas IRIs into the builder today.

## Pattern: probes + playbook as the router

`route_entry` evaluates Git playbook probes in priority order (CEL on case JSON; YAML `match` / `SELECT` still accepted). The first matching action wins (`next_step`, `agent_role`, `coworker`, `write`, `lane`, `allowed_tools`, `terminal`). Default action is human-review/wait.

A playbook may list `exception_probes`. Those probes are all scored. Any hit returns the playbook `exception_review` as `next_step`, with `exceptions` on the route JSON and `disposition` set to the later action that would have won once the exceptions are cleared. Underwriting uses this for document exceptions (low OCR confidence, statement of values, rental worksheet, 4-point, loss run, large loss, tenant roster) before appetite and price. The claims playbook does not set `exception_probes`. First match still wins there.

Probes bind CEL expressions to the case document (`litigation_indicator`, `triangle`, …). Rules are reviewed as YAML + CEL, not as prompt text and not as Iceberg UI config. Catalog labels still project lake facts onto that document.

The playbook can name specialists that have no sub-agent file yet (`SiuAgent`, `SettlementAgent`, `DataQualityAgent`). The orchestrator replies with `routing_summary` rather than inventing a task. `DenyAgent` and `HumanCitationReview` map to `deny-agent` and `human-review-agent` in `agent_bundles/claims-copilot/agents/`.

A **notice is not a claim**. First notice lives on `fnol` (`fnol_id` 88 / `FNOL-2026-00088`) until `convert_fnol_to_claim` inserts a `claim` row (`80000+fnol_id` → **80088**). `deny_fnol` never calls `deny_claim`. Claim chats stay `Please process claim 401.` for the seed PD file. FNOL chats are `Please process FNOL 88.` After convert, `Please process claim 80088` uses the claim playbook (PD on 80088; leave 401 alone). Convert-then-PD runbook: [fnol-path-demo.md](fnol-path-demo.md#3-convert-then-pd-claim-80088).

FNOL → payout is **not** one crew run. The claims platform (or BPA) writes Iceberg rows; this stack classifies the current snapshot. Re-chat the Orchestrator with the same claim id after the data changes (`Please process claim 401.`). Do not pass `run_id` or `next_step` in the chat. Live FNOL runbook: [fnol-path-demo.md](fnol-path-demo.md).

### Typical PD path (separate calls)

Live runbook (Trino reset + orchestrator chats on **401**): [pd-path-demo.md](pd-path-demo.md). Convert-then-PD on **80088**: [fnol-path-demo.md](fnol-path-demo.md#3-convert-then-pd-claim-80088). DENIED runbook (impairment flip on **404** + two chats, restore after): [deny-path-demo.md](deny-path-demo.md).

Each row is a later snapshot. Earlier gaps are already filled so a higher probe does not preempt. Case JSON is what `route_claim` sees after `build_claim_graph` (spine + signals). CLOSED, DENIED, insured citation, and coded exclusions (R1.1 / R1.1d / R5.2 / R6.*) win before litigation, SIU, PD gaps, and money. If `subrogation_indicator` is true and `has_subrogation_case` is false, **R4.1** `OpenSubrogationCase` wins before offer, payment, or PD review.

| When the data looks like | Case JSON input (discriminating fields) | First hit | `next_step` |
|---|---|---|---|
| Claim missing / case not built | `{"claim_exists": false}` | R0.1 | `FixDataQuality` |
| Claim exists, triangle incomplete | `{"claim_exists": true, "triangle": false, "claim_status_code": "OPEN"}` | R0.4 | `FixDataQuality` |
| No ADJUSTER role | `{"claim_exists": true, "triangle": true, "claim_status_code": "OPEN", "has_adjuster": false, "litigation_indicator": false, "has_siu_suspected": false, "subrogation_indicator": false, "coverage_type_codes": ["COLLISION"]}` | R2.3 | `AssignAdjuster` |
| No police report, no incident number, no collect SMS | `{"claim_status_code": "OPEN", "has_adjuster": true, "has_police_report": false, "has_incident_report_number": false, "has_collect_incident_sms": false, "litigation_indicator": false, "has_siu_suspected": false, "subrogation_indicator": false}` | R2.0 | `CollectIncidentReportNumber` |
| No police report, no incident number, collect SMS already sent | `{"claim_status_code": "OPEN", "has_adjuster": true, "has_police_report": false, "has_incident_report_number": false, "has_collect_incident_sms": true, "litigation_indicator": false, "has_siu_suspected": false, "subrogation_indicator": false}` | R2.0b | `WaitForIncidentNumber` |
| No police report, incident number on file | `{"claim_status_code": "OPEN", "has_adjuster": true, "has_police_report": false, "has_incident_report_number": true, "litigation_indicator": false, "has_siu_suspected": false, "subrogation_indicator": false}` | R2.1 | `RequestPoliceReport` |
| No fault determination | `{"claim_status_code": "OPEN", "has_adjuster": true, "has_police_report": true, "has_fault_determination": false, "litigation_indicator": false, "has_siu_suspected": false, "subrogation_indicator": false}` | R2.2 | `DetermineFault` |
| Offer EXTENDED | `{"claim_status_code": "OPEN", "has_adjuster": true, "has_police_report": true, "has_fault_determination": true, "has_extended_offer": true, "litigation_indicator": false, "has_siu_suspected": false, "subrogation_indicator": false}` | R3.2 | `FollowUpOffer` |
| Offer ACCEPTED, no loss payment | `{"claim_status_code": "OPEN", "has_adjuster": true, "has_police_report": true, "has_fault_determination": true, "has_extended_offer": false, "has_accepted_offer": true, "has_loss_payment": false, "litigation_indicator": false, "has_siu_suspected": false, "subrogation_indicator": false}` | R3.4 | `IssuePayment` |
| Status CLOSED | `{"claim_exists": true, "triangle": true, "claim_status_code": "CLOSED"}` | R1.1 | `CloseoutAudit` |
| Status DENIED | `{"claim_exists": true, "triangle": true, "claim_status_code": "DENIED"}` | R1.1d | `DenyAudit` |
| Insured operator cited | `{"claim_status_code": "OPEN", "insured_operators": [{"was_cited_indicator": true}]}` | R5.2 | `HumanCitationReview` |
| Unlawful-operation exclusion | `{"claim_status_code": "OPEN", "insured_operators": [{"impairment_suspected_indicator": true}]}` | R6.1 | `DenyUnlawfulOperation` |
| Excluded/unlisted operator | `{"claim_status_code": "OPEN", "insured_operators": [{"on_policy": false}]}` | R6.2 | `DenyExcludedDriver` |
| Policy not in force on loss | `{"claim_status_code": "OPEN", "policy_status_code": "LAPSED"}` | R6.3 | `DenyLapsedPolicy` |

PD steps (`CollectIncidentReportNumber`, `WaitForIncidentNumber`, `RequestPoliceReport`, `DetermineFault`, `PdClaimsReview`) use `get_pd_view` then the playbook write. `CollectIncidentReportNumber` uses `create_pd_task` and inserts `claim_outbound_message` (SMS; no carrier) unless that purpose row already exists; it saves `claim_{id}_sms.txt` when `sms_written` is true. `WaitForIncidentNumber` is `write_audit_event` only. `RequestPoliceReport` cites `incident_report_number` from `claim_police_intake`, not claim id, and writes that letter on the step. It is not sent. Settlement steps on this path still `write_audit_event`. `IssuePayment` means settlement work is due; the payment row still has to land in `claim_payment` from the claims platform. A later intake can then hit R1.1.

Denial: CLOSED stays **approved** (Closeout). DENIED is the other terminal status. R5.2 (cited `insured_operators`) is Human Review — view + audit, no `deny_claim`. R6.* coded exclusions (impairment/license, excluded/unlisted operator, policy not in force on `loss_date`) go to Deny Agent, which `UPDATE`s `claim_status_code` to `DENIED` (`AND … NOT IN ('CLOSED','DENIED')`). Live deny smokes flip **404** only (`PA-1003`) and restore afterward. Do not use **401** for deny. Repeatable runbook: [deny-path-demo.md](deny-path-demo.md).

## Pattern: pack files and session artifacts

Pack files live in Git under `packs/<id>/` and are copied into each copilot bundle by `scripts/build_awc_bundles.py`. Session artifacts (`entry_{pack}_{id}_case.json`, letters, SMS) go to `ENTRY_SESSION_DIR`. They are not written back to Iceberg.

`entry-ops-mcp` is one `uv` MCPB. Trino credentials (`knox_jwt`, `trino_host`, `trino_catalog`) are user config on that server. The orchestrator does not receive `run_named_query` or `run_named_write`.

## Pattern: domain packs (same control plane)

A **pack** swaps schema JSON, playbook, cosine exemplars, `catalog/catalog.yaml`, and (for rollovers) fixture JSON. `intake_and_route` takes `pack_id` and `entry_type`. One server serves every pack. `package` in the catalog selects the handler module.

| Pack | Bundle | Lake |
|---|---|---|
| `claims`, `fnol` | `agent_bundles/claims-copilot` | Trino schema `car_insurance_claims` |
| `retirement_distributions` | `agent_bundles/finserv-copilot` | Trino schema `retirement_distributions`. Fixture JSON is golden for tests. |
| `underwriting` | `agent_bundles/underwriting-copilot` | Trino schema `underwriting`. `entry_id` is the numeric submission id. Runbook: [packs/underwriting/README.md](../packs/underwriting/README.md). |
| `retirement_rollovers` | `agent_bundles/finserv-copilot` | `package: fixtures`. Reads JSON under `fixtures/`. No Trino. |

## Pattern: agents as a thin control plane

| Agent | Tools | Job |
|---|---|---|
| Orchestrator | `intake_and_route`, `record_checkpoint_and_route`, `pre_route_text`, `list_open_entries` | One intake, then at most one sub-agent |
| Specialist | `run_named_query`, `run_named_write`, `save_entry_artifact` | One view (if mapped) + the playbook write |

`coworker` is the playbook label. The `task` tool uses the sub-agent filename in `agent_bundles/<bundle>/agents/`. Prompts for the three bundles are those files and each bundle's `AGENTS.md`.

The LLM is justified for NL ops and unstructured text. Hardship, RMD, ERISA, litigation, closeout, coded denial, and underwriting appetite, referral, and price are probe or catalog results.

## Governance (not on the runtime path)

| Concern | Today | Later |
|---|---|---|
| Schema → ontology bind | Implicit (SQL handlers + builder maps + Git schema JSON) | Atlas business metadata `ontology.iri` on table/column GUIDs |
| Access / masking | Trino principal on `entry-ops-mcp` (Knox JWT); catalog fail-closed for SQL | Ranger policies; prefer tags from Atlas classifications |
| Contract / quality | `packs/<id>/catalog/catalog.yaml`, plus per-run case JSON validate | ODCS / Atlas contracts for **table** drift; do not replace instance validate |

Atlas is complementary catalog glue. It is not a triple store and not a SPARQL endpoint. Ranger does not define Claim vs LitigationCase. Session case JSON and `event_json` are outside Trino masking.

## What is intentionally not here

- Persistent triple store or SPARQL-in-MCP
- Agent-authored SQL, Ranger policies, or playbook rules
- Per-label MCP tools (labels stay catalog keys)
- Dual Atlas servers
- A second MCP server per pack. `entry-ops-mcp` already serves claims, FNOL, distributions, rollovers, and underwriting.

## Terms

**Schema / case JSON**

| Term | Meaning |
|---|---|
| Schema JSON | Field list for the case document (`ontology/claims.json`). Not a lake table. |
| Case JSON | Instance document for **this run** (`claim_{id}_case.json`). |
| Triangle | Claims check that policy, vehicle, and `policy_covers_vehicle` are set. |
| Spine / `get_claim_spine` | Named query for the core claim row used to build the case JSON. |
| Session case | Per-run JSON in `SESSION_DIRECTORY`. Not written to Iceberg. |

**Playbook / route**

| Term | Meaning |
|---|---|
| Probe | YAML `ASK`/`SELECT` or CEL on case JSON paths. First playbook match wins, unless the playbook lists `exception_probes`. |
| `exception_probes` | Probe ids that are all scored. Any hit returns `exception_review` and records the would-be `disposition`. Underwriting document checks. |
| Playbook | YAML that orders probes and names the action. Not an ops runbook. |
| `next_step` | Action id the specialist should perform. |
| `agent_role` | Playbook specialist id (audit JSON). |
| `coworker` | Playbook label for the specialist. The `task` call uses the sub-agent filename, not this string. Omit if unmapped. |
| `write` | Catalog write label; the specialist Goal owns the call. |
| `lane` | Routing bucket (litigation, BI, closeout, …). |
| `routing_reason` | One-sentence why this `next_step` (playbook copy, not LLM). |
| `routing_summary` | Ready-to-paste block: next step, lane, why, checks. The orchestrator replies with this when no sub-agent is called. |
| `checks` | Evaluated probes as title + status (`assigned` / `did_not_apply`) + detail. Later playbook checks are omitted with `later_checks_not_run`. |
| `reason_probe_ids` | Probe ids evaluated this snapshot (audit / tests). Do not lead the chat with these. |
| `allowed_tools` | Catalog labels the specialist may call. |
| `terminal` | Router says this run is done (no further specialist). |
| Structured intake | User supplied a case/claim id. Playbook probes win over cosine. |

**MCP / audit**

| Term | Meaning |
|---|---|
| Named-query catalog | Allow-list in `packs/<id>/catalog/catalog.yaml`: label → params → handler, one SQL file, or a fixture. |
| Label | Catalog key (`get_claim_spine`). Not a registered MCP tool. |
| `run_named_query` | Read-only catalog call. `op` is `list` or `query`. |
| `run_named_write` | Destructive catalog call. Rejects `record_checkpoint_input`. |
| `package` | Catalog yaml key: `claims`, `fnol`, `finserv`, `underwriting`, or `fixtures`. Selects which handlers or fixture tree a label may call. |
| `handler` | Catalog label implemented by a Python function in the module selected by `package`. |
| `sql` | Catalog label implemented by one file under `catalog/sql`. `${name}` substitution. One statement. |
| `event_json` | JSON body on `write_audit_event`. Known keys become typed columns; the full object is stored in `payload_json`. |
| Table-append / `mode=table_append` | Trino writes audit rows to main tables. No Iceberg branch. |
| Hive WAP branches | Write-audit-publish on Iceberg branches. Later Hive fork; not this path. |
| `write_audit_event` | Catalog write: `INSERT` one `agent_run_audit` row. |
| `create_litigation_task` | Catalog write: `INSERT` one `litigation_task` row from `run_id` + `event_json`. |
| `create_pd_task` | Catalog write: `INSERT` one `pd_task` row (`COLLECT_INCIDENT_NUMBER` / `REQUEST_POLICE_REPORT` / `DETERMINE_FAULT` / `PD_REVIEW`) and one `agent_run_audit` receipt. `COLLECT_INCIDENT_NUMBER` inserts `claim_outbound_message` unless that purpose row already exists (`sms_already_sent`). |
| `get_deny_view` | Catalog read: operator / policy / police business columns for deny and citation review (no PK/FK). |
| `deny_claim` | Catalog write: `UPDATE claim` to `DENIED` (refuses CLOSED and already-DENIED) plus an `agent_run_audit` receipt. Not used on `DenyAudit`. |
| `promote_audit_run` | No-op success on Trino (rows already on main). |
| Routing signals / `get_claim_routing_signals` | Named query for extra facts the graph and probes need (flags, related ids). |

**Bundle / session**

| Term | Meaning |
|---|---|
| `entry-ops-mcp` | The only MCP server. Intake, checkpoints, catalog, cosine, and artifacts. |
| Sub-agent | A file under `agent_bundles/<bundle>/agents/`. The orchestrator `task` call uses that filename. |
| `ENTRY_SESSION_DIR` | Directory for per-run case JSON and letter or SMS artifacts. |
| Exemplars | Labeled NL snippets for cosine `pre_route_text`. |
| `save_entry_artifact` | Write a letter when `user_requested` is true, or an SMS when `sms_written` is true. Does not send mail or SMS. |

**Packs / demo**

| Term | Meaning |
|---|---|
| Pack | Directory under `packs/` that swaps schema JSON, playbook, exemplars, catalog, and (for rollovers) fixtures. |
| `pack_id` | Argument to `intake_and_route`. One of `claims`, `fnol`, `underwriting`, `retirement_distributions`, `retirement_rollovers`. |
| Fixture | Canned JSON for a named query. Lake-shaped payload, not a routing rule. |
| Pointer pack | `pack.yaml` that points at existing claims trees without moving them. |
| 401 | PD / subro live seed (collision). Do not use for deny. |
| 402 | Proven live auto-claims seed (Litigation e2e). Not a version number. |
| 403 | CLOSED live seed (Closeout). |
| 404 | Deny-path live seed (`PA-1003`). Impairment flip does not touch 401. |
| Finserv | Retirement distributions/rollovers demos on this control plane. |

**Governance**

| Term | Meaning |
|---|---|
| ODCS | Open Data Contract Standard. Table-level contract/quality. Does not replace per-run case JSON validate. |
| `ontology.iri` | Planned Atlas business-metadata key: table/column GUID → ontology IRI. |

## Repo map

| Path | Role |
|---|---|
| `packs/claims/`, `packs/fnol/` | Claims and FNOL schema, playbook, and catalog |
| `packs/underwriting/`, `packs/retirement_distributions/`, `packs/retirement_rollovers/` | The other packs on the same server |
| `packages/entry-ops-core/` | Build, validate, route, catalog executor, pack loader |
| `mcp_tools/entry-ops-mcp/` | The MCP server. Handler modules live under `src/iceberg_mcp_server_*/tools/` |
| `agent_bundles/{claims,underwriting,finserv}-copilot/` | Bundle prompts, `mcp.json`, and `config.json`. `tools/` is generated |
| `scripts/build_awc_bundles.py` | Vendors `entry-ops-mcp` and the bundle's packs, then packs the tar.gz |
| `ddl/trino_iceberg/` | Trino Iceberg DDL and seeds, including the **404** deny file |
| `docs/pd-path-demo.md` | Repeatable PD demo on claim 401 |
| `docs/deny-path-demo.md` | Repeatable DENIED demo on claim 404 |
