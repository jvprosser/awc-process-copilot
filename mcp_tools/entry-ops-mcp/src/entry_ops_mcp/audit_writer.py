"""Shared agent_run_audit writer. Table-append mode; no Hive-style WAP branches.

Impala/CDP Iceberg via this MCP does not expose CREATE BRANCH / branch_<name>
refs the way the Hive fork does. Phase 1 Impala path:

- begin → validate run_id, return mode=table_append
- append → INSERT into main audit tables filtered by run_id
- promote → no-op success (already on main) with status note
- abandon → DELETE rows for run_id (best-effort cleanup)
"""

from __future__ import annotations

import json
import re
from typing import Any, Mapping

from entry_ops_mcp.sql_utils import get_agent_ops_schema, qualify, sql_quote

_RUN_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$")
_PACK_ID_RE = re.compile(r"^[a-z][a-z0-9_]{1,48}$")
_BOOL_TRUE = {"true", "t", "1", "yes"}
_BOOL_FALSE = {"false", "f", "0", "no"}
_ENTRY_ID_KEYS = ("entry_id", "claim_id", "submission_id", "fnol_id", "case_id")


def validate_run_id(run_id: str) -> str:
    rid = (run_id or "").strip()
    if not _RUN_ID_RE.match(rid):
        raise ValueError(
            "run_id must be 1–128 chars: alnum, underscore, dot, hyphen; "
            "must start with alnum"
        )
    return rid


def validate_pack_id(pack_id: str) -> str:
    pack = str(pack_id or "").strip()
    if not _PACK_ID_RE.match(pack):
        raise ValueError(f"invalid pack_id {pack_id!r}")
    return pack


def _audit_table() -> str:
    return f"{qualify(get_agent_ops_schema())}.agent_run_audit"


def _evidence_table() -> str:
    return f"{qualify(get_agent_ops_schema())}.agent_run_evidence"


def _receipt(pack_id: str | None = None, **extra: Any) -> dict[str, Any]:
    schema = get_agent_ops_schema()
    payload = {"database": schema, "schema": schema}
    if pack_id:
        payload["pack_id"] = pack_id
    payload.update(extra)
    return payload


def _entry_id(body: Mapping[str, Any]) -> str | None:
    for key in _ENTRY_ID_KEYS:
        value = body.get(key)
        if value not in (None, ""):
            return str(value)
    return None


def _sql_varchar(value: Any) -> str:
    """Quote a scalar for a VARCHAR audit column. Integers must not stay bare."""
    if value is None:
        return "NULL"
    if isinstance(value, (str, int, float, bool)):
        return sql_quote(str(value))
    raise ValueError(f"audit column requires a scalar, got {type(value).__name__}")


def _sql_bool(value: Any) -> str:
    """Match BOOLEAN columns. Invalid values fail closed."""
    if value is None:
        return "NULL"
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, int) and value in (0, 1):
        return "TRUE" if value == 1 else "FALSE"
    if isinstance(value, str):
        text = value.strip().lower()
        if text in _BOOL_TRUE:
            return "TRUE"
        if text in _BOOL_FALSE:
            return "FALSE"
    raise ValueError(f"invalid boolean for audit column: {value!r}")


def _sql_probe_ids(value: Any) -> str:
    if value is None:
        return "NULL"
    if isinstance(value, str):
        return sql_quote(value)
    if isinstance(value, (list, tuple)):
        return sql_quote(json.dumps(list(value), default=str))
    if isinstance(value, (int, float, bool)):
        return sql_quote(str(value))
    raise ValueError(
        f"reason_probe_ids must be a string or list, got {type(value).__name__}"
    )


def _json_field(value: Any, *, fallback: Any = None) -> str:
    if value is None:
        value = fallback
    if value is None:
        return "NULL"
    if isinstance(value, str):
        return sql_quote(value)
    return sql_quote(json.dumps(value, default=str))


def insert_audit_event_sql(
    pack_id: str, event: Mapping[str, Any], run_id: str | None = None
) -> str:
    pack = validate_pack_id(pack_id)
    body = dict(event)
    if run_id:
        body["run_id"] = run_id
    cols = [
        "run_id",
        "event_ts",
        "pack_id",
        "entry_id",
        "event_type",
        "next_step",
        "agent_role",
        "lane",
        "needs_llm",
        "terminal",
        "reason_probe_ids",
        "payload_json",
    ]
    values = [
        _sql_varchar(body.get("run_id")),
        f"CAST({sql_quote(str(body.get('event_ts')))} AS TIMESTAMP)"
        if body.get("event_ts")
        else "CURRENT_TIMESTAMP",
        _sql_varchar(pack),
        _sql_varchar(_entry_id(body)),
        _sql_varchar(body.get("event_type")),
        _sql_varchar(body.get("next_step")),
        _sql_varchar(body.get("agent_role")),
        _sql_varchar(body.get("lane")),
        _sql_bool(body.get("needs_llm")),
        _sql_bool(body.get("terminal")),
        _sql_probe_ids(body.get("reason_probe_ids")),
        _json_field(body.get("payload_json"), fallback=body),
    ]
    return f"INSERT INTO {_audit_table()} ({', '.join(cols)}) VALUES ({', '.join(values)})"


