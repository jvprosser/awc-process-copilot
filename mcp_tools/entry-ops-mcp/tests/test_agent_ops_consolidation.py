"""Shared agent_ops isolation, pack_id guards, and URI/schema checks."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from entry_ops_core.named_catalog import execute
from entry_ops_mcp.audit_writer import get_handlers
from entry_ops_mcp.checkpoint_writer import latest_checkpoint_sql, record_checkpoint_input
from entry_ops_mcp.document_store import validate_content_uri
from entry_ops_mcp.precedent import _curated_sql, _live_sql
from entry_ops_mcp.sql_utils import get_agent_ops_schema
from entry_ops_mcp.stub_store import get_latest_checkpoints, reset_stub_state

ROOT = Path(__file__).resolve().parents[3]
CLAIMS_CATALOG = ROOT / "packs" / "claims" / "catalog" / "catalog.yaml"


def test_agent_ops_schema_override_and_fail_closed(monkeypatch):
    monkeypatch.delenv("AGENT_OPS_SCHEMA", raising=False)
    assert get_agent_ops_schema() == "agent_ops"
    monkeypatch.setenv("AGENT_OPS_SCHEMA", "ops_alt")
    assert get_agent_ops_schema() == "ops_alt"
    monkeypatch.setenv("AGENT_OPS_SCHEMA", "agent-ops")
    with pytest.raises(ValueError, match="Invalid schema"):
        get_agent_ops_schema()


def test_s3_and_s3a_uris_are_accepted(monkeypatch):
    monkeypatch.setenv("ARTIFACT_BUCKET", "awc-agent-artifacts")
    monkeypatch.setenv("ARTIFACT_PREFIX", "docs")
    assert validate_content_uri("s3://awc-agent-artifacts/docs/claims/401/letter.md")
    assert validate_content_uri("s3a://awc-agent-artifacts/docs/claims/401/letter.md")
    with pytest.raises(ValueError, match="content_uri"):
        validate_content_uri("s3://other-bucket/docs/claims/401/letter.md")


def test_cdf_stub_mode_stays_independent(monkeypatch):
    from entry_ops_mcp.stub_store import is_cdf_stub_mode, is_stub_mode

    monkeypatch.setenv("TRINO_STUB_MODE", "1")
    monkeypatch.setenv("CDF_STUB_MODE", "0")
    assert is_stub_mode() is True
    assert is_cdf_stub_mode() is False
    monkeypatch.setenv("TRINO_STUB_MODE", "0")
    monkeypatch.setenv("CDF_STUB_MODE", "1")
    assert is_stub_mode() is False
    assert is_cdf_stub_mode() is True


def test_latest_checkpoint_sql_filters_pack_and_returns_notes():
    sql = latest_checkpoint_sql("claims", "401")
    assert '"iceberg-base"."agent_ops".entry_checkpoint_response' in sql
    assert "pack_id = 'claims'" in sql
    assert "entry_id = '401'" in sql
    assert "response_notes" in sql


def test_parent_override_lookup_targets_agent_ops(monkeypatch):
    monkeypatch.setenv("TRINO_STUB_MODE", "0")
    seen: list[str] = []

    def lookup(sql: str):
        seen.append(sql)
        return [{"response_value": "PURSUE"}]

    raw = record_checkpoint_input(
        "demo-401",
        "401",
        "subro_override_reason",
        "repeat carrier",
        "claims",
        "car_insurance_claims",
        "repeat carrier",
        "REPEAT_ADVERSE_CARRIER",
        execute_dml=lambda _sql: "OK",
        query_rows=lookup,
    )
    assert json.loads(raw)["ok"] is True
    parent_sql = next(sql for sql in seen if "subro_waiver_approved" in sql)
    assert '"iceberg-base"."agent_ops".entry_checkpoint_response' in parent_sql
    assert "pack_id = 'claims'" in parent_sql
    assert "entry_id = '401'" in parent_sql
    assert "checkpoint_key = 'subro_waiver_approved'" in parent_sql


def test_audit_handlers_use_pack_id_not_database(monkeypatch):
    monkeypatch.setenv("TRINO_STUB_MODE", "0")
    sqls: list[str] = []

    def fake_dml(sql, params=None):
        sqls.append(sql)
        return "OK"

    monkeypatch.setattr("entry_ops_mcp.trino_db.execute_dml", fake_dml)
    handlers = get_handlers()
    params = {
        "run_id": "demo-401",
        "pack_id": "claims",
        "database": "car_insurance_claims",
        "evidence_json": {"entry_id": "401", "evidence_type": "WORKER_OUTPUT"},
    }
    evidence = json.loads(handlers["append_agent_audit_evidence"](params))
    assert evidence["ok"] is True
    assert evidence["pack_id"] == "claims"
    assert "'claims'" in sqls[0]
    assert "car_insurance_claims" not in sqls[0]

    promote = json.loads(handlers["promote_audit_run"](params))
    assert promote["ok"] is True
    assert promote["pack_id"] == "claims"

    abandon = json.loads(handlers["abandon_agent_audit_run"](params))
    assert abandon["ok"] is True
    deletes = [sql for sql in sqls if sql.startswith("DELETE FROM")]
    assert deletes
    assert all("pack_id = 'claims'" in sql for sql in deletes)
    assert all("car_insurance_claims" not in sql for sql in deletes)

    missing = json.loads(
        handlers["append_agent_audit_evidence"](
            {"run_id": "demo-401", "database": "car_insurance_claims", "evidence_json": {}}
        )
    )
    assert missing["ok"] is False


def test_named_catalog_audit_labels_keep_claims_pack_id(monkeypatch):
    monkeypatch.setenv("TRINO_STUB_MODE", "0")
    sqls: list[str] = []

    def fake_dml(sql, params=None):
        sqls.append(sql)
        return "OK"

    monkeypatch.setattr("entry_ops_mcp.trino_db.execute_dml", fake_dml)
    evidence = execute(
        op="write",
        label="append_agent_audit_evidence",
        params={
            "run_id": "demo-401",
            "evidence_json": json.dumps({"entry_id": "401", "evidence_type": "WORKER_OUTPUT"}),
        },
        catalog_file=CLAIMS_CATALOG,
    )
    assert evidence.get("ok") is True
    assert evidence["pack_id"] == "claims"
    assert "'claims'" in sqls[0]
    assert "car_insurance_claims" not in sqls[0]

    promote = execute(
        op="write",
        label="promote_audit_run",
        params={"run_id": "demo-401"},
        catalog_file=CLAIMS_CATALOG,
    )
    assert promote.get("ok") is True
    assert promote["pack_id"] == "claims"

    abandon = execute(
        op="write",
        label="abandon_agent_audit_run",
        params={"run_id": "demo-401"},
        catalog_file=CLAIMS_CATALOG,
    )
    assert abandon.get("ok") is True
    deletes = [sql for sql in sqls if sql.startswith("DELETE FROM")]
    assert deletes
    assert all("pack_id = 'claims'" in sql for sql in deletes)
    assert all("car_insurance_claims" not in sql for sql in deletes)


def test_precedent_sql_filters_pack_id():
    curated = _curated_sql("agent_ops", "claims", "subro_waiver_approved")
    live = _live_sql("agent_ops", "claims", "subro_waiver_approved", ["subro_override_reason"], 3)
    assert '"iceberg-base"."agent_ops".checkpoint_precedent' in curated
    assert "pack_id = 'claims'" in curated
    assert live.count("pack_id = 'claims'") >= 2
    assert '"iceberg-base"."agent_ops".entry_checkpoint_response' in live


def test_voice_and_claims_stub_checkpoints_stay_isolated(monkeypatch, tmp_path):
    monkeypatch.setenv("TRINO_STUB_MODE", "1")
    monkeypatch.setenv("ENTRY_SESSION_DIR", str(tmp_path))
    reset_stub_state()
    claims = json.loads(
        record_checkpoint_input(
            "demo-claims-89",
            "89",
            "subro_waiver_approved",
            "PURSUE",
            "claims",
        )
    )
    voice = json.loads(
        record_checkpoint_input(
            "demo-voice-89",
            "89",
            "caller_safe_and_injuries",
            "NO_INJURY",
            "fnol_voice",
        )
    )
    assert claims["ok"] is True
    assert voice["ok"] is True
    assert get_latest_checkpoints("claims", "89") == {"subro_waiver_approved": "PURSUE"}
    assert get_latest_checkpoints("fnol_voice", "89") == {"caller_safe_and_injuries": "NO_INJURY"}
    reset_stub_state()


def test_convert_entry_ids_differ_by_pack(monkeypatch):
    monkeypatch.setenv("TRINO_STUB_MODE", "0")
    sys.path.insert(0, str(ROOT / "packs" / "fnol" / "handlers"))
    import fnol_writes

    dml_sql: list[str] = []

    def qr(sql: str):
        if "policy_coverage" in sql:
            return [{"policy_coverage_id": 3088, "deductible_amount": 1000}]
        if "policy_party_role" in sql:
            return [{"party_id": 15}]
        return [
            {
                "fnol_id": 88,
                "claim_id": None,
                "policy_id": 1088,
                "insurable_object_id": 288,
                "loss_event_id": 388,
                "estimated_loss_amount": 450,
                "triage_status_code": "OPEN",
            }
        ]

    payload = json.loads(
        fnol_writes.convert_fnol_to_claim(
            "demo-fnol-88-convert",
            json.dumps({"fnol_id": "88", "next_step": "ConvertFnolToClaim"}),
            "car_insurance_claims",
            query_rows=qr,
            execute_dml=lambda sql: dml_sql.append(sql) or "ok",
        )
    )
    assert payload["ok"] is True
    audit = next(sql for sql in dml_sql if "agent_run_audit" in sql)
    assert "'fnol'" in audit
    assert "'80088'" in audit

    sys.path.insert(0, str(ROOT / "packs" / "fnol_voice" / "handlers"))
    import voice_fnol

    voice_sql: list[str] = []

    def voice_qr(sql: str):
        return [
            {
                "fnol_id": 89,
                "claim_id": None,
                "policy_id": 1089,
                "insurable_object_id": 289,
                "loss_event_id": 389,
                "estimated_loss_amount": 1800,
            }
        ]

    monkeypatch.setattr(voice_fnol, "_query", lambda: voice_qr)
    monkeypatch.setattr(voice_fnol, "_dml", lambda: (lambda sql: voice_sql.append(sql) or "ok"))
    converted = json.loads(
        voice_fnol.convert_fnol_to_claim(
            {
                "run_id": "demo-voice-89-convert",
                "database": "car_insurance_claims",
                "pack_id": "fnol_voice",
                "event_json": {"fnol_id": 89, "next_step": "ConvertFnolToClaim"},
            }
        )
    )
    assert converted["ok"] is True
    voice_audit = next(sql for sql in voice_sql if "agent_run_audit" in sql)
    assert "'fnol_voice'" in voice_audit
    assert "'89'" in voice_audit
    assert "'80089'" not in voice_audit


def test_voice_intake_complete_reads_agent_ops():
    sys.path.insert(0, str(ROOT / "packs" / "fnol_voice" / "handlers"))
    import voice_fnol

    sql = voice_fnol._signals_sql(89, "car_insurance_claims", "fnol_voice")
    assert '"iceberg-base"."agent_ops".agent_run_audit' in sql
    assert "pack_id = 'fnol_voice'" in sql
    assert "entry_id = '89'" in sql
    assert sql.count("agent_run_audit") == 1
