"""Offline catalog fixtures. No Trino host and no Knox JWT."""

from __future__ import annotations

import json

import pytest

from entry_ops_core.entry import case_path
from entry_ops_mcp.intake import (
    _merge_stub_checkpoints,
    intake_and_route,
    list_open_entries,
    record_checkpoint_and_route,
)
from entry_ops_mcp.stub_store import get_checkpoint, record_checkpoint, reset_stub_state

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "packs" / "claims" / "handlers"))
from claim_tools import get_claim_routing_signals
from entry_ops_mcp.trino_db import connect
from entry_ops_mcp.audit_writer import record_audit_event
from named_catalog_mcp.server import run_named_query, run_named_write


@pytest.fixture(autouse=True)
def _stub_env(monkeypatch, tmp_path):
    monkeypatch.setenv("TRINO_STUB_MODE", "1")
    monkeypatch.setenv("ENTRY_SESSION_DIR", str(tmp_path))
    monkeypatch.delenv("TRINO_HOST", raising=False)
    monkeypatch.delenv("KNOX_JWT", raising=False)
    monkeypatch.delenv("TRINO_JWT", raising=False)
    monkeypatch.delenv("TRINO_STUB_STATE_PATH", raising=False)
    reset_stub_state()
    yield
    reset_stub_state()


def test_connect_is_blocked():
    with pytest.raises(RuntimeError, match="TRINO_STUB_MODE=1"):
        connect()


def test_claim_401_asks_for_the_subro_gate():
    result = intake_and_route("claims", "claim", "401")
    assert result["next_step"] == "RequestSubroDecision"
    assert result["checkpoint_key"] == "subro_waiver_approved"
    assert result["allowed_values"] == ["PURSUE", "WAIVE"]
    assert result["checkpoint_context"]["loss_date"] == "2026-01-15"
    assert result["checkpoint_context"]["net_recoverable_amount"] == 425.0
    assert "R4.1a" in result["reason_probe_ids"]


def test_checkpoint_rejects_unknown_key_and_value():
    unknown = record_checkpoint_and_route(
        "claims", "claim", "401", "demo-401", "not_a_gate", "WAIVE"
    )
    assert unknown["ok"] is False
    assert "unknown checkpoint_key" in unknown["error"]
    denied = record_checkpoint_and_route(
        "claims", "claim", "401", "demo-401", "subro_waiver_approved", "MAYBE"
    )
    assert denied["ok"] is False
    assert "not allowed" in denied["error"]


def test_waive_then_pursue_reroutes_without_notes_on_the_case(tmp_path):
    waived = record_checkpoint_and_route(
        "claims",
        "claim",
        "401",
        "demo-401",
        "subro_waiver_approved",
        "WAIVE",
        "Uneconomical under $500",
    )
    assert waived["next_step"] == "WaiveSubrogation"
    assert waived["coworker"] == "Subrogation Agent"
    stored = get_checkpoint("claims", "401", "subro_waiver_approved")
    assert stored is not None
    assert stored["response_notes"] == "Uneconomical under $500"
    assert stored["responded_by"] == "stub_user"
    case = json.loads(case_path("claims", "401").read_text(encoding="utf-8"))
    assert case["checkpoints"] == {"subro_waiver_approved": "WAIVE"}
    assert "response_notes" not in case["checkpoints"]
    assert not (tmp_path / "trino_stub_state.json").exists()

    pursued = record_checkpoint_and_route(
        "claims",
        "claim",
        "401",
        "demo-401",
        "subro_waiver_approved",
        "PURSUE",
    )
    assert pursued["next_step"] == "RequestSubroPursueReason"
    assert pursued["checkpoint_key"] == "subro_override_reason"
    assert get_checkpoint("claims", "401", "subro_waiver_approved")["response_value"] == "PURSUE"

    opened = record_checkpoint_and_route(
        "claims",
        "claim",
        "401",
        "demo-401",
        "subro_override_reason",
        "repeat adverse carrier",
        "repeat adverse carrier",
    )
    assert opened["next_step"] == "OpenSubrogationCase"
    assert opened["coworker"] == "Subrogation Agent"

    reset_stub_state()
    upfront = record_checkpoint_and_route(
        "claims",
        "claim",
        "401",
        "demo-401",
        "subro_waiver_approved",
        "PURSUE",
        "clear liability",
    )
    assert upfront["next_step"] == "OpenSubrogationCase"


def test_session_dir_does_not_leak_a_cleared_checkpoint():
    record_checkpoint_and_route(
        "claims",
        "claim",
        "401",
        "demo-401",
        "subro_waiver_approved",
        "WAIVE",
        "Uneconomical under $500",
    )
    reset_stub_state()
    again = intake_and_route("claims", "claim", "401")
    assert again["next_step"] == "RequestSubroDecision"


def test_claim_402_escalates_discovery():
    result = intake_and_route("claims", "claim", "402")
    assert result["next_step"] == "EscalateDiscovery"
    assert result["coworker"] == "Litigation Agent"
    assert result["task_type_code"] == "ESCALATE_DISCOVERY"


