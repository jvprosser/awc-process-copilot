"""Copy packs and entry-ops-core into the one MCPB tool directory in each bundle.

Run from the repo root after editing packs/ or mcp_tools/. Do not edit the
copies under agent_bundles/*/tools/.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BUNDLES = {
    "claims-copilot": ("claims", "fnol"),
    "underwriting-copilot": ("underwriting",),
    "finserv-copilot": ("retirement_distributions", "retirement_rollovers"),
    "fnol-voice-copilot": ("fnol_voice",),
}
TOOLS = ("entry-ops-mcp",)
STALE_TOOLS = ("named-catalog-mcp", "entry-runtime-mcp")
EGRESS_HOSTS = (
    "c003-goes02-cle-t-390520.goes02-cle.demos.cloudera-labs.com",
    "releases.astral.sh",
    "github.com",
    "pypi.org",
    "files.pythonhosted.org",
)
TRINO_CONFIG_KEYS = ("trino_port", "trino_http_scheme", "trino_user")
TRINO_ENV = {
    "TRINO_PORT": "${user_config.trino_port}",
    "TRINO_HTTP_SCHEME": "${user_config.trino_http_scheme}",
    "TRINO_USER": "${user_config.trino_user}",
    "OPENSSL_CONF": "${__dirname}/openssl.cnf",
}
SKIP = {"tests", "__pycache__", ".pytest_cache", ".venv"}
MAX_BUNDLE_BYTES = 64 * 1024 * 1024


def _is_junk_name(name: str) -> bool:
    return name.endswith(".pyc") or name.endswith(".DS_Store")


def _ignore(directory: str, names: list[str]) -> set[str]:
    ignored = {
        name
        for name in names
        if name in SKIP or name.startswith("tests-") or _is_junk_name(name)
    }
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
        ignore=shutil.ignore_patterns(
            "__pycache__", ".pytest_cache", ".venv", "tests", "*.pyc", ".DS_Store"
        ),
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
            ignore=shutil.ignore_patterns("__pycache__", "agents", "*.pyc", ".DS_Store"),
        )


def _skip_member(path: Path) -> bool:
    if _is_junk_name(path.name):
        return True
    return any(part in SKIP or part.startswith("tests-") for part in path.parts)


def _audit_archive(archive: Path) -> None:
    size = archive.stat().st_size
    if size > MAX_BUNDLE_BYTES:
        raise SystemExit(f"{archive.name} is {size} bytes, over 64 MiB")
    with tarfile.open(archive, "r:gz") as tar:
        names = set(tar.getnames())
        missing = [name for name in ("AGENTS.md", "config.json") if name not in names]
        if missing:
            raise SystemExit(f"{archive.name} is missing {', '.join(missing)} at the archive root")
        for member in tar.getmembers():
            parts = Path(member.name).parts
            if any(part in SKIP for part in parts) or _is_junk_name(Path(member.name).name):
                raise SystemExit(f"{archive.name} contains excluded member {member.name}")
            if member.issym() or member.islnk():
                link = member.linkname or ""
                if link.startswith("/") or ".." in Path(link).parts:
                    raise SystemExit(f"{archive.name} has an unsafe link {member.name} -> {link}")


def _require_connection_config(bundle: Path) -> None:
    """Operational bundles must match the claims Trino connection settings."""
    config = json.loads((bundle / "config.json").read_text(encoding="utf-8"))
    hosts = {rule.get("host") for rule in config.get("egressRules", [])}
    missing_hosts = [host for host in EGRESS_HOSTS if host not in hosts]
    user_config = config.get("user_config", {})
    missing_keys = [key for key in TRINO_CONFIG_KEYS if key not in user_config]
    mcp = json.loads((bundle / "mcp.json").read_text(encoding="utf-8"))
    forwarded = mcp.get("mcpServers", {}).get("entry-ops-mcp", {}).get("user_config", {})
    missing_forward = [
        key
        for key in TRINO_CONFIG_KEYS
        if forwarded.get(key) != f"${{user_config.{key}}}"
    ]
    manifest_path = bundle / "tools" / "entry-ops-mcp" / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    env = manifest["server"]["mcp_config"]["env"]
    missing_env = [key for key, value in TRINO_ENV.items() if env.get(key) != value]
    openssl = bundle / "tools" / "entry-ops-mcp" / "openssl.cnf"
    problems = []
    if missing_hosts:
        problems.append(f"egress missing {', '.join(missing_hosts)}")
    if missing_keys:
        problems.append(f"user_config missing {', '.join(missing_keys)}")
    if missing_forward:
        problems.append(f"mcp.json missing {', '.join(missing_forward)}")
    if missing_env:
        problems.append(f"manifest env missing {', '.join(missing_env)}")
    if not openssl.is_file():
        problems.append("openssl.cnf missing")
    if problems:
        raise SystemExit(f"{bundle.name}: " + "; ".join(problems))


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
    _audit_archive(archive)
    print(f"packed {archive.name}: {size} bytes")


def _build_operational(bundle_name: str, pack_ids: tuple[str, ...]) -> None:
    bundle = ROOT / "agent_bundles" / bundle_name
    bundle.mkdir(parents=True, exist_ok=True)
    for stale in STALE_TOOLS:
        leftover = bundle / "tools" / stale
        if leftover.exists():
            shutil.rmtree(leftover)
    for tool in TOOLS:
        tool_dir = _copy_tool(bundle, tool)
        _copy_packs(tool_dir, pack_ids)
    _require_connection_config(bundle)
    _pack(bundle)
    print(f"built {bundle_name}: {', '.join(pack_ids)}")


def _build_studio() -> None:
    bundle = ROOT / "agent_bundles" / "pack-studio-copilot"
    bundle.mkdir(parents=True, exist_ok=True)
    tool_dir = _copy_tool(bundle, "pack-authoring-mcp")
    packs_dir = tool_dir / "packs"
    if packs_dir.exists():
        shutil.rmtree(packs_dir)
    baseline = tool_dir / "baseline" / "packs"
    if baseline.exists():
        shutil.rmtree(baseline)
    baseline.mkdir(parents=True)
    for pack in sorted((ROOT / "packs").iterdir()):
        if (pack / "pack.yaml").is_file():
            shutil.copytree(
                pack,
                baseline / pack.name,
                ignore=shutil.ignore_patterns("__pycache__", "agents", "*.pyc", ".DS_Store"),
            )
    sys.path.insert(0, str(ROOT / "mcp_tools" / "pack-authoring-mcp" / "src"))
    from pack_authoring_mcp.registry import registry_from_repo

    registry = registry_from_repo(ROOT, BUNDLES)
    (tool_dir / "baseline" / "bundle_registry.json").write_text(
        json.dumps(registry, indent=2) + "\n",
        encoding="utf-8",
    )
    _pack(bundle)
    print("built pack-studio-copilot")


def build(only: str | None = None) -> None:
    known = set(BUNDLES) | {"pack-studio-copilot"}
    if only and only not in known:
        raise SystemExit(f"unknown bundle {only}")
    if only != "pack-studio-copilot":
        selected = {only: BUNDLES[only]} if only else BUNDLES
        for bundle_name, pack_ids in selected.items():
            _build_operational(bundle_name, pack_ids)
    if only in (None, "pack-studio-copilot"):
        _build_studio()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--bundle", default="")
    args = parser.parse_args()
    build(args.bundle or None)
