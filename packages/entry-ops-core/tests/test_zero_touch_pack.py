"""A new pack is SQL plus an optional local handler. Core stays free of Trino."""

from __future__ import annotations

import ast
import os
import subprocess
import sys
from pathlib import Path

from entry_ops_core.entry import build_entry_graph, pre_route_text
from entry_ops_core.graph import cel_rules
from entry_ops_core.named_catalog import execute

ROOT = Path(__file__).resolve().parents[3]
CORE_SRC = ROOT / "packages" / "entry-ops-core" / "src"


def _pack(tmp_path: Path) -> Path:
    pack = tmp_path / "packs" / "demo_widget"
    (pack / "playbook").mkdir(parents=True)
    (pack / "catalog" / "sql").mkdir(parents=True)
    (pack / "handlers").mkdir()
    (pack / "pack.yaml").write_text(
        "id: demo_widget\n"
        "entry_type: widget\n"
        "playbook: playbook/playbook.yaml\n"
        "intake:\n"
        "  spine_label: ping\n"
        "  signals_label: ping\n",
        encoding="utf-8",
    )
    (pack / "playbook" / "playbook.yaml").write_text(
        "version: 1\npriorities: []\nprobes: {}\nactions: {}\n"
        "default_action:\n  step: Hold\n  lane: REVIEW\n",
        encoding="utf-8",
    )
    (pack / "catalog" / "catalog.yaml").write_text(
        "version: 1\n"
        "database: demo\n"
        "handlers:\n"
        "  - handlers/catalog_handlers.py\n"
        "reads:\n"
        "  ping:\n"
        "    sql: sql/ping.sql\n"
        "  widget:\n"
        "    handler: widget_status\n"
        "writes: {}\n",
        encoding="utf-8",
    )
    (pack / "catalog" / "sql" / "ping.sql").write_text(
        "SELECT 1 AS ok\n",
        encoding="utf-8",
    )
    (pack / "handlers" / "catalog_handlers.py").write_text(
        "def get_handlers():\n"
        "    return {'widget_status': lambda params: '{\"ok\": true, \"widget\": true}'}\n",
        encoding="utf-8",
    )
    return pack


def test_synthetic_pack_resolves_sql_and_local_handler(tmp_path, monkeypatch):
    pack = _pack(tmp_path)
    monkeypatch.setenv("ENTRY_PACKS_ROOT", str(tmp_path / "packs"))
    monkeypatch.setenv("ENTRY_SESSION_DIR", str(tmp_path / "session"))
    catalog = pack / "catalog" / "catalog.yaml"
    sql = execute(
        op="query",
        label="ping",
        catalog_file=catalog,
        query_rows=lambda statement, params=None: [{"ok": 1}],
    )
    assert sql.get("error") != "unknown package"
    assert sql["rows"] == [{"ok": 1}]
    handler = execute(op="query", label="widget", catalog_file=catalog)
    assert handler.get("error") != "unknown package"
    assert handler["widget"] is True
    route = pre_route_text("demo_widget", "hello widget")
    assert route["needs_llm"] is True
    assert route["reason"] == "no_exemplars_for_pack"
    built = build_entry_graph("demo_widget", "widget", "1", {"spine": {}}, {"signals": {}})
    assert built["summary"]["case_exists"] is True
    assert "triangle" not in built["summary"]