def insert_audit_evidence_sql(
    pack_id: str, evidence: Mapping[str, Any], run_id: str | None = None
) -> str:
    pack = validate_pack_id(pack_id)
    body = dict(evidence)
    if run_id:
        body["run_id"] = run_id
    cols = [
        "run_id",
        "evidence_ts",
        "pack_id",
        "entry_id",
        "evidence_type",
        "probe_id",
        "content_format",
        "content_text",
        "content_uri",
    ]
    content = body.get("content_text") or json.dumps(body, default=str)
    values = [
        _sql_varchar(body.get("run_id")),
        f"CAST({sql_quote(str(body.get('evidence_ts')))} AS TIMESTAMP)"
        if body.get("evidence_ts")
        else "CURRENT_TIMESTAMP",
        _sql_varchar(pack),
        _sql_varchar(_entry_id(body)),
        _sql_varchar(body.get("evidence_type")),
        _sql_varchar(body.get("probe_id")),
        _sql_varchar(body.get("content_format") or "json"),
        _sql_varchar(content),
        _sql_varchar(body.get("content_uri")),
    ]
    return (
        f"INSERT INTO {_evidence_table()} ({', '.join(cols)}) "
        f"VALUES ({', '.join(values)})"
    )


def _parse_json_arg(raw: str | dict[str, Any], label: str) -> dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValueError(f"{label} must be valid JSON: {exc}") from exc
    if not isinstance(payload, dict):
        raise ValueError(f"{label} must be a JSON object")
    return payload


def begin_agent_audit_run(
    run_id: str,
    pack_id: str = "",
    source_branch: str | None = None,
    **_: Any,
) -> str:
    """Start an audit run (Impala: table-append mode, no Iceberg branch)."""
    try:
        rid = validate_run_id(run_id)
        pack = validate_pack_id(pack_id) if str(pack_id or "").strip() else ""
        schema = get_agent_ops_schema()
    except ValueError as exc:
        return json.dumps({"error": str(exc)})

    return json.dumps(
        _receipt(
            pack or None,
            run_id=rid,
            mode="table_append",
            source_branch=source_branch or "main",
            note=(
                "Impala path writes audit rows to main tables keyed by run_id. "
                "Hive WAP branches are not available on this server."
            ),
        )
    )


def append_agent_audit_event(
    run_id: str,
    event_json: str | Mapping[str, Any],
    pack_id: str,
    **_: Any,
) -> str:
    from entry_ops_mcp.trino_db import execute_dml

    try:
        rid = validate_run_id(run_id)
        pack = validate_pack_id(pack_id)
        event = _parse_json_arg(event_json, "event_json")
        event = {**event, "run_id": rid}
        sql = insert_audit_event_sql(pack, event)
        entry = _entry_id(event)
    except ValueError as exc:
        return json.dumps({"error": str(exc)})
    result = execute_dml(sql)
    if isinstance(result, str) and result.startswith("Error:"):
        return json.dumps(_receipt(pack, error=result, run_id=rid))
    extra = {"ok": True, "run_id": rid, "table": "agent_run_audit"}
    if entry is not None:
        extra["entry_id"] = entry
    return json.dumps(_receipt(pack, **extra))


def append_agent_audit_evidence(
    run_id: str,
    evidence_json: str | Mapping[str, Any],
    pack_id: str = "",
    **_: Any,
) -> str:
    from entry_ops_mcp.trino_db import execute_dml

    try:
        rid = validate_run_id(run_id)
        pack = validate_pack_id(pack_id)
        evidence = _parse_json_arg(evidence_json, "evidence_json")
        evidence = {**evidence, "run_id": rid}
        sql = insert_audit_evidence_sql(pack, evidence)
        entry = _entry_id(evidence)
    except ValueError as exc:
        return json.dumps({"error": str(exc)})
    result = execute_dml(sql)
    if isinstance(result, str) and result.startswith("Error:"):
        return json.dumps(_receipt(pack, error=result, run_id=rid))
    extra = {"ok": True, "run_id": rid, "table": "agent_run_evidence"}
    if entry is not None:
        extra["entry_id"] = entry
    return json.dumps(_receipt(pack, **extra))


