"""sqlglot lint for ddl/trino_iceberg. sqlglot is a dev dependency only."""

from __future__ import annotations

import re
from pathlib import Path

import sqlglot

ROOT = Path(__file__).resolve().parents[1]
DDL = ROOT / "ddl" / "trino_iceberg"
SCHEMAS = ("car_insurance_claims", "underwriting", "retirement_distributions")
def strip_comments(sql: str) -> str:
    out: list[str] = []
    i = 0
    n = len(sql)
    while i < n:
        if sql.startswith("--", i):
            end = sql.find("\n", i)
            i = n if end < 0 else end
            continue
        if sql.startswith("/*", i):
            end = sql.find("*/", i + 2)
            i = n if end < 0 else end + 2
            continue
        if sql[i] == "'":
            out.append("'")
            i += 1
            while i < n:
                if sql.startswith("''", i):
                    out.append("''")
                    i += 2
                    continue
                out.append(sql[i])
                if sql[i] == "'":
                    i += 1
                    break
                i += 1
            continue
        out.append(sql[i])
        i += 1
    return "".join(out)


def test_comment_mentioning_refresh_is_not_a_statement():
    stripped = strip_comments("-- do not refresh this table\nSELECT 1\n")
    assert "refresh" not in stripped.lower()
    assert not re.search(r"\bREFRESH\b", stripped, re.IGNORECASE)


def test_trino_ddl_parses_and_drops_hive_dialect():
    files = sorted(DDL.glob("*.sql"))
    assert files
    combined = []
    for path in files:
        text = path.read_text(encoding="utf-8")
        combined.append(text)
        parsed = sqlglot.parse(text, read="trino")
        assert parsed
        assert all(statement is not None for statement in parsed)
        code = strip_comments(text)
        upper = code.upper()
        for token in ("STORED BY ICEBERG", "TBLPROPERTIES", "INSERT INTO TABLE", "INVALIDATE METADATA"):
            assert token not in upper
        assert "${var:" not in code
        assert not re.search(r"\bREFRESH\b", code, re.IGNORECASE)
        assert not re.search(r"CURRENT_TIMESTAMP\s*\(\s*\)", code, re.IGNORECASE)
        assert not re.search(r"CAST\s*\(\s*NULL\s+AS\s+STRING\s*\)", code, re.IGNORECASE)
    blob = "\n".join(combined)
    agent_ops = (DDL / "01_agent_ops.sql").read_text(encoding="utf-8")
    for table in (
        "agent_run_audit",
        "agent_run_evidence",
        "entry_checkpoint_response",
        "checkpoint_precedent",
        "entry_document",
        "outbound_message",
    ):
        assert f'"iceberg-base"."agent_ops".{table}' in agent_ops
        assert f'"iceberg-base"."agent_ops".{table}' in blob
    audit = agent_ops.split('"iceberg-base"."agent_ops".agent_run_audit', 1)[1].split(
        "CREATE TABLE", 1
    )[0]
    evidence = agent_ops.split('"iceberg-base"."agent_ops".agent_run_evidence', 1)[1].split(
        "CREATE TABLE", 1
    )[0]
    checkpoint = agent_ops.split(
        '"iceberg-base"."agent_ops".entry_checkpoint_response', 1
    )[1].split("CREATE TABLE", 1)[0]
    assert "pack_id" in audit and "entry_id" in audit
    assert "needs_llm        BOOLEAN" in audit
    assert "terminal         BOOLEAN" in audit
    assert "claim_id" not in audit
    assert "pack_id" in evidence and "entry_id" in evidence
    assert "claim_id" not in evidence
    assert "pack_id" in checkpoint and "entry_id" in checkpoint and "reason_code" in checkpoint
    for schema in SCHEMAS:
        for table in (
            "agent_run_audit",
            "agent_run_evidence",
            "entry_checkpoint_response",
            "checkpoint_precedent",
            "entry_document",
            "outbound_message",
        ):
            assert f'"iceberg-base"."{schema}".{table}' not in blob
    assert "bucket(current_adjuster_party_id, 16)" in blob
    assert "bucket(vendor_party_id, 32)" in blob
    assert not (DDL / "precedent_memory_migration.sql").exists()
    assert not (DDL / "entry_checkpoint_response.sql").exists()
    assert not (DDL / "agent_ops_entry_document.sql").exists()
    assert not (DDL / "agent_run_audit_iceberg.sql").exists()
    assert not re.search(r"bucket\(\s*\d+\s*,", blob, re.IGNORECASE)
    for submission_id in range(9100, 9108):
        assert re.search(rf"\b{submission_id}\b", blob)
    claims_ddl = (DDL / "car_insurance_claims_iceberg.sql").read_text(encoding="utf-8")
    claims_seed = (DDL / "car_insurance_claims_seed_data.sql").read_text(encoding="utf-8")
    for text in (claims_ddl, claims_seed):
        assert "pd_task" not in text
        assert "litigation_task" not in text
    assert not (DDL / "car_insurance_claims_pd_intake.sql").exists()
    outbound = agent_ops.split('"iceberg-base"."agent_ops".outbound_message', 1)[1]
    for column in (
        "message_id",
        "pack_id",
        "entry_id",
        "purpose_code",
        "channel_code",
        "recipient_sha256",
        "document_id",
        "run_id",
        "created_at",
    ):
        assert column in outbound
    assert "to_phone" not in outbound
    assert "body_text" not in outbound
    assert "status" not in outbound
    for table in (
        "claim_outbound_message",
        "claim_police_intake",
        "distribution_outbound_notice",
        "referral_queue",
        "data_enrichment_request",
    ):
        assert not re.search(
            rf'CREATE TABLE(?: IF NOT EXISTS)?\s+"[^"]+"\."[^"]+"\.{table}\b',
            blob,
            re.IGNORECASE,
        )
    hive = ROOT / "ddl" / "hive_iceberg"
    for path in sorted(hive.glob("*.sql")):
        hive_text = path.read_text(encoding="utf-8")
        assert "pd_task" not in hive_text
        assert "litigation_task" not in hive_text
    drop_sql = (DDL / "drop_claims_task_tables.sql").read_text(encoding="utf-8")
    parsed_drop = sqlglot.parse(drop_sql, read="trino")
    assert parsed_drop
    assert all(statement is not None for statement in parsed_drop)
    entry_document = (DDL / "01_agent_ops.sql").read_text(encoding="utf-8")
    parsed_docs = sqlglot.parse(entry_document, read="trino")
    assert parsed_docs
    assert all(statement is not None for statement in parsed_docs)
    assert '"iceberg-base"."agent_ops".entry_document' in entry_document
    for column in (
        "document_id",
        "event_id",
        "pack_id",
        "entry_type",
        "entry_id",
        "run_id",
        "direction",
        "doc_type",
        "mime_type",
        "content_uri",
        "object_version_id",
        "sha256",
        "byte_size",
        "ocr_confidence",
        "source_system",
        "created_by",
        "created_at",
        "metadata_json",
    ):
        assert column in entry_document
    schemas = (DDL / "00_schemas.sql").read_text(encoding="utf-8")
    assert 'CREATE SCHEMA IF NOT EXISTS "iceberg-base"."agent_ops"' in schemas
