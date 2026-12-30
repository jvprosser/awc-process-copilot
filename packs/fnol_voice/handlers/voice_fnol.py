"""Voice FNOL catalog handlers. SQL is local to this pack."""

from __future__ import annotations

import hashlib
import json
import os
from typing import Any, Callable

from entry_ops_mcp.audit_writer import insert_audit_event_sql, validate_run_id
from entry_ops_mcp.checkpoint_writer import checkpoints_from_rows, latest_checkpoint_sql
from entry_ops_mcp.sql_utils import coerce_bool, get_agent_ops_schema, qualify, sql_quote, validate_ident

QueryFn = Callable[[str], list[dict[str, Any]]]
DmlFn = Callable[[str], str]

_INTAKE_KEYS = (
    "caller_safe_and_injuries",
    "reported_loss_date",
    "reported_loss_cause",
    "third_party_involved",
    "estimated_damage_band",
)
_BANDS = {"UNDER_500": 350.0, "BAND_500_1000": 800.0, "OVER_1000": 1800.0}
_STEPS = {
    "finalize_fnol_intake": "FinalizeFnolIntake",
    "convert_fnol_to_claim": "ConvertFnolToClaim",
    "close_fnol_incident_only": "ConvertFnolToIncidentOnly",
    "review_fnol": "FnolAdjusterReview",
}


def _parse_fnol_id(value: int | str) -> int:
    text = str(value).strip()
    if text.upper().startswith("FNOL-"):
        text = text.rsplit("-", 1)[-1]
    return int(text)


def _database(value: str | None) -> str:
    return validate_ident(value or os.getenv("IMPALA_DATABASE", "car_insurance_claims"), "database")


def _query() -> QueryFn:
    from entry_ops_mcp.trino_db import query_rows

    return query_rows


def _dml() -> DmlFn:
    from entry_ops_mcp.trino_db import execute_dml

    return execute_dml


def _dump(payload: dict[str, Any]) -> str:
    return json.dumps(payload, default=str)


def _event(params: dict[str, Any]) -> dict[str, Any]:
    raw = params.get("event_json")
    if isinstance(raw, dict):
        return raw
    if raw in (None, ""):
        return {}
    parsed = json.loads(str(raw))
    if not isinstance(parsed, dict):
        raise ValueError("event_json must be an object")
    return parsed


def _blank(value: Any) -> str:
    return "" if value is None else str(value)


def _vehicle_label(row: dict[str, Any]) -> str:
    year = _blank(row.get("model_year")).strip()
    make = _blank(row.get("make_name")).strip()
    model = _blank(row.get("model_name")).strip()
    label = " ".join(part for part in (year, make, model) if part).strip()
    return label or _blank(row.get("vin")).strip()


def _spine_sql(fnol_id: int, database: str) -> str:
    db = qualify(database)
    return f"""
SELECT
  f.fnol_id, f.fnol_number, f.triage_status_code, f.intake_purpose_code,
  CAST(f.estimated_loss_amount AS DOUBLE) AS estimated_loss_amount,
  f.claim_id, f.policy_id, f.insurable_object_id, f.loss_event_id,
  p.policy_number, p.policy_status_code, p.effective_date, p.expiration_date,
  p.cancellation_date,
  COALESCE(le.loss_cause_code, '') AS loss_cause_code,
  COALESCE(CAST(le.loss_date AS VARCHAR), '') AS loss_date,
  v.vin, v.model_year, v.make_name, v.model_name,
  CASE WHEN pio.policy_id IS NOT NULL THEN TRUE ELSE FALSE END AS vehicle_listed_on_policy,
  CAST(pc.deductible_amount AS DOUBLE) AS deductible_amount,
  CASE WHEN pc.policy_coverage_id IS NOT NULL THEN TRUE ELSE FALSE END AS peril_covered
FROM {db}.fnol f
LEFT JOIN {db}.loss_event le ON f.loss_event_id = le.loss_event_id
LEFT JOIN {db}.insurance_policy p ON f.policy_id = p.policy_id
LEFT JOIN {db}.vehicle v ON f.insurable_object_id = v.insurable_object_id
LEFT JOIN {db}.policy_insurable_object pio
  ON pio.policy_id = f.policy_id AND pio.insurable_object_id = f.insurable_object_id
 AND pio.expiration_date IS NULL
LEFT JOIN {db}.coverage cov
  ON (
    (UPPER(COALESCE(le.loss_cause_code, '')) = 'COLLISION' AND cov.coverage_type_code = 'COLLISION')
    OR (UPPER(COALESCE(le.loss_cause_code, '')) <> 'COLLISION' AND cov.coverage_type_code = 'COMPREHENSIVE')
  )
LEFT JOIN {db}.policy_coverage pc
  ON pc.policy_id = f.policy_id AND pc.coverage_id = cov.coverage_id
 AND pc.is_active = TRUE AND pc.expiration_date IS NULL
WHERE f.fnol_id = {int(fnol_id)}
LIMIT 1
""".strip()


