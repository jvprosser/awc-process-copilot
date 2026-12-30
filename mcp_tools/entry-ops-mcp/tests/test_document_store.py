"""Pack-independent document store: CDF client, Iceberg metadata, and receipts."""

from __future__ import annotations

import hashlib
import inspect
import json

import pytest

from entry_ops_mcp.document_store import (
    insert_entry_document_sql,
    list_entry_documents,
    list_entry_documents_sql,
    read_entry_document,
    save_entry_document,
)
from entry_ops_mcp.server import save_entry_artifact, send_email_message, send_sms_message
from entry_ops_mcp.stub_store import reset_stub_state

LETTER = "Dear insured, unique-letter-body-xyz"
RUN_ID = "run-claims-401-docstore"
DIGEST = hashlib.sha256(LETTER.encode("utf-8")).hexdigest()
CONTENT_URI = "s3://awc-agent-artifacts/docs/claims/401/letter.md"


def _live_env(monkeypatch, tmp_path):
    monkeypatch.setenv("TRINO_STUB_MODE", "0")
    monkeypatch.setenv("CDF_STUB_MODE", "0")
    monkeypatch.setenv("TRINO_CATALOG", "iceberg-base")
    monkeypatch.setenv("ENTRY_SESSION_DIR", str(tmp_path))
    monkeypatch.setenv("CDF_DOC_GATEWAY_HOST", "cdf.example.test")
    monkeypatch.setenv("CDF_DOC_GATEWAY_PORT", "443")
    monkeypatch.setenv("CDF_DOC_GATEWAY_SCHEME", "https")
    monkeypatch.setenv("CDF_DOC_GATEWAY_TOKEN", "test-token")
    monkeypatch.setenv("ARTIFACT_BUCKET", "awc-agent-artifacts")
    monkeypatch.setenv("ARTIFACT_PREFIX", "docs")
    monkeypatch.setenv("AGENT_OPS_SCHEMA", "agent_ops")
    monkeypatch.delenv("TRINO_STUB_STATE_PATH", raising=False)


def _cdf_ok(nifi: str | None = "nifi-1"):
    def fake_http(method, url, *, headers, body=None):
        assert method == "POST"
        assert url == "https://cdf.example.test:443/v1/documents/outbound"
        payload = {
            "ok": True,
            "object_version_id": "v1",
            "content_uri": CONTENT_URI,
            "sha256": hashlib.sha256(body or b"").hexdigest(),
        }
        if nifi is not None:
            payload["nifi_flowfile_uuid"] = nifi
        return 201, json.dumps(payload).encode("utf-8")

    return fake_http


def test_catalog_hyphen_and_schema_hyphen_free(monkeypatch):
    monkeypatch.setenv("TRINO_CATALOG", "iceberg-base")
    monkeypatch.setenv("AGENT_OPS_SCHEMA", "agent_ops")
    sql = insert_entry_document_sql(
        {
            "document_id": "doc-1",
            "event_id": "evt-1",
            "pack_id": "claims",
            "entry_type": "claim",
            "entry_id": "401",
            "run_id": RUN_ID,
            "direction": "OUTBOUND",
            "doc_type": "letter",
            "mime_type": "text/markdown",
            "content_uri": CONTENT_URI,
            "object_version_id": "v1",
            "sha256": DIGEST,
            "byte_size": len(LETTER.encode("utf-8")),
            "source_system": "entry-ops-mcp",
            "created_by": "unknown",
            "metadata_json": "{}",
        }
    )
    assert '"iceberg-base"."agent_ops".entry_document' in sql
    assert ";" not in sql
    monkeypatch.setenv("AGENT_OPS_SCHEMA", "agent-ops")
    with pytest.raises(ValueError, match="Invalid schema"):
        insert_entry_document_sql(
            {
                "document_id": "doc-1",
                "event_id": "evt-1",
                "pack_id": "claims",
                "entry_type": "claim",
                "entry_id": "401",
                "run_id": RUN_ID,
                "direction": "OUTBOUND",
                "doc_type": "letter",
                "mime_type": "text/markdown",
                "content_uri": CONTENT_URI,
                "object_version_id": "v1",
                "sha256": DIGEST,
                "byte_size": 1,
                "source_system": "entry-ops-mcp",
                "created_by": "unknown",
                "metadata_json": "{}",
            }
        )


