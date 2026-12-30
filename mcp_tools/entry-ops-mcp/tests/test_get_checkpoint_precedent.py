"""get_checkpoint_precedent reads a pack file and fails closed."""

from __future__ import annotations

import importlib.util
import sys
import types

from entry_ops_core.entry import resolve_pack
from entry_ops_mcp.precedent import get_checkpoint_precedent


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


def _listed_tools_without_sdk():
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


def test_registers_as_read_only():
    if importlib.util.find_spec("mcp") is not None:
        import asyncio

        from entry_ops_mcp.server import build_server

        tools = asyncio.run(build_server().list_tools())
    else:
        tools = _listed_tools_without_sdk()
    found = next(tool for tool in tools if tool.name == "get_checkpoint_precedent")
    hints = _annotations(found)
    assert hints["readOnlyHint"] is True
    assert hints["destructiveHint"] is False
    assert hints["idempotentHint"] is True


def test_claims_precedent_resolves_the_pack(monkeypatch):
    calls = []
    real = resolve_pack

    def spy(pack_id):
        calls.append(pack_id)
        return real(pack_id)

    monkeypatch.setenv("TRINO_STUB_MODE", "1")
    monkeypatch.setattr("entry_ops_mcp.precedent.resolve_pack", spy)
    result = get_checkpoint_precedent("claims", "subro_waiver_approved")
    assert calls
    assert set(calls) == {"claims"}
    assert result["ok"] is True
    assert result["found"] is True
    assert result["pack_id"] == "claims"
    text = result["precedent_markdown"]
    expected = (real("claims") / "precedents" / "subro_waiver_approved.md").read_text(encoding="utf-8")
    assert text == expected
    assert "Team Precedent" in text


def test_missing_file_is_not_found(monkeypatch, tmp_path):
    pack = tmp_path / "demo"
    (pack / "playbook").mkdir(parents=True)
    (pack / "pack.yaml").write_text("id: demo\nentry_type: claim\n", encoding="utf-8")
    (pack / "playbook" / "playbook.yaml").write_text(
        "actions:\n"
        "  G1:\n"
        "  - when: ASK_TRUE\n"
        "    step: Ask\n"
        "    checkpoint_key: demo_gate\n"
        "    allowed_values: ['YES', 'NO']\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("ENTRY_PACKS_ROOT", str(tmp_path))
    monkeypatch.setenv("TRINO_STUB_MODE", "1")
    result = get_checkpoint_precedent("demo", "demo_gate")
    assert result["ok"] is True
    assert result["found"] is False
    assert result["pack_id"] == "demo"
    assert result["checkpoint_key"] == "demo_gate"
    assert result["precedent_markdown"] == ""
    assert result["source"] == "file"


def test_rejects_path_escape_and_unknown_keys():
    escaped = get_checkpoint_precedent("claims", "..")
    slashed = get_checkpoint_precedent("claims", "a/b")
    unknown = get_checkpoint_precedent("claims", "not_a_gate")
    assert escaped["ok"] is False
    assert "escapes" in escaped["error"]
    assert slashed["ok"] is False
    assert "escapes" in slashed["error"]
    assert unknown["ok"] is False
    assert "unknown checkpoint_key" in unknown["error"]
