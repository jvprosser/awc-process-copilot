"""Voice FNOL stub intake, batch checkpoints, and unchanged compact routes."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from entry_ops_mcp.checkpoint_writer import record_checkpoint_input, record_checkpoints_batch
from entry_ops_mcp.intake import intake_and_route, record_checkpoints_and_route
from entry_ops_mcp.stub_store import get_latest_checkpoints, reset_stub_state
from named_catalog_mcp.server import run_named_write

ROOT = Path(__file__).resolve().parents[3]
STUB = Path(__file__).resolve().parents[1] / "src" / "entry_ops_mcp" / "stub_fixtures"


@pytest.fixture(autouse=True)
def _stub(monkeypatch, tmp_path):
    monkeypatch.setenv("TRINO_STUB_MODE", "1")
    monkeypatch.setenv("ENTRY_SESSION_DIR", str(tmp_path))
    reset_stub_state()
    yield
    reset_stub_state()


def _load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _query_from(spine_path: Path, signals_path: Path):
    spine = _load(spine_path)
    signals = _load(signals_path)

    def query(pack_id, op, label, entry_id=None, params=None):
        if "spine" in str(label):
            return spine
        return signals

    return query


def test_existing_compact_routes_omit_voxtral_and_voice_notice_has_it():
    claims = intake_and_route("claims", "claim", "401")
    assert claims["validation"]["valid"] is True
    assert "voxtral" not in claims
    assert "voice" not in claims

    fnol = intake_and_route(
        "fnol",
        "fnol",
        "88",
        query=lambda pack_id, op, label, entry_id=None, params=None: (
            {
                "fnol_id": 88,
                "policy_id": 1001,
                "insurable_object_id": 201,
                "triage_status_code": "CONVERTED",
                "policy_number": "PA-1001",
            }
            if "spine" in str(label)
            else {"signals": {"has_injury": False, "checkpoints": {}}}
        ),
    )
    assert fnol["next_step"] == "FnolAlreadyTriaged"
    assert "voxtral" not in fnol
    assert "voice" not in fnol

    underwriting = intake_and_route(
        "underwriting",
        "submission",
        "9101",
        query=_query_from(
            STUB / "underwriting" / "get_submission_spine" / "9104.json",
            STUB / "underwriting" / "get_submission_routing_signals" / "9104.json",
        ),
    )
    assert underwriting["validation"]["valid"] is True
    assert "voxtral" not in underwriting
    assert "voice" not in underwriting

    distributions = intake_and_route(
        "retirement_distributions",
        "distribution",
        "7002",
        query=_query_from(
            ROOT / "packs/retirement_distributions/fixtures/get_distribution_spine/7002.json",
            ROOT / "packs/retirement_distributions/fixtures/get_distribution_routing_signals/7002.json",
        ),
    )
    assert distributions["validation"]["valid"] is True
    assert "voxtral" not in distributions
    assert "voice" not in distributions

    rollovers = intake_and_route(
        "retirement_rollovers",
        "rollover",
        "8001",
        query=_query_from(
            ROOT / "packs/retirement_rollovers/fixtures/get_rollover_spine/8001.json",
            ROOT / "packs/retirement_rollovers/fixtures/get_rollover_routing_signals/8001.json",
        ),
    )
    assert rollovers["validation"]["valid"] is True
    assert "voxtral" not in rollovers
    assert "voice" not in rollovers

    voice = intake_and_route("fnol_voice", "fnol", "89")
    assert voice["next_step"] == "CollectCallerSafety"
    assert "voxtral" not in voice
    heard = voice["voice"]
    assert heard["voice_name"] == "Magpie-Multilingual.EN-US.Aria.Calm"
    assert heard["sample_rate_hz"] == 22050
    assert heard["emergency_values"] == ["EMERGENCY_911"]
    assert heard["speaking_line"].startswith("You are calling about policy PA-1001")
    assert "2023 Honda CR-V" in heard["speaking_line"]
    assert voice["checkpoint_prompt"] == "Is anyone hurt, and is the caller safe?"
    slots = heard["collectible_checkpoints"]
    assert len(slots) == 5
    dated = next(item for item in slots if item["checkpoint_key"] == "reported_loss_date")
    assert dated["checkpoint_prompt"] == "What date did the loss happen?"
    assert dated["extractor_hint"] == "Normalize spoken date to YYYY-MM-DD."


def _slots(third: str, band: str) -> list[dict[str, str]]:
    return [
        {"checkpoint_key": "caller_safe_and_injuries", "response_value": "NO_INJURY"},
        {"checkpoint_key": "reported_loss_date", "response_value": "2026-12-14"},
        {"checkpoint_key": "reported_loss_cause", "response_value": "COLLISION"},
        {"checkpoint_key": "third_party_involved", "response_value": third},
        {"checkpoint_key": "estimated_damage_band", "response_value": band},
    ]


def test_batch_rejects_before_any_write_and_accepts_yes_no():
    assert record_checkpoints_batch("fnol_voice", "89", [])["ok"] is False
    assert get_latest_checkpoints("fnol_voice", "89") == {}
    dup = record_checkpoints_batch(
        "fnol_voice",
        "89",
        [
            {"checkpoint_key": "third_party_involved", "response_value": "YES"},
            {"checkpoint_key": "third_party_involved", "response_value": "NO"},
        ],
    )
    assert "Duplicate checkpoint_key" in dup["error"]
    assert get_latest_checkpoints("fnol_voice", "89") == {}
    unknown = record_checkpoints_batch(
        "fnol_voice",
        "89",
        [{"checkpoint_key": "not_a_slot", "response_value": "YES"}],
    )
    assert unknown["ok"] is False
    bad = record_checkpoints_batch(
        "fnol_voice",
        "89",
        [{"checkpoint_key": "third_party_involved", "response_value": "MAYBE"}],
    )
    assert bad["ok"] is False
    invalid = record_checkpoints_batch(
        "fnol_voice",
        "89",
        [{"checkpoint_key": "third_party_involved", "response_value": "NO"}],
        run_id="../bad",
    )
    assert invalid["ok"] is False
    assert get_latest_checkpoints("fnol_voice", "89") == {}
    accepted = record_checkpoints_batch(
        "fnol_voice",
        "89",
        [{"checkpoint_key": "third_party_involved", "response_value": "YES"}],
        run_id="voice-89",
    )
    assert accepted["ok"] is True
    assert accepted["database"] == "car_insurance_claims"
    assert get_latest_checkpoints("fnol_voice", "89")["third_party_involved"] == "YES"
    reset_stub_state()
    again = record_checkpoints_batch(
        "fnol_voice",
        "89",
        [{"checkpoint_key": "third_party_involved", "response_value": "NO"}],
        run_id="voice-89",
    )
    assert again["ok"] is True
    assert get_latest_checkpoints("fnol_voice", "89")["third_party_involved"] == "NO"


def test_batch_stops_when_a_write_returns_not_ok(monkeypatch):
    calls = {"n": 0}
    real = record_checkpoint_input

    def wrapped(*args, **kwargs):
        calls["n"] += 1
        if calls["n"] == 2:
            return json.dumps({"ok": False, "error": "stopped"})
        return real(*args, **kwargs)

    monkeypatch.setattr("entry_ops_mcp.checkpoint_writer.record_checkpoint_input", wrapped)
    result = record_checkpoints_batch("fnol_voice", "89", _slots("NO", "UNDER_500"), run_id="voice-89")
    assert result["ok"] is False
    assert calls["n"] == 2


def test_stub_notice_89_walks_intake_then_triage():
    first = intake_and_route("fnol_voice", "fnol", "89")
    assert first["next_step"] == "CollectCallerSafety"
    assert len(first["voice"]["collectible_checkpoints"]) == 5
    second = record_checkpoints_and_route(
        "fnol_voice",
        "fnol",
        "89",
        [
            {"checkpoint_key": "caller_safe_and_injuries", "response_value": "NO_INJURY"},
            {"checkpoint_key": "reported_loss_date", "response_value": "2026-12-14"},
            {"checkpoint_key": "reported_loss_cause", "response_value": "COLLISION"},
        ],
        run_id="voice-89",
    )
    assert second["next_step"] == "CollectThirdParty"
    assert len(second["voice"]["collectible_checkpoints"]) == 2
    third = record_checkpoints_and_route(
        "fnol_voice",
        "fnol",
        "89",
        [
            {"checkpoint_key": "third_party_involved", "response_value": "NO"},
            {"checkpoint_key": "estimated_damage_band", "response_value": "UNDER_500"},
        ],
        run_id="voice-89",
    )
    assert third["next_step"] == "FinalizeFnolIntake"
    finalized = run_named_write(
        "fnol_voice",
        "finalize_fnol_intake",
        {
            "run_id": third["run_id"],
            "event_json": json.dumps({"fnol_id": 89, "next_step": "FinalizeFnolIntake"}),
        },
    )
    assert finalized["ok"] is True
    routed = intake_and_route("fnol_voice", "fnol", "89")
    assert routed["next_step"] == "ConvertFnolToIncidentOnly"

    reset_stub_state()
    record_checkpoints_batch("fnol_voice", "89", _slots("NO", "BAND_500_1000"), run_id="voice-89")
    run_named_write(
        "fnol_voice",
        "finalize_fnol_intake",
        {
            "run_id": "voice-89",
            "event_json": json.dumps({"fnol_id": 89, "next_step": "FinalizeFnolIntake"}),
        },
    )
    band = intake_and_route("fnol_voice", "fnol", "89")
    assert band["next_step"] == "FnolAdjusterReview"

    reset_stub_state()
    record_checkpoints_batch("fnol_voice", "89", _slots("NO", "OVER_1000"), run_id="voice-89")
    run_named_write(
        "fnol_voice",
        "finalize_fnol_intake",
        {
            "run_id": "voice-89",
            "event_json": json.dumps({"fnol_id": 89, "next_step": "FinalizeFnolIntake"}),
        },
    )
    claim = intake_and_route("fnol_voice", "fnol", "89")
    assert claim["next_step"] == "ConvertFnolToClaim"
    converted = run_named_write(
        "fnol_voice",
        "convert_fnol_to_claim",
        {
            "run_id": claim["run_id"],
            "event_json": json.dumps({"fnol_id": 89, "next_step": "ConvertFnolToClaim"}),
        },
    )
    assert converted["claim_id"] == 80089