def _signals_sql(fnol_id: int, database: str, pack_id: str = "fnol_voice") -> str:
    db = qualify(database)
    fid = int(fnol_id)
    return f"""
WITH
inj AS (SELECT COUNT(*) AS cnt FROM {db}.fnol_injury WHERE fnol_id = {fid}),
tpv AS (SELECT COUNT(*) AS cnt FROM {db}.fnol_third_party_vehicle WHERE fnol_id = {fid}),
unl AS (
  SELECT COUNT(*) AS cnt
  FROM {db}.fnol f
  INNER JOIN {db}.loss_driver ld
    ON ld.loss_event_id = f.loss_event_id AND ld.driver_role_code = 'INSURED_OPERATOR'
  LEFT JOIN {db}.policy_driver pd
    ON pd.policy_id = f.policy_id AND pd.driver_id = ld.driver_id AND pd.expiration_date IS NULL
  WHERE f.fnol_id = {fid} AND pd.driver_id IS NULL
),
done AS (
  SELECT COUNT(*) AS cnt FROM {qualify(get_agent_ops_schema())}.agent_run_audit
  WHERE pack_id = {sql_quote(pack_id)} AND entry_id = {sql_quote(str(fid))}
    AND event_type = 'FNOL_VOICE_INTAKE_FINALIZED'
)
SELECT (inj.cnt > 0) AS has_injury, (tpv.cnt > 0) AS has_third_party_vehicle,
       (unl.cnt > 0) AS has_unlisted_insured_operator,
       (done.cnt > 0) AS fnol_intake_complete
FROM inj CROSS JOIN tpv CROSS JOIN unl CROSS JOIN done
""".strip()


def get_fnol_voice_spine(params: dict[str, Any]) -> str:
    fid = _parse_fnol_id(params.get("fnol_id") or params.get("entry_id"))
    database = _database(params.get("database"))
    rows = _query()(_spine_sql(fid, database))
    if not rows:
        return _dump({"ok": False, "error": f"FNOL {fid} not found", "fnol_id": fid})
    row = dict(rows[0])
    row["vehicle_label"] = _vehicle_label(row)
    row["loss_cause_code"] = _blank(row.get("loss_cause_code"))
    row["loss_date"] = _blank(row.get("loss_date"))
    row["vehicle_listed_on_policy"] = coerce_bool(row.get("vehicle_listed_on_policy"))
    row["peril_covered"] = coerce_bool(row.get("peril_covered"))
    return _dump({"fnol_id": fid, "database": database, "spine": row})


