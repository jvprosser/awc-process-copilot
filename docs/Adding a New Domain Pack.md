# Adding a New Domain Pack (Worked Example: `loan_underwriting`)

This guide walks through adding a new domain pack using **Loan Underwriting** (`packs/loan_underwriting`) as a worked example. Adding a pack requires **zero edits** to `packages/entry-ops-core` or `mcp_tools/entry-ops-mcp`. The platform edits are adding the pack ID to `BUNDLES` in `scripts/build_awc_bundles.py` and wiring the pack into its target agent bundle.

Every live pack (`claims`, `fnol`, `fnol_voice`, `underwriting`, `retirement_distributions`, `retirement_rollovers`) uses `graph.builder: generic`. Case fields, CEL types, derived flags, and instance checks live in pack files.

---

## 1. Pack Directory Layout

Create `packs/loan_underwriting/` with the following layout:

```text
packs/loan_underwriting/
├── README.md                        # Cases and expected routes
├── pack.yaml                        # Pack ID, entry type, ontology, playbook, graph, intake labels
├── ontology/
│   └── loan_underwriting.json       # Case field schema and CEL types
├── playbook/
│   └── playbook.yaml                # Deterministic CEL probes, priorities/lanes, actions, checkpoints
├── catalog/
│   ├── catalog.yaml                 # Trino schema, allow-listed reads/writes, optional handlers
│   └── sql/                         # Single-statement Trino ANSI SQL files
│       ├── get_loan_spine.sql
│       ├── get_loan_routing_signals.sql
│       ├── get_credit_view.sql
│       ├── get_collateral_view.sql
│       └── list_underwriter_open_loans.sql
├── handlers/                        # Optional: pack-local Python handlers (lazy-loaded on call)
│   └── loan_handlers.py
├── exemplars.yaml                   # Optional: TF-IDF cosine exemplars for unstructured NL pre-routing and, when needed, view Q&A
├── templates.yaml                   # Optional: message/letter templates read by render_claim_message
├── precedents/                      # Optional: reviewed checkpoint markdown
└── fixtures/                        # Optional: offline pytest goldens (or runtime data if package: fixtures)

```

---

## 2. Define the Pack Manifest (`pack.yaml`)

`pack.yaml` configures how `entry-ops-core` and `entry-ops-mcp` intake, build, validate, and queue entries for the pack.

```yaml
id: loan_underwriting                # Optional; defaults to the directory name if omitted
entry_type: loan_application
case_id_param: claim_id              # Default. Catalog labels still bind the case id as claim_id
ontology: ontology/loan_underwriting.json
playbook: playbook/playbook.yaml
exemplars: exemplars.yaml

graph:
  builder: generic                   # generic is the only supported builder; omit to use the default
  case_class: LoanApplication
  literals:
    - application_status
    - loan_purpose
    - borrower_credit_tier
    - property_type
    - collateral_appraisal_status
    - requested_amount
    - debt_to_income_ratio
    - loan_to_value_ratio
    - credit_score
  booleans:
    - ofac_hit
    - income_docs_verified
    - appraisal_received
    - title_clear
  invariants:
    - id: case_exists
      cel: "case_exists == true"
      message: "Loan application does not exist."

intake:
  spine_label: get_loan_spine
  signals_label: get_loan_routing_signals
  queue_label: list_underwriter_open_loans   # Optional; omit if this pack has no open-work queue

```

* **`entry_type`:** Enforced fail-closed by `intake_and_route` and `query_view_for_question`. Mismatched `(pack_id, entry_type)` pairs are rejected.
* **`graph.builder`:** `generic` is the only accepted value. Any other name fails closed at pack load.
* **`graph.literals` & `graph.booleans`:** The generic builder copies fields listed under `literals` and coerces fields listed under `booleans` to native booleans. Numeric CEL types come from the ontology (`number`, `double`, `currency`, `integer`). There is no `graph` numeric-field list.
* **`graph.optional_booleans`:** Copied only when the lake value is present. A missing value stays off the case JSON.
* **`graph.derived_cel`:** Ordered CEL assignments written onto the case after flatten. Use `when_missing: true` to keep an already-present value.
* **`graph.invariants`:** Instance checks run by `validate_entry_graph`. If omitted, the default check is `case_exists == true`.
* **`graph.id_aliases` / `exclude_keys` / `source_fallbacks`:** Optional. Aliases copy the case id onto extra keys. Exclude keys stay off the case. Fallbacks read `spine.*` or `signals.*` paths and coerce with `id_str` or `optional_bool`.
* **`intake.queue_label`:** Optional. When omitted, `list_open_entries(pack_id, party_id)` returns `"no queue for this pack"`. Queue labels must require `party_id`.

