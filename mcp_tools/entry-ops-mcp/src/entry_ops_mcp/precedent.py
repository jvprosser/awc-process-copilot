"""Read checkpoint precedent from bundled markdown or live Trino. Does not route or write."""

from __future__ import annotations

import os
import re
import time
from typing import Any

from entry_ops_core.checkpoints import (
    get_allowed_checkpoints,
    get_allowed_reason_codes,
    get_checkpoint_override_parents,
)
from entry_ops_core.entry import resolve_pack
from entry_ops_core.named_catalog import load_catalog
from entry_ops_mcp.sql_utils import get_agent_ops_schema, qualify, sql_quote

_CACHE: dict[tuple[str, str], tuple[float, dict[str, Any]]] = {}
_MISSING = (
    "SCHEMA_NOT_FOUND",
    "TABLE_NOT_FOUND",
    "COLUMN_NOT_FOUND",
    "TRINO_HOST IS NOT SET",
    "KNOX_JWT",
    "DOES NOT EXIST",
    "NO MODULE NAMED",
)


def _flag(name: str, default: str) -> str:
    return (os.getenv(name) or default).strip()


def _int_env(name: str, default: int) -> int:
    raw = (os.getenv(name) or "").strip()
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def role_bucket(pack_id: str) -> str:
    pack = str(pack_id or "").strip().lower()
    if pack in {"claims", "fnol"}:
        return "adjuster"
    if pack == "underwriting":
        return "underwriter"
    return "specialist"


def clear_precedent_cache() -> None:
    _CACHE.clear()


def invalidate_precedent_cache(pack_id: str | None = None) -> None:
    if pack_id in (None, ""):
        _CACHE.clear()
        return
    pack = str(pack_id).strip()
    for key in [item for item in _CACHE if item[0] == pack]:
        _CACHE.pop(key, None)


def _query_rows(sql: str) -> list[dict[str, Any]]:
    from entry_ops_mcp.trino_db import query_rows

    return query_rows(sql)


def _missing_or_unconfigured(exc: BaseException) -> bool:
    text = str(exc).upper()
    return any(token in text for token in _MISSING)


def _empty(
    pack: str,
    key: str,
    *,
    source: str,
    ok: bool = True,
    error: str | None = None,
) -> dict[str, Any]:
    payload = {
        "ok": ok,
        "found": False,
        "pack_id": pack,
        "checkpoint_key": key,
        "precedent_markdown": "",
        "bullets": [],
        "source": source,
    }
    if error:
        payload["error"] = error
    return payload


def _read_bundled_file(pack: str, key: str, *, source: str) -> dict[str, Any]:
    pack_dir = resolve_pack(pack)
    precedents_dir = (pack_dir / "precedents").resolve()
    target = (precedents_dir / f"{key}.md").resolve()
    if target.parent != precedents_dir:
        return {"ok": False, "error": "checkpoint_key escapes precedents"}
    if not target.is_file():
        return _empty(pack, key, source=source)
    return {
        "ok": True,
        "found": True,
        "pack_id": pack,
        "checkpoint_key": key,
        "precedent_markdown": target.read_text(encoding="utf-8"),
        "bullets": [],
        "source": source,
    }


def _catalog_schema(pack: str) -> tuple[str, str]:
    catalog = load_catalog(resolve_pack(pack) / "catalog" / "catalog.yaml")
    package = str(catalog.get("package") or "").strip()
    database = str(catalog.get("database") or "").strip()
    return package, database


def _iso(value: Any) -> str:
    if value is None:
        return ""
    if hasattr(value, "isoformat"):
        text = value.isoformat()
    else:
        text = str(value).strip()
    return text.replace("+00:00", "Z")


def _slug(decision: str, code: str) -> str:
    raw = f"{decision}-{code}".strip().lower().replace("_", "-")
    return re.sub(r"[^a-z0-9-]+", "-", raw).strip("-") or "precedent"


def _label(pack: str, checkpoint_key: str, decision: str, code: str) -> str:
    codes = get_allowed_reason_codes(pack)
    label = ((codes.get(checkpoint_key) or {}).get(decision) or {}).get(code)
    if label:
        return label
    return code.replace("_", " ").title()


