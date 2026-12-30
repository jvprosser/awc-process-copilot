"""Table-scoped precedent store: fail closed, quote-aware DML, and review privacy."""

from __future__ import annotations

import base64
import inspect
import json
import sys
import types
from pathlib import Path

import pytest

from pack_authoring_mcp.precedent_store import (
    _caller_jwt_sub,
    _execute_precedent_dml,
    list_precedent_candidates,
    review_precedent,
    sync_precedent_candidates,
)
from pack_authoring_mcp.trino_readonly import introspect, query_rows, session_user
from pack_authoring_mcp import server

REPO = next(path for path in Path(__file__).resolve().parents if (path / "packs" / "claims" / "pack.yaml").is_file())
TABLE = '"iceberg-base"."agent_ops".checkpoint_precedent'
PID = "abcdabcdabcdabcd"


def _jwt(sub: str = "policy-lead") -> str:
    header = base64.urlsafe_b64encode(b'{"alg":"none"}').decode("ascii").rstrip("=")
    payload = base64.urlsafe_b64encode(json.dumps({"sub": sub}).encode("utf-8")).decode("ascii").rstrip("=")
    return f"{header}.{payload}.sig"


def _jwt_claims(claims: dict) -> str:
    header = base64.urlsafe_b64encode(b'{"alg":"none"}').decode("ascii").rstrip("=")
    payload = base64.urlsafe_b64encode(json.dumps(claims).encode("utf-8")).decode("ascii").rstrip("=")
    return f"{header}.{payload}.sig"


def _live(monkeypatch, *, jwt: str | None = None) -> None:
    monkeypatch.delenv("TRINO_STUB_MODE", raising=False)
    monkeypatch.delenv("TRINO_JWT", raising=False)
    monkeypatch.delenv("TRINO_USER", raising=False)
    monkeypatch.setenv("TRINO_HOST", "trino.example")
    monkeypatch.setenv("KNOX_JWT", jwt or _jwt())
    monkeypatch.setenv("TRINO_CATALOG", "iceberg-base")


def _install_fake_trino(monkeypatch, connect):
    trino = types.ModuleType("trino")
    dbapi = types.ModuleType("trino.dbapi")
    auth = types.ModuleType("trino.auth")

    class JWTAuthentication:
        def __init__(self, token: str):
            self.token = token

    dbapi.connect = connect
    auth.JWTAuthentication = JWTAuthentication
    trino.dbapi = dbapi
    trino.auth = auth
    monkeypatch.setitem(sys.modules, "trino", trino)
    monkeypatch.setitem(sys.modules, "trino.dbapi", dbapi)
    monkeypatch.setitem(sys.modules, "trino.auth", auth)


def test_query_rows_rejects_writes_and_fails_closed(monkeypatch):
    for sql in (
        "INSERT INTO t VALUES (1)",
        "UPDATE t SET a = 1",
        "DELETE FROM t",
        "SELECT 1; SELECT 2",
    ):
        with pytest.raises(ValueError):
            query_rows(sql)

    monkeypatch.setenv("TRINO_STUB_MODE", "1")
    monkeypatch.setenv("TRINO_HOST", "trino.example")
    monkeypatch.setenv("KNOX_JWT", "token")
    with pytest.raises(RuntimeError, match="TRINO_STUB_MODE"):
        query_rows("SELECT 1")

    monkeypatch.delenv("TRINO_STUB_MODE", raising=False)
    monkeypatch.delenv("TRINO_HOST", raising=False)
    monkeypatch.setenv("KNOX_JWT", "token")
    with pytest.raises(RuntimeError, match="not configured"):
        query_rows("SELECT 1")

    monkeypatch.setenv("TRINO_HOST", "trino.example")
    monkeypatch.delenv("KNOX_JWT", raising=False)
    monkeypatch.delenv("TRINO_JWT", raising=False)
    with pytest.raises(RuntimeError, match="not configured"):
        query_rows("SELECT 1")


