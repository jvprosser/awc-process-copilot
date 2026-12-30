"""Allow-listed named query and named write.

The allow-list is ``catalog/catalog.yaml``. ``package: fixtures`` reads JSON.
Every other package runs a SQL file (``sql:``) or a procedure (``handler:``)
declared by that catalog's ``handlers:`` field. Handler modules load only when
a handler label runs. This module does not start MCP and does not import a
database driver at import time.
"""

from __future__ import annotations

import importlib
import importlib.util
import json
import os
import re
import sys
from pathlib import Path
from typing import Any, Callable

import yaml

from entry_ops_core.studio_io import workflow_data_dir

_IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_CATALOG_IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_-]*$")
_PLACEHOLDER = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")
_READ_PREFIXES = ("select", "with", "show", "describe")
_WRITE_PREFIXES = ("insert", "update", "delete")
_ALIAS_KEYS = frozenset({"case_id", "claim_id", "fnol_id", "submission_id", "entry_id"})

QueryFn = Callable[[str], list[dict[str, Any]]]
DmlFn = Callable[[str], str]


def catalog_path(root: Path | None = None) -> Path:
    base = root if root is not None else workflow_data_dir()
    return Path(base) / "catalog" / "catalog.yaml"


def load_catalog(path: Path | None = None) -> dict[str, Any]:
    file = path or catalog_path()
    if not file.is_file():
        raise FileNotFoundError(f"named catalog not found: {file}")
    raw = yaml.safe_load(file.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError(f"named catalog must be a mapping: {file}")
    raw["_path"] = file
    return raw


def _catalog_pack_id(catalog: dict[str, Any], package: str) -> str:
    return str(catalog.get("package") or package or "").strip() or package


def execute(
    *,
    op: str,
    label: str | None = None,
    params: dict[str, Any] | None = None,
    catalog_file: Path | None = None,
    handlers: dict[str, Callable[[dict[str, Any]], str]] | None = None,
    query_rows: QueryFn | None = None,
    execute_dml: DmlFn | None = None,
) -> dict[str, Any]:
    """Run one allow-listed label. ``op`` is query, write, or list."""
    try:
        catalog = load_catalog(catalog_file)
    except (FileNotFoundError, ValueError, yaml.YAMLError) as exc:
        return _error(str(exc))

    raw_package = catalog.get("package")
    package = str(raw_package).strip() if raw_package not in (None, "") else ""

    kind = (op or "").strip().lower()
    if kind in {"list", "list_named_queries"}:
        return _list_payload(catalog)
    if kind not in {"query", "read", "write"}:
        return _error("op must be query, write, or list", op=kind or None)

    section = "reads" if kind in {"query", "read"} else "writes"
    name = (label or "").strip()
    reads = catalog.get("reads") or {}
    writes = catalog.get("writes") or {}
    if not isinstance(reads, dict) or not isinstance(writes, dict):
        return _error("catalog reads and writes must be mappings")
    if name in (writes if section == "reads" else reads):
        other_op = "write" if section == "reads" else "query"
        return _error(f"'{name}' is a {other_op} label", label=name)
    spec = (reads if section == "reads" else writes).get(name)
    if not isinstance(spec, dict):
        known = sorted((reads if section == "reads" else writes))
        return _error("unknown label", label=name or None, known_labels=known)

    try:
        bound = _bind_params(catalog, spec, params or {})
    except ValueError as exc:
        return _error(str(exc), label=name)

    missing = [key for key in spec.get("required") or [] if bound.get(key) in (None, "")]
    if missing:
        return _error("missing required params", label=name, missing=missing)

    label_kind = "read" if section == "reads" else "write"
    sources = [key for key in ("handler", "sql", "fixture") if spec.get(key)]
    if spec.get("fixture_write") is True:
        sources.append("fixture_write")
    if len(sources) != 1:
        return _error("label needs exactly one of handler, sql, or fixture", label=name)
    if package == "fixtures":
        if sources[0] not in {"fixture", "fixture_write"}:
            return _error("fixture package labels must set fixture or fixture_write", label=name)
        return _run_fixture(catalog, name, spec, bound, kind=label_kind)
    if sources[0] in {"fixture", "fixture_write"}:
        return _error("fixture labels require package fixtures", label=name)
    if sources[0] == "handler":
        return _run_handler(
            catalog,
            name,
            spec,
            bound,
            package=package,
            kind=label_kind,
            handlers=handlers,
        )
    if "sql" in spec:
        return _run_sql(
            catalog,
            name,
            spec,
            bound,
            kind="read" if section == "reads" else "write",
            query_rows=query_rows,
            execute_dml=execute_dml,
        )
    return _error("label needs handler or sql", label=name)


def render_sql(sql: str, bound: dict[str, Any]) -> str:
    """Substitute ${name} placeholders. Values are already validated."""

    def repl(match: re.Match[str]) -> str:
        key = match.group(1)
        if key not in bound or bound[key] in (None, ""):
            raise ValueError(f"SQL placeholder ${{{key}}} has no value")
        return str(bound[key])

    rendered = _PLACEHOLDER.sub(repl, sql)
    if "${" in rendered or ";" in rendered:
        raise ValueError("SQL must be one statement with known placeholders only")
    return rendered.strip()


def prepare_sql(sql: str, bound: dict[str, Any], spec: dict[str, Any] | None = None) -> tuple[str, list[Any]]:
    """Trino text plus bound values. Identifiers are quoted; values become ``?``."""
    if ";" in sql:
        raise ValueError("SQL must be one statement with known placeholders only")
    catalog_name = (os.getenv("TRINO_CATALOG") or "iceberg-base").strip()
    schema = str(bound.get("database") or "")
    if not _CATALOG_IDENT.match(catalog_name):
        raise ValueError("invalid catalog")
    if not _IDENT.match(schema):
        raise ValueError("invalid database")
    text = sql.replace('"{catalog}"', f'"{catalog_name}"').replace('"{schema}"', f'"{schema}"')
    params: list[Any] = []

    def repl(match: re.Match[str]) -> str:
        key = match.group(1)
        if key == "database":
            return f'"{schema}"'
        if key not in bound or bound[key] in (None, ""):
            raise ValueError(f"SQL placeholder ${{{key}}} has no value")
        params.append(bound[key])
        return "?"

    text = _PLACEHOLDER.sub(repl, text)
    if "${" in text or ";" in text:
        raise ValueError("SQL must be one statement with known placeholders only")
    binds = list((spec or {}).get("binds") or [])
    if binds:
        if text.count("?") != len(binds):
            raise ValueError("SQL placeholder count does not match binds")
        params = []
        for key in binds:
            if bound.get(key) in (None, ""):
                raise ValueError(f"SQL bind {key} has no value")
            params.append(bound[key])
    elif text.count("?") != len(params):
        raise ValueError("SQL placeholder count does not match values")
    return text.strip(), params


def _invoke_sql(fn: Callable[..., Any], statement: str, params: list[Any]) -> Any:
    import inspect

    try:
        count = len(inspect.signature(fn).parameters)
    except (TypeError, ValueError):
        count = 1
    if count >= 2:
        return fn(statement, params)
    return fn(statement)


def _bind_params(catalog: dict[str, Any], spec: dict[str, Any], params: dict[str, Any]) -> dict[str, Any]:
    bound = {key: value for key, value in params.items() if value not in (None, "")}
    if bound.get("entry_id") and not bound.get("claim_id"):
        bound["claim_id"] = bound["entry_id"]
    if not bound.get("claim_id") and bound.get("case_id"):
        bound["claim_id"] = bound["case_id"]
    if not bound.get("case_id") and bound.get("claim_id"):
        bound["case_id"] = bound["claim_id"]
    if not bound.get("fnol_id") and bound.get("claim_id"):
        bound["fnol_id"] = bound["claim_id"]
    if not bound.get("claim_id") and bound.get("submission_id"):
        bound["claim_id"] = bound["submission_id"]
    if not bound.get("submission_id") and bound.get("claim_id"):
        bound["submission_id"] = bound["claim_id"]
    if "min_confidence_score" in (set(spec.get("optional") or []) | set(spec.get("required") or [])):
        bound.setdefault("min_confidence_score", 0.8)
    if "database" not in bound:
        database = catalog.get("database")
        if database not in (None, ""):
            bound["database"] = database
        elif str(catalog.get("package") or "") != "fixtures":
            raise ValueError("catalog.yaml database is required")
    allowed = set(spec.get("required") or []) | set(spec.get("optional") or []) | _ALIAS_KEYS
    allowed.add("database")
    extra = [key for key in bound if key not in allowed]
    if extra:
        raise ValueError("unknown params: " + ", ".join(sorted(extra)))
    if bound.get("database") not in (None, "") and not _IDENT.match(str(bound["database"])):
        raise ValueError("invalid database")
    for key in ("claim_id", "submission_id"):
        if key in bound and key in allowed:
            bound[key] = _coerce_id(bound[key])
    if "party_id" in bound and "party_id" in allowed:
        bound["party_id"] = _parse_party_id(bound["party_id"])
    if "fnol_id" in bound and "fnol_id" in allowed:
        bound["fnol_id"] = str(_parse_fnol_id(bound["fnol_id"]))
    if "run_id" in bound:
        bound["run_id_sql"] = "'" + str(bound["run_id"]).replace("'", "''") + "'"
    return bound


def _coerce_id(value: Any) -> str:
    text = str(value).strip()
    if text.isdigit():
        return str(int(text))
    return text


def _parse_party_id(value: Any) -> int:
    text = str(value).strip()
    if not text.isdigit():
        raise ValueError("party_id must be a numeric id")
    return int(text)


def _parse_fnol_id(value: Any) -> int:
    text = str(value).strip()
    if text.upper().startswith("FNOL-"):
        text = text.rsplit("-", 1)[-1]
    return int(text)


def _run_handler(
    catalog: dict[str, Any],
    name: str,
    spec: dict[str, Any],
    bound: dict[str, Any],
    *,
    package: str,
    kind: str,
    handlers: dict[str, Callable[[dict[str, Any]], str]] | None,
) -> dict[str, Any]:
    handler_name = str(spec["handler"])
    try:
        registry = handlers if handlers is not None else _load_handler_registry(catalog)
    except (ImportError, FileNotFoundError, ValueError, OSError) as exc:
        return _error(str(exc), label=name, handler=handler_name)
    bound = dict(bound)
    pack_id = _catalog_pack_id(catalog, package)
    if pack_id:
        bound["pack_id"] = pack_id
    handler = registry.get(handler_name)
    if handler is None:
        return _error("handler is not registered", label=name, handler=handler_name)
    raw = handler(bound)
    payload = _as_payload(raw)
    payload.setdefault("named_op", name)
    payload.setdefault("named_op_kind", kind)
    return payload


def _run_sql(
    catalog: dict[str, Any],
    name: str,
    spec: dict[str, Any],
    bound: dict[str, Any],
    *,
    kind: str,
    query_rows: QueryFn | None,
    execute_dml: DmlFn | None,
) -> dict[str, Any]:
    root = Path(catalog["_path"]).parent
    sql_path = root / str(spec["sql"])
    if not sql_path.is_file():
        return _error(f"SQL file not found: {spec['sql']}", label=name)
    try:
        statement, sql_params = prepare_sql(sql_path.read_text(encoding="utf-8"), bound, spec)
    except ValueError as exc:
        return _error(str(exc), label=name)
    prefix = statement.split(None, 1)[0].lower() if statement else ""
    if kind == "read" and prefix not in _READ_PREFIXES:
        return _error("read SQL must start with SELECT, WITH, SHOW, or DESCRIBE", label=name)
    if kind == "write" and prefix not in _WRITE_PREFIXES:
        return _error("write SQL must start with INSERT, UPDATE, or DELETE", label=name)
    try:
        if kind == "read":
            runner = query_rows or _default_query_rows()
            rows = _invoke_sql(runner, statement, sql_params)
        else:
            message = _invoke_sql(execute_dml or _default_execute_dml(), statement, sql_params)
            if isinstance(message, str) and message.startswith("Error:"):
                return _error(message, label=name)
            return {
                "named_op": name,
                "named_op_kind": "write",
                "database": bound["database"],
                "ok": True,
                "result": message,
            }
    except Exception as exc:
        return _error(str(exc), label=name)
    return _shape_rows(
        str(spec.get("shape") or "rows"),
        name,
        bound,
        rows,
        spec=spec,
        query_rows=runner,
        pack_id=_catalog_pack_id(catalog, str(catalog.get("package") or "").strip()),
    )


def _shape_rows(
    shape: str,
    name: str,
    bound: dict[str, Any],
    rows: list[dict[str, Any]],
    *,
    spec: dict[str, Any] | None = None,
    query_rows: QueryFn | None = None,
    pack_id: str = "",
) -> dict[str, Any]:
    database = bound["database"]
    if shape == "tables":
        tables: list[Any] = []
        for row in rows:
            if "Table" in row:
                tables.append(row["Table"])
            elif "table" in row:
                tables.append(row["table"])
            elif row:
                tables.append(next(iter(row.values())))
        return {
            "named_op": name,
            "named_op_kind": "read",
            "database": database,
            "tables": tables,
        }
    if shape == "rows":
        return {
            "named_op": name,
            "named_op_kind": "read",
            "database": database,
            "rows": rows,
        }
    if shape == "fnol_spine":
        if not rows:
            return _error(f"FNOL {bound.get('fnol_id')} not found", label=name, database=database)
        spine = dict(rows[0])
        for key in ("vehicle_listed_on_policy", "peril_covered"):
            if key in spine:
                spine[key] = _coerce_bool(spine[key])
        return {
            "named_op": name,
            "named_op_kind": "read",
            "fnol_id": int(bound["fnol_id"]),
            "database": database,
            "spine": spine,
        }
    if shape == "adjuster_claims":
        claims = [
            {
                "claim_id": row.get("claim_id"),
                "claim_number": row.get("claim_number"),
                "claim_status_code": row.get("claim_status_code"),
            }
            for row in rows
        ]
        first = rows[0] if rows else {}
        parts = [
            str(part).strip()
            for part in (first.get("first_name"), first.get("last_name"))
            if part not in (None, "")
        ]
        return {
            "named_op": name,
            "named_op_kind": "read",
            "party_id": int(bound["party_id"]),
            "adjuster_name": " ".join(parts) if parts else None,
            "database": database,
            "claims": claims,
        }
    if shape == "generic_spine":
        if not isinstance(rows, list):
            rows = []
        entry_id = str(bound.get("entry_id") or bound.get("claim_id") or "")
        row = dict(rows[0]) if rows else {}
        return {
            "entry_id": entry_id,
            "database": database,
            "case_exists": bool(rows),
            "spine": row,
        }
    if shape == "generic_signals":
        if not isinstance(rows, list):
            rows = []
        payload = dict(rows[0]) if rows else {}
        if bool((spec or {}).get("checkpoints")):
            if query_rows is not None:
                payload["checkpoints"] = _checkpoint_map(
                    str(pack_id or ""),
                    str(bound.get("entry_id") or bound.get("claim_id") or ""),
                    query_rows,
                )
            else:
                payload.setdefault("checkpoints", {})
        return payload
    return _error(f"unknown shape: {shape}", label=name)


def _agent_ops_schema() -> str:
    schema = (os.getenv("AGENT_OPS_SCHEMA") or "agent_ops").strip() or "agent_ops"
    if not _IDENT.match(schema):
        raise ValueError("invalid schema")
    return schema


def _checkpoint_map(pack_id: str, entry_id: str, query_rows: QueryFn) -> dict[str, str]:
    try:
        from entry_ops_mcp.checkpoint_writer import checkpoints_from_rows, latest_checkpoint_sql
    except ImportError:
        sql = _fallback_checkpoint_sql(pack_id, entry_id)
        loaded = _invoke_sql(query_rows, sql, [])
        if not isinstance(loaded, list):
            return {}
        found: dict[str, str] = {}
        for row in loaded:
            if not isinstance(row, dict) or not row.get("checkpoint_key"):
                continue
            value = row.get("response_value")
            found[str(row["checkpoint_key"])] = "" if value is None else str(value)
        return found
    sql = latest_checkpoint_sql(pack_id, entry_id)
    loaded = _invoke_sql(query_rows, sql, [])
    if not isinstance(loaded, list):
        return {}
    return checkpoints_from_rows(loaded)


def _fallback_checkpoint_sql(pack_id: str, entry_id: str) -> str:
    pack = str(pack_id or "").strip()
    if not re.match(r"^[a-z][a-z0-9_]{1,48}$", pack):
        raise ValueError("invalid pack_id")
    schema = _agent_ops_schema()
    quoted_pack = pack.replace("'", "''")
    quoted = str(entry_id).replace("'", "''")
    return (
        "SELECT checkpoint_key, response_value, response_notes FROM ("
        " SELECT checkpoint_key, response_value, response_notes,"
        " ROW_NUMBER() OVER (PARTITION BY checkpoint_key ORDER BY created_at DESC) AS rn"
        f' FROM "{{catalog}}"."{schema}".entry_checkpoint_response'
        f" WHERE pack_id = '{quoted_pack}' AND entry_id = '{quoted}'"
        ") t WHERE rn = 1"
    )


def _list_payload(catalog: dict[str, Any]) -> dict[str, Any]:
    def entries(section: str, kind: str) -> list[dict[str, Any]]:
        rows = []
        for label, spec in (catalog.get(section) or {}).items():
            if not isinstance(spec, dict):
                continue
            rows.append(
                {
                    "label": label,
                    "kind": kind,
                    "required": list(spec.get("required") or []),
                    "optional": list(spec.get("optional") or []),
                    "summary": spec.get("summary"),
                    "source": _label_source(spec),
                }
            )
        return rows

    return {
        "catalog_version": catalog.get("version"),
        "database": catalog.get("database"),
        "reads": entries("reads", "read"),
        "writes": entries("writes", "write"),
    }


def _label_source(spec: dict[str, Any]) -> str:
    if spec.get("sql"):
        return "sql"
    if spec.get("fixture") or spec.get("fixture_write") is True:
        return "fixture"
    return "handler"


def _run_fixture(
    catalog: dict[str, Any],
    name: str,
    spec: dict[str, Any],
    bound: dict[str, Any],
    *,
    kind: str,
) -> dict[str, Any]:
    if spec.get("fixture_write") is True:
        if kind != "write":
            return _error("fixture_write is a write label", label=name)
        return {
            "ok": True,
            "fixture": True,
            "run_id": bound.get("run_id"),
            "named_op": name,
            "named_op_kind": "write",
            "mode": "fixture",
            "note": "fixture write; no Impala INSERT.",
        }
    if kind != "read":
        return _error("fixture file is a read label", label=name)
    rel = str(spec.get("fixture") or "")
    try:
        fixture_dir = _fixture_dir(catalog, rel)
    except ValueError as exc:
        return _error(str(exc), label=name)
    cid = str(bound.get("claim_id") or bound.get("case_id") or "").strip()
    path = fixture_dir / f"{cid}.json"
    if not path.is_file():
        return _error("no fixture for case", label=name, case_id=cid)
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        return _error(f"fixture JSON is invalid: {exc}", label=name)
    if not isinstance(payload, dict):
        return _error("fixture JSON must be an object", label=name)
    payload.setdefault("case_id", cid)
    payload.setdefault("claim_id", cid)
    payload.setdefault("fixture", True)
    payload.setdefault("named_op", name)
    payload.setdefault("named_op_kind", "read")
    return payload


def _fixture_dir(catalog: dict[str, Any], rel: str) -> Path:
    root = Path(catalog["_path"]).resolve().parent.parent
    path = (root / rel).resolve()
    try:
        path.relative_to(root)
    except ValueError:
        raise ValueError("fixture path escapes workflow data") from None
    return path



def _load_handler_registry(catalog: dict[str, Any]) -> dict[str, Callable[[dict[str, Any]], str]]:
    declared = catalog.get("handlers") or []
    if isinstance(declared, str):
        declared = [declared]
    if not isinstance(declared, list) or not all(isinstance(item, str) for item in declared):
        raise ValueError("handlers must be a module path or a list of paths")
    pack_root = Path(catalog["_path"]).resolve().parent.parent
    merged: dict[str, Callable[[dict[str, Any]], str]] = {}
    for item in declared:
        module = _import_handler_module(item, pack_root)
        if hasattr(module, "get_handlers"):
            found = module.get_handlers()
        elif hasattr(module, "HANDLERS"):
            found = module.HANDLERS
        else:
            raise ValueError(f"handler module {item} has no get_handlers()")
        if not isinstance(found, dict):
            raise ValueError(f"handler module {item} did not return a dict")
        merged.update(found)
    return merged


def _import_handler_module(spec: str, pack_root: Path):
    text = spec.strip()
    file_path = text.endswith(".py") or "/" in text or text.startswith(".")
    if not file_path:
        return importlib.import_module(text)
    path = (pack_root / text).resolve()
    try:
        path.relative_to(pack_root)
    except ValueError:
        raise ValueError("handler path escapes the pack") from None
    if not path.is_file():
        raise FileNotFoundError(f"handler module not found: {text}")
    module_name = f"packmod_{pack_root.name}_{path.stem}"
    existing = sys.modules.get(module_name)
    if existing is not None and getattr(existing, "__file__", None) == str(path):
        return existing
    loaded = importlib.util.spec_from_file_location(module_name, path)
    if loaded is None or loaded.loader is None:
        raise ImportError(f"cannot load handler module {text}")
    module = importlib.util.module_from_spec(loaded)
    sys.modules[module_name] = module
    loaded.loader.exec_module(module)
    return module


def _default_query_rows() -> QueryFn:
    from entry_ops_mcp.trino_db import query_rows

    return query_rows


def _default_execute_dml() -> DmlFn:
    from entry_ops_mcp.trino_db import execute_dml

    return execute_dml


def _record_checkpoint(params: dict[str, Any]) -> str:
    from entry_ops_mcp.checkpoint_writer import record_checkpoint_input

    pack_id = str(params.get("pack_id") or "").strip()
    if not pack_id:
        return json.dumps({"ok": False, "error": "pack_id is required"})
    return record_checkpoint_input(
        str(params["run_id"]),
        str(params["entry_id"]),
        str(params["checkpoint_key"]),
        str(params["response_value"]),
        pack_id,
        params.get("database"),
        params.get("response_notes"),
    )



def _as_payload(raw: str) -> dict[str, Any]:
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        return {"ok": False, "error": raw}
    if isinstance(payload, dict):
        return payload
    return {"ok": False, "error": raw}


def _coerce_bool(value: Any) -> bool | None:
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    text = str(value).strip().lower()
    if text in {"true", "t", "1", "yes"}:
        return True
    if text in {"false", "f", "0", "no"}:
        return False
    return bool(value)


def _error(message: str, **extra: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {"ok": False, "error": message}
    payload.update(extra)
    return payload
