### Engineering Task (Locked): Restore Full `agent_bundles/pack-studio-copilot` from `1508ed1` & Update Skill Guard (9 → 10)

#### Scope & Boundaries
- Restore the complete 5-file `agent_bundles/pack-studio-copilot/` bundle definition from commit `1508ed1` and update `tests/test_bundle_routing_guards.py` for the 10th `SKILL.md` file.
- Do **not** modify `claims-copilot`, `underwriting-copilot`, `finserv-copilot`, `fnol-voice-copilot`, `packages/entry-ops-core`, `mcp_tools/entry-ops-mcp`, or `mcp_tools/pack-authoring-mcp`.
- Do **not** hand-edit `agent_bundles/pack-studio-copilot/tools/` — let `scripts/build_awc_bundles.py` stage it.

#### Steps
1. **Restore all 5 bundle files under `agent_bundles/pack-studio-copilot/` from commit `1508ed1`:**
   - `AGENTS.md`: Restore the single-agent 5-step compiler loop prompt (no `agents/` directory), updating all MCP tool references to use the full Agent Studio prefix (`pack-authoring-mcp__list_packs_and_bundles`, `pack-authoring-mcp__inspect_pack`, `pack-authoring-mcp__stage_pack_files`, `pack-authoring-mcp__sync_ontology_in_workspace`, `pack-authoring-mcp__introspect_trino_schema`, `pack-authoring-mcp__preview_pack_read`, `pack-authoring-mcp__validate_pack_draft`, `pack-authoring-mcp__simulate_pack_diff`, `pack-authoring-mcp__export_pack_patch`, `pack-authoring-mcp__create_pack_pull_request`).
   - `config.json`: Restore from `1508ed1` (`specVersion: "1.2.0"`, `egressRules` with `${user_config.trino_host}`, `${user_config.git_api_host}`, `pypi.org`, and `files.pythonhosted.org`, `mcpServers` listing `pack-authoring-mcp` and all 10 tools, all 8 `user_config` keys with `knox_jwt` and `git_token` `"sensitive": true`, `"allow"` on tools 1–9, and `"ask"` on `pack-authoring-mcp__create_pack_pull_request`).
   - `mcp.json`: Restore from `1508ed1` (`mcpb` pointing to `tools/pack-authoring-mcp` and forwarding all 8 `${user_config.*}` keys).
   - `guardrails.yaml`: Restore from `1508ed1` (PII masking scoped to user-visible ingress/egress text and Pack Studio intent scope).
   - `skills/pack_authoring/SKILL.md`: Restore from `1508ed1`, confirming valid YAML frontmatter at byte 0, presence of the string `intake_and_route`, and zero live operational specialist names (including `FNOL Voice Agent`; keep `Example Review Specialist`).

2. **Update `tests/test_bundle_routing_guards.py`:**
   - Add `agent_bundles/pack-studio-copilot/skills/pack_authoring/SKILL.md` to the expected `SKILL.md` path set / bump the expected skill count from `9` to `10`.
   - Keep `pack-studio-copilot` excluded from the operational orchestrator/subagent and `entry-ops-mcp__*` permission tuples.

3. **Rebuild & Verify:**
   - Run `python3 scripts/build_awc_bundles.py --bundle pack-studio-copilot` and confirm `_audit_archive` passes and archive size is `<= 64 MiB`.
   - Verify archive members:
     `tar -tzf agent_bundles/pack-studio-copilot.tar.gz | grep -E '^(\./)?(AGENTS\.md|config\.json|mcp\.json|guardrails\.yaml|skills/pack_authoring/SKILL\.md)$'`
     Confirm all 5 files are present at the archive root/expected paths alongside `tools/pack-authoring-mcp/`.
   - Run `python3 -m pytest tests/` (plus `mcp_tools/pack-authoring-mcp` tests) and report exact pass counts.