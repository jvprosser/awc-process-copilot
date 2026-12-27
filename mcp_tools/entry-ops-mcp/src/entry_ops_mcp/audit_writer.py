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
import os
import re
from typing import Any

from entry_ops_mcp.sql_utils import qualify, sql_quote, validate_ident

_RUN_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$")
_BOOL_TRUE = {"true", "t", "1", "yes"}
_BOOL_FALSE = {"false", "f", "0", "no"}


def _default_database(database: str | None) -> str:
    chosen = database or os.getenv("IMPALA_DATABASE")
    if not chosen:
        raise ValueError("database is required")
    return chosen


def validate_run_id(run_id: str) -> str:
    rid = (run_id or "").strip()
    if not _RUN_ID_RE.match(rid):
        raise ValueError(
            "run_id must be 1–128 chars: alnum, underscore, dot, hyphen; "
            "must start with alnum"
        )
    return rid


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


def insert_audit_event_sql(database: str, event: dict[str, Any]) -> str:
    db = validate_ident(database, "database")
    cols = [
        "run_id",
        "event_ts",
        "claim_id",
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
        _sql_varchar(event.get("run_id")),
        f"CAST({sql_quote(str(event.get('event_ts')))} AS TIMESTAMP)"
        if event.get("event_ts")
        else "CURRENT_TIMESTAMP",
        _sql_varchar(event.get("claim_id")),
        _sql_varchar(event.get("event_type")),
        _sql_varchar(event.get("next_step")),
        _sql_varchar(event.get("agent_role")),
        _sql_varchar(event.get("lane")),
        _sql_bool(event.get("needs_llm")),
        _sql_bool(event.get("terminal")),
        _sql_probe_ids(event.get("reason_probe_ids")),
        _json_field(event.get("payload_json"), fallback=event),
    ]
    return f"INSERT INTO {qualify(db)}.agent_run_audit ({', '.join(cols)}) VALUES ({', '.join(values)})"


def insert_audit_evidence_sql(database: str, evidence: dict[str, Any]) -> str:
    db = validate_ident(database, "database")
    cols = [
        "run_id",
        "evidence_ts",
        "claim_id",
        "evidence_type",
        "probe_id",
        "content_format",
        "content_text",
        "content_uri",
    ]
    content = evidence.get("content_text") or json.dumps(evidence, default=str)
    values = [
        _sql_varchar(evidence.get("run_id")),
        f"CAST({sql_quote(str(evidence.get('evidence_ts')))} AS TIMESTAMP)"
        if evidence.get("evidence_ts")
        else "CURRENT_TIMESTAMP",
        _sql_varchar(evidence.get("claim_id")),
        _sql_varchar(evidence.get("evidence_type")),
        _sql_varchar(evidence.get("probe_id")),
        _sql_varchar(evidence.get("content_format") or "json"),
        _sql_varchar(content),
        _sql_varchar(evidence.get("content_uri")),
    ]
    return (
        f"INSERT INTO {qualify(db)}.agent_run_evidence ({', '.join(cols)}) "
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
    database: str | None = None,
    source_branch: str | None = None,
) -> str:
    """Start an audit run (Impala: table-append mode, no Iceberg branch)."""
    try:
        rid = validate_run_id(run_id)
        db = validate_ident(_default_database(database), "database")
    except ValueError as exc:
        return json.dumps({"error": str(exc)})

    return json.dumps(
        {
            "run_id": rid,
            "database": db,
            "mode": "table_append",
            "source_branch": source_branch or "main",
            "note": (
                "Impala path writes audit rows to main tables keyed by run_id. "
                "Hive WAP branches are not available on this server."
            ),
        }
    )


def append_agent_audit_event(
    run_id: str,
    event_json: str,
    database: str | None = None,
) -> str:
    from entry_ops_mcp.trino_db import execute_dml

    try:
        rid = validate_run_id(run_id)
        db = validate_ident(_default_database(database), "database")
        event = _parse_json_arg(event_json, "event_json")
        event = {**event, "run_id": rid}
        sql = insert_audit_event_sql(db, event)
    except ValueError as exc:
        return json.dumps({"error": str(exc)})
    result = execute_dml(sql)
    if isinstance(result, str) and result.startswith("Error:"):
        return json.dumps({"error": result, "run_id": rid, "database": db})
    return json.dumps(
        {"ok": True, "run_id": rid, "database": db, "table": "agent_run_audit"}
    )


