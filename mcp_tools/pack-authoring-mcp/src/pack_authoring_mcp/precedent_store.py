"""Table-scoped checkpoint_precedent reads and writes for Pack Studio."""

from __future__ import annotations

import base64
import json
import os
import re
from typing import Any, Callable

import yaml

from entry_ops_core.checkpoints import get_allowed_reason_codes, get_checkpoint_override_parents
from entry_ops_core.precedent_compile import (
    GRADUATION_MIN,
    compile_trino_candidates,
    has_pii_or_raw_ids,
    scrub_text,
    write_candidates,
)
from pack_authoring_mcp.trino_readonly import query_rows, session_user
from pack_authoring_mcp.workspace import _safe_id, baseline_packs

_PACK_ID_RE = re.compile(r"^[a-z][a-z0-9_]{1,48}$")
_SCHEMA_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_CATALOG_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_-]*$")
_CHECKPOINT_RE = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")
_PRECEDENT_ID_RE = re.compile(r"^[a-f0-9]{16}$")
_STUB = {"1", "true", "yes"}
_DECISIONS = {"APPROVED", "REJECTED", "GRADUATED"}

QueryFn = Callable[[str], list[dict[str, Any]]]
DmlFn = Callable[[str], str]


def _jwt() -> str:
    return (os.getenv("KNOX_JWT") or os.getenv("TRINO_JWT") or "").strip()


def _require_live() -> str:
    if (os.getenv("TRINO_STUB_MODE") or "").strip().lower() in _STUB:
        raise RuntimeError("TRINO_STUB_MODE=1: live Trino connection blocked")
    token = _jwt()
    if not (os.getenv("TRINO_HOST") or "").strip() or not token:
        raise RuntimeError("trino is not configured")
    return token


def _caller_jwt_sub() -> str:
    token = _jwt()
    if token.lower().startswith("bearer "):
        token = token[7:].strip()
    parts = token.split(".")
    if len(parts) < 2:
        raise RuntimeError("JWT sub is missing")
    padded = parts[1] + "=" * (-len(parts[1]) % 4)
    try:
        payload = json.loads(base64.urlsafe_b64decode(padded.encode("ascii")))
    except (ValueError, json.JSONDecodeError) as exc:
        raise RuntimeError("JWT sub is missing") from exc
    sub = payload.get("sub") if isinstance(payload, dict) else None
    text = str(sub).strip() if sub else ""
    if not text or len(text) > 256:
        raise RuntimeError("JWT sub is missing")
    return text


def sql_quote(value: Any) -> str:
    if value is None:
        return "NULL"
    if isinstance(value, bool):
        raise ValueError("boolean SQL literals are not allowed")
    if isinstance(value, int):
        return str(value)
    text = str(value).replace("'", "''")
    return f"'{text}'"


def qualify(schema: str) -> str:
    catalog = (os.getenv("TRINO_CATALOG") or "iceberg-base").strip()
    if not _CATALOG_RE.match(catalog):
        raise ValueError(f"invalid catalog: {catalog}")
    if not _SCHEMA_RE.match(schema):
        raise ValueError(f"invalid schema: {schema}")
    return f'"{catalog}"."{schema}"'


def get_agent_ops_schema() -> str:
    schema = (os.environ.get("AGENT_OPS_SCHEMA", "agent_ops").strip() or "agent_ops")
    if not _SCHEMA_RE.match(schema):
        raise ValueError(f"invalid schema: {schema}")
    return schema


def _strip_quoted_literals(sql: str) -> str:
    out: list[str] = []
    i = 0
    n = len(sql)
    while i < n:
        if sql[i] != "'":
            out.append(sql[i])
            i += 1
            continue
        i += 1
        closed = False
        while i < n:
            if sql[i] == "'":
                if i + 1 < n and sql[i + 1] == "'":
                    i += 2
                    continue
                i += 1
                closed = True
                break
            i += 1
        if not closed:
            raise ValueError("unclosed SQL string literal")
        out.append("'?'")
    return "".join(out)


