"""First-match playbook probes (CEL, with YAML match/SELECT fallback) + actions.

``routing_mode: parallel_lanes`` is opt-in. Omitted mode stays first-match and
does not add a ``routing_mode`` key.
"""

from __future__ import annotations

import copy
import re
from pathlib import Path
from typing import Any, Mapping

import yaml

from entry_ops_core.checkpoints import get_allowed_checkpoints, seed_checkpoints
from entry_ops_core.graph.cel_rules import eval_cel
from entry_ops_core.graph.yaml_rules import eval_match, get_path
from entry_ops_core.paths import default_playbook_path

_LATER_NOTE = "Later playbook checks were not run."
SAFE_VOICE_FIELDS = frozenset({"policy_number", "fnol_number", "vehicle_label", "loss_date"})
MAGPIE_PCM_SAMPLE_RATES = frozenset({8000, 16000, 22050, 44100, 48000})
_VOICE_TOKEN = re.compile(r"\{\{([^}]*)\}\}")
_VOICE_BRACKET = re.compile(r"\[(?:pace|emotion)=[^\]]*\]")
_DEFAULT_TITLE = "No earlier check assigned work"
_MODES = {"first_match", "parallel_lanes"}
_LANE_KEYS = (
    "next_step",
    "agent_role",
    "coworker",
    "write",
    "task_type_code",
    "allowed_tools",
    "terminal",
    "routing_summary",
    "matched_cel",
    "checkpoint_key",
    "checkpoint_prompt",
    "allowed_values",
    "checkpoint_context",
)


def route_claim(
    case: dict[str, Any],
    claim_id: int | str,
    *,
    playbook_path: str | Path | None = None,
    field_specs: Mapping[str, Mapping[str, Any]] | None = None,
) -> dict[str, Any]:
    """Run playbook probes in priority order; return next step / agent / tools."""
    if not isinstance(case, dict):
        raise TypeError("route_claim expects a case JSON dict")
    playbook = _load_playbook(playbook_path)
    seed_checkpoints(case, playbook)
    mode = _routing_mode(playbook)
    if mode == "parallel_lanes":
        _validate_parallel_playbook(playbook)
        return _route_parallel(case, claim_id, playbook, field_specs)
    if playbook.get("exception_probes"):
        return _route_with_exceptions(case, claim_id, playbook, field_specs)
    priorities = list(playbook.get("priorities") or [])
    probes = playbook.get("probes") or {}
    matched: list[dict[str, Any]] = []
    for idx, probe_id in enumerate(priorities):
        probe_cfg = probes[probe_id]
        form = str(probe_cfg.get("form") or "ASK").upper()
        if str(probe_cfg.get("cel") or "").strip():
            form = "ASK"
        result = _exec_probe(case, probe_cfg, form, field_specs)
        action = _match_action(playbook, probe_id, form, result)
        assigned = action is not None
        matched.append(_trace_entry(probe_id, probe_cfg, form, result, assigned))
        if action is not None:
            return _decision(
                claim_id,
                action,
                matched,
                remaining=priorities[idx + 1 :],
                terminal=bool(action.get("terminal")),
                playbook_version=_playbook_version(playbook),
                case=case,
                playbook=playbook,
            )

    default = playbook.get("default_action", {})
    return _decision(
        claim_id,
        default,
        matched,
        remaining=[],
        terminal=bool(default.get("terminal", True)),
        playbook_version=_playbook_version(playbook),
        reason_text=_default_disposition_reason(case),
        case=case,
        playbook=playbook,
    )