---

## 3. Declare the Case Ontology (`ontology/loan_underwriting.json`)

The ontology is the case-field schema. CEL flatten reads these types. Keep `sql_generation.enabled` false.

```json
{
  "id": "loan_underwriting",
  "label": "Loan underwriting case JSON",
  "case_class": "LoanApplication",
  "sql_generation": { "enabled": false },
  "fields": {
    "case_exists": { "type": "boolean", "default": false, "nullable": false },
    "application_status": { "type": "string", "default": "", "nullable": false },
    "credit_score": { "type": "number", "default": 0.0, "nullable": false },
    "debt_to_income_ratio": { "type": "number", "default": 0.0, "nullable": false },
    "loan_to_value_ratio": { "type": "number", "default": 0.0, "nullable": false },
    "requested_amount": { "type": "number", "default": 0.0, "nullable": false },
    "ofac_hit": { "type": "boolean", "default": false, "nullable": false },
    "income_docs_verified": { "type": "boolean", "default": false, "nullable": false },
    "appraisal_received": { "type": "boolean", "default": false, "nullable": false },
    "title_clear": { "type": "boolean", "default": false, "nullable": false }
  }
}
```

Supported field types are `string`, `enum`, `double`, `currency`, `integer`, `boolean`, `date`, `number`, `string[]`, and `object[]`. Playbook CEL that compares amounts or scores needs a numeric ontology type.

---

## 4. Configure the Catalog, SQL, and Handlers (`catalog/`, `handlers/`)

### 4.1 `catalog/catalog.yaml`

Declare the Trino schema (`database:`), optional `handlers:` modules, and every allow-listed label under `reads:` and `writes:`. Each label must declare **exactly one** of `handler`, `sql`, or `fixture` (or `fixture_write: true` for fixture writes), and specify its parameters using `required`, `optional`, and (when using bare `?` in SQL) `binds`.

A SQL spine label on a generic pack must set `shape: generic_spine`. A SQL signals label may set `shape: generic_signals` and `checkpoints: true` so the runner attaches the latest `entry_checkpoint_response` rows.

Existing packs still declare `required: [claim_id]`. The catalog aliases `entry_id`, `claim_id`, `case_id`, `fnol_id`, and `submission_id` onto each other.

```yaml
database: loan_underwriting          # Required for Trino packs; omit only if package: fixtures

reads:
  get_loan_spine:
    sql: sql/get_loan_spine.sql
    shape: generic_spine
    required: [claim_id]
  get_loan_routing_signals:
    sql: sql/get_loan_routing_signals.sql
    shape: generic_signals
    checkpoints: true
    required: [claim_id]
  get_credit_view:
    sql: sql/get_credit_view.sql
    required: [claim_id]
  get_collateral_view:
    sql: sql/get_collateral_view.sql
    required: [claim_id]
  list_underwriter_open_loans:
    sql: sql/list_underwriter_open_loans.sql
    shape: rows
    required: [party_id]
    binds: [party_id]

writes:
  write_loan_decline:
    sql: sql/write_loan_decline.sql
    required: [claim_id, reason_code]
    optional: [notes, run_id]
  write_loan_condition:
    sql: sql/write_loan_condition.sql
    required: [claim_id, condition_type]
    optional: [notes, run_id]

```

