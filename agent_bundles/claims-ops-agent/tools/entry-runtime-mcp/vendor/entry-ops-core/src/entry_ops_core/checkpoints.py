"""Playbook checkpoint keys. Seeding uses the playbook already loaded for the route."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml


def get_allowed_checkpoints(playbook: dict[str, Any] | str) -> dict[str, list[str] | None]:
    """Return ``{checkpoint_key: allowed_values | None}``.

    A string argument is a pack id and reads that pack's playbook. A dict is
    the playbook object already loaded by ``route_claim``.
    """
    if isinstance(playbook, str):
        from entry_ops_core.entry import resolve_pack

        path = resolve_pack(playbook) / "playbook" / "playbook.yaml"
        loaded = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
        if not isinstance(loaded, dict):
            raise ValueError(f"playbook must be a mapping: {path}")
        return _from_actions(loaded.get("actions") or {})
    return _from_actions(playbook.get("actions") or {})


def seed_checkpoints(case: dict[str, Any], playbook: dict[str, Any]) -> None:
    """Fill declared keys missing from the case with ``""`` before CEL runs."""
    current = case.get("checkpoints")
    if not isinstance(current, dict):
        current = {}
    else:
        current = {
            str(key): "" if value is None else str(value)
            for key, value in current.items()
            if key != "response_notes"
        }
    for key in get_allowed_checkpoints(playbook):
        if key not in current:
            current[key] = ""
    case["checkpoints"] = current


def _from_actions(actions: Any) -> dict[str, list[str] | None]:
    found: dict[str, list[str] | None] = {}
    if not isinstance(actions, dict):
        return found
    for spec in actions.values():
        rows = spec if isinstance(spec, list) else [spec]
        for action in rows:
            if not isinstance(action, dict):
                continue
            key = str(action.get("checkpoint_key") or "").strip()
            if not key:
                continue
            raw = action.get("allowed_values")
            values = None if not raw else [str(item) for item in raw]
            if key in found and found[key] != values:
                raise ValueError(
                    f"checkpoint_key {key} is declared with conflicting allowed_values"
                )
            found[key] = values
    return found