def _route_with_exceptions(
    case: dict[str, Any],
    claim_id: int | str,
    playbook: dict[str, Any],
    field_specs: Mapping[str, Mapping[str, Any]] | None = None,
) -> dict[str, Any]:
    """Score every exception probe, then first-match the disposition."""
    priorities = list(playbook.get("priorities") or [])
    probes = playbook.get("probes") or {}
    exception_ids = set(playbook.get("exception_probes") or [])
    trace: list[dict[str, Any]] = []
    found: list[dict[str, Any]] = []
    version = _playbook_version(playbook)

    for idx, probe_id in enumerate(priorities):
        probe_cfg = probes[probe_id]
        form = str(probe_cfg.get("form") or "ASK").upper()
        if str(probe_cfg.get("cel") or "").strip():
            form = "ASK"
        result = _exec_probe(case, probe_cfg, form, field_specs)
        action = _match_action(playbook, probe_id, form, result)
        entry = _trace_entry(probe_id, probe_cfg, form, result, action is not None)
        trace.append(entry)
        if probe_id in exception_ids:
            if action is not None:
                found.append(_exception_item(case, probe_id, probe_cfg, action, entry))
            continue
        if action is None:
            continue
        if found:
            return _exception_decision(
                claim_id,
                playbook,
                trace,
                found,
                action,
                remaining=priorities[idx + 1 :],
                playbook_version=version,
            )
        return _decision(
            claim_id,
            action,
            trace,
            remaining=priorities[idx + 1 :],
            terminal=bool(action.get("terminal")),
            playbook_version=version,
            case=case,
            playbook=playbook,
        )

    default = playbook.get("default_action", {})
    if found:
        return _exception_decision(
            claim_id,
            playbook,
            trace,
            found,
            default,
            remaining=[],
            playbook_version=version,
            case=case,
        )
    return _decision(
        claim_id,
        default,
        trace,
        remaining=[],
        terminal=bool(default.get("terminal", True)),
        playbook_version=version,
        reason_text=_default_disposition_reason(case),
        case=case,
        playbook=playbook,
    )


def _routing_mode(playbook: dict[str, Any]) -> str:
    raw = playbook.get("routing_mode")
    if raw is None or str(raw).strip() == "":
        return "first_match"
    mode = str(raw).strip()
    if mode not in _MODES:
        raise ValueError(
            f"routing_mode must be first_match or parallel_lanes, got {mode!r}"
        )
    return mode


def _validate_parallel_playbook(playbook: dict[str, Any]) -> None:
    """Fail closed before any lane is evaluated."""
    probes = playbook.get("probes") or {}
    if not isinstance(probes, dict):
        raise ValueError("probes must be a mapping")
    lanes = playbook.get("lanes")
    if not isinstance(lanes, dict) or not lanes:
        raise ValueError("routing_mode parallel_lanes requires lanes")
    if "blocking_priorities" in playbook and not isinstance(
        playbook.get("blocking_priorities"), list
    ):
        raise ValueError("blocking_priorities must be a list")
    if "exception_probes" in playbook and not isinstance(
        playbook.get("exception_probes"), list
    ):
        raise ValueError("exception_probes must be a list")
    if "terminal_probes" in playbook and not isinstance(
        playbook.get("terminal_probes"), list
    ):
        raise ValueError("terminal_probes must be a list")
    owners: dict[str, str] = {}

    def claim(probe_id: str, owner: str) -> None:
        if probe_id not in probes:
            raise ValueError(f"probe {probe_id} is not in probes")
        if probe_id in owners:
            raise ValueError(
                f"probe {probe_id} is in more than one of terminal_probes, "
                "exception_probes, blocking_priorities, or lanes"
            )
        owners[probe_id] = owner

    for probe_id in playbook.get("terminal_probes") or []:
        claim(str(probe_id), "terminal_probes")
    for probe_id in playbook.get("exception_probes") or []:
        claim(str(probe_id), "exception_probes")
    for probe_id in playbook.get("blocking_priorities") or []:
        claim(str(probe_id), "blocking_priorities")
    for lane_name, probe_ids in lanes.items():
        if not isinstance(probe_ids, list) or not probe_ids:
            raise ValueError(f"lane {lane_name} requires a probe list")
        for probe_id in probe_ids:
            claim(str(probe_id), f"lanes.{lane_name}")
    for probe_id in playbook.get("priorities") or []:
        if str(probe_id) not in owners:
            raise ValueError(
                f"probe {probe_id} is in priorities but missing from the "
                "parallel_lanes partition"
            )
    get_allowed_checkpoints(playbook)


