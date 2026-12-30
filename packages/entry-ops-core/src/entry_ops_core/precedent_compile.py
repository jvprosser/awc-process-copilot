"""Stdlib helpers for live checkpoint precedent compile and candidate writes."""

from __future__ import annotations

import hashlib
import json
import re
from collections import defaultdict
from typing import Any, Callable, Collection

GRADUATION_MIN = 5

_EMAIL = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_PHONE = re.compile(
    r"(?<!\w)(?:\+?1[-.\s]?)?(?:\(\d{3}\)|\d{3})[-.\s]\d{3}[-.\s]\d{4}\b"
)
_SSN = re.compile(r"\b\d{3}-\d{2}-\d{4}\b")
_VIN = re.compile(r"\b[A-HJ-NPR-Z0-9]{17}\b")
_POLICY = re.compile(r"\b(?:POL|CLM|FNOL|SUB)-?[A-Z0-9-]+\b")
_CLAIM_NUM = re.compile(r"\bclaim\s+#?\d+\b", re.IGNORECASE)
_TITLE_NAME = re.compile(r"\b(?:Mr|Ms|Mrs|Dr)\.?\s+[A-Z][a-z]+(?:\s+[A-Z][a-z]+)?\b")
_ROLE_NAME = re.compile(
    r"\b(?:claimant|insured)\s+[A-Z][a-z]+(?:\s+[A-Z][a-z]+)?\b",
    re.IGNORECASE,
)
_RAW_POLICY_OR_CLAIM_ID = re.compile(r"\b(?:POL|CLM|FNOL|SUB)-?[A-Z0-9-]*\d[A-Z0-9-]*\b")


def role_bucket(pack_id: str) -> str:
    pack = str(pack_id or "").strip().lower()
    if pack in {"claims", "fnol"}:
        return "adjuster"
    if pack == "underwriting":
        return "underwriter"
    return "specialist"


def scrub_text(text: str) -> str:
    """Replace PII with stable tokens so repeated rationales cluster."""
    out = text or ""
    out = _EMAIL.sub("[email]", out)
    out = _PHONE.sub("[phone]", out)
    out = _SSN.sub("[ssn]", out)
    out = _VIN.sub("[vin]", out)
    out = _POLICY.sub("[id]", out)
    out = _CLAIM_NUM.sub("claim [id]", out)
    out = _TITLE_NAME.sub("[name]", out)
    out = _ROLE_NAME.sub(lambda match: match.group(0).split()[0].lower() + " [name]", out)
    return re.sub(r"\s+", " ", out).strip()


def cluster_key(text: str) -> str:
    return scrub_text(text).casefold()


def has_pii_or_raw_ids(text: str, exempt_labels: Collection[str] = ()) -> bool:
    """True when review text still contains PII or a digit-bearing raw id."""
    norm = re.sub(r"\s+", " ", text or "").strip()
    if not norm:
        return False
    exempt = {re.sub(r"\s+", " ", str(item)).strip() for item in exempt_labels}
    if norm in exempt:
        return False
    return any(
        pattern.search(norm)
        for pattern in (
            _EMAIL,
            _PHONE,
            _SSN,
            _VIN,
            _CLAIM_NUM,
            _TITLE_NAME,
            _ROLE_NAME,
            _RAW_POLICY_OR_CLAIM_ID,
        )
    )


def precedent_id(pack_id: str, checkpoint_key: str, decision_value: str, reason_or_hash: str) -> str:
    raw = f"{pack_id}:{checkpoint_key}:{decision_value}:{reason_or_hash}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def _stamp(value: Any) -> str:
    if value is None:
        return ""
    if hasattr(value, "isoformat"):
        return str(value.isoformat()).replace("+00:00", "Z")
    return str(value).strip()


def _latest_by_entry(rows: list[dict[str, Any]], keys: set[str]) -> dict[tuple[str, str], dict[str, Any]]:
    latest: dict[tuple[str, str], dict[str, Any]] = {}
    for row in rows:
        key = str(row.get("checkpoint_key") or "").strip()
        entry = str(row.get("entry_id") or "").strip()
        if key not in keys or not entry:
            continue
        slot = (entry, key)
        current = latest.get(slot)
        if current is None or _stamp(row.get("created_at")) >= _stamp(current.get("created_at")):
            latest[slot] = row
    return latest


