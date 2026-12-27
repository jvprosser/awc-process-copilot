"""Offline tests: no MCP required (inject spine dicts)."""

from __future__ import annotations

from pathlib import Path

from entry_ops_core.graph.build_claim_graph import build_claim_graph as _build_claim_graph
from entry_ops_core.graph.route_claim import route_claim as _route_claim
from entry_ops_core.graph.validate_graph import validate_claim_graph as _validate_claim_graph
from entry_ops_core.ontology_sync import load_cel_field_specs
from entry_ops_core.pack import load_pack

REPO = Path(__file__).resolve().parents[3]
CLAIMS_ROOT = REPO / "packs" / "claims"
FNOL_ROOT = REPO / "packs" / "fnol"
CLAIMS_PACK = load_pack(CLAIMS_ROOT)
FNOL_PACK = load_pack(FNOL_ROOT)
CLAIMS_SPECS = load_cel_field_specs(CLAIMS_ROOT, CLAIMS_PACK)
FNOL_SPECS = load_cel_field_specs(FNOL_ROOT, FNOL_PACK)
FNOL_PLAYBOOK = FNOL_ROOT / "playbook" / "playbook.yaml"


def _is_fnol_spine(spine) -> bool:
    if not isinstance(spine, dict):
        return False
    inner = spine.get("spine") if isinstance(spine.get("spine"), dict) else spine
    return inner.get("fnol_id") is not None


def build_claim_graph(claim_id, *, spine=None, signals=None):
    pack = FNOL_PACK if _is_fnol_spine(spine) else CLAIMS_PACK
    root = FNOL_ROOT if pack is FNOL_PACK else CLAIMS_ROOT
    return _build_claim_graph(
        claim_id, spine=spine, signals=signals, pack=pack, pack_root=root
    )


def validate_claim_graph(case, claim_id):
    pack = FNOL_PACK if case.get("fnol_exists") is True or case.get("fnol_id") else CLAIMS_PACK
    return _validate_claim_graph(case, claim_id, pack=pack)


def route_claim(case, claim_id, *, playbook_path=None, field_specs=None):
    if field_specs is None:
        field_specs = FNOL_SPECS if playbook_path == FNOL_PLAYBOOK else CLAIMS_SPECS
    return _route_claim(
        case, claim_id, playbook_path=playbook_path, field_specs=field_specs
    )


def _spine_401() -> dict:
    return {
        "claim_id": 401,
        "claim_number": "CLM-2025-000401",
        "claim_status_code": "OPEN",
        "litigation_indicator": False,
        "subrogation_indicator": True,
        "fraudulent_claim_indicator": False,
        "total_loss_indicator": False,
        "loss_event_id": 301,
        "loss_cause_code": "COLLISION",
        "policy_id": 1001,
        "policy_number": "PA-1001",
        "insurable_object_id": 201,
        "vin": "1HGBH41JXMN109186",
        "policy_covers_vehicle": True,
        "policy_coverage_id": 3001,
        "coverage_type_code": "COLLISION",
        "claim_lifecycle_id": 7001,
        "roles": [
            {"claim_party_role_id": 6001, "role_type_code": "INSURED", "party_id": 1},
            {"claim_party_role_id": 6002, "role_type_code": "ADJUSTER", "party_id": 4},
        ],
    }


def _insured_operator(**overrides: object) -> dict:
    row: dict = {
        "was_cited_indicator": False,
        "impairment_suspected_indicator": False,
        "license_status_code": "VALID",
        "on_policy": True,
        "is_excluded_driver": False,
    }
    row.update(overrides)
    return row


def _signals_ready_for_subro() -> dict:
    """Police/fault present so R2 gaps do not preempt R4.1."""
    return {
        "has_subrogation_case": False,
        "has_police_report": True,
        "police_report_id": 5301,
        "has_fault_determination": True,
        "fault_determination_id": 5401,
        "paid_loss_amount": 2000,
        "adverse_fault_percent": 100,
    }


def test_build_and_validate_spine():
    case = build_claim_graph(401, spine=_spine_401(), signals=_signals_ready_for_subro())
    report = validate_claim_graph(case, 401)
    assert report["passed"] is True
    assert case["claim_exists"] is True


