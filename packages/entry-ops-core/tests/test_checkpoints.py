"""Checkpoint allow-list conflicts and reason-code taxonomy."""

from pathlib import Path

import pytest

from entry_ops_core.checkpoints import (
    get_allowed_checkpoints,
    get_allowed_reason_codes,
    get_checkpoint_override_parents,
    resolve_reason_parent,
    seed_checkpoints,
)

ROOT = Path(__file__).resolve().parents[3]


def test_duplicate_checkpoint_key_with_different_values_fails():
    playbook = {
        "actions": {
            "A": [{"checkpoint_key": "same", "allowed_values": ["YES"]}],
            "B": [{"checkpoint_key": "same", "allowed_values": ["NO"]}],
        }
    }
    try:
        get_allowed_checkpoints(playbook)
    except ValueError as exc:
        assert "conflicting" in str(exc)
    else:
        raise AssertionError("expected ValueError")


def _claims_playbook() -> dict:
    return {
        "actions": {
            "R4.1a": [
                {
                    "checkpoint_key": "subro_waiver_approved",
                    "allowed_values": ["PURSUE", "WAIVE"],
                }
            ],
            "R4.1a_pursue_reason": [
                {"checkpoint_key": "subro_override_reason", "allowed_values": None}
            ],
        },
        "checkpoint_override_parents": {
            "subro_override_reason": "subro_waiver_approved"
        },
        "checkpoint_reason_codes": {
            "subro_waiver_approved": {
                "PURSUE": {"REPEAT_ADVERSE_CARRIER": "Repeat adverse carrier"},
                "WAIVE": {"UNECONOMICAL_RECOVERY": "Uneconomical recovery"},
            }
        },
    }


def test_claims_reason_taxonomy_loads_and_other_packs_are_empty():
    parents = get_checkpoint_override_parents("claims")
    codes = get_allowed_reason_codes("claims")
    assert parents == {"subro_override_reason": "subro_waiver_approved"}
    assert resolve_reason_parent("claims", "subro_override_reason") == "subro_waiver_approved"
    assert resolve_reason_parent("claims", "subro_waiver_approved") == "subro_waiver_approved"
    assert "REPEAT_ADVERSE_CARRIER" in codes["subro_waiver_approved"]["PURSUE"]
    assert "UNECONOMICAL_RECOVERY" in codes["subro_waiver_approved"]["WAIVE"]
    assert get_checkpoint_override_parents("underwriting") == {}
    assert get_allowed_reason_codes("underwriting") == {}
    assert get_allowed_reason_codes("fnol") == {}


def test_reason_taxonomy_fails_closed_on_bad_code_bucket_and_cycle():
    playbook = _claims_playbook()
    playbook["checkpoint_reason_codes"]["subro_waiver_approved"]["PURSUE"]["bad-code"] = "Nope"
    with pytest.raises(ValueError, match="invalid reason_code"):
        get_allowed_reason_codes(playbook)

    playbook = _claims_playbook()
    playbook["checkpoint_reason_codes"]["subro_waiver_approved"]["MAYBE"] = {
        "OTHER": "Other"
    }
    with pytest.raises(ValueError, match="not allowed"):
        get_allowed_reason_codes(playbook)

    playbook = _claims_playbook()
    playbook["checkpoint_override_parents"]["subro_waiver_approved"] = "subro_waiver_approved"
    with pytest.raises(ValueError, match="cannot equal child"):
        get_checkpoint_override_parents(playbook)

    playbook = _claims_playbook()
    playbook["checkpoint_override_parents"] = {
        "subro_override_reason": "subro_waiver_approved",
        "subro_waiver_approved": "subro_override_reason",
    }
    with pytest.raises(ValueError, match="cannot itself be a child"):
        get_checkpoint_override_parents(playbook)

    playbook = _claims_playbook()
    playbook["checkpoint_reason_codes"]["subro_override_reason"] = {
        "PURSUE": {"OTHER": "Other"}
    }
    with pytest.raises(ValueError, match="parent decision key"):
        get_allowed_reason_codes(playbook)


def test_reason_code_does_not_leak_into_case_json_or_route_fields():
    case = {"checkpoints": {"subro_waiver_approved": "PURSUE"}}
    seed_checkpoints(case, _claims_playbook())
    assert "reason_code" not in case["checkpoints"]
    assert case["checkpoints"]["subro_waiver_approved"] == "PURSUE"
    intake = (
        ROOT / "mcp_tools" / "entry-ops-mcp" / "src" / "entry_ops_mcp" / "intake.py"
    ).read_text(encoding="utf-8")
    start = intake.index("ROUTE_FIELDS = (")
    end = intake.index(")", start)
    fields = intake[start:end]
    assert '"reason_code"' in fields
    assert "checkpoint_reason" not in fields
    assert "override_reason_code" not in fields