def test_underwriting_9104_opens_both_lanes():
    result = intake_and_route("underwriting", "submission", "9104")
    assert result["routing_mode"] == "parallel_lanes"
    assert result["next_step"] == "ORDER_RISK_ENGINEERING_SURVEY"
    assert [lane["lane"] for lane in result["active_lanes"]] == [
        "risk_engineering",
        "senior_uw",
    ]
    assert [lane["probe_id"] for lane in result["active_lanes"]] == [
        "P20_HIGH_TIV_REQUIRES_RISK_ENGINEERING",
        "P30_HIGH_VALUE_OR_NON_STANDARD_CONSTRUCTION",
    ]
    assert result["active_lanes"][0]["matched_cel"] == (
        "total_insured_value > 5000000 && (has_survey_on_file == false || survey_age_months > 24)"
    )
    assert result["active_lanes"][1]["matched_cel"] == (
        'total_insured_value > 10000000 || (construction_type == "FRAME" && total_insured_value > 2500000) || (year_built > 0 && year_built < 1975 && wiring_updated == false)'
    )


def test_queues_use_party_fixtures_and_miss_unknown_parties():
    claims = list_open_entries("claims", "4")
    assert claims["ok"] is True
    assert claims["rows"][0]["claim_id"] == "401"
    missing = list_open_entries("claims", "999")
    assert missing["ok"] is False
    assert "stub fixture not found" in missing["error"]
    submissions = list_open_entries("underwriting", "14")
    assert submissions["rows"][0]["submission_id"] == "9104"
    unknown = list_open_entries("underwriting", "9")
    assert unknown["ok"] is False
    assert "stub fixture not found" in unknown["error"]


def test_named_query_serves_views_and_list_still_works():
    subro = run_named_query("claims", "query", "get_subrogation_view", entry_id="401")
    assert subro["claim_id"] == 401
    litigation = run_named_query("claims", "query", "get_litigation_view", entry_id="402")
    assert litigation["litigation"]["docket_number"] == "2025-CV-4412"
    missing = run_named_query("claims", "query", "get_claim_spine", entry_id="999")
    assert missing["ok"] is False
    assert "stub fixture not found" in missing["error"]
    listed = run_named_query("claims", "list")
    assert listed.get("ok") is not False
    assert "reads" in listed or "labels" in listed or "queries" in listed


def test_named_write_stubs_after_required_params():
    rejected = run_named_write("claims", "record_checkpoint_input", {"run_id": "demo-401"})
    assert rejected["ok"] is False
    assert "record_checkpoint_input" in rejected["error"]
    for label in ("write_audit_event", "append_agent_audit_event"):
        blocked = run_named_write("claims", label, {"run_id": "demo-401", "event_json": "{}"})
        assert blocked["ok"] is False
        assert "record_audit_event" in blocked["error"]
    written = record_audit_event("claims", "demo-401", "{}")
    assert written == {"ok": True, "stub": True, "label": "write_audit_event"}


def _checkpoint_query(notes):
    def fake(sql):
        if "entry_checkpoint_response" in sql:
            return [
                {
                    "checkpoint_key": "subro_waiver_approved",
                    "response_value": "PURSUE",
                    "response_notes": notes,
                }
            ]
        return [{}]

    return fake


def test_live_signals_set_subro_decision_has_notes_from_notes():
    noted = json.loads(
        get_claim_routing_signals(
            "401",
            "car_insurance_claims",
            query_rows=_checkpoint_query("clear liability"),
        )
    )
    assert noted["signals"]["subro_decision_has_notes"] is True
    assert noted["signals"]["checkpoints"] == {"subro_waiver_approved": "PURSUE"}
    blank = json.loads(
        get_claim_routing_signals(
            "401",
            "car_insurance_claims",
            query_rows=_checkpoint_query("  "),
        )
    )
    assert blank["signals"]["subro_decision_has_notes"] is False
    absent = json.loads(
        get_claim_routing_signals(
            "401",
            "car_insurance_claims",
            query_rows=lambda sql: [],
        )
    )
    assert absent["signals"]["subro_decision_has_notes"] is False


def test_stub_overlay_sets_notes_flag_on_the_inner_signals_dict():
    envelope = {"claim_id": 401, "signals": {"checkpoints": {}, "has_subrogation_case": False}}
    absent = _merge_stub_checkpoints("claims", "401", envelope)
    assert absent["signals"]["subro_decision_has_notes"] is False
    assert "subro_decision_has_notes" not in absent

    record_checkpoint(
        "claims", "401", "subro_waiver_approved", "PURSUE", None, "demo", "chk-blank"
    )
    blank = _merge_stub_checkpoints("claims", "401", envelope)
    assert blank["signals"]["subro_decision_has_notes"] is False
    assert blank["signals"]["checkpoints"]["subro_waiver_approved"] == "PURSUE"

    record_checkpoint(
        "claims",
        "401",
        "subro_waiver_approved",
        "PURSUE",
        "clear liability",
        "demo",
        "chk-note",
    )
    noted = _merge_stub_checkpoints("claims", "401", envelope)
    assert noted["signals"]["subro_decision_has_notes"] is True
    assert noted["signals"]["checkpoints"]["subro_waiver_approved"] == "PURSUE"
