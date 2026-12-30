"""Prompt hygiene: route by coworker, and do not task before intake."""

from __future__ import annotations

import json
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
    assert len(skills) == 10
    assert {path.relative_to(ROOT / "agent_bundles").as_posix() for path in skills} == {
        "claims-copilot/skills/claims/SKILL.md",
        "claims-copilot/skills/claims-messages/SKILL.md",
        "claims-copilot/skills/fnol/SKILL.md",
        "finserv-copilot/skills/finserv-messages/SKILL.md",
        "finserv-copilot/skills/retirement_distributions/SKILL.md",
        "finserv-copilot/skills/retirement_rollovers/SKILL.md",
        "fnol-voice-copilot/skills/fnol_voice/SKILL.md",
        "pack-studio-copilot/skills/pack_authoring/SKILL.md",
        "underwriting-copilot/skills/underwriting/SKILL.md",
        "underwriting-copilot/skills/underwriting-messages/SKILL.md",
    }
    assert names
    for path in skills:
        text = path.read_text(encoding="utf-8")
        assert "intake_and_route" in text
        for name in names:
            assert name not in text


SEND_ASK = {
    "entry-ops-mcp__send_email_message",
    "entry-ops-mcp__send_sms_message",
}


def test_underwriting_parallel_handoff_carries_write_contract():
    text = (
        ROOT / "agent_bundles" / "underwriting-copilot" / "AGENTS.md"
    ).read_text(encoding="utf-8")
    start = text.index("If `blocking_route` is null and `active_lanes` is non-empty:")
    end = text.index("7. If `blocking_route` is null and `active_lanes` is empty")
    section = text[start:end]
    for field in ("run_id", "playbook_version", "probe_id", "matched_cel"):
        assert field in section
    assert "At most one Ask card" not in text
    assert "Ask card" in text


def test_operational_bundles_allow_every_entry_ops_tool():
    for bundle in BUNDLES:
        config = json.loads(
            (ROOT / "agent_bundles" / bundle / "config.json").read_text(encoding="utf-8")
        )
        permissions = config["permissions"]
        entry_ops = [
            rule for rule in permissions if str(rule.get("tool", "")).startswith("entry-ops-mcp__")
        ]
        assert entry_ops
        asks = {rule["tool"] for rule in entry_ops if rule.get("action") == "ask"}
        if bundle == "fnol-voice-copilot":
            assert asks == set()
            assert all(rule.get("action") == "allow" for rule in entry_ops)
        else:
            assert asks == SEND_ASK
            for rule in entry_ops:
                if rule["tool"] in SEND_ASK:
                    assert rule.get("action") == "ask"
                else:
                    assert rule.get("action") == "allow"
        listed = {
            f"entry-ops-mcp__{name}"
            for server in config["mcpServers"]
            if server.get("name") == "entry-ops-mcp"
            for name in server.get("tools", [])
        }
        assert listed == {rule["tool"] for rule in entry_ops}
        assert all(str(rule.get("tool", "")).startswith("entry-ops-mcp__") for rule in permissions)


CANVAS_BUNDLES = ("claims-copilot", "underwriting-copilot", "finserv-copilot")
CANVAS_GUARD = (
    "Never call `present_files` (including empty `paths: []`) and never write to "
    "`/artifacts/outputs/` or `/scratchpad/drafts/`"
)


def test_canvas_preview_mode_is_declared_and_forwarded():
    for bundle in CANVAS_BUNDLES:
        config = json.loads(
            (ROOT / "agent_bundles" / bundle / "config.json").read_text(encoding="utf-8")
        )
        mcp = json.loads(
            (ROOT / "agent_bundles" / bundle / "mcp.json").read_text(encoding="utf-8")
        )
        declared = config["user_config"]["canvas_preview_mode"]
        assert declared == {"type": "string", "sensitive": False}
        forwarded = mcp["mcpServers"]["entry-ops-mcp"]["user_config"]["canvas_preview_mode"]
        assert forwarded == "${user_config.canvas_preview_mode}"


def test_cdf_stub_mode_is_declared_and_forwarded():
    for bundle in BUNDLES:
        config = json.loads(
            (ROOT / "agent_bundles" / bundle / "config.json").read_text(encoding="utf-8")
        )
        mcp = json.loads(
            (ROOT / "agent_bundles" / bundle / "mcp.json").read_text(encoding="utf-8")
        )
        declared = config["user_config"]["cdf_stub_mode"]
        assert declared == {"type": "string", "sensitive": False}
        forwarded = mcp["mcpServers"]["entry-ops-mcp"]["user_config"]["cdf_stub_mode"]
        assert forwarded == "${user_config.cdf_stub_mode}"


def test_operational_agents_document_canvas_preview_gating():
    for bundle in CANVAS_BUNDLES:
        text = (ROOT / "agent_bundles" / bundle / "AGENTS.md").read_text(encoding="utf-8")
        assert "canvas_preview_mode" in text
        assert "/scratchpad/drafts/" in text
        assert "present_files" in text
        for mode in ("on_request", "every_revision", "off"):
            assert mode in text


def test_operational_subagents_forbid_present_files():
    for bundle in CANVAS_BUNDLES:
        agents = sorted((ROOT / "agent_bundles" / bundle / "agents").glob("*.md"))
        assert agents
        for path in agents:
            text = path.read_text(encoding="utf-8")
            assert CANVAS_GUARD in text
            assert "present_files" in text
