"""Dummy outbound send tools: annotations, schemas, and fail-closed recipients."""

from __future__ import annotations

import asyncio
import importlib.util
import inspect
import sys
import types

from entry_ops_mcp.server import send_email_message, send_sms_message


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


def _listed_tools():
    if importlib.util.find_spec("mcp") is not None:
        from entry_ops_mcp.server import build_server

        return asyncio.run(build_server().list_tools())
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


def test_send_tools_register_as_destructive_writes():
    tools = {tool.name: tool for tool in _listed_tools()}
    for name in ("send_email_message", "send_sms_message"):
        hints = _annotations(tools[name])
        assert hints["destructiveHint"] is True
        assert hints["readOnlyHint"] is False


def test_send_tools_use_plain_str_parameters():
    for fn in (send_email_message, send_sms_message):
        for name, param in inspect.signature(fn).parameters.items():
            assert param.annotation in (str, "str")
            if name in {"run_id", "document_id", "sha256"}:
                assert param.default == ""


def test_send_email_fails_closed_on_blank_or_placeholder():
    blank = send_email_message("underwriting", "9100", "", "Notice", "Body")
    placeholder = send_email_message(
        "underwriting",
        "9100",
        "[Recipient Email Required]",
        "Notice",
        "Body",
    )
    missing_at = send_email_message("underwriting", "9100", "PRD-100", "Notice", "Body")
    assert blank["ok"] is False
    assert placeholder["ok"] is False
    assert missing_at["ok"] is False


def test_send_sms_fails_closed_on_blank_or_placeholder():
    blank = send_sms_message("claims", "401", "", "Need the report")
    placeholder = send_sms_message("claims", "401", "[Recipient Phone Required]", "Need the report")
    no_digits = send_sms_message("claims", "401", "claimant", "Need the report")
    assert blank["ok"] is False
    assert placeholder["ok"] is False
    assert no_digits["ok"] is False


def test_send_email_returns_dummy_receipt(monkeypatch):
    monkeypatch.setenv("TRINO_STUB_MODE", "1")
    result = send_email_message(
        "underwriting",
        "9100",
        "broker@example.com",
        "Notice of Declination — Submission 9100",
        "Submission 9100 is declined.",
        "run-underwriting-9100-cdec6a58",
    )
    assert result["ok"] is True
    assert result["sent"] is True
    assert result["dummy"] is True
    assert result["channel"] == "email"
    assert result["message_id"].startswith("email-underwriting-9100-")
    assert result["to"] == "broker@example.com"
    assert result["run_id"] == "run-underwriting-9100-cdec6a58"


def test_send_sms_returns_dummy_receipt(monkeypatch):
    monkeypatch.setenv("TRINO_STUB_MODE", "1")
    result = send_sms_message("claims", "401", "+15550100", "Please send the police report.")
    assert result["ok"] is True
    assert result["dummy"] is True
    assert result["channel"] == "sms"
    assert result["message_id"].startswith("sms-claims-401-")
    assert result["to"] == "+15550100"
