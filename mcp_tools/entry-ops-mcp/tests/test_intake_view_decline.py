"""get_intake_view returns the latest decline row for letter facts."""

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
from uw_tools import get_intake_view


def test_get_intake_view_returns_decline_id_and_reason_code():
    def query_rows(sql: str):
        if "ORDER BY created_at DESC" in sql:
            return [
                {
                    "decline_id": "dd12013a06e96763",
                    "reason_code": "OUT_OF_APPETITE",
                    "run_id": "run-underwriting-9100-cdec6a58",
                    "created_at": "2026-12-18 18:26:32.814000",
                }
            ]
        if "has_ofac_match" in sql:
            return [
                {
                    "submission_id": "9100",
                    "naics_code": "325120",
                    "class_code": "4812",
                    "line_of_business": "COMMERCIAL_PROPERTY",
                    "submission_status_code": "DECLINED",
                    "has_underwriter": True,
                    "has_ofac_match": False,
                    "claims_count_36m": 0,
                    "total_incurred_36m": 0,
                    "has_open_loss_past_36m": False,
                    "inspection_completed": True,
                    "has_survey_on_file": True,
                }
            ]
        return [
            {
                "submission_id": "9100",
                "submission_number": "SUB-9100",
                "producer_id": "PRD-100",
                "applicant_tax_id": "91-0910000",
                "submission_status_code": "DECLINED",
            }
        ]

    payload = json.loads(get_intake_view("9100", "underwriting", query_rows=query_rows))
    assert payload["intake"]["decline_id"] == "dd12013a06e96763"
    assert payload["intake"]["reason_code"] == "OUT_OF_APPETITE"
    assert payload["intake"]["producer_id"] == "PRD-100"


def test_stub_get_intake_view_9100_includes_decline_fields(monkeypatch):
    monkeypatch.setenv("TRINO_STUB_MODE", "1")
    from named_catalog_mcp.server import run_named_query

    payload = run_named_query(
        "underwriting",
        "query",
        "get_intake_view",
        entry_id="9100",
    )
    assert payload["intake"]["decline_id"] == "dd12013a06e96763"
    assert payload["intake"]["reason_code"] == "OUT_OF_APPETITE"
    assert payload["intake"]["producer_id"] == "PRD-100"