> **Audit inserts are not a catalog write.** Keep `write: write_audit_event` on the playbook action. The specialist calls `record_audit_event(pack_id, run_id, event_json)`. Do not add `write_audit_event` or `append_agent_audit_event` to a Trino catalog. `run_named_write` rejects both labels. Domain writes (`promote_audit_run`, and the rest) stay on `run_named_write`.

> **Fixture-only packs:** To run a pack without Trino, set `package: fixtures` in `catalog.yaml`. Configure each read label with `fixture: fixtures/<label>` (pointing to a directory of `{claim_id}.json` files; `entry_id` is copied onto `claim_id` before lookup) and each write label with `fixture_write: true`. Fixture packs never open Trino, and fixture writes return `{"ok": true, "fixture": true}`. A fixture catalog may keep `write_audit_event` with `fixture_write: true` so `execute()` returns that shape. The MCP tool still rejects the label. `record_audit_event` on a fixture pack returns `mode: fixture`.

### 4.2 Trino ANSI SQL Rules (`catalog/sql/*.sql`)

Single-statement read/write labels require zero Python code. All `.sql` files must follow these rules:

* **Table qualification:** Use `"{catalog}"."{schema}"` (no `$` prefix) to reference the active Trino catalog and pack schema.
* **Value placeholders:** Use `${name}` for bound values (the runner converts `${name}` to `?` automatically). A bare `?` is accepted **only** when the catalog label explicitly declares `binds:`.
* **Numeric lake ids:** Cast BIGINT columns in SQL (`CAST(${claim_id} AS BIGINT)` or `CAST(? AS BIGINT)`).
* **Fail-closed safety:** One statement per file, no semicolons, reads must begin with `SELECT`, `WITH`, `SHOW`, or `DESCRIBE`, and writes with `INSERT`, `UPDATE`, or `DELETE`. `REFRESH` and `INVALIDATE METADATA` are rejected; `INSERT INTO TABLE` is rewritten to `INSERT INTO`.

Example (`catalog/sql/get_loan_spine.sql`):

```sql
SELECT
  loan_id AS claim_id,
  application_status,
  loan_purpose,
  requested_amount,
  property_type,
  borrower_credit_tier
FROM "{catalog}"."{schema}".loan_application
WHERE loan_id = CAST(${claim_id} AS BIGINT)

```

Example (`catalog/sql/get_credit_view.sql`):

```sql
SELECT
  loan_id AS claim_id,
  credit_score,
  debt_to_income_ratio,
  borrower_credit_tier,
  income_docs_verified
FROM "{catalog}"."{schema}".loan_credit_profile
WHERE loan_id = CAST(${claim_id} AS BIGINT)

```

### 4.3 Pack-Local Python Handlers (`handlers/loan_handlers.py`)

Use pack-local Python handlers for multi-statement reads, idempotent writes, or payload shaping that SQL `shape:` does not cover. A SQL spine with `shape: generic_spine` already returns `{"spine": row, "case_exists": ...}`.

**Handler contract:**

* Every handler accepts a single `params: dict` argument and returns a **JSON string** (`json.dumps(...)`).
* Import shared platform helpers exclusively from `entry_ops_mcp` (`trino_db`, `sql_utils`, `audit_writer`, `checkpoint_writer`)—never from another pack.
* Use `sql_utils.qualify(schema)` (takes one schema name and returns `"<catalog>"."<schema>"`).
* Expose `get_handlers() -> dict[str, Callable]`. Modules listed under `handlers:` are imported lazily only when a handler label runs.

