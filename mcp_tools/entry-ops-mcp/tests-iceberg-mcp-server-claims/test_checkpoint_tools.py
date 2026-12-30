"""Checkpoint write: allow-list, quoted entry id, audit receipt."""

from __future__ import annotations

import json

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "packs" / "claims" / "handlers"))
import checkpoint_tools


def test_record_checkpoint_rejects_unknown_key():
    raw = checkpoint_tools.record_checkpoint_input(
        "demo-401",
        "401",
        "not_a_gate",
        "YES",
        "claims",
        "car_insurance_claims",
        execute_dml=lambda _sql: "OK",
    )
    payload = json.loads(raw)
    assert payload["ok"] is False
    assert "unknown checkpoint_key" in payload["error"]


def test_record_checkpoint_rejects_disallowed_value():
    raw = checkpoint_tools.record_checkpoint_input(
        "demo-401",
        "401",
        "subro_waiver_approved",
        "MAYBE",
        "claims",
        "car_insurance_claims",
        execute_dml=lambda _sql: "OK",
    )
    payload = json.loads(raw)
    assert payload["ok"] is False
    assert "not allowed" in payload["error"]


def test_record_checkpoint_inserts_quoted_entry_and_audit():
    captured: list[str] = []

    def fake_dml(sql: str) -> str:
        captured.append(sql)
        return "OK"

    raw = checkpoint_tools.record_checkpoint_input(
        "demo-401",
        "401",
        "subro_waiver_approved",
        "WAIVE",
        "claims",
        "car_insurance_claims",
        response_notes="below the threshold",
        execute_dml=fake_dml,
    )
    payload = json.loads(raw)
    assert payload["ok"] is True
    assert payload["entry_id"] == "401"
    assert "'401'" in captured[0]
    assert "entry_checkpoint_response" in captured[0]
    assert '"iceberg-base"."agent_ops".entry_checkpoint_response' in captured[0]
    assert "pack_id" in captured[0]
    assert "'claims'" in captured[0]
    assert "CHECKPOINT_RECORDED" in captured[1]
    assert "entry_id = 401" not in captured[0]
