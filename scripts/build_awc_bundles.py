"""Copy pack files into both MCPB tool directories inside each agent bundle.

Run from the repo root after editing packs/ or mcp_tools/. Do not edit the
copies under agent_bundles/*/tools/*/packs.
"""

from __future__ import annotations

import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BUNDLES = {
    "insurance-ops-agent": ("claims", "fnol", "underwriting"),
    "finserv-ops-agent": ("retirement_distributions", "retirement_rollovers"),
}
TOOLS = ("named-catalog-mcp", "entry-runtime-mcp")
SKIP = {"tests", "__pycache__", ".pytest_cache", ".venv"}


def _ignore(directory: str, names: list[str]) -> set[str]:
    ignored = {name for name in names if name in SKIP or name.startswith("tests-")}
    return ignored


def _copy_tool(bundle: Path, tool: str) -> Path:
    src = ROOT / "mcp_tools" / tool
    dest = bundle / "tools" / tool
    if dest.exists():
        shutil.rmtree(dest)
    shutil.copytree(src, dest, ignore=_ignore)
    vendor = dest / "vendor" / "entry-ops-core"
    if vendor.exists():
        shutil.rmtree(vendor)
    shutil.copytree(
        ROOT / "packages" / "entry-ops-core",
        vendor,
        ignore=shutil.ignore_patterns("__pycache__", ".pytest_cache", ".venv", "tests"),
    )
    pyproject = dest / "pyproject.toml"
    text = pyproject.read_text(encoding="utf-8")
    if "[tool.uv.sources]" not in text:
        text += (
            "\n[tool.uv.sources]\n"
            'entry-ops-core = { path = "vendor/entry-ops-core" }\n'
        )
    pyproject.write_text(text, encoding="utf-8")
    return dest


def _copy_packs(tool_dir: Path, pack_ids: tuple[str, ...]) -> None:
    dest = tool_dir / "packs"
    if dest.exists():
        shutil.rmtree(dest)
    dest.mkdir(parents=True)
    for pack_id in pack_ids:
        shutil.copytree(
            ROOT / "packs" / pack_id,
            dest / pack_id,
            ignore=shutil.ignore_patterns("__pycache__", "agents"),
        )


def build() -> None:
    for bundle_name, pack_ids in BUNDLES.items():
        bundle = ROOT / "agent_bundles" / bundle_name
        bundle.mkdir(parents=True, exist_ok=True)
        for tool in TOOLS:
            tool_dir = _copy_tool(bundle, tool)
            _copy_packs(tool_dir, pack_ids)
        print(f"built {bundle_name}: {', '.join(pack_ids)}")


if __name__ == "__main__":
    build()