```python
import json
from entry_ops_mcp import trino_db, sql_utils, checkpoint_writer


def get_loan_spine(params: dict) -> str:
    schema = params["database"]
    entry_id = str(params["claim_id"])
    q = sql_utils.qualify(schema)
    rows = trino_db.query_rows(
        f"SELECT loan_id AS claim_id, application_status, loan_purpose, "
        f"requested_amount, property_type, borrower_credit_tier "
        f"FROM {q}.loan_application WHERE loan_id = {sql_utils.sql_quote(entry_id)}"
    )
    spine = rows[0] if rows else {}
    return json.dumps({
        "claim_id": entry_id,
        "database": schema,
        "case_exists": bool(rows),
        "spine": spine,
    })


def get_loan_routing_signals(params: dict) -> str:
    schema = params["database"]
    entry_id = str(params["claim_id"])
    q = sql_utils.qualify(schema)
    rows = trino_db.query_rows(
        f"SELECT credit_score, debt_to_income_ratio, loan_to_value_ratio, "
        f"ofac_hit, income_docs_verified, appraisal_received, title_clear "
        f"FROM {q}.loan_signals WHERE loan_id = {sql_utils.sql_quote(entry_id)}"
    )
    signals = dict(rows[0]) if rows else {}
    cp_rows = trino_db.query_rows(checkpoint_writer.latest_checkpoint_sql(params["pack_id"], entry_id))
    signals["checkpoints"] = checkpoint_writer.checkpoints_from_rows(cp_rows)
    return json.dumps(signals)


def write_loan_decline(params: dict) -> str:
    schema = params["database"]
    entry_id = str(params["claim_id"])
    reason_code = str(params["reason_code"])
    q = sql_utils.qualify(schema)
    trino_db.execute_dml(
        f"INSERT INTO {q}.loan_decision (loan_id, decision, reason_code, created_at) "
        f"VALUES ({sql_utils.sql_quote(entry_id)}, 'DECLINED', "
        f"{sql_utils.sql_quote(reason_code)}, CURRENT_TIMESTAMP)"
    )
    return json.dumps({"ok": True, "claim_id": entry_id, "decision": "DECLINED"})


def write_loan_condition(params: dict) -> str:
    schema = params["database"]
    entry_id = str(params["claim_id"])
    condition_type = str(params["condition_type"])
    q = sql_utils.qualify(schema)
    trino_db.execute_dml(
        f"INSERT INTO {q}.loan_condition (loan_id, condition_type, created_at) "
        f"VALUES ({sql_utils.sql_quote(entry_id)}, {sql_utils.sql_quote(condition_type)}, CURRENT_TIMESTAMP)"
    )
    return json.dumps({"ok": True, "claim_id": entry_id, "condition_type": condition_type})


def get_handlers():
    return {
        "get_loan_spine": get_loan_spine,
        "get_loan_routing_signals": get_loan_routing_signals,
        "write_loan_decline": write_loan_decline,
        "write_loan_condition": write_loan_condition,
    }

```

If a label uses `handler:`, add the module under `handlers:` in `catalog.yaml`:

```yaml
handlers:
  - handlers/loan_handlers.py
```

> Do **not** register `record_checkpoint_input` under `writes:`. `run_named_write` refuses it; HITL checkpoints are written exclusively through `record_checkpoint_and_route`.

---

## 5. Author the Playbook (`playbook/playbook.yaml`)

Choose the routing mode that fits the domain:

* **`routing_mode: first_match`** *(default when omitted)* — Evaluates `priorities` top-to-bottom and stops at the first matching probe.
* **`routing_mode: parallel_lanes`** — Evaluates `exception_probes` first (routing to `exception_review`), then `blocking_priorities`, then independent `lanes` in parallel so multiple specialists can run concurrently in one turn.

Example (`packs/loan_underwriting/playbook/playbook.yaml`):

