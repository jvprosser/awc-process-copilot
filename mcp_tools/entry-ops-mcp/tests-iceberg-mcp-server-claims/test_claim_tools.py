"""Unit tests for claim helpers (no Impala)."""

from __future__ import annotations

import json

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "packs" / "claims" / "handlers"))
import claim_sql
import claim_tools


def test_claim_spine_sql_contains_claim_id_and_db():
    sql = claim_sql.claim_spine_sql(401, "car_insurance_claims")
    assert "claim_id = 401" in sql
    assert '"iceberg-base"."car_insurance_claims".claim' in sql
    assert "policy_covers_vehicle" in sql


def test_claim_routing_signals_sql_uses_cte_not_scalar_count_gt():
    sql = claim_sql.claim_routing_signals_sql(402, "car_insurance_claims")
    assert sql.lstrip().upper().startswith("WITH")
    assert "COUNT(*) > 0" not in sql
    assert "CROSS JOIN" in sql
    assert "claim_id = 402" in sql
    assert "docket_number" in sql
    assert "missing_docket_or_counsel" not in sql
    assert "discovery_aging" not in sql
    assert "DATEDIFF" not in sql
    assert "insured_operator_cited" not in sql
    assert "unlawful_operation_exclusion" not in sql
    assert "excluded_operator_exclusion" not in sql
    assert "policy_not_in_force_on_loss" not in sql
    assert "has_incident_report_number" in sql
    assert "has_collect_incident_sms" in sql
    assert "intake_latest" in sql
    assert '"iceberg-base"."car_insurance_claims".police_report' in sql
    assert "TRIM(report_number)" in sql
    assert "narrative_summary IS NOT NULL" in sql
    assert "TRIM(narrative_summary) <> ''" in sql
    assert "report_datetime IS NOT NULL" in sql
    assert "report_date IS" not in sql
    assert "year(report_date)" not in sql
    assert "entry_checkpoint_response" not in sql
    assert "checkpoint_key" not in sql
    assert '"iceberg-base"."agent_ops".outbound_message' in sql
    assert "pack_id = 'claims'" in sql
    assert "entry_id = '402'" in sql
    assert "to_phone" not in sql
    assert "body_text" not in sql
    ops = claim_sql.claim_insured_operators_sql(402, "car_insurance_claims")
    assert "INSURED_OPERATOR" in ops
    assert "was_cited_indicator" in ops


def test_get_claim_spine_shapes_payload():
    def fake_query(sql: str):
        if "claim_party_role" in sql:
            return [
                {
                    "claim_party_role_id": 1,
                    "party_id": 10,
                    "role_type_code": "ADJUSTER",
                    "is_current_assignment": True,
                }
            ]
        return [
            {
                "claim_id": 401,
                "claim_number": "CLM-401",
                "claim_status_code": "OPEN",
                "litigation_indicator": 0,
                "subrogation_indicator": 1,
                "fraudulent_claim_indicator": False,
                "total_loss_indicator": "false",
                "loss_event_id": 1,
                "loss_cause_code": "COLLISION",
                "policy_id": 100,
                "policy_number": "P-100",
                "insurable_object_id": 50,
                "vin": "VIN1",
                "policy_covers_vehicle": True,
                "policy_coverage_id": 9,
                "coverage_type_code": "PD",
                "claim_lifecycle_id": 7,
            }
        ]

    raw = claim_tools.get_claim_spine("401", "car_insurance_claims", query_rows=fake_query)
    payload = json.loads(raw)
    assert payload["claim_id"] == 401
    assert payload["spine"]["claim_number"] == "CLM-401"
    assert payload["spine"]["subrogation_indicator"] is True
    assert payload["spine"]["litigation_indicator"] is False
    assert len(payload["roles"]) == 1


def test_get_claim_spine_not_found():
    raw = claim_tools.get_claim_spine(
        "999", "car_insurance_claims", query_rows=lambda _sql: []
    )
    payload = json.loads(raw)
    assert "error" in payload
    assert "not found" in payload["error"].lower()


def test_get_claim_routing_signals_shapes_payload():
    def fake_query(sql: str):
        # Match narrow id/list queries first; signals SQL also mentions these tables.
        if sql.strip().startswith("SELECT claim_injury_id"):
            return [{"claim_injury_id": 11}]
        if "SELECT claim_offer_id, offer_status_code" in sql:
            return [{"claim_offer_id": 21, "offer_status_code": "EXTENDED"}]
        if sql.strip().startswith("SELECT claim_payment_id"):
            return [{"claim_payment_id": 31}]
        if sql.strip().startswith("SELECT claim_recovery_id"):
            return []
        if "entry_checkpoint_response" in sql and "has_subrogation_case" not in sql:
            return []
        if "payment_category_code = 'LOSS'" in sql and "SUM" in sql:
            return [{"paid_loss_amount": 400}]
        if "policy_coverage pc" in sql:
            return [{"deductible_amount": 500}]
        if "determination_status_code = 'FINAL'" in sql:
            return [{"adverse_fault_percent": 80, "fault_basis_code": "POLICE"}]
        if "was_cited_indicator" in sql:
            return [
                {
                    "driver_id": 1,
                    "was_cited_indicator": False,
                    "impairment_suspected_indicator": False,
                    "license_status_code": "VALID",
                    "on_policy": True,
                    "is_excluded_driver": False,
                }
            ]
        assert "has_subrogation_case" in sql
        return [
            {
                "has_subrogation_case": 1,
                "subrogation_case_id": 501,
                "subrogation_status_code": "OPEN",
                "has_litigation_case": 0,
                "litigation_case_id": None,
                "has_injury": 1,
                "has_police_report": 0,
                "police_report_id": None,
                "has_fault_determination": 0,
                "fault_determination_id": None,
                "has_offer": 1,
                "has_unresolved_offer": 1,
                "has_accepted_offer": 0,
                "has_loss_payment": 1,
                "has_recovery": 0,
                "has_current_reserve": 1,
                "has_siu_suspected": 0,
                "fraud_assessment_id": None,
                "fraud_outcome_code": None,
                "has_document": 1,
            }
        ]

    raw = claim_tools.get_claim_routing_signals(
        "401", "car_insurance_claims", query_rows=fake_query
    )
    payload = json.loads(raw)
    assert payload["signals"]["has_subrogation_case"] is True
    assert payload["signals"]["has_litigation_case"] is False
    assert payload["injury_ids"] == [11]
    assert payload["payment_ids"] == [31]
    assert payload["offers"][0]["offer_status_code"] == "EXTENDED"
    assert payload["insured_operators"][0]["on_policy"] is True
    assert payload["signals"]["checkpoints"] == {}
    assert payload["signals"]["paid_loss_amount"] == 400
    assert payload["signals"]["deductible_amount"] == 500
    assert payload["signals"]["adverse_fault_percent"] == 80
    assert payload["signals"]["fault_basis_code"] == "POLICE"
    assert payload["signals"]["net_recoverable_amount"] == 720