def _route_parallel(
    case: dict[str, Any],
    claim_id: int | str,
    playbook: dict[str, Any],
    field_specs: Mapping[str, Mapping[str, Any]] | None = None,
) -> dict[str, Any]:
    """Terminal stops, then exceptions, then blocking stops, then one first-match per lane."""
    terminal_ids = [str(probe_id) for probe_id in (playbook.get("terminal_probes") or [])]
    exception_ids = [str(probe_id) for probe_id in (playbook.get("exception_probes") or [])]
    blocking = [str(probe_id) for probe_id in (playbook.get("blocking_priorities") or [])]
    lanes = playbook.get("lanes") or {}
    lane_ids = [probe_id for ids in lanes.values() for probe_id in (str(item) for item in ids)]
    early_blocking, late_blocking = _split_blocking(playbook, blocking, lane_ids)
    disposition_ids = early_blocking + lane_ids + late_blocking
    version = _playbook_version(playbook)

    trace: list[dict[str, Any]] = []
    if terminal_ids:
        blocked = _first_blocking(
            case,
            claim_id,
            playbook,
            terminal_ids,
            trace,
            remaining=[],
            version=version,
            field_specs=field_specs,
        )
        if blocked is not None:
            return blocked
        trace = []

    found: list[dict[str, Any]] = []
    for probe_id in exception_ids:
        action, entry, probe_cfg = _eval_probe(case, playbook, probe_id, field_specs)
        trace.append(entry)
        if action is not None:
            found.append(_exception_item(case, probe_id, probe_cfg, action, entry))

    if found:
        for idx, probe_id in enumerate(disposition_ids):
            action, entry, _probe_cfg = _eval_probe(case, playbook, probe_id, field_specs)
            trace.append(entry)
            if action is None:
                continue
            decision = _exception_decision(
                claim_id,
                playbook,
                trace,
                found,
                action,
                remaining=disposition_ids[idx + 1 :],
                playbook_version=version,
                case=case,
            )
            return _as_blocking(decision)
        decision = _exception_decision(
            claim_id,
            playbook,
            trace,
            found,
            playbook.get("default_action") or {},
            remaining=[],
            playbook_version=version,
            case=case,
        )
        return _as_blocking(decision)

    trace = []
    blocked = _first_blocking(
        case,
        claim_id,
        playbook,
        early_blocking,
        trace,
        remaining=lane_ids + late_blocking,
        version=version,
        field_specs=field_specs,
    )
    if blocked is not None:
        return blocked

    matched: list[tuple[str, str, dict[str, Any]]] = []
    fallback_trace = list(trace)
    for lane_name, probe_ids in lanes.items():
        ids = [str(probe_id) for probe_id in probe_ids]
        lane_trace: list[dict[str, Any]] = []
        for idx, probe_id in enumerate(ids):
            action, entry, _probe_cfg = _eval_probe(case, playbook, probe_id, field_specs)
            lane_trace.append(entry)
            fallback_trace.append(entry)
            if action is None:
                continue
            decision = _decision(
                claim_id,
                action,
                lane_trace,
                remaining=ids[idx + 1 :],
                terminal=bool(action.get("terminal")),
                playbook_version=version,
                case=case,
                playbook=playbook,
            )
            matched.append((str(lane_name), probe_id, decision))
            break
    if not matched:
        blocked = _first_blocking(
            case,
            claim_id,
            playbook,
            late_blocking,
            fallback_trace,
            remaining=[],
            version=version,
            field_specs=field_specs,
        )
        if blocked is not None:
            return blocked
        default = playbook.get("default_action") or {}
        decision = _decision(
            claim_id,
            default,
            fallback_trace,
            remaining=[],
            terminal=bool(default.get("terminal", True)),
            playbook_version=version,
            reason_text=_default_disposition_reason(case),
            case=case,
            playbook=playbook,
        )
        return _as_parallel(decision, None, [])

    active = [_lane_route(lane_name, probe_id, decision) for lane_name, probe_id, decision in matched]
    return _as_parallel(matched[0][2], None, active)


def _split_blocking(
    playbook: dict[str, Any],
    blocking: list[str],
    lane_ids: list[str],
) -> tuple[list[str], list[str]]:
    """Keep a blocking probe that priorities places after the lanes behind them.

    Straight-through bind is blocking, and it still loses to a survey, CAT
    model, or senior referral that priorities lists first.
    """
    priorities = [str(probe_id) for probe_id in (playbook.get("priorities") or [])]
    lane_set = set(lane_ids)
    first_lane = next((idx for idx, probe_id in enumerate(priorities) if probe_id in lane_set), None)
    if first_lane is None:
        return blocking, []
    before = set(priorities[:first_lane])
    return (
        [probe_id for probe_id in blocking if probe_id in before],
        [probe_id for probe_id in blocking if probe_id not in before],
    )


