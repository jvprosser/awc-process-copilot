"""Compare baseline and draft routes. Tool output has no spine or signal rows."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from entry_ops_core.graph.case_json import build_pack_case
from entry_ops_core.graph.route_claim import route_claim
from entry_ops_core.graph.validate_graph import validate_claim_graph
from entry_ops_core.ontology_sync import load_cel_field_specs
from entry_ops_core.pack import load_pack

_ROUTE_KEYS = (
    "next_step",
    "coworker",
    "write",
    "lane",
    "active_lanes",
    "disposition",
    "checkpoint_key",
    "reason_probe_ids",
)


def simulate_pack_diff(
    baseline: Path,
    draft: Path,
    *,
    entry_ids: list[str] | None = None,
    inline_cases: list[dict[str, Any]] | None = None,
    source: str = "fixtures",
) -> dict[str, Any]:
    if _tier2_handlers(baseline, draft) and source == "trino":
        return {"ok": False, "error": "tier-2 handler drafts cannot run against live Trino"}
    cases = _cases(baseline, draft, entry_ids or [], inline_cases or [], source)[:50]
    diffs = []
    for entry_id, spine, signals in cases:
        baseline_route = _route(baseline, entry_id, spine, signals)
        draft_route = _route(draft, entry_id, spine, signals)
        changed = baseline_route != draft_route
        diffs.append(
            {
                "entry_id": entry_id,
                "changed": changed,
                "baseline_route": baseline_route,
                "draft_route": draft_route,
            }
        )
    changed_count = sum(1 for item in diffs if item["changed"])
    matrix: dict[str, int] = {}
    for item in diffs:
        if not item["changed"]:
            continue
        key = f"{item['baseline_route'].get('next_step')} -> {item['draft_route'].get('next_step')}"
        matrix[key] = matrix.get(key, 0) + 1
    return {
        "total_cases": len(diffs),
        "unchanged_count": len(diffs) - changed_count,
        "changed_count": changed_count,
        "transition_matrix": matrix,
        "case_diffs": diffs,
    }


def _route(root: Path, entry_id: str, spine: Any, signals: Any) -> dict[str, Any]:
    pack = load_pack(root)
    field_specs = load_cel_field_specs(root, pack)
    try:
        case = build_pack_case(
            entry_id,
            pack=pack,
            spine=spine,
            signals=signals,
            field_specs=field_specs,
        )
        report = validate_claim_graph(case, entry_id, pack=pack)
        decision = route_claim(
            case,
            entry_id,
            playbook_path=pack.playbook_path,
            field_specs=field_specs,
        )
    except Exception as exc:
        return {"next_step": None, "validation_errors": [str(exc)]}
    route = {key: decision.get(key) for key in _ROUTE_KEYS}
    if not report.get("passed"):
        route["validation_errors"] = report.get("checks")
    else:
        route["validation_errors"] = []
    return route


def _cases(
    baseline: Path,
    draft: Path,
    entry_ids: list[str],
    inline_cases: list[dict[str, Any]],
    source: str,
) -> list[tuple[str, Any, Any]]:
    if source == "inline_cases":
        return [
            (str(item.get("entry_id") or index), item.get("spine") or {}, item.get("signals") or {})
            for index, item in enumerate(inline_cases, start=1)
        ]
    pack = load_pack(baseline if (baseline / "pack.yaml").is_file() else draft)
    spine_label = str((pack.intake or {}).get("spine_label") or "")
    signals_label = str((pack.intake or {}).get("signals_label") or "")
    spine_dir = baseline / "fixtures" / spine_label
    signal_dir = baseline / "fixtures" / signals_label
    names = entry_ids or [path.stem for path in sorted(spine_dir.glob("*.json"))]
    found = []
    for entry_id in names:
        spine_path = spine_dir / f"{entry_id}.json"
        signal_path = signal_dir / f"{entry_id}.json"
        if not spine_path.is_file() or not signal_path.is_file():
            continue
        found.append(
            (
                entry_id,
                json.loads(spine_path.read_text(encoding="utf-8")),
                json.loads(signal_path.read_text(encoding="utf-8")),
            )
        )
    return found


def _tier2_handlers(baseline: Path, draft: Path) -> bool:
    for path in draft.rglob("handlers/*.py"):
        rel = path.relative_to(draft)
        other = baseline / rel
        if not other.is_file() or other.read_bytes() != path.read_bytes():
            return True
    return False
