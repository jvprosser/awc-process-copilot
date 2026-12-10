"""Render claims message templates. Placeholders are $names, filled by the handler."""

from __future__ import annotations

from string import Template
from typing import Any

import yaml

from entry_ops_core.paths import current_pack


def render_claim_message(name: str, values: dict[str, str] | None = None) -> Any:
    pack = current_pack()
    if pack is None:
        return None
    path = pack.root / "templates.yaml"
    if not path.is_file():
        return None
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if name not in data:
        raise ValueError(f"unknown claims template {name}")
    vals = {key: "" if value is None else str(value) for key, value in (values or {}).items()}
    return _render_node(data[name], vals)


def _render_node(node: Any, values: dict[str, str]) -> Any:
    if isinstance(node, str):
        try:
            return Template(node).substitute(values).strip()
        except KeyError as exc:
            raise ValueError(f"claims template missing {exc}") from exc
    if isinstance(node, dict):
        return {str(key): _render_node(value, values) for key, value in node.items()}
    raise ValueError("claims template must be a string or a map of strings")
