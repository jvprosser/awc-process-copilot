---
name: pack_authoring
description: Author a domain pack. Operational bundles call intake_and_route against the pack intake labels. Use Example Review Specialist as a placeholder coworker.
---

A pack is `pack.yaml`, an ontology v1.1 JSON file, a playbook, and a catalog. Operational bundles call `intake_and_route` against `pack.yaml` `intake.spine_label` and `intake.signals_label`.

`routing_mode` omitted means first-match. `parallel_lanes` runs lane probes together and keeps blocking probes ahead of the first lane. A two-probe checkpoint uses `when: ASK_TRUE` and `when: ASK_FALSE` with a `checkpoint_key`.

Trino SQL is one ANSI statement. Reads use `"{catalog}"."{schema}"` and `${entry_id}`. A placeholder coworker in a draft is `Example Review Specialist` until the user names the real display string.
