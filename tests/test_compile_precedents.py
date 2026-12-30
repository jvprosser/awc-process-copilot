"""Offline precedent compile: scrub, cluster, and drop thin evidence."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
_SPEC = importlib.util.spec_from_file_location(
    "compile_precedents", ROOT / "scripts" / "compile_precedents.py"
)
assert _SPEC is not None and _SPEC.loader is not None
compiler = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(compiler)

FIXTURE = ROOT / "tests" / "fixtures" / "precedents" / "claims_overrides.jsonl"
PLANTED = (
    "Alice",
    "Bob Carter",
    "1HGBH41JXMN109186",
    "POL-10001",
    "claim #401",
    "123-45-6789",
    "alice@example.com",
    "555-010-1234",
    "Pat Adjuster",
    "Uma Vale",
    "499",
)


def test_role_buckets():
    assert compiler.role_bucket("claims") == "adjuster"
    assert compiler.role_bucket("fnol") == "adjuster"
    assert compiler.role_bucket("underwriting") == "underwriter"
    assert compiler.role_bucket("retirement_distributions") == "specialist"


def test_scrub_clusters_and_drops_the_outlier(tmp_path: Path):
    rows = compiler.load_jsonl(FIXTURE)
    written = compiler.compile_records(rows, tmp_path, min_citations=3)
    names = {path.name for path in written}
    assert names == {"subro_waiver_approved.md", "subro_waiver_approved.json"}
    markdown = (tmp_path / "claims" / "precedents" / "subro_waiver_approved.md").read_text(
        encoding="utf-8"
    )
    manifest = json.loads(
        (tmp_path / "claims" / "precedents" / ".claims" / "subro_waiver_approved.json").read_text(
            encoding="utf-8"
        )
    )
    blob = markdown + json.dumps(manifest)
    for planted in PLANTED:
        assert planted not in blob
    assert "adjuster" in markdown
    assert "Team Precedent" in markdown
    assert "Rule Graduation Candidates" in markdown
    assert "None." in markdown
    values = {item["response_value"] for item in manifest["bullets"]}
    assert values == {"WAIVE", "PURSUE"}
    for item in manifest["bullets"]:
        assert item["citation_count"] >= 3
        assert "entry_id" not in item
        assert item["roles"] == ["adjuster"]
    waive = next(item for item in manifest["bullets"] if item["response_value"] == "WAIVE")
    assert waive["checkpoint_ids"] == ["chk-waive-1", "chk-waive-2", "chk-waive-3"]
    assert "chk-outlier-1" not in blob


def _parent_rows():
    rows = []
    for idx, entry in enumerate(("411", "412", "413"), start=1):
        rows.append(
            {
                "checkpoint_id": f"chk-p-{idx}",
                "entry_id": entry,
                "checkpoint_key": "subro_waiver_approved",
                "response_value": "PURSUE",
                "response_notes": "",
                "reason_code": "REPEAT_ADVERSE_CARRIER",
                "created_at": f"2026-12-1{idx}T18:00:00Z",
            }
        )
    rows.append(
        {
            "checkpoint_id": "chk-stale-child",
            "entry_id": "411",
            "checkpoint_key": "subro_override_reason",
            "response_value": "old waive note",
            "response_notes": "old waive note",
            "reason_code": "UNECONOMICAL_RECOVERY",
            "created_at": "2026-12-01T18:00:00Z",
        }
    )
    return rows


def test_from_trino_select_filters_pack_id():
    seen: list[str] = []

    def lookup(sql: str):
        seen.append(sql)
        return _parent_rows()

    compiler.compile_from_trino("claims", query_rows=lookup, dry_run=True)
    checkpoint_sql = next(sql for sql in seen if "entry_checkpoint_response" in sql)
    assert '"iceberg-base"."agent_ops".entry_checkpoint_response' in checkpoint_sql
    assert "pack_id = 'claims'" in checkpoint_sql


def test_from_trino_groups_structured_codes_and_ignores_stale_children():
    labels = {
        "subro_waiver_approved": {
            "PURSUE": {
                "REPEAT_ADVERSE_CARRIER": "Repeat adverse carrier (batch recovery potential)"
            }
        }
    }
    candidates = compiler.compile_trino_candidates(
        "claims",
        _parent_rows(),
        min_citations=3,
        labels=labels,
        parents={"subro_override_reason": "subro_waiver_approved"},
    )
    assert len(candidates) == 1
    item = candidates[0]
    assert item["reason_code"] == "REPEAT_ADVERSE_CARRIER"
    assert item["citation_count"] == 3
    assert item["source_type"] == "STRUCTURED_CODE"
    assert item["summary_text"] == "Repeat adverse carrier (batch recovery potential)"


def test_from_trino_write_candidates_preserves_reviewed_rows():
    labels = {
        "subro_waiver_approved": {
            "PURSUE": {
                "REPEAT_ADVERSE_CARRIER": "Repeat adverse carrier (batch recovery potential)"
            }
        }
    }
    candidates = compiler.compile_trino_candidates(
        "claims",
        _parent_rows(),
        min_citations=3,
        labels=labels,
        parents={"subro_override_reason": "subro_waiver_approved"},
    )
    written: list[str] = []
    compiler.write_candidates(
        candidates,
        [
            {
                "precedent_id": candidates[0]["precedent_id"],
                "status": "APPROVED",
                "summary_text": "Lead text",
                "reviewed_by": "lead",
                "reviewed_at": "2026-12-20T00:00:00Z",
            }
        ],
        schema="agent_ops",
        execute_dml=lambda sql: written.append(sql) or "OK",
        sql_quote=lambda value: "NULL" if value is None else f"'{value}'",
        qualify=lambda schema: f'"iceberg-base"."{schema}"',
    )
    assert len(written) == 1
    assert written[0].startswith("UPDATE ")
    assert "citation_count" in written[0]
    assert "summary_text" not in written[0]
    assert "status" not in written[0]
    assert "reviewed_by" not in written[0]

    written.clear()
    compiler.write_candidates(
        candidates,
        [{"precedent_id": candidates[0]["precedent_id"], "status": "REJECTED"}],
        schema="agent_ops",
        execute_dml=lambda sql: written.append(sql) or "OK",
        sql_quote=lambda value: "NULL" if value is None else f"'{value}'",
        qualify=lambda schema: f'"iceberg-base"."{schema}"',
    )
    assert written == []

    written.clear()
    compiler.write_candidates(
        candidates,
        [{"precedent_id": candidates[0]["precedent_id"], "status": "GRADUATED"}],
        schema="agent_ops",
        execute_dml=lambda sql: written.append(sql) or "OK",
        sql_quote=lambda value: "NULL" if value is None else f"'{value}'",
        qualify=lambda schema: f'"iceberg-base"."{schema}"',
    )
    assert written == []


def test_input_file_cli_still_compiles(tmp_path: Path):
    rows = compiler.load_jsonl(FIXTURE)
    written = compiler.compile_records(rows, tmp_path, min_citations=3)
    assert written
