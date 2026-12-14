"""Trino driver and the query/write split."""

from __future__ import annotations

import pytest

from entry_ops_mcp.audit_writer import record_audit_event
from named_catalog_mcp.server import run_named_query, run_named_write
from named_catalog_mcp.trino_client import normalize_sql, quote_ident, require_jwt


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