def _execute_precedent_dml(sql: str, expected_table: str) -> str:
    skeleton = _strip_quoted_literals(sql).strip()
    for token in (";", "--", "/*", "*/"):
        if token in skeleton:
            raise ValueError("SQL must be one statement on checkpoint_precedent")
    insert_ok = skeleton.startswith(f"INSERT INTO {expected_table} ")
    update_ok = skeleton.startswith(f"UPDATE {expected_table} SET ") and " WHERE " in skeleton
    if not insert_ok and not update_ok:
        raise ValueError("SQL must be INSERT or UPDATE on checkpoint_precedent")
    token = _require_live()
    user = session_user(token)
    from trino.auth import JWTAuthentication
    from trino.dbapi import connect

    conn = connect(
        host=os.environ["TRINO_HOST"].strip(),
        port=int(os.getenv("TRINO_PORT") or "443"),
        user=user,
        catalog=os.getenv("TRINO_CATALOG") or "iceberg-base",
        http_scheme=os.getenv("TRINO_HTTP_SCHEME") or "https",
        auth=JWTAuthentication(token),
    )
    try:
        cur = conn.cursor()
        cur.execute(sql)
        try:
            conn.commit()
        except Exception:
            pass
    finally:
        conn.close()
    return "ok"


def _load_pack(pack_id: str) -> dict[str, Any]:
    pack = str(pack_id or "").strip()
    if not _PACK_ID_RE.match(pack):
        raise ValueError(f"invalid pack_id {pack_id}")
    pack_dir = baseline_packs() / _safe_id(pack)
    if not (pack_dir / "pack.yaml").is_file():
        raise FileNotFoundError(f"unknown pack_id {pack}")
    catalog = yaml.safe_load((pack_dir / "catalog" / "catalog.yaml").read_text(encoding="utf-8")) or {}
    if not isinstance(catalog, dict):
        raise ValueError("catalog.yaml must be a mapping")
    if catalog.get("package") == "fixtures":
        raise ValueError("fixture packs cannot read checkpoint_precedent")
    schema = get_agent_ops_schema()
    playbook = yaml.safe_load((pack_dir / "playbook" / "playbook.yaml").read_text(encoding="utf-8")) or {}
    if not isinstance(playbook, dict):
        raise ValueError("playbook.yaml must be a mapping")
    labels = get_allowed_reason_codes(playbook)
    parents = get_checkpoint_override_parents(playbook)
    return {
        "pack_id": pack,
        "schema": schema,
        "labels": labels,
        "parents": parents,
        "expected_table": f"{qualify(schema)}.checkpoint_precedent",
    }


def _check_inputs(ctx: dict[str, Any], checkpoint_key: str, min_citations: int) -> str:
    if int(min_citations) < 1:
        raise ValueError("min_citations must be >= 1")
    key = str(checkpoint_key or "").strip()
    if not key:
        return ""
    if not _CHECKPOINT_RE.match(key):
        raise ValueError(f"invalid checkpoint_key {key}")
    allowed = set(ctx["labels"]) | set(ctx["parents"].values())
    if key not in allowed:
        raise ValueError(f"unknown checkpoint_key {key}")
    return key


def _keys(ctx: dict[str, Any], checkpoint_key: str) -> list[str]:
    parents = ctx["parents"]
    labels = ctx["labels"]
    if checkpoint_key:
        children = [child for child, parent in parents.items() if parent == checkpoint_key]
        return [checkpoint_key, *children]
    return sorted(set(labels) | set(parents) | set(parents.values()))


def _read_rows(ctx: dict[str, Any], checkpoint_key: str, lookup: QueryFn) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    keys = _keys(ctx, checkpoint_key)
    quoted = ", ".join(sql_quote(item) for item in keys)
    table = f"{qualify(ctx['schema'])}.entry_checkpoint_response"
    rows = lookup(
        "SELECT checkpoint_id, entry_id, checkpoint_key, response_value, "
        "response_notes, reason_code, created_at "
        f"FROM {table} WHERE pack_id = {sql_quote(ctx['pack_id'])} "
        f"AND checkpoint_key IN ({quoted})"
    )
    where = f"pack_id = {sql_quote(ctx['pack_id'])}"
    if checkpoint_key:
        where += f" AND checkpoint_key = {sql_quote(checkpoint_key)}"
    existing = lookup(
        "SELECT precedent_id, pack_id, checkpoint_key, decision_value, reason_code, "
        "summary_text, source_type, citation_count, role_bucket, date_start, date_end, "
        "status, reviewed_by, reviewed_at, updated_at "
        f"FROM {ctx['expected_table']} WHERE {where}"
    )
    return rows, existing