```yaml
routing_mode: parallel_lanes

exception_review:
  step: RESOLVE_DOC_EXCEPTIONS
  agent: LoanReviewAgent
  coworker: Loan Review Agent

exception_probes:
  - L0_MISSING_INCOME_DOCS

blocking_priorities:
  - L01_OFAC_SANCTIONS_HIT
  - L02_BELOW_MIN_CREDIT_SCORE
  - L40_CLEAN_AUTO_APPROVE

lanes:
  credit_analysis:
    - L20_DTI_EXCEPTION_GATE
    - L21_DTI_EXCEPTION_APPROVED
  collateral_appraisal:
    - L30_APPRAISAL_REQUIRED

# Every probe must appear in exactly one of exception_probes, blocking_priorities,
# or a single lane—overlaps fail closed at load time.
priorities:
  - L0_MISSING_INCOME_DOCS
  - L01_OFAC_SANCTIONS_HIT
  - L02_BELOW_MIN_CREDIT_SCORE
  - L20_DTI_EXCEPTION_GATE
  - L21_DTI_EXCEPTION_APPROVED
  - L30_APPRAISAL_REQUIRED
  - L40_CLEAN_AUTO_APPROVE

probes:
  L0_MISSING_INCOME_DOCS:
    cel: "!income_docs_verified"
  L01_OFAC_SANCTIONS_HIT:
    cel: "ofac_hit"
  L02_BELOW_MIN_CREDIT_SCORE:
    cel: "credit_score < 620"
  L20_DTI_EXCEPTION_GATE:
    cel: "debt_to_income_ratio > 0.43 && debt_to_income_ratio <= 0.50 && checkpoints.dti_exception_approved == ''"
  L21_DTI_EXCEPTION_APPROVED:
    cel: "debt_to_income_ratio > 0.43 && checkpoints.dti_exception_approved == 'APPROVE'"
  L30_APPRAISAL_REQUIRED:
    cel: "!appraisal_received || loan_to_value_ratio > 0.80"
  L40_CLEAN_AUTO_APPROVE:
    cel: "credit_score >= 720 && debt_to_income_ratio <= 0.36 && loan_to_value_ratio <= 0.75 && appraisal_received && title_clear"

actions:
  L01_OFAC_SANCTIONS_HIT:
    - when: ASK_TRUE
      step: HOLD_COMPLIANCE_FREEZE
      agent: LoanReviewAgent
      coworker: Loan Review Agent
      write: write_audit_event
  L02_BELOW_MIN_CREDIT_SCORE:
    - when: ASK_TRUE
      step: DECLINE_CREDIT_SCORE
      agent: CreditAnalystAgent
      coworker: Credit Analyst
      write: write_loan_decline
  L20_DTI_EXCEPTION_GATE:
    - when: ASK_TRUE
      step: REQUEST_DTI_EXCEPTION
      agent: HumanReviewAgent
      terminal: true                 # Omit coworker on HITL gates
      checkpoint_key: dti_exception_approved
      checkpoint_prompt: "DTI is between 43% and 50%. Approve a compensating-factor exception (APPROVE) or decline (DECLINE)?"
      allowed_values: ["APPROVE", "DECLINE"]
      checkpoint_context_fields:
        - requested_amount
        - credit_score
        - debt_to_income_ratio
        - loan_to_value_ratio
  L21_DTI_EXCEPTION_APPROVED:
    - when: ASK_TRUE
      step: RECORD_DTI_CONDITION
      agent: CreditAnalystAgent
      coworker: Credit Analyst
      write: write_loan_condition
  L30_APPRAISAL_REQUIRED:
    - when: ASK_TRUE
      step: ORDER_COLLATERAL_APPRAISAL
      agent: CollateralSpecialistAgent
      coworker: Collateral Specialist
      write: write_loan_condition
  L40_CLEAN_AUTO_APPROVE:
    - when: ASK_TRUE
      step: ISSUE_CLEAR_TO_CLOSE
      agent: LoanReviewAgent
      coworker: Loan Review Agent
      write: write_audit_event

default_action:
  step: HOLD_FOR_MANUAL_UNDERWRITING
  agent: HumanReviewAgent            # No coworker -> Orchestrator replies directly with routing_summary

```

Playbook invariants:

* Every `actions.<probe_id>` entry must be a **YAML list**.
* Delegation keys strictly off `coworker:`. Omitting `coworker` causes the Orchestrator to reply directly with `routing_summary` (or pause on `checkpoint_prompt`) without inventing a sub-agent.
* Declaring the same `checkpoint_key` with conflicting `allowed_values`, or placing a probe in more than one tier/lane, fails closed at load time.
* Checkpoint answers land on `checkpoints.<checkpoint_key>` for the next intake. Probe CEL reads that map.

---

## 6. Optional Pack Files

