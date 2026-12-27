"""intake_and_route attaches checkpoint_precedent only when a reviewed file exists."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from entry_ops_core.entry import resolve_pack
from entry_ops_mcp.intake import intake_and_route, record_checkpoint_and_route
from entry_ops_mcp.precedent import get_checkpoint_precedent, read_checkpoint_precedent
from entry_ops_mcp.stub_store import reset_stub_state

ROOT = Path(__file__).resolve().parents[3]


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


def test_claim_401_attaches_reviewed_precedent():
    expected = (resolve_pack("claims") / "precedents" / "subro_waiver_approved.md").read_text(
        encoding="utf-8"
    )
    result = intake_and_route("claims", "claim", "401")
    assert result["checkpoint_key"] == "subro_waiver_approved"
    assert result["checkpoint_precedent"] == expected
    assert "pursue-1" in result["checkpoint_precedent"]
    assert "PURSUE" in result["checkpoint_precedent"]
    assert "repeat adverse carrier" in result["checkpoint_precedent"]
    _no_leaks(result)


def test_bare_pursue_omits_checkpoint_precedent():
    result = record_checkpoint_and_route(
        "claims",
        "claim",
        "401",
        "demo-401",
        "subro_waiver_approved",
        "PURSUE",
    )
    assert result["next_step"] == "RequestSubroPursueReason"
    assert result["checkpoint_key"] == "subro_override_reason"
    assert "checkpoint_precedent" not in result
    _no_leaks(result)


def test_claim_402_omits_checkpoint_precedent():
    result = intake_and_route("claims", "claim", "402")
    assert not result.get("checkpoint_key")
    assert "checkpoint_precedent" not in result
    _no_leaks(result)


@pytest.mark.parametrize(
    ("pack_id", "entry_type", "entry_id", "query"),
    [
        ("underwriting", "submission", "9104", None),
        ("fnol_voice", "fnol", "89", None),
        (
            "retirement_rollovers",
            "rollover",
            "8001",
            _query_from(
                ROOT / "packs/retirement_rollovers/fixtures/get_rollover_spine/8001.json",
                ROOT
                / "packs/retirement_rollovers/fixtures/get_rollover_routing_signals/8001.json",
            ),
        ),
    ],
)
def test_non_claims_packs_omit_checkpoint_precedent(pack_id, entry_type, entry_id, query):
    result = intake_and_route(pack_id, entry_type, entry_id, query=query)
    assert result.get("validation", {}).get("valid") is True or result.get("next_step")
    assert "checkpoint_precedent" not in result
    _no_leaks(result)


def test_get_checkpoint_precedent_matches_reader_and_fails_closed():
    tool = get_checkpoint_precedent("claims", "subro_waiver_approved")
    helper = read_checkpoint_precedent("claims", "subro_waiver_approved")
    assert tool == helper
    assert tool["ok"] is True
    assert tool["found"] is True
    expected = (resolve_pack("claims") / "precedents" / "subro_waiver_approved.md").read_text(
        encoding="utf-8"
    )
    assert tool["precedent_markdown"] == expected
    escaped = get_checkpoint_precedent("claims", "..")
    slashed = get_checkpoint_precedent("claims", "a/b")
    unknown = get_checkpoint_precedent("claims", "not_a_gate")
    assert escaped["ok"] is False
    assert "escapes" in escaped["error"]
    assert slashed["ok"] is False
    assert "escapes" in slashed["error"]
    assert unknown["ok"] is False
    assert "unknown checkpoint_key" in unknown["error"]
