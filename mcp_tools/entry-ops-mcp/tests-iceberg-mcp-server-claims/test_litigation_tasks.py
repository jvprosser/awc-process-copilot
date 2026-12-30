"""Unit tests for create_litigation_task named write (no Impala)."""

from __future__ import annotations

import json

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "packs" / "claims" / "handlers"))
import litigation_tasks


def _audit_payload(sql: str) -> dict:
    start = sql.find("'{")
    end = sql.rfind("}'")
    assert start >= 0 and end > start
    return json.loads(sql[start + 1 : end + 1].replace("''", "'"))


def test_create_litigation_task_ok(monkeypatch):
    captured: list[str] = []

    def fake_dml(sql: str):
        captured.append(sql)
        return "OK"

    monkeypatch.setattr(
        "entry_ops_mcp.trino_db.execute_dml",
        fake_dml,
    )
    raw = litigation_tasks.create_litigation_task(
        "demo-402-e2e",
        json.dumps(
            {
                "claim_id": "402",
                "task_type_code": "ESCALATE_DISCOVERY",
                "litigation_case_id": 9101,
                "docket_number": "2025-CV-4412",
                "playbook_version": "claims-1",
                "probe_id": "R1.2b",
                "matched_cel": "discovery_aging == true",
                "task_status_code": "DONE",
                "litigation_task_id": 1,
                "work_item_kind": "spoof",
            }
        ),
        "car_insurance_claims",
    )
    payload = json.loads(raw)
    assert payload["ok"] is True
    assert payload["task_type_code"] == "ESCALATE_DISCOVERY"
    assert payload["claim_id"] == 402
    assert payload["table"] == "agent_run_audit"
    assert payload["audit_table"] == "agent_run_audit"
    assert len(captured) == 1
    assert 'INSERT INTO "iceberg-base"."agent_ops".agent_run_audit' in captured[0]
    assert 'INSERT INTO "iceberg-base"."car_insurance_claims".litigation_task' not in captured[0]
    audit = _audit_payload(captured[0])
    assert audit["work_item_kind"] == "litigation_task"
    assert audit["litigation_task_id"] == payload["litigation_task_id"]
    assert audit["litigation_case_id"] == 9101
    assert audit["claim_id"] == 402
    assert audit["task_type_code"] == "ESCALATE_DISCOVERY"
    assert audit["task_status_code"] == "OPEN"
    assert audit["due_date"] is None
    assert audit["run_id"] == "demo-402-e2e"
    assert audit["docket_number"] == "2025-CV-4412"
    assert audit["playbook_version"] == "claims-1"
    assert audit["probe_id"] == "R1.2b"
    assert audit["matched_cel"] == "discovery_aging == true"


def test_create_litigation_task_null_optional_fields(monkeypatch):
    captured: list[str] = []

    def fake_dml(sql: str):
        captured.append(sql)
        return "OK"

    monkeypatch.setattr("entry_ops_mcp.trino_db.execute_dml", fake_dml)
    raw = litigation_tasks.create_litigation_task(
        "demo-402-e2e",
        json.dumps({"claim_id": "402", "task_type_code": "COMPLETE_FILE"}),
        "car_insurance_claims",
    )
    payload = json.loads(raw)
    assert payload["ok"] is True
    audit = _audit_payload(captured[0])
    assert audit["litigation_case_id"] is None
    assert audit["due_date"] is None
    assert "CompleteLitigationFile" in captured[0]


def test_create_litigation_task_reports_audit_failure(monkeypatch):
    monkeypatch.setattr(
        "entry_ops_mcp.trino_db.execute_dml",
        lambda _sql: "Error: audit table missing",
    )
    raw = litigation_tasks.create_litigation_task(
        "demo-402-e2e",
        json.dumps({"claim_id": "402", "task_type_code": "COMPLETE_FILE"}),
        "car_insurance_claims",
    )
    payload = json.loads(raw)
    assert payload["ok"] is False
    assert payload["audit_written"] is False
    assert payload["table"] == "agent_run_audit"
    assert "audit table missing" in payload["error"]


def test_create_litigation_task_rejects_bad_type():
    raw = litigation_tasks.create_litigation_task(
        "demo-402-e2e",
        json.dumps({"claim_id": "402", "task_type_code": "INVENT"}),
    )
    payload = json.loads(raw)
    assert "error" in payload
    assert "task_type_code" in payload["error"]


def test_create_litigation_task_requires_claim_id():
    raw = litigation_tasks.create_litigation_task(
        "demo-402-e2e",
        json.dumps({"task_type_code": "COMPLETE_FILE"}),
    )
    assert "claim_id" in json.loads(raw)["error"]
