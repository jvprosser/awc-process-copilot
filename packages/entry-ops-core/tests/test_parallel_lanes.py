"""Opt-in parallel_lanes. first_match stays free of a routing_mode key."""

from __future__ import annotations

import copy
from pathlib import Path

import pytest
import yaml

from entry_ops_core.graph.route_claim import route_claim

ROOT = Path(__file__).resolve().parents[3]


def _write(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "playbook.yaml"
    path.write_text(text, encoding="utf-8")
    return path


def _base(**extra: object) -> str:
    body = {
        "version": "1",
        "priorities": ["A", "B", "C"],
        "probes": {
            "A": {
                "form": "ASK",
                "title": "A",
                "when_true": "a on",
                "when_false": "a off",
                "cel": "flag_a == true",
            },
            "B": {
                "form": "ASK",
                "title": "B",
                "when_true": "b on",
                "when_false": "b off",
                "cel": "flag_b == true",
            },
            "C": {
                "form": "ASK",
                "title": "C",
                "when_true": "c on",
                "when_false": "c off",
                "cel": "flag_c == true",
            },
        },
        "actions": {
            "A": [
                {
                    "when": "ASK_TRUE",
                    "step": "DO_A",
                    "agent": "RiskEngineeringSpecialist",
                    "coworker": "Risk Engineering Specialist",
                    "lane": "ENRICHMENT",
                    "write": "write_data_enrichment_request",
                }
            ],
            "B": [
                {
                    "when": "ASK_TRUE",
                    "step": "DO_B",
                    "agent": "SeniorUnderwriter",
                    "coworker": "Senior Underwriter",
                    "lane": "REFERRAL",
                    "write": "write_referral_queue",
                }
            ],
            "C": [
                {
                    "when": "ASK_TRUE",
                    "step": "STOP",
                    "agent": "DataQualityAgent",
                    "lane": "DATA_QUALITY",
                    "write": "write_audit_event",
                }
            ],
        },
        "default_action": {
            "title": "No earlier check assigned work",
            "step": "HOLD_FOR_MANUAL_TRIAGE",
            "agent": "UnderwritingReviewAgent",
            "coworker": "Underwriting Review Agent",
            "lane": "REVIEW",
            "write": "write_audit_event",
        },
    }
    body.update(extra)
    return yaml.safe_dump(body, sort_keys=False)


def test_first_match_omits_routing_mode_and_matches_explicit(tmp_path):
    text = _base()
    omitted = route_claim({"flag_a": True, "flag_b": False, "flag_c": False}, "1", playbook_path=_write(tmp_path, text))
    explicit = route_claim(
        {"flag_a": True, "flag_b": False, "flag_c": False},
        "1",
        playbook_path=_write(tmp_path, "routing_mode: first_match\n" + text),
    )
    assert "routing_mode" not in omitted
    assert "routing_mode" not in explicit
    assert omitted == explicit
    for name in ("claims", "fnol", "retirement_distributions", "retirement_rollovers"):
        playbook = yaml.safe_load(
            (ROOT / "packs" / name / "playbook" / "playbook.yaml").read_text(encoding="utf-8")
        )
        assert "routing_mode" not in playbook


def test_parallel_rejects_bad_playbooks(tmp_path):
    unknown = _base(routing_mode="sideways", lanes={"one": ["A"]})
    with pytest.raises(ValueError, match="routing_mode"):
        route_claim({"flag_a": False, "flag_b": False, "flag_c": False}, "1", playbook_path=_write(tmp_path, unknown))

    missing = _base(routing_mode="parallel_lanes")
    with pytest.raises(ValueError, match="requires lanes"):
        route_claim({"flag_a": False, "flag_b": False, "flag_c": False}, "1", playbook_path=_write(tmp_path, missing))

    ghost = _base(routing_mode="parallel_lanes", lanes={"one": ["NO_SUCH"]})
    with pytest.raises(ValueError, match="not in probes"):
        route_claim({"flag_a": False, "flag_b": False, "flag_c": False}, "1", playbook_path=_write(tmp_path, ghost))

    overlap = _base(
        routing_mode="parallel_lanes",
        exception_probes=["A"],
        blocking_priorities=["A"],
        lanes={"one": ["B"]},
        priorities=["A", "B"],
    )
    with pytest.raises(ValueError, match="more than one"):
        route_claim({"flag_a": False, "flag_b": False, "flag_c": False}, "1", playbook_path=_write(tmp_path, overlap))

    gap = _base(
        routing_mode="parallel_lanes",
        lanes={"one": ["A"]},
        priorities=["A", "B"],
    )
    with pytest.raises(ValueError, match="missing from the parallel_lanes partition"):
        route_claim({"flag_a": False, "flag_b": False, "flag_c": False}, "1", playbook_path=_write(tmp_path, gap))


def test_parallel_rejects_conflicting_checkpoint_values(tmp_path):
    text = _base(
        routing_mode="parallel_lanes",
        lanes={"one": ["A"], "two": ["B"]},
        priorities=["A", "B"],
    )
    loaded = yaml.safe_load(text)
    loaded["actions"]["A"][0]["checkpoint_key"] = "gate"
    loaded["actions"]["A"][0]["allowed_values"] = ["YES"]
    loaded["actions"]["B"][0]["checkpoint_key"] = "gate"
    loaded["actions"]["B"][0]["allowed_values"] = ["NO"]
    path = _write(tmp_path, yaml.safe_dump(loaded, sort_keys=False))
    with pytest.raises(ValueError, match="conflicting allowed_values"):
        route_claim({"flag_a": False, "flag_b": False, "flag_c": False}, "1", playbook_path=path)


def test_two_lanes_copy_the_first_onto_the_top_level(tmp_path):
    text = _base(
        routing_mode="parallel_lanes",
        blocking_priorities=["C"],
        lanes={"risk_engineering": ["A"], "senior_uw": ["B"]},
    )
    decision = route_claim(
        {"flag_a": True, "flag_b": True, "flag_c": False},
        "9",
        playbook_path=_write(tmp_path, text),
    )
    assert decision["routing_mode"] == "parallel_lanes"
    assert decision["blocking_route"] is None
    assert [lane["lane"] for lane in decision["active_lanes"]] == ["risk_engineering", "senior_uw"]
    assert [lane["probe_id"] for lane in decision["active_lanes"]] == ["A", "B"]
    assert [lane["matched_cel"] for lane in decision["active_lanes"]] == [
        "flag_a == true",
        "flag_b == true",
    ]
    assert decision["next_step"] == "DO_A"
    assert decision["coworker"] == "Risk Engineering Specialist"
    assert decision["write"] == "write_data_enrichment_request"
    assert decision["checks"][-1]["probe_id"] == "A"
    assert "routing_mode" not in decision["active_lanes"][0]


def test_held_checkpoint_lane_stays_beside_a_delegatable_lane(tmp_path):
    loaded = yaml.safe_load(
        _base(
            routing_mode="parallel_lanes",
            lanes={"risk_engineering": ["A"], "held": ["B"]},
            priorities=["A", "B"],
        )
    )
    loaded["actions"]["B"] = [
        {
            "when": "ASK_TRUE",
            "step": "ASK_USER",
            "agent": "DataQualityAgent",
            "lane": "DATA_QUALITY",
            "checkpoint_key": "lane_gate",
            "checkpoint_prompt": "Choose",
            "allowed_values": ["YES", "NO"],
        }
    ]
    decision = route_claim(
        {"flag_a": True, "flag_b": True, "flag_c": False},
        "9",
        playbook_path=_write(tmp_path, yaml.safe_dump(loaded, sort_keys=False)),
    )
    assert decision["blocking_route"] is None
    assert decision["active_lanes"][0]["coworker"] == "Risk Engineering Specialist"
    held = decision["active_lanes"][1]
    assert held["lane"] == "held"
    assert held["coworker"] is None
    assert held["checkpoint_key"] == "lane_gate"
    assert held["checkpoint_prompt"] == "Choose"
    assert held["allowed_values"] == ["YES", "NO"]


def test_blocking_short_circuit_skips_lanes(tmp_path):
    text = _base(
        routing_mode="parallel_lanes",
        blocking_priorities=["C"],
        lanes={"risk_engineering": ["A"]},
        priorities=["C", "A"],
    )
    decision = route_claim(
        {"flag_a": True, "flag_b": False, "flag_c": True},
        "9",
        playbook_path=_write(tmp_path, text),
    )
    assert decision["next_step"] == "STOP"
    assert decision["active_lanes"] == []
    assert decision["blocking_route"]["next_step"] == "STOP"
    assert "routing_mode" not in decision["blocking_route"]
    assert decision["checks"][-1]["probe_id"] == "C"


def test_fallback_uses_default_action(tmp_path):
    text = _base(
        routing_mode="parallel_lanes",
        lanes={"risk_engineering": ["A"]},
        priorities=["A"],
    )
    decision = route_claim(
        {"flag_a": False, "flag_b": False, "flag_c": False},
        "9",
        playbook_path=_write(tmp_path, text),
    )
    assert decision["next_step"] == "HOLD_FOR_MANUAL_TRIAGE"
    assert decision["coworker"] == "Underwriting Review Agent"
    assert decision["blocking_route"] is None
    assert decision["active_lanes"] == []


def test_exception_blocks_before_a_lane_and_keeps_disposition(tmp_path):
    loaded = yaml.safe_load(
        _base(
            routing_mode="parallel_lanes",
            exception_probes=["C"],
            exception_review={
                "step": "RESOLVE_DOCUMENT_EXCEPTIONS",
                "agent": "UnderwritingReviewAgent",
                "coworker": "Underwriting Review Agent",
                "lane": "REVIEW",
                "write": "write_audit_event",
                "terminal": True,
            },
            lanes={"risk_engineering": ["A"]},
            priorities=["C", "A"],
        )
    )
    loaded["probes"]["C"]["cel"] = "flag_c == true"
    decision = route_claim(
        {"flag_a": True, "flag_b": False, "flag_c": True},
        "9",
        playbook_path=_write(tmp_path, yaml.safe_dump(loaded, sort_keys=False)),
    )
    assert decision["routing_mode"] == "parallel_lanes"
    assert decision["next_step"] == "RESOLVE_DOCUMENT_EXCEPTIONS"
    assert decision["coworker"] == "Underwriting Review Agent"
    assert decision["active_lanes"] == []
    assert decision["blocking_route"]["next_step"] == "RESOLVE_DOCUMENT_EXCEPTIONS"
    assert decision["blocking_route"]["exceptions"][0]["probe_id"] == "C"
    assert decision["disposition"]["next_step"] == "DO_A"
    stored = copy.deepcopy(decision["blocking_route"])
    assert "blocking_route" not in stored