* **`exemplars.yaml`:** Add TF-IDF cosine exemplars if users will send unstructured natural-language prompts without an `entry_id`. If omitted, `pre_route_text` returns `{"needs_llm": true, "reason": "no_exemplars_for_pack"}`. Optional `view_qa_exemplars`, `view_qa_threshold`, and `view_qa_margin` enable `query_view_for_question` for named-id factual questions. Without those keys the tool returns `supported: false`. `pre_route_text` ignores the `view_qa_*` keys. Each view Q&A intent names one allow-listed read `view_label`. Spine, routing-signals, queue, `get_schema`, and `list_low_confidence_fields` are blocked. Optional `strip_fields` removes named keys from `view_data`.
* **`templates.yaml`:** Read by `render_claim_message` for the active pack when generating templated messages. (`save_entry_artifact` writes the text already passed by the caller and does not render `templates.yaml`.)
* **`precedents/<checkpoint_key>.md`:** Reviewed Team Precedent markdown. When a route opens that checkpoint, `intake_and_route` attaches the file as `checkpoint_precedent`. `get_checkpoint_precedent` returns the same file.

View Q&A excerpt:

```yaml
view_qa_threshold: 0.50
view_qa_margin: 0.03
view_qa_exemplars:
  CREDIT_VIEW_QA:
    view_label: get_credit_view
    phrases:
      - what is the credit score or debt to income ratio
      - borrower credit tier on the credit view
```

---

## 7. Provision Trino Iceberg DDL & Seeds

Add domain tables and repeatable seeds under `ddl/trino_iceberg/`:

1. `ddl/trino_iceberg/loan_underwriting_iceberg.sql` — Schema `"iceberg-base"."loan_underwriting"` and domain tables (`loan_application`, `loan_signals`, `loan_credit_profile`, `loan_decision`, `loan_condition`). New packs need no per-pack audit, evidence, or checkpoint DDL because those operational tables live in shared `"iceberg-base"."agent_ops"`.
2. `ddl/trino_iceberg/loan_underwriting_seed_data.sql` — Deterministic test rows covering each path (e.g., `5001` OFAC freeze, `5002` credit decline, `5003` DTI HITL gate + appraisal parallel lane, `5004` clean auto-approve).

---

## 8. Wire the Pack into an AWC 2.0 Agent Bundle

Attach `loan_underwriting` to an existing bundle (e.g., `agent_bundles/underwriting-copilot/`) or create a new bundle directory (e.g., `agent_bundles/loan-underwriting-copilot/`):

| File | What to Add / Update |
| --- | --- |
| `scripts/build_awc_bundles.py` | Add `"loan_underwriting"` to the target bundle's entry in `BUNDLES` so the build script vendors `packs/loan_underwriting/` (including `handlers/`) into `tools/entry-ops-mcp/`. Do not hand-edit `agent_bundles/*/tools/`. |
| `skills/loan_underwriting/SKILL.md` | YAML frontmatter (`name`, `description` trigger for loan application IDs) and concise domain guidance. Keep the literal `intake_and_route`. If the pack ships `view_qa_exemplars`, say that pure factual named-id questions call `query_view_for_question` and process/status turns call `intake_and_route` first. |
| `agents/<specialist>.md` | One file per distinct playbook `coworker:` string (`credit-analyst.md`, `collateral-specialist.md`, `loan-review-agent.md`) matching the exact `name` in frontmatter. Name each specialist's permitted `run_named_query` and `run_named_write` labels explicitly in its prompt. For `parallel_lanes`, define **Mode A** (blocking: execute write) and **Mode B** (parallel lane: read-and-propose only, no `run_named_write`). |
| `AGENTS.md` | Orchestrator tools are `intake_and_route`, `record_checkpoint_and_route`, `pre_route_text`, `list_open_entries`, `save_entry_artifact`, `send_email_message`, and `send_sms_message`. Add `query_view_for_question` only when the pack ships `view_qa_exemplars`. Document `pack_id="loan_underwriting"`, `entry_type="loan_application"`, parallel fan-out/merge (if using `parallel_lanes`), and HITL checkpoint reply handling. Process, status, and next-step turns call `intake_and_route`. A pure factual named-id question calls `query_view_for_question`. The orchestrator prompt does not call `run_named_query` or `run_named_write`. |
| `config.json` | Set `specVersion: "1.2.0"`, literal Trino hostname in `egressRules`, `allow` for intake, checkpoint, query, catalog, audit, and artifact tools, and `ask` for `send_email_message` and `send_sms_message`. Add `query_view_for_question` to `mcpServers[0].tools` and `permissions` when the pack ships `view_qa_exemplars`. |
| `guardrails.yaml` | Add loan underwriting terms to in-domain intent routing; keep PII masking scoped strictly to user-visible ingress/egress text. |

