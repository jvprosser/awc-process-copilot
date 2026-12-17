"""Ontology compiler: paths, legacy types, SQL, and drift."""

from __future__ import annotations

import json
from pathlib import Path

import yaml

from entry_ops_core.ontology_sync import load_ontology, ontology_path, sync_pack

ROOT = Path(__file__).resolve().parents[3]


def test_ontology_path_follows_pack_yaml():
    underwriting = ontology_path(ROOT / "packs" / "underwriting")
    assert underwriting.name == "submissions.json"
    claims = load_ontology(ROOT / "packs" / "claims")
    kinds = {spec["type"] for spec in claims["fields"].values()}
    assert "number" in kinds
    assert "string[]" in kinds
    assert "object[]" in kinds


def _loan(root: Path, *, sql: str | None = None) -> Path:
    pack = root / "loan"
    (pack / "ontology").mkdir(parents=True)
    (pack / "catalog" / "sql").mkdir(parents=True)
    (pack / "fixtures" / "get_loan_spine").mkdir(parents=True)
    (pack / "pack.yaml").write_text(
        yaml.safe_dump(
            {
                "id": "loan",
                "entry_type": "loan_application",
                "ontology": "ontology/loan.json",
                "graph": {"builder": "generic", "case_class": "Old"},
                "intake": {
                    "spine_label": "get_loan_spine",
                    "signals_label": "get_loan_routing_signals",
                },
            }
        ),
        encoding="utf-8",
    )
    (pack / "catalog" / "catalog.yaml").write_text(
        yaml.safe_dump({"version": 1, "package": "loan", "database": "loan", "reads": {}, "writes": {}}),
        encoding="utf-8",
    )
    (pack / "ontology" / "loan.json").write_text(
        json.dumps(
            {
                "schema_version": "1.1",
                "case_class": "LoanApplication",
                "sql_generation": {
                    "enabled": True,
                    "tables": {
                        "spine": {"table": "loan_application", "key_column": "loan_id"},
                        "signals": {"table": "loan_signals", "key_column": "loan_id"},
                    },
                },
                "fields": {
                    "application_status": {
                        "group": "spine",
                        "type": "string",
                        "default": "OPEN",
                        "source": "spine.application_status",
                    },
                    "requested_amount": {
                        "group": "spine",
                        "type": "number",
                        "default": 0.0,
                        "source": "spine.requested_amount",
                    },
                    "ofac_hit": {
                        "group": "signal",
                        "type": "boolean",
                        "default": False,
                        "source": "signals.ofac_hit",
                    },
                    "native_flag": {
                        "group": "signal",
                        "type": "boolean",
                        "default": False,
                        "column_is_native_boolean": True,
                        "source": "signals.native_flag",
                    },
                },
            }
        ),
        encoding="utf-8",
    )
    (pack / "fixtures" / "get_loan_spine" / "9.json").write_text(
        json.dumps({"spine": {"application_status": "CLOSED"}}),
        encoding="utf-8",
    )
    if sql is not None:
        (pack / "catalog" / "sql" / "get_loan_spine.sql").write_text(sql, encoding="utf-8")
    return pack


def test_codegen_is_varchar_safe_and_patches_fixtures(tmp_path):
    pack = _loan(tmp_path)
    result = sync_pack(pack, write=True, init_fixtures=True)
    assert result.mode == "codegen"
    spine_sql = (pack / "catalog" / "sql" / "get_loan_spine.sql").read_text(encoding="utf-8")
    signals_sql = (pack / "catalog" / "sql" / "get_loan_routing_signals.sql").read_text(encoding="utf-8")
    assert "TRY_CAST" not in spine_sql
    assert "CAST(requested_amount AS DOUBLE)" in spine_sql
    assert "TRY_CAST(ofac_hit AS BOOLEAN)" in signals_sql
    assert "IN ('true', '1', 't', 'yes', 'y')" in signals_sql
    assert "COALESCE(native_flag, FALSE)" in signals_sql
    fixture = json.loads((pack / "fixtures" / "get_loan_spine" / "9.json").read_text(encoding="utf-8"))
    assert fixture["spine"]["application_status"] == "CLOSED"
    assert fixture["spine"]["requested_amount"] == 0.0
    assert (pack / "fixtures" / "get_loan_routing_signals" / "1001.json").is_file()
    rewritten = yaml.safe_load((pack / "pack.yaml").read_text(encoding="utf-8"))
    assert rewritten["graph"]["case_class"] == "LoanApplication"
    assert rewritten["entry_type"] == "loan_application"
    assert "ofac_hit" in rewritten["graph"]["booleans"]


def test_non_identifier_is_rejected(tmp_path):
    pack = _loan(tmp_path)
    ontology = json.loads((pack / "ontology" / "loan.json").read_text(encoding="utf-8"))
    ontology["fields"]["bad-name"] = {"group": "spine", "type": "string", "source": "spine.bad-name"}
    (pack / "ontology" / "loan.json").write_text(json.dumps(ontology), encoding="utf-8")
    try:
        sync_pack(pack, write=True)
    except ValueError as exc:
        assert "identifier" in str(exc)
    else:
        raise AssertionError("expected ValueError")


def test_check_reports_drift(tmp_path):
    pack = _loan(tmp_path, sql="SELECT 1\n")
    result = sync_pack(pack, write=False)
    assert result.changed is True
    sync_pack(pack, write=True)
    assert sync_pack(pack, write=False).changed is False


def test_existing_packs_stay_in_glossary_mode():
    result = sync_pack(ROOT / "packs" / "underwriting", write=True)
    assert result.mode == "glossary"
    assert result.files == {}
    assert result.changed is False
