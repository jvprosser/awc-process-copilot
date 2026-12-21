"""Trino driver and the query/write split."""

from __future__ import annotations

import base64
import json

import pytest

from entry_ops_mcp.audit_writer import record_audit_event
from entry_ops_mcp.trino_db import session_user
from named_catalog_mcp.server import run_named_query, run_named_write
from named_catalog_mcp.trino_client import normalize_sql, quote_ident, require_jwt


def _token(payload: dict) -> str:
    body = base64.urlsafe_b64encode(json.dumps(payload).encode()).decode().rstrip("=")
    return f"hdr.{body}.sig"


def test_normalize_sql_drops_impala_dialect():
    sql = normalize_sql("INSERT INTO TABLE demo.t VALUES (CURRENT_TIMESTAMP())")
    assert sql.startswith("INSERT INTO demo")
    assert "TABLE" not in sql.split("INTO", 1)[1].split("demo", 1)[0]
    assert "CURRENT_TIMESTAMP()" not in sql
    assert "CURRENT_TIMESTAMP" in sql
    with pytest.raises(ValueError):
        normalize_sql("REFRESH demo.claim")
    with pytest.raises(ValueError):
        normalize_sql("INVALIDATE METADATA demo.claim")


def test_catalog_ident_allows_a_hyphen_and_schema_does_not():
    assert quote_ident("iceberg-base", "catalog") == '"iceberg-base"'
    with pytest.raises(ValueError):
        quote_ident("iceberg-base", "schema")
    with pytest.raises(ValueError):
        quote_ident("bad-table", "identifier")
    for bad in ("bad name", "a;b", 'a"b'):
        with pytest.raises(ValueError):
            quote_ident(bad, "catalog")
        with pytest.raises(ValueError):
            quote_ident(bad, "identifier")


def test_missing_jwt_fails_closed(monkeypatch):
    monkeypatch.delenv("TRINO_JWT", raising=False)
    monkeypatch.delenv("KNOX_JWT", raising=False)
    with pytest.raises(RuntimeError, match="knox_jwt"):
        require_jwt()


def test_session_user_uses_the_token_subject(monkeypatch):
    monkeypatch.delenv("TRINO_USER", raising=False)
    monkeypatch.delenv("TRINO_JWT", raising=False)
    monkeypatch.setenv("KNOX_JWT", _token({"sub": "jprosser"}))
    assert session_user() == "jprosser"


def test_session_user_honors_an_explicit_override(monkeypatch):
    monkeypatch.setenv("TRINO_USER", "awc")
    monkeypatch.setenv("KNOX_JWT", _token({"sub": "jprosser"}))
    assert session_user() == "awc"


def test_session_user_reads_a_standard_base64_payload(monkeypatch):
    monkeypatch.delenv("TRINO_USER", raising=False)
    monkeypatch.delenv("TRINO_JWT", raising=False)
    body = base64.b64encode(json.dumps({"sub": "jprosser?>"}).encode()).decode().rstrip("=")
    assert "+" in body or "/" in body
    monkeypatch.setenv("KNOX_JWT", f"hdr.{body}.sig")
    assert session_user() == "jprosser?>"


def test_session_user_uses_a_knox_username_claim(monkeypatch):
    monkeypatch.delenv("TRINO_USER", raising=False)
    monkeypatch.delenv("TRINO_JWT", raising=False)
    monkeypatch.setenv("KNOX_JWT", f"Bearer {_token({'preferred_username': 'jprosser'})}")
    assert session_user() == "jprosser"


def test_session_user_fails_closed_without_a_subject(monkeypatch):
    monkeypatch.delenv("TRINO_USER", raising=False)
    monkeypatch.delenv("TRINO_JWT", raising=False)
    monkeypatch.setenv("KNOX_JWT", _token({"aud": "trino"}))
    with pytest.raises(RuntimeError, match="no principal"):
        session_user()


def test_query_tool_rejects_write_op():
    result = run_named_query("claims", "write", "deny_claim", params={"run_id": "x"})
    assert result["ok"] is False


def test_rollover_write_does_not_open_trino(monkeypatch):
    def explode(*_args, **_kwargs):
        raise AssertionError("Trino was opened for a fixture pack")

    monkeypatch.setattr("entry_ops_mcp.trino_db.connect", explode)
    result = record_audit_event("retirement_rollovers", "demo", "{}")
    assert result["fixture"] is True
    assert result["mode"] == "fixture"
    blocked = run_named_write(
        "retirement_rollovers",
        "write_audit_event",
        {"run_id": "demo", "event_json": "{}"},
    )
    assert blocked["ok"] is False
    assert "record_audit_event" in blocked["error"]