def render_precedent_markdown(
    pack_id: str,
    checkpoint_key: str,
    bullets: list[dict[str, Any]],
    *,
    graduation_min: int,
) -> str:
    lines = [
        f"# Team Precedent: {checkpoint_key}",
        "",
        f"Pack `{pack_id}`. Advisory only. This does not change CEL routing.",
        "",
        "## Team Precedent",
        "",
    ]
    for item in bullets:
        lines.append(
            f"- **{item['id']}** `{item['response_value']}` "
            f"({item['citation_count']} citations, {item['role']}, "
            f"{item['date_start']} to {item['date_end']}): {item['summary']}"
        )
    lines.extend(["", "## Rule Graduation Candidates", ""])
    graduates = [item for item in bullets if item["citation_count"] >= graduation_min]
    if not graduates:
        lines.append("None.")
    else:
        for item in graduates:
            lines.append(
                f"- **{item['id']}** `{item['response_value']}` "
                f"({item['citation_count']} citations) may be promoted into a CEL probe."
            )
    lines.append("")
    return "\n".join(lines)


def _curated_sql(schema: str, pack: str, key: str) -> str:
    return (
        "SELECT precedent_id, decision_value, reason_code, summary_text, source_type, "
        "CAST(citation_count AS INTEGER) AS citation_count, role_bucket, "
        "date_start, date_end, status "
        f"FROM {qualify(schema)}.checkpoint_precedent "
        f"WHERE pack_id = {sql_quote(pack)} "
        f"AND checkpoint_key = {sql_quote(key)} "
        "AND status IN ('APPROVED', 'REJECTED', 'GRADUATED')"
    )


def _live_sql(schema: str, pack: str, key: str, child_keys: list[str], min_citations: int) -> str:
    parent = (
        "SELECT entry_id, response_value, reason_code, created_at FROM ("
        "SELECT entry_id, response_value, reason_code, created_at, "
        "ROW_NUMBER() OVER (PARTITION BY entry_id ORDER BY created_at DESC) AS rn "
        f"FROM {qualify(schema)}.entry_checkpoint_response "
        f"WHERE pack_id = {sql_quote(pack)} "
        f"AND checkpoint_key = {sql_quote(key)}"
        ") t WHERE rn = 1"
    )
    if not child_keys:
        return (
            "SELECT UPPER(TRIM(parent.response_value)) AS decision_value, "
            "UPPER(TRIM(COALESCE(parent.reason_code, ''))) AS reason_code, "
            "CAST(COUNT(DISTINCT parent.entry_id) AS INTEGER) AS citation_count, "
            "MIN(parent.created_at) AS date_start, "
            "MAX(parent.created_at) AS date_end "
            f"FROM ({parent}) parent "
            "WHERE UPPER(TRIM(COALESCE(parent.reason_code, ''))) <> '' "
            "AND UPPER(TRIM(COALESCE(parent.reason_code, ''))) <> 'OTHER' "
            "GROUP BY UPPER(TRIM(parent.response_value)), "
            "UPPER(TRIM(COALESCE(parent.reason_code, ''))) "
            f"HAVING COUNT(DISTINCT parent.entry_id) >= {int(min_citations)}"
        )
    quoted = ", ".join(sql_quote(item) for item in child_keys)
    child = (
        "SELECT entry_id, reason_code, created_at FROM ("
        "SELECT entry_id, reason_code, created_at, "
        "ROW_NUMBER() OVER (PARTITION BY entry_id ORDER BY created_at DESC) AS rn "
        f"FROM {qualify(schema)}.entry_checkpoint_response "
        f"WHERE pack_id = {sql_quote(pack)} "
        f"AND checkpoint_key IN ({quoted})"
        ") t WHERE rn = 1"
    )
    effective = (
        "CASE WHEN child.reason_code IS NOT NULL AND TRIM(child.reason_code) <> '' "
        "THEN UPPER(TRIM(child.reason_code)) "
        "ELSE UPPER(TRIM(COALESCE(parent.reason_code, ''))) END"
    )
    stamp = (
        "COALESCE(CASE WHEN child.created_at >= parent.created_at "
        "THEN child.created_at END, parent.created_at)"
    )
    return (
        "SELECT UPPER(TRIM(parent.response_value)) AS decision_value, "
        f"{effective} AS reason_code, "
        "CAST(COUNT(DISTINCT parent.entry_id) AS INTEGER) AS citation_count, "
        f"MIN({stamp}) AS date_start, "
        f"MAX({stamp}) AS date_end "
        f"FROM ({parent}) parent "
        f"LEFT JOIN ({child}) child "
        "ON child.entry_id = parent.entry_id "
        "AND child.created_at >= parent.created_at "
        f"WHERE {effective} <> '' AND {effective} <> 'OTHER' "
        "GROUP BY UPPER(TRIM(parent.response_value)), "
        f"{effective} "
        f"HAVING COUNT(DISTINCT parent.entry_id) >= {int(min_citations)}"
    )


