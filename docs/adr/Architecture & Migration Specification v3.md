# Architecture & Migration Specification v3 (Final): AWC Agent Studio 2.0, Generic Entry Packs & Trino

**Status:** Frozen for Engineering Handoff (Grok / Cursor) — Ready for Backlog Item 2

**Target Platform:** Cloudera Anywhere Cloud (AWC) Agent Studio 2.0 (non-air-gapped)

**Query Engine:** Trino (`trino-python-client`, ANSI SQL, Knox SSO JWT)

**Cutover Strategy:** Clean cutover (delete repo-root `ontology/`, `playbook/`, `catalog/`, and `mcp_forks/` only after offline `pytest` invariants pass)

---

## 0. Frozen Engineering Contracts

1. **Bundle-local MCPB packaging & build-time vendoring:** AWC 2.0 requires folder MCPBs inside the agent bundle (`tools/<name>/manifest.json`); https catalog MCPBs do not run, and `skills/` only hold `SKILL.md` files. Both `tools/named-catalog-mcp/` and `tools/entry-runtime-mcp/` live inside each Agent Bundle (`mcp.json` references local `tools/<name>` paths only). The bundle build script must copy `packs/` from repo root into both vendored tool directories on every build—never edit vendored copies directly (prevents catalog/runtime drift; total bundle stays under 64 MiB).


2. **Read vs. Write MCP tool split:** Because AWC permissions and `trustAnnotations` apply per tool (not per argument), `named-catalog-mcp` exposes two MCP tools:
* `run_named_query(pack_id, op, label, entry_id?, entry_type?, params?)` (`op ∈ {"list", "query"}`) — annotated **read-only**, bundle permission: **Allow**.
* `run_named_write(pack_id, label, params)` — annotated **destructive**, bundle permission: **Ask** (triggers Plan Mode / approval card in interactive chat).


* *Unverified assumption:* AWC Test Set runs auto-approving `Ask` tools is unconfirmed in this repo and must be verified in Backlog Step 6 (authoring-playground run).


3. **PII masking boundary:** `guardrails.yaml` PII masking applies **only to user-visible ingress/egress text**. Tool payloads (`spine_json`, `signals_json`) passed into `build_entry_graph`, local session files (`ENTRY_SESSION_DIR`), and `event_json` audit payloads remain **unmasked** so CEL probes evaluate raw facts.


4. **`coworker`-only delegation & Final Answer fallback:** Delegation keys strictly off playbook `coworker`—**never** `agent_role`. When `coworker` is `null`/omitted (`F0` `FnolAlreadyTriaged` / `FnolAgent`, `DataQualityAgent`, `SiuAgent`, `SettlementAgent`, and default `HumanReviewOrWait` / `HumanReviewAgent`), the Orchestrator **Final Answers** the route JSON and never invokes a sub-agent.


5. **Cutover gate (`pytest` invariants):** Repo-root `ontology/`, `playbook/`, `catalog/`, and `mcp_forks/` are deleted only after offline `pytest` passes all invariants: claim 402 routes via `packs/claims/`, triangle builder & validation, **`build_fnol_case` & FNOL validation (`fnol_exists`, `has_policy`, `has_vehicle`)**, `F0`–`F7` + `F4b`, underwriting `9100`–`9103` (`exception_probes` + `disposition`), distributions `7001`–`7003` & `7011`–`7017`, rollovers `8001`–`8002`, `_parse_fnol_id` (`88` and `FNOL-2026-00088`), fail-closed SQL rules, fixture writes never opening Trino, and idempotent `deny_claim` / SMS writes.



---

## 1. Deployment Topology & Repository Layout

| Agent Bundle | Vendored Packs | Primary `entry_type` | Trino Schemas / Fixtures |
| --- | --- | --- | --- |
| **`claims-ops-agent`** | `claims`, `fnol` | `claim`, `fnol` | `car_insurance_claims` |
| **`underwriting-ops-agent`** | `underwriting` | `submission` | `underwriting` |
| **`finserv-ops-agent`** | `retirement_distributions`, `retirement_rollovers` | `distribution`, `rollover` | `retirement_distributions`, `fixtures/` |