def _first_blocking(
    case: dict[str, Any],
    claim_id: int | str,
    playbook: dict[str, Any],
    probe_ids: list[str],
    trace: list[dict[str, Any]],
    *,
    remaining: list[str],
    version: str | None,
    field_specs: Mapping[str, Mapping[str, Any]] | None = None,
) -> dict[str, Any] | None:
    for idx, probe_id in enumerate(probe_ids):
        action, entry, _probe_cfg = _eval_probe(case, playbook, probe_id, field_specs)
        trace.append(entry)
        if action is None:
            continue
        decision = _decision(
            claim_id,
            action,
            trace,
            remaining=probe_ids[idx + 1 :] + remaining,
            terminal=bool(action.get("terminal")),
            playbook_version=version,
            case=case,
            playbook=playbook,
        )
        return _as_blocking(decision)
    return None


def _eval_probe(
    case: dict[str, Any],
    playbook: dict[str, Any],
    probe_id: str,
    field_specs: Mapping[str, Mapping[str, Any]] | None = None,
) -> tuple[dict[str, Any] | None, dict[str, Any], dict[str, Any]]:
    probe_cfg = (playbook.get("probes") or {})[probe_id]
    form = str(probe_cfg.get("form") or "ASK").upper()
    if str(probe_cfg.get("cel") or "").strip():
        form = "ASK"
    result = _exec_probe(case, probe_cfg, form, field_specs)
    action = _match_action(playbook, probe_id, form, result)
    entry = _trace_entry(probe_id, probe_cfg, form, result, action is not None)
    return action, entry, probe_cfg


def _as_blocking(decision: dict[str, Any]) -> dict[str, Any]:
    return _as_parallel(decision, copy.deepcopy(decision), [])


def _as_parallel(
    decision: dict[str, Any],
    blocking_route: dict[str, Any] | None,
    active_lanes: list[dict[str, Any]],
) -> dict[str, Any]:
    decision["routing_mode"] = "parallel_lanes"
    decision["blocking_route"] = blocking_route
    decision["active_lanes"] = active_lanes
    return decision


def _lane_route(lane_name: str, probe_id: str, decision: dict[str, Any]) -> dict[str, Any]:
    route = {"lane": lane_name, "probe_id": probe_id}
    for key in _LANE_KEYS:
        route[key] = decision.get(key)
    return route


def _exception_item(
    case: dict[str, Any],
    probe_id: str,
    probe_cfg: dict[str, Any],
    action: dict[str, Any],
    entry: dict[str, Any],
) -> dict[str, Any]:
    item = {
        "probe_id": probe_id,
        "next_step": action.get("step"),
        "detail": entry["detail"],
    }
    if entry.get("cel"):
        item["cel"] = entry["cel"]
    fields = {}
    for key in probe_cfg.get("detail_fields") or []:
        if key in case:
            fields[str(key)] = case[key]
    if fields:
        item["fields"] = fields
    return item


def _exception_decision(
    claim_id: int | str,
    playbook: dict[str, Any],
    probe_trace: list[dict[str, Any]],
    found: list[dict[str, Any]],
    disposition_action: dict[str, Any],
    *,
    remaining: list[str],
    playbook_version: str | None,
    case: dict[str, Any] | None = None,
) -> dict[str, Any]:
    review = playbook.get("exception_review") or {}
    decision = _decision(
        claim_id,
        review,
        probe_trace,
        remaining=remaining,
        terminal=bool(review.get("terminal", True)),
        playbook_version=playbook_version,
        case=case,
        playbook=playbook,
    )
    decision["exceptions"] = found
    disposition = {
        "next_step": disposition_action.get("step"),
        "agent_role": disposition_action.get("agent"),
        "coworker": _optional_str(disposition_action, "coworker", "coworker_role"),
        "lane": disposition_action.get("lane"),
        "write": _optional_str(disposition_action, "write", "write_label"),
    }
    reason_code = _optional_str(disposition_action, "reason_code")
    if reason_code:
        disposition["reason_code"] = reason_code
    decision["disposition"] = disposition
    decision.pop("reason_code", None)
    decision.pop("matched_cel", None)
    details = "; ".join(str(item["detail"]) for item in found)
    step = review.get("step")
    decision["routing_reason"] = f"{details} → {step}."
    note = f"Disposition if these exceptions are cleared: {disposition['next_step']}."
    default_step = (playbook.get("default_action") or {}).get("step")
    if case is not None and disposition["next_step"] == default_step:
        note = f"{note} {_default_disposition_reason(case)}"
    decision["disposition_note"] = note
    decision["routing_summary"] = format_routing_summary(decision)
    return decision