def test_save_live_happy_path_nifi_present(monkeypatch, tmp_path):
    _live_env(monkeypatch, tmp_path)
    captured_headers: list[dict] = []
    captured_sql: list[str] = []

    def fake_http(method, url, *, headers, body=None):
        captured_headers.append(dict(headers))
        return _cdf_ok("nifi-1")(method, url, headers=headers, body=body)

    def fake_dml(sql: str):
        captured_sql.append(sql)
        return "OK"

    monkeypatch.setattr("entry_ops_mcp.document_store._http", fake_http)
    monkeypatch.setattr("entry_ops_mcp.trino_db.execute_dml", fake_dml)
    result = save_entry_artifact(
        "claims",
        "claim",
        401,
        RUN_ID,
        "letter",
        LETTER,
        user_requested=True,
    )
    assert result["ok"] is True
    assert result["document_recorded"] is True
    assert result["evidence_recorded"] is True
    assert result["nifi_flowfile_uuid"] == "nifi-1"
    assert result["sha256"] == DIGEST
    headers = captured_headers[0]
    assert headers["Authorization"] == "Bearer test-token"
    assert headers["X-Pack-Id"] == "claims"
    assert headers["X-Entry-Type"] == "claim"
    assert headers["X-Entry-Id"] == "401"
    assert headers["X-Run-Id"] == RUN_ID
    assert headers["X-Doc-Type"] == "letter"
    assert headers["X-Content-SHA256"] == DIGEST
    pre_meta = json.loads(headers["X-Metadata-Json"])
    assert pre_meta == {
        "user_requested": True,
        "sms_written": False,
        "playbook_required": False,
    }
    assert "nifi_flowfile_uuid" not in pre_meta
    assert len(captured_sql) == 2
    doc_sql = captured_sql[0]
    assert 'INSERT INTO "iceberg-base"."agent_ops".entry_document' in doc_sql
    assert ";" not in doc_sql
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
        assert column in doc_sql
    assert "'OUTBOUND'" in doc_sql
    assert "'entry-ops-mcp'" in doc_sql
    assert "NULL" in doc_sql
    assert "CURRENT_TIMESTAMP" in doc_sql
    assert "nifi_flowfile_uuid" in doc_sql
    assert LETTER not in doc_sql
    evidence_sql = captured_sql[1]
    assert 'INSERT INTO "iceberg-base"."agent_ops".agent_run_evidence' in evidence_sql
    assert "'claims'" in evidence_sql
    assert "'401'" in evidence_sql
    assert "OUTBOUND_ARTIFACT" in evidence_sql
    assert result["document_id"] in evidence_sql
    assert "v1" in evidence_sql
    assert DIGEST in evidence_sql
    assert LETTER not in evidence_sql


def test_save_live_nifi_omitted(monkeypatch, tmp_path):
    _live_env(monkeypatch, tmp_path)
    captured_sql: list[str] = []
    monkeypatch.setattr("entry_ops_mcp.document_store._http", _cdf_ok(None))
    monkeypatch.setattr(
        "entry_ops_mcp.trino_db.execute_dml",
        lambda sql: captured_sql.append(sql) or "OK",
    )
    result = save_entry_document(
        "claims",
        "claim",
        "401",
        RUN_ID,
        "letter",
        LETTER,
        user_requested=True,
    )
    assert result["ok"] is True
    assert result["nifi_flowfile_uuid"] == ""
    assert '"nifi_flowfile_uuid": ""' in captured_sql[0]


@pytest.mark.parametrize(
    "setup,match",
    [
        (lambda mp: mp.delenv("CDF_DOC_GATEWAY_HOST", raising=False), "CDF_DOC_GATEWAY_HOST"),
        (
            lambda mp: (
                mp.delenv("CDF_DOC_GATEWAY_TOKEN", raising=False),
                mp.delenv("KNOX_JWT", raising=False),
                mp.delenv("TRINO_JWT", raising=False),
            ),
            "bearer token",
        ),
    ],
)
def test_save_live_missing_config(monkeypatch, tmp_path, setup, match):
    _live_env(monkeypatch, tmp_path)
    setup(monkeypatch)
    result = save_entry_document(
        "claims", "claim", "401", RUN_ID, "letter", LETTER, user_requested=True
    )
    assert result["ok"] is False
    assert match in result["error"]
    assert result["document_recorded"] is False
    assert result["evidence_recorded"] is False


@pytest.mark.parametrize("status", [400, 401, 502])
def test_save_live_http_fail_closed(monkeypatch, tmp_path, status):
    _live_env(monkeypatch, tmp_path)
    monkeypatch.setattr(
        "entry_ops_mcp.document_store._http",
        lambda *_args, **_kwargs: (status, b"{}"),
    )
    result = save_entry_document(
        "claims", "claim", "401", RUN_ID, "letter", LETTER, user_requested=True
    )
    assert result["ok"] is False
    assert str(status) in result["error"]
    assert result["document_recorded"] is False


