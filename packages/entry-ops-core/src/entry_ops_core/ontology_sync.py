"""Compile ontology/<id>.json into pack YAML and Trino SQL. Mode 2 is read-only."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from entry_ops_core.pack import load_pack

IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
NUMERIC = frozenset({"number", "double", "currency", "integer"})
LEGACY = frozenset({"number", "string[]", "object[]"})
V11 = frozenset({"string", "enum", "double", "currency", "integer", "boolean", "date"})


@dataclass
class SyncResult:
    pack_id: str
    mode: str
    changed: bool = False
    files: dict[str, str] = field(default_factory=dict)
    glossary: dict[str, Any] = field(default_factory=dict)


def ontology_path(pack_root: Path) -> Path:
    """Use pack.yaml ``ontology:``. Fall back to ``ontology/<pack_id>.json``."""
    root = Path(pack_root)
    raw = yaml.safe_load((root / "pack.yaml").read_text(encoding="utf-8")) or {}
    if not isinstance(raw, dict):
        raise ValueError("pack.yaml must be a mapping")
    declared = str(raw.get("ontology") or "").strip()
    if not declared:
        declared = f"ontology/{raw.get('id') or root.name}.json"
    return root / declared


def load_ontology(pack_root: Path) -> dict[str, Any]:
    path = ontology_path(pack_root)
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError(f"ontology must be an object: {path}")
    fields = payload.get("fields") or {}
    if not isinstance(fields, dict):
        raise ValueError("ontology fields must be an object")
    for name, spec in fields.items():
        if not isinstance(spec, dict):
            raise ValueError(f"field {name} must be an object")
        kind = str(spec.get("type") or "")
        if kind not in V11 and kind not in LEGACY:
            raise ValueError(f"unsupported type {kind} on {name}")
    return payload


_CEL_KINDS = {
    "number": "numeric",
    "double": "numeric",
    "currency": "numeric",
    "integer": "numeric",
    "boolean": "boolean",
    "string": "string",
    "enum": "string",
    "date": "string",
    "string[]": "list",
    "object[]": "list",
    "list": "list",
}


def load_cel_field_specs(pack_root: Path, pack: Any) -> dict[str, dict[str, Any]]:
    """Tolerant ontology field specs for CEL flatten. Never raises."""
    specs: dict[str, dict[str, Any]] = {}
    fields: dict[str, Any] = {}
    payload: Any = None
    try:
        path = ontology_path(Path(pack_root))
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, ValueError, TypeError):
        payload = None
    if isinstance(payload, dict):
        raw_fields = payload.get("fields")
        if isinstance(raw_fields, dict):
            fields = raw_fields
            for name, spec in fields.items():
                if not isinstance(spec, dict):
                    continue
                kind = _CEL_KINDS.get(str(spec.get("type") or "").strip().lower())
                if not kind:
                    continue
                specs[str(name)] = {
                    "kind": kind,
                    "has_default": "default" in spec,
                    "default": spec.get("default"),
                    "nullable": bool(spec.get("nullable", False)),
                }
    graph = getattr(pack, "graph", None) or {}
    if not isinstance(graph, dict):
        graph = {}
    optional_raw = graph.get("optional_booleans") or []
    if isinstance(optional_raw, dict):
        optional_names = [str(name) for name in optional_raw]
    else:
        optional_names = [str(name) for name in optional_raw]
    for name in optional_names:
        if name not in fields:
            specs[name] = {
                "kind": "boolean",
                "has_default": False,
                "default": None,
                "nullable": True,
            }
    raw_bools = graph.get("booleans")
    if isinstance(raw_bools, dict):
        bool_names = [str(name) for name in raw_bools]
    else:
        bool_names = [str(name) for name in (raw_bools or [])]
    optional_set = set(optional_names)
    for name in bool_names:
        if name not in fields and name not in optional_set:
            specs[name] = {
                "kind": "boolean",
                "has_default": True,
                "default": False,
                "nullable": False,
            }
    return specs


def is_numeric(type_name: str) -> bool:
    return type_name in NUMERIC


def sync_pack(pack_root: Path, *, write: bool = False, init_fixtures: bool = False) -> SyncResult:
    root = Path(pack_root)
    pack = load_pack(root)
    ontology = load_ontology(root)
    glossary = _glossary(ontology)
    enabled = bool((ontology.get("sql_generation") or {}).get("enabled"))
    result = SyncResult(pack_id=pack.id, mode="codegen" if enabled else "glossary", glossary=glossary)
    if not enabled:
        return result
    planned = _codegen(root, pack.raw, ontology, init_fixtures=init_fixtures)
    result.files = planned
    result.changed = _drift(root, planned)
    if write:
        for rel, text in planned.items():
            dest = root / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text(text, encoding="utf-8")
    return result


def _glossary(ontology: dict[str, Any]) -> dict[str, Any]:
    fields = []
    for name, spec in (ontology.get("fields") or {}).items():
        fields.append(
            {
                "name": name,
                "type": spec.get("type"),
                "enum": list(spec.get("enum") or []),
                "description": spec.get("description") or "",
                "numeric": is_numeric(str(spec.get("type") or "")),
            }
        )
    return {"case_class": ontology.get("case_class"), "fields": fields}


def _codegen(
    root: Path,
    pack_raw: dict[str, Any],
    ontology: dict[str, Any],
    *,
    init_fixtures: bool,
) -> dict[str, str]:
    sql_gen = ontology.get("sql_generation") or {}
    if sql_gen.get("one_to_many") or _has_one_to_many(sql_gen):
        raise ValueError("one_to_many joins are not supported")
    tables = sql_gen.get("tables") or {}
    spine_table = _table(tables.get("spine"), "spine")
    signals_table = _table(tables.get("signals"), "signals")
    fields = ontology.get("fields") or {}
    for name in fields:
        _ident(name, "field")
    pack_id = str(pack_raw.get("id") or root.name)
    intake = dict(pack_raw.get("intake") or {})
    spine_label = str(intake.get("spine_label") or f"get_{pack_id}_spine")
    signals_label = str(intake.get("signals_label") or f"get_{pack_id}_routing_signals")
    spine_sql = _select(spine_table, _columns(fields, "spine"))
    signals_sql = _select(signals_table, _columns(fields, "signal"))
    out: dict[str, str] = {
        f"catalog/sql/{_sql_name(pack_id, 'spine')}": spine_sql + "\n",
        f"catalog/sql/{_sql_name(pack_id, 'signals')}": signals_sql + "\n",
        "pack.yaml": _pack_yaml(pack_raw, ontology),
        "catalog/catalog.yaml": _catalog_yaml(
            root,
            pack_id,
            spine_label,
            signals_label,
        ),
    }
    out.update(_fixtures(root, spine_label, signals_label, fields, init_fixtures=init_fixtures))
    return out


def _has_one_to_many(value: Any) -> bool:
    if isinstance(value, dict):
        if str(value.get("join") or value.get("relationship") or "") == "one_to_many":
            return True
        return any(_has_one_to_many(item) for item in value.values())
    if isinstance(value, list):
        return any(_has_one_to_many(item) for item in value)
    return False


def _table(spec: Any, label: str) -> dict[str, str]:
    if not isinstance(spec, dict):
        raise ValueError(f"sql_generation.tables.{label} is required")
    table = str(spec.get("table") or "")
    key = str(spec.get("key_column") or "")
    _ident(table, "table")
    _ident(key, "key_column")
    return {"table": table, "key_column": key}


def _ident(name: str, kind: str) -> None:
    if not IDENT.match(name):
        raise ValueError(f"{kind} is not an identifier: {name}")


def _columns(fields: dict[str, Any], group: str) -> list[tuple[str, dict[str, Any]]]:
    chosen = []
    for name, spec in fields.items():
        if _group(name, spec) == group:
            chosen.append((name, spec))
    return chosen


def _group(name: str, spec: dict[str, Any]) -> str:
    declared = str(spec.get("group") or "").strip()
    if declared in {"spine", "signal"}:
        return declared
    source = str(spec.get("source") or "")
    if source.startswith("signals."):
        return "signal"
    return "spine"


def _select(table: dict[str, str], columns: list[tuple[str, dict[str, Any]]]) -> str:
    pieces = [_expr(name, spec) for name, spec in columns] or [table["key_column"]]
    select = ", ".join(pieces)
    return (
        f"SELECT {select} FROM \"{{catalog}}\".\"{{schema}}\".{table['table']} "
        f"WHERE {table['key_column']} = ${{entry_id}}"
    )


def _expr(name: str, spec: dict[str, Any]) -> str:
    source = str(spec.get("source") or f"spine.{name}")
    column = source.split(".", 1)[-1]
    _ident(column, "column")
    kind = str(spec.get("type") or "string")
    if kind in {"double", "currency", "number"}:
        return f"COALESCE(CAST({column} AS DOUBLE), {_num(spec.get('default'), 0.0)}) AS {name}"
    if kind == "integer":
        return f"COALESCE(CAST({column} AS BIGINT), {_num(spec.get('default'), 0)}) AS {name}"
    if kind == "boolean":
        default = "TRUE" if spec.get("default") is True else "FALSE"
        if spec.get("column_is_native_boolean") is True:
            return f"COALESCE({column}, {default}) AS {name}"
        return (
            "COALESCE(TRY_CAST("
            f"{column} AS BOOLEAN), LOWER(TRIM(CAST({column} AS VARCHAR))) "
            "IN ('true', '1', 't', 'yes', 'y'), "
            f"{default}) AS {name}"
        )
    default = spec.get("default")
    text = "" if default is None else str(default).replace("'", "''")
    return f"COALESCE(CAST({column} AS VARCHAR), '{text}') AS {name}"


def _num(value: Any, fallback: float | int) -> str:
    if isinstance(fallback, int) and not isinstance(value, float):
        try:
            return str(int(value if value is not None else fallback))
        except (TypeError, ValueError):
            return str(fallback)
    try:
        return str(float(value if value is not None else fallback))
    except (TypeError, ValueError):
        return str(float(fallback))


def _sql_name(pack_id: str, kind: str) -> str:
    if kind == "spine":
        return f"get_{pack_id}_spine.sql"
    return f"get_{pack_id}_routing_signals.sql"


def _pack_yaml(raw: dict[str, Any], ontology: dict[str, Any]) -> str:
    updated = dict(raw)
    graph = dict(updated.get("graph") or {})
    fields = ontology.get("fields") or {}
    booleans = sorted(name for name, spec in fields.items() if spec.get("type") == "boolean")
    literals = sorted(name for name in fields if name not in booleans)
    if ontology.get("case_class"):
        graph["case_class"] = ontology["case_class"]
    graph["booleans"] = booleans
    graph["literals"] = literals
    updated["graph"] = graph
    return yaml.safe_dump(updated, sort_keys=False)


def _catalog_yaml(root: Path, pack_id: str, spine_label: str, signals_label: str) -> str:
    path = root / "catalog" / "catalog.yaml"
    catalog: dict[str, Any] = {}
    if path.is_file():
        loaded = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        if isinstance(loaded, dict):
            catalog = loaded
    reads = dict(catalog.get("reads") or {})
    reads[spine_label] = {
        "sql": f"sql/{_sql_name(pack_id, 'spine')}",
        "shape": "generic_spine",
        "required": ["entry_id"],
    }
    reads[signals_label] = {
        "sql": f"sql/{_sql_name(pack_id, 'signals')}",
        "shape": "generic_signals",
        "checkpoints": True,
        "required": ["entry_id"],
    }
    catalog["reads"] = reads
    catalog.setdefault("writes", catalog.get("writes") or {})
    return yaml.safe_dump(catalog, sort_keys=False)


def _fixtures(
    root: Path,
    spine_label: str,
    signals_label: str,
    fields: dict[str, Any],
    *,
    init_fixtures: bool,
) -> dict[str, str]:
    out: dict[str, str] = {}
    specs = (
        (spine_label, "spine"),
        (signals_label, "signal"),
    )
    for label, group in specs:
        folder = root / "fixtures" / label
        files = sorted(folder.glob("*.json")) if folder.is_dir() else []
        if not files and init_fixtures:
            skeleton = _skeleton(fields, group)
            out[f"fixtures/{label}/1001.json"] = json.dumps(skeleton, indent=2) + "\n"
            continue
        for path in files:
            payload = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(payload, dict):
                continue
            patched = _patch_fixture(payload, fields, group)
            rel = str(path.relative_to(root))
            out[rel] = json.dumps(patched, indent=2) + "\n"
    return out


def _skeleton(fields: dict[str, Any], group: str) -> dict[str, Any]:
    body = {name: spec.get("default") for name, spec in fields.items() if _group(name, spec) == group}
    if group == "spine":
        return {"spine": body}
    return {"signals": body}


def _patch_fixture(payload: dict[str, Any], fields: dict[str, Any], group: str) -> dict[str, Any]:
    updated = json.loads(json.dumps(payload))
    if group == "spine":
        target = updated.setdefault("spine", {})
        if not isinstance(target, dict):
            return updated
    else:
        inner = updated.get("signals")
        target = inner if isinstance(inner, dict) else updated
    for name, spec in fields.items():
        if _group(name, spec) != group or name in target:
            continue
        if "default" in spec:
            target[name] = spec.get("default")
    return updated


def _drift(root: Path, planned: dict[str, str]) -> bool:
    for rel, text in planned.items():
        path = root / rel
        if not path.is_file() or path.read_text(encoding="utf-8") != text:
            return True
    return False