def pair_checkpoint_rows(
    rows: list[dict[str, Any]],
    *,
    parent_keys: set[str],
    parents: dict[str, str],
) -> list[dict[str, Any]]:
    """Pair latest parent decisions with later child override rows."""
    child_keys = set(parents)
    latest = _latest_by_entry(rows, parent_keys | child_keys)
    paired: list[dict[str, Any]] = []
    for (entry, key), parent in latest.items():
        if key not in parent_keys:
            continue
        child = None
        for child_key, parent_key in parents.items():
            if parent_key != key:
                continue
            candidate = latest.get((entry, child_key))
            if candidate and _stamp(candidate.get("created_at")) >= _stamp(parent.get("created_at")):
                child = candidate
                break
        child_code = str((child or {}).get("reason_code") or "").strip()
        parent_code = str(parent.get("reason_code") or "").strip()
        notes = str((child or {}).get("response_notes") or parent.get("response_notes") or "")
        paired.append(
            {
                "checkpoint_id": str((child or parent).get("checkpoint_id") or ""),
                "entry_id": entry,
                "checkpoint_key": key,
                "response_value": str(parent.get("response_value") or "").strip().upper(),
                "response_notes": notes,
                "reason_code": (child_code or parent_code).upper(),
                "created_at": _stamp((child or parent).get("created_at") or parent.get("created_at")),
                "parent_created_at": _stamp(parent.get("created_at")),
            }
        )
    return paired


def compile_trino_candidates(
    pack_id: str,
    rows: list[dict[str, Any]],
    *,
    min_citations: int = 3,
    labels: dict[str, dict[str, dict[str, str]]] | None = None,
    parents: dict[str, str] | None = None,
) -> list[dict[str, Any]]:
    """Group structured codes and scrubbed OTHER/blank notes into candidate rows."""
    parent_map = parents or {}
    parent_keys = set(labels or {}) or {
        str(row.get("checkpoint_key") or "").strip()
        for row in rows
        if str(row.get("checkpoint_key") or "").strip() not in parent_map
    }
    paired = pair_checkpoint_rows(rows, parent_keys=parent_keys, parents=parent_map)
    structured: dict[tuple[str, str, str], dict[str, Any]] = {}
    prose_rows: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for row in paired:
        key = row["checkpoint_key"]
        decision = row["response_value"]
        code = row["reason_code"]
        if code and code != "OTHER":
            slot = (key, decision, code)
            bucket = structured.setdefault(
                slot,
                {
                    "checkpoint_key": key,
                    "decision_value": decision,
                    "reason_code": code,
                    "entry_ids": [],
                    "checkpoint_ids": [],
                    "dates": [],
                },
            )
            if row["entry_id"] not in bucket["entry_ids"]:
                bucket["entry_ids"].append(row["entry_id"])
            if row["checkpoint_id"] and row["checkpoint_id"] not in bucket["checkpoint_ids"]:
                bucket["checkpoint_ids"].append(row["checkpoint_id"])
            if row["created_at"]:
                bucket["dates"].append(row["created_at"])
            continue
        if str(row.get("response_notes") or "").strip():
            prose_rows[(key, decision)].append(row)

    candidates: list[dict[str, Any]] = []
    role = role_bucket(pack_id)
    for (key, decision, code), bucket in structured.items():
        if len(bucket["entry_ids"]) < min_citations:
            continue
        dates = sorted(bucket["dates"])
        label = (((labels or {}).get(key) or {}).get(decision) or {}).get(code) or code
        candidates.append(
            {
                "precedent_id": precedent_id(pack_id, key, decision, code),
                "pack_id": pack_id,
                "checkpoint_key": key,
                "decision_value": decision,
                "reason_code": code,
                "summary_text": label,
                "source_type": "STRUCTURED_CODE",
                "citation_count": len(bucket["entry_ids"]),
                "source_checkpoint_ids": json.dumps(sorted(bucket["checkpoint_ids"])),
                "role_bucket": role,
                "date_start": dates[0] if dates else "",
                "date_end": dates[-1] if dates else "",
            }
        )

    for (key, decision), records in prose_rows.items():
        clusters: dict[str, dict[str, Any]] = {}
        for row in records:
            cluster = cluster_key(str(row.get("response_notes") or ""))
            if not cluster:
                continue
            bucket = clusters.setdefault(
                cluster,
                {
                    "summary_text": scrub_text(str(row.get("response_notes") or "")),
                    "entry_ids": [],
                    "checkpoint_ids": [],
                    "dates": [],
                    "has_other": False,
                },
            )
            if str(row.get("reason_code") or "").strip().upper() == "OTHER":
                bucket["has_other"] = True
            if row["entry_id"] not in bucket["entry_ids"]:
                bucket["entry_ids"].append(row["entry_id"])
            if row["checkpoint_id"] and row["checkpoint_id"] not in bucket["checkpoint_ids"]:
                bucket["checkpoint_ids"].append(row["checkpoint_id"])
            if row["created_at"]:
                bucket["dates"].append(row["created_at"])
        for cluster, bucket in clusters.items():
            if len(bucket["entry_ids"]) < min_citations:
                continue
            dates = sorted(bucket["dates"])
            pattern = hashlib.sha256(cluster.encode("utf-8")).hexdigest()[:16]
            candidates.append(
                {
                    "precedent_id": precedent_id(pack_id, key, decision, pattern),
                    "pack_id": pack_id,
                    "checkpoint_key": key,
                    "decision_value": decision,
                    "reason_code": "OTHER" if bucket["has_other"] else "",
                    "summary_text": bucket["summary_text"],
                    "source_type": "CURATED_PROSE",
                    "citation_count": len(bucket["entry_ids"]),
                    "source_checkpoint_ids": json.dumps(sorted(bucket["checkpoint_ids"])),
                    "role_bucket": role,
                    "date_start": dates[0] if dates else "",
                    "date_end": dates[-1] if dates else "",
                }
            )
    candidates.sort(
        key=lambda item: (
            item["checkpoint_key"],
            item["decision_value"],
            item["source_type"],
            item["reason_code"],
            item["precedent_id"],
        )
    )
    return candidates


