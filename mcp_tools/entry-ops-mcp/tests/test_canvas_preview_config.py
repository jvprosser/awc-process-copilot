"""Canvas preview mode normalization and response propagation."""

from __future__ import annotations

import hashlib
import json

from entry_ops_mcp.canvas_preview import get_canvas_preview_mode
from entry_ops_mcp.intake import record_checkpoint_and_route as intake_record_checkpoint
from entry_ops_mcp.server import (
    intake_and_route,
    record_checkpoint_and_route,
    save_entry_artifact,
)
from entry_ops_mcp.stub_store import reset_stub_state

LETTER = "Dear insured, unique-letter-body-xyz"
RUN_ID = "run-claims-401-canvas"
CONTENT_URI = "s3://awc-agent-artifacts/docs/claims/401/letter.md"


def test_default_mode_when_unset_or_blank(monkeypatch):
    monkeypatch.delenv("CANVAS_PREVIEW_MODE", raising=False)
    assert get_canvas_preview_mode() == "on_request"
    monkeypatch.setenv("CANVAS_PREVIEW_MODE", "")
    assert get_canvas_preview_mode() == "on_request"
    monkeypatch.setenv("CANVAS_PREVIEW_MODE", "   ")
    assert get_canvas_preview_mode() == "on_request"


def test_valid_modes_normalize(monkeypatch):
    monkeypatch.setenv("CANVAS_PREVIEW_MODE", "on_request")
    assert get_canvas_preview_mode() == "on_request"
    monkeypatch.setenv("CANVAS_PREVIEW_MODE", "every_revision")
    assert get_canvas_preview_mode() == "every_revision"
    monkeypatch.setenv("CANVAS_PREVIEW_MODE", "off")
    assert get_canvas_preview_mode() == "off"
    monkeypatch.setenv("CANVAS_PREVIEW_MODE", " EVERY_REVISION ")
    assert get_canvas_preview_mode() == "every_revision"


def test_invalid_modes_fail_safe(monkeypatch):
    for value in ("always", "true", "1", "${user_config.canvas_preview_mode}"):
        monkeypatch.setenv("CANVAS_PREVIEW_MODE", value)
        assert get_canvas_preview_mode() == "on_request"


def test_stub_intake_and_checkpoint_include_mode(monkeypatch, tmp_path):
    monkeypatch.setenv("TRINO_STUB_MODE", "1")
    monkeypatch.setenv("ENTRY_SESSION_DIR", str(tmp_path))
    monkeypatch.setenv("CANVAS_PREVIEW_MODE", "every_revision")
    monkeypatch.delenv("TRINO_STUB_STATE_PATH", raising=False)
    reset_stub_state()
    routed = intake_and_route("claims", "claim", "401")
    assert routed["next_step"]
    assert routed["canvas_preview_mode"] == "every_revision"
    written = record_checkpoint_and_route(
        "claims",
        "claim",
        "401",
        "subro_waiver_approved",
        "WAIVE",
        run_id="demo-401",
    )
    assert written["checkpoint_write"]["ok"] is True
    assert written["canvas_preview_mode"] == "every_revision"


def test_fixture_intake_includes_mode(monkeypatch, tmp_path):
    monkeypatch.setenv("TRINO_STUB_MODE", "0")
    monkeypatch.setenv("ENTRY_SESSION_DIR", str(tmp_path))
    monkeypatch.setenv("CANVAS_PREVIEW_MODE", "off")
    routed = intake_and_route("retirement_rollovers", "rollover", "8001")
    assert routed["validation"]["valid"] is True
    assert routed["canvas_preview_mode"] == "off"


def test_fixture_checkpoint_success_includes_mode(monkeypatch, tmp_path):
    monkeypatch.setenv("TRINO_STUB_MODE", "0")
    monkeypatch.setenv("ENTRY_SESSION_DIR", str(tmp_path))
    monkeypatch.setenv("CANVAS_PREVIEW_MODE", "off")

    def write(*_args, **_kwargs):
        return json.dumps({"ok": True, "checkpoint_id": "chk-rollover-8001"})

    written = intake_record_checkpoint(
        "retirement_rollovers",
        "rollover",
        "8001",
        "demo-8001",
        "unused_gate",
        "YES",
        write_checkpoint=write,
    )
    assert written["validation"]["valid"] is True
    assert written["checkpoint_write"]["ok"] is True
    assert written["canvas_preview_mode"] == "off"