def _merge_bullets(
    pack: str,
    key: str,
    curated: list[dict[str, Any]],
    live: list[dict[str, Any]],
    *,
    auto_publish: bool,
    min_citations: int,
) -> list[dict[str, Any]]:
    suppressed = {
        (
            str(row.get("decision_value") or "").strip().upper(),
            str(row.get("reason_code") or "").strip().upper(),
        )
        for row in curated
        if str(row.get("status") or "").strip().upper() in {"REJECTED", "GRADUATED"}
    }
    live_by_key = {
        (
            str(row.get("decision_value") or "").strip().upper(),
            str(row.get("reason_code") or "").strip().upper(),
        ): row
        for row in live
    }
    bullets: list[dict[str, Any]] = []
    emitted: set[tuple[str, str]] = set()
    default_role = role_bucket(pack)
    for row in curated:
        status = str(row.get("status") or "").strip().upper()
        source_type = str(row.get("source_type") or "").strip().upper()
        decision = str(row.get("decision_value") or "").strip().upper()
        code = str(row.get("reason_code") or "").strip().upper()
        pair = (decision, code)
        if status != "APPROVED" or pair in suppressed:
            continue
        live_row = live_by_key.get(pair) or {}
        curated_count = int(row.get("citation_count") or 0)
        live_count = int(live_row.get("citation_count") or 0)
        count = max(curated_count, live_count)
        if source_type == "CURATED_PROSE" and count < min_citations:
            continue
        if source_type not in {"STRUCTURED_CODE", "CURATED_PROSE"}:
            continue
        date_end = _iso(row.get("date_end"))
        live_end = _iso(live_row.get("date_end"))
        if live_end and live_end > date_end:
            date_end = live_end
        bullets.append(
            {
                "id": _slug(decision, code or str(row.get("precedent_id") or "prose")),
                "response_value": decision,
                "reason_code": code,
                "citation_count": count,
                "date_start": _iso(row.get("date_start") or live_row.get("date_start")),
                "date_end": date_end,
                "role": str(row.get("role_bucket") or default_role),
                "summary": str(row.get("summary_text") or ""),
            }
        )
        emitted.add(pair)
    if auto_publish:
        for pair, row in live_by_key.items():
            if pair in suppressed or pair in emitted:
                continue
            decision, code = pair
            count = int(row.get("citation_count") or 0)
            if count < min_citations or not code or code == "OTHER":
                continue
            bullets.append(
                {
                    "id": _slug(decision, code),
                    "response_value": decision,
                    "reason_code": code,
                    "citation_count": count,
                    "date_start": _iso(row.get("date_start")),
                    "date_end": _iso(row.get("date_end")),
                    "role": default_role,
                    "summary": _label(pack, key, decision, code),
                }
            )
    bullets.sort(key=lambda item: (-int(item["citation_count"]), item["response_value"], item["id"]))
    return bullets


