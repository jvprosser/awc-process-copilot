"""sqlglot lint for ddl/trino_iceberg. sqlglot is a dev dependency only."""

from __future__ import annotations

import re
from pathlib import Path

import sqlglot

ROOT = Path(__file__).resolve().parents[1]
DDL = ROOT / "ddl" / "trino_iceberg"
SCHEMAS = ("car_insurance_claims", "underwriting", "retirement_distributions")
def strip_comments(sql: str) -> str:
    out: list[str] = []
    i = 0
    n = len(sql)
    while i < n:
        if sql.startswith("--", i):
            end = sql.find("\n", i)
            i = n if end < 0 else end
            continue
        if sql.startswith("/*", i):
            end = sql.find("*/", i + 2)
            i = n if end < 0 else end + 2
            continue
        if sql[i] == "'":
            out.append("'")
            i += 1
            while i < n:
                if sql.startswith("''", i):
                    out.append("''")
                    i += 2
                    continue
                out.append(sql[i])
                if sql[i] == "'":
                    i += 1
                    break
                i += 1
            continue
        out.append(sql[i])
        i += 1
    return "".join(out)


def test_comment_mentioning_refresh_is_not_a_statement():
    stripped = strip_comments("-- do not refresh this table\nSELECT 1\n")
    assert "refresh" not in stripped.lower()
    assert not re.search(r"\bREFRESH\b", stripped, re.IGNORECASE)


def test_trino_ddl_parses_and_drops_hive_dialect():
    files = sorted(DDL.glob("*.sql"))
    assert files
    combined = []
    for path in files:
        text = path.read_text(encoding="utf-8")
        combined.append(text)
        parsed = sqlglot.parse(text, read="trino")
        assert parsed
        assert all(statement is not None for statement in parsed)
        code = strip_comments(text)
        upper = code.upper()
        for token in ("STORED BY ICEBERG", "TBLPROPERTIES", "INSERT INTO TABLE", "INVALIDATE METADATA"):
            assert token not in upper
        assert "${var:" not in code
        assert not re.search(r"\bREFRESH\b", code, re.IGNORECASE)
        assert not re.search(r"CURRENT_TIMESTAMP\s*\(\s*\)", code, re.IGNORECASE)
        assert not re.search(r"CAST\s*\(\s*NULL\s+AS\s+STRING\s*\)", code, re.IGNORECASE)
    blob = "\n".join(combined)
    for schema in SCHEMAS:
        assert f'"iceberg-base"."{schema}".agent_run_audit' in blob
        assert f'"iceberg-base"."{schema}".agent_run_evidence' in blob
    assert blob.count("partitioning = ARRAY['run_id']") >= 6
    assert "High-volume production should partition by day or hour" in blob
    assert "bucket(current_adjuster_party_id, 16)" in blob
    assert "bucket(vendor_party_id, 32)" in blob
    assert '"iceberg-base"."car_insurance_claims".entry_checkpoint_response' in blob
    assert '"iceberg-base"."underwriting".entry_checkpoint_response' in blob
    assert not re.search(r"bucket\(\s*\d+\s*,", blob, re.IGNORECASE)
    for submission_id in range(9100, 9108):
        assert re.search(rf"\b{submission_id}\b", blob)