def test_route_subrogation_gap():
    case = build_claim_graph(401, spine=_spine_401(), signals=_signals_ready_for_subro())
    decision = route_claim(case, 401)
    assert decision["next_step"] == "OpenSubrogationCase"
    assert decision["agent_role"] == "SubrogationAgent"
    assert decision["coworker"] == "Subrogation Agent"
    assert decision["write"] == "write_audit_event"
    assert decision["task_type_code"] is None
    assert decision["terminal"] is False


def test_route_subro_waiver_gate_asks_then_waives_or_opens():
    low = _signals_ready_for_subro()
    low["paid_loss_amount"] = 400
    low["deductible_amount"] = 100
    low["adverse_fault_percent"] = 100
    case = build_claim_graph(401, spine=_spine_401(), signals=low)
    decision = route_claim(case, 401)
    assert decision["next_step"] == "RequestSubroDecision"
    assert decision["coworker"] == "Subrogation Agent"
    assert decision["agent_role"] == "SubrogationAgent"
    assert decision["checkpoint_key"] == "subro_waiver_approved"
    assert decision["allowed_values"] == ["PURSUE", "WAIVE"]
    assert "under $1,000" in (decision["checkpoint_prompt"] or "")
    context = decision["checkpoint_context"]
    assert context["paid_loss_amount"] == 400
    assert context["deductible_amount"] == 100
    assert context["net_recoverable_amount"] == 500
    assert "loss_date" in context
    assert "fault_basis_code" in context
    assert "R4.1a" in decision["reason_probe_ids"]
    assert decision["reason_probe_ids"][-1] == "R4.1a"

    waived = dict(low)
    waived["checkpoints"] = {"subro_waiver_approved": "WAIVE"}
    waived_case = build_claim_graph(401, spine=_spine_401(), signals=waived)
    waived_decision = route_claim(waived_case, 401)
    assert waived_decision["next_step"] == "WaiveSubrogation"
    assert waived_decision["coworker"] == "Subrogation Agent"

    pursue = dict(low)
    pursue["checkpoints"] = {"subro_waiver_approved": "PURSUE"}
    pursue["subro_decision_has_notes"] = False
    pursue_case = build_claim_graph(401, spine=_spine_401(), signals=pursue)
    pursue_decision = route_claim(pursue_case, 401)
    assert pursue_decision["next_step"] == "RequestSubroPursueReason"
    assert pursue_decision["checkpoint_key"] == "subro_override_reason"


def test_subro_decision_has_notes_defaults_false_and_coerces():
    plain = build_claim_graph(401, spine=_spine_401(), signals=_signals_ready_for_subro())
    assert plain["subro_decision_has_notes"] is False
    noted = _signals_ready_for_subro()
    noted["subro_decision_has_notes"] = 1
    assert build_claim_graph(401, spine=_spine_401(), signals=noted)["subro_decision_has_notes"] is True


def _subro_amounts(paid: int, deductible: int, fault: int) -> dict:
    signals = _signals_ready_for_subro()
    signals["paid_loss_amount"] = paid
    signals["deductible_amount"] = deductible
    signals["adverse_fault_percent"] = fault
    return signals


