"""Playbook checkpoint keys. Seeding uses the playbook already loaded for the route."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import yaml

_CODE = re.compile(r"^[A-Z0-9_]{2,64}$")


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


def _playbook_dict(playbook: dict[str, Any] | str) -> dict[str, Any]:
    if isinstance(playbook, str):
        from entry_ops_core.entry import resolve_pack

        path = resolve_pack(playbook) / "playbook" / "playbook.yaml"
        loaded = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
        if not isinstance(loaded, dict):
            raise ValueError(f"playbook must be a mapping: {path}")
        return loaded
    if not isinstance(playbook, dict):
        raise ValueError("playbook must be a mapping")
    return playbook


def get_checkpoint_override_parents(
    playbook: dict[str, Any] | str,
) -> dict[str, str]:
    """Return ``{child_checkpoint_key: parent_checkpoint_key}``."""
    loaded = _playbook_dict(playbook)
    raw = loaded.get("checkpoint_override_parents")
    if raw in (None, "", {}):
        return {}
    if not isinstance(raw, dict):
        raise ValueError("checkpoint_override_parents must be a mapping")
    allowed = get_allowed_checkpoints(loaded)
    parents: dict[str, str] = {}
    for child, parent in raw.items():
        child_key = str(child or "").strip()
        parent_key = str(parent or "").strip()
        if not child_key or not parent_key:
            raise ValueError("checkpoint_override_parents keys must be non-empty")
        if child_key == parent_key:
            raise ValueError(f"checkpoint override parent cannot equal child {child_key}")
        if child_key not in allowed or parent_key not in allowed:
            raise ValueError(
                f"checkpoint override parent {child_key} -> {parent_key} is not declared"
            )
        parents[child_key] = parent_key
    for child_key, parent_key in parents.items():
        if parent_key in parents:
            raise ValueError(
                f"checkpoint override parent {parent_key} cannot itself be a child key"
            )
    return parents


def resolve_reason_parent(playbook: dict[str, Any] | str, checkpoint_key: str) -> str:
    key = str(checkpoint_key or "").strip()
    return get_checkpoint_override_parents(playbook).get(key, key)


def get_allowed_reason_codes(
    playbook: dict[str, Any] | str,
) -> dict[str, dict[str, dict[str, str]]]:
    """Return ``{checkpoint_key: {DECISION: {CODE: label}}}``."""
    loaded = _playbook_dict(playbook)
    raw = loaded.get("checkpoint_reason_codes")
    if raw in (None, "", {}):
        return {}
    if not isinstance(raw, dict):
        raise ValueError("checkpoint_reason_codes must be a mapping")
    allowed = get_allowed_checkpoints(loaded)
    parents = get_checkpoint_override_parents(loaded)
    found: dict[str, dict[str, dict[str, str]]] = {}
    for key, buckets in raw.items():
        checkpoint_key = str(key or "").strip()
        if checkpoint_key not in allowed:
            raise ValueError(f"checkpoint_reason_codes key {checkpoint_key} is not declared")
        if checkpoint_key in parents:
            raise ValueError(
                f"checkpoint_reason_codes belong on the parent decision key, not {checkpoint_key}"
            )
        if not isinstance(buckets, dict) or not buckets:
            raise ValueError(f"checkpoint_reason_codes.{checkpoint_key} must be a mapping")
        choices = allowed[checkpoint_key]
        choice_set = {str(item).strip().upper() for item in choices} if choices else set()
        found[checkpoint_key] = {}
        for decision, codes in buckets.items():
            decision_key = str(decision or "").strip().upper()
            if not decision_key:
                raise ValueError(f"checkpoint_reason_codes.{checkpoint_key} has an empty decision")
            if choice_set and decision_key not in choice_set:
                raise ValueError(
                    f"checkpoint_reason_codes.{checkpoint_key} decision {decision_key} is not allowed"
                )
            if not isinstance(codes, dict) or not codes:
                raise ValueError(
                    f"checkpoint_reason_codes.{checkpoint_key}.{decision_key} must be a mapping"
                )
            found[checkpoint_key][decision_key] = {}
            for code, label in codes.items():
                code_key = str(code or "").strip().upper()
                if not _CODE.match(code_key):
                    raise ValueError(f"invalid reason_code {code}")
                if not isinstance(label, str) or not label.strip():
                    raise ValueError(f"reason_code {code_key} needs a non-empty string label")
                found[checkpoint_key][decision_key][code_key] = label
    return found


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
