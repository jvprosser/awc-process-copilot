"""Live shared precedent reader: governance, fallback, cache, and intake parity."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from entry_ops_core.entry import resolve_pack
from entry_ops_mcp.checkpoint_writer import record_checkpoint_input
from entry_ops_mcp.intake import intake_and_route, record_checkpoint_and_route
from entry_ops_mcp.precedent import (
    clear_precedent_cache,
    get_checkpoint_precedent,
    read_checkpoint_precedent,
)
from entry_ops_mcp.stub_store import reset_stub_state

STUB = Path(__file__).resolve().parents[1] / "src" / "entry_ops_mcp" / "stub_fixtures"


@pytest.fixture(autouse=True)
def _live_env(monkeypatch, tmp_path):
    monkeypatch.setenv("TRINO_STUB_MODE", "0")
    monkeypatch.setenv("PRECEDENT_SOURCE", "trino")
    monkeypatch.setenv("PRECEDENT_FILE_FALLBACK", "1")
    monkeypatch.setenv("PRECEDENT_AUTO_PUBLISH_CODES", "1")
    monkeypatch.setenv("PRECEDENT_MIN_CITATIONS", "3")
    monkeypatch.setenv("PRECEDENT_CACHE_TTL_SECONDS", "60")
    monkeypatch.setenv("ENTRY_SESSION_DIR", str(tmp_path))
    monkeypatch.setenv("TRINO_HOST", "trino.test")
    monkeypatch.setenv("KNOX_JWT", "header.payload.sig")
    monkeypatch.delenv("TRINO_JWT", raising=False)
    clear_precedent_cache()
    reset_stub_state()
    yield
    clear_precedent_cache()
    reset_stub_state()


def _load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _query_401(pack_id, op, label, entry_id=None, params=None):
    if "spine" in str(label):
        return _load(STUB / "claims" / "get_claim_spine" / "401.json")
    return _load(STUB / "claims" / "get_claim_routing_signals" / "401.json")


def _live_row(decision="PURSUE", code="REPEAT_ADVERSE_CARRIER", count=3):
    return {
        "decision_value": decision,
        "reason_code": code,
        "citation_count": count,
        "date_start": "2026-12-17T18:00:00Z",
        "date_end": "2026-12-27T18:10:00Z",
    }


def test_child_override_key_short_circuits_without_trino(monkeypatch):
    def boom(_sql):
        raise AssertionError("child keys must not open Trino")

    monkeypatch.setattr("entry_ops_mcp.precedent._query_rows", boom)
    result = read_checkpoint_precedent("claims", "subro_override_reason")
    assert result["ok"] is True
    assert result["found"] is False
    assert result["source"] == "none"


def test_live_structured_code_surfaces_and_matches_intake(monkeypatch):
    calls = []

    def rows(sql: str):
        calls.append(sql)
        if "checkpoint_precedent" in sql:
            return []
        return [_live_row()]

    monkeypatch.setattr("entry_ops_mcp.precedent._query_rows", rows)
    tool = get_checkpoint_precedent("claims", "subro_waiver_approved")
    helper = read_checkpoint_precedent("claims", "subro_waiver_approved")
    assert tool["found"] is True
    assert helper["found"] is True
    assert "pursue-repeat-adverse-carrier" in tool["precedent_markdown"]
    assert "Repeat adverse carrier (batch recovery potential)" in tool["precedent_markdown"]
    assert tool["source"] == "trino"
    route = intake_and_route("claims", "claim", "401", query=_query_401)
    assert route["checkpoint_key"] == "subro_waiver_approved"
    assert route["checkpoint_precedent"] == tool["precedent_markdown"]

    def query_pursue(pack_id, op, label, entry_id=None, params=None):
        payload = _query_401(pack_id, op, label, entry_id, params)
        if "signals" in str(label):
            payload = json.loads(json.dumps(payload))
            payload["signals"]["checkpoints"] = {"subro_waiver_approved": "PURSUE"}
            payload["signals"]["subro_decision_has_notes"] = False
        return payload

    pursue = intake_and_route("claims", "claim", "401", query=query_pursue)
    assert pursue["checkpoint_key"] == "subro_override_reason"
    assert "checkpoint_precedent" not in pursue


def test_auto_publish_off_hides_unapproved_live_counts(monkeypatch):
    monkeypatch.setenv("PRECEDENT_AUTO_PUBLISH_CODES", "0")

    def rows(sql: str):
        if "checkpoint_precedent" in sql:
            return []
        return [_live_row()]

    monkeypatch.setattr("entry_ops_mcp.precedent._query_rows", rows)
    result = read_checkpoint_precedent("claims", "subro_waiver_approved")
    expected = (resolve_pack("claims") / "precedents" / "subro_waiver_approved.md").read_text(
        encoding="utf-8"
    )
    assert result["source"] == "file_fallback"
    assert result["precedent_markdown"] == expected


def test_approved_overrides_summary_and_curated_prose_surfaces(monkeypatch):
    def rows(sql: str):
        if "checkpoint_precedent" in sql:
            return [
                {
                    "precedent_id": "abc",
                    "decision_value": "PURSUE",
                    "reason_code": "REPEAT_ADVERSE_CARRIER",
                    "summary_text": "Lead-approved carrier pattern",
                    "source_type": "STRUCTURED_CODE",
                    "citation_count": 3,
                    "role_bucket": "adjuster",
                    "date_start": "2026-12-17T18:00:00Z",
                    "date_end": "2026-12-27T18:10:00Z",
                    "status": "APPROVED",
                },
                {
                    "precedent_id": "prose1",
                    "decision_value": "WAIVE",
                    "reason_code": "",
                    "summary_text": "Recovery is below the pursuit line",
                    "source_type": "CURATED_PROSE",
                    "citation_count": 3,
                    "role_bucket": "adjuster",
                    "date_start": "2026-12-17T18:00:00Z",
                    "date_end": "2026-12-27T18:10:00Z",
                    "status": "APPROVED",
                },
            ]
        return [_live_row()]

    monkeypatch.setattr("entry_ops_mcp.precedent._query_rows", rows)
    result = read_checkpoint_precedent("claims", "subro_waiver_approved")
    text = result["precedent_markdown"]
    assert "Lead-approved carrier pattern" in text
    assert "Recovery is below the pursuit line" in text
    assert "Repeat adverse carrier (batch recovery potential)" not in text


def test_rejected_and_graduated_suppress_without_file_fallback(monkeypatch):
    def rows(sql: str):
        if "checkpoint_precedent" in sql:
            return [
                {
                    "precedent_id": "rej",
                    "decision_value": "PURSUE",
                    "reason_code": "REPEAT_ADVERSE_CARRIER",
                    "summary_text": "no",
                    "source_type": "STRUCTURED_CODE",
                    "citation_count": 3,
                    "role_bucket": "adjuster",
                    "date_start": "",
                    "date_end": "",
                    "status": "REJECTED",
                }
            ]
        return [_live_row()]

    monkeypatch.setattr("entry_ops_mcp.precedent._query_rows", rows)
    rejected = read_checkpoint_precedent("claims", "subro_waiver_approved")
    assert rejected["found"] is False
    assert rejected["source"] == "trino"
    assert rejected["precedent_markdown"] == ""

    clear_precedent_cache()

    def graduated(sql: str):
        if "checkpoint_precedent" in sql:
            return [
                {
                    "precedent_id": "grad",
                    "decision_value": "PURSUE",
                    "reason_code": "REPEAT_ADVERSE_CARRIER",
                    "summary_text": "now CEL",
                    "source_type": "STRUCTURED_CODE",
                    "citation_count": 5,
                    "role_bucket": "adjuster",
                    "date_start": "",
                    "date_end": "",
                    "status": "GRADUATED",
                }
            ]
        return [_live_row(count=5)]

    monkeypatch.setattr("entry_ops_mcp.precedent._query_rows", graduated)
    result = read_checkpoint_precedent("claims", "subro_waiver_approved")
    assert result["found"] is False
    assert result["source"] == "trino"


def test_empty_trino_falls_back_unless_disabled(monkeypatch):
    monkeypatch.setattr("entry_ops_mcp.precedent._query_rows", lambda _sql: [])
    fallback = read_checkpoint_precedent("claims", "subro_waiver_approved")
    expected = (resolve_pack("claims") / "precedents" / "subro_waiver_approved.md").read_text(
        encoding="utf-8"
    )
    assert fallback["source"] == "file_fallback"
    assert fallback["precedent_markdown"] == expected

    clear_precedent_cache()
    monkeypatch.setenv("PRECEDENT_FILE_FALLBACK", "0")
    empty = read_checkpoint_precedent("claims", "subro_waiver_approved")
    assert empty["found"] is False
    assert empty["source"] == "trino"


def test_trino_error_does_not_crash_intake(monkeypatch):
    def boom(_sql):
        raise RuntimeError("connection reset")

    monkeypatch.setattr("entry_ops_mcp.precedent._query_rows", boom)
    result = read_checkpoint_precedent("claims", "subro_waiver_approved")
    assert result["ok"] is False
    assert result["found"] is False
    assert result["source"] == "trino"
    route = intake_and_route("claims", "claim", "401", query=_query_401)
    assert route["checkpoint_key"] == "subro_waiver_approved"
    assert "checkpoint_precedent" not in route
    assert route["validation"]["valid"] is True


def test_ttl_cache_and_write_invalidation(monkeypatch):
    calls = {"n": 0}

    def rows(sql: str):
        calls["n"] += 1
        if "checkpoint_precedent" in sql:
            return []
        return [_live_row()]

    monkeypatch.setattr("entry_ops_mcp.precedent._query_rows", rows)
    first = read_checkpoint_precedent("claims", "subro_waiver_approved")
    second = read_checkpoint_precedent("claims", "subro_waiver_approved")
    assert first["cached"] is False
    assert second["cached"] is True
    before = calls["n"]
    written = json.loads(
        record_checkpoint_input(
            "demo-401",
            "401",
            "subro_waiver_approved",
            "PURSUE",
            "claims",
            "car_insurance_claims",
            execute_dml=lambda _sql: "OK",
        )
    )
    assert written["ok"] is True
    third = read_checkpoint_precedent("claims", "subro_waiver_approved")
    assert third["cached"] is False
    assert calls["n"] > before


def test_unconfigured_trino_falls_back_to_the_file(monkeypatch):
    monkeypatch.delenv("TRINO_HOST", raising=False)
    monkeypatch.delenv("KNOX_JWT", raising=False)
    result = read_checkpoint_precedent("claims", "subro_waiver_approved")
    expected = (resolve_pack("claims") / "precedents" / "subro_waiver_approved.md").read_text(
        encoding="utf-8"
    )
    assert result["found"] is True
    assert result["source"] == "file_fallback"
    assert result["precedent_markdown"] == expected
