"""Contract 5 invariants that the pack split and entry API must keep."""

from __future__ import annotations

import json
from pathlib import Path

from entry_ops_core.entry import (
    build_entry_graph,
    pre_route_text,
    route_entry,
    save_entry_artifact,
    validate_entry_graph,
)
from entry_ops_core.named_catalog import _parse_fnol_id, execute

ROOT = Path(__file__).resolve().parents[3]


def _spine_402() -> dict:
    return {
        "claim_id": 402,
        "claim_number": "CLM-2025-000402",
        "claim_status_code": "OPEN",
        "litigation_indicator": True,
        "subrogation_indicator": False,
        "fraudulent_claim_indicator": False,
        "total_loss_indicator": False,
        "loss_event_id": 302,
        "loss_cause_code": "COLLISION",
        "policy_id": 1002,
        "policy_number": "PA-1002",
        "insurable_object_id": 202,
        "vin": "1HGBH41JXMN109186",
        "policy_covers_vehicle": True,
        "policy_coverage_id": 3002,
        "coverage_type_code": "COLLISION",
        "roles": [
            {"claim_party_role_id": 1, "role_type_code": "ADJUSTER", "party_id": 4},
        ],
    }


def _signals_402() -> dict:
    return {
        "has_litigation_case": True,
        "docket_number": "2025-CV-402",
        "defense_counsel_party_id": 15,
        "plaintiff_counsel_party_id": 16,
        "filed_date": "2025-08-01",
        "closed_date": None,
        "litigation_status_code": "IN_DISCOVERY",
        "has_police_report": True,
        "has_fault_determination": True,
    }


def test_claim_402_routes_from_claims_pack(tmp_path, monkeypatch):
    monkeypatch.setenv("ENTRY_SESSION_DIR", str(tmp_path))
    monkeypatch.delenv("PACK_ROOT", raising=False)
    built = build_entry_graph("claims", "claim", 402, _spine_402(), _signals_402())
    assert built["summary"]["triangle"] is True
    report = validate_entry_graph("claims", 402)
    assert report["valid"] is True
    assert any(check["check"] == "triangle" and check["passed"] for check in report["checks"])
    decision = route_entry("claims", 402)
    assert decision["next_step"] == "EscalateDiscovery"
    assert decision["coworker"] == "Litigation Agent"
    assert decision["task_type_code"] == "ESCALATE_DISCOVERY"
    assert decision["reason_probe_ids"][-1] == "R1.2b"


def test_fnol_builder_and_validation(tmp_path, monkeypatch):
    monkeypatch.setenv("ENTRY_SESSION_DIR", str(tmp_path))
    spine = {
        "fnol_id": 88,
        "fnol_number": "FNOL-2026-00088",
        "triage_status_code": "OPEN",
        "intake_purpose_code": "RECORD_ONLY_NOTIFICATION",
        "policy_id": 1001,
        "policy_status_code": "IN_FORCE",
        "insurable_object_id": 201,
        "vehicle_listed_on_policy": True,
        "peril_covered": True,
        "estimated_loss_amount": 450,
        "deductible_amount": 1000,
        "loss_date": "2026-01-02",
        "effective_date": "2025-01-01",
        "expiration_date": "2027-01-01",
    }
    signals = {
        "fnol_exists": True,
        "has_injury": False,
        "has_third_party_vehicle": False,
        "has_unlisted_insured_operator": False,
        "intake_purpose_code": "RECORD_ONLY_NOTIFICATION",
        "triage_status_code": "OPEN",
        "estimated_loss_amount": 450,
        "deductible_amount": 1000,
    }
    built = build_entry_graph("fnol", "fnol", "FNOL-2026-00088", spine, signals)
    case = json.loads(Path(built["artifact_path"]).read_text(encoding="utf-8"))
    assert case["fnol_exists"] is True
    assert case["claim_exists"] is False
    assert case["has_policy"] is True
    assert case["has_vehicle"] is True
    assert "COLLISION" in case["coverage_type_codes"] or case["coverage_type_codes"] == []
    report = validate_entry_graph("fnol", "FNOL-2026-00088")
    assert report["valid"] is True
    assert {c["check"] for c in report["checks"]} == {"fnol_exists", "has_policy", "has_vehicle"}
    decision = route_entry("fnol", "FNOL-2026-00088")
    assert decision["next_step"] == "ConvertFnolToIncidentOnly"
    assert decision["coworker"] == "FNOL Agent"


def test_f0_has_no_coworker(tmp_path, monkeypatch):
    monkeypatch.setenv("ENTRY_SESSION_DIR", str(tmp_path))
    spine = {
        "fnol_id": 88,
        "policy_id": 1,
        "insurable_object_id": 2,
        "triage_status_code": "CONVERTED",
        "claim_id": 80088,
        "vehicle_listed_on_policy": True,
        "peril_covered": True,
    }
    signals = {"triage_status_code": "CONVERTED", "fnol_exists": True}
    build_entry_graph("fnol", "fnol", 88, spine, signals)
    decision = route_entry("fnol", 88)
    assert decision["next_step"] == "FnolAlreadyTriaged"
    assert decision["agent_role"] == "FnolAgent"
    assert decision.get("coworker") in (None, "")


def test_parse_fnol_id_forms():
    assert _parse_fnol_id(88) == 88
    assert _parse_fnol_id("FNOL-2026-00088") == 88


def test_fixture_write_does_not_need_trino():
    catalog = ROOT / "packs" / "retirement_rollovers" / "catalog" / "catalog.yaml"
    result = execute(
        op="write",
        label="write_audit_event",
        params={"run_id": "demo", "event_json": "{}"},
        catalog_file=catalog,
    )
    assert result["fixture"] is True
    assert result.get("mode") == "fixture"


def test_letter_requires_user_request(tmp_path, monkeypatch):
    monkeypatch.setenv("ENTRY_SESSION_DIR", str(tmp_path))
    try:
        save_entry_artifact("claims", 402, "letter", "Dear insured", user_requested=False)
    except ValueError as exc:
        assert "user asks" in str(exc)
    else:
        raise AssertionError("expected ValueError")
    saved = save_entry_artifact(
        "claims",
        402,
        "letter",
        "Subject: Police report request SPD-25-11887",
        playbook_required=True,
    )
    assert saved["file_path"].endswith("_letter.txt")
    saved = save_entry_artifact(
        "claims", 402, "sms", "Reply with the incident number", sms_written=True
    )
    assert saved["bytes_written"] > 0
    assert saved["file_path"].endswith("_sms.txt")


def test_entry_id_supersedes_cosine():
    result = pre_route_text("claims", "please sue them in court", entry_id="402")
    assert result["structured_intake_supersedes"] is True
    assert result["authority"] == "advisory"
