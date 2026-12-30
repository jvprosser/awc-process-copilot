Both blockers and all nine gaps from the review are locked in the revised brief below:

* **Blocker 1 (`agent_ops.entry_document` writes):** `save_entry_document` now synchronously inserts the 18-column `OUTBOUND` row into `"<catalog>"."<entry_document_schema>".entry_document` right after CDF returns `201` (with CDF's outbound HTTP route acting strictly as the WORM S3 proxy, while CDF's inbound pipelines write `INBOUND` rows—zero dual-writes and immediate read-after-write visibility for `list_entry_documents` / `read_entry_document`).
* **Blocker 2 (`packs/claims/handlers/pd_tasks.py`):** Added `pd_tasks.py` to scope and split the internal Python helper `document_store.save_entry_document(..., playbook_required=False)` from the LLM-facing MCP tool `save_entry_artifact` (which hardcodes `playbook_required=False`). `RequestPoliceReport` now writes through the new CDF + `entry_document` + `agent_run_evidence` pipeline while `packages/entry-ops-core/` stays untouched.
* **All 9 gaps locked:** Live `send_*` fails closed without a valid `run_id`; `nifi_flowfile_uuid` validated consistently as an optional string; `audit_writer.py` added to scope with `entry_id → claim_id` column mapping; the three `*-messages/SKILL.md` files unlocked for arg alignment only; `"iceberg-base"."agent_ops"` quoted cleanly alongside `00_schemas.sql` + `ddl/hive_iceberg/` untouched + Gate B DDL/grant prerequisite; single-statement SQL rules; `egressRules` matched to existing bundle syntax; Orchestrator vs. specialist read-tool ownership locked; and `pd-claims-agent.md` updated with the full clean-slate `save_entry_artifact` arg list.

