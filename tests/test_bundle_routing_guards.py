"""Prompt hygiene: route by coworker, and do not task before intake."""

from __future__ import annotations

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
BUNDLES = ("claims-copilot", "underwriting-copilot", "finserv-copilot", "fnol-voice-copilot")
BOUNCE = "Missing route payload — run intake_and_route first."
GATE = "Never call `task` unless `intake_and_route` or `record_checkpoint_and_route`"


def _frontmatter(text: str) -> dict:
    if not text.startswith("---\n"):
        raise AssertionError("frontmatter must open the file")
    end = text.find("\n---", 4)
    assert end > 0
    loaded = yaml.safe_load(text[4:end])
    assert isinstance(loaded, dict)
    return loaded


def _coworkers(agents_md: str) -> dict[str, str]:
    found: dict[str, str] = {}
    for line in agents_md.splitlines():
        if not line.startswith("| ") or line.startswith("| ---") or line.startswith("| coworker"):
            continue
        cells = [cell.strip() for cell in line.strip("|").split("|")]
        if len(cells) != 2 or cells[0] in {"coworker", "pack_id"}:
            continue
        found[cells[1]] = cells[0]
    return found


def test_agent_descriptions_are_routing_keys_and_bounce_without_routing_summary():
    for bundle in BUNDLES:
        base = ROOT / "agent_bundles" / bundle
        coworkers = _coworkers((base / "AGENTS.md").read_text(encoding="utf-8"))
        agents = sorted((base / "agents").glob("*.md"))
        assert agents
        for path in agents:
            text = path.read_text(encoding="utf-8")
            meta = _frontmatter(text)
            description = str(meta["description"])
            assert description.startswith("Internal target for coworker=")
            assert coworkers[path.stem] in description
            bounce = next(line for line in text.splitlines() if BOUNCE in line)
            assert "routing_summary" not in bounce


def test_orchestrators_gate_task_on_intake_or_checkpoint():
    for bundle in BUNDLES:
        text = (ROOT / "agent_bundles" / bundle / "AGENTS.md").read_text(encoding="utf-8")
        assert GATE in text


def test_skills_require_intake_and_do_not_name_specialists():
    names = []
    for bundle in BUNDLES:
        base = ROOT / "agent_bundles" / bundle
        mapping = _coworkers((base / "AGENTS.md").read_text(encoding="utf-8"))
        names.extend(mapping[path.stem] for path in (base / "agents").glob("*.md"))
    skills = sorted((ROOT / "agent_bundles").glob("*/skills/*/SKILL.md"))
    assert len(skills) == 7
    assert names
    for path in skills:
        text = path.read_text(encoding="utf-8")
        assert "intake_and_route" in text
        for name in names:
            assert name not in text
