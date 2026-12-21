"""Legacy iceberg_mcp_server_ packages must not remain in runtime source."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]


def test_runtime_source_has_no_legacy_iceberg_packages():
    roots = [
        ROOT / "packages" / "entry-ops-core" / "src",
        ROOT / "mcp_tools" / "entry-ops-mcp" / "src",
        ROOT / "packs",
    ]
    hits = []
    for base in roots:
        for path in base.rglob("*"):
            if not path.is_file():
                continue
            if "iceberg_mcp_server_" in path.name:
                hits.append(str(path))
                continue
            if path.suffix not in {".py", ".yaml", ".yml", ".md", ".toml"}:
                continue
            if "iceberg_mcp_server_" in path.read_text(encoding="utf-8"):
                hits.append(str(path))
    assert hits == []