```markdown
### Engineering Task (Locked — Clean Slate): Pack-Independent Document Storage, CDF HTTPS Client & Forensic Receipts (`entry-ops-mcp`)

#### Goal
Implement a clean-slate, pack-independent document storage and forensics layer in `entry-ops-mcp` backed by:
1. A single shared Trino/Iceberg metadata table: `"iceberg-base"."agent_ops".entry_document`.
2. A thin HTTPS client (`entry_ops_mcp/document_store.py`) talking to a single Cloudera DataFlow (CDF) document gateway host (one host in `egressRules`; zero S3 SDKs, zero S3 credentials, and zero Kafka clients in the MCP sandbox). CDF's outbound HTTP endpoint proxies WORM S3 `PUT` (and its read endpoint proxies WORM S3 `GET`), while `entry-ops-mcp` synchronously writes the `OUTBOUND` row to `agent_ops.entry_document` so `list_entry_documents` and `read_entry_document` see live saves immediately with zero dual-writes.
3. Synchronous, **PII-free** cryptographic forensic receipts written by `entry-ops-mcp` to `"<catalog>"."<pack_database>".agent_run_evidence` on every outbound artifact save (including `packs/claims/handlers/pd_tasks.py`'s `RequestPoliceReport` letter) and `"<catalog>"."<pack_database>".agent_run_audit` on `send_email_message` / `send_sms_message`.

Clean-slate rule: **Do not add cutover shims, legacy fallback paths, or backwards-compatibility wrappers.** Replace the live local-disk path directly and update all in-repo callers and tests to the new signatures.

---

#### Inspect First (Read-Only, Before Editing)
1. `mcp_tools/entry-ops-mcp/src/entry_ops_mcp/server.py`, `audit_writer.py`, `stub_store.py`, `trino_db.py`, `intake.py`, `manifest.json`, and `pyproject.toml`.
2. Grep repo-wide for all callers/tests of `save_entry_artifact`, `entry_ops_core.entry`, `send_email_message`, and `send_sms_message` (specifically inspect `packs/claims/handlers/pd_tasks.py` around lines 250–310).
3. `ddl/trino_iceberg/00_schemas.sql` (if present), existing `ddl/trino_iceberg/*.sql`, and `tests/test_trino_ddl.py`.
4. `agent_bundles/{claims-copilot,underwriting-copilot,finserv-copilot,fnol-voice-copilot}/{config.json,mcp.json,AGENTS.md}` — specifically check how `egressRules` currently writes `trino_host` (literal hostname vs. `${user_config.trino_host}`).
5. `agent_bundles/claims-copilot/agents/pd-claims-agent.md` and `agent_bundles/{claims-copilot/skills/claims-messages,underwriting-copilot/skills/underwriting-messages,finserv-copilot/skills/finserv-messages}/SKILL.md`.
6. `tests/test_bundle_routing_guards.py` and `scripts/build_awc_bundles.py`.

#### Scope & Boundaries
- **Edit / Add:**
  - `ddl/trino_iceberg/agent_ops_entry_document.sql` (new)
  - `ddl/trino_iceberg/00_schemas.sql` (if present, add `CREATE SCHEMA IF NOT EXISTS "iceberg-base"."agent_ops";`)
  - `tests/test_trino_ddl.py`
  - `mcp_tools/entry-ops-mcp/src/entry_ops_mcp/document_store.py` (new)
  - `mcp_tools/entry-ops-mcp/src/entry_ops_mcp/server.py`, `audit_writer.py` (only if needed to export/adapt helpers), `stub_store.py`, `manifest.json`
  - `packs/claims/handlers/pd_tasks.py` (and any other live pack handler found in Inspect First that still imports `entry_ops_core.entry.save_entry_artifact`)
  - `mcp_tools/entry-ops-mcp/tests/test_document_store.py` (new) + update existing `save_entry_artifact` / `send_*` / `pd_tasks` unit tests to the clean-slate signatures
  - `agent_bundles/{claims-copilot,underwriting-copilot,finserv-copilot,fnol-voice-copilot}/{config.json,mcp.json}`
  - `agent_bundles/{claims-copilot,underwriting-copilot,finserv-copilot}/AGENTS.md`
  - `agent_bundles/claims-copilot/agents/pd-claims-agent.md` (body instructions only; keep YAML frontmatter `description` and `tools:` unchanged)
  - `agent_bundles/{claims-copilot/skills/claims-messages,underwriting-copilot/skills/underwriting-messages,finserv-copilot/skills/finserv-messages}/SKILL.md` (arg alignment only)
  - `tests/test_bundle_routing_guards.py` (only if it asserts a closed tool/permission list)
- **Do NOT edit:**
  - `packages/entry-ops-core/` (preserve Trino-free, HTTP-free contract)
  - `ddl/hive_iceberg/` (leave untouched)
  - `mcp_tools/pack-authoring-mcp/` or `agent_bundles/pack-studio-copilot/`
  - Any `packs/*/playbook/playbook.yaml` or `packs/*/catalog/catalog.yaml`
  - Any specialist YAML frontmatter `description` or `tools:` lists, or non-messaging `SKILL.md` files
  - Hand-edited files under `agent_bundles/*/tools/` (always rebuild via `scripts/build_awc_bundles.py`)
  - Unrelated dirty files already on the branch (do not stash or revert)
- **Dependencies:** Use Python stdlib (`urllib.request`, `hashlib`, `json`, `uuid`, `urllib.parse`) or an HTTP library already pinned in `mcp_tools/entry-ops-mcp/pyproject.toml`. Do **not** add `boto3`, `botocore`, or Kafka client packages.

---

#### Workstream 1: Shared Trino/Iceberg DDL (`ddl/trino_iceberg/agent_ops_entry_document.sql`)
1. Create `ddl/trino_iceberg/agent_ops_entry_document.sql` using pure Trino ANSI Iceberg v2 SQL (quoted schema matching existing Trino DDL; must pass `sqlglot.parse(..., read="trino")` with zero Hive/Impala syntax):
   ```sql
   CREATE SCHEMA IF NOT EXISTS "iceberg-base"."agent_ops";

   CREATE TABLE IF NOT EXISTS "iceberg-base"."agent_ops".entry_document (
     document_id        VARCHAR,
     event_id           VARCHAR,
     pack_id            VARCHAR,
     entry_type         VARCHAR,
     entry_id           VARCHAR,
     run_id             VARCHAR,
     direction          VARCHAR,
     doc_type           VARCHAR,
     mime_type          VARCHAR,
     content_uri        VARCHAR,
     object_version_id  VARCHAR,
     sha256             VARCHAR,
     byte_size          BIGINT,
     ocr_confidence     DOUBLE,
     source_system      VARCHAR,
     created_by         VARCHAR,
     created_at         TIMESTAMP(6),
     metadata_json      VARCHAR
   ) WITH (
     format = 'PARQUET',
     format_version = 2,
     partitioning = ARRAY['pack_id', 'day(created_at)']
   );