def get_fnol_voice_routing_signals(params: dict[str, Any]) -> str:
    fid = _parse_fnol_id(params.get("fnol_id") or params.get("entry_id"))
    database = _database(params.get("database"))
    pack_id = str(params.get("pack_id") or "fnol_voice").strip() or "fnol_voice"
    qr = _query()
    spine_rows = qr(_spine_sql(fid, database))
    spine = dict(spine_rows[0]) if spine_rows else {}
    signal_rows = qr(_signals_sql(fid, database, pack_id))
    flags = dict(signal_rows[0]) if signal_rows else {}
    checkpoints = checkpoints_from_rows(qr(latest_checkpoint_sql(pack_id, str(fid))))
    signals = {
        "has_injury": bool(coerce_bool(flags.get("has_injury"))),
        "has_third_party_vehicle": bool(coerce_bool(flags.get("has_third_party_vehicle"))),
        "has_unlisted_insured_operator": bool(
            coerce_bool(flags.get("has_unlisted_insured_operator"))
        ),
        "fnol_intake_complete": bool(coerce_bool(flags.get("fnol_intake_complete"))),
        "loss_cause_code": _blank(spine.get("loss_cause_code")),
        "fnol_exists": bool(spine),
        "checkpoints": checkpoints,
    }
    return _dump({"fnol_id": fid, "signals": signals})


def _audit(run_id: str, fnol_id: int, event_type: str, next_step: str, pack_id: str = "fnol_voice") -> str:
    return insert_audit_event_sql(
        pack_id,
        {
            "run_id": run_id,
            "entry_id": str(fnol_id),
            "event_type": event_type,
            "next_step": next_step,
            "agent_role": "FnolVoiceAgent",
            "lane": "FNOL",
            "terminal": False,
            "payload_json": {"fnol_id": fnol_id, "next_step": next_step},
        },
    )


def _damage_amount(band: str) -> float | None:
    text = str(band or "").strip()
    if text in _BANDS:
        return _BANDS[text]
    try:
        return float(text)
    except ValueError:
        return None


def _stub_write(label: str, params: dict[str, Any]) -> str | None:
    from entry_ops_mcp.stub_store import apply_fnol_voice_write, is_stub_mode

    if not is_stub_mode():
        return None
    return _dump(apply_fnol_voice_write("fnol_voice", label, params))


def create_draft_fnol(params: dict[str, Any]) -> str:
    stub = _stub_write("create_draft_fnol", params)
    if stub is not None:
        return stub
    database = _database(params.get("database"))
    rid = validate_run_id(params.get("run_id") or f"draft-fnol-{os.urandom(4).hex()}")
    policy_id = int(params["policy_id"])
    vehicle_id = int(params["insurable_object_id"])
    db = qualify(database)
    qr = _query()
    dml = _dml()
    fnol_id = int(qr(f"SELECT COALESCE(MAX(fnol_id), 89) + 1 AS next_id FROM {db}.fnol WHERE fnol_id < 80000")[0]["next_id"])
    loss_event_id = int(qr(f"SELECT COALESCE(MAX(loss_event_id), 9000) + 1 AS next_le_id FROM {db}.loss_event")[0]["next_le_id"])
    number = f"FNOL-2026-{fnol_id:05d}"
    dml(
        f"INSERT INTO {db}.loss_event (loss_event_id, loss_cause_code, loss_date, created_at) "
        f"VALUES ({loss_event_id}, NULL, NULL, CURRENT_TIMESTAMP)"
    )
    dml(
        f"INSERT INTO {db}.fnol ("
        "fnol_id, fnol_number, report_timestamp, intake_channel, intake_purpose_code, "
        "policy_id, insurable_object_id, loss_event_id, estimated_loss_amount, "
        "triage_status_code, claim_id, run_id, created_at) VALUES ("
        f"{fnol_id}, {sql_quote(number)}, CURRENT_TIMESTAMP, 'PHONE', 'VOICE_FNOL', "
        f"{policy_id}, {vehicle_id}, {loss_event_id}, NULL, 'OPEN', NULL, "
        f"{sql_quote(rid)}, CURRENT_TIMESTAMP)"
    )
    pack_id = str(params.get("pack_id") or "fnol_voice").strip() or "fnol_voice"
    dml(_audit(rid, fnol_id, "FNOL_DRAFT_CREATED", "CreateDraftFnol", pack_id))
    return _dump({"ok": True, "fnol_id": fnol_id, "fnol_number": number, "run_id": rid})


