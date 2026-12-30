"""Unit tests for create_pd_task named write (no Impala)."""

from __future__ import annotations

import json

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "packs" / "claims" / "handlers"))
import pd_tasks


def _audit_payload(sql: str) -> dict:
    start = sql.find("'{")
    end = sql.rfind("}'")
    assert start >= 0 and end > start
    return json.loads(sql[start + 1 : end + 1].replace("''", "'"))


def test_create_pd_task_ok():
    captured: list[str] = []

    def fake_dml(sql: str):
        captured.append(sql)
        return "OK"

    raw = pd_tasks.create_pd_task(
        "demo-401-pd",
        json.dumps(
            {
                "claim_id": "401",
                "task_type_code": "DETERMINE_FAULT",
                "loss_event_id": 301,
                "playbook_version": "claims-1",
                "probe_id": "R2.2",
                "matched_cel": "has_fault_determination == false",
                "task_status_code": "DONE",
                "incident_report_number": "SPOOF",
                "pd_task_id": 1,
                "work_item_kind": "spoof",
            }
        ),
        "car_insurance_claims",
        execute_dml=fake_dml,
    )
    payload = json.loads(raw)
    assert payload["ok"] is True
    assert payload["task_type_code"] == "DETERMINE_FAULT"
    assert payload["claim_id"] == 401
    assert payload["table"] == "agent_run_audit"
    assert payload["audit_table"] == "agent_run_audit"
    assert payload["next_step"] == "DetermineFault"
    assert len(captured) == 1
    assert 'INSERT INTO "iceberg-base"."agent_ops".agent_run_audit' in captured[0]
    assert 'INSERT INTO "iceberg-base"."car_insurance_claims".pd_task' not in captured[0]
    assert "DetermineFault" in captured[0]
    audit = _audit_payload(captured[0])
    assert audit["work_item_kind"] == "pd_task"
    assert audit["pd_task_id"] == payload["pd_task_id"]
    assert audit["claim_id"] == 401
    assert audit["loss_event_id"] == 301
    assert audit["task_type_code"] == "DETERMINE_FAULT"
    assert audit["task_status_code"] == "OPEN"
    assert audit["due_date"] is None
    assert audit["incident_report_number"] is None
    assert audit["run_id"] == "demo-401-pd"
    assert audit["playbook_version"] == "claims-1"
    assert audit["probe_id"] == "R2.2"
    assert audit["matched_cel"] == "has_fault_determination == false"


def test_create_pd_task_reports_audit_failure():
    captured: list[str] = []

    def fake_dml(sql: str):
        captured.append(sql)
        if "agent_run_audit" in sql:
            return "Error: audit table missing"
        return "OK"

    raw = pd_tasks.create_pd_task(
        "demo-401-pd",
        json.dumps({"claim_id": "401", "task_type_code": "PD_REVIEW"}),
        "car_insurance_claims",
        execute_dml=fake_dml,
    )
    payload = json.loads(raw)
    assert payload["ok"] is False
    assert payload["audit_written"] is False
    assert payload["table"] == "agent_run_audit"
    assert "audit table missing" in payload["error"]


def test_create_pd_task_reports_sms_failure():
    def fake_dml(sql: str):
        if "claim_outbound_message" in sql:
            return "Error: sms insert failed"
        return "OK"

    def fake_query(sql: str):
        if "claim_outbound_message" in sql:
            return []
        return [{"phone_number": "+1-555-0101"}]

    raw = pd_tasks.create_pd_task(
        "demo-401-pd",
        json.dumps({"claim_id": "401", "task_type_code": "COLLECT_INCIDENT_NUMBER"}),
        "car_insurance_claims",
        query_rows=fake_query,
        execute_dml=fake_dml,
    )
    payload = json.loads(raw)
    assert payload["ok"] is False
    assert payload["table"] == "agent_run_audit"
    assert payload["sms_written"] is False


def test_create_pd_task_reports_letter_failure(monkeypatch):
    def boom(*_args, **_kwargs):
        raise OSError("letter path missing")

    monkeypatch.setattr("entry_ops_mcp.document_store.save_entry_document", boom)
    raw = pd_tasks.create_pd_task(
        "demo-401-pd",
        json.dumps({"claim_id": "401", "task_type_code": "REQUEST_POLICE_REPORT"}),
        "car_insurance_claims",
        query_rows=lambda _sql: [{"incident_report_number": "SPD-25-11887"}],
        execute_dml=lambda _sql: "OK",
    )
    payload = json.loads(raw)
    assert payload["ok"] is False
    assert payload["table"] == "agent_run_audit"
    assert payload["letter_written"] is False
    assert payload["letter_error"] == "letter path missing"