def test_subro_threshold_exception_matrix():
    low = _subro_amounts(400, 100, 100)
    low["checkpoints"] = {"subro_waiver_approved": "WAIVE"}
    low["subro_decision_has_notes"] = False
    waived = route_claim(build_claim_graph(401, spine=_spine_401(), signals=low), 401)
    assert waived["next_step"] == "WaiveSubrogation"

    pursue = _subro_amounts(400, 100, 100)
    pursue["checkpoints"] = {"subro_waiver_approved": "PURSUE", "subro_override_reason": ""}
    pursue["subro_decision_has_notes"] = False
    asked = route_claim(build_claim_graph(401, spine=_spine_401(), signals=pursue), 401)
    assert asked["next_step"] == "RequestSubroPursueReason"
    pursue["checkpoints"]["subro_override_reason"] = "repeat adverse carrier"
    opened = route_claim(build_claim_graph(401, spine=_spine_401(), signals=pursue), 401)
    assert opened["next_step"] == "OpenSubrogationCase"

    noted = _subro_amounts(400, 100, 100)
    noted["checkpoints"] = {"subro_waiver_approved": "PURSUE"}
    noted["subro_decision_has_notes"] = True
    bypass = route_claim(build_claim_graph(401, spine=_spine_401(), signals=noted), 401)
    assert bypass["next_step"] == "OpenSubrogationCase"

    high = _subro_amounts(2000, 0, 100)
    high["checkpoints"] = {"subro_waiver_approved": ""}
    unanswered = route_claim(build_claim_graph(401, spine=_spine_401(), signals=high), 401)
    assert unanswered["next_step"] == "OpenSubrogationCase"

    waive_high = _subro_amounts(2000, 0, 100)
    waive_high["checkpoints"] = {"subro_waiver_approved": "WAIVE", "subro_override_reason": ""}
    waive_high["subro_decision_has_notes"] = False
    needs_reason = route_claim(build_claim_graph(401, spine=_spine_401(), signals=waive_high), 401)
    assert needs_reason["next_step"] == "RequestSubroWaiveReason"
    waive_high["checkpoints"]["subro_override_reason"] = "contractual waiver"
    waived_high = route_claim(build_claim_graph(401, spine=_spine_401(), signals=waive_high), 401)
    assert waived_high["next_step"] == "WaiveSubrogation"
    noted_waive = _subro_amounts(2000, 0, 100)
    noted_waive["checkpoints"] = {"subro_waiver_approved": "WAIVE"}
    noted_waive["subro_decision_has_notes"] = True
    noted_decision = route_claim(build_claim_graph(401, spine=_spine_401(), signals=noted_waive), 401)
    assert noted_decision["next_step"] == "WaiveSubrogation"


def test_route_litigation():
    spine = _spine_401()
    spine["litigation_indicator"] = True
    spine["subrogation_indicator"] = False
    case = build_claim_graph(402, spine=spine, signals={})
    decision = route_claim(case, 402)
    assert not case.get("docket_number")
    assert decision["next_step"] == "CompleteLitigationFile"
    assert decision["agent_role"] == "LitigationAgent"
    assert decision["coworker"] == "Litigation Agent"
    assert decision["write"] == "create_litigation_task"
    assert decision["task_type_code"] == "COMPLETE_FILE"


def _signals_litigation_file_complete(**overrides: object) -> dict:
    row = {
        "has_litigation_case": True,
        "litigation_case_id": 9101,
        "docket_number": "2025-CV-4412",
        "defense_counsel_party_id": 9,
        "plaintiff_counsel_party_id": 9,
        "served_date": "2025-08-05",
        "filed_date": "2025-08-01",
        "closed_date": None,
        "litigation_status_code": "IN_DISCOVERY",
        "has_police_report": True,
        "has_fault_determination": True,
    }
    row.update(overrides)
    return row


def test_route_litigation_discovery_aging():
    spine = _spine_401()
    spine["litigation_indicator"] = True
    spine["subrogation_indicator"] = False
    case = build_claim_graph(402, spine=spine, signals=_signals_litigation_file_complete())
    decision = route_claim(case, 402)
    assert case["filed_date"] == "2025-08-01"
    assert case["litigation_status_code"] == "IN_DISCOVERY"
    assert decision["next_step"] == "EscalateDiscovery"
    assert decision["agent_role"] == "LitigationAgent"
    assert decision["coworker"] == "Litigation Agent"
    assert decision["write"] == "create_litigation_task"
    assert decision["task_type_code"] == "ESCALATE_DISCOVERY"
    assert decision["routing_reason"] == (
        "Discovery has been open more than 90 days → EscalateDiscovery."
    )
    assigned = [c for c in decision["checks"] if c["status"] == "assigned"]
    assert len(assigned) == 1
    assert assigned[0]["probe_id"] == "R1.2b"
    assert assigned[0]["detail"] == "Discovery has been open more than 90 days"
    assert decision["later_checks_not_run"] is True
    assert decision["later_checks_note"] == "Later playbook checks were not run."


