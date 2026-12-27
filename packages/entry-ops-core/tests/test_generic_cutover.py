"""Locked cutover assertions for the generic builder and declarative invariants."""

from __future__ import annotations

import json
from pathlib import Path

from entry_ops_core.graph.case_json import build_pack_case
from entry_ops_core.graph.cel_rules import flatten_case
from entry_ops_core.graph.validate_graph import validate_claim_graph
from entry_ops_core.ontology_sync import load_cel_field_specs
from entry_ops_core.pack import load_pack
from test_route_claim import _spine_401

ROOT = Path(__file__).resolve().parents[3]
PACKS = ROOT / "packs"
STUBS = ROOT / "mcp_tools" / "entry-ops-mcp" / "src" / "entry_ops_mcp" / "stub_fixtures"


def _pack(pack_id: str):
    root = PACKS / pack_id
    pack = load_pack(root)
    return pack, load_cel_field_specs(root, pack)


def test_claims_triangle_and_policy_covers_vehicle_tightening():
    pack, specs = _pack("claims")
    omitted = dict(_spine_401())
    omitted.pop("policy_covers_vehicle")
    omitted.pop("vehicle_id", None)
    case = build_pack_case(401, pack=pack, spine=omitted, signals={}, field_specs=specs)
    assert case["policy_covers_vehicle"] is True
    assert case["triangle"] is True

    denied = dict(_spine_401())
    denied["policy_covers_vehicle"] = "false"
    blocked = build_pack_case(401, pack=pack, spine=denied, signals={}, field_specs=specs)
    assert blocked["policy_covers_vehicle"] is False
    assert blocked["triangle"] is False


def test_claims_id_fallbacks_defaults_adjuster_and_checkpoints():
    pack, specs = _pack("claims")
    spine = _spine_401()
    spine["subrogation_indicator"] = False
    case = build_pack_case(
        401,
        pack=pack,
        spine=spine,
        signals={
            "has_police_report": False,
            "police_report_id": 5301,
            "injury_ids": [11],
            "payment_ids": [21],
            "recovery_ids": [31],
            "subrogation_case_id": 41,
            "litigation_case_id": 51,
            "incident_report_number": "SPD-1",
            "checkpoints": {"subro_waiver_approved": "WAIVE", "response_notes": "secret"},
        },
        field_specs=specs,
    )
    assert case["has_police_report"] is True
    assert case["has_injury"] is True
    assert case["has_loss_payment"] is True
    assert case["has_recovery"] is True
    assert case["has_subrogation_case"] is True
    assert case["has_litigation_case"] is True
    assert case["has_incident_report_number"] is True
    assert case["checkpoints"] == {"subro_waiver_approved": "WAIVE"}
    assert "response_notes" not in case["checkpoints"]

    bare = build_pack_case(401, pack=pack, spine=spine, signals={}, field_specs=specs)
    for key in (
        "has_police_report",
        "has_fault_determination",
        "has_injury",
        "has_subrogation_case",
        "has_recovery",
        "has_collect_incident_sms",
    ):
        assert bare[key] is False

    roles_case = build_pack_case(
        401,
        pack=pack,
        spine={
            **spine,
            "roles": [
                {"role_type_code": "ADJUSTER"},
                {"role_type_code": "adjuster"},
                {"role_type_code": None},
                {},
                {"role_type_code": "INSURED"},
            ],
        },
        signals={},
        field_specs=specs,
    )
    assert roles_case["has_adjuster"] is True
    insured_only = build_pack_case(
        401,
        pack=pack,
        spine={**spine, "roles": [{"role_type_code": "INSURED"}]},
        signals={},
        field_specs=specs,
    )
    assert insured_only["has_adjuster"] is False


def test_claims_stub_net_recoverable_and_aging():
    pack, specs = _pack("claims")
    case_401 = build_pack_case(
        401,
        pack=pack,
        spine=json.loads((STUBS / "claims" / "get_claim_spine" / "401.json").read_text()),
        signals=json.loads(
            (STUBS / "claims" / "get_claim_routing_signals" / "401.json").read_text()
        ),
        field_specs=specs,
    )
    assert case_401["net_recoverable_amount"] == 425.0
    case_402 = build_pack_case(
        402,
        pack=pack,
        spine=json.loads((STUBS / "claims" / "get_claim_spine" / "402.json").read_text()),
        signals=json.loads(
            (STUBS / "claims" / "get_claim_routing_signals" / "402.json").read_text()
        ),
        field_specs=specs,
    )
    flat = flatten_case(case_402, specs)
    assert flat["eval_date"]
    assert flat["filed_date"] == "2025-08-01"


