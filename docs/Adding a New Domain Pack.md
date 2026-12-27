# Adding a New Domain Pack (Worked Example: `loan_underwriting`)

This guide walks through adding a new domain pack using **Loan Underwriting** (`packs/loan_underwriting`) as a worked example. Adding a pack requires **zero edits** to `packages/entry-ops-core` or `mcp_tools/entry-ops-mcp`. The only platform edit is adding the pack ID to `BUNDLES` in `scripts/build_awc_bundles.py` and wiring the pack into its target agent bundle.

---

## 1. Pack Directory Layout

Create `packs/loan_underwriting/` with the following layout:

```text
packs/loan_underwriting/
├── pack.yaml                        # Pack ID, entry type, graph builder, intake labels, field lists
├── playbook/
│   └── playbook.yaml                # Deterministic CEL probes, priorities/lanes, actions, checkpoints
├── catalog/
│   ├── catalog.yaml                 # Trino schema, allow-listed reads/writes, optional handlers
│   └── sql/                         # Single-statement Trino ANSI SQL files
│       ├── get_credit_view.sql
│       ├── get_collateral_view.sql
│       └── list_underwriter_open_loans.sql
├── handlers/                        # Optional: pack-local Python handlers (lazy-loaded on call)
│   └── loan_handlers.py
├── exemplars.yaml                   # Optional: TF-IDF cosine exemplars for unstructured NL pre-routing and, when needed, view Q&A
├── templates.yaml                   # Optional: message/letter templates read by render_claim_message
└── fixtures/                        # Optional: offline pytest goldens (or runtime data if package: fixtures)

```

---

## 2. Define the Pack Manifest (`pack.yaml`)

`pack.yaml` configures how `entry-ops-core` and `entry-ops-mcp` intake, build, validate, and queue entries for the pack.

```yaml
id: loan_underwriting                # Optional; defaults to the directory name if omitted
entry_type: loan_application

graph:
  builder: generic                   # generic (default if omitted) | triangle | fnol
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

intake:
  spine_label: get_loan_spine
  signals_label: get_loan_routing_signals
  queue_label: list_underwriter_open_loans   # Optional; omit if this pack has no open-work queue

```

* **`entry_type`:** Enforced fail-closed by `intake_and_route`; mismatched `(pack_id, entry_type)` pairs are rejected.
* **`graph.literals` & `graph.booleans`:** The generic builder copies fields listed under `literals` and coerces fields listed under `booleans` to native booleans. There is no separate numeric-field list.
* **`intake.queue_label`:** Optional. When omitted, `list_open_entries(pack_id, party_id)` returns `"no queue for this pack"`.

---

## 3. Configure the Catalog, SQL, and Handlers (`catalog/`, `handlers/`)

### 3.1 `catalog/catalog.yaml`

Declare the Trino schema (`database:`), optional `handlers:` modules, and every allow-listed label under `reads:` and `writes:`. Each label must declare **exactly one** of `handler`, `sql`, or `fixture` (or `fixture_write: true` for fixture writes), and specify its parameters using `required`, `optional`, and (when using bare `?` in SQL) `binds`.

```yaml
database: loan_underwriting          # Required for Trino packs; omit only if package: fixtures

handlers:                            # Optional; pack-relative .py path or dotted module path
  - handlers/loan_handlers.py

reads:
  get_loan_spine:
    handler: get_loan_spine
    required: [entry_id]
  get_loan_routing_signals:
    handler: get_loan_routing_signals
    required: [entry_id]
  get_credit_view:
    sql: sql/get_credit_view.sql
    required: [entry_id]
  get_collateral_view:
    sql: sql/get_collateral_view.sql
    required: [entry_id]
  list_underwriter_open_loans:
    sql: sql/list_underwriter_open_loans.sql
    required: [party_id]

writes:
  write_loan_decline:
    handler: write_loan_decline
    required: [entry_id, reason_code]
    optional: [notes, run_id]
  write_loan_condition:
    handler: write_loan_condition
    required: [entry_id, condition_type]
    optional: [notes, run_id]

```

> **Audit inserts are not a catalog write.** Keep `write: write_audit_event` on the playbook action. The specialist calls `record_audit_event(pack_id, run_id, event_json)`. Do not add `write_audit_event` or `append_agent_audit_event` to a Trino catalog. `run_named_write` rejects both labels. Domain writes (`promote_audit_run`, and the rest) stay on `run_named_write`.

> **Fixture-only packs:** To run a pack without Trino, set `package: fixtures` in `catalog.yaml`. Configure each read label with `fixture: fixtures/<label>` (pointing to a directory of `{claim_id}.json` files; `entry_id` is copied onto `claim_id` before lookup) and each write label with `fixture_write: true`. Fixture packs never open Trino, and fixture writes return `{"ok": true, "fixture": true}`. A fixture catalog may keep `write_audit_event` with `fixture_write: true` so `execute()` returns that shape. The MCP tool still rejects the label. `record_audit_event` on a fixture pack returns `mode: fixture`.

