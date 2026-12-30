"""record_audit_event is an allow-tool, not a named write."""

from __future__ import annotations

import asyncio
import importlib.util
import sys
import types

import pytest

from entry_ops_mcp.audit_writer import record_audit_event
from named_catalog_mcp.server import run_named_write


def _annotations(tool) -> dict:
    raw = getattr(tool, "annotations", None)
    if raw is None:
        return {}
    if isinstance(raw, dict):
        return raw
    data = {}
    for key in ("readOnlyHint", "destructiveHint", "idempotentHint"):
        if hasattr(raw, key):
            data[key] = getattr(raw, key)
    return data


def test_record_audit_event_registers_in_tools_list():
    if importlib.util.find_spec("mcp") is not None:
        from entry_ops_mcp.server import build_server

        tools = asyncio.run(build_server().list_tools())
    else:
        tools = _listed_tools_without_sdk()
    found = next(tool for tool in tools if tool.name == "record_audit_event")
    hints = _annotations(found)
    assert hints["destructiveHint"] is False
    assert hints["readOnlyHint"] is False
    checkpoint = next(tool for tool in tools if tool.name == "record_checkpoint_and_route")
    write = next(tool for tool in tools if tool.name == "run_named_write")
    assert _annotations(checkpoint)["destructiveHint"] is False
    assert _annotations(write)["destructiveHint"] is True


def _listed_tools_without_sdk():
    """Same registration path as build_server, then tools/list."""
    registered = []

    class _FastMCP:
        def __init__(self, name):
            assert name == "entry-ops-mcp"

        def tool(self, annotations=None):
            def decorate(fn):
                registered.append(types.SimpleNamespace(name=fn.__name__, annotations=annotations))
                return fn

            return decorate

    fastmcp = types.ModuleType("mcp.server.fastmcp")
    fastmcp.FastMCP = _FastMCP
    saved = {name: sys.modules.get(name) for name in ("mcp", "mcp.server", "mcp.server.fastmcp")}
    sys.modules.setdefault("mcp", types.ModuleType("mcp"))
    sys.modules.setdefault("mcp.server", types.ModuleType("mcp.server"))
    sys.modules["mcp.server.fastmcp"] = fastmcp
    try:
        from entry_ops_mcp.server import build_server

        build_server()
    finally:
        for name, module in saved.items():
            if module is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = module
    return registered


@pytest.mark.parametrize("flag", ["1", "true", "yes"])
def test_stub_mode_does_not_open_trino(monkeypatch, flag):
    monkeypatch.setenv("TRINO_STUB_MODE", flag)

    def explode(*_args, **_kwargs):
        raise AssertionError("Trino was opened in stub mode")

    monkeypatch.setattr("entry_ops_mcp.trino_db.connect", explode)
    assert record_audit_event("claims", "demo-401", "{}") == {
        "ok": True,
        "stub": True,
        "label": "write_audit_event",
    }


def test_live_append_uses_pack_id(monkeypatch):
    monkeypatch.delenv("TRINO_STUB_MODE", raising=False)
    import entry_ops_mcp.audit_writer as writer

    calls = []
    real = writer.append_agent_audit_event

    def spy(run_id, event_json, pack_id=None):
        calls.append((run_id, event_json, pack_id))
        return real(run_id, event_json, pack_id)

    monkeypatch.setattr(writer, "append_agent_audit_event", spy)
    sqls = []

    def fake_dml(sql, params=None):
        sqls.append(sql)
        return "OK"

    monkeypatch.setattr("entry_ops_mcp.trino_db.execute_dml", fake_dml)
    payload = {"claim_id": "401", "event_type": "OpenSubrogationCase"}
    parsed = record_audit_event("claims", "demo-401", payload)
    assert parsed["ok"] is True
    assert parsed["database"] == "agent_ops"
    assert parsed["schema"] == "agent_ops"
    assert parsed["pack_id"] == "claims"
    assert parsed["table"] == "agent_run_audit"
    assert calls[0] == ("demo-401", payload, "claims")
    assert '"iceberg-base"."agent_ops".agent_run_audit' in sqls[0]
    assert "'claims'" in sqls[0]
    text = '{"claim_id": "401", "event_type": "OpenSubrogationCase"}'
    parsed_text = record_audit_event("claims", "demo-401", text)
    assert parsed_text["ok"] is True
    assert calls[1] == ("demo-401", text, "claims")
    blocked = run_named_write("claims", "append_agent_audit_event", {"run_id": "demo-401"})
    assert blocked["ok"] is False
    assert "record_audit_event" in blocked["error"]