def test_route_litigation_support_letter():
    spine = _spine_401()
    spine["litigation_indicator"] = True
    spine["subrogation_indicator"] = False
    case = build_claim_graph(
        402,
        spine=spine,
        signals=_signals_litigation_file_complete(
            litigation_status_code="ANSWERED",
            filed_date="2026-08-01",
        ),
    )
    decision = route_claim(case, 402)
    assert case["filed_date"] == "2026-08-01"
    assert case["litigation_status_code"] == "ANSWERED"
    assert decision["next_step"] == "LitigationSupport"
    assert decision["agent_role"] == "LitigationAgent"
    assert "needs_llm" not in decision
    assert decision["letter_on_request"] is True
    assert "save_claim_letter" in decision["allowed_tools"]
    assert "will not be drafted unless you ask" in (decision["letter_note"] or "")
    assert "will not be drafted unless you ask" in decision["routing_summary"]


def test_route_closed_terminal():
    spine = _spine_401()
    spine["claim_status_code"] = "CLOSED"
    spine["subrogation_indicator"] = False
    case = build_claim_graph(403, spine=spine, signals={})
    decision = route_claim(case, 403)
    assert decision["next_step"] == "CloseoutAudit"
    assert decision["coworker"] == "Closeout Agent"
    assert decision["write"] == "write_audit_event"
    assert decision["terminal"] is True
    assert decision["routing_reason"] == "Claim is closed → CloseoutAudit."
    assert decision["checks"][-1]["status"] == "assigned"
    assert decision["checks"][-1]["detail"] == "Claim is closed"
    assert {c["status"] for c in decision["checks"][:-1]} == {"did_not_apply"}
    assert decision["later_checks_not_run"] is True


def test_route_denied_terminal():
    spine = _spine_401()
    spine["claim_status_code"] = "DENIED"
    spine["subrogation_indicator"] = False
    case = build_claim_graph(
        401,
        spine=spine,
        signals={"insured_operators": [_insured_operator(was_cited_indicator=True)]},
    )
    decision = route_claim(case, 401)
    assert decision["next_step"] == "DenyAudit"
    assert decision["agent_role"] == "DenyAgent"
    assert decision["lane"] == "DENY"
    assert decision["terminal"] is True
    assert decision["letter_on_request"] is True
    assert "get_deny_view" in decision["allowed_tools"]
    assert "deny_claim" not in decision["allowed_tools"]
    assert "save_claim_letter" in decision["allowed_tools"]
    assert "promote_audit_run" in decision["allowed_tools"]
    assert decision["routing_reason"] == "Claim is denied → DenyAudit."
    assert "will not be drafted unless you ask" in decision["routing_summary"]
    assert "R1.1d" in decision["reason_probe_ids"]


def test_route_closed_beats_denied_and_exclusions():
    spine = _spine_401()
    spine["claim_status_code"] = "CLOSED"
    spine["subrogation_indicator"] = False
    case = build_claim_graph(
        403,
        spine=spine,
        signals={
            "insured_operators": [
                _insured_operator(
                    was_cited_indicator=True,
                    impairment_suspected_indicator=True,
                )
            ],
        },
    )
    decision = route_claim(case, 403)
    assert decision["next_step"] == "CloseoutAudit"
    assert decision["agent_role"] == "CloseoutAgent"
    assert "deny_claim" not in decision["allowed_tools"]


def test_route_insured_cited_human_review():
    spine = _spine_401()
    spine["subrogation_indicator"] = False
    case = build_claim_graph(
        401,
        spine=spine,
        signals={
            "insured_operators": [
                _insured_operator(
                    was_cited_indicator=True,
                    impairment_suspected_indicator=True,
                )
            ],
            "has_police_report": True,
            "has_fault_determination": True,
        },
    )
    decision = route_claim(case, 401)
    assert case["insured_operators"][0]["was_cited_indicator"] is True
    assert decision["next_step"] == "HumanCitationReview"
    assert decision["agent_role"] == "HumanReviewAgent"
    assert decision["terminal"] is True
    assert decision["letter_on_request"] is False
    assert "get_deny_view" in decision["allowed_tools"]
    assert "write_audit_event" in decision["allowed_tools"]
    assert "deny_claim" not in decision["allowed_tools"]
    assert "save_claim_letter" not in decision["allowed_tools"]
    assert decision["routing_reason"] == (
        "Insured operator was cited → HumanCitationReview."
    )
    assert "R5.2" in decision["reason_probe_ids"]