def append_agent_audit_evidence(
    run_id: str,
    evidence_json: str,
    database: str | None = None,
) -> str:
    from entry_ops_mcp.trino_db import execute_dml

    try:
        rid = validate_run_id(run_id)
        db = validate_ident(_default_database(database), "database")
        evidence = _parse_json_arg(evidence_json, "evidence_json")
        evidence = {**evidence, "run_id": rid}
        sql = insert_audit_evidence_sql(db, evidence)
    except ValueError as exc:
        return json.dumps({"error": str(exc)})
    result = execute_dml(sql)
    if isinstance(result, str) and result.startswith("Error:"):
        return json.dumps({"error": result, "run_id": rid, "database": db})
    return json.dumps(
        {"ok": True, "run_id": rid, "database": db, "table": "agent_run_evidence"}
    )


def promote_agent_audit_run(
    run_id: str,
    database: str | None = None,
) -> str:
    try:
        rid = validate_run_id(run_id)
        db = validate_ident(_default_database(database), "database")
    except ValueError as exc:
        return json.dumps({"error": str(exc)})

    return json.dumps(
        {
            "ok": True,
            "run_id": rid,
            "database": db,
            "mode": "table_append",
            "note": "No branch promote on Impala; audit rows already on main.",
        }
    )


def abandon_agent_audit_run(
    run_id: str,
    database: str | None = None,
) -> str:
    """Best-effort DELETE of audit/evidence rows for run_id."""
    from entry_ops_mcp.trino_db import execute_dml

    try:
        rid = validate_run_id(run_id)
        db = validate_ident(_default_database(database), "database")
    except ValueError as exc:
        return json.dumps({"error": str(exc)})

    q_rid = sql_quote(rid)
    results = {}
    for table in ("agent_run_audit", "agent_run_evidence"):
        sql = f"DELETE FROM {qualify(db)}.{table} WHERE run_id = {q_rid}"
        results[table] = execute_dml(sql)

    errors = {
        t: r for t, r in results.items() if isinstance(r, str) and r.startswith("Error:")
    }
    if errors:
        return json.dumps(
            {"ok": False, "run_id": rid, "database": db, "errors": errors}
        )
    return json.dumps(
        {
            "ok": True,
            "run_id": rid,
            "database": db,
            "mode": "table_append",
            "deleted_from": list(results.keys()),
        }
    )


def record_audit_event(
    pack_id: str,
    run_id: str,
    event_json: str | dict[str, Any],
) -> dict[str, Any]:
    """Append one audit event without a catalog write.

    Fixture packs and stub mode return before Trino. Live mode calls
    ``append_agent_audit_event(run_id, event_json, database)``.
    """
    from entry_ops_core.entry import resolve_pack
    from entry_ops_core.named_catalog import load_catalog
    from entry_ops_mcp.stub_store import is_stub_mode

    try:
        pack = str(pack_id or "").strip()
        if not pack:
            raise ValueError("pack_id is required")
        rid = validate_run_id(run_id)
        _parse_json_arg(event_json, "event_json")
        catalog = load_catalog(resolve_pack(pack) / "catalog" / "catalog.yaml")
    except (OSError, ValueError, FileNotFoundError) as exc:
        return {"ok": False, "error": str(exc)}

    if str(catalog.get("package") or "") == "fixtures":
        return {"ok": True, "fixture": True, "mode": "fixture"}
    if is_stub_mode():
        return {"ok": True, "stub": True, "label": "write_audit_event"}
    database = catalog.get("database")
    if database in (None, ""):
        return {"ok": False, "error": "catalog.yaml database is required"}
    raw = append_agent_audit_event(rid, event_json, str(database))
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


def get_handlers():
    """Catalog labels for the shared audit writer."""

    def database(params):
        return params.get("database")

    return {
        "write_audit_event": lambda p: append_agent_audit_event(
            str(p["run_id"]), _json_arg(p.get("event_json")), database(p)
        ),
        "append_agent_audit_event": lambda p: append_agent_audit_event(
            str(p["run_id"]), _json_arg(p.get("event_json")), database(p)
        ),
        "append_agent_audit_evidence": lambda p: append_agent_audit_evidence(
            str(p["run_id"]), _json_arg(p.get("evidence_json")), database(p)
        ),
        "begin_agent_audit_run": lambda p: begin_agent_audit_run(
            str(p["run_id"]), database(p), p.get("source_branch")
        ),
        "promote_audit_run": lambda p: promote_agent_audit_run(str(p["run_id"]), database(p)),
        "promote_agent_audit_run": lambda p: promote_agent_audit_run(
            str(p["run_id"]), database(p)
        ),
        "abandon_agent_audit_run": lambda p: abandon_agent_audit_run(
            str(p["run_id"]), database(p)
        ),
    }
