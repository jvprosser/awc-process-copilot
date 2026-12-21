"""Composite intake: legal pairs, compact route, checkpoint writer, queues."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from entry_ops_mcp.audit_writer import validate_run_id
from entry_ops_mcp.intake import intake_and_route, list_open_entries, record_checkpoint_and_route
from entry_ops_mcp.checkpoint_writer import record_checkpoint_input
from named_catalog_mcp.server import run_named_write

FIELDS = (
    "next_step",
    "coworker",
    "write",
    "task_type_code",
    "allowed_tools",
    "lane",
    "terminal",
    "letter_on_request",
    "routing_summary",
    "checks",
    "reason_probe_ids",
    "probe_id",
    "playbook_version",
    "matched_cel",
    "reason_code",
    "checkpoint_key",
    "checkpoint_prompt",
    "allowed_values",
    "checkpoint_context",
)


def _closed_query(pack_id, op, label, entry_id=None, params=None):
    if label == "get_claim_spine":
        return {
            "claim_id": 403,
            "claim_status_code": "CLOSED",
            "policy_id": 1001,
            "insurable_object_id": 201,
            "policy_covers_vehicle": True,
            "litigation_indicator": False,
            "subrogation_indicator": False,
        }
    return {"signals": {}}


def test_intake_rejects_mismatched_pair(monkeypatch, tmp_path):
    monkeypatch.setenv("ENTRY_SESSION_DIR", str(tmp_path))
    called = []

    def query(*args, **kwargs):
        called.append(args)
        return {}

    result = intake_and_route("fnol", "claim", "88", query=query)
    assert result["ok"] is False
    assert "not a legal pair" in result["error"]
    assert "next_step" not in result
    assert "run_id" not in result
    assert called == []


def test_intake_returns_validation_without_a_route(monkeypatch, tmp_path):
    monkeypatch.setenv("ENTRY_SESSION_DIR", str(tmp_path))

    def query(pack_id, op, label, entry_id=None, params=None):
        if "spine" in label:
            return {"claim_id": 1}
        return {"signals": {}}

    result = intake_and_route("claims", "claim", "1", query=query)
    assert result["valid"] is False
    assert "next_step" not in result
    assert "run_id" not in result
    assert "artifact_path" not in result
    assert "spine" not in result
    assert "signals" not in result


def test_intake_returns_compact_route(monkeypatch, tmp_path):
    monkeypatch.setenv("ENTRY_SESSION_DIR", str(tmp_path))
    result = intake_and_route("claims", "claim", "403", query=_closed_query)
    for field in FIELDS:
        assert field in result
    assert "artifact_path" not in result
    assert "spine" not in result
    assert "signals" not in result
    assert result["next_step"]
    assert result["routing_summary"]
    assert "routing_mode" not in result
    assert "blocking_route" not in result
    assert "active_lanes" not in result
    assert re.fullmatch(r"run-claims-403-[0-9a-f]{8}", result["run_id"])
    assert validate_run_id(result["run_id"]) == result["run_id"]
    _no_leaks(result)


def test_run_named_write_rejects_checkpoint_label():
    result = run_named_write("claims", "record_checkpoint_input", params={"run_id": "demo"})
    assert result["ok"] is False
    assert "record_checkpoint_input" in result["error"]


def test_checkpoint_rejects_unknown_key_and_disallowed_value(monkeypatch, tmp_path):
    monkeypatch.setenv("ENTRY_SESSION_DIR", str(tmp_path))
    dml: list[str] = []

    def write(*args, **kwargs):
        return record_checkpoint_input(*args, execute_dml=lambda sql: dml.append(sql) or "OK")

    def query(*args, **kwargs):
        raise AssertionError("intake should not run")

    unknown = record_checkpoint_and_route(
        "claims",
        "claim",
        "401",
        "demo-401",
        "not_a_gate",
        "YES",
        query=query,
        write_checkpoint=write,
    )
    assert unknown["ok"] is False
    assert "unknown checkpoint_key" in unknown["error"]

    denied = record_checkpoint_and_route(
        "claims",
        "claim",
        "401",
        "demo-401",
        "subro_waiver_approved",
        "MAYBE",
        query=query,
        write_checkpoint=write,
    )
    assert denied["ok"] is False
    assert "not allowed" in denied["error"]
    assert dml == []


def test_checkpoint_writes_directly_and_reroutes(monkeypatch, tmp_path):
    monkeypatch.setenv("ENTRY_SESSION_DIR", str(tmp_path))
    writes: list[str] = []

    def write(*args, **kwargs):
        return record_checkpoint_input(*args, execute_dml=lambda sql: writes.append(sql) or "OK")

    first = record_checkpoint_and_route(
        "claims",
        "claim",
        "403",
        "demo-403",
        "subro_waiver_approved",
        "WAIVE",
        query=_closed_query,
        write_checkpoint=write,
    )
    second = record_checkpoint_and_route(
        "claims",
        "claim",
        "403",
        "demo-403",
        "subro_waiver_approved",
        "PURSUE",
        query=_closed_query,
        write_checkpoint=write,
    )
    assert first["next_step"]
    assert second["next_step"]
    assert first["checkpoint_write"]["ok"] is True
    assert second["checkpoint_write"]["ok"] is True
    assert len(writes) == 4
    assert "entry_checkpoint_response" in writes[0]
    assert "entry_checkpoint_response" in writes[2]


@pytest.mark.parametrize("pack_id", ["fnol", "retirement_distributions", "retirement_rollovers"])
def test_list_open_entries_has_no_queue(pack_id):
    def query(*args, **kwargs):
        raise AssertionError("no query")

    result = list_open_entries(pack_id, "4", query=query)
    assert result["error"] == "no queue for this pack"


def test_list_open_entries_uses_fixed_labels():
    seen = []

    def query(pack_id, op, label, entry_id=None, params=None):
        seen.append((pack_id, label, params))
        return {"ok": True, "rows": []}

    list_open_entries("claims", "4", query=query)
    list_open_entries("underwriting", "9", query=query)
    assert seen == [
        ("claims", "list_adjuster_open_claims", {"party_id": "4"}),
        ("underwriting", "list_underwriter_open_submissions", {"party_id": "9"}),
    ]


def _no_leaks(value):
    if isinstance(value, dict):
        assert "spine" not in value
        assert "signals" not in value
        assert "artifact_path" not in value
        for item in value.values():
            _no_leaks(item)
    elif isinstance(value, list):
        for item in value:
            _no_leaks(item)


def _uw_query(survey_on_file: bool):
    root = Path(__file__).resolve().parents[3]
    spine = json.loads(
        (root / "packs/underwriting/fixtures/get_submission_spine/9106.json").read_text(
            encoding="utf-8"
        )
    )
    signals = json.loads(
        (
            root / "packs/underwriting/fixtures/get_submission_routing_signals/9106.json"
        ).read_text(encoding="utf-8")
    )
    signals["signals"]["has_survey_on_file"] = survey_on_file

    def query(pack_id, op, label, entry_id=None, params=None):
        if "spine" in label:
            return spine
        return signals

    return query


def test_underwriting_intake_passes_parallel_lanes(monkeypatch, tmp_path):
    monkeypatch.setenv("ENTRY_SESSION_DIR", str(tmp_path))
    result = intake_and_route(
        "underwriting", "submission", "9106", query=_uw_query(False)
    )
    assert result["routing_mode"] == "parallel_lanes"
    assert result["validation"]["valid"] is True
    assert result["blocking_route"] is None
    assert [lane["lane"] for lane in result["active_lanes"]] == [
        "risk_engineering",
        "senior_uw",
    ]
    assert result["next_step"] == "ORDER_RISK_ENGINEERING_SURVEY"
    assert "reason_probe_ids" in result
    assert re.fullmatch(r"run-underwriting-9106-[0-9a-f]{8}", result["run_id"])
    _no_leaks(result)


def test_underwriting_decline_intake_exposes_write_fields(monkeypatch, tmp_path):
    monkeypatch.setenv("ENTRY_SESSION_DIR", str(tmp_path))
    root = Path(__file__).resolve().parents[3]
    spine = json.loads(
        (root / "packs/underwriting/fixtures/get_submission_spine/9100.json").read_text(
            encoding="utf-8"
        )
    )
    signals = json.loads(
        (
            root / "packs/underwriting/fixtures/get_submission_routing_signals/9100.json"
        ).read_text(encoding="utf-8")
    )

    def query(pack_id, op, label, entry_id=None, params=None):
        if "spine" in label:
            return spine
        return signals

    result = intake_and_route("underwriting", "submission", "9100", query=query)
    route = result["blocking_route"]
    assert route["next_step"] == "DECLINE_UNINSURABLE_CLASS"
    assert route["write"] == "write_submission_decline"
    assert route["probe_id"] == "P00_PROHIBITED_CLASS_CODE"
    assert route["playbook_version"] == "2.10.0"
    assert route["reason_code"] == "OUT_OF_APPETITE"
    assert route["matched_cel"] == (
        '["325120", "325920", "713210", "424710"].exists(c, c == naics_code)'
    )
    assert result["probe_id"] == "P00_PROHIBITED_CLASS_CODE"
    assert result["playbook_version"] == "2.10.0"
    assert result["matched_cel"] == route["matched_cel"]
    assert re.fullmatch(r"run-underwriting-9100-[0-9a-f]{8}", result["run_id"])
    _no_leaks(result)


def test_underwriting_exception_intake_is_blocking(monkeypatch, tmp_path):
    monkeypatch.setenv("ENTRY_SESSION_DIR", str(tmp_path))
    root = Path(__file__).resolve().parents[3]
    spine = json.loads(
        (root / "packs/underwriting/fixtures/get_submission_spine/9100.json").read_text(
            encoding="utf-8"
        )
    )
    signals = json.loads(
        (
            root / "packs/underwriting/fixtures/get_submission_routing_signals/9100.json"
        ).read_text(encoding="utf-8")
    )
    signals["signals"]["ocr_document_present"] = True
    signals["signals"]["min_ocr_confidence"] = 0.5

    def query(pack_id, op, label, entry_id=None, params=None):
        if "spine" in label:
            return spine
        return signals

    result = intake_and_route("underwriting", "submission", "9100", query=query)
    assert result["routing_mode"] == "parallel_lanes"
    assert result["next_step"] == "RESOLVE_DOCUMENT_EXCEPTIONS"
    assert result["blocking_route"]["next_step"] == "RESOLVE_DOCUMENT_EXCEPTIONS"
    assert result["active_lanes"] == []
    assert result["blocking_route"]["disposition"]["next_step"] == "DECLINE_UNINSURABLE_CLASS"
    _no_leaks(result)


def test_checkpoint_rereads_parallel_lanes(monkeypatch, tmp_path):
    monkeypatch.setenv("ENTRY_SESSION_DIR", str(tmp_path))

    def write(*args, **kwargs):
        return json.dumps({"ok": True, "checkpoint_id": "lane-1"})

    result = record_checkpoint_and_route(
        "underwriting",
        "submission",
        "9106",
        "demo-9106",
        "lane_gate",
        "YES",
        query=_uw_query(False),
        write_checkpoint=write,
    )
    assert result["checkpoint_write"] == {"ok": True, "checkpoint_id": "lane-1"}
    assert result["blocking_route"] is None
    assert [lane["probe_id"] for lane in result["active_lanes"]] == [
        "P20_HIGH_TIV_REQUIRES_RISK_ENGINEERING",
        "P30_HIGH_VALUE_OR_NON_STANDARD_CONSTRUCTION",
    ]
    _no_leaks(result)


def test_checkpoint_sql_is_not_parsed_as_route():
    raw = record_checkpoint_input(
        "demo-401",
        "401",
        "subro_waiver_approved",
        "WAIVE",
        "claims",
        "car_insurance_claims",
        execute_dml=lambda _sql: "OK",
    )
    payload = json.loads(raw)
    assert payload["ok"] is True
    assert "next_step" not in payload


def test_blank_run_id_is_stored_separately_from_the_returned_route(monkeypatch, tmp_path):
    monkeypatch.setenv("ENTRY_SESSION_DIR", str(tmp_path))
    monkeypatch.setenv("TRINO_STUB_MODE", "0")
    writes: list[str] = []

    def write(*args, **kwargs):
        return record_checkpoint_input(*args, execute_dml=lambda sql: writes.append(sql) or "OK")

    result = record_checkpoint_and_route(
        "claims",
        "claim",
        "403",
        "",
        "subro_waiver_approved",
        "WAIVE",
        query=_closed_query,
        write_checkpoint=write,
    )
    stored = re.search(r"chk-claims-403-[0-9a-f]{8}", writes[0])
    assert stored is not None
    assert stored.group(0) != result["run_id"]
    assert re.fullmatch(r"run-claims-403-[0-9a-f]{8}", result["run_id"])
    assert validate_run_id(result["run_id"]) == result["run_id"]
    assert result["checkpoint_write"]["ok"] is True
    _no_leaks(result)


def test_caller_run_id_is_preserved_and_malformed_run_id_is_rejected(monkeypatch, tmp_path):
    monkeypatch.setenv("ENTRY_SESSION_DIR", str(tmp_path))
    monkeypatch.setenv("TRINO_STUB_MODE", "0")
    writes: list[str] = []

    def write(*args, **kwargs):
        return record_checkpoint_input(*args, execute_dml=lambda sql: writes.append(sql) or "OK")

    def query(*args, **kwargs):
        raise AssertionError("intake should not run")

    kept = record_checkpoint_and_route(
        "claims",
        "claim",
        "403",
        "demo-401",
        "subro_waiver_approved",
        "WAIVE",
        query=_closed_query,
        write_checkpoint=write,
    )
    assert "'demo-401'" in writes[0]
    assert re.fullmatch(r"run-claims-403-[0-9a-f]{8}", kept["run_id"])
    assert kept["run_id"] != "demo-401"

    rejected = record_checkpoint_and_route(
        "claims",
        "claim",
        "403",
        "../bad",
        "subro_waiver_approved",
        "WAIVE",
        query=query,
        write_checkpoint=write,
    )
    assert rejected["ok"] is False
    assert "run_id" in rejected["error"]


def test_blank_notes_are_sql_null_and_text_notes_are_verbatim(monkeypatch):
    monkeypatch.setenv("TRINO_STUB_MODE", "0")
    captured: list[str] = []

    def grab(sql: str) -> str:
        captured.append(sql)
        return "OK"

    blank = json.loads(
        record_checkpoint_input(
            "demo-401",
            "401",
            "subro_waiver_approved",
            "WAIVE",
            "claims",
            "car_insurance_claims",
            "",
            execute_dml=grab,
        )
    )
    spaces = json.loads(
        record_checkpoint_input(
            "   ",
            "401",
            "subro_waiver_approved",
            "WAIVE",
            "claims",
            "car_insurance_claims",
            "   ",
            execute_dml=grab,
        )
    )
    noted = json.loads(
        record_checkpoint_input(
            "demo-401",
            "401",
            "subro_waiver_approved",
            "WAIVE",
            "claims",
            "car_insurance_claims",
            "keep this note",
            execute_dml=grab,
        )
    )
    assert blank["ok"] is True
    assert spaces["ok"] is True
    assert noted["ok"] is True
    assert re.fullmatch(r"chk-claims-401-[0-9a-f]{8}", spaces["run_id"])
    assert ", NULL," in captured[0]
    assert ", NULL," in captured[2]
    assert "'   '" not in captured[2]
    assert "'keep this note'" in captured[4]