def test_entry_ops_core_does_not_import_trino():
    root = str(CORE_SRC)
    code = (
        "import entry_ops_core, sys; "
        "raise SystemExit(0 if 'trino' not in sys.modules else 1)"
    )
    env = os.environ.copy()
    env["PYTHONPATH"] = root
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    completed = subprocess.run(
        [sys.executable, "-c", code],
        cwd=root,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr


def test_core_has_no_claims_database_or_claims_handler_import():
    for path in CORE_SRC.rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        assert "car_insurance_claims" not in text, path
        assert "iceberg_mcp_server_claims" not in text, path


FROZEN_NUM_KEYS = frozenset(
    {
        "rmd_shortfall_amount",
        "requested_amount",
        "documented_financial_need_amount",
        "estimated_tax_withholding_amount",
        "available_plan_loan_capacity",
        "prior_emergency_distributions_this_year",
        "estimated_loss_amount",
        "deductible_amount",
        "paid_loss_amount",
        "adverse_fault_percent",
        "net_recoverable_amount",
        "total_insured_value",
        "prior_claims_count",
        "claims_count_36m",
        "total_incurred_36m",
        "siu_score",
        "survey_age_months",
        "wind_tier",
        "year_built",
        "square_footage",
        "financial_score",
        "min_ocr_confidence",
        "sov_min_coinsurance_pct",
    }
)
FROZEN_BOOL_KEYS = frozenset(
    {
        "fnol_exists",
        "hold_or_aml_flag",
        "has_participant_self_certified",
        "requires_substantiation_audit",
        "plan_subject_to_qjsa",
        "plan_mandates_loan_exhaustion",
        "spousal_consent_verified",
        "has_active_qdro_hold",
        "is_in_flood_plain",
        "has_open_loss_past_36m",
        "inspection_completed",
        "has_underwriter",
        "has_ofac_match",
        "tax_lien_unresolved",
        "has_survey_on_file",
        "has_recent_cat_run",
        "wiring_updated",
        "has_sprinklers",
        "ocr_document_present",
        "sov_present",
        "sov_schedule_incomplete",
        "rental_worksheet_present",
        "rental_needs_review",
        "four_point_present",
        "four_point_needs_review",
        "loss_run_present",
        "loss_run_needs_review",
        "large_loss_present",
        "large_loss_needs_review",
        "tenant_roster_present",
        "tenant_roster_needs_review",
        "has_decline",
    }
)
FROZEN_STR_KEYS = frozenset(
    {
        "docket_number",
        "filed_date",
        "closed_date",
        "served_date",
        "litigation_status_code",
        "incident_report_number",
        "fault_basis_code",
        "loss_date",
        "effective_date",
        "expiration_date",
        "cancellation_date",
        "policy_status_code",
        "defense_counsel_party_id",
        "plaintiff_counsel_party_id",
        "hardship_category",
        "participant_marital_status",
        "distribution_type_code",
        "request_status_code",
        "line_of_business",
        "class_code",
        "naics_code",
        "financial_stability_tier",
        "construction_type",
        "protection_class",
        "flood_zone",
        "low_ocr_spans",
        "rental_review_detail",
        "four_point_review_detail",
        "loss_run_review_detail",
        "large_loss_review_detail",
        "tenant_roster_review_detail",
        "intake_purpose_code",
        "triage_status_code",
        "fnol_number",
        "submission_status_code",
    }
)
FROZEN_LIST_KEYS = frozenset(
    {
        "coverage_type_codes",
        "insured_operators",
        "offers",
        "hardship_reason_codes",
        "pending_court_orders",
        "roles",
    }
)
_NUM_BOOL_FREEZE_MSG = (
    "New numeric/boolean pack fields must be typed in packs/<id>/ontology/*.json "
    "(or graph.booleans), not added to cel_rules.py."
)
_STR_LIST_FREEZE_MSG = "_STR_KEYS/_LIST_KEYS are frozen; emit defaults in pack SQL or handlers."
_GRANDFATHERED_BUILDERS = {"build_claim_case", "build_fnol_case", "build_pack_case"}


def _assert_legacy_key_freeze() -> None:
    assert set(cel_rules._NUM_KEYS) <= FROZEN_NUM_KEYS, _NUM_BOOL_FREEZE_MSG
    assert set(cel_rules._BOOL_KEYS) <= FROZEN_BOOL_KEYS, _NUM_BOOL_FREEZE_MSG
    assert set(cel_rules._STR_KEYS) <= FROZEN_STR_KEYS, _STR_LIST_FREEZE_MSG
    assert set(cel_rules._LIST_KEYS) <= FROZEN_LIST_KEYS, _STR_LIST_FREEZE_MSG


def test_legacy_cel_key_sets_are_frozen():
    _assert_legacy_key_freeze()


def test_no_new_pack_specific_case_builders():
    source = (CORE_SRC / "entry_ops_core" / "graph" / "case_json.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    found = {
        node.name
        for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef)
        and node.name.startswith("build_")
        and node.name.endswith("_case")
    }
    assert found <= _GRANDFATHERED_BUILDERS
