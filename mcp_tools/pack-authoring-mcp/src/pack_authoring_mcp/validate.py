"""Pack draft rules. Warnings never flip valid to false."""

from __future__ import annotations

import ast
import json
import os
import re
from pathlib import Path
from typing import Any

import yaml

from entry_ops_core.checkpoints import (
    get_allowed_checkpoints,
    get_allowed_reason_codes,
    get_checkpoint_override_parents,
)
from entry_ops_core.ontology_sync import is_numeric, load_ontology
from entry_ops_core.pack import load_pack

_ENTRY_TYPE = re.compile(r"^[a-z][a-z0-9_]{1,48}$")
_IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_DB = re.compile(r"^[A-Za-z_][A-Za-z0-9_-]*$")
_CHECKPOINT = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")
_HALLUCINATED = ("pack_id", "literal_fields", "numeric_fields", "boolean_fields")
_BUILDERS = {"generic"}
_READ_PREFIXES = ("select", "with", "show", "describe")
_WRITE_PREFIXES = ("insert", "update", "delete")
_FORBIDDEN_WRITES = {"record_checkpoint_input", "write_audit_event", "append_agent_audit_event"}
_BUILTINS = {
    "true", "false", "null", "in", "size", "has", "exists", "all", "exists_one",
    "filter", "map", "matches", "contains", "startsWith", "endsWith", "timestamp",
    "duration", "int", "uint", "double", "string", "bool", "type", "dyn",
    "case_exists", "eval_date", "claim_id", "case_id", "entry_id",
}
_NON_NUMERIC = {"string", "enum", "boolean", "date"}
_CAST = re.compile(r"CAST\s*\(\s*([A-Za-z_][A-Za-z0-9_]*)\s+AS\s+(DOUBLE|BIGINT|INTEGER|REAL)\s*\)", re.I)
_MACRO = re.compile(r"\.(?:exists|all|exists_one|filter|map)\(\s*([A-Za-z_][A-Za-z0-9_]*)")
_EMAIL = re.compile(r"\b[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}\b")
_SSN = re.compile(r"\b\d{3}-\d{2}-\d{4}\b")
_PHONE = re.compile(r"\b\d{3}[-.\s]\d{3}[-.\s]\d{4}\b")
_VIN = re.compile(r"\b[A-HJ-NPR-Z0-9]{17}\b")
_TIER1_FILES = {"pack.yaml", "exemplars.yaml", "templates.yaml"}


def validate_pack_draft(
    pack_root: Path,
    *,
    target_bundle: str = "",
    check_trino_types: bool = False,
    baseline: Path | None = None,
    registry: dict[str, Any] | None = None,
) -> dict[str, Any]:
    root = Path(pack_root)
    errors: list[dict[str, str]] = []
    warnings: list[dict[str, str]] = []
    try:
        pack = load_pack(root)
    except ValueError as exc:
        _err(errors, "R-MANIFEST-02", str(exc))
        return {
            "valid": False,
            "governance_tier": "TIER_2_ENGINEERING_REQUIRED",
            "errors": errors,
            "warnings": warnings,
            "diff_stats": {"error_count": len(errors), "warning_count": len(warnings)},
        }
    raw = pack.raw
    catalog = _load_yaml(root / "catalog" / "catalog.yaml")
    playbook = _load_yaml(pack.playbook_path)
    ontology = _safe_ontology(root, errors)
    _manifest(raw, pack.id, catalog, errors)
    _catalog(raw, catalog, root, errors)
    _sql(root, catalog, errors)
    _playbook(playbook, catalog, errors, warnings)
    _unhit(root, pack, playbook, warnings)
    _cel(root, pack, playbook, ontology, catalog, errors, check_trino_types)
    _optional(root, pack, playbook, errors)
    names = _coworker_names(registry, target_bundle, pack.id)
    if names is not None:
        _coworkers(playbook, root, pack, names, errors)
    tier = _tier(root, baseline, registry, playbook)
    if any(item["rule"] == "R-BND-01" for item in errors):
        tier = "TIER_2_ENGINEERING_REQUIRED"
    return {
        "valid": len(errors) == 0,
        "governance_tier": tier,
        "errors": errors,
        "warnings": warnings,
        "diff_stats": {"error_count": len(errors), "warning_count": len(warnings)},
    }


