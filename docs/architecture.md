# Architecture and patterns

High-level view for data engineers. This stack routes operational cases (auto claims today; retirement distributions/rollovers and underwriting submissions on the same control plane) on Cloudera: Iceberg via Impala, a Git-reviewed JSON case schema + YAML playbook, and Cloudera AI Agent Studio. The LLM is the NL front door. It is not the rules engine.

Related: [ADR 0001](adr/0001-agent-studio-mcp-and-tool-layout.md), [MCP fork charter](mcp-fork-charter.md), [Atlas/Ranger plan](atlas-ranger-integration-plan.md), [finserv packs](finserv-pattern-pack.md), [probe/action test prompts](probe-action-tests.md), [RDF/SPARQL restore](rdf-sparql-branch.md).

## Problem split

Three different jobs are easy to collapse. They are kept separate on purpose.

| Job | Question | Owner |
|---|---|---|
| Lake I/O | What rows exist for this id, and what may we write? | Iceberg + Impala + a **named-query catalog** (MCP, or Studio `run_named_catalog`) |
| Instance meaning | What is this case, and is the spine intact? | Session case JSON + field checks |
| Next work | Which lane and specialist run next? | Git playbook + CEL probes |

Atlas (deferred) would answer “what *is* this table/column in the ontology?” Ranger (deferred) would answer “who may see or change it?” Neither stores the per-run graph or chooses `next_step`.

## Runtime topology

```text
User
  └─ Orchestrator          no tools; Delegate only
       ├─ Intake Agent     catalog + Studio build / validate / route
       ├─ Routing Agent    cosine pre_route_text (NL triage only)
       └─ Specialist       catalog view label (if any) + playbook write
```

The catalog call is either MCP `run_named_query` / `run_named_write`, or the Studio tool `run_named_catalog`. Same labels. Attach one of those on the agent.

**Structured intake** (user supplies a case/claim id):

1. Orchestrator Delegates once to Intake Agent (Role `Intake Agent`).
2. Intake Agent calls the catalog for spine, then routing signals (catalog **labels**, not extra tools). MCP: `run_named_query`. Studio: `run_named_catalog` with `op=query`.
3. Intake Agent passes those JSON payloads, unmodified, into `build_claim_graph` → `validate_claim_graph` → `route_claim`.
4. Intake Agent stops. Orchestrator Delegates once to Observation `coworker` (playbook YAML). If `coworker` is omitted, Final Answer the route JSON.
5. Specialist may run one view label, then the playbook write (`create_litigation_task`, `create_pd_task`, `deny_claim`, or `write_audit_event`; Closeout and `DenyAudit` also `promote_audit_run`). `CollectIncidentReportNumber` writes `claim_{id}_sms.txt` when `sms_written` is true. `WaitForIncidentNumber` audits only (SMS already sent). `LitigationSupport`, `RequestPoliceReport`, and Deny steps mark a letter as recommended (`letter_on_request`); Studio `save_claim_letter` runs for those letters only when the user asks to write it.

Custom Studio tools **cannot** call MCP in-process. The agent is the bridge: catalog JSON → `build_claim_graph` argument → session artifact. `run_named_catalog` does not start MCP. It reads Workflow Data and runs the label itself.

Unstructured notes go to Routing Agent (`pre_route_text`, TF-IDF cosine). If a `claim_id` is present, structured intake still wins. Cosine does not override playbook probes.

## Pattern: allow-listed lake access (not free SQL)

MCP V7 registers four tools: `get_server_info`, `list_named_queries`, `run_named_query`, `run_named_write`. `execute_query` is not registered.

The **catalog** is compiled into the MCP package (`READ_OPS` / `WRITE_OPS`). Each label has required/optional params and a Python handler that runs curated Impala. Agents discover labels via `list_named_queries` and via Goal text. Invented SQL or unknown labels fail closed.

