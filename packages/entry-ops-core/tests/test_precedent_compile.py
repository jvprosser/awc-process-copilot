"""Live precedent compile helpers stay stdlib-only and cluster OTHER per prose bucket."""

from __future__ import annotations

import ast
from pathlib import Path

from entry_ops_core.precedent_compile import (
    cluster_key,
    compile_trino_candidates,
    has_pii_or_raw_ids,
    pair_checkpoint_rows,
    precedent_id,
    role_bucket,
    scrub_text,
    write_candidates,
)

SRC = Path(__file__).resolve().parents[1] / "src" / "entry_ops_core" / "precedent_compile.py"


def test_precedent_compile_is_stdlib_only():
    tree = ast.parse(SRC.read_text(encoding="utf-8"))
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name.split(".", 1)[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module.split(".", 1)[0])
    assert imported <= {
        "hashlib",
        "json",
        "re",
        "collections",
        "typing",
        "__future__",
    }
    assert "trino" not in imported
    assert "entry_ops_mcp" not in imported
    assert "pack_authoring_mcp" not in imported


def test_scrub_cluster_role_and_id():
    assert role_bucket("claims") == "adjuster"
    assert role_bucket("underwriting") == "underwriter"
    scrubbed = scrub_text("Waive POL-10001 for jane@example.com")
    assert "POL-10001" not in scrubbed
    assert "jane@example.com" not in scrubbed
    assert cluster_key("Waive POL-10001") == cluster_key("waive POL-99999")
    assert precedent_id("claims", "subro_waiver_approved", "WAIVE", "OTHER") == precedent_id(
        "claims", "subro_waiver_approved", "WAIVE", "OTHER"
    )


def test_pair_checkpoint_rows_prefers_later_child():
    rows = [
        {
            "checkpoint_id": "p1",
            "entry_id": "411",
            "checkpoint_key": "subro_waiver_approved",
            "response_value": "WAIVE",
            "response_notes": "parent note",
            "reason_code": "",
            "created_at": "2026-12-10T00:00:00Z",
        },
        {
            "checkpoint_id": "c1",
            "entry_id": "411",
            "checkpoint_key": "subro_override_reason",
            "response_value": "cost",
            "response_notes": "child note",
            "reason_code": "UNECONOMICAL_RECOVERY",
            "created_at": "2026-12-11T00:00:00Z",
        },
    ]
    paired = pair_checkpoint_rows(
        rows,
        parent_keys={"subro_waiver_approved"},
        parents={"subro_override_reason": "subro_waiver_approved"},
    )
    assert len(paired) == 1
    assert paired[0]["reason_code"] == "UNECONOMICAL_RECOVERY"
    assert paired[0]["response_notes"] == "child note"


def test_other_reason_stays_on_its_own_cluster():
    rows = []
    for idx, entry in enumerate(("411", "412", "413"), start=1):
        rows.append(
            {
                "checkpoint_id": f"o{idx}",
                "entry_id": entry,
                "checkpoint_key": "subro_waiver_approved",
                "response_value": "WAIVE",
                "response_notes": "carrier already paid the shop",
                "reason_code": "OTHER",
                "created_at": f"2026-12-1{idx}T00:00:00Z",
            }
        )
    for idx, entry in enumerate(("421", "422", "423"), start=1):
        rows.append(
            {
                "checkpoint_id": f"b{idx}",
                "entry_id": entry,
                "checkpoint_key": "subro_waiver_approved",
                "response_value": "WAIVE",
                "response_notes": "file is too small to chase",
                "reason_code": "",
                "created_at": f"2026-12-2{idx}T00:00:00Z",
            }
        )
    candidates = compile_trino_candidates(
        "claims",
        rows,
        min_citations=3,
        labels={"subro_waiver_approved": {"WAIVE": {"OTHER": "Other waiver rationale (see notes)"}}},
        parents={},
    )
    by_summary = {item["summary_text"]: item["reason_code"] for item in candidates}
    assert by_summary["carrier already paid the shop"] == "OTHER"
    assert by_summary["file is too small to chase"] == ""


def test_write_candidates_inserts_new_rows():
    written: list[str] = []
    item = {
        "precedent_id": "abcdabcdabcdabcd",
        "pack_id": "claims",
        "checkpoint_key": "subro_waiver_approved",
        "decision_value": "WAIVE",
        "reason_code": "OTHER",
        "summary_text": "carrier already paid the shop",
        "source_type": "CURATED_PROSE",
        "citation_count": 3,
        "source_checkpoint_ids": '["o1"]',
        "role_bucket": "adjuster",
        "date_start": "2026-12-11",
        "date_end": "2026-12-13",
    }
    write_candidates(
        [item],
        [],
        schema="car_insurance_claims",
        execute_dml=lambda sql: written.append(sql) or "ok",
        sql_quote=lambda value: "NULL" if value is None else f"'{value}'",
        qualify=lambda schema: f'"iceberg-base"."{schema}"',
    )
    assert len(written) == 1
    assert written[0].startswith("INSERT INTO ")
    assert ";" not in written[0]


def test_has_pii_or_raw_ids():
    assert has_pii_or_raw_ids("POLICY PRECEDENT — SUBROGATION THRESHOLD") is False
    assert has_pii_or_raw_ids("[id]") is False
    assert has_pii_or_raw_ids("[name]") is False
    assert has_pii_or_raw_ids("POLICY / SUBROGATION") is False
    label = "Policy or portfolio precedent"
    assert has_pii_or_raw_ids(label, exempt_labels=[label]) is False
    for text in (
        "POL-10001",
        "CLM401",
        "claim #401",
        "1HGCM82633A004352",
        "jane@example.com",
        "555-123-4567",
        "123-45-6789",
        "Mr. John Smith",
        "insured Jane Doe",
    ):
        assert has_pii_or_raw_ids(text) is True, text