def test_query_rows_accepts_knox_jwt_alone(monkeypatch):
    _live(monkeypatch)
    seen = {}

    class Cursor:
        description = [("Checkpoint_Key",), ("Entry_Id",)]

        def execute(self, sql):
            seen["sql"] = sql

        def fetchall(self):
            return [("subro_waiver_approved", "401")]

    class Conn:
        def cursor(self):
            return Cursor()

        def close(self):
            seen["closed"] = True

    def connect(**kwargs):
        seen["auth"] = kwargs["auth"].token
        seen["user"] = kwargs["user"]
        return Conn()

    _install_fake_trino(monkeypatch, connect)
    rows = query_rows("SELECT checkpoint_key, entry_id FROM t")
    assert rows == [{"checkpoint_key": "subro_waiver_approved", "entry_id": "401"}]
    assert seen["auth"] == _jwt()
    assert seen["user"] == "policy-lead"
    assert seen["closed"] is True


def _capture_connect(seen):
    class Cursor:
        description = [("ok",)]

        def execute(self, sql):
            seen["sql"] = sql

        def fetchall(self):
            return [("1",)]

        def fetchmany(self, _n):
            return [("ok",)]

    class Conn:
        def cursor(self):
            return Cursor()

        def commit(self):
            return None

        def close(self):
            return None

    def connect(**kwargs):
        seen["user"] = kwargs["user"]
        return Conn()

    return connect


def test_session_user_uses_jwt_principal(monkeypatch):
    _live(monkeypatch, jwt=_jwt("jprosser"))
    seen = {}
    _install_fake_trino(monkeypatch, _capture_connect(seen))

    query_rows("SELECT 1")
    assert seen["user"] == "jprosser"

    seen.clear()
    result = introspect("car_insurance_claims")
    assert result["ok"] is True
    assert seen["user"] == "jprosser"

    seen.clear()
    sql = f"UPDATE {TABLE} SET status = 'APPROVED' WHERE precedent_id = '{PID}'"
    assert _execute_precedent_dml(sql, TABLE) == "ok"
    assert seen["user"] == "jprosser"


def test_session_user_falls_back_to_preferred_username(monkeypatch):
    token = _jwt_claims({"preferred_username": "jprosser"})
    _live(monkeypatch, jwt=token)
    assert session_user(token) == "jprosser"
    with pytest.raises(RuntimeError, match="JWT sub is missing"):
        _caller_jwt_sub()


def test_session_user_honors_explicit_override(monkeypatch):
    _live(monkeypatch, jwt=_jwt("jprosser"))
    monkeypatch.setenv("TRINO_USER", "override_user")
    seen = {}
    _install_fake_trino(monkeypatch, _capture_connect(seen))
    query_rows("SELECT 1")
    assert seen["user"] == "override_user"
    assert session_user(_jwt("jprosser")) == "override_user"


def test_session_user_fails_closed_without_principal(monkeypatch):
    token = _jwt_claims({"aud": "trino"})
    _live(monkeypatch, jwt=token)
    with pytest.raises(RuntimeError, match="no principal"):
        session_user(token)
    with pytest.raises(RuntimeError, match="no principal"):
        query_rows("SELECT 1")


def test_no_awc_fallback_in_pack_authoring_src():
    src = REPO / "mcp_tools" / "pack-authoring-mcp" / "src"
    hits = []
    for path in src.rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        if '"awc"' in text or "'awc'" in text:
            hits.append(str(path.relative_to(REPO)))
    assert hits == []


