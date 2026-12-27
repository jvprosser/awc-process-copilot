"""Workflow Data SQL stays aligned with the claims MCP statement builders."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]


def _render(sql: str, bound: dict[str, str]) -> str:
    for key, value in bound.items():
        sql = sql.replace("${" + key + "}", value)
    return sql.strip()


def test_workflow_fnol_spine_sql_is_trino():
    text = (ROOT / "packs" / "fnol" / "catalog" / "sql" / "get_fnol_spine.sql").read_text(
        encoding="utf-8"
    )
    assert '"{catalog}"."{schema}".fnol' in text
    assert "fnol_id = CAST(? AS BIGINT)" in text
    assert "pc.coverage_id = cov.coverage_id" in text
    assert "REFRESH" not in text.upper()
    assert ";" not in text


def test_workflow_adjuster_sql_is_trino():
    text = (
        ROOT / "packs" / "claims" / "catalog" / "sql" / "list_adjuster_open_claims.sql"
    ).read_text(encoding="utf-8")
    assert '"{catalog}"."{schema}".claim' in text
    assert "r.party_id = CAST(? AS BIGINT)" in text
    assert "INVALIDATE" not in text.upper()
    assert ";" not in text
