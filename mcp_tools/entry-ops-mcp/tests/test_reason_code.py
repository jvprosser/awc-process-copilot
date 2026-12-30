"""reason_code threading, SQL NULL, and two-turn parent validation."""

from __future__ import annotations

import json

import pytest

from entry_ops_mcp.checkpoint_writer import record_checkpoint_input, record_checkpoints_batch
from entry_ops_mcp.intake import record_checkpoint_and_route
from entry_ops_mcp.server import record_checkpoint_and_route as server_record
from entry_ops_mcp.stub_store import get_checkpoint, get_latest_checkpoints, reset_stub_state


@pytest.fixture(autouse=True)
def _stub_env(monkeypatch, tmp_path):
    monkeypatch.setenv("TRINO_STUB_MODE", "1")
    monkeypatch.setenv("ENTRY_SESSION_DIR", str(tmp_path))
    reset_stub_state()
    yield
    reset_stub_state()


def test_blank_reason_code_is_sql_null_and_skips_parent_lookup(monkeypatch):
    monkeypatch.setenv("TRINO_STUB_MODE", "0")
    captured: list[str] = []

    def boom(_sql: str):
        raise AssertionError("blank reason_code must not query the parent")

    raw = record_checkpoint_input(
        "demo-401",
        "401",
        "subro_override_reason",
        "repeat adverse carrier",
        "claims",
        "car_insurance_claims",
        "repeat adverse carrier",
        "",
        execute_dml=lambda sql: captured.append(sql) or "OK",
        query_rows=boom,
    )
    payload = json.loads(raw)
    assert payload["ok"] is True
    assert "reason_code" in captured[0]
    assert ", NULL, " in captured[0]


def test_server_threads_reason_code_and_omits_it_from_the_route(monkeypatch, tmp_path):
    monkeypatch.setenv("ENTRY_SESSION_DIR", str(tmp_path))
    result = server_record(
        "claims",
        "claim",
        "401",
        "subro_waiver_approved",
        "PURSUE",
        "demo-401",
        "repeat adverse carrier",
        "REPEAT_ADVERSE_CARRIER",
    )
    stored = get_checkpoint("claims", "401", "subro_waiver_approved")
    assert stored is not None
    assert stored["reason_code"] == "REPEAT_ADVERSE_CARRIER"
    assert stored["response_notes"] == "repeat adverse carrier"
    assert get_latest_checkpoints("claims", "401") == {"subro_waiver_approved": "PURSUE"}
    assert result.get("checkpoint_write", {}).get("ok") is True
    assert "REPEAT_ADVERSE_CARRIER" not in json.dumps(result)
    assert result.get("reason_code") in (None, "")


def test_intake_forwards_reason_code_to_the_writer():
    seen: list[tuple] = []

    def write(*args, **kwargs):
        seen.append(args)
        return json.dumps({"ok": True, "checkpoint_id": "chk-1"})

    result = record_checkpoint_and_route(
        "claims",
        "claim",
        "401",
        "demo-401",
        "subro_waiver_approved",
        "WAIVE",
        "uneconomical",
        "UNECONOMICAL_RECOVERY",
        write_checkpoint=write,
    )
    assert seen[0][-1] == "UNECONOMICAL_RECOVERY"
    assert "UNECONOMICAL_RECOVERY" not in json.dumps(result)


def test_two_turn_reason_code_must_match_parent_decision():
    pursue = json.loads(
        record_checkpoint_input(
            "demo-401",
            "401",
            "subro_waiver_approved",
            "PURSUE",
            "claims",
            "car_insurance_claims",
            "repeat carrier",
            "REPEAT_ADVERSE_CARRIER",
        )
    )
    assert pursue["ok"] is True
    waived_code = json.loads(
        record_checkpoint_input(
            "demo-401b",
            "401",
            "subro_override_reason",
            "too small",
            "claims",
            "car_insurance_claims",
            "too small",
            "UNECONOMICAL_RECOVERY",
        )
    )
    assert waived_code["ok"] is False
    assert "disallowed reason_code" in waived_code["error"]

    reset_stub_state()
    waive = json.loads(
        record_checkpoint_input(
            "demo-402",
            "401",
            "subro_waiver_approved",
            "WAIVE",
            "claims",
            "car_insurance_claims",
            "uneconomical",
            "UNECONOMICAL_RECOVERY",
        )
    )
    assert waive["ok"] is True
    pursue_code = json.loads(
        record_checkpoint_input(
            "demo-402b",
            "401",
            "subro_override_reason",
            "repeat carrier",
            "claims",
            "car_insurance_claims",
            "repeat carrier",
            "REPEAT_ADVERSE_CARRIER",
        )
    )
    assert pursue_code["ok"] is False

    reset_stub_state()
    orphan = json.loads(
        record_checkpoint_input(
            "demo-403",
            "401",
            "subro_override_reason",
            "repeat carrier",
            "claims",
            "car_insurance_claims",
            "repeat carrier",
            "REPEAT_ADVERSE_CARRIER",
        )
    )
    assert orphan["ok"] is False


def test_batch_prevalidates_reason_code_and_in_batch_parent():
    bad = record_checkpoints_batch(
        "claims",
        "401",
        [
            {
                "checkpoint_key": "subro_waiver_approved",
                "response_value": "PURSUE",
                "reason_code": "REPEAT_ADVERSE_CARRIER",
            },
            {
                "checkpoint_key": "subro_override_reason",
                "response_value": "too small",
                "response_notes": "too small",
                "reason_code": "UNECONOMICAL_RECOVERY",
            },
        ],
        database="car_insurance_claims",
        run_id="demo-batch-bad",
    )
    assert bad["ok"] is False
    assert get_checkpoint("claims", "401", "subro_waiver_approved") is None

    good = record_checkpoints_batch(
        "claims",
        "401",
        [
            {
                "checkpoint_key": "subro_waiver_approved",
                "response_value": "PURSUE",
                "reason_code": "REPEAT_ADVERSE_CARRIER",
            },
            {
                "checkpoint_key": "subro_override_reason",
                "response_value": "repeat carrier",
                "response_notes": "repeat carrier",
                "reason_code": "REPEAT_ADVERSE_CARRIER",
            },
        ],
        database="car_insurance_claims",
        run_id="demo-batch-good",
    )
    assert good["ok"] is True
    parent = get_checkpoint("claims", "401", "subro_waiver_approved")
    child = get_checkpoint("claims", "401", "subro_override_reason")
    assert parent["reason_code"] == "REPEAT_ADVERSE_CARRIER"
    assert child["reason_code"] == "REPEAT_ADVERSE_CARRIER"
