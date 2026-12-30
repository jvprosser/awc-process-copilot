"""Quote write computes premium from the lake snapshot."""

from __future__ import annotations

import json

import sys
from pathlib import Path

_HANDLERS = Path(__file__).resolve().parents[3] / "packs" / "underwriting" / "handlers"
sys.path.insert(0, str(_HANDLERS))
_sql = sys.modules.get("sql")
if _sql is not None and Path(getattr(_sql, "__file__", "")).resolve().parent != _HANDLERS:
    for _name in ("sql", "uw_tools", "uw_writes"):
        sys.modules.pop(_name, None)
import uw_writes
from uw_writes import PROBE_CEL

_P40 = "P40_ELIGIBLE_FOR_CLEAN_AUTO_BIND"


def _snapshot_row():
    return {
        "submission_id": 9103,
        "line_of_business": "COMMERCIAL_PROPERTY",
        "class_code": "5411",
        "total_insured_value": 1999999,
        "submission_status_code": "OPEN",
        "has_decline": False,
        "is_in_flood_plain": False,
        "inspection_completed": False,
        "flood_zone": "NONE",
        "prior_claims_count": 0,
        "has_open_loss_past_36m": False,
        "financial_stability_tier": "B",
    }


def _event(**extra):
    body = {
        "claim_id": "9103",
        "playbook_version": "2.10.0",
        "probe_id": _P40,
        "cel": PROBE_CEL[_P40],
    }
    body.update(extra)
    return json.dumps(body)


def test_quote_rejects_caller_premium():
    calls: list[str] = []
    raw = uw_writes.write_quote_issuance(
        "demo-SUB-9103-e2e",
        _event(premium_cents=1, rating_tier="Z"),
        execute_dml=lambda sql: calls.append(sql) or "Query executed successfully.",
        query_rows=lambda sql: [_snapshot_row()],
    )
    payload = json.loads(raw)
    assert "computed by the catalog" in payload["error"]
    assert calls == []


def test_quote_computes_premium_from_snapshot():
    calls: list[str] = []
    raw = uw_writes.write_quote_issuance(
        "demo-SUB-9103-e2e",
        _event(),
        execute_dml=lambda sql: calls.append(sql) or "Query executed successfully.",
        query_rows=lambda sql: [_snapshot_row()],
    )
    payload = json.loads(raw)
    assert payload["ok"] is True
    assert payload["rating_tier"] == "B"
    assert payload["premium_cents"] == 499999
    assert payload["table"] == "quote_issuance"
    assert payload["audit_table"] == "agent_run_audit"
    assert len(calls) == 2
    assert "499999" in calls[0]
    assert ", 9103," in calls[0]
    assert "'9103'" in calls[1]
    assert "2.10.0" in calls[1]
    assert "P40_ELIGIBLE_FOR_CLEAN_AUTO_BIND" in calls[1]
    assert "financial_score >= 680" in calls[1]
    assert "1999999" in calls[1]


def _decline_event(**extra):
    body = {
        "claim_id": "9103",
        "reason_code": "OUT_OF_APPETITE",
        "playbook_version": "2.10.0",
        "probe_id": "P00_PROHIBITED_CLASS_CODE",
        "cel": PROBE_CEL["P00_PROHIBITED_CLASS_CODE"],
    }
    body.update(extra)
    return json.dumps(body)


def test_decline_sets_status_declined():
    calls: list[str] = []
    raw = uw_writes.write_submission_decline(
        "demo-SUB-9100-e2e",
        _decline_event(),
        execute_dml=lambda sql: calls.append(sql) or "Query executed successfully.",
        query_rows=lambda sql: [_snapshot_row()],
    )
    payload = json.loads(raw)
    assert payload["ok"] is True
    assert payload["table"] == "submission_decline"
    assert len(calls) == 3
    assert "INSERT INTO" in calls[0]
    assert "submission_decline" in calls[0]
    assert "UPDATE" in calls[1]
    assert "submission_status_code = 'DECLINED'" in calls[1]
    assert "submissions" in calls[1]
    assert "agent_run_audit" in calls[2]


def test_decline_rejects_existing_decline_row():
    calls: list[str] = []
    row = _snapshot_row()
    row["has_decline"] = True
    raw = uw_writes.write_submission_decline(
        "demo-SUB-9100-e2e",
        _decline_event(),
        execute_dml=lambda sql: calls.append(sql) or "Query executed successfully.",
        query_rows=lambda sql: [row],
    )
    payload = json.loads(raw)
    assert payload["error"] == "submission is already declined"
    assert calls == []