def test_create_pd_task_reports_letter_save_not_ok(monkeypatch):
    monkeypatch.setattr(
        "entry_ops_mcp.document_store.save_entry_document",
        lambda *_args, **_kwargs: {"ok": False, "error": "CDF outbound HTTP 401"},
    )
    raw = pd_tasks.create_pd_task(
        "demo-401-pd",
        json.dumps({"claim_id": "401", "task_type_code": "REQUEST_POLICE_REPORT"}),
        "car_insurance_claims",
        query_rows=lambda _sql: [{"incident_report_number": "SPD-25-11887"}],
        execute_dml=lambda _sql: "OK",
    )
    payload = json.loads(raw)
    assert payload["ok"] is False
    assert payload["letter_written"] is False
    assert payload["letter_error"] == "CDF outbound HTTP 401"
    assert "document_id" not in payload
    assert "letter_path" not in payload


def test_create_pd_task_rejects_bad_type():
    raw = pd_tasks.create_pd_task(
        "demo-401-pd",
        json.dumps({"claim_id": "401", "task_type_code": "INVENT"}),
        execute_dml=lambda _sql: "OK",
    )
    payload = json.loads(raw)
    assert "error" in payload
    assert "task_type_code" in payload["error"]


def test_create_pd_task_requires_claim_id():
    raw = pd_tasks.create_pd_task(
        "demo-401-pd",
        json.dumps({"task_type_code": "PD_REVIEW"}),
        execute_dml=lambda _sql: "OK",
    )
    assert "claim_id" in json.loads(raw)["error"]


def test_create_pd_task_collect_sends_sms():
    captured: list[str] = []

    def fake_dml(sql: str):
        captured.append(sql)
        return "OK"

    def fake_query(sql: str):
        if "claim_outbound_message" in sql:
            return []
        assert "phone_number" in sql
        return [{"phone_number": "+1-555-0101"}]

    raw = pd_tasks.create_pd_task(
        "demo-401-pd",
        json.dumps({"claim_id": "401", "task_type_code": "COLLECT_INCIDENT_NUMBER"}),
        "car_insurance_claims",
        query_rows=fake_query,
        execute_dml=fake_dml,
    )
    payload = json.loads(raw)
    assert payload["ok"] is True
    assert payload["next_step"] == "CollectIncidentReportNumber"
    assert payload["to_phone"] == "+1-555-0101"
    assert "claims app" in payload["sms_body"]
    assert payload["sms_table"] == "claim_outbound_message"
    assert payload["sms_written"] is True
    assert payload["sms_already_sent"] is False
    assert payload["table"] == "agent_run_audit"
    assert any("claim_outbound_message" in s for s in captured)
    assert len(captured) == 2
    assert 'INSERT INTO "iceberg-base"."car_insurance_claims".claim_outbound_message' in captured[0]
    assert 'INSERT INTO "iceberg-base"."agent_ops".agent_run_audit' in captured[1]
    assert "401" not in payload["sms_body"]
    assert "CLM-" not in payload["sms_body"]
    audit = _audit_payload(captured[1])
    assert audit["sms_written"] is True
    assert audit["incident_report_number"] is None
    assert audit["loss_event_id"] is None
    assert audit["due_date"] is None


def test_create_pd_task_collect_skips_second_sms():
    captured: list[str] = []

    def fake_dml(sql: str):
        captured.append(sql)
        return "OK"

    def fake_query(sql: str):
        if "claim_outbound_message" in sql:
            return [
                {
                    "message_id": 9,
                    "to_phone": "+1-555-0101",
                    "body_text": "Please open the claims app and enter the police incident report number so we can request the exchange slip from the agency.",
                    "run_id": "demo-401-first",
                }
            ]
        raise AssertionError(f"unexpected query: {sql}")

    raw = pd_tasks.create_pd_task(
        "demo-401-again",
        json.dumps({"claim_id": "401", "task_type_code": "COLLECT_INCIDENT_NUMBER"}),
        "car_insurance_claims",
        query_rows=fake_query,
        execute_dml=fake_dml,
    )
    payload = json.loads(raw)
    assert payload["ok"] is True
    assert payload["sms_written"] is False
    assert payload["sms_already_sent"] is True
    assert payload["to_phone"] == "+1-555-0101"
    assert "claims app" in payload["sms_body"]
    assert not any('INSERT INTO "iceberg-base"."car_insurance_claims".claim_outbound_message' in s for s in captured)
    assert len(captured) == 1
    assert 'INSERT INTO "iceberg-base"."agent_ops".agent_run_audit' in captured[0]


