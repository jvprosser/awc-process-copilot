"""Ontology-driven numeric/boolean CEL typing, without editing cel_rules.py."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from entry_ops_core.entry import route_entry
from entry_ops_core.graph.case_json import build_pack_case
from entry_ops_core.graph.cel_rules import eval_cel, flatten_case
from entry_ops_core.graph.route_claim import route_claim
from entry_ops_core.ontology_sync import load_cel_field_specs
from entry_ops_core.pack import load_pack
from test_route_claim import _insured_operator, _spine_401

ROOT = Path(__file__).resolve().parents[3]
PACKS = ROOT / "packs"
STUBS = ROOT / "mcp_tools" / "entry-ops-mcp" / "src" / "entry_ops_mcp" / "stub_fixtures"
AUTH_SRC = ROOT / "mcp_tools" / "pack-authoring-mcp" / "src"


def _widget_pack(root: Path, *, ontology_text: str | None = None) -> Path:
    pack = root / "packs" / "demo_widget"
    (pack / "ontology").mkdir(parents=True)
    (pack / "playbook").mkdir()
    (pack / "pack.yaml").write_text(
        "id: demo_widget\n"
        "entry_type: widget\n"
        "ontology: ontology/widgets.json\n"
        "playbook: playbook/playbook.yaml\n"
        "graph:\n"
        "  builder: generic\n"
        "  case_class: Widget\n"
        "intake:\n"
        "  spine_label: get_widget_spine\n"
        "  signals_label: get_widget_routing_signals\n",
        encoding="utf-8",
    )
    if ontology_text is not None:
        (pack / "ontology" / "widgets.json").write_text(ontology_text, encoding="utf-8")
    (pack / "playbook" / "playbook.yaml").write_text(
        "version: 1\n"
        "priorities: [W1, W2]\n"
        "probes:\n"
        "  W1:\n"
        "    form: ASK\n"
        "    cel: widget_risk_score > 100.0\n"
        "  W2:\n"
        "    form: ASK\n"
        "    cel: widget_flag == true\n"
        "actions:\n"
        "  W1:\n"
        "    - when: ASK_TRUE\n"
        "      step: ReviewRisk\n"
        "      coworker: Widget Reviewer\n"
        "      write: write_audit_event\n"
        "  W2:\n"
        "    - when: ASK_TRUE\n"
        "      step: ReviewFlag\n"
        "      coworker: Widget Reviewer\n"
        "      write: write_audit_event\n"
        "default_action:\n"
        "  step: Hold\n"
        "  lane: REVIEW\n",
        encoding="utf-8",
    )
    return pack


_WIDGET_ONTOLOGY = json.dumps(
    {
        "id": "demo_widget",
        "fields": {
            "widget_risk_score": {"type": "currency"},
            "widget_flag": {"type": "boolean"},
            "legacy_number": {"type": "number"},
            "legacy_list": {"type": "string[]"},
            "legacy_objects": {"type": "object[]"},
        },
    }
)

_ADDITIVE_SPECS = {
    "widget_risk_score": {
        "kind": "numeric",
        "has_default": False,
        "default": None,
        "nullable": False,
    },
    "widget_flag": {
        "kind": "boolean",
        "has_default": False,
        "default": None,
        "nullable": False,
    },
}


def test_legacy_defaults_preserved_without_field_types():
    flat = flatten_case({"case_exists": True})
    assert "has_participant_self_certified" not in flat
    assert "requested_amount" not in flat
    assert flatten_case({"requested_amount": True})["requested_amount"] is True


def test_new_pack_ontology_types_coerce_without_cel_rules_edits(tmp_path):
    pack_root = _widget_pack(tmp_path, ontology_text=_WIDGET_ONTOLOGY)
    pack = load_pack(pack_root)
    field_specs = load_cel_field_specs(pack_root, pack)
    assert field_specs["widget_risk_score"]["kind"] == "numeric"
    assert field_specs["widget_flag"]["kind"] == "boolean"
    case = {"widget_risk_score": "125.50", "widget_flag": "true"}
    assert eval_cel("widget_risk_score > 100.0", case, field_specs=field_specs) is True
    assert eval_cel("widget_flag == true", case, field_specs=field_specs) is True
    assert eval_cel("widget_flag == false", {"widget_flag": "false"}, field_specs=field_specs) is True


def test_additive_ontology_keys_leave_absent_and_malformed_untouched():
    missing = flatten_case({}, _ADDITIVE_SPECS)
    assert "widget_risk_score" not in missing
    assert "widget_flag" not in missing
    none_flat = flatten_case({"widget_risk_score": None, "widget_flag": None}, _ADDITIVE_SPECS)
    assert none_flat["widget_risk_score"] is None
    assert none_flat["widget_flag"] is None
    empty_flat = flatten_case({"widget_risk_score": "", "widget_flag": ""}, _ADDITIVE_SPECS)
    assert empty_flat["widget_risk_score"] == ""
    assert empty_flat["widget_flag"] == ""
    bool_num = flatten_case({"widget_risk_score": True}, _ADDITIVE_SPECS)
    assert bool_num["widget_risk_score"] is True
    assert flatten_case({"widget_risk_score": False}, _ADDITIVE_SPECS)["widget_risk_score"] is False
    assert flatten_case({"widget_risk_score": "N/A"}, _ADDITIVE_SPECS)["widget_risk_score"] == "N/A"
    assert flatten_case({"widget_flag": "maybe"}, _ADDITIVE_SPECS)["widget_flag"] == "maybe"


def test_tolerant_reader_accepts_missing_invalid_and_legacy_shapes(tmp_path):
    pack_root = _widget_pack(tmp_path, ontology_text=None)
    pack = load_pack(pack_root)
    assert load_cel_field_specs(pack_root, pack) == {}

    (pack_root / "ontology" / "widgets.json").write_text("{not json", encoding="utf-8")
    assert load_cel_field_specs(pack_root, pack) == {}

    (pack_root / "ontology" / "widgets.json").write_text("[]", encoding="utf-8")
    assert load_cel_field_specs(pack_root, pack) == {}

    (pack_root / "ontology" / "widgets.json").write_text(
        json.dumps({"id": "demo_widget"}), encoding="utf-8"
    )
    assert load_cel_field_specs(pack_root, pack) == {}

    (pack_root / "ontology" / "widgets.json").write_text(_WIDGET_ONTOLOGY, encoding="utf-8")
    specs = load_cel_field_specs(pack_root, pack)
    assert specs["legacy_number"]["kind"] == "numeric"
    assert specs["legacy_list"]["kind"] == "list"
    assert specs["legacy_objects"]["kind"] == "list"

    (pack_root / "ontology" / "widgets.json").write_text(
        json.dumps({"fields": {"mystery": {"type": "widget"}, "plain": "nope"}}),
        encoding="utf-8",
    )
    assert load_cel_field_specs(pack_root, pack) == {}


def test_existing_pack_route_equality_on_locked_case_sources():
    for pack_id in ("underwriting", "retirement_distributions", "retirement_rollovers"):
        pack_root = PACKS / pack_id
        pack = load_pack(pack_root)
        field_specs = load_cel_field_specs(pack_root, pack)
        spine_label = str(pack.intake["spine_label"])
        signals_label = str(pack.intake["signals_label"])
        spine_dir = pack_root / "fixtures" / spine_label
        signal_dir = pack_root / "fixtures" / signals_label
        pairs = 0
        for spine_path in sorted(spine_dir.glob("*.json")):
            signal_path = signal_dir / spine_path.name
            if not signal_path.is_file():
                continue
            case = build_pack_case(
                spine_path.stem,
                pack=pack,
                spine=json.loads(spine_path.read_text(encoding="utf-8")),
                signals=json.loads(signal_path.read_text(encoding="utf-8")),
                field_specs=field_specs,
            )
            decision = route_claim(
                case,
                spine_path.stem,
                playbook_path=pack.playbook_path,
                field_specs=field_specs,
            )
            assert decision["next_step"]
            pairs += 1
        assert pairs > 0, pack_id

    claims_root = PACKS / "claims"
    claims_pack = load_pack(claims_root)
    claims_specs = load_cel_field_specs(claims_root, claims_pack)
    for claim_id in ("401", "402"):
        case = build_pack_case(
            claim_id,
            pack=claims_pack,
            spine=json.loads(
                (STUBS / "claims" / "get_claim_spine" / f"{claim_id}.json").read_text(
                    encoding="utf-8"
                )
            ),
            signals=json.loads(
                (STUBS / "claims" / "get_claim_routing_signals" / f"{claim_id}.json").read_text(
                    encoding="utf-8"
                )
            ),
            field_specs=claims_specs,
        )
        decision = route_claim(
            case, claim_id, playbook_path=claims_pack.playbook_path, field_specs=claims_specs
        )
        assert decision["next_step"]

    fnol_root = PACKS / "fnol"
    fnol_pack = load_pack(fnol_root)
    fnol_specs = load_cel_field_specs(fnol_root, fnol_pack)
    listed = build_pack_case(
        88,
        pack=fnol_pack,
        spine={
            "fnol_id": 88,
            "policy_id": 1088,
            "insurable_object_id": 288,
            "vehicle_listed_on_policy": True,
            "policy_status_code": "ACTIVE",
        },
        signals={
            "has_injury": False,
            "has_third_party_vehicle": False,
            "has_unlisted_insured_operator": False,
            "peril_covered": True,
            "estimated_loss_amount": 450,
            "deductible_amount": 1000,
            "triage_status_code": "OPEN",
            "intake_purpose_code": "RECORD_ONLY_NOTIFICATION",
        },
        field_specs=fnol_specs,
    )
    omitted = build_pack_case(
        88,
        pack=fnol_pack,
        spine={"fnol_id": 88, "policy_id": 1088, "insurable_object_id": 288},
        signals={
            "has_injury": False,
            "has_third_party_vehicle": False,
            "has_unlisted_insured_operator": False,
            "triage_status_code": "OPEN",
        },
        field_specs=fnol_specs,
    )
    assert omitted.get("vehicle_listed_on_policy") is None
    route_claim(listed, 88, playbook_path=fnol_pack.playbook_path, field_specs=fnol_specs)
    route_claim(omitted, 88, playbook_path=fnol_pack.playbook_path, field_specs=fnol_specs)
    omitted_flat = flatten_case(omitted, fnol_specs)
    assert omitted_flat.get("vehicle_listed_on_policy") is None

    voice_root = PACKS / "fnol_voice"
    voice_pack = load_pack(voice_root)
    voice_specs = load_cel_field_specs(voice_root, voice_pack)
    voice_case = build_pack_case(
        89,
        pack=voice_pack,
        spine=json.loads(
            (STUBS / "fnol_voice" / "get_fnol_voice_spine" / "89.json").read_text(encoding="utf-8")
        ),
        signals=json.loads(
            (STUBS / "fnol_voice" / "get_fnol_voice_routing_signals" / "89.json").read_text(
                encoding="utf-8"
            )
        ),
        field_specs=voice_specs,
    )
    route_claim(voice_case, 89, playbook_path=voice_pack.playbook_path, field_specs=voice_specs)
    flat_voice = flatten_case(voice_case, voice_specs)
    assert flat_voice["estimated_loss_amount"] == 0.0
    assert voice_case["converted_claim_id"] == ""

    spine = _spine_401()
    spine["subrogation_indicator"] = False
    built = build_pack_case(
        404,
        pack=claims_pack,
        spine=spine,
        signals={
            "insured_operators": [_insured_operator(impairment_suspected_indicator=True)],
            "has_police_report": True,
            "has_fault_determination": True,
        },
        field_specs=claims_specs,
    )
    stale = dict(built)
    stale.pop("insured_operators", None)
    route_claim(stale, 404, playbook_path=claims_pack.playbook_path, field_specs=claims_specs)

    intake_built = build_pack_case(
        401,
        pack=claims_pack,
        spine=spine,
        signals={
            "has_police_report": False,
            "has_incident_report_number": True,
            "incident_report_number": "SPD-25-11887",
        },
        field_specs=claims_specs,
    )
    intake_stale = dict(intake_built)
    intake_stale["has_incident_report_number"] = False
    intake_stale["incident_report_number"] = None
    route_claim(
        intake_stale, 401, playbook_path=claims_pack.playbook_path, field_specs=claims_specs
    )


def test_route_entry_and_simulate_use_staged_ontology_types(tmp_path, monkeypatch):
    pack_root = _widget_pack(tmp_path, ontology_text=_WIDGET_ONTOLOGY)
    monkeypatch.setenv("ENTRY_PACKS_ROOT", str(tmp_path / "packs"))
    monkeypatch.setenv("ENTRY_SESSION_DIR", str(tmp_path / "session"))
    case = {
        "case_exists": True,
        "widget_risk_score": "125.50",
        "widget_flag": "false",
    }
    typed = route_entry("demo_widget", "1", case)
    assert typed["next_step"] == "ReviewRisk"
    with pytest.raises(Exception):
        route_claim(case, "1", playbook_path=pack_root / "playbook" / "playbook.yaml")

    if str(AUTH_SRC) not in sys.path:
        sys.path.insert(0, str(AUTH_SRC))
    from pack_authoring_mcp.simulate import simulate_pack_diff

    baseline = tmp_path / "baseline" / "demo_widget"
    draft = tmp_path / "draft" / "demo_widget"
    for dest in (baseline, draft):
        dest.mkdir(parents=True)
        for rel in ("pack.yaml", "ontology/widgets.json", "playbook/playbook.yaml"):
            target = dest / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text((pack_root / rel).read_text(encoding="utf-8"), encoding="utf-8")
    simulated = simulate_pack_diff(
        baseline,
        draft,
        inline_cases=[
            {
                "entry_id": "1",
                "spine": {"widget_risk_score": "125.50", "widget_flag": "false"},
                "signals": {},
            }
        ],
        source="inline_cases",
    )
    assert simulated["total_cases"] == 1
    assert simulated["case_diffs"][0]["draft_route"]["next_step"] == "ReviewRisk"
