"""Read a compiled checkpoint precedent file. Does not route or write."""

from __future__ import annotations

from typing import Any

from entry_ops_core.checkpoints import get_allowed_checkpoints
from entry_ops_core.entry import resolve_pack


def read_checkpoint_precedent(pack_id: str, checkpoint_key: str) -> dict[str, Any]:
    """Return the reviewed markdown for one declared checkpoint, if it exists."""
    pack = str(pack_id or "").strip()
    key = str(checkpoint_key or "").strip()
    if not pack:
        return {"ok": False, "error": "pack_id is required"}
    if not key or "/" in key or ".." in key:
        return {"ok": False, "error": "checkpoint_key escapes precedents"}
    try:
        pack_dir = resolve_pack(pack)
        allowed = get_allowed_checkpoints(pack)
    except (OSError, ValueError, FileNotFoundError) as exc:
        return {"ok": False, "error": str(exc)}
    if key not in allowed:
        return {"ok": False, "error": f"unknown checkpoint_key {key}"}
    precedents_dir = (pack_dir / "precedents").resolve()
    target = (precedents_dir / f"{key}.md").resolve()
    if target.parent != precedents_dir:
        return {"ok": False, "error": "checkpoint_key escapes precedents"}
    if not target.is_file():
        return {
            "ok": True,
            "found": False,
            "pack_id": pack,
            "checkpoint_key": key,
            "precedent_markdown": "",
        }
    return {
        "ok": True,
        "found": True,
        "pack_id": pack,
        "checkpoint_key": key,
        "precedent_markdown": target.read_text(encoding="utf-8"),
    }


get_checkpoint_precedent = read_checkpoint_precedent