def test_save_live_sha256_mismatch(monkeypatch, tmp_path):
    _live_env(monkeypatch, tmp_path)

    def fake_http(method, url, *, headers, body=None):
        return 201, json.dumps(
            {
                "ok": True,
                "object_version_id": "v1",
                "content_uri": CONTENT_URI,
                "sha256": "0" * 64,
            }
        ).encode("utf-8")

    monkeypatch.setattr("entry_ops_mcp.document_store._http", fake_http)
    result = save_entry_document(
        "claims", "claim", "401", RUN_ID, "letter", LETTER, user_requested=True
    )
    assert result["ok"] is False
    assert "sha256" in result["error"]


def test_save_live_uri_outside_prefix(monkeypatch, tmp_path):
    _live_env(monkeypatch, tmp_path)

    def fake_http(method, url, *, headers, body=None):
        return 201, json.dumps(
            {
                "ok": True,
                "object_version_id": "v1",
                "content_uri": "s3://other-bucket/docs/claims/401/letter.md",
                "sha256": DIGEST,
            }
        ).encode("utf-8")

    monkeypatch.setattr("entry_ops_mcp.document_store._http", fake_http)
    result = save_entry_document(
        "claims", "claim", "401", RUN_ID, "letter", LETTER, user_requested=True
    )
    assert result["ok"] is False
    assert "content_uri" in result["error"]


def test_save_live_document_insert_failure(monkeypatch, tmp_path):
    _live_env(monkeypatch, tmp_path)
    captured_sql: list[str] = []

    def fake_dml(sql: str):
        captured_sql.append(sql)
        if "entry_document" in sql:
            return "Error: document table missing"
        return "OK"

    monkeypatch.setattr("entry_ops_mcp.document_store._http", _cdf_ok())
    monkeypatch.setattr("entry_ops_mcp.trino_db.execute_dml", fake_dml)
    result = save_entry_document(
        "claims", "claim", "401", RUN_ID, "letter", LETTER, user_requested=True
    )
    assert result["ok"] is False
    assert result["document_recorded"] is False
    assert result["evidence_recorded"] is False
    assert result["document_id"]
    assert not any("agent_run_evidence" in sql for sql in captured_sql)


def test_save_live_evidence_insert_failure(monkeypatch, tmp_path):
    _live_env(monkeypatch, tmp_path)

    def fake_dml(sql: str):
        if "agent_run_evidence" in sql:
            return "Error: evidence table missing"
        return "OK"

    monkeypatch.setattr("entry_ops_mcp.document_store._http", _cdf_ok())
    monkeypatch.setattr("entry_ops_mcp.trino_db.execute_dml", fake_dml)
    result = save_entry_document(
        "claims", "claim", "401", RUN_ID, "letter", LETTER, user_requested=True
    )
    assert result["ok"] is False
    assert result["document_recorded"] is True
    assert result["evidence_recorded"] is False


def test_save_live_retry_reuses_ids(monkeypatch, tmp_path):
    _live_env(monkeypatch, tmp_path)
    calls: list[dict] = []

    def fake_http(method, url, *, headers, body=None):
        calls.append(dict(headers))
        if len(calls) == 1:
            return 503, b"{}"
        return _cdf_ok()(method, url, headers=headers, body=body)

    monkeypatch.setattr("entry_ops_mcp.document_store._http", fake_http)
    monkeypatch.setattr("entry_ops_mcp.trino_db.execute_dml", lambda _sql: "OK")
    result = save_entry_artifact(
        "claims", "claim", "401", RUN_ID, "letter", LETTER, user_requested=True
    )
    assert result["ok"] is True
    assert len(calls) == 2
    assert calls[0]["X-Document-Id"] == calls[1]["X-Document-Id"]
    assert calls[0]["X-Event-Id"] == calls[1]["X-Event-Id"]


def test_mcp_save_rejects_letter_without_user_requested():
    assert "playbook_required" not in inspect.signature(save_entry_artifact).parameters
    result = save_entry_artifact(
        "claims", "claim", "401", RUN_ID, "letter", LETTER, user_requested=False
    )
    assert result["ok"] is False


def test_save_rejects_sms_without_flag():
    result = save_entry_document(
        "claims", "claim", "401", RUN_ID, "sms", "Need the report", sms_written=False
    )
    assert result["ok"] is False


def test_save_rejects_entry_type_mismatch():
    result = save_entry_document(
        "claims", "fnol", "401", RUN_ID, "letter", LETTER, user_requested=True
    )
    assert result["ok"] is False


