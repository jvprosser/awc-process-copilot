"""Unit tests for create_pd_task named write (no Impala)."""

from __future__ import annotations

import hashlib
import json

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "packs" / "claims" / "handlers"))
import pd_tasks

_PHONE = "+1-555-0101"
_PHONE_SHA = hashlib.sha256(_PHONE.encode("utf-8")).hexdigest()


def _sms_save(*_args, **_kwargs):
    return {
        "ok": True,
        "document_id": "doc-claims-401-sms",
        "content_uri": "stub://claims/claim/401/sms",
        "object_version_id": "stub-v1",
        "sha256": "sms123",
    }


def _audit_payload(sql: str) -> dict:
    start = sql.find("'{")
    end = sql.rfind("}'")
    assert start >= 0 and end > start
    return json.loads(sql[start + 1 : end + 1].replace("''", "'"))


def test_intake_incident_number_sql_reads_police_report():
    sql = pd_tasks.intake_incident_number_sql(401, "car_insurance_claims")
    assert '"iceberg-base"."car_insurance_claims".police_report' in sql
    assert "TRIM(report_number) AS incident_report_number" in sql
    assert "claim_id = 401" in sql
    assert "ORDER BY created_at DESC, police_report_id DESC" in sql
    assert "LIMIT 1" in sql
    assert "entry_checkpoint_response" not in sql
    assert "checkpoint_key" not in sql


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


def test_create_pd_task_reports_sms_failure(monkeypatch):
    monkeypatch.setattr("entry_ops_mcp.document_store.save_entry_document", _sms_save)

    def fake_dml(sql: str):
        if "outbound_message" in sql:
            return "Error: sms insert failed"
        return "OK"

    def fake_query(sql: str):
        if "outbound_message" in sql:
            return []
        return [{"phone_number": _PHONE}]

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


def test_create_pd_task_collect_fails_closed_on_sms_save(monkeypatch):
    captured: list[str] = []

    def boom(*_args, **_kwargs):
        raise OSError("sms path missing")

    monkeypatch.setattr("entry_ops_mcp.document_store.save_entry_document", boom)
    raw = pd_tasks.create_pd_task(
        "demo-401-pd",
        json.dumps({"claim_id": "401", "task_type_code": "COLLECT_INCIDENT_NUMBER"}),
        "car_insurance_claims",
        query_rows=lambda sql: [] if "outbound_message" in sql else [{"phone_number": _PHONE}],
        execute_dml=lambda sql: captured.append(sql) or "OK",
    )
    payload = json.loads(raw)
    assert payload["ok"] is False
    assert payload["sms_written"] is False
    assert payload["audit_written"] is False
    assert captured == []


def test_create_pd_task_collect_fails_closed_when_sms_save_not_ok(monkeypatch):
    captured: list[str] = []
    monkeypatch.setattr(
        "entry_ops_mcp.document_store.save_entry_document",
        lambda *_args, **_kwargs: {"ok": False, "error": "CDF outbound HTTP 401"},
    )
    raw = pd_tasks.create_pd_task(
        "demo-401-pd",
        json.dumps({"claim_id": "401", "task_type_code": "COLLECT_INCIDENT_NUMBER"}),
        "car_insurance_claims",
        query_rows=lambda sql: [] if "outbound_message" in sql else [{"phone_number": _PHONE}],
        execute_dml=lambda sql: captured.append(sql) or "OK",
    )
    payload = json.loads(raw)
    assert payload["ok"] is False
    assert payload["error"] == "CDF outbound HTTP 401"
    assert captured == []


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