def _public_existing(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    hidden = {"response_notes", "entry_id", "responded_by"}
    cleaned = []
    for row in rows:
        cleaned.append({key: value for key, value in row.items() if str(key).lower() not in hidden})
    return cleaned


def _attach(candidates: list[dict[str, Any]], existing: list[dict[str, Any]]) -> list[dict[str, Any]]:
    by_id = {str(row.get("precedent_id") or ""): row for row in existing}
    attached = []
    for item in candidates:
        current = by_id.get(item["precedent_id"]) or {}
        row = dict(item)
        row["current_status"] = current.get("status")
        row["current_summary_text"] = current.get("summary_text")
        row["graduation_ready"] = int(item.get("citation_count") or 0) >= GRADUATION_MIN
        attached.append(row)
    return attached


def _fail(exc: BaseException) -> dict[str, Any]:
    return {"ok": False, "error": str(exc)}


def list_precedent_candidates(
    pack_id: str,
    checkpoint_key: str = "",
    min_citations: int = 3,
    *,
    query_fn: QueryFn | None = None,
) -> dict[str, Any]:
    try:
        ctx = _load_pack(pack_id)
        key = _check_inputs(ctx, checkpoint_key, min_citations)
        if not ctx["labels"] and not ctx["parents"]:
            return {
                "ok": True,
                "pack_id": ctx["pack_id"],
                "schema": ctx["schema"],
                "candidates": [],
                "existing_precedents": [],
            }
        _require_live()
        lookup = query_fn or query_rows
        rows, existing = _read_rows(ctx, key, lookup)
        candidates = compile_trino_candidates(
            ctx["pack_id"],
            rows,
            min_citations=int(min_citations),
            labels=ctx["labels"],
            parents=ctx["parents"],
        )
        if key:
            candidates = [item for item in candidates if item["checkpoint_key"] == key]
        return {
            "ok": True,
            "pack_id": ctx["pack_id"],
            "schema": ctx["schema"],
            "candidates": _attach(candidates, existing),
            "existing_precedents": _public_existing(existing),
        }
    except (OSError, ValueError, RuntimeError, FileNotFoundError) as exc:
        return _fail(exc)
    except Exception as exc:
        return _fail(exc)


def sync_precedent_candidates(
    pack_id: str,
    checkpoint_key: str = "",
    min_citations: int = 3,
    *,
    query_fn: QueryFn | None = None,
    execute_dml_fn: DmlFn | None = None,
) -> dict[str, Any]:
    try:
        ctx = _load_pack(pack_id)
        key = _check_inputs(ctx, checkpoint_key, min_citations)
        if not ctx["labels"] and not ctx["parents"]:
            return {
                "ok": True,
                "pack_id": ctx["pack_id"],
                "schema": ctx["schema"],
                "statements_executed": 0,
                "candidates": [],
            }
        _require_live()
        _caller_jwt_sub()
        lookup = query_fn or query_rows
        rows, existing = _read_rows(ctx, key, lookup)
        candidates = compile_trino_candidates(
            ctx["pack_id"],
            rows,
            min_citations=int(min_citations),
            labels=ctx["labels"],
            parents=ctx["parents"],
        )
        if key:
            candidates = [item for item in candidates if item["checkpoint_key"] == key]
        dml = execute_dml_fn or (
            lambda sql: _execute_precedent_dml(sql, ctx["expected_table"])
        )
        written = write_candidates(
            candidates,
            existing,
            schema=ctx["schema"],
            execute_dml=dml,
            sql_quote=sql_quote,
            qualify=qualify,
        )
        return {
            "ok": True,
            "pack_id": ctx["pack_id"],
            "schema": ctx["schema"],
            "statements_executed": len(written),
            "candidates": candidates,
        }
    except (OSError, ValueError, RuntimeError, FileNotFoundError) as exc:
        return _fail(exc)
    except Exception as exc:
        return _fail(exc)


def _exempt_labels(labels: dict[str, dict[str, dict[str, str]]], checkpoint_key: str) -> list[str]:
    found: list[str] = []
    for bucket in (labels.get(checkpoint_key) or {}).values():
        found.extend(str(label) for label in bucket.values())
    return found


def review_precedent(
    pack_id: str,
    precedent_id: str,
    decision: str,
    summary_text: str = "",
    *,
    query_fn: QueryFn | None = None,
    execute_dml_fn: DmlFn | None = None,
) -> dict[str, Any]:
    try:
        ctx = _load_pack(pack_id)
        pid = str(precedent_id or "").strip()
        if not _PRECEDENT_ID_RE.match(pid):
            raise ValueError(f"invalid precedent_id {precedent_id}")
        decision_upper = str(decision or "").strip().upper()
        if decision_upper not in _DECISIONS:
            raise ValueError(f"invalid decision {decision}")
        _require_live()
        reviewer = _caller_jwt_sub()
        lookup = query_fn or query_rows
        rows = lookup(
            "SELECT precedent_id, checkpoint_key, summary_text, status "
            f"FROM {ctx['expected_table']} "
            f"WHERE pack_id = {sql_quote(ctx['pack_id'])} "
            f"AND precedent_id = {sql_quote(pid)} LIMIT 1"
        )
        if not rows:
            return {"ok": False, "error": f"precedent not found: {pid}"}
        row = rows[0]
        incoming = str(summary_text or "")
        exempt = _exempt_labels(ctx["labels"], str(row.get("checkpoint_key") or ""))
        if not incoming.strip():
            existing_summary = str(row.get("summary_text") or "")
            if existing_summary:
                exempt.append(existing_summary)
        if incoming.strip():
            if "\x00" in incoming or any(ord(char) < 32 for char in incoming):
                raise ValueError("summary_text contains control characters")
            if has_pii_or_raw_ids(incoming, exempt_labels=exempt):
                return {
                    "ok": False,
                    "error": "summary_text contains PII or raw identifiers; redact before approving",
                    "scrubbed_preview": scrub_text(incoming),
                }
            final_summary = incoming.strip()
        else:
            final_summary = str(row.get("summary_text") or "")
            if decision_upper == "APPROVED" and not final_summary.strip():
                raise ValueError("summary_text is required to approve a blank precedent")
        if decision_upper == "APPROVED":
            sql = (
                f"UPDATE {ctx['expected_table']} SET "
                f"status = 'APPROVED', summary_text = {sql_quote(final_summary)}, "
                f"reviewed_by = {sql_quote(reviewer)}, "
                "reviewed_at = CURRENT_TIMESTAMP, updated_at = CURRENT_TIMESTAMP "
                f"WHERE pack_id = {sql_quote(ctx['pack_id'])} "
                f"AND precedent_id = {sql_quote(pid)}"
            )
        else:
            sql = (
                f"UPDATE {ctx['expected_table']} SET "
                f"status = {sql_quote(decision_upper)}, "
                f"reviewed_by = {sql_quote(reviewer)}, "
                "reviewed_at = CURRENT_TIMESTAMP, updated_at = CURRENT_TIMESTAMP "
                f"WHERE pack_id = {sql_quote(ctx['pack_id'])} "
                f"AND precedent_id = {sql_quote(pid)}"
            )
        dml = execute_dml_fn or (
            lambda statement: _execute_precedent_dml(statement, ctx["expected_table"])
        )
        dml(sql)
        return {
            "ok": True,
            "pack_id": ctx["pack_id"],
            "schema": ctx["schema"],
            "precedent_id": pid,
            "previous_status": row.get("status"),
            "new_status": decision_upper,
            "summary_text": final_summary,
            "reviewed_by": reviewer,
        }
    except (OSError, ValueError, RuntimeError, FileNotFoundError) as exc:
        return _fail(exc)
    except Exception as exc:
        return _fail(exc)