def _live_precedent(pack: str, key: str) -> dict[str, Any]:
    ttl = _int_env("PRECEDENT_CACHE_TTL_SECONDS", 60)
    cache_key = (pack, key)
    now = time.monotonic()
    cached = _CACHE.get(cache_key)
    if cached and now - cached[0] <= ttl:
        payload = dict(cached[1])
        payload["cached"] = True
        return payload

    fallback = _flag("PRECEDENT_FILE_FALLBACK", "1") == "1"
    auto_publish = _flag("PRECEDENT_AUTO_PUBLISH_CODES", "1") == "1"
    min_citations = _int_env("PRECEDENT_MIN_CITATIONS", 3)
    graduation_min = _int_env("PRECEDENT_GRADUATION_CITATIONS", 5)
    try:
        package, schema = _catalog_schema(pack)
    except (OSError, ValueError, FileNotFoundError):
        return _read_bundled_file(pack, key, source="file")
    if package == "fixtures":
        return _read_bundled_file(pack, key, source="file")
    schema = get_agent_ops_schema()

    parents = get_checkpoint_override_parents(pack)
    child_keys = [child for child, parent in parents.items() if parent == key]
    host = (os.getenv("TRINO_HOST") or "").strip()
    token = (os.getenv("TRINO_JWT") or os.getenv("KNOX_JWT") or "").strip()
    if not host or not token:
        if fallback:
            return _read_bundled_file(pack, key, source="file_fallback")
        return _empty(pack, key, source="trino", ok=False, error="Trino is not configured")
    curated: list[dict[str, Any]] = []
    try:
        curated = _query_rows(_curated_sql(schema, pack, key))
    except Exception as exc:
        text = str(exc).upper()
        table_missing = "TABLE_NOT_FOUND" in text or "DOES NOT EXIST" in text
        if table_missing:
            curated = []
        elif fallback and _missing_or_unconfigured(exc):
            return _read_bundled_file(pack, key, source="file_fallback")
        else:
            return _empty(pack, key, source="trino", ok=False, error=str(exc))

    try:
        live = _query_rows(_live_sql(schema, pack, key, child_keys, min_citations))
    except Exception as exc:
        if fallback and _missing_or_unconfigured(exc):
            return _read_bundled_file(pack, key, source="file_fallback")
        return _empty(pack, key, source="trino", ok=False, error=str(exc))

    bullets = _merge_bullets(
        pack,
        key,
        curated,
        live,
        auto_publish=auto_publish,
        min_citations=min_citations,
    )
    has_curated = bool(curated)
    if not bullets:
        if fallback and not has_curated:
            return _read_bundled_file(pack, key, source="file_fallback")
        payload = _empty(pack, key, source="trino")
        payload["cached"] = False
        _CACHE[cache_key] = (now, dict(payload))
        return payload

    payload = {
        "ok": True,
        "found": True,
        "pack_id": pack,
        "checkpoint_key": key,
        "precedent_markdown": render_precedent_markdown(
            pack, key, bullets, graduation_min=graduation_min
        ),
        "bullets": bullets,
        "source": "trino",
        "cached": False,
    }
    _CACHE[cache_key] = (now, dict(payload))
    return payload


def read_checkpoint_precedent(pack_id: str, checkpoint_key: str) -> dict[str, Any]:
    """Return the reviewed markdown for one declared checkpoint, if it exists."""
    pack = str(pack_id or "").strip()
    key = str(checkpoint_key or "").strip()
    if not pack:
        return {"ok": False, "error": "pack_id is required"}
    if not key or "/" in key or "\\" in key or ".." in key:
        return {"ok": False, "error": "checkpoint_key escapes precedents"}
    try:
        resolve_pack(pack)
        allowed = get_allowed_checkpoints(pack)
        parents = get_checkpoint_override_parents(pack)
    except (OSError, ValueError, FileNotFoundError) as exc:
        return {"ok": False, "error": str(exc)}
    if key not in allowed:
        return {"ok": False, "error": f"unknown checkpoint_key {key}"}
    if key in parents:
        return _empty(pack, key, source="none")

    from entry_ops_mcp.stub_store import is_stub_mode

    source = _flag("PRECEDENT_SOURCE", "trino").lower()
    if is_stub_mode() or source == "file":
        return _read_bundled_file(pack, key, source="file")
    return _live_precedent(pack, key)


get_checkpoint_precedent = read_checkpoint_precedent