def test_route_unlawful_operation_deny():
    spine = _spine_401()
    spine["subrogation_indicator"] = False
    case = build_claim_graph(
        401,
        spine=spine,
        signals={"insured_operators": [_insured_operator(impairment_suspected_indicator=True)]},
    )
    decision = route_claim(case, 401)
    assert decision["next_step"] == "DenyUnlawfulOperation"
    assert decision["agent_role"] == "DenyAgent"
    assert decision["lane"] == "DENY"
    assert decision["terminal"] is True
    assert decision["letter_on_request"] is True
    assert "deny_claim" in decision["allowed_tools"]
    assert "get_deny_view" in decision["allowed_tools"]
    assert "save_claim_letter" in decision["allowed_tools"]
    assert decision["routing_reason"] == (
        "Insured operator has an unlawful-operation exclusion → DenyUnlawfulOperation."
    )
    assert "R6.1" in decision["reason_probe_ids"]


def test_route_lifts_deny_flag_from_nested_signals():
    """build_claim_graph pin 8f60419 nested MCP signals but omitted R6 fields."""
    spine = _spine_401()
    spine["subrogation_indicator"] = False
    case = build_claim_graph(
        404,
        spine=spine,
        signals={
            "insured_operators": [_insured_operator(impairment_suspected_indicator=True)],
            "has_police_report": True,
            "has_fault_determination": True,
        },
    )
    stale = dict(case)
    stale.pop("insured_operators", None)
    assert "insured_operators" not in stale
    assert stale["signals"]["insured_operators"][0]["impairment_suspected_indicator"] is True
    decision = route_claim(stale, 404)
    assert decision["next_step"] == "DenyUnlawfulOperation"
    assert decision["agent_role"] == "DenyAgent"
    assert "R6.1" in decision["reason_probe_ids"]


def test_route_lifts_intake_flag_from_nested_signals():
    """Root default false must not steal R2.0 when nested MCP signals have the number."""
    spine = _spine_401()
    spine["subrogation_indicator"] = False
    case = build_claim_graph(
        401,
        spine=spine,
        signals={
            "has_police_report": False,
            "has_incident_report_number": True,
            "incident_report_number": "SPD-25-11887",
        },
    )
    stale = dict(case)
    stale["has_incident_report_number"] = False
    stale["incident_report_number"] = None
    decision = route_claim(stale, 401)
    assert decision["next_step"] == "RequestPoliceReport"
    assert "R2.1" in decision["reason_probe_ids"]


def test_route_excluded_operator_deny():
    spine = _spine_401()
    spine["subrogation_indicator"] = False
    case = build_claim_graph(
        401,
        spine=spine,
        signals={"insured_operators": [_insured_operator(is_excluded_driver=True)]},
    )
    decision = route_claim(case, 401)
    assert decision["next_step"] == "DenyExcludedDriver"
    assert decision["agent_role"] == "DenyAgent"
    assert "deny_claim" in decision["allowed_tools"]
    assert "R6.2" in decision["reason_probe_ids"]


def test_route_lapsed_policy_deny():
    spine = _spine_401()
    spine["subrogation_indicator"] = False
    spine["policy_status_code"] = "LAPSED"
    case = build_claim_graph(401, spine=spine, signals={})
    decision = route_claim(case, 401)
    assert decision["next_step"] == "DenyLapsedPolicy"
    assert decision["agent_role"] == "DenyAgent"
    assert "deny_claim" in decision["allowed_tools"]
    assert decision["routing_reason"] == (
        "Policy was not in force on the loss date → DenyLapsedPolicy."
    )
    assert "R6.3" in decision["reason_probe_ids"]