def _default_disposition_reason(case: dict[str, Any]) -> str:
    """Why straight-through bind missed, for underwriting cases only."""
    if not any(
        key in case
        for key in ("total_insured_value", "flood_zone", "financial_score", "claims_count_36m")
    ):
        return ""
    rule = (
        "Straight-through bind needs total insured value at or under 5000000, "
        "zero claims in 36 months, a financial score of at least 680, and a "
        "flood zone other than A or V."
    )
    gaps: list[str] = []
    tiv = _as_float(case.get("total_insured_value"))
    if tiv is not None and tiv > 5_000_000:
        gaps.append(f"total insured value {_num(tiv)}")
    claims = _as_float(case.get("claims_count_36m"))
    if claims is None:
        gaps.append("claims in 36 months missing")
    elif claims != 0:
        label = "claim" if claims == 1 else "claims"
        gaps.append(f"{_num(claims)} {label} in 36 months")
    score = case.get("financial_score")
    score_n = None if score in (None, "") else _as_float(score)
    if score_n is None:
        gaps.append("no financial score")
    elif score_n < 680:
        gaps.append(f"financial score {_num(score_n)}")
    zone = str(case.get("flood_zone") or "").strip()
    if zone in {"A", "V"}:
        gaps.append(f"flood zone {zone}")
    if not gaps:
        return "No decline, referral, or straight-through bind check matched."
    return f"{rule} This file has {'; '.join(gaps)}."


def _as_float(value: Any) -> float | None:
    if value in (None, ""):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _num(value: float) -> str:
    if value.is_integer():
        return str(int(value))
    return str(value)


def _playbook_version(playbook: dict[str, Any]) -> str | None:
    version = playbook.get("version")
    if version is None:
        return None
    text = str(version).strip()
    return text or None


def _load_playbook(playbook_path: str | Path | None) -> dict[str, Any]:
    path = Path(playbook_path) if playbook_path else default_playbook_path()
    with path.open(encoding="utf-8") as f:
        return yaml.safe_load(f)


def _exec_probe(
    case: dict[str, Any],
    probe_cfg: dict[str, Any],
    form: str,
    field_specs: Mapping[str, Mapping[str, Any]] | None = None,
) -> Any:
    cel = probe_cfg.get("cel")
    if cel is not None and str(cel).strip():
        return eval_cel(str(cel), case, field_specs=field_specs)
    if form == "ASK":
        return eval_match(probe_cfg.get("match") or {}, case)
    if form == "SELECT":
        path = probe_cfg.get("path") or "claim_status_code"
        value = get_path(case, str(path))
        return [] if value is None else [{"value": value}]
    raise ValueError(f"Unsupported probe form: {form}")


def _match_action(
    playbook: dict[str, Any], probe_id: str, form: str, result: Any
) -> dict[str, Any] | None:
    for action in playbook.get("actions", {}).get(probe_id, []):
        when = action.get("when") or action.get("on")
        if when == "ASK_TRUE" and form == "ASK" and result is True:
            return action
        if when == "ASK_FALSE" and form == "ASK" and result is False:
            return action
        if when == "SELECT_EQUALS" and form == "SELECT":
            expected = action.get("match_value")
            for row in result or []:
                if expected in row.values():
                    return action
        if when == "ALWAYS":
            return action
    return None


def _select_value(result: Any) -> str:
    if isinstance(result, list) and result and isinstance(result[0], dict):
        value = result[0].get("value")
        if value is not None:
            return str(value)
    return ""


