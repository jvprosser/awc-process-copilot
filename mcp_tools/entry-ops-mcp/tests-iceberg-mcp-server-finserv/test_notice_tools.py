"""Unit tests for send_client_notice (no Impala)."""

from __future__ import annotations

import json

import sys
from pathlib import Path

_HANDLERS = Path(__file__).resolve().parents[3] / "packs" / "retirement_distributions" / "handlers"
sys.path.insert(0, str(_HANDLERS))
_sql = sys.modules.get("sql")
if _sql is not None and Path(getattr(_sql, "__file__", "")).resolve().parent != _HANDLERS:
    for _name in ("sql", "dist_tools", "notice_tools"):
        sys.modules.pop(_name, None)
import notice_tools
import sql


def _letter_save(*_args, **_kwargs):
    return {
        "ok": True,
        "document_id": "doc-retirement_distributions-7013-letter",
        "content_uri": "stub://retirement_distributions/distribution/7013/letter",
        "object_version_id": "stub-v1",
        "sha256": "notice123",
    }


def test_insert_outbound_message_sql():
    statement = sql.insert_outbound_message_sql(
        {
            "message_id": "abc123def4567890",
            "pack_id": "retirement_distributions",
            "entry_id": "7013",
            "purpose_code": "REQUEST_SELF_CERTIFICATION",
            "channel_code": "LETTER",
            "recipient_sha256": None,
            "document_id": "doc-retirement_distributions-7013-letter",
            "run_id": "demo-7013-notice",
        },
    )
    assert 'INSERT INTO "iceberg-base"."agent_ops".outbound_message' in statement
    assert "'7013'" in statement
    assert "REQUEST_SELF_CERTIFICATION" in statement
    assert "body_text" not in statement
    assert "to_phone" not in statement


def test_send_client_notice_inserts_notice_and_audit(monkeypatch):
    statements: list[str] = []
    saved_calls: list[tuple] = []

    def fake_dml(statement: str) -> str:
        statements.append(statement)
        return "ok"

    def fake_save(*args, **kwargs):
        saved_calls.append((args, kwargs))
        return _letter_save()

    monkeypatch.setattr("entry_ops_mcp.document_store.save_entry_document", fake_save)
    payload = json.loads(
        notice_tools.send_client_notice(
            "demo-7013-notice",
            json.dumps({"claim_id": "7013", "next_step": "RequestSelfCertification"}),
            "retirement_distributions",
            execute_dml=fake_dml,
        )
    )
    assert payload["ok"] is True
    assert payload["claim_id"] == 7013
    assert payload["entry_id"] == "7013"
    assert payload["next_step"] == "RequestSelfCertification"
    assert payload["purpose_code"] == "REQUEST_SELF_CERTIFICATION"
    assert payload["table"] == "outbound_message"
    assert payload["audit_table"] == "agent_run_audit"
    assert payload["document_id"] == "doc-retirement_distributions-7013-letter"
    assert payload["sha256"] == "notice123"
    assert "body_text" not in payload
    assert len(statements) == 2
    assert "outbound_message" in statements[0]
    assert "body_text" not in statements[0]
    assert "agent_run_audit" in statements[1]
    assert "body_text" not in statements[1]
    assert saved_calls[0][0][:5] == (
        "retirement_distributions",
        "distribution",
        7013,
        "demo-7013-notice",
        "letter",
    )
    assert saved_calls[0][1]["playbook_required"] is True
    assert "self-certification" in saved_calls[0][0][5]


def test_send_client_notice_substantiation_uses_required_docs(monkeypatch):
    statements: list[str] = []
    saved_calls: list[tuple] = []

    def fake_dml(statement: str) -> str:
        statements.append(statement)
        return "ok"

    def fake_query(_sql: str) -> list[dict]:
        return [
            {
                "exception_id": "EX-7002",
                "reason_code": "HARDSHIP_SUBSTANTIATION_MISSING",
                "queue": "ExceptionQueue",
                "required_docs": '["medical_bills","hardship_attestation"]',
            }
        ]

    def fake_save(*args, **kwargs):
        saved_calls.append((args, kwargs))
        return {
            "ok": True,
            "document_id": "doc-retirement_distributions-7002-letter",
            "content_uri": "stub://retirement_distributions/distribution/7002/letter",
            "object_version_id": "stub-v1",
            "sha256": "sub123",
        }

    monkeypatch.setattr("entry_ops_mcp.document_store.save_entry_document", fake_save)
    payload = json.loads(
        notice_tools.send_client_notice(
            "demo-7002-notice",
            json.dumps(
                {
                    "claim_id": "7002",
                    "next_step": "RequestSubstantiation",
                    "body": "ignore this agent text",
                }
            ),
            "retirement_distributions",
            execute_dml=fake_dml,
            query_rows=fake_query,
        )
    )
    assert payload["ok"] is True
    assert payload["claim_id"] == 7002
    assert payload["next_step"] == "RequestSubstantiation"
    assert payload["purpose_code"] == "REQUEST_SUBSTANTIATION"
    assert payload["required_docs"] == ["medical_bills", "hardship_attestation"]
    assert "body_text" not in payload
    assert "medical bills" in saved_calls[0][0][5]
    assert "hardship attestation" in saved_calls[0][0][5]
    assert "ignore this agent text" not in saved_calls[0][0][5]
    assert "REQUEST_SUBSTANTIATION" in statements[0]


def test_send_client_notice_fails_closed_on_save(monkeypatch):
    statements: list[str] = []
    monkeypatch.setattr(
        "entry_ops_mcp.document_store.save_entry_document",
        lambda *_args, **_kwargs: {"ok": False, "error": "CDF outbound HTTP 401"},
    )
    payload = json.loads(
        notice_tools.send_client_notice(
            "demo-7013-notice",
            json.dumps({"claim_id": "7013", "next_step": "RequestSelfCertification"}),
            "retirement_distributions",
            execute_dml=lambda statement: statements.append(statement) or "ok",
        )
    )
    assert payload["ok"] is False
    assert payload["error"] == "CDF outbound HTTP 401"
    assert statements == []


def test_send_client_notice_rejects_other_next_step():
    payload = json.loads(
        notice_tools.send_client_notice(
            "demo-7013-notice",
            json.dumps({"claim_id": "7013", "next_step": "ProcessDistribution"}),
            "retirement_distributions",
            execute_dml=lambda _s: "ok",
        )
    )
    assert "error" in payload
    assert "RequestSelfCertification" in payload["error"]
    assert "RequestSubstantiation" in payload["error"]