def test_incident_report_reads_police_report_and_leftover_checkpoint_is_residue():
    seen: list[str] = []

    def fake_query(sql: str):
        seen.append(sql)
        if sql.strip().startswith("SELECT claim_injury_id"):
            return []
        if "SELECT claim_offer_id, offer_status_code" in sql:
            return []
        if sql.strip().startswith("SELECT claim_payment_id"):
            return []
        if sql.strip().startswith("SELECT claim_recovery_id"):
            return []
        if "entry_checkpoint_response" in sql and "has_subrogation_case" not in sql:
            return [
                {
                    "checkpoint_key": "incident_report_number",
                    "response_value": "SPD-25-11887",
                    "response_notes": None,
                }
            ]
        if "payment_category_code = 'LOSS'" in sql and "SUM" in sql:
            return [{"paid_loss_amount": 0}]
        if "policy_coverage pc" in sql:
            return [{"deductible_amount": 0}]
        if "determination_status_code = 'FINAL'" in sql:
            return []
        if "was_cited_indicator" in sql:
            return []
        assert "has_subrogation_case" in sql
        assert "TRIM(report_number)" in sql
        assert "entry_checkpoint_response" not in sql
        return [
            {
                "has_subrogation_case": 0,
                "has_litigation_case": 0,
                "has_injury": 0,
                "has_police_report": 0,
                "has_fault_determination": 0,
                "has_incident_report_number": 1,
                "incident_report_number": "SPD-25-11887",
                "has_collect_incident_sms": 1,
                "has_offer": 0,
                "has_unresolved_offer": 0,
                "has_accepted_offer": 0,
                "has_loss_payment": 0,
                "has_recovery": 0,
                "has_current_reserve": 0,
                "has_siu_suspected": 0,
                "has_document": 0,
            }
        ]

    raw = claim_tools.get_claim_routing_signals(
        "401", "car_insurance_claims", query_rows=fake_query
    )
    payload = json.loads(raw)
    assert payload["signals"]["has_incident_report_number"] is True
    assert payload["signals"]["incident_report_number"] == "SPD-25-11887"
    assert payload["signals"]["checkpoints"]["incident_report_number"] == "SPD-25-11887"
    routing_sql = next(sql for sql in seen if "has_subrogation_case" in sql)
    assert '"iceberg-base"."car_insurance_claims".police_report' in routing_sql
    assert "checkpoint_key" not in routing_sql


def test_invalid_database_rejected():
    try:
        claim_sql.validate_ident("bad;drop", "database")
        assert False, "expected ValueError"
    except ValueError:
        pass


def test_list_adjuster_open_claims_sql_excludes_closed():
    sql = claim_sql.list_adjuster_open_claims_sql(4, "car_insurance_claims")
    assert "party_id = 4" in sql
    assert "ADJUSTER" in sql
    assert "is_current_assignment = TRUE" in sql
    assert "<> 'CLOSED'" in sql
    assert "ORDER BY c.claim_id" in sql


def test_list_adjuster_open_claims_shapes_payload():
    def fake_query(sql: str):
        return [
            {
                "claim_id": 401,
                "claim_number": "CLM-2025-000401",
                "claim_status_code": "OPEN",
                "first_name": "Alice",
                "last_name": "Ng",
            },
            {
                "claim_id": 402,
                "claim_number": "CLM-2025-000402",
                "claim_status_code": "IN_LITIGATION",
                "first_name": "Alice",
                "last_name": "Ng",
            },
            {
                "claim_id": 404,
                "claim_number": "CLM-2025-000404",
                "claim_status_code": "OPEN",
                "first_name": "Alice",
                "last_name": "Ng",
            },
        ]

    raw = claim_tools.list_adjuster_open_claims(
        "4", "car_insurance_claims", query_rows=fake_query
    )
    payload = json.loads(raw)
    assert payload["party_id"] == 4
    assert payload["adjuster_name"] == "Alice Ng"
    ids = [row["claim_id"] for row in payload["claims"]]
    assert ids == [401, 402, 404]
    assert 403 not in ids
