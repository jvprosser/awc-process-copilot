"""Evaluate playbook CEL expressions against a case JSON document."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Mapping

import celpy
from celpy.adapter import json_to_cel

_ENV = celpy.Environment()
_PROGRAMS: dict[str, Any] = {}


def coerce_optional_bool(value: Any) -> Any:
    """Strict bool map. Unrecognized values stay untouched."""
    if isinstance(value, bool):
        return value
    if isinstance(value, int):
        if value == 1:
            return True
        if value == 0:
            return False
        return value
    if isinstance(value, str):
        text = value.strip().lower()
        if text in {"true", "1", "yes"}:
            return True
        if text in {"false", "0", "no"}:
            return False
        return value
    return value


def flatten_case(
    case: dict[str, Any],
    field_specs: Mapping[str, Mapping[str, Any]] | None = None,
) -> dict[str, Any]:
    """Lift nested signals onto the root the same way YAML get_path did."""
    out = {k: v for k, v in case.items() if k != "signals"}
    nested = case.get("signals")
    if isinstance(nested, dict):
        inner = nested.get("signals") if isinstance(nested.get("signals"), dict) else nested
        if isinstance(inner, dict):
            for key, val in inner.items():
                if key == "signals":
                    continue
                cur = out.get(key)
                empty = cur is None or cur is False or cur == [] or cur == ""
                if empty:
                    if val not in (None, False, "", []):
                        out[key] = val
                    elif cur is None:
                        out[key] = val
    if field_specs:
        for key, spec in field_specs.items():
            if not isinstance(spec, Mapping):
                continue
            kind = spec.get("kind")
            has_default = bool(spec.get("has_default"))
            nullable = bool(spec.get("nullable"))
            if kind == "list":
                if not isinstance(out.get(key), list):
                    if has_default and not nullable:
                        default = spec.get("default")
                        out[key] = list(default) if isinstance(default, list) else []
                continue
            if kind == "string":
                if key not in out or out[key] is None:
                    if has_default and not nullable:
                        out[key] = str(spec.get("default"))
                    continue
                value = out[key]
                if isinstance(value, datetime):
                    out[key] = value.date().isoformat()
                elif isinstance(value, date):
                    out[key] = value.isoformat()
                elif not isinstance(value, (list, dict, bool)):
                    out[key] = str(value).strip()
                continue
            if kind == "numeric":
                if key not in out or out[key] is None or out[key] == "":
                    if has_default and not nullable:
                        out[key] = float(spec.get("default"))
                    continue
                raw = out[key]
                if isinstance(raw, bool):
                    continue
                if isinstance(raw, (int, float)):
                    out[key] = float(raw)
                elif isinstance(raw, str):
                    try:
                        out[key] = float(raw.strip())
                    except ValueError:
                        continue
                continue
            if kind == "boolean":
                if key not in out or out[key] is None or out[key] == "":
                    if has_default and not nullable:
                        out[key] = bool(spec.get("default"))
                    continue
                out[key] = coerce_optional_bool(out[key])
    out["eval_date"] = date.today().isoformat()
    return out


def compile_cel(expr: str) -> Any:
    text = (expr or "").strip()
    if not text:
        raise ValueError("CEL expression is empty")
    program = _PROGRAMS.get(text)
    if program is None:
        program = _ENV.program(_ENV.compile(text))
        _PROGRAMS[text] = program
    return program


def _from_cel(value: Any) -> Any:
    if value is None:
        return None
    name = type(value).__name__
    if name == "NullType":
        return None
    if name == "BoolType" or isinstance(value, bool):
        return bool(value)
    if name in {"IntType", "UintType"}:
        return int(value)
    if name == "DoubleType":
        return float(value)
    if name == "StringType":
        return str(value)
    if name in {"ListType"} or isinstance(value, list):
        return [_from_cel(item) for item in value]
    if name in {"MapType"} or isinstance(value, dict):
        converted = {}
        for key, item in value.items():
            native_key = _from_cel(key)
            converted[native_key if isinstance(native_key, str) else str(native_key)] = _from_cel(item)
        return converted
    if isinstance(value, int):
        return int(value)
    if isinstance(value, float):
        return float(value)
    if isinstance(value, str):
        return str(value)
    return value


def eval_cel_value(
    expr: str,
    case: Mapping[str, Any],
    *,
    field_specs: Mapping[str, Mapping[str, Any]] | None = None,
) -> Any:
    """Evaluate CEL and return the native Python value."""
    program = compile_cel(expr)
    activation = json_to_cel(flatten_case(dict(case), field_specs))
    return _from_cel(program.evaluate(activation))


def eval_cel(
    expr: str,
    case: Mapping[str, Any],
    *,
    field_specs: Mapping[str, Mapping[str, Any]] | None = None,
) -> bool:
    """Return True when the CEL expression is true on the flattened case JSON."""
    return bool(eval_cel_value(expr, case, field_specs=field_specs))
