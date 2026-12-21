"""Underwriter assignment list: current role, open files only."""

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
import sql as uw_sql
import uw_tools


def test_list_sql_filters_role_and_terminal_status():
    statement = uw_sql.list_underwriter_open_submissions_sql(14, "underwriting")
    assert "role_type_code = 'UNDERWRITER'" in statement
    assert "is_current_assignment = TRUE" in statement
    assert "r.party_id = 14" in statement
    assert "NOT IN ('DECLINED', 'QUOTED')" in statement
    assert "submission_decline" in statement
    assert '"iceberg-base"."underwriting".submission_party_role' in statement
    assert '"iceberg-base"."underwriting".person' in statement


def test_list_handler_returns_name_and_rows():
    def query_rows(sql):
        assert "party_id = 14" in sql
        return [
            {
                "submission_id": 9101,
                "line_of_business": "COMMERCIAL_PROPERTY",
                "submission_status_code": "OPEN",
                "first_name": "Riley",
                "last_name": "Cho",
            },
            {
                "submission_id": 9103,
                "line_of_business": "COMMERCIAL_PROPERTY",
                "submission_status_code": "OPEN",
                "first_name": "Riley",
                "last_name": "Cho",
            },
        ]

    payload = json.loads(
        uw_tools.list_underwriter_open_submissions("14", query_rows=query_rows)
    )
    assert payload["party_id"] == 14
    assert payload["underwriter_name"] == "Riley Cho"
    assert payload["submissions"] == [
        {
            "submission_id": 9101,
            "line_of_business": "COMMERCIAL_PROPERTY",
            "submission_status_code": "OPEN",
        },
        {
            "submission_id": 9103,
            "line_of_business": "COMMERCIAL_PROPERTY",
            "submission_status_code": "OPEN",
        },
    ]


def test_snapshot_sql_projects_current_underwriter():
    statement = uw_sql.submission_snapshot_sql(9107, "underwriting")
    assert "has_underwriter" in statement
    assert "has_decline" in statement
    assert "submission_decline" in statement
    assert "role_type_code = 'UNDERWRITER'" in statement
    assert "is_current_assignment = TRUE" in statement
    assert "s.submission_id = 9107" in statement
    assert "ocr_document_present" in statement
    assert "min_ocr_confidence" in statement
    assert "low_ocr_spans" in statement
    assert "confidence < 0.8" in statement
    assert "COALESCE(ocr.min_ocr_confidence, 1.0)" in statement
    assert "statement_of_values" in statement
    assert "Equipment Breakdown" in statement
    assert "sov_present" in statement
    assert "sov_min_coinsurance_pct" in statement
    assert "sov_schedule_incomplete" in statement
    assert "iso 4" in statement
    assert "rental_value_worksheet" in statement
    assert "rental_value_tenant" in statement
    assert "rental_needs_review" in statement
    assert "rental_review_detail" in statement
    assert "four_point_inspection" in statement
    assert "four_point_system" in statement
    assert "four_point_needs_review" in statement
    assert "no aluminum" in statement
    assert "no polybutylene" in statement
    assert "loss_run_report" in statement
    assert "loss_run_policy" in statement
    assert "loss_run_needs_review" in statement
    assert "loss run has no authorized signature" in statement
    assert "large_loss_narrative" in statement
    assert "large_loss_invoice_line" in statement
    assert "large_loss_needs_review" in statement
    assert "loss date falls in a loss run period that shows no losses" in statement
    assert "tenant_roster" in statement
    assert "tenant_roster_unit" in statement
    assert "tenant_roster_needs_review" in statement
    assert "no commercial cooking" in statement
    assert "AS STRING" not in statement
    assert "GROUP_CONCAT" not in statement
    assert "INSTR(" not in statement
    assert "unix_timestamp" not in statement
    assert "CAST(page_index AS VARCHAR)" in statement
    assert "strpos(" in statement
    assert "array_join(" in statement
    assert "date_parse(" in statement


def test_low_confidence_sql_joins_word_to_field():
    statement = uw_sql.list_low_confidence_fields_sql(9200, "underwriting", 0.7)
    assert '"iceberg-base"."underwriting".ocr_word' in statement
    assert '"iceberg-base"."underwriting".ocr_field' in statement
    assert "strpos(f.field_value, w.word_text) > 0" in statement
    assert "w.submission_id = 9200" in statement
    assert "w.confidence < 0.7" in statement


def test_low_confidence_defaults_to_review_line():
    seen = []

    def query_rows(sql):
        seen.append(sql)
        return [
            {
                "document_id": "OCR-810",
                "page_index": 0,
                "word_text": "Rostova",
                "confidence": 0.658,
                "field_path": "signatures.prepared_by",
                "field_value": "Elena Rostova",
            }
        ]

    payload = json.loads(
        uw_tools.list_low_confidence_fields(9200, query_rows=query_rows)
    )
    assert "w.confidence < 0.8" in seen[0]
    assert "w.submission_id = 9200" in seen[0]
    assert payload["min_confidence_score"] == 0.8
    assert payload["submission_id"] == 9200
    assert payload["fields"][0]["field_path"] == "signatures.prepared_by"
    assert payload["fields"][0]["confidence"] == 0.658


def test_prefixed_submission_id_fails_closed():
    try:
        uw_sql.validate_submission_id("SUB-9200")
    except ValueError as exc:
        assert "integer" in str(exc)
    else:
        raise AssertionError("SUB-9200 must not be a submission id")


def test_low_confidence_rejects_a_score_outside_0_to_1():
    payload = json.loads(
        uw_tools.list_low_confidence_fields(9200, min_confidence_score=1.5)
    )
    assert "min_confidence_score" in payload["error"]