def test_error_and_invalid_graph_omit_mode(monkeypatch, tmp_path):
    monkeypatch.setenv("ENTRY_SESSION_DIR", str(tmp_path))
    monkeypatch.setenv("CANVAS_PREVIEW_MODE", "every_revision")
    missing = intake_and_route("claims", "claim", "")
    assert missing["ok"] is False
    assert "canvas_preview_mode" not in missing
    mismatched = intake_and_route("fnol", "claim", "88")
    assert mismatched["ok"] is False
    assert "canvas_preview_mode" not in mismatched

    def query(pack_id, op, label, entry_id=None, params=None):
        if "spine" in label:
            return {"claim_id": 1}
        return {"signals": {}}

    from entry_ops_mcp.intake import intake_and_route as intake_entry

    invalid = intake_entry("claims", "claim", "1", query=query)
    assert invalid["valid"] is False
    assert "canvas_preview_mode" not in invalid
    assert "run_id" not in invalid

    monkeypatch.setenv("TRINO_STUB_MODE", "1")
    monkeypatch.delenv("TRINO_STUB_STATE_PATH", raising=False)
    reset_stub_state()
    denied = record_checkpoint_and_route(
        "claims",
        "claim",
        "401",
        "subro_waiver_approved",
        "MAYBE",
        run_id="demo-401",
    )
    assert denied["ok"] is False
    assert "canvas_preview_mode" not in denied


def _live_env(monkeypatch, tmp_path):
    monkeypatch.setenv("TRINO_STUB_MODE", "0")
    monkeypatch.setenv("CDF_STUB_MODE", "0")
    monkeypatch.setenv("TRINO_CATALOG", "iceberg-base")
    monkeypatch.setenv("ENTRY_SESSION_DIR", str(tmp_path))
    monkeypatch.setenv("CDF_DOC_GATEWAY_HOST", "cdf.example.test")
    monkeypatch.setenv("CDF_DOC_GATEWAY_PORT", "443")
    monkeypatch.setenv("CDF_DOC_GATEWAY_SCHEME", "https")
    monkeypatch.setenv("CDF_DOC_GATEWAY_TOKEN", "test-token")
    monkeypatch.setenv("ARTIFACT_BUCKET", "awc-agent-artifacts")
    monkeypatch.setenv("ARTIFACT_PREFIX", "docs")
    monkeypatch.setenv("AGENT_OPS_SCHEMA", "agent_ops")
    monkeypatch.delenv("TRINO_STUB_STATE_PATH", raising=False)


def test_save_includes_mode_on_stub_success_and_failure(monkeypatch, tmp_path):
    monkeypatch.setenv("TRINO_STUB_MODE", "1")
    monkeypatch.setenv("CDF_STUB_MODE", "1")
    monkeypatch.setenv("ENTRY_SESSION_DIR", str(tmp_path))
    monkeypatch.setenv("CANVAS_PREVIEW_MODE", "every_revision")
    reset_stub_state()
    saved = save_entry_artifact(
        "claims", "claim", "401", RUN_ID, "letter", LETTER, user_requested=True
    )
    assert saved["ok"] is True
    assert saved["canvas_preview_mode"] == "every_revision"
    failed = save_entry_artifact(
        "claims", "claim", "401", RUN_ID, "letter", LETTER, user_requested=False
    )
    assert failed["ok"] is False
    assert failed["canvas_preview_mode"] == "every_revision"


def test_save_includes_mode_on_fixture_success_and_failure(monkeypatch, tmp_path):
    monkeypatch.setenv("TRINO_STUB_MODE", "0")
    monkeypatch.setenv("ENTRY_SESSION_DIR", str(tmp_path))
    monkeypatch.setenv("CANVAS_PREVIEW_MODE", "off")
    saved = save_entry_artifact(
        "retirement_rollovers",
        "rollover",
        "8001",
        "run-rollover-8001",
        "letter",
        LETTER,
        user_requested=True,
    )
    assert saved["ok"] is True
    assert saved["fixture"] is True
    assert saved["canvas_preview_mode"] == "off"
    failed = save_entry_artifact(
        "retirement_rollovers",
        "rollover",
        "8001",
        "run-rollover-8001",
        "letter",
        LETTER,
        user_requested=False,
    )
    assert failed["ok"] is False
    assert failed["canvas_preview_mode"] == "off"


def test_save_includes_mode_on_mocked_live_success_and_failure(monkeypatch, tmp_path):
    _live_env(monkeypatch, tmp_path)
    monkeypatch.setenv("CANVAS_PREVIEW_MODE", "on_request")

    def fake_http(method, url, *, headers, body=None):
        payload = {
            "ok": True,
            "object_version_id": "v1",
            "content_uri": CONTENT_URI,
            "sha256": hashlib.sha256(body or b"").hexdigest(),
            "nifi_flowfile_uuid": "nifi-1",
        }
        return 201, json.dumps(payload).encode("utf-8")

    monkeypatch.setattr("entry_ops_mcp.document_store._http", fake_http)
    monkeypatch.setattr("entry_ops_mcp.trino_db.execute_dml", lambda _sql: "OK")
    saved = save_entry_artifact(
        "claims", "claim", "401", RUN_ID, "letter", LETTER, user_requested=True
    )
    assert saved["ok"] is True
    assert saved["canvas_preview_mode"] == "on_request"
    failed = save_entry_artifact(
        "claims", "claim", "401", RUN_ID, "letter", LETTER, user_requested=False
    )
    assert failed["ok"] is False
    assert failed["canvas_preview_mode"] == "on_request"