def test_save_rejects_boolean_entry_id():
    result = save_entry_document(
        "claims", "claim", True, RUN_ID, "letter", LETTER, user_requested=True
    )
    assert result["ok"] is False


def test_save_rejects_blank_run_id():
    result = save_entry_document(
        "claims", "claim", "401", "", "letter", LETTER, user_requested=True
    )
    assert result["ok"] is False


def test_save_rejects_oversized_content():
    result = save_entry_document(
        "claims",
        "claim",
        "401",
        RUN_ID,
        "letter",
        "x" * 262145,
        user_requested=True,
    )
    assert result["ok"] is False
    assert "max_outbound_bytes" in result["error"]


def test_fixture_save_and_list(monkeypatch, tmp_path):
    monkeypatch.setenv("TRINO_STUB_MODE", "0")
    monkeypatch.setenv("ENTRY_SESSION_DIR", str(tmp_path))
    saved = save_entry_document(
        "retirement_rollovers",
        "rollover",
        "8001",
        "run-rollover-8001",
        "letter",
        LETTER,
        user_requested=True,
    )
    assert saved["ok"] is True
    assert saved["fixture"] is True
    listed = list_entry_documents("retirement_rollovers", "rollover", "8001")
    assert listed["ok"] is True
    assert listed["documents"] == []


def test_stub_round_trip(monkeypatch, tmp_path):
    monkeypatch.setenv("TRINO_STUB_MODE", "1")
    monkeypatch.setenv("CDF_STUB_MODE", "1")
    monkeypatch.setenv("ENTRY_SESSION_DIR", str(tmp_path))
    reset_stub_state()
    saved = save_entry_artifact(
        "claims",
        "claim",
        "401",
        RUN_ID,
        "letter",
        LETTER,
        user_requested=True,
    )
    assert saved["ok"] is True
    assert saved["stub"] is True
    assert saved["content_uri"].startswith("stub://")
    listed = list_entry_documents("claims", "claim", "401")
    assert listed["ok"] is True
    assert listed["documents"][0]["document_id"] == saved["document_id"]
    read = read_entry_document("claims", "claim", "401", saved["document_id"])
    assert read["ok"] is True
    assert read["untrusted_document_data"] is True
    assert LETTER in read["content"]
    reset_stub_state()


def test_cdf_stub_works_with_live_trino(monkeypatch, tmp_path):
    monkeypatch.setenv("TRINO_STUB_MODE", "0")
    monkeypatch.setenv("CDF_STUB_MODE", "1")
    monkeypatch.setenv("ENTRY_SESSION_DIR", str(tmp_path))
    reset_stub_state()
    saved = save_entry_artifact(
        "claims",
        "claim",
        "401",
        RUN_ID,
        "letter",
        LETTER,
        user_requested=True,
    )
    assert saved["ok"] is True
    assert saved["stub"] is True
    listed = list_entry_documents("claims", "claim", "401")
    assert listed["documents"][0]["document_id"] == saved["document_id"]
    reset_stub_state()


def test_live_cdf_fails_closed_when_trino_is_stubbed(monkeypatch, tmp_path):
    monkeypatch.setenv("TRINO_STUB_MODE", "1")
    monkeypatch.setenv("CDF_STUB_MODE", "0")
    monkeypatch.setenv("ENTRY_SESSION_DIR", str(tmp_path))
    saved = save_entry_artifact(
        "claims",
        "claim",
        "401",
        RUN_ID,
        "letter",
        LETTER,
        user_requested=True,
    )
    assert saved["ok"] is False
    assert "trino_stub_mode off" in saved["error"]
    listed = list_entry_documents("claims", "claim", "401")
    assert listed["ok"] is False
    read = read_entry_document("claims", "claim", "401", "doc-missing")
    assert read["ok"] is False


def test_list_live_sql_dedupes(monkeypatch, tmp_path):
    _live_env(monkeypatch, tmp_path)
    sql = list_entry_documents_sql("claims", "claim", "401")
    assert ";" not in sql
    assert "ROW_NUMBER() OVER (PARTITION BY document_id ORDER BY created_at DESC)" in sql
    assert "rn = 1" in sql
    assert '"iceberg-base"."agent_ops".entry_document' in sql

    def fake_query(query: str):
        assert ";" not in query
        return [
            {
                "document_id": "doc-claims-401-abcd",
                "direction": "OUTBOUND",
                "doc_type": "letter",
                "mime_type": "text/markdown",
                "content_uri": CONTENT_URI,
                "object_version_id": "v1",
                "sha256": DIGEST,
                "byte_size": 12,
                "ocr_confidence": None,
                "source_system": "entry-ops-mcp",
                "created_at": "2026-12-29",
            }
        ]

    monkeypatch.setattr("entry_ops_mcp.trino_db.query_rows", fake_query)
    listed = list_entry_documents("claims", "claim", "401")
    assert listed["ok"] is True
    assert listed["documents"][0]["document_id"] == "doc-claims-401-abcd"


