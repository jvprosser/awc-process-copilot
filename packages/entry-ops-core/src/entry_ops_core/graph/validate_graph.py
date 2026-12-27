"""Case JSON validation (required fields)."""

from __future__ import annotations

from typing import Any

from entry_ops_core.graph.cel_rules import eval_cel
from entry_ops_core.pack import Pack
from entry_ops_core.paths import current_pack

_DEFAULT_INVARIANTS = [
    {"id": "case_exists", "cel": "case_exists == true", "message": "Case record does not exist."}
]


def validate_claim_graph(
    case: dict[str, Any],
    claim_id: int | str,
    *,
    pack: Pack | None = None,
) -> dict[str, Any]:
    """Return a simple validation report for spine integrity."""
    if not isinstance(case, dict):
        raise TypeError("validate_claim_graph expects a case JSON dict")
    active_pack = pack if pack is not None else current_pack()
    graph = active_pack.graph if active_pack is not None else {}
    invariants = graph.get("invariants") if isinstance(graph, dict) else None
    if not invariants:
        invariants = _DEFAULT_INVARIANTS
    checks = []
    for inv in invariants:
        if not isinstance(inv, dict):
            continue
        checks.append(
            {
                "check": str(inv.get("id") or ""),
                "passed": bool(eval_cel(str(inv.get("cel") or ""), case, field_specs=None)),
            }
        )
    report: dict[str, Any] = {
        "claim_id": str(claim_id),
        "passed": all(item["passed"] for item in checks),
        "checks": checks,
    }
    aliases = graph.get("id_aliases") if isinstance(graph, dict) else None
    for alias in aliases or []:
        report[str(alias)] = str(claim_id)
    return report