def test_decline_rejects_declined_status():
    calls: list[str] = []
    row = _snapshot_row()
    row["submission_status_code"] = "DECLINED"
    raw = uw_writes.write_submission_decline(
        "demo-SUB-9100-e2e",
        _decline_event(),
        execute_dml=lambda sql: calls.append(sql) or "Query executed successfully.",
        query_rows=lambda sql: [row],
    )
    payload = json.loads(raw)
    assert payload["error"] == "submission is already declined"
    assert calls == []


def test_decline_rejects_invented_reason():
    raw = uw_writes.write_submission_decline(
        "demo-SUB-9100-e2e",
        json.dumps(
            {
                "claim_id": "9100",
                "reason_code": "TOO_RISKY",
                "playbook_version": "2.10.0",
                "probe_id": "P00_PROHIBITED_CLASS_CODE",
                "cel": PROBE_CEL["P00_PROHIBITED_CLASS_CODE"],
            }
        ),
        execute_dml=lambda sql: "Query executed successfully.",
        query_rows=lambda sql: [_snapshot_row()],
    )
    payload = json.loads(raw)
    assert payload["error"] == "reason_code must be OUT_OF_APPETITE"


def test_enrichment_rejects_other_provider():
    raw = uw_writes.write_data_enrichment_request(
        "demo-SUB-9101-e2e",
        json.dumps(
            {
                "claim_id": "9101",
                "provider_type": "CREDIT",
                "playbook_version": "2.10.0",
                "probe_id": "P20_HIGH_TIV_REQUIRES_RISK_ENGINEERING",
                "cel": PROBE_CEL["P20_HIGH_TIV_REQUIRES_RISK_ENGINEERING"],
            }
        ),
        execute_dml=lambda sql: "Query executed successfully.",
        query_rows=lambda sql: [_snapshot_row()],
    )
    payload = json.loads(raw)
    assert payload["error"] == "provider_type must be INSPECTION"


def test_enrichment_writes_audit_only():
    calls: list[str] = []
    raw = uw_writes.write_data_enrichment_request(
        "demo-SUB-9101-e2e",
        json.dumps(
            {
                "claim_id": "9101",
                "provider_type": "INSPECTION",
                "playbook_version": "2.10.0",
                "probe_id": "P20_HIGH_TIV_REQUIRES_RISK_ENGINEERING",
                "cel": PROBE_CEL["P20_HIGH_TIV_REQUIRES_RISK_ENGINEERING"],
            }
        ),
        execute_dml=lambda sql: calls.append(sql) or "Query executed successfully.",
        query_rows=lambda sql: [_snapshot_row()],
    )
    payload = json.loads(raw)
    assert payload["ok"] is True
    assert payload["table"] == "agent_run_audit"
    assert payload["audit_table"] == "agent_run_audit"
    assert payload["database"] == "agent_ops"
    assert payload["work_item_kind"] == "data_enrichment_request"
    assert payload["provider_type"] == "INSPECTION"
    assert len(calls) == 1
    assert "agent_run_audit" in calls[0]
    assert "data_enrichment_request" in calls[0]
    assert "INSERT INTO" in calls[0]
    assert ".data_enrichment_request" not in calls[0]


def test_referral_writes_audit_only():
    calls: list[str] = []
    raw = uw_writes.write_referral_queue(
        "demo-SUB-9104-e2e",
        json.dumps(
            {
                "claim_id": "9104",
                "playbook_version": "2.10.0",
                "probe_id": "P30_HIGH_VALUE_OR_NON_STANDARD_CONSTRUCTION",
                "cel": PROBE_CEL["P30_HIGH_VALUE_OR_NON_STANDARD_CONSTRUCTION"],
            }
        ),
        execute_dml=lambda sql: calls.append(sql) or "Query executed successfully.",
        query_rows=lambda sql: [_snapshot_row()],
    )
    payload = json.loads(raw)
    assert payload["ok"] is True
    assert payload["table"] == "agent_run_audit"
    assert payload["audit_table"] == "agent_run_audit"
    assert payload["database"] == "agent_ops"
    assert payload["work_item_kind"] == "referral_queue"
    assert payload["queue_code"] == "SENIOR_UW"
    assert len(calls) == 1
    assert "agent_run_audit" in calls[0]
    assert "referral_queue" in calls[0]
    assert ".referral_queue" not in calls[0]