def test_create_pd_task_collect_sends_sms(monkeypatch):
    captured: list[str] = []
    saved_calls: list[tuple] = []

    def fake_dml(sql: str):
        captured.append(sql)
        return "OK"

    def fake_query(sql: str):
        if "outbound_message" in sql:
            return []
        assert "phone_number" in sql
        return [{"phone_number": _PHONE}]

    def fake_save(*args, **kwargs):
        saved_calls.append((args, kwargs))
        return _sms_save()

    monkeypatch.setattr("entry_ops_mcp.document_store.save_entry_document", fake_save)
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
    assert "to_phone" not in payload
    assert "sms_body" not in payload
    assert "sms_table" not in payload
    assert payload["sms_written"] is True
    assert payload["sms_already_sent"] is False
    assert payload["table"] == "agent_run_audit"
    assert payload["recipient_sha256"] == _PHONE_SHA
    assert payload["document_id"] == "doc-claims-401-sms"
    assert payload["sha256"] == "sms123"
    assert isinstance(payload["message_id"], str)
    assert len(captured) == 2
    assert 'INSERT INTO "iceberg-base"."agent_ops".outbound_message' in captured[0]
    assert f"'{payload['message_id']}'" in captured[0]
    assert _PHONE not in captured[0]
    assert "body_text" not in captured[0]
    assert 'INSERT INTO "iceberg-base"."agent_ops".agent_run_audit' in captured[1]
    assert saved_calls[0][0][:5] == ("claims", "claim", 401, "demo-401-pd", "sms")
    assert saved_calls[0][1]["sms_written"] is True
    audit = _audit_payload(captured[1])
    assert audit["sms_written"] is True
    assert audit["recipient_sha256"] == _PHONE_SHA
    assert audit["document_id"] == "doc-claims-401-sms"
    assert "to_phone" not in audit
    assert "sms_body" not in audit
    assert audit["incident_report_number"] is None
    assert audit["loss_event_id"] is None
    assert audit["due_date"] is None


def test_create_pd_task_collect_skips_second_sms(monkeypatch):
    captured: list[str] = []
    saved_calls: list[tuple] = []

    def fake_dml(sql: str):
        captured.append(sql)
        return "OK"

    def fake_query(sql: str):
        if "outbound_message" in sql:
            return [
                {
                    "message_id": "sms-claims-401-collect",
                    "recipient_sha256": _PHONE_SHA,
                    "document_id": "doc-claims-401-sms",
                    "run_id": "demo-401-first",
                }
            ]
        raise AssertionError(f"unexpected query: {sql}")

    def fake_save(*args, **kwargs):
        saved_calls.append((args, kwargs))
        return _sms_save()

    monkeypatch.setattr("entry_ops_mcp.document_store.save_entry_document", fake_save)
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
    assert "to_phone" not in payload
    assert "sms_body" not in payload
    assert payload["message_id"] == "sms-claims-401-collect"
    assert payload["recipient_sha256"] == _PHONE_SHA
    assert saved_calls == []
    assert not any('INSERT INTO "iceberg-base"."agent_ops".outbound_message' in s for s in captured)
    assert len(captured) == 1
    assert 'INSERT INTO "iceberg-base"."agent_ops".agent_run_audit' in captured[0]
    audit = _audit_payload(captured[0])
    assert audit["sms_already_sent"] is True
    assert "to_phone" not in audit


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
    seen_sql: list[str] = []

    def fake_query(sql: str):
        seen_sql.append(sql)
        return [{"incident_report_number": "SPD-25-11887"}]

    raw = pd_tasks.create_pd_task(
        "demo-401-pd",
        json.dumps({"claim_id": "401", "task_type_code": "REQUEST_POLICE_REPORT"}),
        "car_insurance_claims",
        query_rows=fake_query,
        execute_dml=fake_dml,
    )
    payload = json.loads(raw)
    assert payload["ok"] is True
    assert payload["incident_report_number"] == "SPD-25-11887"
    assert any(
        '"iceberg-base"."car_insurance_claims".police_report' in sql
        and "TRIM(report_number)" in sql
        for sql in seen_sql
    )
    assert all("entry_checkpoint_response" not in sql for sql in seen_sql)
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
            [{"incident_report_number": "SPD-25-11887"}]
            if "TRIM(report_number) AS incident_report_number" in sql
            else [{"cnt": 1}]
        ),
        execute_dml=lambda _sql: "OK",
    )
    payload = json.loads(raw)
    assert payload["ok"] is True
    assert payload["incident_report_number"] == "SPD-25-11887"
    assert payload["letter_written"] is True
    assert payload["document_id"] == "doc-claims-401-ffff"