def _err(bucket: list[dict[str, str]], rule: str, message: str) -> None:
    bucket.append({"rule": rule, "message": message})


def _load_yaml(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    loaded = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return loaded if isinstance(loaded, dict) else {}


def _safe_ontology(root: Path, errors: list[dict[str, str]]) -> dict[str, Any]:
    try:
        return load_ontology(root)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        _err(errors, "R-MANIFEST-01", str(exc))
        return {}


def _manifest(raw: dict[str, Any], pack_id: str, catalog: dict[str, Any], errors: list[dict[str, str]]) -> None:
    for key in _HALLUCINATED:
        if key in raw:
            _err(errors, "R-MANIFEST-01", f"hallucinated key {key}")
    entry_type = str(raw.get("entry_type") or "")
    if not _ENTRY_TYPE.match(entry_type):
        _err(errors, "R-MANIFEST-01", "entry_type is missing or invalid")
    if "id" in raw and str(raw.get("id")) != pack_id:
        _err(errors, "R-MANIFEST-01", "id must match pack_id")
    graph = raw.get("graph") or {}
    if not isinstance(graph, dict):
        _err(errors, "R-MANIFEST-02", "graph must be a mapping")
        graph = {}
    builder = graph.get("builder")
    if builder not in (None, "") and str(builder) not in _BUILDERS:
        _err(errors, "R-MANIFEST-02", f"unsupported builder {builder}")
    literals = graph.get("literals") or []
    booleans = graph.get("booleans") or []
    if not isinstance(literals, list) or not isinstance(booleans, list):
        _err(errors, "R-MANIFEST-02", "literals and booleans must be lists")
    elif not all(isinstance(item, str) for item in literals + booleans):
        _err(errors, "R-MANIFEST-02", "literals and booleans must be strings")
    elif set(literals) & set(booleans):
        _err(errors, "R-MANIFEST-02", "literals and booleans overlap")
    optional = graph.get("optional_booleans") or []
    if optional and (
        not isinstance(optional, list) or not all(isinstance(item, str) for item in optional)
    ):
        _err(errors, "R-MANIFEST-02", "optional_booleans must be a list of strings")
        optional = []
    elif set(optional) & (set(literals) | set(booleans)):
        _err(errors, "R-MANIFEST-02", "optional_booleans overlap literals or booleans")
    for key in ("id_aliases", "exclude_keys"):
        value = graph.get(key)
        if value not in (None, "") and (
            not isinstance(value, list) or not all(isinstance(item, str) for item in value)
        ):
            _err(errors, "R-MANIFEST-02", f"{key} must be a list of strings")
    fallbacks = graph.get("source_fallbacks")
    if fallbacks not in (None, ""):
        if not isinstance(fallbacks, list):
            _err(errors, "R-MANIFEST-02", "source_fallbacks must be a list")
        else:
            for entry in fallbacks:
                if not isinstance(entry, dict) or not str(entry.get("name") or "").strip():
                    _err(errors, "R-MANIFEST-02", "source_fallbacks entries need a name")
                    continue
                paths = entry.get("from")
                if not isinstance(paths, list) or not all(isinstance(item, str) for item in paths):
                    _err(errors, "R-MANIFEST-02", "source_fallbacks from must be a string list")
                if str(entry.get("coerce") or "") not in {"id_str", "optional_bool"}:
                    _err(errors, "R-MANIFEST-02", "source_fallbacks coerce must be id_str or optional_bool")
    for key, required in (("derived_cel", ("name", "cel")), ("invariants", ("id", "cel"))):
        rows = graph.get(key)
        if rows in (None, ""):
            continue
        if not isinstance(rows, list):
            _err(errors, "R-MANIFEST-02", f"{key} must be a list")
            continue
        for entry in rows:
            if not isinstance(entry, dict) or any(not str(entry.get(field) or "").strip() for field in required):
                _err(errors, "R-MANIFEST-02", f"{key} entries need {' and '.join(required)}")
    intake = raw.get("intake") or {}
    reads = catalog.get("reads") or {}
    for key in ("spine_label", "signals_label"):
        label = str((intake or {}).get(key) or "")
        if not label or label not in reads:
            _err(errors, "R-MANIFEST-03", f"intake.{key} is missing from reads")
    queue = str((intake or {}).get("queue_label") or "")
    if queue:
        spec = reads.get(queue) if isinstance(reads, dict) else None
        required = list((spec or {}).get("required") or []) if isinstance(spec, dict) else []
        if not isinstance(spec, dict) or "party_id" not in required:
            _err(errors, "R-MANIFEST-03", "queue_label must require party_id")


def _catalog(raw: dict[str, Any], catalog: dict[str, Any], root: Path, errors: list[dict[str, str]]) -> None:
    if "queries" in catalog:
        _err(errors, "R-CAT-01", "queries is not a catalog section")
    if "reads" not in catalog or "writes" not in catalog:
        _err(errors, "R-CAT-01", "reads and writes are required")
    package = str(catalog.get("package") or "")
    if "package" in catalog and not _IDENT.match(package):
        _err(errors, "R-CAT-01", "package must be an identifier")
    if package != "fixtures":
        database = str(catalog.get("database") or "")
        if not _DB.match(database):
            _err(errors, "R-CAT-01", "database is required")
    graph = raw.get("graph") or {}
    builder = str((graph or {}).get("builder") or "generic")
    intake = raw.get("intake") or {}
    spine_label = str((intake or {}).get("spine_label") or "")
    for section, keys in (("reads", ("sql", "handler", "fixture")), ("writes", ("sql", "handler", "fixture_write"))):
        for label, spec in (catalog.get(section) or {}).items():
            if not isinstance(spec, dict):
                _err(errors, "R-CAT-02", f"{label} must be a mapping")
                continue
            if "params" in spec:
                _err(errors, "R-CAT-02", f"{label} uses params")
            modes = [key for key in keys if spec.get(key)]
            if len(modes) != 1:
                _err(errors, "R-CAT-02", f"{label} needs exactly one of {keys}")
            if section == "writes" and label in _FORBIDDEN_WRITES:
                allowed = label == "write_audit_event" and spec.get("fixture_write") is True and package == "fixtures"
                if not allowed:
                    _err(errors, "R-CAT-03", f"{label} is not a catalog write")
            if section == "reads" and label == spine_label and spec.get("sql") and builder == "generic":
                if spec.get("shape") not in {"generic_spine", "fnol_spine"}:
                    _err(errors, "R-CAT-04", "generic sql spine requires shape generic_spine")
            fixture = spec.get("fixture")
            if fixture:
                folder = root / str(fixture)
                if not folder.is_dir():
                    _err(errors, "R-CAT-05", f"missing fixture directory {fixture}")
                else:
                    for path in folder.glob("*.json"):
                        try:
                            json.loads(path.read_text(encoding="utf-8"))
                        except json.JSONDecodeError:
                            _err(errors, "R-CAT-05", f"invalid fixture JSON {path.name}")


def _sql(root: Path, catalog: dict[str, Any], errors: list[dict[str, str]]) -> None:
    for section in ("reads", "writes"):
        for label, spec in (catalog.get(section) or {}).items():
            if not isinstance(spec, dict) or not spec.get("sql"):
                continue
            path = root / "catalog" / str(spec["sql"])
            if not path.is_file():
                _err(errors, "R-SQL-01", f"missing SQL for {label}")
                continue
            text = path.read_text(encoding="utf-8")
            if ";" in text or re.search(r"\bREFRESH\b|\bINVALIDATE\s+METADATA\b", text, re.I):
                _err(errors, "R-SQL-01", f"{label} is not one statement")
            if "${var:" in text or "CURRENT_TIMESTAMP()" in text:
                _err(errors, "R-SQL-01", f"{label} uses forbidden SQL")
            statement = text.strip()
            prefix = statement.split(None, 1)[0].lower() if statement else ""
            allowed = _READ_PREFIXES if section == "reads" else _WRITE_PREFIXES
            if prefix not in allowed:
                _err(errors, "R-SQL-01", f"{label} starts with {prefix or 'nothing'}")
            if '"${catalog}"' in text or '"${database}"' in text:
                _err(errors, "R-SQL-02", f"{label} uses a bad catalog placeholder")
            if re.search(r"\bFROM\b", text, re.I) and '"{catalog}"."{schema}"' not in text:
                _err(errors, "R-SQL-02", f"{label} must qualify tables")
            params = set(re.findall(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}", text))
            declared = set(spec.get("required") or []) | set(spec.get("optional") or [])
            if not params <= declared:
                _err(errors, "R-SQL-02", f"{label} has an undeclared placeholder")
            if "?" in text and not spec.get("binds"):
                _err(errors, "R-SQL-02", f"{label} has a bare placeholder")


def _playbook(
    playbook: dict[str, Any],
    catalog: dict[str, Any],
    errors: list[dict[str, str]],
    warnings: list[dict[str, str]],
) -> None:
    probes = playbook.get("probes") or {}
    actions = playbook.get("actions") or {}
    if not isinstance(probes, dict) or not isinstance(actions, dict):
        _err(errors, "R-PB-01", "probes and actions must be mappings")
        return
    declared = set(probes) | {str(item) for item in (playbook.get("exception_probes") or [])}
    for probe_id in declared:
        action = actions.get(probe_id)
        if not isinstance(action, list) or not action:
            _err(errors, "R-PB-01", f"{probe_id} action must be a non-empty list")
    if playbook.get("routing_mode") == "parallel_lanes":
        for key in ("exception_probes", "blocking_priorities", "lanes", "exception_review"):
            if key not in playbook:
                _err(errors, "R-PB-02", f"missing {key}")
        seen: dict[str, str] = {}
        groups = {
            "exception_probes": playbook.get("exception_probes") or [],
            "blocking_priorities": playbook.get("blocking_priorities") or [],
        }
        lanes = playbook.get("lanes") or {}
        if isinstance(lanes, dict):
            for lane, probes_in_lane in lanes.items():
                groups[str(lane)] = probes_in_lane if isinstance(probes_in_lane, list) else []
        for group, probe_ids in groups.items():
            for probe_id in probe_ids or []:
                probe_id = str(probe_id)
                if probe_id in seen:
                    _err(errors, "R-PB-02", f"{probe_id} is in {seen[probe_id]} and {group}")
                seen[probe_id] = group
        priorities = [str(item) for item in (playbook.get("priorities") or [])]
        lane_ids = [
            str(probe_id)
            for lane, probe_ids in (lanes.items() if isinstance(lanes, dict) else [])
            for probe_id in (probe_ids or [])
        ]
        first = next((idx for idx, probe_id in enumerate(priorities) if probe_id in lane_ids), None)
        if first is not None:
            blocking = {str(item) for item in (playbook.get("blocking_priorities") or [])}
            for probe_id in priorities[first + 1 :]:
                if probe_id in blocking:
                    _err(warnings, "R-PB-03", f"{probe_id} is late-blocking")
                    break
    try:
        allowed = get_allowed_checkpoints(playbook)
    except ValueError as exc:
        _err(errors, "R-PB-04", str(exc))
        allowed = {}
    for key in allowed:
        if not _CHECKPOINT.match(key):
            _err(errors, "R-PB-04", f"bad checkpoint_key {key}")
    try:
        get_checkpoint_override_parents(playbook)
        get_allowed_reason_codes(playbook)
    except ValueError as exc:
        _err(errors, "R-PB-04", str(exc))
    _voxtral(actions, playbook, errors)
    writes = set((catalog.get("writes") or {}))
    for probe_id, action in actions.items():
        rows = action if isinstance(action, list) else [action]
        for row in rows:
            if not isinstance(row, dict):
                continue
            write = row.get("write")
            if write in (None, ""):
                continue
            if write != "write_audit_event" and write not in writes:
                _err(errors, "R-PB-05", f"{probe_id} write {write} is not in the catalog")


def _unhit(root: Path, pack, playbook: dict[str, Any], warnings: list[dict[str, str]]) -> None:
    spine_dir = root / "fixtures" / str((pack.intake or {}).get("spine_label") or "")
    signal_dir = root / "fixtures" / str((pack.intake or {}).get("signals_label") or "")
    if not spine_dir.is_dir() or not signal_dir.is_dir():
        return
    from entry_ops_core.graph.case_json import build_pack_case
    from entry_ops_core.graph.route_claim import route_claim
    from entry_ops_core.ontology_sync import load_cel_field_specs

    field_specs = load_cel_field_specs(root, pack)
    hit: set[str] = set()
    for path in sorted(spine_dir.glob("*.json"))[:12]:
        signals = signal_dir / path.name
        if not signals.is_file():
            continue
        try:
            case = build_pack_case(
                path.stem,
                pack=pack,
                spine=json.loads(path.read_text(encoding="utf-8")),
                signals=json.loads(signals.read_text(encoding="utf-8")),
                field_specs=field_specs,
            )
            decision = route_claim(
                case,
                path.stem,
                playbook_path=pack.playbook_path,
                field_specs=field_specs,
            )
        except Exception:
            continue
        for check in decision.get("checks") or []:
            if isinstance(check, dict) and check.get("probe_id"):
                hit.add(str(check["probe_id"]))
    for probe_id in playbook.get("probes") or {}:
        if str(probe_id) not in hit:
            _err(warnings, "R-PB-03", f"{probe_id} matched no fixture")


def _voxtral(actions: dict[str, Any], playbook: dict[str, Any], errors: list[dict[str, str]]) -> None:
    from entry_ops_core.graph.route_claim import render_voice_directive, render_voxtral_directive

    for probe_id, action in actions.items():
        rows = action if isinstance(action, list) else [action]
        for row in rows:
            if not isinstance(row, dict):
                continue
            if "voxtral" in row:
                if not isinstance(row.get("voxtral"), dict):
                    _err(errors, "R-PB-04", f"{probe_id} voxtral must be a dict")
                else:
                    try:
                        render_voxtral_directive(row, {})
                    except ValueError as exc:
                        _err(errors, "R-PB-04", str(exc))
            if "voice" not in row:
                continue
            if not isinstance(row.get("voice"), dict):
                _err(errors, "R-PB-04", f"{probe_id} voice must be a dict")
                continue
            try:
                render_voice_directive(row, {}, playbook=playbook)
            except ValueError as exc:
                _err(errors, "R-PB-04", str(exc))


def _cel(
    root: Path,
    pack,
    playbook: dict[str, Any],
    ontology: dict[str, Any],
    catalog: dict[str, Any],
    errors: list[dict[str, str]],
    check_trino_types: bool,
) -> None:
    import celpy

    env = celpy.Environment()
    fields = ontology.get("fields") or {}
    known = set(_BUILTINS)
    known.update(str(name) for name in (pack.graph.get("literals") or []))
    known.update(str(name) for name in (pack.graph.get("booleans") or []))
    known.update(str(name) for name in (pack.graph.get("optional_booleans") or []))
    known.update(str(name) for name in fields)
    for entry in pack.graph.get("source_fallbacks") or []:
        if isinstance(entry, dict) and entry.get("name"):
            known.add(str(entry["name"]))
    for entry in pack.graph.get("derived_cel") or []:
        if isinstance(entry, dict) and entry.get("name"):
            known.add(str(entry["name"]))
    known.update(get_allowed_checkpoints(playbook).keys())
    known.add("checkpoints")
    types = {str(name): str(spec.get("type") or "") for name, spec in fields.items() if isinstance(spec, dict)}
    probes = playbook.get("probes") or {}
    for probe_id, probe in probes.items():
        if not isinstance(probe, dict):
            continue
        cel = str(probe.get("cel") or "").strip()
        if not cel:
            continue
        try:
            env.compile(cel)
        except Exception as exc:
            _err(errors, "R-CEL-01", f"{probe_id} CEL failed: {exc}")
            continue
        bindings = set(_MACRO.findall(cel))
        bare = re.sub(r"'[^']*'|\"[^\"]*\"", " ", cel)
        for match in re.finditer(r"\b[A-Za-z_][A-Za-z0-9_]*\b", bare):
            name = match.group(0)
            if match.start() > 0 and bare[match.start() - 1] == ".":
                continue
            if name in known or name in bindings:
                continue
            _err(errors, "R-CEL-01", f"{probe_id} uses unknown field {name}")
        for name, kind in types.items():
            if kind in _NON_NUMERIC and _numeric_use(cel, name):
                _err(errors, "R-CEL-02", f"{probe_id} compares non-numeric {name}")
            enum = fields.get(name, {}).get("enum") if isinstance(fields.get(name), dict) else None
            if enum:
                for literal in re.findall(rf"\b{re.escape(name)}\b\s*(?:==|!=)\s*'([^']*)'", cel):
                    if literal not in enum:
                        _err(errors, "R-CEL-02", f"{probe_id} enum literal {literal}")
        _casts(root, pack, catalog, cel, types, errors)
    if check_trino_types and os.getenv("TRINO_HOST") and os.getenv("KNOX_JWT"):
        _decimal(root, catalog, errors)


def _numeric_use(cel: str, name: str) -> bool:
    """True when a non-numeric field is combined with a number.

    Field-to-field ordering, including ISO date strings, is left to CEL.
    """
    ident = re.escape(name)
    number = r"-?\d+(?:\.\d+)?"
    op = r"(?:<=|>=|<|>|\+|\*|/)"
    return re.search(rf"\b{ident}\b\s*{op}\s*{number}", cel) is not None or re.search(
        rf"{number}\s*{op}\s*\b{ident}\b", cel
    ) is not None


def _casts(root: Path, pack, catalog: dict[str, Any], cel: str, types: dict[str, str], errors: list[dict[str, str]]) -> None:
    intake = pack.intake or {}
    reads = catalog.get("reads") or {}
    for label_key in ("spine_label", "signals_label"):
        label = str(intake.get(label_key) or "")
        spec = reads.get(label) if isinstance(reads, dict) else None
        if not isinstance(spec, dict):
            continue
        compared = [name for name, kind in types.items() if is_numeric(kind) and _numeric_use(cel, name)]
        if spec.get("sql"):
            text = (root / "catalog" / str(spec["sql"])).read_text(encoding="utf-8") if (root / "catalog" / str(spec["sql"])).is_file() else ""
            cast_cols = {match.group(1) for match in _CAST.finditer(text)}
            for name in compared:
                column = _column(name, types and {})
                source = ""
                if name not in cast_cols and column not in cast_cols and name not in text:
                    _err(errors, "R-CEL-02", f"{name} needs a numeric CAST")
            continue
        if spec.get("handler") or spec.get("fixture"):
            _fixture_numbers(root, spec, compared, errors)


def _column(name: str, _unused: dict) -> str:
    return name


def _fixture_numbers(root: Path, spec: dict[str, Any], names: list[str], errors: list[dict[str, str]]) -> None:
    folder = root / "fixtures"
    if not folder.is_dir():
        return
    for path in folder.rglob("*.json"):
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            continue
        for name in names:
            for value in _values(payload, name):
                if isinstance(value, str):
                    _err(errors, "R-CEL-02", f"{path.name} stores {name} as a string")
                    return


def _values(payload: Any, name: str) -> list[Any]:
    found: list[Any] = []
    if isinstance(payload, dict):
        if name in payload:
            found.append(payload[name])
        for value in payload.values():
            found.extend(_values(value, name))
    elif isinstance(payload, list):
        for value in payload:
            found.extend(_values(value, name))
    return found


def _decimal(root: Path, catalog: dict[str, Any], errors: list[dict[str, str]]) -> None:
    for spec in (catalog.get("reads") or {}).values():
        if isinstance(spec, dict) and spec.get("sql"):
            text = (root / "catalog" / str(spec["sql"])).read_text(encoding="utf-8")
            if re.search(r"\bDECIMAL\b", text, re.I) and not _CAST.search(text):
                _err(errors, "R-CEL-02", "uncast DECIMAL")


def _optional(root: Path, pack, playbook: dict[str, Any], errors: list[dict[str, str]]) -> None:
    exemplars = pack.exemplars_path
    if exemplars.is_file():
        from entry_ops_core.entry import pre_route_text

        previous = os.environ.get("ENTRY_PACKS_ROOT")
        os.environ["ENTRY_PACKS_ROOT"] = str(root.parent)
        try:
            pre_route_text(pack.id, "policy smoke phrase")
        except Exception as exc:
            _err(errors, "R-OPT-01", f"exemplars failed: {exc}")
        finally:
            if previous is None:
                os.environ.pop("ENTRY_PACKS_ROOT", None)
            else:
                os.environ["ENTRY_PACKS_ROOT"] = previous
    templates = root / "templates.yaml"
    if templates.is_file():
        loaded = yaml.safe_load(templates.read_text(encoding="utf-8"))
        if not isinstance(loaded, dict):
            _err(errors, "R-OPT-01", "templates.yaml must be a mapping")
        else:
            for name, body in loaded.items():
                text = body if isinstance(body, str) else json.dumps(body)
                if "{{" in text:
                    _err(errors, "R-OPT-01", f"template {name} has a bad placeholder")
    precedents = root / "precedents"
    if precedents.is_dir():
        declared = set(get_allowed_checkpoints(playbook))
        for path in precedents.glob("*.md"):
            if path.stem not in declared:
                _err(errors, "R-OPT-01", f"precedent {path.stem} is not a checkpoint")
            text = path.read_text(encoding="utf-8")
            if _SSN.search(text) or _EMAIL.search(text) or _PHONE.search(text) or _VIN.search(text):
                _err(errors, "R-OPT-01", f"precedent {path.name} has unredacted PII")


def _coworker_names(registry: dict[str, Any] | None, target_bundle: str, pack_id: str) -> set[str] | None:
    if not registry:
        return None
    bundles = registry.get("bundles") or {}
    bundle = target_bundle or str((registry.get("pack_owners") or {}).get(pack_id) or "")
    if not bundle:
        return None
    spec = bundles.get(bundle) or {}
    return {str(name) for name in (spec.get("coworkers") or [])}


def _coworkers(playbook: dict[str, Any], root: Path, pack, names: set[str], errors: list[dict[str, str]]) -> None:
    for row in _action_rows(playbook):
        coworker = row.get("coworker")
        if coworker not in (None, "") and str(coworker) not in names:
            _err(errors, "R-BND-01", f"unknown coworker {coworker}")
    exemplars = pack.exemplars_path
    if not exemplars.is_file():
        return
    loaded = yaml.safe_load(exemplars.read_text(encoding="utf-8")) or {}
    dispatch = loaded.get("dispatch") if isinstance(loaded, dict) else {}
    if isinstance(dispatch, dict):
        for spec in dispatch.values():
            if isinstance(spec, dict) and spec.get("coworker") not in (None, "") and str(spec["coworker"]) not in names:
                _err(errors, "R-BND-01", f"unknown coworker {spec['coworker']}")


def _action_rows(playbook: dict[str, Any]) -> list[dict[str, Any]]:
    rows = []
    for action in (playbook.get("actions") or {}).values():
        items = action if isinstance(action, list) else [action]
        rows.extend(item for item in items if isinstance(item, dict))
    review = playbook.get("exception_review")
    if isinstance(review, dict):
        rows.append(review)
    return rows


def _tier(root: Path, baseline: Path | None, registry: dict[str, Any] | None, playbook: dict[str, Any]) -> str:
    if baseline is None or not baseline.exists():
        return "TIER_2_ENGINEERING_REQUIRED"
    changed = []
    for path in root.rglob("*"):
        if not path.is_file() or path.is_symlink():
            continue
        rel = path.relative_to(root).as_posix()
        other = baseline / rel
        if not other.is_file() or other.read_bytes() != path.read_bytes():
            changed.append(rel)
            if rel.startswith("handlers/") and rel.endswith(".py"):
                ast.parse(path.read_text(encoding="utf-8"))
    if any(not _tier1(rel) for rel in changed):
        return "TIER_2_ENGINEERING_REQUIRED"
    return "TIER_1_SELF_SERVICE"


def _tier1(rel: str) -> bool:
    return rel in _TIER1_FILES or rel.startswith("ontology/") or rel.startswith("playbook/") or rel.startswith("catalog/sql/") or rel.startswith("fixtures/") or rel == "catalog/catalog.yaml"