def _detail(
    probe_id: str,
    probe_cfg: dict[str, Any],
    form: str,
    result: Any,
    *,
    assigned: bool,
) -> str:
    title = str(probe_cfg.get("title") or probe_id)
    if form == "ASK":
        key = "when_true" if result is True else "when_false"
        return str(probe_cfg.get(key) or title)
    if form == "SELECT":
        value = _select_value(result)
        key = "when_equals" if assigned else "otherwise"
        text = str(probe_cfg.get(key) or title)
        return text.replace("{value}", value)
    return title


def _trace_entry(
    probe_id: str,
    probe_cfg: dict[str, Any],
    form: str,
    result: Any,
    assigned: bool,
) -> dict[str, Any]:
    title = str(probe_cfg.get("title") or probe_id)
    entry = {
        "probe_id": probe_id,
        "form": form,
        "result": result,
        "title": title,
        "status": "assigned" if assigned else "did_not_apply",
        "detail": _detail(probe_id, probe_cfg, form, result, assigned=assigned),
    }
    cel = str(probe_cfg.get("cel") or "").strip()
    if cel:
        entry["cel"] = cel
    return entry


def _checkpoint_context(action: dict[str, Any], case: dict[str, Any] | None) -> dict[str, Any] | None:
    fields = action.get("checkpoint_context_fields")
    if not fields:
        return None
    source = case or {}
    return {str(name): source.get(str(name)) for name in fields}


def _optional_str(action: dict[str, Any], *keys: str) -> str | None:
    for key in keys:
        value = action.get(key)
        if value is not None and str(value).strip():
            return str(value).strip()
    return None


def _decision(
    claim_id: int | str,
    action: dict[str, Any],
    probe_trace: list[dict[str, Any]],
    *,
    remaining: list[str],
    terminal: bool,
    playbook_version: str | None = None,
    reason_text: str | None = None,
    case: dict[str, Any] | None = None,
    playbook: dict[str, Any] | None = None,
) -> dict[str, Any]:
    step = action.get("step")
    assigned = next((p for p in probe_trace if p.get("status") == "assigned"), None)
    if assigned:
        reason = f"{assigned['detail']} → {step}."
    elif reason_text:
        reason = f"{reason_text} → {step}."
    else:
        fallback = str(action.get("title") or _DEFAULT_TITLE)
        reason = f"{fallback} → {step}."
    later = bool(remaining)
    letter_on_request = bool(action.get("letter_on_request", False))
    letter_note = str(action.get("letter_note") or "").strip() or None
    if letter_on_request and not letter_note:
        letter_note = (
            "A letter is recommended as the next step. "
            "It will not be drafted unless you ask."
        )
    checks = [
        {
            "probe_id": p["probe_id"],
            "title": p["title"],
            "status": p["status"],
            "detail": p["detail"],
        }
        for p in probe_trace
    ]
    decision = {
        "claim_id": str(claim_id),
        "lane": action.get("lane"),
        "next_step": step,
        "agent_role": action.get("agent"),
        "coworker": _optional_str(action, "coworker", "coworker_role"),
        "write": _optional_str(action, "write", "write_label"),
        "task_type_code": _optional_str(action, "task_type_code"),
        "allowed_tools": list(action.get("tools") or []),
        "letter_on_request": letter_on_request,
        "letter_note": letter_note,
        "checkpoint_key": _optional_str(action, "checkpoint_key"),
        "checkpoint_prompt": _optional_str(action, "checkpoint_prompt"),
        "allowed_values": list(action.get("allowed_values") or []) or None,
        "checkpoint_context": _checkpoint_context(action, case),
        "terminal": terminal,
        "reason_probe_ids": [p["probe_id"] for p in probe_trace],
        "probe_trace": probe_trace,
        "routing_reason": reason,
        "checks": checks,
        "later_checks_not_run": later,
        "later_checks_note": _LATER_NOTE if later else None,
    }
    if playbook_version:
        decision["playbook_version"] = playbook_version
    reason_code = _optional_str(action, "reason_code")
    if reason_code:
        decision["reason_code"] = reason_code
    if assigned:
        decision["probe_id"] = assigned["probe_id"]
        if assigned.get("cel"):
            decision["matched_cel"] = assigned["cel"]
    decision["routing_summary"] = format_routing_summary(decision)
    voxtral = render_voxtral_directive(action, case or {})
    if voxtral is not None:
        decision["voxtral"] = voxtral
    voice = render_voice_directive(action, case or {}, playbook=playbook)
    if voice is not None:
        decision["voice"] = voice
    return decision