---

## 9. Test, Build & Validate in Agent Studio

1. **Add Offline Pytests:**
* Add a test suite (e.g., `packages/entry-ops-core/tests/test_loan_underwriting_pack.py`) covering every probe, blocking precedence, parallel lane fan-out, HITL checkpoint seeding/validation, `pre_route_text`, and `query_view_for_question` when the pack ships view Q&A exemplars.
* Run all suites:
* `pytest packages/entry-ops-core`
* `pytest mcp_tools/entry-ops-mcp`
* `pytest mcp_tools/pack-authoring-mcp`
* `pytest tests/`

Pack Studio can also validate a draft with `pack_authoring_mcp.validate.validate_pack_draft`.

2. **Build the Bundle Archive:**
* Run `python3 scripts/build_awc_bundles.py --bundle <bundle-name>` and verify the resulting `.tar.gz` archive is **<= 64 MiB**.

3. **Authoring Playground Smoke Test:**
* Upload the `.tar.gz` archive under **Assets → Agent Catalog → Upload Artifact** as a personal draft (leave publish unchecked).
* Open the editor, click **Validate** (zero errors), then click **Test**.
* Disable the Deep Agents `general-purpose` subagent in harness settings and run `/tools` to confirm the Orchestrator cannot see `run_named_query` or `run_named_write`.
* Run one blocking case (e.g., `5002`) and one parallel/HITL case (`5003`), then inspect the MLflow trace to confirm zero raw spine/signal leakage and expected `ask` approval cards on send tools.
* If the pack ships view Q&A, send one named-id factual question and confirm only `query_view_for_question` runs.

4. **Evaluate & Publish:**
* Add a test set under `evaluations/test_sets/loan-underwriting-ops.json`, verify against `deterministic-evaluator-v1.json`, and publish the versioned bundle to the Agent Catalog.

## Quickstart: Minimal `first_match` Pack (Linear Triage)

If your domain resolves to a single operational step per snapshot (no parallel lanes, no HITL checkpoints, no open-work queue), you can stand up a pack with SQL labels and no Python handlers.

### Minimal Layout (`packs/loan_triage/`)

```text
packs/loan_triage/
├── pack.yaml
├── ontology/
│   └── loan_triage.json
├── playbook/
│   └── playbook.yaml
└── catalog/
    ├── catalog.yaml
    └── sql/
        ├── get_loan_spine.sql
        ├── get_loan_signals.sql
        └── get_loan_summary.sql

```

### 1. `pack.yaml`

Omit `graph.builder` (defaults to `generic`) and `intake.queue_label` (`list_open_entries` returns `"no queue for this pack"`).

```yaml
id: loan_triage
entry_type: loan_application
ontology: ontology/loan_triage.json

graph:
  builder: generic
  literals:
    - credit_score
    - requested_amount
  booleans:
    - ofac_hit

intake:
  spine_label: get_loan_spine
  signals_label: get_loan_signals

```

### 2. `catalog/catalog.yaml` & SQL

Use `reads:` and `writes:` with `required:`/`optional:`, `"{catalog}"."{schema}"` for tables, and `${name}` for bound values. The spine label must set `shape: generic_spine`.

```yaml
# catalog/catalog.yaml
database: loan_underwriting

reads:
  get_loan_spine:
    sql: sql/get_loan_spine.sql
    shape: generic_spine
    required: [claim_id]
  get_loan_signals:
    sql: sql/get_loan_signals.sql
    shape: generic_signals
    required: [claim_id]
  get_loan_summary:
    sql: sql/get_loan_summary.sql
    required: [claim_id]

```