def test_create_pd_task_request_ok_without_incident_number(tmp_path, monkeypatch):
    monkeypatch.setenv("ENTRY_SESSION_DIR", str(tmp_path))
    captured: list[str] = []

    def fake_dml(sql: str):
        captured.append(sql)
        return "OK"

    raw = pd_tasks.create_pd_task(
        "demo-401-pd",
        json.dumps({"claim_id": "401", "task_type_code": "REQUEST_POLICE_REPORT"}),
        "car_insurance_claims",
        query_rows=lambda _sql: [],
        execute_dml=fake_dml,
    )
    payload = json.loads(raw)
    assert payload["ok"] is True
    assert "incident_report_number" not in payload
    assert payload["letter_written"] is False
    assert payload["table"] == "agent_run_audit"
    assert "document_id" not in payload
    assert "letter_path" not in payload
    assert list(tmp_path.glob("*_letter.txt")) == []
    assert len(captured) == 1
    audit = _audit_payload(captured[0])
    assert audit["incident_report_number"] is None
    assert audit["letter_written"] is False


def test_create_pd_task_request_stores_incident_number(monkeypatch):
    captured: list[str] = []
    saved_calls: list[tuple] = []

    def fake_dml(sql: str):
        captured.append(sql)
        return "OK"

    def fake_save(*args, **kwargs):
        saved_calls.append((args, kwargs))
        return {
            "ok": True,
            "document_id": "doc-claims-401-abcd1234",
            "content_uri": "s3://awc-agent-artifacts/docs/claims/401/letter",
            "object_version_id": "v1",
            "sha256": "abc123",
        }

    monkeypatch.setattr("entry_ops_mcp.document_store.save_entry_document", fake_save)
    raw = pd_tasks.create_pd_task(
        "demo-401-pd",
        json.dumps({"claim_id": "401", "task_type_code": "REQUEST_POLICE_REPORT"}),
        "car_insurance_claims",
        query_rows=lambda _sql: [{"incident_report_number": "SPD-25-11887"}],
        execute_dml=fake_dml,
    )
    payload = json.loads(raw)
    assert payload["ok"] is True
    assert payload["incident_report_number"] == "SPD-25-11887"
    assert payload["letter_written"] is True
    assert payload["document_id"] == "doc-claims-401-abcd1234"
    assert payload["sha256"] == "abc123"
    assert payload["content_uri"] == "s3://awc-agent-artifacts/docs/claims/401/letter"
    assert payload["object_version_id"] == "v1"
    assert "letter_path" not in payload
    assert payload["letter_subject"] == "Police report request SPD-25-11887"
    assert "SPD-25-11887" in payload["letter_body"]
    assert "401" not in payload["letter_body"]
    assert "CLM-" not in payload["letter_body"]
    assert saved_calls[0][0][:5] == ("claims", "claim", 401, "demo-401-pd", "letter")
    assert saved_calls[0][1]["playbook_required"] is True
    assert len(captured) == 1
    assert "SPD-25-11887" in captured[0]
    audit = _audit_payload(captured[0])
    assert audit["incident_report_number"] == "SPD-25-11887"
    assert audit["letter_written"] is True
    assert audit["document_id"] == "doc-claims-401-abcd1234"
    assert audit["sha256"] == "abc123"


def test_create_pd_task_request_ok_even_if_police_on_file(monkeypatch):
    monkeypatch.setattr(
        "entry_ops_mcp.document_store.save_entry_document",
        lambda *_args, **_kwargs: {
            "ok": True,
            "document_id": "doc-claims-401-ffff",
            "content_uri": "stub://claims/claim/401/doc",
            "object_version_id": "stub-v1",
            "sha256": "def456",
        },
    )
    raw = pd_tasks.create_pd_task(
        "demo-401-pd",
        json.dumps({"claim_id": "401", "task_type_code": "REQUEST_POLICE_REPORT"}),
        "car_insurance_claims",
        query_rows=lambda sql: (
            [{"cnt": 1}]
            if "police_report" in sql
            else [{"incident_report_number": "SPD-25-11887"}]
        ),
        execute_dml=lambda _sql: "OK",
    )
    payload = json.loads(raw)
    assert payload["ok"] is True
    assert payload["incident_report_number"] == "SPD-25-11887"
    assert payload["letter_written"] is True
    assert payload["document_id"] == "doc-claims-401-ffff"
