"""Read-only view Q&A over stub fixtures. No Trino host and no Knox JWT."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from entry_ops_core.entry import pre_route_text
from entry_ops_mcp.intake import intake_and_route
from entry_ops_mcp.stub_store import reset_stub_state
from entry_ops_mcp.view_qa import query_view_for_question
from named_catalog_mcp.server import run_named_query

ROOT = Path(__file__).resolve().parents[3]
PACK_AUTHORING_SRC = ROOT / "mcp_tools" / "pack-authoring-mcp" / "src"


@pytest.fixture(autouse=True)
def _stub_env(monkeypatch, tmp_path):
    monkeypatch.setenv("TRINO_STUB_MODE", "1")
    monkeypatch.setenv("ENTRY_SESSION_DIR", str(tmp_path))
    monkeypatch.delenv("TRINO_HOST", raising=False)
    monkeypatch.delenv("KNOX_JWT", raising=False)
    monkeypatch.delenv("TRINO_JWT", raising=False)
    monkeypatch.delenv("TRINO_STUB_STATE_PATH", raising=False)
    reset_stub_state()
    yield
    reset_stub_state()


def _contains_key(value, name: str) -> bool:
    if isinstance(value, dict):
        return name in value or any(_contains_key(item, name) for item in value.values())
    if isinstance(value, list):
        return any(_contains_key(item, name) for item in value)
    return False


def test_999200_injury_question_then_intake_stays_on_r20():
    result = query_view_for_question(
        "claims", "claim", 999200, "Were there injuries on claim 999200?"
    )
    assert result["ok"] is True
    assert result["entry_id"] == "999200"
    assert result["matched_intent"] == "BI_VIEW_QA"
    assert result["view_label"] == "get_bi_view"
    assert result["workflow_state_unchanged"] is True
    assert result["has_records"] is True
    assert "caveat" not in result
    dumped = json.dumps(result["view_data"])
    assert "NECK" in dumped
    assert "Whiplash" in dumped
    route = intake_and_route("claims", "claim", "999200")
    assert route["validation"]["valid"] is True
    assert route["next_step"] == "CollectIncidentReportNumber"
    assert route["probe_id"] == "R2.0"
    assert route["coworker"] == "PD Claims Agent"


def test_401_empty_bi_view_keeps_subro_gate():
    result = query_view_for_question(
        "claims", "claim", "401", "Were there injuries on claim 401?"
    )
    assert result["matched_intent"] == "BI_VIEW_QA"
    assert result["view_label"] == "get_bi_view"
    assert result["has_records"] is False
    assert "caveat" in result
    route = intake_and_route("claims", "claim", "401")
    assert route["next_step"] == "RequestSubroDecision"
    assert "R4.1a" in route["reason_probe_ids"]


def test_401_pd_narrative_strips_to_phone():
    result = query_view_for_question(
        "claims", "claim", "401", "What happened in the accident on claim 401?"
    )
    assert result["matched_intent"] == "PD_VIEW_QA"
    assert result["view_label"] == "get_pd_view"
    assert result["has_records"] is True
    dumped = json.dumps(result["view_data"])
    assert "SPD-25-11887" in dumped
    assert "narrative_summary" in dumped
    assert _contains_key(result["view_data"], "to_phone") is False


def test_402_litigation_stub_shape():
    result = query_view_for_question(
        "claims",
        "claim",
        "402",
        "What is the docket number and litigation status on claim 402?",
    )
    assert result["matched_intent"] == "LITIGATION_VIEW_QA"
    assert result["view_label"] == "get_litigation_view"
    assert result["has_records"] is True
    assert result["view_data"]["litigation"]["docket_number"] == "2025-CV-4412"
    assert result["view_data"]["litigation"]["litigation_status_code"] == "IN_DISCOVERY"


def test_401_pre_case_subrogation_has_no_records():
    result = query_view_for_question(
        "claims", "claim", "401", "Is there a subrogation case on claim 401?"
    )
    assert result["matched_intent"] == "SUBRO_VIEW_QA"
    assert result["view_label"] == "get_subrogation_view"
    assert result["view_data"]["subrogation"]["has_subrogation_case"] is False
    assert result["view_data"]["subrogation"]["paid_loss_amount"] == 600.0
    assert result["has_records"] is False
    assert "caveat" in result


def test_999403_subrogation_demand():
    result = query_view_for_question(
        "claims",
        "claim",
        "999403",
        "What is the subrogation demand amount on claim 999403?",
    )
    assert result["matched_intent"] == "SUBRO_VIEW_QA"
    assert result["view_label"] == "get_subrogation_view"
    assert result["has_records"] is True
    assert "caveat" not in result
    dumped = json.dumps(result["view_data"])
    assert "4200.00" in dumped
    assert "DEMANDED" in dumped


def test_401_deny_view_uses_listed_on_policy():
    result = query_view_for_question(
        "claims",
        "claim",
        "401",
        "Was the insured operator excluded or listed on the policy on claim 401?",
    )
    assert result["matched_intent"] == "DENY_VIEW_QA"
    assert result["view_label"] == "get_deny_view"
    assert result["has_records"] is True
    assert _contains_key(result["view_data"], "listed_on_policy") is True
    assert _contains_key(result["view_data"], "on_policy") is False


def test_low_confidence_questions_do_not_read_catalog(monkeypatch):
    calls: list[tuple] = []

    def _blocked(*args, **kwargs):
        calls.append((args, kwargs))
        raise AssertionError("catalog read should not run")

    monkeypatch.setattr("entry_ops_mcp.view_qa.run_named_query", _blocked)
    for question in ("Please process claim 401", "hello"):
        result = query_view_for_question("claims", "claim", "401", question)
        assert result["needs_clarification"] is True
        assert result["ok"] is True
    assert calls == []


def test_unsupported_packs_do_not_read_catalog(monkeypatch):
    calls: list[tuple] = []

    def _blocked(*args, **kwargs):
        calls.append((args, kwargs))
        raise AssertionError("catalog read should not run")

    monkeypatch.setattr("entry_ops_mcp.view_qa.run_named_query", _blocked)
    fnol = query_view_for_question("fnol", "fnol", "88", "Were there injuries?")
    dist = query_view_for_question(
        "retirement_distributions",
        "distribution",
        "7001",
        "What is the distribution amount?",
    )
    for result, pack_id, entry_type, entry_id in (
        (fnol, "fnol", "fnol", "88"),
        (dist, "retirement_distributions", "distribution", "7001"),
    ):
        assert result["ok"] is True
        assert result["supported"] is False
        assert result["reason"] == "no_view_qa_exemplars_for_pack"
        assert result["pack_id"] == pack_id
        assert result["entry_type"] == entry_type
        assert result["entry_id"] == entry_id
    assert calls == []


@pytest.mark.parametrize(
    "pack_id,entry_type,entry_id,question",
    [
        ("claims", "fnol", "401", "Were there injuries on claim 401?"),
        ("claims", "claim", True, "Were there injuries on claim 401?"),
        ("claims", "claim", "", "Were there injuries on claim 401?"),
        ("claims", "claim", "401", "   "),
    ],
)
def test_fail_closed_input_guards(pack_id, entry_type, entry_id, question, monkeypatch):
    calls: list[tuple] = []

    def _blocked(*args, **kwargs):
        calls.append((args, kwargs))
        raise AssertionError("catalog read should not run")

    monkeypatch.setattr("entry_ops_mcp.view_qa.run_named_query", _blocked)
    result = query_view_for_question(pack_id, entry_type, entry_id, question)
    assert result["ok"] is False
    assert calls == []


@pytest.mark.parametrize(
    "view_label",
    [
        "get_claim_spine",
        "get_claim_routing_signals",
        "list_adjuster_open_claims",
        "get_schema",
        "create_pd_task",
    ],
)
def test_blocked_view_labels_fail_closed(view_label, monkeypatch):
    calls: list[tuple] = []

    def _blocked(*args, **kwargs):
        calls.append((args, kwargs))
        raise AssertionError("catalog read should not run")

    monkeypatch.setattr("entry_ops_mcp.view_qa.run_named_query", _blocked)
    monkeypatch.setattr(
        "entry_ops_mcp.view_qa._load_view_qa",
        lambda path: {
            "intents": {
                "BI_VIEW_QA": {
                    "view_label": view_label,
                    "phrases": ["were there injuries"],
                }
            },
            "threshold": 0.22,
            "margin": 0.03,
        },
    )
    result = query_view_for_question(
        "claims", "claim", "401", "Were there injuries on claim 401?"
    )
    assert result["ok"] is False
    assert calls == []


def test_existing_stub_views_and_pre_route_are_unchanged():
    subro = run_named_query("claims", "query", "get_subrogation_view", entry_id="401")
    assert subro["claim_id"] == 401
    assert subro["subrogation"]["has_subrogation_case"] is False
    litigation = run_named_query(
        "claims", "query", "get_litigation_view", entry_id="402"
    )
    assert litigation["litigation"]["docket_number"] == "2025-CV-4412"
    routed = pre_route_text(
        "claims",
        "Complaint filed in circuit court; summons served; docket number assigned to the lawsuit.",
    )
    assert routed["pack_id"] == "claims"
    assert routed["label"] == "LITIGATION"
    assert routed["needs_llm"] is False
    assert routed["matched_exemplar_id"] == "L01"


def test_validate_pack_draft_accepts_claims_view_qa_keys():
    sys.path.insert(0, str(PACK_AUTHORING_SRC))
    from pack_authoring_mcp.validate import validate_pack_draft

    result = validate_pack_draft(ROOT / "packs" / "claims")
    assert result["valid"] is True


RATING_KEYS = {
    "total_insured_value",
    "financial_score",
    "financial_stability_tier",
    "claims_count_36m",
    "flood_zone",
    "construction_type",
    "protection_class",
    "has_sprinklers",
    "year_built",
    "line_of_business",
    "class_code",
}
REFERRAL_KEYS = {
    "line_of_business",
    "class_code",
    "total_insured_value",
    "is_in_flood_plain",
    "flood_zone",
    "prior_claims_count",
    "inspection_completed",
    "financial_stability_tier",
}
P20_CEL = (
    "total_insured_value > 5000000 && "
    "(has_survey_on_file == false || survey_age_months > 24)"
)
P30_CEL = (
    'total_insured_value > 10000000 || (construction_type == "FRAME" && '
    "total_insured_value > 2500000) || (year_built > 0 && year_built < 1975 && "
    "wiring_updated == false)"
)


def test_9100_intake_decline_strips_applicant_tax_id():
    result = query_view_for_question(
        "underwriting",
        "submission",
        9100,
        "What is the NAICS code, producer ID, and decline reason on submission 9100?",
    )
    assert result["ok"] is True
    assert result["entry_id"] == "9100"
    assert result["matched_intent"] == "INTAKE_VIEW_QA"
    assert result["view_label"] == "get_intake_view"
    assert result["workflow_state_unchanged"] is True
    assert result["has_records"] is True
    assert "caveat" not in result
    intake = result["view_data"]["intake"]
    assert intake["naics_code"] == "325120"
    assert intake["producer_id"] == "PRD-100"
    assert intake["reason_code"] == "OUT_OF_APPETITE"
    assert intake["decline_id"] == "dd12013a06e96763"
    assert _contains_key(result["view_data"], "applicant_tax_id") is False


def test_9104_four_views_then_parallel_lanes_stay_intact():
    intake = query_view_for_question(
        "underwriting",
        "submission",
        "9104",
        "What is the NAICS code and producer ID on submission 9104?",
    )
    assert intake["matched_intent"] == "INTAKE_VIEW_QA"
    assert intake["view_label"] == "get_intake_view"
    assert intake["has_records"] is True
    assert intake["view_data"]["intake"]["submission_number"] == "SUB-9104"
    assert intake["view_data"]["intake"]["submission_status_code"] == "OPEN"
    assert _contains_key(intake["view_data"], "applicant_tax_id") is False

    survey = query_view_for_question(
        "underwriting",
        "submission",
        "9104",
        "Does submission 9104 have a risk engineering survey on file?",
    )
    assert survey["matched_intent"] == "RISK_ENGINEERING_VIEW_QA"
    assert survey["view_label"] == "get_risk_engineering_view"
    assert survey["has_records"] is True
    assert survey["view_data"]["risk_engineering"]["has_survey_on_file"] is False

    for question in (
        "What is the financial score and construction type on submission 9104?",
        "What is the financial score on submission 9104?",
    ):
        rating = query_view_for_question(
            "underwriting", "submission", "9104", question
        )
        assert rating["matched_intent"] == "RATING_VIEW_QA"
        assert rating["view_label"] == "get_rating_view"
        assert rating["has_records"] is True
        assert rating["view_data"]["rating"]["construction_type"] == "FRAME"
        assert "financial_score" in rating["view_data"]["rating"]
        assert set(rating["view_data"]["rating"]) == RATING_KEYS
        assert "is_in_flood_plain" not in rating["view_data"]["rating"]

    senior = query_view_for_question(
        "underwriting",
        "submission",
        "9104",
        "What is the total insured value TIV and flood zone on submission 9104?",
    )
    assert senior["matched_intent"] == "SENIOR_UW_VIEW_QA"
    assert senior["view_label"] == "get_senior_uw_referral_context"
    assert senior["has_records"] is True
    assert senior["view_data"]["referral"]["total_insured_value"] == 6000000
    assert senior["view_data"]["referral"]["flood_zone"] == "AE"
    assert set(senior["view_data"]["referral"]) == REFERRAL_KEYS
    assert "construction_type" not in senior["view_data"]["referral"]

    route = intake_and_route("underwriting", "submission", "9104")
    assert route["validation"]["valid"] is True
    assert route["routing_mode"] == "parallel_lanes"
    assert route["blocking_route"] is None
    assert [lane["lane"] for lane in route["active_lanes"]] == [
        "risk_engineering",
        "senior_uw",
    ]
    assert [lane["probe_id"] for lane in route["active_lanes"]] == [
        "P20_HIGH_TIV_REQUIRES_RISK_ENGINEERING",
        "P30_HIGH_VALUE_OR_NON_STANDARD_CONSTRUCTION",
    ]
    assert route["active_lanes"][0]["matched_cel"] == P20_CEL
    assert route["active_lanes"][1]["matched_cel"] == P30_CEL


def test_999900_missing_submission_fails_closed():
    result = query_view_for_question(
        "underwriting",
        "submission",
        "999900",
        "What is the NAICS code on submission 999900?",
    )
    assert result["ok"] is False
    assert "error" in result
    assert result["entry_id"] == "999900"
    assert result["view_label"] == "get_intake_view"


def test_live_missing_envelope_and_empty_intake_wrapper(monkeypatch):
    def _missing(*args, **kwargs):
        return {
            "error": "Submission 999900 not found",
            "claim_id": "999900",
            "database": "underwriting",
        }

    monkeypatch.setattr("entry_ops_mcp.view_qa.run_named_query", _missing)
    missing = query_view_for_question(
        "underwriting",
        "submission",
        "999900",
        "What is the NAICS code on submission 999900?",
    )
    assert missing["ok"] is False
    assert missing["error"] == "Submission 999900 not found"

    def _empty(*args, **kwargs):
        return {
            "claim_id": 9104,
            "case_id": 9104,
            "submission_id": 9104,
            "database": "underwriting",
            "intake": {},
        }

    monkeypatch.setattr("entry_ops_mcp.view_qa.run_named_query", _empty)
    empty = query_view_for_question(
        "underwriting",
        "submission",
        "9104",
        "What is the NAICS code on submission 9104?",
    )
    assert empty["ok"] is True
    assert empty["view_label"] == "get_intake_view"
    assert empty["has_records"] is False
    assert "caveat" in empty


def test_underwriting_low_confidence_commands_do_not_read_catalog(monkeypatch):
    calls: list[tuple] = []

    def _blocked(*args, **kwargs):
        calls.append((args, kwargs))
        raise AssertionError("catalog read should not run")

    monkeypatch.setattr("entry_ops_mcp.view_qa.run_named_query", _blocked)
    for question in (
        "Please process submission 9104",
        "Process submission 9100",
        "Show open submissions for underwriter 14",
        "Write the decline letter for submission 9100",
        "hello",
    ):
        result = query_view_for_question(
            "underwriting", "submission", "9104", question
        )
        assert result["needs_clarification"] is True
        assert result["ok"] is True
    assert calls == []


def test_underwriting_entry_type_mismatch_fails_closed(monkeypatch):
    calls: list[tuple] = []

    def _blocked(*args, **kwargs):
        calls.append((args, kwargs))
        raise AssertionError("catalog read should not run")

    monkeypatch.setattr("entry_ops_mcp.view_qa.run_named_query", _blocked)
    result = query_view_for_question(
        "underwriting",
        "claim",
        "9104",
        "What is the NAICS code on submission 9104?",
    )
    assert result["ok"] is False
    assert calls == []


@pytest.mark.parametrize(
    "view_label",
    [
        "list_low_confidence_fields",
        "get_submission_spine",
        "get_submission_routing_signals",
        "list_underwriter_open_submissions",
        "get_schema",
        "write_submission_decline",
        "write_data_enrichment_request",
    ],
)
def test_underwriting_blocked_view_labels_fail_closed(view_label, monkeypatch):
    calls: list[tuple] = []

    def _blocked(*args, **kwargs):
        calls.append((args, kwargs))
        raise AssertionError("catalog read should not run")

    monkeypatch.setattr("entry_ops_mcp.view_qa.run_named_query", _blocked)
    monkeypatch.setattr(
        "entry_ops_mcp.view_qa._load_view_qa",
        lambda path: {
            "intents": {
                "INTAKE_VIEW_QA": {
                    "view_label": view_label,
                    "phrases": ["what is the NAICS code or producer ID"],
                }
            },
            "threshold": 0.50,
            "margin": 0.03,
        },
    )
    result = query_view_for_question(
        "underwriting",
        "submission",
        "9104",
        "What is the NAICS code on submission 9104?",
    )
    assert result["ok"] is False
    assert calls == []


def test_pre_route_text_underwriting_ignores_view_qa_keys():
    routed = pre_route_text(
        "underwriting",
        "Decline this submission. The class code is outside of appetite.",
    )
    assert routed["pack_id"] == "underwriting"
    assert routed["label"] == "DECLINE"
    assert routed["needs_llm"] is False
    assert routed["matched_exemplar_id"] == "U01"


def test_validate_pack_draft_accepts_underwriting_view_qa_keys():
    sys.path.insert(0, str(PACK_AUTHORING_SRC))
    from pack_authoring_mcp.validate import validate_pack_draft

    result = validate_pack_draft(ROOT / "packs" / "underwriting")
    assert result["valid"] is True