def test_route_missing_police_report():
    spine = _spine_401()
    spine["subrogation_indicator"] = False
    case = build_claim_graph(
        401,
        spine=spine,
        signals={
            "has_police_report": False,
            "has_incident_report_number": True,
            "incident_report_number": "SPD-25-11887",
            "has_fault_determination": True,
        },
    )
    decision = route_claim(case, 401)
    assert decision["next_step"] == "RequestPoliceReport"
    assert decision["coworker"] == "PD Claims Agent"
    assert decision["write"] == "create_pd_task"
    assert decision["task_type_code"] == "REQUEST_POLICE_REPORT"
    assert "get_pd_view" in decision["allowed_tools"]
    assert "create_pd_task" in decision["allowed_tools"]
    assert "save_claim_letter" not in decision["allowed_tools"]
    assert decision["letter_on_request"] is False
    assert "written on this step" in (decision["letter_note"] or "")
    assert decision["routing_reason"] == "No police report on file → RequestPoliceReport."
    assert decision["checks"][-1]["probe_id"] == "R2.1"
    assert decision["checks"][-1]["status"] == "assigned"
    assert "not_checked" not in {c["status"] for c in decision["checks"]}
    assert decision["later_checks_not_run"] is True
    summary = decision["routing_summary"]
    assert "Why this routing: No police report on file → RequestPoliceReport." in summary
    assert "written on this step" in summary
    assert "will not be drafted unless you ask" not in summary
    assert "assigned this work" in summary
    assert "R2.1" not in summary


def test_police_report_id_counts_as_report_on_file():
    """Omitted/false has_police_report must not steal R2.1 when MCP sent an id."""
    spine = _spine_401()
    spine["subrogation_indicator"] = False
    case = build_claim_graph(
        401,
        spine=spine,
        signals={
            "has_police_report": False,
            "police_report_id": 5301,
            "has_incident_report_number": True,
            "incident_report_number": "SPD-25-11887",
            "has_fault_determination": False,
        },
    )
    assert case["has_police_report"] is True
    decision = route_claim(case, 401)
    assert decision["next_step"] == "DetermineFault"
    assert decision["checks"][-1]["probe_id"] == "R2.2"
    assert decision["checks"][-1]["status"] == "assigned"


def test_route_collect_incident_report_number():
    spine = _spine_401()
    spine["subrogation_indicator"] = False
    case = build_claim_graph(
        401,
        spine=spine,
        signals={
            "has_police_report": False,
            "has_incident_report_number": False,
            "has_collect_incident_sms": False,
        },
    )
    decision = route_claim(case, 401)
    assert decision["next_step"] == "CollectIncidentReportNumber"
    assert decision["agent_role"] == "PdClaimsAgent"
    assert decision["coworker"] == "PD Claims Agent"
    assert decision["write"] == "create_pd_task"
    assert decision["task_type_code"] == "COLLECT_INCIDENT_NUMBER"
    assert "create_pd_task" in decision["allowed_tools"]
    assert "save_claim_letter" in decision["allowed_tools"]
    assert decision["letter_on_request"] is False
    assert "incident report number" in (decision["letter_note"] or "")
    assert "only if you ask" not in (decision["letter_note"] or "")
    assert "only if you ask" not in decision["routing_summary"]
    assert "R2.0" in decision["reason_probe_ids"]
    assert decision["checks"][-1]["probe_id"] == "R2.0"


def test_route_wait_for_incident_number_after_sms():
    spine = _spine_401()
    spine["subrogation_indicator"] = False
    case = build_claim_graph(
        401,
        spine=spine,
        signals={
            "has_police_report": False,
            "has_incident_report_number": False,
            "has_collect_incident_sms": True,
        },
    )
    decision = route_claim(case, 401)
    assert decision["next_step"] == "WaitForIncidentNumber"
    assert decision["agent_role"] == "PdClaimsAgent"
    assert decision["coworker"] == "PD Claims Agent"
    assert decision["write"] == "write_audit_event"
    assert decision["task_type_code"] is None
    assert "create_pd_task" not in decision["allowed_tools"]
    assert "save_claim_letter" not in decision["allowed_tools"]
    assert "get_pd_view" in decision["allowed_tools"]
    assert decision["letter_on_request"] is False
    assert "already sent" in (decision["letter_note"] or "").lower()
    assert "R2.0b" in decision["reason_probe_ids"]
    assert decision["checks"][-1]["probe_id"] == "R2.0b"