* **Repo layout:** `packages/entry-ops-core/` (renamed from `ins-claims-agent`), `mcp_tools/{named-catalog-mcp,entry-runtime-mcp}/`, `packs/{claims,fnol,underwriting,retirement_distributions,retirement_rollovers}/`, `agent_bundles/{claims-ops-agent,underwriting-ops-agent,finserv-ops-agent}/`, `evaluations/`, and `ddl/trino_iceberg/` (catalog `iceberg-base`). `ddl/hive_iceberg/` stays until those Trino scripts have been applied on a cluster and the seed rows are selected back.
* **Out of scope:** deferred Atlas/Ranger ontology integration. `adjuster_gui/` is removed.


* **Runbooks:** `docs/pd-path-demo.md`, `docs/deny-path-demo.md`, and `docs/fnol-path-demo.md` use Trino ANSI SQL against `"iceberg-base"."car_insurance_claims"`.



---

## 2. Handler-to-SQL Inventory & Trino Migration

Absorb `mcp_forks/iceberg-mcp-server-{claims,finserv,underwriting}` into `named-catalog-mcp`, port `impyla` → `trino-python-client`, and delete `mcp_forks/`.

### 2.1 Execution Mode Inventory

| Pack | Single-Statement `catalog/sql/*.sql` (Trino ANSI SQL) | Python Handlers in `named-catalog-mcp` |
| --- | --- | --- |
| **`claims`** | `list_adjuster_open_claims`, `get_schema` (`SHOW TABLES FROM <catalog>.<schema>`, wrapped as `{database, tables}`) | `get_claim_spine`, `get_claim_routing_signals`, `get_litigation_view`, `get_bi_view`, `get_subrogation_view`, `get_pd_view`, `get_deny_view`, `write_audit_event`, `append_agent_audit_event`, `append_agent_audit_evidence`, `begin_agent_audit_run`, `promote_audit_run`, `promote_agent_audit_run`, `abandon_agent_audit_run`, `create_litigation_task`, `create_pd_task`, `deny_claim`

 |
| **`fnol`** | `get_fnol_spine` (runner wraps `{fnol_id, database, spine}` and coerces `vehicle_listed_on_policy`, `peril_covered` to booleans) | `get_fnol_routing_signals` (runs two queries, copies spine fields onto signal row, sets `fnol_exists: true`), `deny_fnol`, `close_fnol_incident_only`, `convert_fnol_to_claim` (`80000 + fnol_id`), `review_fnol`

 |
| **`underwriting`** | `list_underwriter_open_submissions`, `list_low_confidence_fields` (replace Impala `instr(...)` with Trino `strpos(...)` or `position(...)`), `get_schema` (`SHOW TABLES FROM`, wrapped as `{database, tables}`) | Spine/signals/views + write handlers: `write_submission_decline`, `write_quote_issuance`, `write_data_enrichment_request`, `write_referral_queue` |
| **`retirement_distributions`** | `get_schema` (`SHOW TABLES FROM`, wrapped as `{database, tables}`) | All finserv read handlers + `send_client_notice`; pack fixtures stay golden files for offline `pytest`

 |
| **`retirement_rollovers`** | — | **Fixture-only** (`package: fixtures`); branches before Trino, writes return `{ok: true, fixture: true}`

 |

### 2.2 Trino Connection, Knox JWT & SQL Safety

* **Catalog vs. Schema:** `TRINO_CATALOG` defaults to `iceberg-base`. Schema (`car_insurance_claims`, `underwriting`, `retirement_distributions`) comes from each pack's `catalog.yaml` `database:` key. Bundle `mcp.json` passes `trino_host` and `trino_catalog`.


* **Knox SSO Token Wiring:** `manifest.json` declares `${user_config.knox_jwt}` (marked sensitive; never literal in `env`/headers) and `TRINO_JWT_AUDIENCE`, passed via `trino.auth.JWTAuthentication(token)`. Fail closed if missing/expired. *(End-user JWT replaces the single `IMPALA_*` principal, so row visibility is per-user.)*
* **SQL Conversion & Safety:** Catalog identifiers may include a hyphen (`^[A-Za-z_][A-Za-z0-9_-]*$`). Schema and table identifiers stay `^[A-Za-z_][A-Za-z0-9_]*$`. Pack `.sql` files use DB-API `?`. Python handlers quote `"catalog"."schema".table` and still interpolate values with `sql_quote`. Drop `REFRESH`, `INVALIDATE METADATA`, and `INSERT INTO TABLE`; replace `CURRENT_TIMESTAMP()` with `CURRENT_TIMESTAMP`. Enforce one statement per pack `.sql` file, no semicolons, `SELECT`/`WITH`/`SHOW`/`DESCRIBE` for reads, `INSERT`/`UPDATE`/`DELETE` for writes; unknown `pack_id`/label/params fail closed. Keep `mode=table_append` and no-op `promote_audit_run`.



