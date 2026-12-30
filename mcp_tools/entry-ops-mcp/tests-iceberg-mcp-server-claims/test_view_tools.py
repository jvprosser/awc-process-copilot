"""Unit tests for specialist view helpers (no Impala)."""

from __future__ import annotations

import json

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "packs" / "claims" / "handlers"))
import view_tools


def _select_list(sql: str) -> str:
    return sql.split("FROM", 1)[0]


def test_get_litigation_view_shapes():
    def fake(sql: str):
        select = _select_list(sql)
        assert "litigation_case" in sql
        assert "402" in sql
        assert "docket_number" in select
        assert "venue_country_subdivision_code" in select
        assert "currency_code" in select
        assert "created_at" in select
        assert "litigation_case_id" not in select
        assert "defense_counsel_party_id" not in select
        return [
            {
                "litigation_status_code": "IN_DISCOVERY",
                "docket_number": "2025-CV-4412",
            }
        ]

    raw = view_tools.get_litigation_view("402", "car_insurance_claims", query_rows=fake)
    payload = json.loads(raw)
    assert payload["claim_id"] == 402
    assert payload["litigation_cases"][0]["docket_number"] == "2025-CV-4412"


def test_get_bi_view_shapes():
    def fake(sql: str):
        select = _select_list(sql)
        assert "claim_injury" in sql
        assert "injury_description" in select
        assert "claim_injury_id" not in select
        assert "injured_party_id" not in select
        return [{"injury_severity_code": "MODERATE", "injury_description": "Cervical strain"}]

    raw = view_tools.get_bi_view("402", query_rows=fake)
    assert json.loads(raw)["injuries"][0]["injury_description"] == "Cervical strain"


def test_get_subrogation_view_shapes():
    def fake(sql: str):
        select = _select_list(sql)
        assert "subrogation_case" in sql
        assert "statute_limitations_date" in select
        assert "subrogation_case_id" not in select
        assert "adverse_party_id" not in select
        return [{"subrogation_status_code": "NEGOTIATING", "demand_amount": 5100}]

    raw = view_tools.get_subrogation_view("401", query_rows=fake)
    assert json.loads(raw)["subrogation_cases"][0]["subrogation_status_code"] == "NEGOTIATING"


def test_get_pd_view_shapes():
    def fake(sql: str):
        select = _select_list(sql)
        if "TRIM(report_number) AS incident_report_number" in sql:
            assert "police_report" in sql
            assert "entry_checkpoint_response" not in sql
            assert "LIMIT 1" in sql
            assert "to_phone" not in sql
            return [{"incident_report_number": "SPD-25-11887"}]
        if "outbound_message" in sql:
            assert "to_phone" not in sql
            assert "body_text" not in sql
            assert "recipient_sha256" in sql
            assert "document_id" in sql
            return []
        if "police_report" in sql:
            assert "401" in sql
            assert "narrative_summary" in select
            assert "report_number" in select
            assert "police_report_id" not in select
            assert "loss_event_id" not in select
            assert "agency_party_id" not in select
            assert "narrative_summary IS NOT NULL" in sql
            assert "TRIM(narrative_summary) <> ''" in sql
            assert "report_datetime IS NOT NULL" in sql
            assert "report_date IS NOT NULL" not in sql
            return [
                {
                    "report_number": "PD-301",
                    "narrative_summary": "Rear-end collision.",
                }
            ]
        if "fault_determination" in sql:
            assert "notes" in select
            assert "fault_determination_id" not in select
            assert "at_fault_driver_id" not in select
            return [{"insured_fault_percent": 20, "notes": "Adverse primarily at fault."}]
        raise AssertionError(sql)

    raw = view_tools.get_pd_view("401", "car_insurance_claims", query_rows=fake)
    payload = json.loads(raw)
    assert payload["claim_id"] == 401
    assert payload["police_reports"][0]["narrative_summary"] == "Rear-end collision."
    assert payload["fault_determinations"][0]["notes"] == "Adverse primarily at fault."
    assert payload["incident_report_number"] == "SPD-25-11887"
    assert payload["last_sms"] is None


def test_get_deny_view_shapes():
    def fake(sql: str):
        select = _select_list(sql)
        if "loss_driver" in sql:
            assert "401" in sql
            assert "driver_role_code" in select
            assert "was_cited_indicator" in select
            assert "impairment_suspected_indicator" in select
            assert "license_status_code" in select
            assert "listed_on_policy" in select
            assert "is_excluded_driver" in select
            assert "loss_driver_id" not in select
            assert "driver_id" not in select
            assert "policy_id" not in select
            assert "claim_id" not in select
            return [
                {
                    "driver_role_code": "INSURED_OPERATOR",
                    "was_cited_indicator": False,
                    "impairment_suspected_indicator": True,
                    "license_status_code": "SUSPENDED",
                    "listed_on_policy": True,
                    "is_excluded_driver": False,
                }
            ]
        if "insurance_policy" in sql:
            assert "policy_status_code" in select
            assert "effective_date" in select
            assert "expiration_date" in select
            assert "cancellation_date" in select
            assert "loss_date" in select
            assert "policy_id" not in select
            assert "loss_event_id" not in select
            return [
                {
                    "claim_status_code": "OPEN",
                    "claim_number": "CLM-2025-000401",
                    "policy_number": "PA-1001",
                    "policy_status_code": "ACTIVE",
                    "loss_date": "2025-06-15",
                }
            ]
        if "police_report" in sql:
            assert "narrative_summary" in select
            assert "report_number" in select
            assert "police_report_id" not in select
            assert "loss_event_id" not in select
            return [{"report_number": "PD-301", "narrative_summary": "Rear-end collision."}]
        raise AssertionError(sql)

    raw = view_tools.get_deny_view("401", "car_insurance_claims", query_rows=fake)
    payload = json.loads(raw)
    assert payload["claim_id"] == 401
    assert payload["operators"][0]["impairment_suspected_indicator"] is True
    assert payload["policy"]["policy_status_code"] == "ACTIVE"
    assert payload["police_reports"][0]["narrative_summary"] == "Rear-end collision."