```sql
-- catalog/sql/get_loan_spine.sql
SELECT loan_id AS claim_id, application_status, credit_score, requested_amount, ofac_hit
FROM "{catalog}"."{schema}".loan_application
WHERE loan_id = CAST(${claim_id} AS BIGINT)

```

```sql
-- catalog/sql/get_loan_summary.sql
SELECT loan_id AS claim_id, application_status, credit_score, requested_amount
FROM "{catalog}"."{schema}".loan_application
WHERE loan_id = CAST(${claim_id} AS BIGINT)

```

### 3. `playbook/playbook.yaml` (`first_match`)

Omit `routing_mode` to use `first_match` (top-to-bottom evaluation, stopping at the first match). Every `actions.<probe_id>` entry must be a YAML list.

```yaml
priorities:
  - T01_OFAC_STOP
  - T02_LOW_CREDIT_DECLINE
  - T03_AUTO_APPROVE

probes:
  T01_OFAC_STOP:
    cel: "ofac_hit"
  T02_LOW_CREDIT_DECLINE:
    cel: "credit_score < 620"
  T03_AUTO_APPROVE:
    cel: "credit_score >= 720 && requested_amount <= 500000"

actions:
  T01_OFAC_STOP:
    - when: ASK_TRUE
      step: HOLD_COMPLIANCE_FREEZE
      agent: LoanReviewAgent
      coworker: Loan Review Agent
      write: write_audit_event
  T02_LOW_CREDIT_DECLINE:
    - when: ASK_TRUE
      step: DECLINE_CREDIT_SCORE
      agent: LoanReviewAgent
      coworker: Loan Review Agent
      write: write_audit_event
  T03_AUTO_APPROVE:
    - when: ASK_TRUE
      step: ISSUE_APPROVAL
      agent: LoanReviewAgent
      coworker: Loan Review Agent
      write: write_audit_event

default_action:
  step: HOLD_FOR_MANUAL_REVIEW
  agent: HumanReviewAgent            # No coworker -> Orchestrator replies directly with routing_summary

```

### 4. Zero-Python Fixture Alternative

To test the playbook above before Trino tables exist, replace `catalog/catalog.yaml` with:

```yaml
package: fixtures

reads:
  get_loan_spine:
    fixture: fixtures/get_loan_spine
    required: [claim_id]
  get_loan_signals:
    fixture: fixtures/get_loan_signals
    required: [claim_id]

writes:
  write_audit_event:
    fixture_write: true
    required: [run_id, event_json]

```

Place `{claim_id}.json` files (e.g., `5001.json` containing `{"spine": {...}}` and signals JSON) under `fixtures/get_loan_spine/` and `fixtures/get_loan_signals/`. No Trino connection is opened. A direct `execute()` of `write_audit_event` returns `{"ok": true, "fixture": true}`. The specialist still calls `record_audit_event`, which returns `mode: fixture` on this pack.

### 5. Wire & Build

1. Add `"loan_triage"` to the target bundle's list in `BUNDLES` inside `scripts/build_awc_bundles.py`.
2. Add `skills/loan_triage/SKILL.md` and `agents/loan-review-agent.md` to the target bundle.
3. Run `python3 scripts/build_awc_bundles.py --bundle <bundle-name>` and verify the `.tar.gz` archive is `<= 64 MiB`.

---

### Choosing Between `first_match` and `parallel_lanes`

| Dimension | `first_match` Quickstart | Full `parallel_lanes` Pack |
| --- | --- | --- |
| `routing_mode` in `playbook.yaml` | Omitted (default) | `routing_mode: parallel_lanes` |
| Playbook sections | `priorities`, `probes`, `actions`, `default_action` | Adds `exception_probes`, `exception_review`, `blocking_priorities`, `lanes` |
| Sub-agent execution | Single specialist per turn | Parallel ephemeral subagents (Mode B read-and-propose) + one consolidated write |
| Best for | Linear triage, compliance, fulfillment (FNOL, retirement) | Multi-track reviews where independent specialists progress simultaneously (underwriting) |