Claims labels (live lake): `get_claim_spine`, `get_claim_routing_signals`, `get_fnol_spine`, `get_fnol_routing_signals`, `list_adjuster_open_claims`, specialist views (`get_litigation_view`, `get_bi_view`, `get_subrogation_view`, `get_pd_view`, `get_deny_view`), `get_schema`, audit writes (`write_audit_event`, `promote_audit_run`, …), `create_litigation_task`, `create_pd_task`, `deny_claim`, and FNOL writes (`deny_fnol`, `close_fnol_incident_only`, `convert_fnol_to_claim`, `review_fnol`).

Audit lands in Iceberg (`agent_run_audit` / `agent_run_evidence`), partitioned by `run_id`. Impala mode is **table-append**; `promote_audit_run` is a no-op success (`mode=table_append`). Hive WAP branches are a later fork, not this path.

Think of the catalog as a **published data product API** over the same tables you would otherwise expose as views — except the consumer is an agent, and the contract is Git-reviewed (compiled handlers, or Workflow Data `catalog.yaml`) rather than a BI semantic layer.

### Studio catalog tool (`run_named_catalog`)

One Studio tool stands in for MCP `list_named_queries`, `run_named_query`, and `run_named_write`. It does not replace `build_claim_graph`, `validate_claim_graph`, or `route_claim`. `op` is `query`, `write`, or `list`.

The allow-list is Workflow Data `catalog/catalog.yaml` (`/workflow_data/catalog/catalog.yaml`), not the compiled MCP `READ_OPS` / `WRITE_OPS`. `package` selects the implementation:

| `package` | What a label runs |
|---|---|
| `claims` (default) | `handler:` calls `iceberg-mcp-server-claims`, or `sql:` runs one file under `catalog/sql` |
| `finserv` | `handler:` calls `iceberg-mcp-server-finserv` |
| `underwriting` | `handler:` calls `iceberg-mcp-server-underwriting` |
| `fixtures` | `fixture:` / `fixture_write:` reads or stubs JSON under Workflow Data `fixtures/`. No Impala |

Each label has exactly one of `handler`, `sql`, or `fixture` / `fixture_write`. Unknown labels, unknown params, and a label in the wrong `reads` / `writes` section fail closed. A `sql:` file is one statement. `${name}` is replaced only from bound params (`database` must match `^[A-Za-z_][A-Za-z0-9_]*$`). A semicolon or an unbound placeholder is rejected. Reads must start with `SELECT`, `WITH`, `SHOW`, or `DESCRIBE`. Writes must start with `INSERT`, `UPDATE`, or `DELETE`. `claim_id`, `case_id`, `fnol_id`, `party_id`, and `submission_id` alias onto each other so one tool serves claims, notices, submissions, and distributions. An FNOL id may be `88` or `FNOL-2026-00088`.

Claims `sql:` labels today are `get_fnol_spine` and `list_adjuster_open_claims`. The other claims labels in repo-root `catalog/catalog.yaml` are `handler:` and call the same Python as the claims MCP. Finserv and underwriting catalogs are handlers. Rollovers are `package: fixtures`.

`IMPALA_*` for `handler` and `sql` labels must be on the **tool** process. They are still not tool `UserParameters`. Fixture labels do not open Impala. Detach MCP on that agent when this tool is attached, or the other way around. Do not give the agent both.

## Pattern: session case JSON, Git schema

The schema is JSON in Git (`ontology/claims.json`, or a pack `ontology/*.json`). It is not stored in Atlas and not queried as a lake table.

`build_claim_graph` materializes **this run’s** case document: claim/policy/vehicle triangle fields (auto) or mapped literals/booleans (packs). Output is `SESSION_DIRECTORY/claim_{id}_case.json` (`/workspace` in Studio). That file is the only instance document. It is not written back to Iceberg.

`validate_claim_graph` checks required fields on that JSON (auto: exists / policy / vehicle / triangle). It is instance quality for routing, not a table-level ODCS contract.

Mapping from lake JSON → case JSON is code (claims builder) or `pack.yaml` field maps (generic builder). There is no runtime join from Atlas IRIs into the builder today.

