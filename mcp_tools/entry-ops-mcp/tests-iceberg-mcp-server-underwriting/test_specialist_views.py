"""Specialist reads project existing underwriting tables. No CREATE VIEW."""

from __future__ import annotations

import json
from pathlib import Path

from entry_ops_core.named_catalog import execute
import sys

_HANDLERS = Path(__file__).resolve().parents[3] / "packs" / "underwriting" / "handlers"
sys.path.insert(0, str(_HANDLERS))
_sql = sys.modules.get("sql")
if _sql is not None and Path(getattr(_sql, "__file__", "")).resolve().parent != _HANDLERS:
    for _name in ("sql", "uw_tools", "uw_writes"):
        sys.modules.pop(_name, None)
from uw_tools import (
    get_intake_view,
    get_rating_view,
    get_risk_engineering_view,
)


def _rows(sql: str) -> list[dict]:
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
                "naics_code": "541110",
                "class_code": "5411",
                "line_of_business": "COMMERCIAL_PROPERTY",
                "total_insured_value": 12000000,
                "has_survey_on_file": False,
                "wind_tier": 1,
                "financial_score": 700,
                "claims_count_36m": 0,
                "construction_type": "MASONRY",
                "flood_zone": "NONE",
            }
        ]
    return [
        {
            "submission_id": "9100",
            "submission_number": "SUB-9100",
            "producer_id": "PRD-100",
            "applicant_tax_id": "91-0910000",
            "submission_status_code": "OPEN",
        }
    ]


def test_specialist_views_quote_existing_tables(monkeypatch):
    monkeypatch.delenv("TRINO_CATALOG", raising=False)
    seen: list[str] = []

    def query_rows(sql: str) -> list[dict]:
        seen.append(sql)
        return _rows(sql)

    intake = json.loads(get_intake_view("9100", "underwriting", query_rows=query_rows))
    risk = json.loads(get_risk_engineering_view("9100", "underwriting", query_rows=query_rows))
    rating = json.loads(get_rating_view("9100", "underwriting", query_rows=query_rows))
    assert intake["intake"]["producer_id"] == "PRD-100"
    assert intake["intake"]["naics_code"] == "541110"
    assert intake["intake"]["has_survey_on_file"] is False
    assert intake["intake"]["decline_id"] == "dd12013a06e96763"
    assert intake["intake"]["reason_code"] == "OUT_OF_APPETITE"
    assert risk["risk_engineering"]["total_insured_value"] == 12000000
    assert risk["risk_engineering"]["wind_tier"] == 1
    assert rating["rating"]["financial_score"] == 700
    assert seen
    for statement in seen:
        assert '"iceberg-base"."underwriting".' in statement
        assert "CREATE VIEW" not in statement.upper()


def test_specialist_views_fail_closed():
    bad = json.loads(get_intake_view("drop table", "underwriting", query_rows=lambda _sql: []))
    assert "error" in bad
    missing = json.loads(get_rating_view("9100", "underwriting", query_rows=lambda _sql: []))
    assert "not found" in missing["error"]
    catalog_file = (
        Path(__file__).resolve().parents[3] / "packs" / "underwriting" / "catalog" / "catalog.yaml"
    )
    payload = execute(
        op="query",
        label="get_risk_engineering_view",
        params={},
        catalog_file=catalog_file,
    )
    assert payload["missing"] == ["claim_id"]


def test_catalog_lists_specialist_views():
    catalog_file = (
        Path(__file__).resolve().parents[3] / "packs" / "underwriting" / "catalog" / "catalog.yaml"
    )
    listed = execute(op="list", catalog_file=catalog_file)
    reads = {row["label"] for row in listed["reads"]}
    assert {
        "get_intake_view",
        "get_risk_engineering_view",
        "get_rating_view",
        "get_senior_uw_referral_context",
    } <= reads