---

## 3. Generic Tool Contracts

### 3.1 `named-catalog-mcp`

* `entry_id` aliases **only** the case-id family (`claim_id`, `case_id`, `fnol_id`, `submission_id`). Non-case parameters (`run_id`, `event_json`, `evidence_json`, `party_id`, `database`) stay explicit in `params`.
* Preserve `_parse_fnol_id` (`88` and `FNOL-2026-00088` → integer `88`).



### 3.2 `entry-runtime-mcp` (Consolidated `uv` MCPB)

* **Session storage:** Writes `entry_{pack_id}_{entry_id}_case.json` to `ENTRY_SESSION_DIR` (local sandbox temp dir; `validate` and `route` never read files written by `named-catalog-mcp`). `validate_entry_graph` and `route_entry` accept `(pack_id, entry_id)` plus an optional inline `entry_json` override.
* **Three builders & validators in `entry-ops-core`:**
1. **Claims (`packs/claims/`):** Triangle builder; validates `policy`, `vehicle`, and `policy_covers_vehicle`.


2. **FNOL (`packs/fnol/`):** `build_fnol_case`; validates `fnol_exists`, `has_policy`, and `has_vehicle` (not triangle, not `case_exists`), and derives `claim_exists: false`, `converted_claim_id`, coverage/date normalization, and injury/peril/deductible flags.
3. **Generic (`underwriting`, `retirement_distributions`, `retirement_rollovers`):** `graph.builder: generic` with `pack.yaml` literal/boolean field maps; validates `case_exists`.




* **Routers & outputs:** Preserve first-match-wins (claims, FNOL, finserv) and `exception_probes` + `disposition` (underwriting). Preserve route JSON fields (`next_step`, `agent_role`, `coworker`, `write`, `lane`, `routing_reason`, `routing_summary`, `checks`, `reason_probe_ids`, `allowed_tools`, `terminal`, `task_type_code`, `letter_on_request`, `letter_note`, `later_checks_not_run`, `exceptions`, `disposition`).


* **`pre_route_text`:** Preserve TF-IDF cosine over `exemplars.yaml` (`needs_llm`, `structured_intake_supersedes`, `coworker`, `next_step`, threshold/margin); structured `entry_id` always supersedes cosine.


* **`save_entry_artifact`:** `artifact_type` is `letter` | `sms` (not `notice`). Letters write only on user request, except the police-report letter, which `create_pd_task` writes on `RequestPoliceReport`. SMS writes when `sms_written` is true.



---

## 4. Sub-Agent Delegation Map

Orchestrator targets (`Intake Agent`, `Routing Agent`) are invoked directly by `AGENTS.md` and are **not** playbook `coworker:` values. Specialist sub-agents are invoked **only** when `route_entry` returns a matching `coworker`.

### `claims-ops-agent`

| Target Type | Target / Playbook `coworker` | Sub-Agent File | Pack(s) |
| --- | --- | --- | --- |
| Orchestrator | `Intake Agent` | `agents/intake-agent.md` | `claims`, `fnol` |
| Orchestrator | `Routing Agent` | `agents/routing-agent.md` | `claims`, `fnol` (NL without ID) |
| Playbook `coworker` | `PD Claims Agent` | `agents/pd-claims-agent.md` | `claims` |
| Playbook `coworker` | `BI Claims Agent` | `agents/bi-claims-agent.md` | `claims` |
| Playbook `coworker` | `Litigation Agent` | `agents/litigation-agent.md` | `claims` |
| Playbook `coworker` | `Subrogation Agent` | `agents/subrogation-agent.md` | `claims` |
| Playbook `coworker` | `Closeout Agent` | `agents/closeout-agent.md` | `claims` |
| Playbook `coworker` | `Deny Agent` | `agents/deny-agent.md` | `claims`, `fnol` |
| Playbook `coworker` | `Human Review Agent` | `agents/human-review-agent.md` | `claims`, `fnol` |
| Playbook `coworker` | `FNOL Agent` | `agents/fnol-agent.md` | `fnol` |
| *(omitted / null)* | **None** — Final Answer route JSON | — | `F0` (`FnolAlreadyTriaged`), `DataQualityAgent`, `SiuAgent`, `SettlementAgent`, `HumanReviewOrWait`

 |

### `underwriting-ops-agent`