## Pattern: probes + playbook as the router

`route_claim` evaluates Git playbook probes in priority order (CEL on case JSON; YAML `match` / `SELECT` still accepted). The first matching action wins (`next_step`, `agent_role`, `coworker`, `write`, `lane`, `allowed_tools`, `terminal`). Default action is human-review/wait.

A playbook may list `exception_probes`. Those probes are all scored. Any hit returns the playbook `exception_review` as `next_step`, with `exceptions` on the route JSON and `disposition` set to the later action that would have won once the exceptions are cleared. Underwriting uses this for document exceptions (low OCR confidence, statement of values, rental worksheet, 4-point, loss run, large loss, tenant roster) before appetite and price. The claims playbook does not set `exception_probes`. First match still wins there.

Probes bind CEL expressions to the case document (`litigation_indicator`, `triangle`, …). Rules are reviewed as YAML + CEL, not as prompt text and not as Iceberg UI config. Catalog labels still project lake facts onto that document.

The playbook can name specialists that have not been configured in Agent Studio yet (`SiuAgent`, `SettlementAgent`, `DataQualityAgent`). Orchestrator must Final Answer the route JSON rather than invent a Role. `DenyAgent` and `HumanCitationReview` are now configured in Agent Studio.

A **notice is not a claim**. First notice lives on `fnol` (`fnol_id` 88 / `FNOL-2026-00088`) until `convert_fnol_to_claim` inserts a `claim` row (`80000+fnol_id` → **80088**). `deny_fnol` never calls `deny_claim`. Claim chats stay `Please process claim 401.` for the seed PD file. FNOL chats are `Please process FNOL 88.` After convert, `Please process claim 80088` uses the claim playbook (PD on 80088; leave 401 alone). Convert-then-PD runbook: [fnol-path-demo.md](fnol-path-demo.md#3-convert-then-pd-claim-80088).

FNOL → payout is **not** one crew run. The claims platform (or BPA) writes Iceberg rows; this stack classifies the current snapshot. Re-chat the Orchestrator with the same claim id after the data changes (`Please process claim 401.`). Do not pass `run_id` or `next_step` in the chat. Live FNOL runbook: [fnol-path-demo.md](fnol-path-demo.md).

### Typical PD path (separate calls)

Live Studio runbook (Impala reset + Orchestrator chats on **401**): [pd-path-demo.md](pd-path-demo.md). Convert-then-PD on **80088**: [fnol-path-demo.md](fnol-path-demo.md#3-convert-then-pd-claim-80088). DENIED runbook (impairment flip on **404** + two chats, restore after): [deny-path-demo.md](deny-path-demo.md).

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

PD steps (`CollectIncidentReportNumber`, `WaitForIncidentNumber`, `RequestPoliceReport`, `DetermineFault`, `PdClaimsReview`) use `get_pd_view` then the playbook write. `CollectIncidentReportNumber` uses `create_pd_task` and inserts `claim_outbound_message` (SMS; no carrier) unless that purpose row already exists; it saves `claim_{id}_sms.txt` when `sms_written` is true. `WaitForIncidentNumber` is `write_audit_event` only. `RequestPoliceReport` cites `incident_report_number` from `claim_police_intake`, not claim id, and sets `letter_on_request`; that session letter via `save_claim_letter` is drafted only if the user asks. Settlement steps on this path still `write_audit_event`. `IssuePayment` means settlement work is due; the payment row still has to land in `claim_payment` from the claims platform. A later intake can then hit R1.1.

Denial: CLOSED stays **approved** (Closeout). DENIED is the other terminal status. R5.2 (cited `insured_operators`) is Human Review — view + audit, no `deny_claim`. R6.* coded exclusions (impairment/license, excluded/unlisted operator, policy not in force on `loss_date`) go to Deny Agent, which `UPDATE`s `claim_status_code` to `DENIED` (`AND … NOT IN ('CLOSED','DENIED')`). Live deny smokes flip **404** only (`PA-1003`) and restore afterward. Do not use **401** for deny. Repeatable runbook: [deny-path-demo.md](deny-path-demo.md).

## Pattern: two Studio filesystems

| | Workflow Data | Session / artifacts |
|---|---|---|
| Mount | `/workflow_data` (`WORKFLOW_DATA_DIRECTORY`) | `/workspace` (`SESSION_DIRECTORY`) |
| Access | Read-only | Read-write |
| Contents | Schema JSON, playbook, `pack.yaml`, exemplars, `catalog/catalog.yaml`, `catalog/sql/`, fixture packs also `fixtures/` | `claim_{id}_case.json`, validation JSON, route JSON, `claim_{id}_letter.txt` (R1.2 / R2.1), `claim_{id}_sms.txt` (R2.0) |
| Scope | All tools in the workflow | Same, per run |

Thin tools: each Studio tool is `tool.py` + `requirements.txt` only. Shared logic is `ins-claims-agent` pinned from git.

MCP is a **separate** `uvx` stdio process started by the workflow engine. It inherits engine env plus the MCP registration `env` block. It does **not** get the tool-sandbox `/workflow_data` mount. Lake credentials (`IMPALA_*`) live on that MCP env, not in tool `UserParameters`. `run_named_catalog` is the path that does see `/workflow_data`. Its `handler` and `sql` labels need the same `IMPALA_*` variables on the tool process instead.

## Pattern: domain packs (same control plane)

A **pack** swaps schema JSON, playbook, cosine exemplars, `catalog/catalog.yaml`, and (for fixtures) JSON payloads. Studio graph tools stay `build_claim_graph` / `claim_id`. One project attaches either that domain’s MCP server or `run_named_catalog` pointed at that catalog file. Claims MCP stays claims-only. The Studio catalog tool is the one that can serve claims, finserv, underwriting, or fixtures by `package`.

Claims today is the **default product**: walk-up to repo-root `ontology/` + `playbook/`. Do not move those trees until 402 has been proven from a pointer pack.

**Distributions (live):** Impala database `retirement_distributions` + MCP `iceberg-mcp-server-finserv` (`INS_FINSERV_MCP_V4`). Compiled labels only — no `PACK_ROOT`. Pack fixture JSON remains golden for `agent_studio/tests/test_packs.py`.

**Underwriting (live):** Impala database `underwriting` + MCP `iceberg-mcp-server-underwriting` (`INS_UW_MCP_V1`). Compiled labels only — no `PACK_ROOT`. Studio `claim_id` is the submission id. Pack fixture JSON remains golden for `agent_studio/tests/test_underwriting_pack.py`. Runbook: [packs/underwriting/README.md](../packs/underwriting/README.md).

**Rollovers:** fixture catalog, not Impala. `run_named_catalog` with `package: fixtures` reads `fixtures/` from Workflow Data. No `PACK_ROOT` on that tool. The claims MCP can still merge the same fixtures when `PACK_ROOT` is set. Details: [finserv-pattern-pack-status.md](finserv-pattern-pack-status.md).

## Pattern: agents as a thin control plane

| Agent | Tools | Job |
|---|---|---|
| Orchestrator | None | Sequence and handoff; user cannot skip it |
| Intake Agent | Catalog (MCP or `run_named_catalog`) + build/validate/route | Intake and one-shot catalog calls; stop after route |
| Routing | `pre_route_text` only | Coarse NL label; not authoritative when an id is present |
| Specialist | Same catalog path (+ `save_claim_letter` when mapped) | One view (if mapped) + playbook write |

CrewAI `Delegate` matches **Role**, not Name. Intake Role must be exactly `Intake Agent` (not `Manager agent`, which collides with Studio’s hierarchical Manager UI). Studio cutover: [`agent_studio/studio_tools/agents/manager_agent.md`](../agent_studio/studio_tools/agents/manager_agent.md).

The LLM is justified for NL ops and unstructured text. Hardship, RMD, ERISA, litigation, closeout, coded denial, and underwriting appetite, referral, and price are probe or catalog results.

## Governance (not on the runtime path)

| Concern | Today | Later |
|---|---|---|
| Schema → ontology bind | Implicit (SQL handlers + builder maps + Git schema JSON) | Atlas business metadata `ontology.iri` on table/column GUIDs |
| Access / masking | Impala principal on MCP, or on the `run_named_catalog` tool process; catalog fail-closed for SQL | Ranger policies; prefer tags from Atlas classifications |
| Contract / quality | MCP catalog or Workflow Data `catalog.yaml`, plus per-run case JSON validate | ODCS / Atlas contracts for **table** drift; do not replace instance validate |

Atlas is complementary catalog glue. It is not a triple store and not a SPARQL endpoint. Ranger does not define Claim vs LitigationCase. Session case JSON and `event_json` are outside Impala masking.

## What is intentionally not here

- Persistent triple store or SPARQL-in-MCP
- Agent-authored SQL, Ranger policies, or playbook rules
- Per-label MCP tools (labels stay catalog keys)
- Dual Atlas servers
- Packing claims until a second live product must share one Studio/MCP install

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
| `agent_role` | Playbook specialist id (audit JSON). Not the CrewAI Delegate string. |
| `coworker` | Exact CrewAI Role for Orchestrator Delegate (playbook YAML). Omit if unmapped. |
| `write` | Catalog write label; the specialist Goal owns the call. |
| `lane` | Routing bucket (litigation, BI, closeout, …). |
| `routing_reason` | One-sentence why this `next_step` (playbook copy, not LLM). |
| `routing_summary` | Ready-to-paste block: next step, lane, why, checks. Studio Observation leads with this. |
| `checks` | Evaluated probes as title + status (`assigned` / `did_not_apply`) + detail. Later playbook checks are omitted with `later_checks_not_run`. |
| `reason_probe_ids` | Probe ids evaluated this snapshot (audit / tests). Do not lead the chat with these. |
| `allowed_tools` | Catalog labels or Studio tools the specialist may call. |
| `terminal` | Router says this run is done (no further specialist). |
| Structured intake | User supplied a case/claim id. Playbook probes win over cosine. |

**MCP / audit**

| Term | Meaning |
|---|---|
| Named-query catalog | Allow-list: label → params → Impala handler, one SQL file, or a fixture. Compiled on MCP (`READ_OPS` / `WRITE_OPS`), or Workflow Data `catalog/catalog.yaml` for `run_named_catalog`. |
| Label | Catalog key (`get_claim_spine`). Not a registered MCP tool and not a separate Studio tool. |
| `run_named_catalog` | Studio tool. `op` is `query`, `write`, or `list`. Same labels as MCP `run_named_query` / `run_named_write`. Does not start MCP. |
| `package` | Catalog yaml key: `claims`, `finserv`, `underwriting`, or `fixtures`. Selects which handlers or fixture tree a label may call. |
| `handler` | Catalog label implemented by a Python function in the MCP package named by `package`. |
| `sql` | Catalog label implemented by one file under `catalog/sql`. `${name}` substitution. One statement. |
| MCP V7 | Current four-tool surface: info, list, named read, named write. |
| `READ_OPS` / `WRITE_OPS` | The two dicts that implement that catalog. |
| `event_json` | JSON body on `write_audit_event`. Known keys become typed columns; the full object is stored in `payload_json`. |
| Table-append / `mode=table_append` | Impala writes audit rows to main tables. No Iceberg branch. |
| Hive WAP branches | Write-audit-publish on Iceberg branches. Later Hive fork; not this path. |
| `write_audit_event` | Catalog write: `INSERT` one `agent_run_audit` row. |
| `create_litigation_task` | Catalog write: `INSERT` one `litigation_task` row from `run_id` + `event_json`. |
| `create_pd_task` | Catalog write: `INSERT` one `pd_task` row (`COLLECT_INCIDENT_NUMBER` / `REQUEST_POLICE_REPORT` / `DETERMINE_FAULT` / `PD_REVIEW`) and one `agent_run_audit` receipt. `COLLECT_INCIDENT_NUMBER` inserts `claim_outbound_message` unless that purpose row already exists (`sms_already_sent`). |
| `get_deny_view` | Catalog read: operator / policy / police business columns for deny and citation review (no PK/FK). |
| `deny_claim` | Catalog write: `UPDATE claim` to `DENIED` (refuses CLOSED and already-DENIED) plus an `agent_run_audit` receipt. Not used on `DenyAudit`. |
| `promote_audit_run` | No-op success on Impala (rows already on main). |
| Routing signals / `get_claim_routing_signals` | Named query for extra facts the graph and probes need (flags, related ids). |

**Studio / CrewAI**

| Term | Meaning |
|---|---|
| `Intake Agent` | Exact CrewAI **Role** string required for Delegate to structured intake. Not Studio’s hierarchical Manager. |
| Final Answer | CrewAI terminal reply. Orchestrator uses this when no coworker exists for a role. |
| Configured in Agent Studio | Name / Role / Backstory / Goal (and tools table) set on the agent in Agent Studio. |
| Workflow Data | Studio read-only tree: schema JSON, playbook, `pack.yaml`, exemplars, `catalog/catalog.yaml`, `catalog/sql/`, and `fixtures/` when `package` is `fixtures`. |
| `UserParameters` | Studio tool config fields. Do not put lake credentials here. |
| `WORKFLOW_DATA_DIRECTORY` | Env for the Workflow Data mount (`/workflow_data`). |
| `SESSION_DIRECTORY` | Env for per-run artifacts (`/workspace`). |
| Exemplars | Labeled NL snippets for cosine `pre_route_text`. |
| `save_claim_letter` | Studio tool: write `claim_{id}_letter.txt` when the user asks, or `claim_{id}_sms.txt` on CollectIncidentReportNumber when `sms_written` is true. Does not send mail or SMS. |

**Packs / demo**

| Term | Meaning |
|---|---|
| Pack | Directory that swaps schema JSON, playbook, exemplars, and (for offline tests) fixtures. Studio tool names stay the same. |
| `PACK_ROOT` | Host path on the **claims** MCP for rollover (and legacy) fixtures. Do not set on `iceberg-mcp-server-finserv` or `iceberg-mcp-server-underwriting`. Not used by `run_named_catalog` fixture packs. Those read Workflow Data `fixtures/`. |
| `PACK_ID` | Rejected for the live distributions demo. Finserv MCP is a compiled catalog, not a fixture bake-in. |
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
| `ontology/`, `playbook/` | Live claims schema JSON and router (402) |
| `catalog/` | Claims `catalog.yaml` and `sql/` for Studio `run_named_catalog` |
| `agent_studio/src/ins_claims_agent/named_catalog.py` | Studio catalog runner (handler, sql, or fixture) |
| `agent_studio/studio_tools/run_named_catalog/` | Thin Studio tool: `op` + `label` |
| `ddl/hive_iceberg/` | Iceberg DDL (claims, audit, `litigation_task`, `pd_task`); claims seed includes **404** deny file (`car_insurance_claims_seed_404.sql` for already-loaded lakes) |
| `docs/pd-path-demo.md` | Repeatable PD demo on claim 401 (Impala + Orchestrator) |
| `docs/deny-path-demo.md` | Repeatable DENIED demo on claim 404 (impairment flip + Orchestrator) |
| `mcp_forks/iceberg-mcp-server-claims/` | Impala MCP V7 + named catalog |
| `agent_studio/src/ins_claims_agent/` | Shared build / validate / route / pack loader |
| `agent_studio/studio_tools/` | Thin Studio tools + claims agents to configure in Agent Studio |
| `packs/` | Finserv demo domains (same intake sequence) |
