"""uv MCPB: run_named_query (read-only) and run_named_write (destructive)."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from entry_ops_core.entry import resolve_pack
from entry_ops_core.named_catalog import _bind_params, execute, load_catalog
from entry_ops_core.pack import load_pack
from entry_ops_mcp.stub_store import (
    append_write,
    fixture_key,
    is_stub_mode,
    load_fixture,
)

READ_OPS = frozenset({"list", "query"})
_AUDIT_WRITE_LABELS = frozenset({"write_audit_event", "append_agent_audit_event"})


def coerce_entry_id(entry_id: str | int | None) -> str | None:
    """Studio schema may send a numeric id. Catalog work uses the string form."""
    if entry_id in (None, ""):
        return None
    if isinstance(entry_id, bool) or not isinstance(entry_id, (str, int)):
        raise ValueError("entry_id must be a string or integer")
    text = str(entry_id).strip()
    return text or None


def _params(entry_id: str | int | None, params: dict[str, Any] | None) -> dict[str, Any]:
    merged = dict(params or {})
    coerced = coerce_entry_id(entry_id)
    if coerced:
        merged["entry_id"] = coerced
    elif "entry_id" in merged:
        merged["entry_id"] = coerce_entry_id(merged.get("entry_id"))
    return merged


def _check_entry_type(pack_id: str, entry_type: str | None) -> dict[str, Any] | None:
    wanted = str(entry_type or "").strip()
    if not wanted:
        return None
    try:
        expected = load_pack(resolve_pack(pack_id)).entry_type.strip()
    except (FileNotFoundError, ValueError, OSError) as exc:
        return {"ok": False, "error": str(exc), "pack_id": pack_id, "entry_type": wanted}
    if not expected or wanted != expected:
        return {
            "ok": False,
            "error": "pack_id and entry_type are not a legal pair",
            "pack_id": pack_id,
            "entry_type": wanted,
        }
    return None


def _catalog_file(pack_id: str) -> Path:
    return resolve_pack(pack_id) / "catalog" / "catalog.yaml"


def run_named_query(
    pack_id: str,
    op: str,
    label: str | None = None,
    entry_id: str | int | None = None,
    entry_type: str | None = None,
    params: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Read-only catalog call. op is list or query."""
    kind = (op or "").strip().lower()
    if kind not in READ_OPS:
        return {"ok": False, "error": "run_named_query op must be list or query"}
    try:
        catalog_file = _catalog_file(pack_id)
    except FileNotFoundError as exc:
        return {"ok": False, "error": str(exc)}
    mismatch = _check_entry_type(pack_id, entry_type)
    if mismatch is not None:
        return mismatch
    try:
        merged = _params(entry_id, params)
    except ValueError as exc:
        return {"ok": False, "error": str(exc)}
    if kind == "query" and is_stub_mode():
        return _stub_read(pack_id, label, merged, catalog_file)
    return execute(
        op=kind,
        label=label,
        params=merged,
        catalog_file=catalog_file,
    )


def run_named_write(
    pack_id: str,
    label: str,
    params: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Destructive catalog call. Bundle permission is Ask."""
    name = (label or "").strip()
    if name == "record_checkpoint_input":
        return {
            "ok": False,
            "error": "record_checkpoint_input is not callable from run_named_write",
        }
    if name in _AUDIT_WRITE_LABELS:
        return {
            "ok": False,
            "error": f"{name} is not callable from run_named_write; use record_audit_event",
        }
    try:
        catalog_file = _catalog_file(pack_id)
    except FileNotFoundError as exc:
        return {"ok": False, "error": str(exc)}
    merged = dict(params or {})
    if is_stub_mode():
        return _stub_write(pack_id, label, merged, catalog_file)
    return execute(op="write", label=label, params=merged, catalog_file=catalog_file)


def _stub_read(
    pack_id: str,
    label: str | None,
    params: dict[str, Any],
    catalog_file: Path,
) -> dict[str, Any]:
    checked = _allow(pack_id, "reads", label, params, catalog_file)
    if not checked.get("ok"):
        return checked
    bound = checked["bound"]
    key = fixture_key(str(label), bound)
    if not key:
        return {"ok": False, "error": "stub fixture key is missing", "label": label}
    return load_fixture(pack_id, str(label), key)


def _stub_write(
    pack_id: str,
    label: str,
    params: dict[str, Any],
    catalog_file: Path,
) -> dict[str, Any]:
    checked = _allow(pack_id, "writes", label, params, catalog_file)
    if not checked.get("ok"):
        return checked
    bound = checked["bound"]
    if pack_id == "fnol_voice":
        from entry_ops_mcp.stub_store import apply_fnol_voice_write

        applied = apply_fnol_voice_write(pack_id, label, bound)
        if not applied.get("ok"):
            return applied
        append_write(pack_id, label, bound)
        return applied
    append_write(pack_id, label, bound)
    return {"ok": True, "stub": True, "label": label}


def _allow(
    pack_id: str,
    section: str,
    label: str | None,
    params: dict[str, Any],
    catalog_file: Path,
) -> dict[str, Any]:
    """Label and param check only. Does not run a handler or SQL."""
    try:
        catalog = load_catalog(catalog_file)
    except (FileNotFoundError, ValueError) as exc:
        return {"ok": False, "error": str(exc), "pack_id": pack_id}
    name = (label or "").strip()
    reads = catalog.get("reads") or {}
    writes = catalog.get("writes") or {}
    if not isinstance(reads, dict) or not isinstance(writes, dict):
        return {"ok": False, "error": "catalog reads and writes must be mappings"}
    other = writes if section == "reads" else reads
    if name in other:
        kind = "write" if section == "reads" else "query"
        return {"ok": False, "error": f"'{name}' is a {kind} label", "label": name}
    spec = (reads if section == "reads" else writes).get(name)
    if not isinstance(spec, dict):
        return {"ok": False, "error": "unknown label", "label": name or None}
    try:
        bound = _bind_params(catalog, spec, params)
    except ValueError as exc:
        return {"ok": False, "error": str(exc), "label": name}
    missing = [key for key in spec.get("required") or [] if bound.get(key) in (None, "")]
    if missing:
        return {"ok": False, "error": "missing required params", "label": name, "missing": missing}
    return {"ok": True, "bound": bound, "label": name}


def main() -> None:
    from mcp.server.fastmcp import FastMCP

    mcp = FastMCP("named-catalog-mcp")
    mcp.tool(annotations={"readOnlyHint": True, "destructiveHint": False})(run_named_query)
    mcp.tool(annotations={"readOnlyHint": False, "destructiveHint": True})(run_named_write)
    mcp.run(transport=os.getenv("MCP_TRANSPORT", "stdio"))


if __name__ == "__main__":
    main()