def test_dml_guard_allows_quoted_punctuation_and_rejects_escapes(monkeypatch):
    _live(monkeypatch)
    executed = []

    class Cursor:
        def execute(self, sql):
            executed.append(sql)

    class Conn:
        def cursor(self):
            return Cursor()

        def commit(self):
            return None

        def close(self):
            return None

    _install_fake_trino(monkeypatch, lambda **kwargs: Conn())
    allowed = (
        f"UPDATE {TABLE} SET summary_text = 'Waive -- carrier in receivership; verify notice' "
        f"WHERE precedent_id = '{PID}'"
    )
    assert _execute_precedent_dml(allowed, TABLE) == "ok"
    assert executed == [allowed]

    rejected = [
        f"UPDATE {TABLE} SET summary_text = 'unclosed WHERE precedent_id = '{PID}'",
        f"UPDATE {TABLE} SET summary_text = 'ok' -- comment\nWHERE precedent_id = '{PID}'",
        f"UPDATE {TABLE} SET summary_text = 'ok' /* hide */ WHERE precedent_id = '{PID}'",
        f"UPDATE {TABLE} SET summary_text = 'ok'; UPDATE {TABLE} SET status = 'APPROVED'",
        f"DELETE FROM {TABLE} WHERE precedent_id = '{PID}'",
        f"DROP TABLE {TABLE}",
        f"ALTER TABLE {TABLE} ADD COLUMN x varchar",
        f"MERGE INTO {TABLE} USING t ON true WHEN MATCHED THEN UPDATE SET status = 'APPROVED'",
        f"UPDATE {TABLE} SET summary_text = ' WHERE 1=1'",
        'UPDATE "iceberg-base"."agent_ops".entry_checkpoint_response SET response_notes = \'x\' WHERE entry_id = \'1\'',
    ]
    for sql in rejected:
        with pytest.raises(ValueError):
            _execute_precedent_dml(sql, TABLE)


def test_knox_jwt_sub_is_authoritative(monkeypatch):
    _live(monkeypatch, jwt=_jwt("ranger-lead"))
    assert _caller_jwt_sub() == "ranger-lead"


def test_underwriting_short_circuits_without_trino(monkeypatch):
    monkeypatch.setenv("TRINO_STUB_MODE", "1")
    monkeypatch.delenv("TRINO_HOST", raising=False)
    monkeypatch.delenv("KNOX_JWT", raising=False)

    def boom(*_args, **_kwargs):
        raise AssertionError("Trino must not open for an empty taxonomy")

    monkeypatch.setattr("pack_authoring_mcp.precedent_store.query_rows", boom)
    listed = list_precedent_candidates("underwriting")
    synced = sync_precedent_candidates("underwriting")
    assert listed == {
        "ok": True,
        "pack_id": "underwriting",
        "schema": "agent_ops",
        "candidates": [],
        "existing_precedents": [],
    }
    assert synced["ok"] is True
    assert synced["statements_executed"] == 0
    assert synced["candidates"] == []


def test_fixture_pack_fails_closed():
    listed = list_precedent_candidates("retirement_rollovers")
    synced = sync_precedent_candidates("retirement_rollovers")
    reviewed = review_precedent("retirement_rollovers", PID, "APPROVED")
    assert listed["ok"] is False
    assert synced["ok"] is False
    assert reviewed["ok"] is False
    assert "fixture" in listed["error"]


def test_playbook_loads_as_dict_not_pack_id(monkeypatch):
    def boom(*_args, **_kwargs):
        raise AssertionError("resolve_pack must not run")

    monkeypatch.setattr("entry_ops_core.entry.resolve_pack", boom)
    listed = list_precedent_candidates("underwriting")
    assert listed["ok"] is True


def _claim_rows():
    rows = []
    for idx, entry in enumerate(("411", "412", "413"), start=1):
        rows.append(
            {
                "checkpoint_id": f"chk-{idx}",
                "entry_id": entry,
                "checkpoint_key": "subro_waiver_approved",
                "response_value": "PURSUE",
                "response_notes": "secret note",
                "reason_code": "REPEAT_ADVERSE_CARRIER",
                "created_at": f"2026-12-1{idx}T18:00:00Z",
                "responded_by": "adjuster-1",
            }
        )
    return rows


