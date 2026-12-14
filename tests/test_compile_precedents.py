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