def write_candidates(
    candidates: list[dict[str, Any]],
    existing: list[dict[str, Any]],
    *,
    schema: str,
    execute_dml: Callable[[str], str],
    sql_quote: Callable[[Any], str],
    qualify: Callable[[str], str],
) -> list[str]:
    """Insert CANDIDATE rows. Never overwrite APPROVED, REJECTED, or GRADUATED review fields."""
    by_id = {str(row.get("precedent_id") or ""): row for row in existing}
    written: list[str] = []
    table = f"{qualify(schema)}.checkpoint_precedent"
    for item in candidates:
        current = by_id.get(item["precedent_id"])
        if current is None:
            sql = (
                f"INSERT INTO {table} ("
                "precedent_id, pack_id, checkpoint_key, decision_value, reason_code, "
                "summary_text, source_type, citation_count, source_checkpoint_ids, "
                "role_bucket, date_start, date_end, status, reviewed_by, reviewed_at, updated_at"
                ") VALUES ("
                f"{sql_quote(item['precedent_id'])}, {sql_quote(item['pack_id'])}, "
                f"{sql_quote(item['checkpoint_key'])}, {sql_quote(item['decision_value'])}, "
                f"{sql_quote(item['reason_code'] or None)}, {sql_quote(item['summary_text'])}, "
                f"{sql_quote(item['source_type'])}, {int(item['citation_count'])}, "
                f"{sql_quote(item['source_checkpoint_ids'])}, {sql_quote(item['role_bucket'])}, "
                f"{sql_quote(item['date_start'] or None)}, {sql_quote(item['date_end'] or None)}, "
                "'CANDIDATE', NULL, NULL, CURRENT_TIMESTAMP)"
            )
        else:
            status = str(current.get("status") or "").strip().upper()
            if status in {"REJECTED", "GRADUATED"}:
                continue
            if status == "APPROVED":
                sql = (
                    f"UPDATE {table} SET "
                    f"citation_count = {int(item['citation_count'])}, "
                    f"source_checkpoint_ids = {sql_quote(item['source_checkpoint_ids'])}, "
                    f"date_end = {sql_quote(item['date_end'] or None)}, "
                    "updated_at = CURRENT_TIMESTAMP "
                    f"WHERE pack_id = {sql_quote(item['pack_id'])} "
                    f"AND precedent_id = {sql_quote(item['precedent_id'])}"
                )
            elif status == "CANDIDATE":
                sql = (
                    f"UPDATE {table} SET "
                    f"citation_count = {int(item['citation_count'])}, "
                    f"source_checkpoint_ids = {sql_quote(item['source_checkpoint_ids'])}, "
                    f"date_start = {sql_quote(item['date_start'] or None)}, "
                    f"date_end = {sql_quote(item['date_end'] or None)}, "
                    f"summary_text = {sql_quote(item['summary_text'])}, "
                    "updated_at = CURRENT_TIMESTAMP "
                    f"WHERE pack_id = {sql_quote(item['pack_id'])} "
                    f"AND precedent_id = {sql_quote(item['precedent_id'])}"
                )
            else:
                continue
        if ";" in sql:
            raise ValueError("SQL must be one statement")
        result = execute_dml(sql)
        if isinstance(result, str) and result.startswith("Error:"):
            raise RuntimeError(result)
        written.append(sql)
    return written
