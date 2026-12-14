---
name: claims
description: Auto claims use pack_id claims and entry_type claim. Call intake_and_route first. Only the returned coworker selects a subagent.
---

Auto claims use `pack_id` `claims` and `entry_type` `claim`. Call `entry-ops-mcp__intake_and_route(pack_id="claims", entry_type="claim", entry_id="<id>")` first. Only the returned `coworker` selects a subagent.