### 3.2 Trino ANSI SQL Rules (`catalog/sql/*.sql`)

Single-statement read/write labels require zero Python code. All `.sql` files must follow these rules:

* **Table qualification:** Use `"{catalog}"."{schema}"` (no `$` prefix) to reference the active Trino catalog and pack schema.
* **Value placeholders:** Use `${name}` for bound values (the runner converts `${name}` to `?` automatically). A bare `?` is accepted **only** when the catalog label explicitly declares `binds:`.
* **Fail-closed safety:** One statement per file, no semicolons, reads must begin with `SELECT`, `WITH`, `SHOW`, or `DESCRIBE`, and writes with `INSERT`, `UPDATE`, or `DELETE`. `REFRESH` and `INVALIDATE METADATA` are rejected; `INSERT INTO TABLE` is rewritten to `INSERT INTO`.

Example (`catalog/sql/get_credit_view.sql`):

```sql
SELECT
  loan_id AS entry_id,
  credit_score,
  debt_to_income_ratio,
  borrower_credit_tier,
  income_docs_verified
FROM "{catalog}"."{schema}".loan_credit_profile
WHERE loan_id = ${entry_id}

```

### 3.3 Pack-Local Python Handlers (`handlers/loan_handlers.py`)

Use pack-local Python handlers for:

1. **Spine & routing signals:** The default SQL shape returns `{"rows": [...]}`, whereas the generic builder reads a `spine` object or top-level fields (it does not lift `rows[0]`). Wrapping the spine query in a small handler returns `{"spine": row}` so every field under `graph.literals` and `graph.booleans` is projected onto the case JSON for CEL.
2. **Multi-statement or idempotent writes:** e.g., checking prior decisions before inserting and appending an audit receipt.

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
    entry_id = str(params["entry_id"])
    q = sql_utils.qualify(schema)
    rows = trino_db.query_rows(
        f"SELECT loan_id AS entry_id, application_status, loan_purpose, "
        f"requested_amount, property_type, borrower_credit_tier "
        f"FROM {q}.loan_application WHERE loan_id = {sql_utils.sql_quote(entry_id)}"
    )
    spine = rows[0] if rows else {}
    return json.dumps({"entry_id": entry_id, "database": schema, "spine": spine})


def get_loan_routing_signals(params: dict) -> str:
    schema = params["database"]
    entry_id = str(params["entry_id"])
    q = sql_utils.qualify(schema)
    rows = trino_db.query_rows(
        f"SELECT credit_score, debt_to_income_ratio, loan_to_value_ratio, "
        f"ofac_hit, income_docs_verified, appraisal_received, title_clear "
        f"FROM {q}.loan_signals WHERE loan_id = {sql_utils.sql_quote(entry_id)}"
    )
    signals = dict(rows[0]) if rows else {}
    cp_rows = trino_db.query_rows(checkpoint_writer.latest_checkpoint_sql(schema, entry_id))
    signals["checkpoints"] = checkpoint_writer.checkpoints_from_rows(cp_rows)
    return json.dumps(signals)


def write_loan_decline(params: dict) -> str:
    schema = params["database"]
    entry_id = str(params["entry_id"])
    reason_code = str(params["reason_code"])
    q = sql_utils.qualify(schema)
    trino_db.execute_dml(
        f"INSERT INTO {q}.loan_decision (loan_id, decision, reason_code, created_at) "
        f"VALUES ({sql_utils.sql_quote(entry_id)}, 'DECLINED', "
        f"{sql_utils.sql_quote(reason_code)}, CURRENT_TIMESTAMP)"
    )
    return json.dumps({"ok": True, "entry_id": entry_id, "decision": "DECLINED"})


def write_loan_condition(params: dict) -> str:
    schema = params["database"]
    entry_id = str(params["entry_id"])
    condition_type = str(params["condition_type"])
    q = sql_utils.qualify(schema)
    trino_db.execute_dml(
        f"INSERT INTO {q}.loan_condition (loan_id, condition_type, created_at) "
        f"VALUES ({sql_utils.sql_quote(entry_id)}, {sql_utils.sql_quote(condition_type)}, CURRENT_TIMESTAMP)"
    )
    return json.dumps({"ok": True, "entry_id": entry_id, "condition_type": condition_type})


def get_handlers():
    return {
        "get_loan_spine": get_loan_spine,
        "get_loan_routing_signals": get_loan_routing_signals,
        "write_loan_decline": write_loan_decline,
        "write_loan_condition": write_loan_condition,
    }