def _require_step(params: dict[str, Any], expected: str) -> tuple[str, int, dict[str, Any]]:
    rid = validate_run_id(str(params.get("run_id") or ""))
    body = _event(params)
    raw = body.get("fnol_id") or body.get("entry_id")
    if raw in (None, ""):
        raise ValueError("event_json.fnol_id is required")
    if str(body.get("next_step") or "").strip() != expected:
        raise ValueError(f"event_json.next_step must be {expected}")
    return rid, _parse_fnol_id(raw), body


def finalize_fnol_intake(params: dict[str, Any]) -> str:
    stub = _stub_write("finalize_fnol_intake", params)
    if stub is not None:
        return stub
    try:
        rid, fid, _body = _require_step(params, "FinalizeFnolIntake")
    except (TypeError, ValueError, json.JSONDecodeError) as exc:
        return _dump({"ok": False, "error": str(exc)})
    database = _database(params.get("database"))
    qr = _query()
    pack_id = str(params.get("pack_id") or "fnol_voice").strip() or "fnol_voice"
    latest = checkpoints_from_rows(qr(latest_checkpoint_sql(pack_id, str(fid))))
    missing = [key for key in _INTAKE_KEYS if not str(latest.get(key) or "").strip()]
    if missing:
        return _dump({"ok": False, "error": f"intake checkpoints missing: {', '.join(missing)}"})
    amount = _damage_amount(latest["estimated_damage_band"])
    if amount is None:
        return _dump({"ok": False, "error": "estimated_damage_band is not a known band"})
    cause = str(latest["reported_loss_cause"])
    loss_date = str(latest["reported_loss_date"])
    db = qualify(database)
    dml = _dml()
    spine = qr(f"SELECT loss_event_id FROM {db}.fnol WHERE fnol_id = {fid} LIMIT 1")
    if not spine:
        return _dump({"ok": False, "error": f"FNOL {fid} not found"})
    loss_event_id = int(spine[0]["loss_event_id"])
    dml(
        f"UPDATE {db}.loss_event SET loss_cause_code = {sql_quote(cause)}, "
        f"loss_date = CAST({sql_quote(loss_date)} AS DATE) WHERE loss_event_id = {loss_event_id}"
    )
    dml(f"UPDATE {db}.fnol SET estimated_loss_amount = {amount} WHERE fnol_id = {fid}")
    if latest["caller_safe_and_injuries"] == "INJURY_REPORTED":
        existing = qr(f"SELECT fnol_injury_id FROM {db}.fnol_injury WHERE fnol_id = {fid} LIMIT 1")
        if not existing:
            injury_id = int(hashlib.sha256(f"{rid}:{fid}:injury".encode()).hexdigest()[:15], 16)
            dml(
                f"INSERT INTO {db}.fnol_injury (fnol_injury_id, fnol_id, injury_severity_code, created_at) "
                f"VALUES ({injury_id}, {fid}, 'UNKNOWN', CURRENT_TIMESTAMP)"
            )
    if latest["third_party_involved"] == "YES":
        existing = qr(
            f"SELECT fnol_third_party_vehicle_id FROM {db}.fnol_third_party_vehicle WHERE fnol_id = {fid} LIMIT 1"
        )
        if not existing:
            vehicle_row = int(hashlib.sha256(f"{rid}:{fid}:tpv".encode()).hexdigest()[:15], 16)
            dml(
                f"INSERT INTO {db}.fnol_third_party_vehicle (fnol_third_party_vehicle_id, fnol_id, created_at) "
                f"VALUES ({vehicle_row}, {fid}, CURRENT_TIMESTAMP)"
            )
    dml(_audit(rid, fid, "FNOL_VOICE_INTAKE_FINALIZED", "FinalizeFnolIntake", pack_id))
    return _dump({"ok": True, "fnol_id": fid, "run_id": rid})


