All four blockers and the smaller gaps from Grok's review are locked in the updated brief below:

1. **Decoupled from `year(report_date)` partition key:** Changed the completed-report predicate (`pr` CTE and `get_pd_view` `police_reports` filter) to **`(narrative_summary IS NOT NULL AND TRIM(narrative_summary) <> '') OR report_datetime IS NOT NULL`**, removing `report_date` from the predicate. Stub rows can now set a real `report_date` (avoiding Iceberg null-partition edge cases) without tripping `has_police_report = true`.
2. **Locked stub `INSERT` IDs & delete-then-insert completion (no Iceberg `UPDATE`):** Claim `401` uses stub `police_report_id = 5300` (`loss_event_id = 301`, `claim_id = 401`, `report_date = DATE '2025-06-15'`, `agency_name`/`report_datetime`/`citation_issued_indicator`/`narrative_summary = NULL`), then deletes `5300` before inserting the full `5301` row (`COUNT(*) = 1` stays valid). Same delete-then-insert pattern for FNOL converted claim `80088`.
3. **SoR assumption confirmed:** `car_insurance_claims.police_report` is the upstream claims system-of-record table where the policyholder's incident number lands before the official report arrives; any leftover `incident_report_number` rows in `agent_ops.entry_checkpoint_response` are treated as non-routing residue.
4. **Explicit Iceberg pytest paths & `intake_incident_number_sql(claim_id, database)`:** Gate A explicitly runs `tests/`, `tests-iceberg-mcp-server-claims/`, `tests-iceberg-mcp-server-underwriting/`, and `tests-iceberg-mcp-server-finserv/`, and updates `pd_tasks.intake_incident_number_sql` to take `database` / `qualify(db)`.

Switch Grok to **Agent mode** and paste this brief.