```

> Do **not** register `record_checkpoint_input` under `writes:`. `run_named_write` refuses it; HITL checkpoints are written exclusively through `record_checkpoint_and_route`.

---

## 4. Author the Playbook (`playbook/playbook.yaml`)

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

---

## 5. Optional Pack Files

* **`exemplars.yaml`:** Add TF-IDF cosine exemplars if users will send unstructured natural-language prompts without an `entry_id`. If omitted, `pre_route_text` returns `{"needs_llm": true, "reason": "no_exemplars_for_pack"}`. Optional `view_qa_exemplars`, `view_qa_threshold`, and `view_qa_margin` enable `query_view_for_question` for named-id factual questions. Without those keys the tool returns `supported: false`. `pre_route_text` ignores the `view_qa_*` keys. Each view Q&A intent names one allow-listed read `view_label`. Spine, routing-signals, queue, `get_schema`, and `list_low_confidence_fields` are blocked.
* **`templates.yaml`:** Read by `render_claim_message` for the active pack when generating templated messages. (`save_entry_artifact` writes the text already passed by the caller and does not render `templates.yaml`.)

---

## 6. Provision Trino Iceberg DDL & Seeds

Add domain tables and repeatable seeds under `ddl/trino_iceberg/`:

1. `ddl/trino_iceberg/loan_underwriting_iceberg.sql` — Schema `"iceberg-base"."loan_underwriting"`, domain tables (`loan_application`, `loan_signals`, `loan_credit_profile`, `loan_decision`, `loan_condition`), and the standard `agent_run_audit`, `agent_run_evidence`, and `entry_checkpoint_response` tables.
2. `ddl/trino_iceberg/loan_underwriting_seed_data.sql` — Deterministic test rows covering each path (e.g., `5001` OFAC freeze, `5002` credit decline, `5003` DTI HITL gate + appraisal parallel lane, `5004` clean auto-approve).

---

## 7. Wire the Pack into an AWC 2.0 Agent Bundle

Attach `loan_underwriting` to an existing bundle (e.g., `agent_bundles/underwriting-copilot/`) or create a new bundle directory (e.g., `agent_bundles/loan-underwriting-copilot/`):

| File | What to Add / Update |
| --- | --- |
| `scripts/build_awc_bundles.py` | Add `"loan_underwriting"` to the target bundle's entry in `BUNDLES` so the build script vendors `packs/loan_underwriting/` (including `handlers/`) into `tools/entry-ops-mcp/`. |
| `skills/loan_underwriting/SKILL.md` | YAML frontmatter (`name`, `description` trigger for loan application IDs) and concise domain guidance.

 |
| `agents/<specialist>.md` | One file per distinct playbook `coworker:` string (`credit-analyst.md`, `collateral-specialist.md`, `loan-review-agent.md`) matching the exact `name` in frontmatter. Name each specialist's permitted `run_named_query` and `run_named_write` labels explicitly in its prompt. For `parallel_lanes`, define **Mode A** (blocking: execute write) and **Mode B** (parallel lane: read-and-propose only, no `run_named_write`).

 |
| `AGENTS.md` | Keep Orchestrator tools narrowed to `intake_and_route`, `record_checkpoint_and_route`, `pre_route_text`, and `list_open_entries`. Add `query_view_for_question` only when the pack ships `view_qa_exemplars`. Document `pack_id="loan_underwriting"`, `entry_type="loan_application"`, parallel fan-out/merge (if using `parallel_lanes`), and HITL checkpoint reply handling. |

 |
| `config.json` | Set `specVersion: "1.2.0"`, literal Trino hostname in `egressRules`, `allow` for read/intake tools, and `ask` for `record_checkpoint_and_route` and `run_named_write`.

 |
| `guardrails.yaml` | Add loan underwriting terms to in-domain intent routing; keep PII masking scoped strictly to user-visible ingress/egress text.

 |

---

## 8. Test, Build & Validate in Agent Studio

1. **Add Offline Pytests:**
* Add a test suite (e.g., `packages/entry-ops-core/tests/test_loan_underwriting_pack.py`) covering every probe, blocking precedence, parallel lane fan-out, HITL checkpoint seeding/validation, and `pre_route_text`.
* Run all suites:
* `pytest packages/entry-ops-core`
* `pytest mcp_tools/entry-ops-mcp`
* `pytest tests/test_trino_ddl.py`




2. **Build the Bundle Archive:**
* Run `python scripts/build_awc_bundles.py` and verify the resulting `.tar.gz` archive is **<= 64 MiB**.




3. **Authoring Playground Smoke Test:**
* Upload the `.tar.gz` archive under **Assets → Agent Catalog → Upload Artifact** as a personal draft (leave publish unchecked).


* Open the editor, click **Validate** (zero errors), then click **Test**.
* Disable the Deep Agents `general-purpose` subagent in harness settings and run `/tools` to confirm the Orchestrator cannot see `run_named_query` or `run_named_write`.


* Run one blocking case (e.g., `5002`) and one parallel/HITL case (`5003`), then inspect the MLflow trace to confirm zero raw spine/signal leakage and expected `ask` approval cards.


4. **Evaluate & Publish:**
* Add a test set under `evaluations/test_sets/loan-underwriting-ops.json`, verify against `deterministic-evaluator-v1.json`, and publish the versioned bundle to the Agent Catalog.

## Quickstart: Minimal `first_match` Pack (Linear Triage)

If your domain resolves to a single operational step per snapshot (no parallel lanes, no HITL checkpoints, no open-work queue), you can stand up a pack with four files.

> **SQL-only vs. spine shaping:** Single-statement views, queues, and simple writes require zero Python (`sql: sql/<name>.sql`). However, because the default SQL runner returns `{"rows": [...]}` while the generic builder reads a `spine` object or top-level fields, a live Trino pack still needs either a small `handlers/` wrapper for its spine/signals labels or `package: fixtures` for a strictly zero-Python prototype.

### Minimal Layout (`packs/loan_triage/`)

```text
packs/loan_triage/
├── pack.yaml
├── playbook/
│   └── playbook.yaml
├── catalog/
│   ├── catalog.yaml
│   └── sql/
│       └── get_loan_summary.sql
└── handlers/
    └── triage_handlers.py           # Omit if using package: fixtures

