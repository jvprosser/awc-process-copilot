"""Normalize MCP spine/signals into one case JSON document for playbook probes."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from entry_ops_core.graph.cel_rules import coerce_optional_bool, eval_cel_value, flatten_case
from entry_ops_core.ontology_sync import load_cel_field_specs
from entry_ops_core.pack import Pack
from entry_ops_core.studio_io import normalize_signals_payload, normalize_spine_payload


def build_claim_graph(
    claim_id: int | str,
    *,
    spine: dict[str, Any] | str | None = None,
    signals: dict[str, Any] | str | None = None,
    pack: Pack | None = None,
    pack_root: Path | str | None = None,
) -> dict[str, Any]:
    """Return a case JSON document (Studio tool name unchanged)."""
    if spine is None:
        raise ValueError("Provide spine dict")
    if pack is None:
        raise ValueError("pack is required — no implicit claims fallback")
    field_specs = load_cel_field_specs(Path(pack_root), pack) if pack_root is not None else None
    return build_pack_case(
        claim_id,
        pack=pack,
        spine=spine,
        signals=signals or {},
        field_specs=field_specs,
    )


def build_case_graph(
    case_id: int | str,
    *,
    pack: Pack,
    spine: dict[str, Any] | str | None = None,
    signals: dict[str, Any] | str | None = None,
) -> dict[str, Any]:
    """Pack-driven case JSON (Studio still calls this via build_claim_graph)."""
    return build_pack_case(
        case_id,
        pack=pack,
        spine=spine or {},
        signals=signals or {},
        field_specs=load_cel_field_specs(pack.root, pack),
    )


def _raw_spine(spine: dict[str, Any] | str | None) -> dict[str, Any] | None:
    if isinstance(spine, dict):
        return spine
    if isinstance(spine, str):
        try:
            parsed = json.loads(spine)
        except json.JSONDecodeError:
            return None
        if isinstance(parsed, dict):
            return parsed
    return None


def _present(value: Any) -> bool:
    return value is not None and value != ""


def _lookup_path(path: str, spine: dict[str, Any], signals: dict[str, Any]) -> tuple[bool, Any]:
    if not isinstance(path, str) or "." not in path:
        return False, None
    root, key = path.split(".", 1)
    source = signals if root == "signals" else spine if root == "spine" else None
    if not isinstance(source, dict) or key not in source:
        return False, None
    return True, source.get(key)


def build_pack_case(
    case_id: int | str,
    *,
    pack: Pack | None = None,
    spine: dict[str, Any] | str | None = None,
    signals: dict[str, Any] | str | None = None,
    field_specs: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    if pack is None:
        raise ValueError("pack is required — no implicit claims fallback")
    raw_spine = _raw_spine(spine)
    if raw_spine is not None and isinstance(raw_spine.get("case_exists"), bool):
        explicit_case_exists = raw_spine["case_exists"]
    else:
        explicit_case_exists = True
    spine = normalize_spine_payload(spine or {})
    signals = normalize_signals_payload(signals or {})
    merged: dict[str, Any] = {}
    if isinstance(spine, dict):
        inner = spine.get("spine") if isinstance(spine.get("spine"), dict) else spine
        merged.update(inner)
    if isinstance(signals, dict):
        inner_s = signals.get("signals") if isinstance(signals.get("signals"), dict) else signals
        merged.update(inner_s)

    graph = pack.graph or {}
    case: dict[str, Any] = {
        "claim_id": str(case_id),
        "case_id": str(case_id),
        pack.case_id_param: str(case_id),
        "case_exists": explicit_case_exists,
        "case_class": str(graph.get("case_class") or "Case"),
        "checkpoints": _checkpoints(signals if isinstance(signals, dict) else merged),
    }
    for alias in graph.get("id_aliases") or []:
        case[str(alias)] = str(case_id)

    exclude_keys = {str(key) for key in (graph.get("exclude_keys") or [])}
    skip_leftovers: set[str] = {"checkpoints"}
    for field in _field_names(graph.get("literals")):
        if field in exclude_keys or field == "checkpoints":
            continue
        case[field] = merged.get(field)
    for field in _field_names(graph.get("booleans")):
        value = merged.get(field)
        if value is None or value == "":
            case[field] = False
        else:
            case[field] = coerce_optional_bool(value)
    for field in _field_names(graph.get("optional_booleans")):
        if field in merged and merged[field] is not None and merged[field] != "":
            case[field] = coerce_optional_bool(merged[field])
        else:
            case.pop(field, None)
            skip_leftovers.add(field)

    for entry in graph.get("source_fallbacks") or []:
        if not isinstance(entry, dict):
            continue
        name = str(entry.get("name") or "")
        if not name:
            continue
        if name in case and _present(case.get(name)):
            skip_leftovers.add(name)
            continue
        found = None
        matched = False
        for path in entry.get("from") or []:
            exists, value = _lookup_path(str(path), spine, signals)
            if exists and _present(value):
                found = value
                matched = True
                break
        coerce = str(entry.get("coerce") or "")
        if coerce == "id_str":
            case[name] = str(found).strip() if matched else ""
            skip_leftovers.add(name)
        elif coerce == "optional_bool":
            if matched:
                case[name] = coerce_optional_bool(found)
            else:
                case.pop(name, None)
            skip_leftovers.add(name)

    case["spine"] = spine
    case["signals"] = signals
    case.update(
        {
            key: value
            for key, value in merged.items()
            if key not in case and key not in skip_leftovers and key not in exclude_keys
        }
    )

    specs = field_specs or {}
    for key in list(case):
        spec = specs.get(key) or {}
        if spec.get("kind") != "boolean":
            continue
        if case[key] is None or case[key] == "":
            if spec.get("nullable"):
                del case[key]
            elif spec.get("has_default"):
                case[key] = bool(spec.get("default"))
        else:
            case[key] = coerce_optional_bool(case[key])

    flat = flatten_case(case, field_specs=field_specs)
    for entry in graph.get("derived_cel") or []:
        if not isinstance(entry, dict):
            continue
        name = str(entry.get("name") or "")
        expr = str(entry.get("cel") or "").strip()
        if not name or not expr:
            continue
        when_missing = bool(entry.get("when_missing"))
        skip_if_null = bool(entry.get("skip_if_null"))
        if when_missing and name in flat and flat[name] is not None and flat[name] != "":
            continue
        value = eval_cel_value(expr, flat, field_specs=None)
        if skip_if_null and value is None:
            case.pop(name, None)
            flat.pop(name, None)
            continue
        case[name] = value
        flat[name] = value
    return case


def _field_names(mapping_or_list: Any) -> list[str]:
    if isinstance(mapping_or_list, dict):
        return [str(k) for k in mapping_or_list]
    return [str(x) for x in (mapping_or_list or [])]


def _checkpoints(signals: dict[str, Any]) -> dict[str, str]:
    raw = None
    if isinstance(signals, dict):
        raw = signals.get("checkpoints")
        inner = signals.get("signals")
        if not isinstance(raw, dict) and isinstance(inner, dict):
            raw = inner.get("checkpoints")
    if not isinstance(raw, dict):
        return {}
    return {
        str(key): "" if value is None else str(value)
        for key, value in raw.items()
        if str(key) != "response_notes"
    }
