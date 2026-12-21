"""Display coworker strings for the operational bundles."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

_COWORKER = re.compile(r"coworker='([^']+)'")


def registry_from_repo(repo: Path, bundles: dict[str, tuple[str, ...]] | None = None) -> dict[str, Any]:
    owners: dict[str, str] = {}
    found: dict[str, Any] = {}
    root = repo / "agent_bundles"
    names = bundles or {
        "claims-copilot": ("claims", "fnol"),
        "underwriting-copilot": ("underwriting",),
        "finserv-copilot": ("retirement_distributions", "retirement_rollovers"),
        "fnol-voice-copilot": ("fnol_voice",),
    }
    for bundle, pack_ids in names.items():
        if bundle == "pack-studio-copilot":
            continue
        base = root / bundle
        coworkers = _coworkers(base)
        found[bundle] = {"packs": list(pack_ids), "coworkers": coworkers}
        for pack_id in pack_ids:
            owners[pack_id] = bundle
    return {"bundles": found, "pack_owners": owners}


def _coworkers(bundle: Path) -> list[str]:
    found: list[str] = []
    agents = bundle / "agents"
    if agents.is_dir():
        for path in sorted(agents.glob("*.md")):
            match = _COWORKER.search(path.read_text(encoding="utf-8"))
            if match:
                found.append(match.group(1))
    if found:
        return found
    text = (bundle / "AGENTS.md").read_text(encoding="utf-8") if (bundle / "AGENTS.md").is_file() else ""
    for line in text.splitlines():
        if not line.startswith("| ") or line.startswith("| ---") or "coworker" in line.lower() and line.lower().startswith("| coworker"):
            continue
        cells = [cell.strip() for cell in line.strip("|").split("|")]
        if len(cells) == 2 and cells[0] and cells[0].lower() not in {"coworker", "pack_id"}:
            found.append(cells[0])
    return found