def test_route_determine_fault():
    spine = _spine_401()
    spine["subrogation_indicator"] = False
    case = build_claim_graph(
        401,
        spine=spine,
        signals={"has_police_report": True, "has_fault_determination": False},
    )
    decision = route_claim(case, 401)
    assert decision["next_step"] == "DetermineFault"
    assert decision["agent_role"] == "PdClaimsAgent"
    assert decision["coworker"] == "PD Claims Agent"
    assert decision["write"] == "create_pd_task"
    assert decision["task_type_code"] == "DETERMINE_FAULT"
    assert "get_pd_view" in decision["allowed_tools"]
    assert "create_pd_task" in decision["allowed_tools"]
    assert "save_claim_letter" not in decision["allowed_tools"]
    assert decision["letter_on_request"] is False
    assert decision["letter_note"] is None


def test_route_siu_suspected():
    spine = _spine_401()
    spine["subrogation_indicator"] = False
    case = build_claim_graph(
        401,
        spine=spine,
        signals={
            "has_siu_suspected": True,
            "fraud_assessment_id": 9302,
            "fraud_outcome_code": "SUSPECTED",
            "has_police_report": True,
            "has_fault_determination": True,
        },
    )
    decision = route_claim(case, 401)
    assert decision["next_step"] == "SiuInvestigation"
    assert decision["lane"] == "SIU"
    assert decision["coworker"] is None
    assert decision["write"] == "write_audit_event"


def test_route_unresolved_offer():
    spine = _spine_401()
    spine["subrogation_indicator"] = False
    case = build_claim_graph(
        401,
        spine=spine,
        signals={
            "has_police_report": True,
            "has_fault_determination": True,
            "offers": [{"claim_offer_id": 9, "offer_status_code": "EXTENDED"}],
        },
    )
    decision = route_claim(case, 401)
    assert decision["next_step"] == "FollowUpOffer"


def test_route_pd_lane():
    spine = _spine_401()
    spine["subrogation_indicator"] = False
    case = build_claim_graph(
        401,
        spine=spine,
        signals={
            "has_police_report": True,
            "has_fault_determination": True,
        },
    )
    assert case["coverage_type_codes"] == ["COLLISION"]
    decision = route_claim(case, 401)
    assert decision["next_step"] == "PdClaimsReview"
    assert decision["lane"] == "PD"
    assert "get_pd_view" in decision["allowed_tools"]
    assert "create_pd_task" in decision["allowed_tools"]
    assert decision["routing_reason"] == (
        "Collision or comprehensive coverage is present → PdClaimsReview."
    )
    assert decision["later_checks_not_run"] is False
    assert decision["later_checks_note"] is None
    assert decision["checks"][-1]["status"] == "assigned"


def _spine_fnol_88(**overrides: object) -> dict:
    row: dict = {
        "fnol_id": 88,
        "fnol_number": "FNOL-2026-00088",
        "triage_status_code": "OPEN",
        "intake_purpose_code": "RECORD_ONLY_NOTIFICATION",
        "estimated_loss_amount": 450,
        "deductible_amount": 1000,
        "policy_id": 1088,
        "policy_number": "PA-9018442-01",
        "policy_status_code": "ACTIVE",
        "effective_date": "2026-01-01",
        "expiration_date": "2027-01-01",
        "cancellation_date": "",
        "loss_date": "2026-10-20",
        "insurable_object_id": 288,
        "vin": "4T1B11HK5NU123456",
        "vehicle_listed_on_policy": True,
        "peril_covered": True,
        "coverage_type_code": "COLLISION",
    }
    row.update(overrides)
    return row


def _signals_fnol_88(**overrides: object) -> dict:
    row: dict = {
        "fnol_exists": True,
        "has_injury": False,
        "has_third_party_vehicle": False,
        "has_unlisted_insured_operator": False,
        "vehicle_listed_on_policy": True,
        "peril_covered": True,
        "estimated_loss_amount": 450,
        "deductible_amount": 1000,
        "intake_purpose_code": "RECORD_ONLY_NOTIFICATION",
        "triage_status_code": "OPEN",
    }
    row.update(overrides)
    return row


