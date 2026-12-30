"""Compile scrubbed checkpoint rationales into reviewed precedent files.

`--input-file` reads JSONL and writes under packs/<pack_id>/precedents/.
`--from-trino` reads live checkpoint rows and can write CANDIDATE rows.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any, Callable

_CORE_SRC = Path(__file__).resolve().parents[1] / "packages" / "entry-ops-core" / "src"
if str(_CORE_SRC) not in sys.path:
    sys.path.insert(0, str(_CORE_SRC))

from entry_ops_core.precedent_compile import (  # noqa: E402
    GRADUATION_MIN,
    cluster_key,
    compile_trino_candidates,
    pair_checkpoint_rows,
    precedent_id,
    role_bucket,
    scrub_text,
    write_candidates,
    _latest_by_entry,
    _stamp,
)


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


def _bootstrap_trino() -> None:
    root = Path(__file__).resolve().parents[1]
    path = root / "mcp_tools" / "entry-ops-mcp" / "src"
    text = str(path)
    if text not in sys.path:
        sys.path.insert(0, text)


def compile_from_trino(
    pack_id: str,
    *,
    min_citations: int = 3,
    write: bool = False,
    dry_run: bool = False,
    query_rows: Callable[[str], list[dict[str, Any]]] | None = None,
    execute_dml: Callable[[str], str] | None = None,
) -> list[dict[str, Any]]:
    _bootstrap_trino()
    from entry_ops_core.checkpoints import get_allowed_reason_codes, get_checkpoint_override_parents
    from entry_ops_core.entry import resolve_pack
    from entry_ops_core.named_catalog import load_catalog
    from entry_ops_mcp.sql_utils import get_agent_ops_schema, qualify, sql_quote

    pack = str(pack_id or "").strip()
    if not pack:
        raise ValueError("pack_id is required")
    catalog = load_catalog(resolve_pack(pack) / "catalog" / "catalog.yaml")
    if str(catalog.get("package") or "") == "fixtures":
        raise ValueError(f"pack {pack} is a fixture pack")
    schema = get_agent_ops_schema()
    labels = get_allowed_reason_codes(pack)
    parents = get_checkpoint_override_parents(pack)
    keys = sorted(set(labels) | set(parents) | set(parents.values()))
    if not keys:
        return []
    quoted = ", ".join(sql_quote(item) for item in keys)
    lookup = query_rows
    if lookup is None:
        from entry_ops_mcp.trino_db import query_rows as lookup
    rows = lookup(
        "SELECT checkpoint_id, entry_id, checkpoint_key, response_value, "
        "response_notes, reason_code, created_at "
        f"FROM {qualify(schema)}.entry_checkpoint_response "
        f"WHERE pack_id = {sql_quote(pack)} "
        f"AND checkpoint_key IN ({quoted})"
    )
    candidates = compile_trino_candidates(
        pack,
        rows,
        min_citations=min_citations,
        labels=labels,
        parents=parents,
    )
    if not write or dry_run:
        return candidates
    existing: list[dict[str, Any]] = []
    for key in sorted({item["checkpoint_key"] for item in candidates} or set(labels)):
        try:
            existing.extend(
                lookup(
                    "SELECT precedent_id, status, summary_text, reviewed_by, reviewed_at "
                    f"FROM {qualify(schema)}.checkpoint_precedent "
                    f"WHERE pack_id = {sql_quote(pack)} "
                    f"AND checkpoint_key = {sql_quote(key)}"
                )
            )
        except Exception as exc:
            text = str(exc).upper()
            if "TABLE_NOT_FOUND" in text or "DOES NOT EXIST" in text:
                existing = []
                break
            raise
    dml = execute_dml
    if dml is None:
        from entry_ops_mcp.trino_db import execute_dml as dml
    write_candidates(
        candidates,
        existing,
        schema=schema,
        execute_dml=dml,
        sql_quote=sql_quote,
        qualify=qualify,
    )
    return candidates


def main() -> None:
    parser = argparse.ArgumentParser(description="Compile checkpoint precedent files.")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--input-file")
    source.add_argument("--from-trino", action="store_true")
    parser.add_argument("--pack-id")
    parser.add_argument("--write-candidates", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--min-citations", type=int, default=3)
    parser.add_argument("--packs-dir", default="packs")
    args = parser.parse_args()
    if args.input_file:
        rows = load_jsonl(Path(args.input_file))
        written = compile_records(rows, Path(args.packs_dir), min_citations=args.min_citations)
        for path in written:
            print(path)
        return
    if not str(args.pack_id or "").strip():
        raise SystemExit("--pack-id is required with --from-trino")
    candidates = compile_from_trino(
        args.pack_id,
        min_citations=args.min_citations,
        write=args.write_candidates,
        dry_run=args.dry_run,
    )
    print(json.dumps(candidates, indent=2))


if __name__ == "__main__":
    main()