def promote_agent_audit_run(
    run_id: str,
    pack_id: str = "",
    **_: Any,
) -> str:
    try:
        rid = validate_run_id(run_id)
        pack = validate_pack_id(pack_id) if str(pack_id or "").strip() else ""
        get_agent_ops_schema()
    except ValueError as exc:
        return json.dumps({"error": str(exc)})

    return json.dumps(
        _receipt(
            pack or None,
            ok=True,
            run_id=rid,
            mode="table_append",
            note="No branch promote on Impala; audit rows already on main.",
        )
    )


def abandon_agent_audit_run(
    run_id: str,
    pack_id: str = "",
    **_: Any,
) -> str:
    """Best-effort DELETE of audit/evidence rows for run_id."""
    from entry_ops_mcp.trino_db import execute_dml

    try:
        rid = validate_run_id(run_id)
        pack = validate_pack_id(pack_id)
    except ValueError as exc:
        return json.dumps({"error": str(exc)})

    q_rid = sql_quote(rid)
    q_pack = sql_quote(pack)
    results = {}
    for table, qualified in (
        ("agent_run_audit", _audit_table()),
        ("agent_run_evidence", _evidence_table()),
    ):
        sql = f"DELETE FROM {qualified} WHERE pack_id = {q_pack} AND run_id = {q_rid}"
        results[table] = execute_dml(sql)

    errors = {
        t: r for t, r in results.items() if isinstance(r, str) and r.startswith("Error:")
    }
    if errors:
        return json.dumps(_receipt(pack, ok=False, run_id=rid, errors=errors))
    return json.dumps(
        _receipt(
            pack,
            ok=True,
            run_id=rid,
            mode="table_append",
            deleted_from=list(results.keys()),
        )
    )


def record_audit_event(
    pack_id: str,
    run_id: str,
    event_json: str | dict[str, Any],
) -> dict[str, Any]:
    """Append one audit event without a catalog write.

    Fixture packs and stub mode return before Trino. Live mode calls
    ``append_agent_audit_event(run_id, event_json, pack_id)``.
    """
    from entry_ops_core.entry import resolve_pack
    from entry_ops_core.named_catalog import load_catalog
    from entry_ops_mcp.stub_store import is_stub_mode

    try:
        pack = validate_pack_id(pack_id)
        rid = validate_run_id(run_id)
        _parse_json_arg(event_json, "event_json")
        catalog = load_catalog(resolve_pack(pack) / "catalog" / "catalog.yaml")
    except (OSError, ValueError, FileNotFoundError) as exc:
        return {"ok": False, "error": str(exc)}

    if str(catalog.get("package") or "") == "fixtures":
        return {"ok": True, "fixture": True, "mode": "fixture"}
    if is_stub_mode():
        return {"ok": True, "stub": True, "label": "write_audit_event"}
    raw = append_agent_audit_event(rid, event_json, pack)
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError as exc:
        return {"ok": False, "error": f"audit writer returned invalid JSON: {exc}"}
    if not isinstance(payload, dict):
        return {"ok": False, "error": "audit writer returned a non-object"}
    return payload


def _json_arg(value):
    if isinstance(value, str):
        return value
    return json.dumps(value if value is not None else {}, default=str)


def _require_pack(params: dict[str, Any]) -> str:
    pack = str(params.get("pack_id") or "").strip()
    if not pack:
        raise ValueError("pack_id is required")
    return pack


def get_handlers():
    """Catalog labels for the shared audit writer."""

    def _pack(params):
        try:
            return _require_pack(params), None
        except ValueError as exc:
            return "", json.dumps({"ok": False, "error": str(exc)})

    def write_audit(params):
        pack, err = _pack(params)
        if err:
            return err
        return append_agent_audit_event(
            str(params["run_id"]), _json_arg(params.get("event_json")), pack
        )

    def write_evidence(params):
        pack, err = _pack(params)
        if err:
            return err
        return append_agent_audit_evidence(
            str(params["run_id"]), _json_arg(params.get("evidence_json")), pack
        )

    def begin(params):
        pack, err = _pack(params)
        if err:
            return err
        return begin_agent_audit_run(
            str(params["run_id"]), pack, params.get("source_branch")
        )

    def promote(params):
        pack, err = _pack(params)
        if err:
            return err
        return promote_agent_audit_run(str(params["run_id"]), pack)

    def abandon(params):
        pack, err = _pack(params)
        if err:
            return err
        return abandon_agent_audit_run(str(params["run_id"]), pack)

    return {
        "write_audit_event": write_audit,
        "append_agent_audit_event": write_audit,
        "append_agent_audit_evidence": write_evidence,
        "begin_agent_audit_run": begin,
        "promote_audit_run": promote,
        "promote_agent_audit_run": promote,
        "abandon_agent_audit_run": abandon,
    }