def _read_row(**overrides):
    row = {
        "document_id": "doc-claims-401-abcd",
        "doc_type": "letter",
        "mime_type": "text/markdown",
        "content_uri": CONTENT_URI,
        "object_version_id": "v1",
        "sha256": DIGEST,
    }
    row.update(overrides)
    return row


def test_read_live_happy_and_truncation(monkeypatch, tmp_path):
    _live_env(monkeypatch, tmp_path)
    monkeypatch.setattr(
        "entry_ops_mcp.trino_db.query_rows",
        lambda _sql: [_read_row()],
    )

    def fake_http(method, url, *, headers, body=None):
        assert method == "GET"
        assert "version_id=v1" in url
        return 200, LETTER.encode("utf-8")

    monkeypatch.setattr("entry_ops_mcp.document_store._http", fake_http)
    read = read_entry_document("claims", "claim", "401", "doc-claims-401-abcd", max_chars=10)
    assert read["ok"] is True
    assert read["truncated"] is True
    assert read["untrusted_document_data"] is True
    assert read["content"] == LETTER[:10]


def test_read_live_missing_document(monkeypatch, tmp_path):
    _live_env(monkeypatch, tmp_path)
    monkeypatch.setattr("entry_ops_mcp.trino_db.query_rows", lambda _sql: [])
    result = read_entry_document("claims", "claim", "401", "missing")
    assert result == {"ok": False, "error": "document_not_found"}


def test_read_live_rejects_bad_uri(monkeypatch, tmp_path):
    _live_env(monkeypatch, tmp_path)
    monkeypatch.setattr(
        "entry_ops_mcp.trino_db.query_rows",
        lambda _sql: [_read_row(content_uri="s3://awc-agent-artifacts/docs/../secret")],
    )
    result = read_entry_document("claims", "claim", "401", "doc-claims-401-abcd")
    assert result["ok"] is False


def test_read_live_sha256_tamper(monkeypatch, tmp_path):
    _live_env(monkeypatch, tmp_path)
    monkeypatch.setattr(
        "entry_ops_mcp.trino_db.query_rows",
        lambda _sql: [_read_row()],
    )
    monkeypatch.setattr(
        "entry_ops_mcp.document_store._http",
        lambda *_args, **_kwargs: (200, b"tampered"),
    )
    result = read_entry_document("claims", "claim", "401", "doc-claims-401-abcd")
    assert result == {"ok": False, "error": "sha256_integrity_mismatch"}


def test_read_live_rejects_binary_mime(monkeypatch, tmp_path):
    _live_env(monkeypatch, tmp_path)
    monkeypatch.setattr(
        "entry_ops_mcp.trino_db.query_rows",
        lambda _sql: [_read_row(mime_type="application/pdf")],
    )
    result = read_entry_document("claims", "claim", "401", "doc-claims-401-abcd")
    assert result["ok"] is False
    assert "mime" in result["error"]


def test_send_live_requires_run_id(monkeypatch, tmp_path):
    _live_env(monkeypatch, tmp_path)
    email = send_email_message(
        "claims", "401", "adjuster@example.com", "Notice", "Body", run_id=""
    )
    sms = send_sms_message("claims", "401", "+15550100", "Need the report", run_id="")
    assert email == {"ok": False, "error": "run_id is required in live mode"}
    assert sms == {"ok": False, "error": "run_id is required in live mode"}


def test_send_live_writes_outbound_sent_without_pii(monkeypatch, tmp_path):
    _live_env(monkeypatch, tmp_path)
    captured: list[str] = []
    monkeypatch.setattr(
        "entry_ops_mcp.trino_db.execute_dml",
        lambda sql: captured.append(sql) or "OK",
    )
    result = send_email_message(
        "claims",
        "401",
        "adjuster@example.com",
        "Notice",
        "Body",
        run_id=RUN_ID,
        document_id="doc-claims-401-abcd",
        sha256=DIGEST,
    )
    assert result["ok"] is True
    assert len(captured) == 1
    sql = captured[0]
    assert "OUTBOUND_SENT" in sql
    assert "doc-claims-401-abcd" in sql
    assert DIGEST in sql
    assert "'401'" in sql
    assert "adjuster@example.com" not in sql
    recipient = hashlib.sha256(b"adjuster@example.com").hexdigest()
    assert recipient in sql
