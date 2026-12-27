"""VARCHAR and BOOLEAN literals in agent_run_audit inserts match the DDL."""

from __future__ import annotations

import json

import pytest

from entry_ops_mcp.audit_writer import (
    append_agent_audit_evidence,
    insert_audit_event_sql,
    record_audit_event,
)


def _capture(monkeypatch):
    monkeypatch.delenv("TRINO_STUB_MODE", raising=False)
    sqls = []

    def fake_dml(sql, params=None):
        sqls.append(sql)
        return "OK"

    monkeypatch.setattr("entry_ops_mcp.trino_db.execute_dml", fake_dml)
    return sqls


def test_integer_claim_id_is_quoted_for_dict_and_json_string(monkeypatch):
    sqls = _capture(monkeypatch)
    parsed = record_audit_event(
        "claims",
        "demo-401",
        {"claim_id": 401, "event_type": "OpenSubrogationCase"},
    )
    assert parsed["ok"] is True
    assert "VALUES ('demo-401', CURRENT_TIMESTAMP, '401', 'OpenSubrogationCase'" in sqls[0]
    assert '"claim_id": 401' in sqls[0]

    parsed_text = record_audit_event(
        "claims",
        "demo-401",
        '{"claim_id": 401, "event_type": "OpenSubrogationCase"}',
    )
    assert parsed_text["ok"] is True
    assert "VALUES ('demo-401', CURRENT_TIMESTAMP, '401', 'OpenSubrogationCase'" in sqls[1]


def test_string_claim_id_stays_quoted(monkeypatch):
    sqls = _capture(monkeypatch)
    parsed = record_audit_event(
        "claims",
        "demo-401",
        {"claim_id": "401", "event_type": "OpenSubrogationCase"},
    )
    assert parsed["ok"] is True
    assert "VALUES ('demo-401', CURRENT_TIMESTAMP, '401', 'OpenSubrogationCase'" in sqls[0]


def test_booleans_emit_true_false_or_null():
    omitted = insert_audit_event_sql(
        "car_insurance_claims",
        {"run_id": "demo-401", "claim_id": "401", "event_type": "ROUTE"},
    )
    assert "CURRENT_TIMESTAMP" in omitted
    assert ", NULL, NULL, NULL, NULL, NULL, NULL, " in omitted

    flags = insert_audit_event_sql(
        "car_insurance_claims",
        {
            "run_id": "demo-401",
            "claim_id": "401",
            "event_type": "ROUTE",
            "lane": "PD",
            "needs_llm": True,
            "terminal": False,
        },
    )
    assert ", 'PD', TRUE, FALSE, NULL, " in flags

    text = insert_audit_event_sql(
        "car_insurance_claims",
        {
            "run_id": "demo-401",
            "claim_id": "401",
            "event_type": "ROUTE",
            "lane": "PD",
            "needs_llm": "true",
            "terminal": "FALSE",
        },
    )
    assert ", 'PD', TRUE, FALSE, NULL, " in text


def test_invalid_boolean_fails_closed():
    with pytest.raises(ValueError, match="invalid boolean"):
        insert_audit_event_sql(
            "car_insurance_claims",
            {"run_id": "demo-401", "claim_id": "401", "needs_llm": "maybe"},
        )


def test_evidence_integer_claim_id_is_quoted(monkeypatch):
    sqls = _capture(monkeypatch)
    raw = append_agent_audit_evidence(
        "demo-401",
        {"claim_id": 401, "evidence_type": "WORKER_OUTPUT"},
        "car_insurance_claims",
    )
    assert json.loads(raw)["ok"] is True
    assert "VALUES ('demo-401', CURRENT_TIMESTAMP, '401', 'WORKER_OUTPUT'" in sqls[0]


def test_reason_probe_ids_list_is_a_quoted_varchar():
    sql = insert_audit_event_sql(
        "car_insurance_claims",
        {
            "run_id": "demo-401",
            "claim_id": 401,
            "event_type": "ROUTE",
            "reason_probe_ids": ["R2.1", "R5.2"],
        },
    )
    assert """, '["R2.1", "R5.2"]', """ in sql
    assert "ARRAY[" not in sql