def test_list_hides_raw_fields_and_sync_writes(monkeypatch):
    _live(monkeypatch)
    existing = [
        {
            "precedent_id": "ffffffffffffffff",
            "pack_id": "claims",
            "checkpoint_key": "subro_waiver_approved",
            "summary_text": "old",
            "status": "CANDIDATE",
            "entry_id": "411",
            "response_notes": "leak",
            "responded_by": "adjuster-1",
        }
    ]

    seen: list[str] = []

    def lookup(sql: str):
        seen.append(sql)
        if "entry_checkpoint_response" in sql:
            return _claim_rows()
        return existing

    listed = list_precedent_candidates("claims", query_fn=lookup)
    checkpoint_sql = next(sql for sql in seen if "entry_checkpoint_response" in sql)
    assert '"iceberg-base"."agent_ops".entry_checkpoint_response' in checkpoint_sql
    assert "pack_id = 'claims'" in checkpoint_sql
    assert listed["ok"] is True
    blob = json.dumps(listed)
    assert "secret note" not in blob
    assert "responded_by" not in blob
    assert '"entry_id"' not in blob
    assert listed["candidates"]
    assert listed["candidates"][0]["graduation_ready"] is False
    for row in listed["existing_precedents"]:
        assert "response_notes" not in row
        assert "entry_id" not in row
        assert "responded_by" not in row

    written = []
    synced = sync_precedent_candidates(
        "claims",
        query_fn=lookup,
        execute_dml_fn=lambda sql: written.append(sql) or "ok",
    )
    assert synced["ok"] is True
    assert synced["statements_executed"] == len(written)
    assert written


def test_review_allows_uppercase_policy_and_rejects_pii(monkeypatch):
    _live(monkeypatch, jwt=_jwt("policy-lead"))
    row = {
        "precedent_id": PID,
        "checkpoint_key": "subro_waiver_approved",
        "summary_text": "old summary",
        "status": "CANDIDATE",
    }
    written = []

    approved = review_precedent(
        "claims",
        PID,
        "APPROVED",
        "POLICY / SUBROGATION",
        query_fn=lambda _sql: [row],
        execute_dml_fn=lambda sql: written.append(sql) or "ok",
    )
    assert approved["ok"] is True
    assert approved["reviewed_by"] == "policy-lead"
    assert approved["summary_text"] == "POLICY / SUBROGATION"
    assert written and "reviewed_by = 'policy-lead'" in written[0]

    blocked = review_precedent(
        "claims",
        PID,
        "APPROVED",
        "Call jane@example.com about POL-10001",
        query_fn=lambda _sql: [row],
        execute_dml_fn=lambda sql: written.append(sql) or "ok",
    )
    assert blocked["ok"] is False
    assert "PII" in blocked["error"]
    assert "scrubbed_preview" in blocked


def test_thirteen_tools_plain_scalars_and_config():
    names = [
        "list_packs_and_bundles",
        "inspect_pack",
        "stage_pack_files",
        "sync_ontology_in_workspace",
        "introspect_trino_schema",
        "preview_pack_read",
        "validate_pack_draft",
        "simulate_pack_diff",
        "export_pack_patch",
        "create_pack_pull_request",
        "list_precedent_candidates",
        "sync_precedent_candidates",
        "review_precedent",
    ]
    assert len(names) == 13
    for name in names:
        fn = getattr(server, name)
        for param in inspect.signature(fn).parameters.values():
            annotation = str(param.annotation)
            assert "None" not in annotation
            assert "|" not in annotation
    listed = inspect.signature(server.list_precedent_candidates)
    assert listed.parameters["checkpoint_key"].default == ""
    assert listed.parameters["min_citations"].default == 3
    reviewed = inspect.signature(server.review_precedent)
    assert reviewed.parameters["summary_text"].default == ""
    assert "reviewed_by" not in reviewed.parameters

    config = json.loads((REPO / "agent_bundles" / "pack-studio-copilot" / "config.json").read_text(encoding="utf-8"))
    tools = config["mcpServers"][0]["tools"]
    assert tools[-3:] == [
        "list_precedent_candidates",
        "sync_precedent_candidates",
        "review_precedent",
    ]
    perms = {item["tool"]: item["action"] for item in config["permissions"]}
    assert perms["pack-authoring-mcp__list_precedent_candidates"] == "allow"
    assert perms["pack-authoring-mcp__sync_precedent_candidates"] == "ask"
    assert perms["pack-authoring-mcp__review_precedent"] == "ask"
    manifest = json.loads((REPO / "mcp_tools" / "pack-authoring-mcp" / "manifest.json").read_text(encoding="utf-8"))
    assert [item["name"] for item in manifest["tools"]] == names
