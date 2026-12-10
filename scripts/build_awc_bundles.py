"""Copy packs and entry-ops-core into the one MCPB tool directory in each bundle.

Run from the repo root after editing packs/ or mcp_tools/. Do not edit the
copies under agent_bundles/*/tools/.
"""

from __future__ import annotations

import shutil
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BUNDLES = {
    "claims-copilot": ("claims", "fnol"),
    "underwriting-copilot": ("underwriting",),
    "finserv-copilot": ("retirement_distributions", "retirement_rollovers"),
}
TOOLS = ("entry-ops-mcp",)
STALE_TOOLS = ("named-catalog-mcp", "entry-runtime-mcp")
SKIP = {"tests", "__pycache__", ".pytest_cache", ".venv"}
MAX_BUNDLE_BYTES = 64 * 1024 * 1024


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


def _skip_member(path: Path) -> bool:
    return any(part in SKIP or part.startswith("tests-") for part in path.parts)


def _pack(bundle: Path) -> None:
    archive = bundle.parent / f"{bundle.name}.tar.gz"
    if archive.exists():
        archive.unlink()
    with tarfile.open(archive, "w:gz") as tar:
        for path in sorted(bundle.rglob("*")):
            if not path.is_file() or _skip_member(path):
                continue
            tar.add(path, arcname=str(path.relative_to(bundle)))
    size = archive.stat().st_size
    if size > MAX_BUNDLE_BYTES:
        raise SystemExit(f"{archive.name} is {size} bytes, over 64 MiB")
    print(f"packed {archive.name}: {size} bytes")


def build() -> None:
    for bundle_name, pack_ids in BUNDLES.items():
        bundle = ROOT / "agent_bundles" / bundle_name
        bundle.mkdir(parents=True, exist_ok=True)
        for stale in STALE_TOOLS:
            leftover = bundle / "tools" / stale
            if leftover.exists():
                shutil.rmtree(leftover)
        for tool in TOOLS:
            tool_dir = _copy_tool(bundle, tool)
            _copy_packs(tool_dir, pack_ids)
        _pack(bundle)
        print(f"built {bundle_name}: {', '.join(pack_ids)}")


if __name__ == "__main__":
    build()
