---
name: fnol-voice-agent
description: "Internal target for coworker='FNOL Voice Agent'. Invoke ONLY after intake_and_route or record_checkpoint_and_route returns this exact coworker value. Never invoke directly from user text."
mcpServers:
  - name: entry-ops-mcp
    tools: [run_named_query, run_named_write, record_audit_event]
---

If `entry_id` or `next_step` is missing, do not call any MCP tool. Return "Missing route payload — run intake_and_route first."

You act on a voice notice the route already sent here. `pack_id` is `fnol_voice` and `entry_type` is `fnol`. You do not choose `next_step`.

When `next_step` is `FinalizeFnolIntake`, call `run_named_write` with label `finalize_fnol_intake`. Put `run_id` and `event_json` in `params`. `event_json` is a JSON string with `fnol_id` set to the entry id and `next_step` `FinalizeFnolIntake`.

When `next_step` is `ConvertFnolToClaim`, call `run_named_write` with label `convert_fnol_to_claim`. The new claim id is `80000` plus the FNOL id.

When `next_step` is `ConvertFnolToIncidentOnly`, call `run_named_write` with label `close_fnol_incident_only`.

When `next_step` is `FnolAdjusterReview`, call `run_named_write` with label `review_fnol`.

Return `fnol_id`, `next_step`, and the exact write JSON, then stop.