```

2. If `ddl/trino_iceberg/00_schemas.sql` exists, add `CREATE SCHEMA IF NOT EXISTS "iceberg-base"."agent_ops";` there too while keeping the idempotent `CREATE SCHEMA` at the top of `agent_ops_entry_document.sql`. Leave `ddl/hive_iceberg/` untouched.
3. Update `tests/test_trino_ddl.py` to assert `agent_ops_entry_document.sql` parses cleanly under Trino dialect and defines `"agent_ops".entry_document` with all required columns (`document_id`, `event_id`, `pack_id`, `entry_type`, `entry_id`, `run_id`, `direction`, `doc_type`, `mime_type`, `content_uri`, `object_version_id`, `sha256`, `byte_size`, `ocr_confidence`, `source_system`, `created_by`, `created_at`, `metadata_json`).

---

#### Workstream 2: CDF HTTPS Client & Pack-Independent Store (`mcp_tools/entry-ops-mcp/src/entry_ops_mcp/document_store.py`)

Implement a single pack-independent module with **zero pack-name hardcoding**:

1. **Configuration (read from env; fail closed in live mode when required config is missing or invalid):**
* `CDF_DOC_GATEWAY_HOST` (bare hostname, no scheme or trailing `/`)
* `CDF_DOC_GATEWAY_PORT` (default `"443"`; validate numeric port `1..65535`)
* `CDF_DOC_GATEWAY_SCHEME` (default `"https"`; allow only `"https"` or `"http"`)
* `CDF_DOC_GATEWAY_TOKEN` (optional; falls back to `KNOX_JWT` / `TRINO_JWT`; fail closed if empty in live mode)
* `ARTIFACT_BUCKET` (default `"awc-agent-artifacts"`)
* `ARTIFACT_PREFIX` (default `"docs"`)
* `ENTRY_DOCUMENT_SCHEMA` (default `"agent_ops"`; fail closed unless it matches `^[A-Za-z_][A-Za-z0-9_]*$`)


2. **CDF Gateway HTTP Wire Contract (`CdfDocumentClient`):**
* **Outbound write:** `POST {scheme}://{host}:{port}/v1/documents/outbound`
* Body: raw UTF-8 bytes of `content`.
* Headers: `Authorization: Bearer <token>`, `Content-Type: <mime_type>`, `X-Pack-Id`, `X-Entry-Type`, `X-Entry-Id`, `X-Run-Id`, `X-Doc-Type`, `X-Document-Id`, `X-Event-Id`, `X-Content-SHA256`, `X-Created-By`, `X-Metadata-Json`.
* Timeout: `20` seconds. Retry up to 2 times on HTTP `502`/`503`/`504` or socket timeout reusing the exact same `X-Document-Id` and `X-Event-Id`.
* Response validation (fail closed): require HTTP `201`, valid JSON object with `ok is True`, non-empty `object_version_id`, `content_uri` strictly starting with `s3://{ARTIFACT_BUCKET}/{ARTIFACT_PREFIX}/` (reject `..` or `~`), and `sha256` matching the locally computed digest. Read `nifi_flowfile_uuid` as an optional string (`""` if absent; fail closed if present and not a `str`).


* **Content read:** `GET {scheme}://{host}:{port}/v1/documents/content?key=<urlencoded>&version_id=<urlencoded>`
* Validate `content_uri` starts strictly with `s3://{ARTIFACT_BUCKET}/{ARTIFACT_PREFIX}/`, extract `key`, and reject `..`, `~`, or control/whitespace characters before issuing HTTP.
* Header: `Authorization: Bearer <token>`. Timeout: `20` seconds.
* Require HTTP `200`, recompute `hashlib.sha256(body_bytes).hexdigest()`, and **fail closed** (`{"ok": False, "error": "sha256_integrity_mismatch"}`) on mismatch against the Iceberg `sha256`.