def render_voxtral_directive(action: dict[str, Any], case_doc: dict[str, Any]) -> dict[str, Any] | None:
    """Speaking-line metadata. Absent ``voxtral`` leaves the route dict unchanged."""
    if "voxtral" not in action or action.get("voxtral") is None:
        return None
    raw = action["voxtral"]
    if not isinstance(raw, dict):
        raise ValueError("voxtral must be a mapping")
    delay = raw.get("target_streaming_delay_ms", 240)
    if isinstance(delay, bool) or not isinstance(delay, int):
        raise ValueError(f"invalid target_streaming_delay_ms: {delay}")
    if not (delay == 2400 or (80 <= delay <= 1200 and delay % 80 == 0)):
        raise ValueError(f"invalid target_streaming_delay_ms: {delay}")

    def render_text(text: Any) -> str:
        source = "" if text is None else str(text)

        def replace(match: re.Match[str]) -> str:
            token = match.group(1).strip()
            if token not in SAFE_VOICE_FIELDS:
                raise ValueError(f"Unsupported voxtral placeholder: {token}")
            return str((case_doc or {}).get(token) or "")

        rendered = _VOICE_TOKEN.sub(replace, source)
        if "{{" in rendered or "}}" in rendered:
            leftover = rendered
            raise ValueError(f"Unsupported voxtral placeholder: {leftover}")
        return re.sub(r" {2,}", " ", rendered).strip()

    bias: list[str] = []
    for item in raw.get("context_bias") or []:
        spoken = render_text(item)
        if spoken:
            bias.append(spoken)
    bias = bias[:100]
    out: dict[str, Any] = {
        "voice_id": str(raw.get("voice_id") or "us_sarah_neutral"),
        "target_streaming_delay_ms": delay,
        "barge_in": bool(raw.get("barge_in", True)),
        "context_bias": bias[:100],
    }
    for key in ("speaking_line", "reprompt_line", "filler_line"):
        if key in raw:
            out[key] = render_text(raw.get(key))
    return out


def collect_open_playbook_checkpoints(
    playbook: dict[str, Any],
    case_doc: dict[str, Any],
    active_checkpoint_key: str | None = None,
) -> list[dict[str, Any]]:
    """Open checkpoint slots in priority order. Filled keys are omitted."""
    actions = playbook.get("actions") or {}
    order = list(playbook.get("priorities") or list(actions.keys()))
    checkpoints = case_doc.get("checkpoints") if isinstance(case_doc, dict) else None
    if not isinstance(checkpoints, dict):
        checkpoints = {}
    active = None if active_checkpoint_key is None else str(active_checkpoint_key)
    seen: set[str] = set()
    found: list[dict[str, Any]] = []
    for probe_id in order:
        rows = actions.get(probe_id) or []
        if isinstance(rows, dict):
            rows = [rows]
        if not isinstance(rows, list):
            continue
        for act in rows:
            if not isinstance(act, dict):
                continue
            key = str(act.get("checkpoint_key") or "").strip()
            if not key or key in seen:
                continue
            seen.add(key)
            if act.get("opportunistic_extract") is False and key != active:
                continue
            if str(checkpoints.get(key) or "") != "":
                continue
            item: dict[str, Any] = {
                "checkpoint_key": key,
                "allowed_values": act.get("allowed_values"),
                "checkpoint_prompt": str(act.get("checkpoint_prompt") or ""),
            }
            voice = act.get("voice") if isinstance(act.get("voice"), dict) else {}
            hint = voice.get("extractor_hint")
            if hint:
                item["extractor_hint"] = str(hint)
            found.append(item)
    return found