def _triage(params: dict[str, Any], label: str, status: str, *, claim: bool) -> str:
    stub = _stub_write(label, params)
    if stub is not None:
        return stub
    try:
        rid, fid, _body = _require_step(params, _STEPS[label])
    except (TypeError, ValueError, json.JSONDecodeError) as exc:
        return _dump({"ok": False, "error": str(exc)})
    database = _database(params.get("database"))
    db = qualify(database)
    qr = _query()
    rows = qr(
        "SELECT fnol_id, claim_id, policy_id, insurable_object_id, loss_event_id, "
        f"estimated_loss_amount FROM {db}.fnol WHERE fnol_id = {fid} LIMIT 1"
    )
    if not rows:
        return _dump({"ok": False, "error": f"FNOL {fid} not found"})
    row = rows[0]
    dml = _dml()
    claim_id = None
    if claim:
        existing = row.get("claim_id")
        claim_id = int(existing) if existing not in (None, "") else 80000 + fid
        if existing in (None, ""):
            policy_id = row.get("policy_id")
            if policy_id in (None, ""):
                return _dump({"ok": False, "error": f"FNOL {fid} has no policy_id"})
            loss = row.get("loss_event_id")
            loss_sql = "NULL" if loss in (None, "") else str(int(loss))
            obj = row.get("insurable_object_id")
            obj_sql = "NULL" if obj in (None, "") else str(int(obj))
            dml(
                f"INSERT INTO {db}.claim ("
                "claim_id, claim_number, loss_event_id, policy_id, insurable_object_id, "
                "policy_coverage_id, fnol_report_datetime, claim_status_code, "
                "fraudulent_claim_indicator, litigation_indicator, subrogation_indicator, "
                "total_loss_indicator, created_at) VALUES ("
                f"{claim_id}, {sql_quote(f'CLM-2026-{claim_id}')}, {loss_sql}, {int(policy_id)}, "
                f"{obj_sql}, NULL, CURRENT_TIMESTAMP, 'OPEN', FALSE, FALSE, FALSE, FALSE, "
                "CURRENT_TIMESTAMP)"
            )
            dml(
                f"UPDATE {db}.fnol SET triage_status_code = 'CONVERTED', claim_id = {claim_id} "
                f"WHERE fnol_id = {fid}"
            )
        status = "CONVERTED"
    else:
        dml(
            f"UPDATE {db}.fnol SET triage_status_code = {sql_quote(status)} "
            f"WHERE fnol_id = {fid} AND UPPER(COALESCE(triage_status_code, '')) IN ('OPEN', 'ADJUSTER_REVIEW')"
        )
    pack_id = str(params.get("pack_id") or "fnol_voice").strip() or "fnol_voice"
    dml(_audit(rid, fid, _STEPS[label], _STEPS[label], pack_id))
    payload: dict[str, Any] = {
        "ok": True,
        "fnol_id": fid,
        "triage_status_code": status,
        "run_id": rid,
    }
    if claim_id is not None:
        payload["claim_id"] = claim_id
    return _dump(payload)


def convert_fnol_to_claim(params: dict[str, Any]) -> str:
    return _triage(params, "convert_fnol_to_claim", "CONVERTED", claim=True)


def close_fnol_incident_only(params: dict[str, Any]) -> str:
    return _triage(params, "close_fnol_incident_only", "INCIDENT_ONLY", claim=False)


def review_fnol(params: dict[str, Any]) -> str:
    return _triage(params, "review_fnol", "ADJUSTER_REVIEW", claim=False)


def get_handlers() -> dict[str, Callable[[dict[str, Any]], str]]:
    return {
        "get_fnol_voice_spine": get_fnol_voice_spine,
        "get_fnol_voice_routing_signals": get_fnol_voice_routing_signals,
        "create_draft_fnol": create_draft_fnol,
        "finalize_fnol_intake": finalize_fnol_intake,
        "convert_fnol_to_claim": convert_fnol_to_claim,
        "close_fnol_incident_only": close_fnol_incident_only,
        "review_fnol": review_fnol,
    }