```

### 1. `pack.yaml`

Omit `graph.builder` (defaults to `generic`) and `intake.queue_label` (`list_open_entries` returns `"no queue for this pack"`).

```yaml
id: loan_triage
entry_type: loan_application

graph:
  literals:
    - credit_score
    - requested_amount
  booleans:
    - ofac_hit

intake:
  spine_label: get_loan_spine
  signals_label: get_loan_signals

```

### 2. `catalog/catalog.yaml` & `catalog/sql/get_loan_summary.sql`

Use `reads:` and `writes:` with `required:`/`optional:`, `"{catalog}"."{schema}"` for tables, and `${name}` for bound values.

```yaml
# catalog/catalog.yaml
database: loan_underwriting

handlers:
  - handlers/triage_handlers.py      # Returns {"spine": row} and signals JSON

reads:
  get_loan_spine:
    handler: get_loan_spine
    required: [entry_id]
  get_loan_signals:
    handler: get_loan_signals
    required: [entry_id]
  get_loan_summary:
    sql: sql/get_loan_summary.sql
    required: [entry_id]

```

```sql
-- catalog/sql/get_loan_summary.sql
SELECT loan_id AS entry_id, application_status, credit_score, requested_amount
FROM "{catalog}"."{schema}".loan_application
WHERE loan_id = ${entry_id}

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

To test the playbook above before Trino tables exist, delete `handlers/` and replace `catalog/catalog.yaml` with:

```yaml
package: fixtures

reads:
  get_loan_spine:
    fixture: fixtures/get_loan_spine
    required: [entry_id]
  get_loan_signals:
    fixture: fixtures/get_loan_signals
    required: [entry_id]

writes:
  write_audit_event:
    fixture_write: true
    required: [run_id, event_json]

```

Place `{entry_id}.json` files (e.g., `5001.json` containing `{"spine": {...}}` and signals JSON) under `fixtures/get_loan_spine/` and `fixtures/get_loan_signals/`. No Trino connection is opened. A direct `execute()` of `write_audit_event` returns `{"ok": true, "fixture": true}`. The specialist still calls `record_audit_event`, which returns `mode: fixture` on this pack.

### 5. Wire & Build

1. Add `"loan_triage"` to the target bundle's list in `BUNDLES` inside `scripts/build_awc_bundles.py`.
2. Add `skills/loan_triage/SKILL.md` and `agents/loan-review-agent.md` to the target bundle.
3. Run `python scripts/build_awc_bundles.py` and verify the `.tar.gz` archive is `<= 64 MiB`.



---

### Choosing Between `first_match` and `parallel_lanes`

| Dimension | `first_match` Quickstart | Full `parallel_lanes` Pack |
| --- | --- | --- |
| `routing_mode` in `playbook.yaml` | Omitted (default) | `routing_mode: parallel_lanes` |
| Playbook sections | `priorities`, `probes`, `actions`, `default_action` | Adds `exception_probes`, `exception_review`, `blocking_priorities`, `lanes` |
| Sub-agent execution | Single specialist per turn | Parallel ephemeral subagents (Mode B read-and-propose) + one consolidated write |
| Best for | Linear triage, compliance, fulfillment (FNOL, Retirement) | Multi-track reviews where independent specialists progress simultaneously (Underwriting, multi-lane Claims)

 |