def render_voice_directive(
    action: dict[str, Any],
    case_doc: dict[str, Any],
    playbook: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    """Magpie speaking metadata. Absent ``voice`` leaves the route dict unchanged."""
    if "voice" not in action or action.get("voice") is None:
        return None
    raw = action["voice"]
    if not isinstance(raw, dict):
        raise ValueError("voice must be a mapping")

    def require_text(value: Any, field: str, default: str) -> str:
        chosen = default if field not in raw else value
        if not isinstance(chosen, str) or not chosen.strip():
            raise ValueError(f"invalid {field}")
        return chosen.strip()

    language_code = require_text(raw.get("language_code"), "language_code", "en-US")
    voice_name = require_text(raw.get("voice_name"), "voice_name", "Magpie-Multilingual.EN-US.Aria.Neutral")
    sample_rate_hz = raw.get("sample_rate_hz", 22050)
    if isinstance(sample_rate_hz, bool) or not isinstance(sample_rate_hz, int) or sample_rate_hz not in MAGPIE_PCM_SAMPLE_RATES:
        raise ValueError(f"invalid sample_rate_hz: {sample_rate_hz}")
    boost_score = raw.get("boost_score", 20.0)
    if isinstance(boost_score, bool) or not isinstance(boost_score, (int, float)):
        raise ValueError(f"invalid boost_score: {boost_score}")
    boost_score = float(boost_score)
    if not 0.0 <= boost_score <= 100.0:
        raise ValueError(f"invalid boost_score: {boost_score}")

    def render_text(text: Any) -> str:
        source = "" if text is None else str(text)
        if _VOICE_BRACKET.search(source):
            raise ValueError("voice bracket tag")

        def replace(match: re.Match[str]) -> str:
            token = match.group(1).strip()
            if token not in SAFE_VOICE_FIELDS:
                raise ValueError(f"Unsupported voice placeholder: {token}")
            return str((case_doc or {}).get(token) or "")

        rendered = _VOICE_TOKEN.sub(replace, source)
        if "{{" in rendered or "}}" in rendered:
            raise ValueError(f"Unsupported voice placeholder: {rendered}")
        rendered = re.sub(r" {2,}", " ", rendered).strip()
        if _VOICE_BRACKET.search(rendered):
            raise ValueError("voice bracket tag")
        if len(rendered) > 1800:
            raise ValueError("voice line exceeds 1800 characters")
        return rendered

    phrases: list[str] = []
    raw_phrases = raw.get("boost_phrases") or []
    if not isinstance(raw_phrases, list):
        raise ValueError("boost_phrases must be a list")
    for item in raw_phrases:
        spoken = render_text(item)
        if spoken:
            phrases.append(spoken)
    out: dict[str, Any] = {
        "language_code": language_code,
        "voice_name": voice_name,
        "sample_rate_hz": sample_rate_hz,
        "barge_in": bool(raw.get("barge_in", True)),
        "boost_score": boost_score,
        "boost_phrases": phrases[:100],
    }
    for key in ("speaking_line", "reprompt_line", "filler_line", "emergency_speaking_line", "extractor_instructions", "extractor_hint"):
        if key in raw:
            out[key] = render_text(raw.get(key))
    if "emergency_values" in raw:
        values = raw.get("emergency_values")
        if not isinstance(values, list) or any(not isinstance(item, str) or not item.strip() for item in values):
            raise ValueError("emergency_values must be a list of strings")
        out["emergency_values"] = [item.strip() for item in values]
    active_key = action.get("checkpoint_key")
    if active_key and isinstance(playbook, dict):
        out["collectible_checkpoints"] = collect_open_playbook_checkpoints(
            playbook,
            case_doc,
            active_checkpoint_key=str(active_key),
        )
    return out


def format_routing_summary(decision: dict[str, Any]) -> str:
    """Plain-language block for Studio Observation / Final Answer (no probe ids)."""
    lines = [
        f"Next step: {decision.get('next_step')}",
        f"Lane: {decision.get('lane')}",
        f"Assigned agent: {decision.get('agent_role')}",
        "",
        f"Why this routing: {decision.get('routing_reason')}",
    ]
    if decision.get("letter_note"):
        lines.extend(["", str(decision["letter_note"])])
    if decision.get("disposition_note"):
        lines.extend(["", str(decision["disposition_note"])])
    lines.extend(
        [
            "",
            "Checks on this snapshot:",
        ]
    )
    for check in decision.get("checks") or []:
        tag = (
            "assigned this work"
            if check.get("status") == "assigned"
            else "did not apply"
        )
        lines.append(f"- {check.get('title')}: {check.get('detail')} ({tag})")
    if decision.get("later_checks_not_run"):
        lines.append("")
        lines.append(str(decision.get("later_checks_note") or _LATER_NOTE))
    return "\n".join(lines)