def test_route_fnol_88_incident_only(monkeypatch):
    monkeypatch.setenv("PACK_ROOT", str(FNOL_PLAYBOOK.parent.parent))
    case = build_claim_graph(88, spine=_spine_fnol_88(), signals=_signals_fnol_88())
    report = validate_claim_graph(case, 88)
    assert report["passed"] is True
    assert case["fnol_exists"] is True
    assert case["claim_exists"] is False
    decision = route_claim(case, 88, playbook_path=FNOL_PLAYBOOK)
    assert decision["next_step"] == "ConvertFnolToIncidentOnly"
    assert decision["agent_role"] == "FnolAgent"
    assert decision["coworker"] == "FNOL Agent"
    assert decision["write"] == "close_fnol_incident_only"
    assert decision["lane"] == "FNOL"


def test_route_fnol_injury_converts():
    case = build_claim_graph(
        88,
        spine=_spine_fnol_88(),
        signals=_signals_fnol_88(has_injury=True),
    )
    decision = route_claim(case, 88, playbook_path=FNOL_PLAYBOOK)
    assert decision["next_step"] == "ConvertFnolToClaim"
    assert decision["write"] == "convert_fnol_to_claim"


def test_route_fnol_third_party_converts():
    case = build_claim_graph(
        88,
        spine=_spine_fnol_88(),
        signals=_signals_fnol_88(has_third_party_vehicle=True),
    )
    decision = route_claim(case, 88, playbook_path=FNOL_PLAYBOOK)
    assert decision["next_step"] == "ConvertFnolToClaim"


def test_route_fnol_lapsed_denies():
    case = build_claim_graph(
        88,
        spine=_spine_fnol_88(policy_status_code="LAPSED"),
        signals=_signals_fnol_88(),
    )
    decision = route_claim(case, 88, playbook_path=FNOL_PLAYBOOK)
    assert decision["next_step"] == "DenyFnolNoCoverage"
    assert decision["write"] == "deny_fnol"
    assert decision["coworker"] == "Deny Agent"


def test_route_fnol_grey_band_human_review():
    case = build_claim_graph(
        88,
        spine=_spine_fnol_88(estimated_loss_amount=800),
        signals=_signals_fnol_88(estimated_loss_amount=800),
    )
    decision = route_claim(case, 88, playbook_path=FNOL_PLAYBOOK)
    assert decision["next_step"] == "FnolAdjusterReview"
    assert decision["write"] == "review_fnol"
    assert decision["coworker"] == "Human Review Agent"


def test_route_fnol_over_deductible_converts():
    case = build_claim_graph(
        88,
        spine=_spine_fnol_88(estimated_loss_amount=1500),
        signals=_signals_fnol_88(estimated_loss_amount=1500),
    )
    decision = route_claim(case, 88, playbook_path=FNOL_PLAYBOOK)
    assert decision["next_step"] == "ConvertFnolToClaim"


def test_route_fnol_already_converted():
    case = build_claim_graph(
        88,
        spine=_spine_fnol_88(triage_status_code="CONVERTED", claim_id=80088),
        signals=_signals_fnol_88(triage_status_code="CONVERTED"),
    )
    decision = route_claim(case, 88, playbook_path=FNOL_PLAYBOOK)
    assert decision["next_step"] == "FnolAlreadyTriaged"
    assert decision["terminal"] is True


def test_route_claim_401_skips_fnol_probes():
    case = build_claim_graph(401, spine=_spine_401(), signals=_signals_ready_for_subro())
    assert case["fnol_exists"] is False
    decision = route_claim(case, 401)
    assert decision["next_step"] == "OpenSubrogationCase"
    assert all(not str(c.get("probe_id", "")).startswith("F") or c["status"] != "assigned" for c in decision["checks"])


def test_fnol_spine_sql_joins_matching_coverage_only():
    sql = (
        Path(__file__).resolve().parents[3]
        / "packs"
        / "fnol"
        / "catalog"
        / "sql"
        / "get_fnol_spine.sql"
    ).read_text(encoding="utf-8")
    assert "pc.coverage_id = cov.coverage_id" in sql
    assert sql.index("coverage cov") < sql.index("policy_coverage pc")