3. **SQL Hygiene (All Trino Reads & Inserts in `document_store.py`):**
* Every SQL statement must be a **single statement** with **no semicolons**, strictly validated catalog and schema identifiers (`^[A-Za-z_][A-Za-z0-9_]*$`), and properly escaped/quoted string literals using the existing quoting helpers in `trino_db.py` / `audit_writer.py`.
* Reuse `audit_writer.validate_run_id`, `audit_writer.insert_audit_evidence_sql` / `append_agent_audit_evidence`, and `audit_writer.insert_audit_event_sql` / `append_agent_audit_event` (editing `audit_writer.py` only if a helper needs to be exposed cleanly). Always map `entry_id` (as `VARCHAR` string) onto the `claim_id` column of `agent_run_evidence` and `agent_run_audit`, matching underwriting's convention.


4. **Shared Internal Save Entrypoint (`save_entry_document`) vs. LLM Gate Split:**
* Signature:
```python
def save_entry_document(
    pack_id: str,
    entry_type: str,
    entry_id: str | int,
    run_id: str,
    artifact_type: str,
    content: str,
    *,
    user_requested: bool = False,
    sms_written: bool = False,
    playbook_required: bool = False,
    mime_type: str = "text/markdown",
) -> dict[str, Any]:

```


* **Validation (all modes):**
* Reject `isinstance(entry_id, bool)` before `str(entry_id).strip()`. Reject empty `pack_id`, `entry_type`, `entry_id`, `artifact_type`, or `content`.
* Load `pack = load_pack(pack_id)` and fail closed if `entry_type != pack.entry_type`.
* Enforce optional `pack.yaml` `documents:` policy (`allowed_outbound_types`, `max_outbound_bytes`); when absent, allow `{"letter", "sms"}` and default `max_outbound_bytes = 262144`.
* Enforce gates: `letter` requires `user_requested=True or playbook_required=True`; `sms` requires `sms_written=True`.
* Validate `run_id` via `audit_writer.validate_run_id(run_id)` (fail closed on blank/invalid `run_id`).
* Compute `sha256`, `byte_size = len(content.encode("utf-8"))`, `document_id = f"doc-{pack_id}-{entry_id_str}-{uuid4().hex[:8]}"`, `event_id = f"evt-{uuid4().hex[:16]}"`, and `created_by` from verified caller JWT `sub` (or `"unknown"`).
* Build PII-free `metadata_json = json.dumps({"user_requested": user_requested, "sms_written": sms_written, "playbook_required": playbook_required, "nifi_flowfile_uuid": nifi_flowfile_uuid})`.


* **Fixture pack (`package == "fixtures"`):** Return `{"ok": True, "fixture": True, "mode": "fixture", "document_id": ..., "event_id": ..., "sha256": ..., "byte_size": ...}` without HTTP or Trino.
* **Stub mode (`is_stub_mode()`):** Write to `ENTRY_SESSION_DIR`, store the full 18-column metadata record + content bytes in `stub_store.py` (so stub `list_entry_documents` / `read_entry_document` immediately see it), and return `{"ok": True, "stub": True, "document_id": ..., "event_id": ..., "content_uri": f"stub://{pack_id}/{entry_type}/{entry_id_str}/{document_id}", "object_version_id": "stub-v1", "sha256": ..., "byte_size": ..., "document_recorded": True, "evidence_recorded": False}`.
* **Live mode (`TRINO_STUB_MODE=0`):**
1. **Step 1 — CDF WORM PUT:** Call `CdfDocumentClient.publish_outbound_document(...)`. On failure, return `{"ok": False, "error": ..., "document_recorded": False, "evidence_recorded": False}` (no Iceberg writes).
2. **Step 2 — Synchronous `entry_document` INSERT:** Execute one single-statement Trino `INSERT INTO "<catalog>"."<entry_document_schema>".entry_document` populating all 18 columns:
* `document_id`, `event_id`, `pack_id`, `entry_type`, `entry_id` (`VARCHAR`), `run_id`
* `direction = 'OUTBOUND'`, `doc_type = artifact_type`, `mime_type`
* `content_uri`, `object_version_id`, `sha256`, `byte_size`
* `ocr_confidence = NULL`, `source_system = 'entry-ops-mcp'`, `created_by`, `created_at = CURRENT_TIMESTAMP`, `metadata_json` (PII-free JSON string).
* If this insert fails after CDF `201`, return `{"ok": False, "error": ..., "document_recorded": False, "evidence_recorded": False, "document_id": ..., "event_id": ..., "content_uri": ..., "object_version_id": ..., "sha256": ..., "nifi_flowfile_uuid": ...}` and do **not** insert `agent_run_evidence`.


