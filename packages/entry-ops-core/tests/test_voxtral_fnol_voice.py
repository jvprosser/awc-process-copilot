"""Opt-in voxtral lines and the voice FNOL playbook."""

from __future__ import annotations

from pathlib import Path

import pytest

from entry_ops_core.checkpoints import get_allowed_checkpoints
from entry_ops_core.graph.case_json import build_pack_case
from entry_ops_core.graph.cel_rules import flatten_case
from entry_ops_core.graph.route_claim import route_claim as _route_claim
from entry_ops_core.ontology_sync import load_cel_field_specs
from entry_ops_core.pack import load_pack
from entry_ops_core.graph.route_claim import (
    MAGPIE_PCM_SAMPLE_RATES,
    collect_open_playbook_checkpoints,
    render_voice_directive,
    render_voxtral_directive,
)

ROOT = Path(__file__).resolve().parents[3]
PLAYBOOK = ROOT / "packs" / "fnol_voice" / "playbook" / "playbook.yaml"
GRAPH = ROOT / "packages" / "entry-ops-core" / "src" / "entry_ops_core" / "graph"
FNOL_ROOT = ROOT / "packs" / "fnol"
VOICE_ROOT = ROOT / "packs" / "fnol_voice"
FNOL_PACK = load_pack(FNOL_ROOT)
VOICE_PACK = load_pack(VOICE_ROOT)
FNOL_SPECS = load_cel_field_specs(FNOL_ROOT, FNOL_PACK)
VOICE_SPECS = load_cel_field_specs(VOICE_ROOT, VOICE_PACK)


def build_voice_or_fnol_case(case_id, *, spine=None, signals=None, pack=None, field_specs=None):
    chosen = pack or VOICE_PACK
    specs = field_specs if field_specs is not None else (
        FNOL_SPECS if chosen is FNOL_PACK else VOICE_SPECS
    )
    return build_pack_case(
        case_id, pack=chosen, spine=spine, signals=signals, field_specs=specs
    )


def route_claim(case, claim_id, *, playbook_path=None, field_specs=None):
    specs = field_specs
    if specs is None and playbook_path == PLAYBOOK:
        specs = VOICE_SPECS
    elif specs is None and playbook_path == FNOL_ROOT / "playbook" / "playbook.yaml":
        specs = FNOL_SPECS
    return _route_claim(case, claim_id, playbook_path=playbook_path, field_specs=specs)


def test_graph_modules_do_not_import_the_mcp_package():
    for name in ("case_json.py", "route_claim.py"):
        text = (GRAPH / name).read_text(encoding="utf-8")
        assert "entry_ops_mcp" not in text
        assert "import trino" not in text
        assert "websockets" not in text


def test_existing_fnol_case_does_not_gain_voice_keys():
    case = build_voice_or_fnol_case(
        88,
        spine={"fnol_id": 88, "policy_id": 1, "loss_cause_code": "COLLISION"},
        signals={"has_injury": False},
        pack=FNOL_PACK,
        field_specs=FNOL_SPECS,
    )
    assert "vehicle_label" not in case
    assert "fnol_intake_complete" not in case
    assert "loss_cause_code" not in case


def test_voice_fields_unwrap_and_coerce():
    case = build_voice_or_fnol_case(
        89,
        spine={"spine": {"vehicle_label": "2023 Honda CR-V", "fnol_id": 89}},
        signals={"signals": {"fnol_intake_complete": "yes", "loss_cause_code": ""}},
    )
    assert case["vehicle_label"] == "2023 Honda CR-V"
    assert case["fnol_intake_complete"] is True
    assert "loss_cause_code" not in case
    flat = flatten_case(case, VOICE_SPECS)
    assert flat["loss_cause_code"] == ""


def test_actions_without_voxtral_omit_the_key():
    decision = route_claim(
        {"claim_id": "1", "triage_status_code": "CONVERTED"},
        1,
        playbook_path=ROOT / "packs" / "fnol" / "playbook" / "playbook.yaml",
    )
    assert "voxtral" not in decision
    assert "voice" not in decision