def test_fnol_and_voice_cutover_fields():
    fnol_pack, fnol_specs = _pack("fnol")
    omitted = build_pack_case(
        88,
        pack=fnol_pack,
        spine={"fnol_id": 88, "policy_id": 1, "insurable_object_id": 2, "claim_id": None},
        signals={},
        field_specs=fnol_specs,
    )
    assert omitted["coverage_type_codes"] == []
    assert omitted["converted_claim_id"] == ""
    assert "loss_cause_code" not in omitted
    assert omitted["entry_id"] == "88"
    assert omitted["fnol_id"] == "88"
    for key in (
        "vehicle_listed_on_policy",
        "peril_covered",
        "has_injury",
        "has_third_party_vehicle",
        "has_unlisted_insured_operator",
    ):
        assert key not in omitted

    converted = build_pack_case(
        88,
        pack=fnol_pack,
        spine={"fnol_id": 88, "policy_id": 1, "insurable_object_id": 2, "claim_id": 80088},
        signals={},
        field_specs=fnol_specs,
    )
    assert converted["converted_claim_id"] == "80088"

    fallback = build_pack_case(
        88,
        pack=fnol_pack,
        spine={
            "fnol_id": 88,
            "policy_id": 1,
            "insurable_object_id": 2,
            "policy_covers_vehicle": True,
        },
        signals={},
        field_specs=fnol_specs,
    )
    assert fallback["vehicle_listed_on_policy"] is True

    explicit_none = build_pack_case(
        88,
        pack=fnol_pack,
        spine={
            "fnol_id": 88,
            "policy_id": 1,
            "insurable_object_id": 2,
            "vehicle_listed_on_policy": None,
            "peril_covered": None,
        },
        signals={"has_injury": None, "has_third_party_vehicle": None, "has_unlisted_insured_operator": None},
        field_specs=fnol_specs,
    )
    for key in (
        "vehicle_listed_on_policy",
        "peril_covered",
        "has_injury",
        "has_third_party_vehicle",
        "has_unlisted_insured_operator",
    ):
        assert key not in explicit_none

    voice_pack, voice_specs = _pack("fnol_voice")
    voice = build_pack_case(
        89,
        pack=voice_pack,
        spine=json.loads((STUBS / "fnol_voice" / "get_fnol_voice_spine" / "89.json").read_text()),
        signals=json.loads(
            (STUBS / "fnol_voice" / "get_fnol_voice_routing_signals" / "89.json").read_text()
        ),
        field_specs=voice_specs,
    )
    flat = flatten_case(voice, voice_specs)
    assert flat["estimated_loss_amount"] == 0.0
    assert voice["converted_claim_id"] == ""
    assert voice["entry_id"] == "89"
    assert voice["fnol_id"] == "89"
    report = validate_claim_graph(voice, 89, pack=voice_pack)
    assert report["entry_id"] == "89"
    assert report["fnol_id"] == "89"


def test_empty_spine_fails_declared_invariants():
    claims, claims_specs = _pack("claims")
    missing = build_pack_case(
        401,
        pack=claims,
        spine={"case_exists": False},
        signals={},
        field_specs=claims_specs,
    )
    report = validate_claim_graph(missing, 401, pack=claims)
    assert missing["claim_exists"] is False
    assert report["passed"] is False
    assert [item["check"] for item in report["checks"]] == [
        "claim_exists",
        "has_policy",
        "has_vehicle",
        "triangle",
    ]

    fnol, fnol_specs = _pack("fnol")
    missing_fnol = build_pack_case(
        88,
        pack=fnol,
        spine={"case_exists": False, "fnol_id": 88},
        signals={},
        field_specs=fnol_specs,
    )
    fnol_report = validate_claim_graph(missing_fnol, 88, pack=fnol)
    assert missing_fnol["fnol_exists"] is False
    assert [item["check"] for item in fnol_report["checks"]] == [
        "fnol_exists",
        "has_policy",
        "has_vehicle",
    ]
