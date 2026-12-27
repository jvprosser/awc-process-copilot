"""Top-level entry_type on run_named_query is validated and not forwarded."""

from __future__ import annotations

import asyncio
import importlib.util
import inspect

import pytest

from entry_ops_mcp.server import intake_and_route
from entry_ops_mcp.stub_store import reset_stub_state
from named_catalog_mcp.server import run_named_query


@pytest.fixture(autouse=True)
def _stub_env(monkeypatch, tmp_path):
    monkeypatch.setenv("TRINO_STUB_MODE", "1")
    monkeypatch.setenv("ENTRY_SESSION_DIR", str(tmp_path))
    reset_stub_state()
    yield
    reset_stub_state()


def test_claims_litigation_view_accepts_matching_entry_type():
    result = run_named_query(
        "claims",
        "query",
        "get_litigation_view",
        entry_id="402",
        entry_type="claim",
    )
    assert result.get("ok") is not False
    assert result["litigation"]["docket_number"] == "2025-CV-4412"


def test_claims_litigation_view_omitted_entry_type_still_succeeds():
    result = run_named_query(
        "claims",
        "query",
        "get_litigation_view",
        entry_id="402",
    )
    assert result.get("ok") is not False
    assert result["litigation"]["docket_number"] == "2025-CV-4412"


def test_claims_litigation_view_rejects_mismatched_entry_type():
    result = run_named_query(
        "claims",
        "query",
        "get_litigation_view",
        entry_id="402",
        entry_type="fnol",
    )
    assert result["ok"] is False
    assert "legal pair" in result["error"]


def test_unknown_params_still_fail_closed():
    result = run_named_query(
        "claims",
        "query",
        "get_litigation_view",
        entry_id="402",
        params={"bogus": "x"},
    )
    assert result["ok"] is False
    assert "unknown params" in result["error"]
    assert "bogus" in result["error"]


def test_entry_type_inside_params_still_fails_closed():
    result = run_named_query(
        "claims",
        "query",
        "get_litigation_view",
        entry_id="402",
        params={"entry_type": "claim"},
    )
    assert result["ok"] is False
    assert "unknown params" in result["error"]
    assert "entry_type" in result["error"]


def test_integer_entry_id_is_coerced_to_string():
    result = run_named_query(
        "claims",
        "query",
        "get_litigation_view",
        entry_id=402,
        entry_type="claim",
    )
    assert result.get("ok") is not False
    assert result["litigation"]["docket_number"] == "2025-CV-4412"


def test_entry_id_annotations_accept_integer():
    query_ann = inspect.signature(run_named_query).parameters["entry_id"].annotation
    intake_ann = inspect.signature(intake_and_route).parameters["entry_id"].annotation
    assert "int" in str(query_ann)
    assert "int" in str(intake_ann)


def test_run_named_query_schema_accepts_integer_entry_id():
    if importlib.util.find_spec("mcp") is None:
        pytest.skip("mcp SDK is required to inspect the tool schema")
    from entry_ops_mcp.server import build_server

    tools = {tool.name: tool for tool in asyncio.run(build_server().list_tools())}
    schema = tools["run_named_query"].inputSchema
    entry_id = schema["properties"]["entry_id"]
    encoded = str(entry_id)
    assert "integer" in encoded
    assert "string" in encoded


def test_fnol_voice_validates_pack_yaml_entry_type_not_pack_id():
    accepted = run_named_query(
        "fnol_voice",
        "query",
        "get_fnol_voice_spine",
        entry_id="89",
        entry_type="fnol",
    )
    assert accepted.get("ok") is not False
    assert accepted["spine"]["fnol_id"] == 89
    rejected = run_named_query(
        "fnol_voice",
        "query",
        "get_fnol_voice_spine",
        entry_id="89",
        entry_type="claim",
    )
    assert rejected["ok"] is False
    assert "legal pair" in rejected["error"]
