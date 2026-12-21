"""Ontology-driven numeric/boolean CEL typing, without editing cel_rules.py."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from entry_ops_core.entry import route_entry
from entry_ops_core.graph.case_json import build_claim_case, build_fnol_case, build_pack_case
from entry_ops_core.graph.cel_rules import eval_cel, flatten_case
from entry_ops_core.graph.route_claim import route_claim
from entry_ops_core.ontology_sync import load_cel_field_types
from entry_ops_core.pack import load_pack
from test_route_claim import _insured_operator, _spine_401
from test_zero_touch_pack import _assert_legacy_key_freeze

ROOT = Path(__file__).resolve().parents[3]
PACKS = ROOT / "packs"
STUBS = ROOT / "mcp_tools" / "entry-ops-mcp" / "src" / "entry_ops_mcp" / "stub_fixtures"
AUTH_SRC = ROOT / "mcp_tools" / "pack-authoring-mcp" / "src"
_ROUTE_KEYS = ("next_step", "coworker", "write", "checks")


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


def _route_pair(case, claim_id, playbook, field_types):
    legacy = route_claim(case, claim_id, playbook_path=playbook)
    typed = route_claim(case, claim_id, playbook_path=playbook, field_types=field_types)
    for key in _ROUTE_KEYS:
        assert typed.get(key) == legacy.get(key)
    for key in ("blocking_route", "active_lanes"):
        if key in typed or key in legacy:
            assert typed.get(key) == legacy.get(key)


def test_legacy_defaults_preserved_without_field_types():
    flat = flatten_case({"case_exists": True})
    assert flat["has_participant_self_certified"] is False
    assert flat["requested_amount"] == 0.0
    assert flatten_case({"requested_amount": True})["requested_amount"] == 0.0


def test_new_pack_ontology_types_coerce_without_cel_rules_edits(tmp_path):
    pack_root = _widget_pack(tmp_path, ontology_text=_WIDGET_ONTOLOGY)
    pack = load_pack(pack_root)
    field_types = load_cel_field_types(pack_root, pack)
    assert field_types["widget_risk_score"] == "numeric"
    assert field_types["widget_flag"] == "boolean"
    case = {"widget_risk_score": "125.50", "widget_flag": "true"}
    assert eval_cel("widget_risk_score > 100.0", case, field_types) is True
    assert eval_cel("widget_flag == true", case, field_types) is True
    assert eval_cel("widget_flag == false", {"widget_flag": "false"}, field_types) is True


def test_additive_ontology_keys_leave_absent_and_malformed_untouched():
    field_types = {"widget_risk_score": "numeric", "widget_flag": "boolean"}
    missing = flatten_case({}, field_types)
    assert "widget_risk_score" not in missing
    assert "widget_flag" not in missing
    none_flat = flatten_case({"widget_risk_score": None, "widget_flag": None}, field_types)
    assert none_flat["widget_risk_score"] is None
    assert none_flat["widget_flag"] is None
    empty_flat = flatten_case({"widget_risk_score": "", "widget_flag": ""}, field_types)
    assert empty_flat["widget_risk_score"] == ""
    assert empty_flat["widget_flag"] == ""
    bool_num = flatten_case({"widget_risk_score": True}, field_types)
    assert bool_num["widget_risk_score"] is True
    assert flatten_case({"widget_risk_score": False}, field_types)["widget_risk_score"] is False
    assert flatten_case({"widget_risk_score": "N/A"}, field_types)["widget_risk_score"] == "N/A"
    assert flatten_case({"widget_flag": "maybe"}, field_types)["widget_flag"] == "maybe"


def test_tolerant_reader_accepts_missing_invalid_and_legacy_shapes(tmp_path):
    pack_root = _widget_pack(tmp_path, ontology_text=None)
    pack = load_pack(pack_root)
    assert load_cel_field_types(pack_root, pack) == {}

    (pack_root / "ontology" / "widgets.json").write_text("{not json", encoding="utf-8")
    assert load_cel_field_types(pack_root, pack) == {}

    (pack_root / "ontology" / "widgets.json").write_text("[]", encoding="utf-8")
    assert load_cel_field_types(pack_root, pack) == {}

    (pack_root / "ontology" / "widgets.json").write_text(
        json.dumps({"id": "demo_widget"}), encoding="utf-8"
    )
    assert load_cel_field_types(pack_root, pack) == {}

    (pack_root / "ontology" / "widgets.json").write_text(_WIDGET_ONTOLOGY, encoding="utf-8")
    types = load_cel_field_types(pack_root, pack)
    assert types["legacy_number"] == "numeric"
    assert "legacy_list" not in types
    assert "legacy_objects" not in types

    (pack_root / "ontology" / "widgets.json").write_text(
        json.dumps({"fields": {"mystery": {"type": "widget"}, "plain": "nope"}}),
        encoding="utf-8",
    )
    assert load_cel_field_types(pack_root, pack) == {}


def test_existing_pack_route_equality_on_locked_case_sources():
    for pack_id in ("underwriting", "retirement_distributions", "retirement_rollovers"):
        pack_root = PACKS / pack_id
        pack = load_pack(pack_root)
        field_types = load_cel_field_types(pack_root, pack)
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
            )
            _route_pair(case, spine_path.stem, pack.playbook_path, field_types)
            pairs += 1
        assert pairs > 0, pack_id

    claims_root = PACKS / "claims"
    claims_pack = load_pack(claims_root)
    claims_types = load_cel_field_types(claims_root, claims_pack)
    for claim_id in ("401", "402"):
        case = build_claim_case(
            claim_id,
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
        )
        _route_pair(case, claim_id, claims_pack.playbook_path, claims_types)

    fnol_root = PACKS / "fnol"
    fnol_pack = load_pack(fnol_root)
    fnol_types = load_cel_field_types(fnol_root, fnol_pack)
    listed = build_fnol_case(
        88,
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
    )
    omitted = build_fnol_case(
        88,
        spine={"fnol_id": 88, "policy_id": 1088, "insurable_object_id": 288},
        signals={
            "has_injury": False,
            "has_third_party_vehicle": False,
            "has_unlisted_insured_operator": False,
            "triage_status_code": "OPEN",
        },
    )
    assert omitted.get("vehicle_listed_on_policy") is None
    _route_pair(listed, 88, fnol_pack.playbook_path, fnol_types)
    _route_pair(omitted, 88, fnol_pack.playbook_path, fnol_types)
    omitted_flat = flatten_case(omitted, fnol_types)
    assert omitted_flat.get("vehicle_listed_on_policy") is None

    voice_root = PACKS / "fnol_voice"
    voice_pack = load_pack(voice_root)
    voice_types = load_cel_field_types(voice_root, voice_pack)
    voice_case = build_fnol_case(
        89,
        spine=json.loads(
            (STUBS / "fnol_voice" / "get_fnol_voice_spine" / "89.json").read_text(encoding="utf-8")
        ),
        signals=json.loads(
            (STUBS / "fnol_voice" / "get_fnol_voice_routing_signals" / "89.json").read_text(
                encoding="utf-8"
            )
        ),
    )
    _route_pair(voice_case, 89, voice_pack.playbook_path, voice_types)

    spine = _spine_401()
    spine["subrogation_indicator"] = False
    built = build_claim_case(
        404,
        spine=spine,
        signals={
            "insured_operators": [_insured_operator(impairment_suspected_indicator=True)],
            "has_police_report": True,
            "has_fault_determination": True,
        },
    )
    stale = dict(built)
    stale.pop("insured_operators", None)
    _route_pair(stale, 404, claims_pack.playbook_path, claims_types)

    intake_built = build_claim_case(
        401,
        spine=spine,
        signals={
            "has_police_report": False,
            "has_incident_report_number": True,
            "incident_report_number": "SPD-25-11887",
        },
    )
    intake_stale = dict(intake_built)
    intake_stale["has_incident_report_number"] = False
    intake_stale["incident_report_number"] = None
    _route_pair(intake_stale, 401, claims_pack.playbook_path, claims_types)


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


@pytest.mark.parametrize(
    "attr,extra",
    [
        ("_NUM_KEYS", "widget_risk_score"),
        ("_BOOL_KEYS", "widget_flag"),
        ("_STR_KEYS", "widget_label"),
        ("_LIST_KEYS", "widget_items"),
    ],
)
def test_freeze_tripwire_rejects_new_legacy_keys(monkeypatch, attr, extra):
    current = tuple(getattr(__import__("entry_ops_core.graph.cel_rules", fromlist=["x"]), attr))
    monkeypatch.setattr(
        "entry_ops_core.graph.cel_rules." + attr,
        current + (extra,),
    )
    with pytest.raises(AssertionError):
        _assert_legacy_key_freeze()
