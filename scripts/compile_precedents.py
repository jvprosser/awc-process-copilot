"""Compile scrubbed checkpoint rationales into reviewed precedent files.

Reads JSONL. Does not open Trino. Writes under packs/<pack_id>/precedents/.
"""

from __future__ import annotations

import argparse
import json
import re
from collections import defaultdict
from pathlib import Path
from typing import Any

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


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        item = json.loads(line)
        if not isinstance(item, dict):
            raise ValueError("JSONL row must be an object")
        rows.append(item)
    return rows


def compile_records(
    rows: list[dict[str, Any]],
    packs_dir: Path,
    *,
    min_citations: int = 3,
) -> list[Path]:
    """Write markdown and a .claims sidecar for each key that clears the bar."""
    groups: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        pack_id = str(row.get("pack_id") or "").strip()
        checkpoint_key = str(row.get("checkpoint_key") or "").strip()
        if not pack_id or not checkpoint_key:
            continue
        groups[(pack_id, checkpoint_key)].append(row)

    written: list[Path] = []
    for (pack_id, checkpoint_key), records in sorted(groups.items()):
        bullets = _bullets(records, min_citations=min_citations)
        if not bullets:
            continue
        dest = packs_dir / pack_id / "precedents"
        dest.mkdir(parents=True, exist_ok=True)
        (dest / ".claims").mkdir(parents=True, exist_ok=True)
        md_path = dest / f"{checkpoint_key}.md"
        claims_path = dest / ".claims" / f"{checkpoint_key}.json"
        md_path.write_text(_markdown(pack_id, checkpoint_key, bullets), encoding="utf-8")
        claims_path.write_text(
            json.dumps(_manifest(pack_id, checkpoint_key, bullets), indent=2) + "\n",
            encoding="utf-8",
        )
        written.extend([md_path, claims_path])
    return written


def _bullets(records: list[dict[str, Any]], *, min_citations: int) -> list[dict[str, Any]]:
    clusters: dict[tuple[str, str], dict[str, Any]] = {}
    for row in records:
        value = str(row.get("response_value") or "").strip()
        note = str(row.get("response_notes") or "")
        key = (value, cluster_key(note))
        bucket = clusters.get(key)
        if bucket is None:
            bucket = {
                "response_value": value,
                "guideline": scrub_text(note),
                "checkpoint_ids": [],
                "dates": [],
                "roles": [],
            }
            clusters[key] = bucket
        cid = str(row.get("checkpoint_id") or "").strip()
        if cid and cid not in bucket["checkpoint_ids"]:
            bucket["checkpoint_ids"].append(cid)
        created = str(row.get("created_at") or "").strip()
        if created:
            bucket["dates"].append(created)
        bucket["roles"].append(role_bucket(str(row.get("pack_id") or "")))
    kept = [item for item in clusters.values() if len(item["checkpoint_ids"]) >= min_citations]
    kept.sort(key=lambda item: (-len(item["checkpoint_ids"]), item["response_value"], item["guideline"]))
    seen: dict[str, int] = defaultdict(int)
    bullets = []
    for item in kept:
        value = item["response_value"].lower() or "note"
        seen[value] += 1
        dates = sorted(item["dates"])
        bullets.append(
            {
                "id": f"{value}-{seen[value]}",
                "response_value": item["response_value"],
                "guideline": item["guideline"],
                "checkpoint_ids": sorted(item["checkpoint_ids"]),
                "citation_count": len(item["checkpoint_ids"]),
                "date_start": dates[0] if dates else "",
                "date_end": dates[-1] if dates else "",
                "roles": sorted(set(item["roles"])),
                "graduation": len(item["checkpoint_ids"]) >= GRADUATION_MIN,
            }
        )
    return bullets


def _markdown(pack_id: str, checkpoint_key: str, bullets: list[dict[str, Any]]) -> str:
    lines = [
        f"# Team Precedent: {checkpoint_key}",
        "",
        f"Pack `{pack_id}`. Advisory only. This does not change CEL routing.",
        "",
        "## Team Precedent",
        "",
    ]
    for item in bullets:
        roles = ", ".join(item["roles"])
        lines.append(
            f"- **{item['id']}** `{item['response_value']}` "
            f"({item['citation_count']} citations, {roles}, "
            f"{item['date_start']} to {item['date_end']}): {item['guideline']}"
        )
    lines.extend(["", "## Rule Graduation Candidates", ""])
    graduates = [item for item in bullets if item["graduation"]]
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


def _manifest(pack_id: str, checkpoint_key: str, bullets: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "pack_id": pack_id,
        "checkpoint_key": checkpoint_key,
        "bullets": [
            {
                "id": item["id"],
                "response_value": item["response_value"],
                "checkpoint_ids": item["checkpoint_ids"],
                "citation_count": item["citation_count"],
                "date_start": item["date_start"],
                "date_end": item["date_end"],
                "roles": item["roles"],
            }
            for item in bullets
        ],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Compile checkpoint precedent files.")
    parser.add_argument("--input-file", required=True)
    parser.add_argument("--min-citations", type=int, default=3)
    parser.add_argument("--packs-dir", default="packs")
    args = parser.parse_args()
    rows = load_jsonl(Path(args.input_file))
    written = compile_records(rows, Path(args.packs_dir), min_citations=args.min_citations)
    for path in written:
        print(path)


if __name__ == "__main__":
    main()