3. **Step 3 — Synchronous `agent_run_evidence` INSERT:** Insert one PII-free forensic receipt into `"<catalog>"."<pack_database>".agent_run_evidence` via `audit_writer` (mapping `entry_id` to `claim_id`):
* `evidence_type = "OUTBOUND_ARTIFACT"`
* `content_format = "json"`
* `content_uri = resp["content_uri"]`
* `content_text` = PII-free receipt JSON (`document_id`, `event_id`, `pack_id`, `entry_type`, `entry_id`, `doc_type`, `mime_type`, `object_version_id`, `sha256`, `byte_size`, `user_requested`, `sms_written`, `playbook_required`, `created_by`, `nifi_flowfile_uuid`) — **zero letter/SMS body text**.
* If this insert fails after Steps 1–2 succeed, return `{"ok": False, "error": ..., "document_recorded": True, "evidence_recorded": False, "document_id": ..., "event_id": ..., "content_uri": ..., "object_version_id": ..., "sha256": ..., "nifi_flowfile_uuid": ...}`.


4. **Success return:** `{"ok": True, "document_id": ..., "event_id": ..., "content_uri": ..., "object_version_id": ..., "sha256": ..., "byte_size": ..., "nifi_flowfile_uuid": ..., "document_recorded": True, "evidence_recorded": True}` (never expose local sandbox paths).





---

#### Workstream 3: Migrate PD Handler (`packs/claims/handlers/pd_tasks.py`) & MCP Tools (`server.py`, `stub_store.py`, `manifest.json`)

Follow FastMCP schema hygiene everywhere: **plain scalar defaults (`str = ""`, `bool = False`, `int = 20000`) — never `str | None = None`**.

1. **Migrate `packs/claims/handlers/pd_tasks.py` (Close the Police-Report Bypass):**
* Replace `from entry_ops_core.entry import save_entry_artifact` on `RequestPoliceReport` with `from entry_ops_mcp.document_store import save_entry_document`.
* Call `save_entry_document("claims", "claim", cid, run_id, "letter", letter_content, playbook_required=True)`.
* Set `letter_written = bool(saved.get("ok"))` and surface `document_id`, `content_uri`, `object_version_id`, and `sha256` on the `create_pd_task` result payload (and inside the `pd_task` audit `payload_json`) when `letter_written` is `True`; if `saved` returns `ok: False` or raises, preserve `letter_written: False` + `letter_error` and never fall back to `entry_ops_core.entry.save_entry_artifact`.
* Migrate any other live pack handler discovered in Inspect First that still calls `entry_ops_core.entry.save_entry_artifact`.


2. **MCP Tool `save_entry_artifact` (`server.py`):**
```python
def save_entry_artifact(
    pack_id: str,
    entry_type: str,
    entry_id: str | int,
    run_id: str,
    artifact_type: str,
    content: str,
    user_requested: bool = False,
    sms_written: bool = False,
    mime_type: str = "text/markdown",
) -> dict[str, Any]:

```


* Annotations: `readOnlyHint=False, destructiveHint=False, idempotentHint=False`.
* Delegates directly to `save_entry_document(..., playbook_required=False)` so the LLM can **never** set `playbook_required=True` to bypass the `user_requested=True` letter gate.