| Target Type | Target / Playbook `coworker` | Sub-Agent File | Pack(s) |
| --- | --- | --- | --- |
| Orchestrator | `Intake Agent` | `agents/intake-agent.md` | `underwriting` |
| Orchestrator | `Routing Agent` | `agents/routing-agent.md` | `underwriting` (NL without ID) |
| Playbook `coworker` | `Underwriting Review Agent` | `agents/underwriting-review-agent.md` | `underwriting` |
| Playbook `coworker` | `Underwriting Intake Specialist` | `agents/underwriting-intake-specialist.md` | `underwriting` |
| Playbook `coworker` | `Risk Engineering Specialist` | `agents/risk-engineering-specialist.md` | `underwriting` |
| Playbook `coworker` | `Senior Underwriter` | `agents/senior-underwriter.md` | `underwriting` |
| Playbook `coworker` | `Rating Specialist` | `agents/rating-specialist.md` | `underwriting` |
| *(omitted / null)* | **None** — Final Answer route JSON | — | `DataQualityAgent` (`FixDataQuality`, `AssignUnderwriter`)

 |

### `finserv-ops-agent`

| Target Type | Target / Playbook `coworker` | Sub-Agent File | Pack(s) |
| --- | --- | --- | --- |
| Orchestrator | `Intake Agent` | `agents/intake-agent.md` | All |
| Orchestrator | `Routing Agent` | `agents/routing-agent.md` | All (NL without ID) |
| Playbook `coworker` | `Distribution Ops Agent` | `agents/distribution-ops-agent.md` | `retirement_distributions` |
| Playbook `coworker` | `RMD Ops Agent` | `agents/rmd-ops-agent.md` | `retirement_distributions` |
| Playbook `coworker` | `Exception Queue Agent` | `agents/exception-queue-agent.md` | `retirement_distributions`, `retirement_rollovers` |
| Playbook `coworker` | `Client Communications Agent` | `agents/client-communications-agent.md` | `retirement_distributions` |
| Playbook `coworker` | `Compliance Ops Agent` | `agents/compliance-ops-agent.md` | `retirement_distributions` |
| Playbook `coworker` | `Closeout Agent` | `agents/closeout-agent.md` | `retirement_distributions`, `retirement_rollovers` |
| Playbook `coworker` | `ERISA Review Agent` | `agents/erisa-review-agent.md` | `retirement_rollovers` |
| Playbook `coworker` | `Rollover Ops Agent` | `agents/rollover-ops-agent.md` | `retirement_rollovers` |
| *(omitted / null)* | **None** — Final Answer route JSON | — | `DataQualityAgent`

 |

---

## 5. Implementation Backlog (Start at Item 2)

1. **~~Freeze Contracts:~~** Locked above (`docs/awc-v2-contracts.md`).
2. **Core Refactor (`entry-ops-core`):** Rename `claim_id` → `entry_id`/`entry_type`/`pack_id`; move `claims` to `packs/claims/`; split `packs/fnol/` with `build_fnol_case` and FNOL validation; pass all offline `pytest` invariants (Contract 5).
3. **Trino & `named-catalog-mcp`:** Absorb `mcp_forks/*`; port `impyla` → `trino-python-client` with `${user_config.knox_jwt}`; split `run_named_query` and `run_named_write`; convert SQL files (`instr` → `strpos`/`position`, `SHOW TABLES FROM`) and demo runbooks to Trino ANSI SQL; delete `mcp_forks/` and repo-root `ontology/`, `playbook/`, `catalog/`.
4. **`entry-runtime-mcp`:** Package consolidated `uv` MCPB (`manifest_version: "0.4"`, `ENTRY_SESSION_DIR`, inline `entry_json` override).
5. **AWC 2.0 Agent Bundles:** Build `claims-ops-agent`, `underwriting-ops-agent`, and `finserv-ops-agent` (`config.json` v1.2.0 with `egressRules` & Allow/Ask permissions, `guardrails.yaml`, `mcp.json` pointing to `tools/<name>`, `skills/*/SKILL.md`, all mapped `agents/*.md`, build script copying `packs/` into vendored tools).
6. **Evaluations & Approval Gate Check:** Generate AWC 2.0 Test Set JSONs (scoped to live seeds + Trino reset hooks) and `deterministic-evaluator-v1` JSON; run in authoring playground (`Auto` mode) to verify whether `Ask` writes auto-approve in Test Set mode, then pin Baseline.