def test_yes_no_stay_strings():
    allowed = get_allowed_checkpoints("fnol_voice")
    assert allowed["third_party_involved"] == ["YES", "NO"]
    assert all(isinstance(item, str) for item in allowed["third_party_involved"])


def test_render_placeholders_delay_and_bias():
    action = {
        "voxtral": {
            "speaking_line": "Policy {{policy_number}} {{vehicle_label}} {{ssn}}",
            "target_streaming_delay_ms": 240,
            "context_bias": ["", "keep", None],
        }
    }
    with pytest.raises(ValueError, match="Unsupported voxtral placeholder: ssn"):
        render_voxtral_directive(action, {"policy_number": "PA-1"})
    rendered = render_voxtral_directive(
        {
            "voxtral": {
                "speaking_line": "Policy {{policy_number}} car {{vehicle_label}}",
                "target_streaming_delay_ms": 240,
                "context_bias": ["", "  ", "keep"] + [f"b{i}" for i in range(120)],
            }
        },
        {"policy_number": "PA-1"},
    )
    assert rendered["speaking_line"] == "Policy PA-1 car"
    assert rendered["target_streaming_delay_ms"] == 240
    assert rendered["context_bias"][0] == "keep"
    assert len(rendered["context_bias"]) == 100
    assert "" not in rendered["context_bias"]
    long_delay = render_voxtral_directive(
        {"voxtral": {"speaking_line": "ok", "target_streaming_delay_ms": 2400}},
        {},
    )
    assert long_delay["target_streaming_delay_ms"] == 2400
    with pytest.raises(ValueError, match="target_streaming_delay_ms"):
        render_voxtral_directive(
            {"voxtral": {"speaking_line": "ok", "target_streaming_delay_ms": 250}},
            {},
        )


def _post_finalize(**changes: object):
    spine = {
        "fnol_id": 89,
        "fnol_number": "FNOL-2026-00089",
        "policy_number": "PA-1001",
        "policy_status_code": "ACTIVE",
        "effective_date": "2026-01-01",
        "expiration_date": "2026-12-31",
        "triage_status_code": "OPEN",
        "policy_id": 1001,
        "insurable_object_id": 201,
        "vehicle_listed_on_policy": True,
        "peril_covered": True,
        "deductible_amount": 1000.0,
        "estimated_loss_amount": 350.0,
        "loss_date": "2026-12-14",
        "vehicle_label": "2023 Honda CR-V",
    }
    signals = {
        "has_injury": False,
        "has_third_party_vehicle": False,
        "has_unlisted_insured_operator": False,
        "fnol_intake_complete": True,
        "loss_cause_code": "COLLISION",
        "checkpoints": {
            "caller_safe_and_injuries": "NO_INJURY",
            "reported_loss_date": "2026-12-14",
            "reported_loss_cause": "COLLISION",
            "third_party_involved": "NO",
            "estimated_damage_band": "UNDER_500",
        },
    }
    spine.update(changes.get("spine") or {})
    signals.update(changes.get("signals") or {})
    case = build_voice_or_fnol_case("89", spine=spine, signals=signals)
    return route_claim(case, "89", playbook_path=PLAYBOOK)


def test_post_finalize_routes_never_deny():
    assert _post_finalize()["next_step"] == "ConvertFnolToIncidentOnly"
    assert _post_finalize(spine={"estimated_loss_amount": 800.0})["next_step"] == "FnolAdjusterReview"
    opened = _post_finalize(spine={"estimated_loss_amount": 1800.0})
    assert opened["next_step"] == "ConvertFnolToClaim"
    assert _post_finalize(signals={"has_injury": True})["next_step"] == "ConvertFnolToClaim"
    review = _post_finalize(spine={"policy_status_code": "LAPSED"})
    assert review["next_step"] == "FnolAdjusterReview"
    uncovered = _post_finalize(spine={"vehicle_listed_on_policy": False})
    assert uncovered["next_step"] == "FnolAdjusterReview"
    for decision in (review, uncovered, opened):
        assert not str(decision["next_step"]).startswith("DenyFnol")