```markdown
### Engineering Task (Locked — Execute Now): Read Policyholder `incident_report_number` from `"iceberg-base"."car_insurance_claims".police_report`

#### Goal
Move `incident_report_number` reads off `"iceberg-base"."agent_ops".entry_checkpoint_response` and onto the upstream claims system-of-record table `"iceberg-base"."car_insurance_claims".police_report` (`report_number`), keeping `agent_ops.entry_checkpoint_response` strictly for HITL checkpoint decisions.

*(SoR assumption confirmed: the claims platform writes `police_report.report_number` before the official report arrives. Leftover `incident_report_number` rows in `agent_ops.entry_checkpoint_response`, if any, are non-routing residue—`claim_tools.py` may keep loading all checkpoints into `signals.checkpoints`, and PD routing ignores that key in `signals.checkpoints`.)*

---

#### Locked Decisions (Follow Verbatim)
1. **Official-report predicate decoupled from partition column `report_date`:**
   Because `car_insurance_claims.police_report` is partitioned by `ARRAY['year(report_date)']`, do **not** use `report_date` to distinguish a stub row from a received official report. Lock the two predicates as:
   - **Incident number on file (`intake` / `has_incident_report_number`):**
     `report_number IS NOT NULL AND TRIM(report_number) <> ''`
   - **Official police report received (`pr` / `has_police_report` / `police_report_id` / `get_pd_view` `police_reports`):**
     `(narrative_summary IS NOT NULL AND TRIM(narrative_summary) <> '') OR report_datetime IS NOT NULL`
   With this split, a stub row can populate `report_date` (avoiding Iceberg null-partition issues) while keeping `agency_name`, `report_datetime`, `citation_issued_indicator`, and `narrative_summary` `NULL`, yielding `has_incident_report_number = true`, `incident_report_number = '<num>'`, `has_police_report = false`, `police_report_id = NULL`, and `police_reports = []` so `R2.1 RequestPoliceReport` fires cleanly.
2. **Stub `INSERT` and delete-then-insert completion (zero Iceberg `UPDATE`):**
   - **Claim `401` (`docs/pd-path-demo.md`):**
     - **Intake stub (triggers `R2.1 RequestPoliceReport`):** Insert `police_report_id = 5300`, `loss_event_id = 301`, `claim_id = 401`, `report_number = 'SPD-25-11887'`, `agency_name = NULL`, `report_datetime = NULL`, `report_date = DATE '2025-06-15'`, `citation_issued_indicator = NULL`, `narrative_summary = NULL`, `created_at = CURRENT_TIMESTAMP`.
     - **Complete official report (triggers `R2.2 DetermineFault`):** First `DELETE FROM "iceberg-base"."car_insurance_claims".police_report WHERE police_report_id = 5300`, then run the existing full `INSERT` for `police_report_id = 5301` (preserving `COUNT(*) = 1` and avoiding Iceberg `UPDATE`).
   - **Converted FNOL Claim `80088` (`docs/fnol-path-demo.md`):** Use the exact same pattern with a distinct stub `police_report_id` (different from the official report row ID in that doc), non-null `report_date`, `NULL` `agency_name`/`report_datetime`/`citation_issued_indicator`/`narrative_summary`, and delete the stub before inserting the full report row.
3. **`pd_tasks.intake_incident_number_sql` signature:** Update `intake_incident_number_sql` in `packs/claims/handlers/pd_tasks.py` to accept `database` (e.g., `(claim_id, database)`) and query `f"{qualify(database)}.police_report"`.
4. **Update all claims tests & run all iceberg suites explicitly** so zero `checkpoint_key = 'incident_report_number'` assertions remain in `packs/`, `mcp_tools/`, or the 5 named operating docs.

---

#### Scope & Boundaries
- **Edit:**
  - `packs/claims/handlers/claim_sql.py` (`pr` and `intake_latest`/`intake` CTEs)
  - `packs/claims/handlers/view_tools.py` (`get_pd_view`: `incident_report_number` and `police_reports` queries)
  - `packs/claims/handlers/pd_tasks.py` (`intake_incident_number_sql(claim_id, database)` and its caller in `create_pd_task`)
  - `packs/claims/ontology/claims.json` (`incident_report_number` description)
  - `docs/{pd-path-demo.md,fnol-path-demo.md,named-queries.md,architecture.md,probe-action-tests.md}`
  - Tests in `mcp_tools/entry-ops-mcp/tests-iceberg-mcp-server-claims/` (and `mcp_tools/entry-ops-mcp/tests/` if affected)
- **Do NOT edit:**
  - `ddl/trino_iceberg/` or `ddl/hive_iceberg/`
  - `packs/claims/playbook/playbook.yaml`, `packs/claims/pack.yaml`, `packs/README.md`
  - `outbound_message` or underwriting/finserv handlers
  - Any `AGENTS.md`, `agents/*.md`, `config.json`, or `mcp.json`
  - Hand-edited files under `agent_bundles/*/tools/` (rebuild via `scripts/build_awc_bundles.py`)

---

#### Workstream 1: Claims Handlers & Ontology
1. **`packs/claims/handlers/claim_sql.py` (`get_claim_routing_signals`):**
   - Update `pr` CTE:
     ```sql
     pr AS (
       SELECT COUNT(*) AS cnt,
              MIN(police_report_id) AS police_report_id
       FROM {qualify(db)}.police_report
       WHERE claim_id = {cid}
         AND (
           (narrative_summary IS NOT NULL AND TRIM(narrative_summary) <> '')
           OR report_datetime IS NOT NULL
         )
     ),
     ```
   - Update `intake_latest` and `intake` CTEs (preserving `intake.cnt` and `intake.incident_report_number` for the outer select):
     ```sql
     intake_latest AS (
       SELECT TRIM(report_number) AS incident_report_number,
              ROW_NUMBER() OVER (ORDER BY created_at DESC, police_report_id DESC) AS rn
       FROM {qualify(db)}.police_report
       WHERE claim_id = {cid}
         AND report_number IS NOT NULL
         AND TRIM(report_number) <> ''
     ),
     intake AS (
       SELECT COUNT(*) AS cnt,
              MAX(incident_report_number) AS incident_report_number
       FROM intake_latest
       WHERE rn = 1
     ),
     ```
2. **`packs/claims/handlers/view_tools.py` (`get_pd_view`):**
   - Read `incident_report_number` from `{qualify(db)}.police_report`:
     ```sql
     SELECT TRIM(report_number) AS incident_report_number
     FROM {qualify(db)}.police_report
     WHERE claim_id = {cid}
       AND report_number IS NOT NULL
       AND TRIM(report_number) <> ''
     ORDER BY created_at DESC, police_report_id DESC
     LIMIT 1
     ```
   - Filter the `police_reports` SELECT with the exact same completed-report predicate as `pr` (`AND ((narrative_summary IS NOT NULL AND TRIM(narrative_summary) <> '') OR report_datetime IS NOT NULL)`) so number-only stubs do not appear in `police_reports`.
3. **`packs/claims/handlers/pd_tasks.py`:**
   - Update `intake_incident_number_sql` to accept `database` and query `{qualify(database)}.police_report` with the same `TRIM(report_number)` / `ORDER BY created_at DESC, police_report_id DESC LIMIT 1` query, and pass `database` at its call site in `create_pd_task`.
4. **`packs/claims/ontology/claims.json`:**
   - Update `incident_report_number` description to reference `car_insurance_claims.police_report.report_number`.

---

#### Workstream 2: Operating Docs (5 Named Files)
Update `docs/pd-path-demo.md`, `docs/fnol-path-demo.md`, `docs/named-queries.md`, `docs/architecture.md`, and `docs/probe-action-tests.md`:
- Remove all `checkpoint_key = 'incident_report_number'` `INSERT`/`DELETE` snippets against `agent_ops.entry_checkpoint_response`.
- Apply Decision 2's full-column stub `INSERT` (`5300` for `401`, distinct stub ID for `80088`) with non-null `report_date` and `NULL` `agency_name`/`report_datetime`/`citation_issued_indicator`/`narrative_summary`, followed by `DELETE` of the stub + `INSERT` of the full official report row (`5301` for `401`).
- Update reset SQL to `DELETE FROM "iceberg-base"."car_insurance_claims".police_report WHERE claim_id = 401` (and `80088` in `fnol-path-demo.md`).

---

#### Workstream 3: Verification & Bundle Rebuild
1. Update existing tests in `mcp_tools/entry-ops-mcp/tests-iceberg-mcp-server-claims/` (and `mcp_tools/entry-ops-mcp/tests/` if affected), adding assertions that:
   - `claim_sql.py` `pr` CTE filters on `(narrative_summary IS NOT NULL AND TRIM(narrative_summary) <> '') OR report_datetime IS NOT NULL` (and does **not** filter on `report_date`), while `intake_latest` reads `report_number` from `car_insurance_claims.police_report`.
   - `get_pd_view` filters `police_reports` with the same completed-report predicate and reads `incident_report_number` from `car_insurance_claims.police_report`.
   - `pd_tasks.intake_incident_number_sql(claim_id, database)` and `create_pd_task` (`REQUEST_POLICE_REPORT`) read `incident_report_number` from `car_insurance_claims.police_report` and do not query `entry_checkpoint_response` for `incident_report_number`.
2. Run all test suites explicitly (including all three `tests-iceberg-mcp-server-*` directories) and report exact pass/fail counts:
   ```bash
   cd packages/entry-ops-core && PYTHONPATH=src python3 -m pytest
   cd mcp_tools/entry-ops-mcp && PYTHONPATH=src:../../packages/entry-ops-core/src python3 -m pytest tests/ tests-iceberg-mcp-server-claims/ tests-iceberg-mcp-server-underwriting/ tests-iceberg-mcp-server-finserv/
   cd mcp_tools/pack-authoring-mcp && PYTHONPATH=src:../../packages/entry-ops-core/src python3 -m pytest
   python3 -m pytest tests/

```

3. Rebuild all 5 bundles via `python3 scripts/build_awc_bundles.py` and confirm every `.tar.gz` archive passes `_audit_archive` and stays `<= 64 MiB`.
4. Confirm zero remaining references to `checkpoint_key = 'incident_report_number'` across `packs/`, `mcp_tools/`, and the 5 named operating docs (`docs/{pd-path-demo.md,fnol-path-demo.md,named-queries.md,architecture.md,probe-action-tests.md}`), then report `git status` and a concise diff summary.

```

```