3. **`send_email_message` & `send_sms_message` (`server.py`):**
* Add optional scalar parameters `document_id: str = ""` and `sha256: str = ""`.
* Keep existing dummy-send behavior and blank/placeholder-recipient fail-closed checks intact.
* In live mode (`TRINO_STUB_MODE=0`, non-fixture pack): **fail closed** (`{"ok": False, "error": "run_id is required in live mode"}`) if `run_id` is empty or fails `audit_writer.validate_run_id(run_id)`. Synchronously append an `OUTBOUND_SENT` row to `"<catalog>"."<pack_database>".agent_run_audit` via `audit_writer` (mapping `entry_id` to `claim_id`) with `document_id`, `sha256`, `message_id`, `channel`, and `recipient_sha256 = sha256(normalized_to)` — **never store raw email/phone PII in the audit row**.


4. **New Read Tools (`list_entry_documents` & `read_entry_document` in `server.py`):**
* `list_entry_documents(pack_id: str, entry_type: str, entry_id: str | int, direction: str = "", doc_type: str = "") -> dict[str, Any]` (`readOnlyHint=True, destructiveHint=False, idempotentHint=True`):
* Fail closed on `(pack_id, entry_type)` mismatch, boolean/empty `entry_id`, or invalid `direction` (if non-empty, must be `"INBOUND"` or `"OUTBOUND"`).
* Fixture pack: return `{"ok": True, "fixture": True, "mode": "fixture", "documents": []}`.
* Stub mode: return matching records from `stub_store.py`.
* Live mode: execute one single-statement Trino `SELECT` over `"<catalog>"."<entry_document_schema>".entry_document` using `ROW_NUMBER() OVER (PARTITION BY document_id ORDER BY created_at DESC) = 1` filtered strictly by `pack_id`, `entry_type`, `entry_id` (plus optional `direction`, `doc_type`). Return metadata rows only.


* `read_entry_document(pack_id: str, entry_type: str, entry_id: str | int, document_id: str, max_chars: int = 20000) -> dict[str, Any]` (`readOnlyHint=True, destructiveHint=False, idempotentHint=True`):
* Fail closed on `(pack_id, entry_type)` mismatch, boolean/empty `entry_id`, empty `document_id`, or `max_chars <= 0` (clamp max at `50000`).
* Stub mode: look up in `stub_store.py`, verify `sha256`, and return bounded text.
* Live mode: execute one single-statement Trino `SELECT` over `"<catalog>"."<entry_document_schema>".entry_document` scoped strictly to `(pack_id, entry_type, entry_id, document_id)` (latest row). Fail closed with `{"ok": False, "error": "document_not_found"}` if absent. Reject unsupported binary MIME types (allow `text/*`, `application/json`, `application/xml`). Fetch via `CdfDocumentClient.fetch_document_content(...)` pinned to `object_version_id`, verify `sha256`, truncate to `max_chars` with `truncated: bool`, and return `{"ok": True, "document_id": ..., "doc_type": ..., "mime_type": ..., "object_version_id": ..., "sha256": ..., "truncated": ..., "untrusted_document_data": True, "content": ...}`.




5. **`mcp_tools/entry-ops-mcp/manifest.json`:**
* Register `list_entry_documents` and `read_entry_document` in `"tools"` and update `save_entry_artifact` description.
* Add the 7 env vars and `"user_config"` entries (`cdf_doc_gateway_host`, `cdf_doc_gateway_port` default `"443"`, `cdf_doc_gateway_scheme` default `"https"`, `cdf_doc_gateway_token` `"sensitive": true`, `artifact_bucket` default `"awc-agent-artifacts"`, `artifact_prefix` default `"docs"`, `entry_document_schema` default `"agent_ops"`), **all with `"required": false`**.



---

#### Workstream 4: Operational Bundles (`config.json`, `mcp.json`, Prompts, Message Skills) & Guard Tests

Apply across `agent_bundles/{claims-copilot,underwriting-copilot,finserv-copilot,fnol-voice-copilot}/`:

1. **`config.json` & `mcp.json`:**
* Add the 7 new keys to `config.json` `user_config` (`cdf_doc_gateway_token` `"sensitive": true`; the other 6 `"sensitive": false`) and forward all 7 `${user_config.*}` keys in `mcp.json`.
* Add the CDF gateway host to `config.json` `egressRules` matching the exact convention already used for `trino_host` in each bundle's `config.json` (do **not** add any S3 host; if existing bundles use literal hostnames instead of `${user_config.trino_host}`, report that explicitly in your summary so the operator substitutes the literal CDF hostname before live deploy).
* Add `"list_entry_documents"` and `"read_entry_document"` to `mcpServers[0].tools` and grant `"allow"` in `permissions` (keep `save_entry_artifact` on `"allow"` and keep `send_email_message` / `send_sms_message` on `"ask"`).


2. **Orchestrator Prompts (`AGENTS.md` in `claims-copilot`, `underwriting-copilot`, `finserv-copilot`):**
* Add `entry-ops-mcp__list_entry_documents` and `entry-ops-mcp__read_entry_document` to the Orchestrator's permitted read-only tools (explicitly scoped to listing/reading stored case documents; never replacing `intake_and_route` on workflow turns and never granting `run_named_query` / `run_named_write` / `record_audit_event`).
* Update `save_entry_artifact` instructions to pass all required args (`pack_id`, `entry_type`, `entry_id`, `run_id`, `artifact_type`, `content`, `user_requested=True`), and update `send_email_message` / `send_sms_message` instructions to pass `run_id`, `document_id`, and `sha256` from the `save_entry_artifact` receipt.
* Preserve every guard-test invariant verbatim (`Never call \`task` unless ...`, 2-arg `task`, Open-Checkpoint STOP, user-requested messaging gate).


3. **PD Specialist & Message Skills:**
* `agent_bundles/claims-copilot/agents/pd-claims-agent.md` (body only; leave YAML frontmatter `description` and `tools:` unchanged):
* Update the `CollectIncidentReportNumber` SMS save instruction to pass the full clean-slate argument list: `pack_id="claims"`, `entry_type="claim"`, `entry_id`, `run_id`, `artifact_type="sms"`, `content`, `sms_written=True`.
* Note on `RequestPoliceReport` that `create_pd_task` writes the police-report letter through the shared document store and returns `letter_written: true` plus `document_id` / `sha256` as passive `letter_facts`.


* `agent_bundles/{claims-copilot/skills/claims-messages,underwriting-copilot/skills/underwriting-messages,finserv-copilot/skills/finserv-messages}/SKILL.md`:
* Update only the `save_entry_artifact` and `send_email_message` / `send_sms_message` argument lists to match the clean-slate signatures (`pack_id`, `entry_type`, `entry_id`, `run_id`, `artifact_type`, `content`, `user_requested=True`, plus `run_id`, `document_id`, `sha256` on send).
* Preserve YAML frontmatter at byte 0, the literal string `intake_and_route`, and **zero** specialist coworker names.


* Leave all other `agents/*.md` files and all non-messaging `SKILL.md` files untouched (specialists do not call `list_entry_documents` / `read_entry_document` in this pass).


4. **`tests/test_bundle_routing_guards.py`:**
* Update any closed tool/permission list for `list_entry_documents` and `read_entry_document` while keeping `run_named_query`, `run_named_write`, and `record_audit_event` forbidden on Orchestrators, `send_email_message` / `send_sms_message` asserted as `"ask"`, and all `SKILL.md` hygiene checks passing.



---

#### Workstream 5: Verification & Acceptance Gate

##### Gate A — Code Complete (Automated In-Repo)

1. Add `mcp_tools/entry-ops-mcp/tests/test_document_store.py` (and update any existing `save_entry_artifact` / `send_*` / `pd_tasks` tests) covering:
* `save_entry_artifact` live happy path (mocked CDF `201` + mocked Trino `execute_dml` / `audit_writer`): asserts HTTP headers, asserts single-statement `INSERT` into `"iceberg-base"."agent_ops".entry_document` with all 18 columns (`direction='OUTBOUND'`, `source_system='entry-ops-mcp'`, `ocr_confidence=NULL`, PII-free `metadata_json`), asserts `agent_run_evidence` maps `entry_id` → `claim_id` and `content_text` contains `document_id` / `object_version_id` / `sha256` and **zero** substring of the letter body, and asserts `nifi_flowfile_uuid` handles both present and omitted values cleanly.
* Live partial-failure & fail-closed matrix: missing `CDF_DOC_GATEWAY_HOST`, missing bearer token, HTTP `400`/`401`/`502`, response `sha256` mismatch, response `content_uri` outside `s3://<bucket>/<prefix>/`, CDF `201` + `entry_document` insert failure (`document_recorded=False, evidence_recorded=False`, no `agent_run_evidence` insert), and CDF `201` + `entry_document` ok + `agent_run_evidence` failure (`document_recorded=True, evidence_recorded=False`).
* `save_entry_artifact` retry on `503` reusing identical `X-Document-Id` and `X-Event-Id`.
* Gate enforcement: `letter` without `user_requested=True` rejected on MCP tool (`playbook_required` not exposed on MCP tool), `sms` without `sms_written=True` rejected, `(pack_id, entry_type)` mismatch, boolean `entry_id`, blank/invalid `run_id`, oversized content.
* `packs/claims/handlers/pd_tasks.py` (`RequestPoliceReport`): verifies it calls `document_store.save_entry_document(..., playbook_required=True)` (not `entry_ops_core.entry.save_entry_artifact`), returns `letter_written=True` plus `document_id`/`sha256` on success, and returns `letter_written=False` without falling back on error.
* `fixture` (`retirement_rollovers`) and `stub` (`TRINO_STUB_MODE=1`) parity, including stub round-trip `save_entry_artifact` → `list_entry_documents` → `read_entry_document`.
* `list_entry_documents` & `read_entry_document` live paths: single-statement SQL without semicolons, `ROW_NUMBER() ... = 1` deduplication over `agent_ops.entry_document`, URI prefix containment rejection (`..`, wrong bucket/prefix), `sha256` tamper rejection, binary MIME rejection, `max_chars` truncation, and `untrusted_document_data=True`.
* `send_email_message` / `send_sms_message` live path: fails closed on blank/invalid `run_id`, writes `OUTBOUND_SENT` audit row with `document_id`, `sha256`, `recipient_sha256`, `claim_id = entry_id`, and zero raw email/phone PII.


2. Run and report exact pass/fail counts for all suites:
* `cd packages/entry-ops-core && PYTHONPATH=src python3 -m pytest`
* `cd mcp_tools/entry-ops-mcp && PYTHONPATH=src:../../packages/entry-ops-core/src python3 -m pytest`
* `cd mcp_tools/pack-authoring-mcp && PYTHONPATH=src:../../packages/entry-ops-core/src python3 -m pytest`
* `python3 -m pytest tests/`


3. Rebuild all 4 operational bundles and confirm every archive passes `_audit_archive` and stays `<= 64 MiB`:
* `python3 scripts/build_awc_bundles.py --bundle claims-copilot`
* `python3 scripts/build_awc_bundles.py --bundle underwriting-copilot`
* `python3 scripts/build_awc_bundles.py --bundle finserv-copilot`
* `python3 scripts/build_awc_bundles.py --bundle fnol-voice-copilot`


4. Report `git status`, a scoped diff summary, whether `config.json` `egressRules` uses `${user_config.*}` or literal hostnames on this branch, and confirmation that `packages/entry-ops-core/`, `ddl/hive_iceberg/`, `pack-studio-copilot/`, and unrelated dirty files were untouched.

##### Gate B — Pre-Live Deployment Checklist (Operator Step, Not Run by Pytest)

Before running any live `TRINO_STUB_MODE=0` save/list/read test in Agent Studio:

1. Apply `ddl/trino_iceberg/agent_ops_entry_document.sql` on Trino (`"iceberg-base"."agent_ops".entry_document`).
2. Grant `SELECT` and `INSERT` on `"iceberg-base"."agent_ops".entry_document` (and schema usage on `agent_ops`) to the Trino/Knox principal used by `entry-ops-mcp`.
3. Confirm the CDF gateway host in `config.json` `egressRules` passes Agent Studio **Edit → Validate** and permits outbound HTTPS from the gVisor sandbox.

```

```