def test_render_voice_directive_rates_brackets_and_placeholders():
    action = {"voice": {"speaking_line": "Policy {{policy_number}}"}}
    rendered = render_voice_directive(action, {"policy_number": "PA-1"})
    assert rendered["language_code"] == "en-US"
    assert rendered["voice_name"] == "Magpie-Multilingual.EN-US.Aria.Neutral"
    assert rendered["sample_rate_hz"] == 22050
    assert rendered["speaking_line"] == "Policy PA-1"
    assert render_voice_directive({"step": "Quiet"}, {}) is None
    for rate in MAGPIE_PCM_SAMPLE_RATES:
        assert render_voice_directive({"voice": {"sample_rate_hz": rate, "speaking_line": "ok"}}, {})[
            "sample_rate_hz"
        ] == rate
    with pytest.raises(ValueError, match="sample_rate_hz"):
        render_voice_directive({"voice": {"sample_rate_hz": 24000, "speaking_line": "ok"}}, {})
    with pytest.raises(ValueError, match="sample_rate_hz"):
        render_voice_directive({"voice": {"sample_rate_hz": True, "speaking_line": "ok"}}, {})
    with pytest.raises(ValueError, match="bracket"):
        render_voice_directive({"voice": {"speaking_line": "Slow [pace=slow] please"}}, {})
    with pytest.raises(ValueError, match="1800"):
        render_voice_directive({"voice": {"speaking_line": "a" * 1801}}, {})
    with pytest.raises(ValueError, match="placeholder"):
        render_voice_directive({"voice": {"speaking_line": "Secret {{ssn}}"}}, {})


def test_collectible_checkpoints_follow_the_open_case_and_the_active_key(tmp_path):
    turn0 = _post_finalize(
        signals={
            "fnol_intake_complete": False,
            "loss_cause_code": "",
            "checkpoints": {},
        }
    )
    assert "voxtral" not in turn0
    slots = turn0["voice"]["collectible_checkpoints"]
    assert len(slots) == 5
    assert turn0["voice"]["voice_name"] == "Magpie-Multilingual.EN-US.Aria.Calm"
    dated = next(item for item in slots if item["checkpoint_key"] == "reported_loss_date")
    assert dated["checkpoint_prompt"] == "What date did the loss happen?"
    assert dated["extractor_hint"] == "Normalize spoken date to YYYY-MM-DD."
    filled = _post_finalize(
        signals={
            "fnol_intake_complete": False,
            "loss_cause_code": "",
            "checkpoints": {
                "caller_safe_and_injuries": "NO_INJURY",
                "reported_loss_date": "2026-12-14",
                "reported_loss_cause": "COLLISION",
            },
        }
    )
    assert filled["next_step"] == "CollectThirdParty"
    assert len(filled["voice"]["collectible_checkpoints"]) == 2

    playbook = {
        "version": 1,
        "priorities": ["A", "B"],
        "probes": {
            "A": {"form": "ASK", "cel": "flag == true"},
            "B": {"form": "ASK", "cel": "flag == false"},
        },
        "actions": {
            "A": [
                {
                    "when": "ASK_TRUE",
                    "step": "AskA",
                    "checkpoint_key": "alpha",
                    "checkpoint_prompt": "a",
                    "voice": {"speaking_line": "ask a"},
                }
            ],
            "B": [
                {
                    "when": "ASK_TRUE",
                    "step": "AskB",
                    "checkpoint_key": "beta",
                    "checkpoint_prompt": "b",
                    "opportunistic_extract": False,
                    "voice": {"speaking_line": "ask b"},
                }
            ],
        },
    }
    path = tmp_path / "playbook.yaml"
    path.write_text(__import__("yaml").safe_dump(playbook), encoding="utf-8")
    active = route_claim({"flag": True}, "1", playbook_path=path)
    assert [item["checkpoint_key"] for item in active["voice"]["collectible_checkpoints"]] == ["alpha"]
    held = route_claim({"flag": False, "checkpoints": {"alpha": "done"}}, "1", playbook_path=path)
    assert [item["checkpoint_key"] for item in held["voice"]["collectible_checkpoints"]] == ["beta"]
    assert collect_open_playbook_checkpoints(playbook, {"checkpoints": {}}, active_checkpoint_key="alpha")[0][
        "checkpoint_key"
    ] == "alpha"
