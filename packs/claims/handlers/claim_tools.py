"""P0 claim helpers: get_claim_spine + get_claim_routing_signals."""

from __future__ import annotations

import json
import os
from typing import Any, Callable

import claim_sql
from entry_ops_mcp.checkpoint_writer import (
    checkpoint_notes_from_rows,
    checkpoints_from_rows,
    latest_checkpoint_sql,
)
from checkpoint_tools import subrogation_amounts_sql


QueryFn = Callable[[str], list[dict[str, Any]]]


def _default_database(database: str | None) -> str:
    return database or os.getenv("IMPALA_DATABASE", "car_insurance_claims")


def _bool_fields(row: dict[str, Any], keys: list[str]) -> dict[str, Any]:
    out = dict(row)
    for key in keys:
        if key in out:
            out[key] = claim_sql.coerce_bool(out[key])
    return out


def _normalize_operator(row: dict[str, Any]) -> dict[str, Any]:
    out = _bool_fields(
        row,
        [
            "was_cited_indicator",
            "impairment_suspected_indicator",
            "on_policy",
            "is_excluded_driver",
        ],
    )
    if "license_status_code" in out:
        value = out.get("license_status_code")
        out["license_status_code"] = "" if value is None else str(value).strip()
    return out


def get_claim_spine(
    claim_id: str,
    database: str | None = None,
    *,
    query_rows: QueryFn | None = None,
) -> str:
    """Return claim + loss + policy + vehicle + current roles + lifecycle.

    JSON shape::

        {
          "claim_id": ...,
          "spine": { ... spine columns ... },
          "roles": [ ... ],
          "database": "..."
        }
    """
    qr = query_rows
    if qr is None:
        from entry_ops_mcp.trino_db import query_rows as _qr

        qr = _qr
    db = claim_sql.validate_ident(_default_database(database), "database")
    cid = str(int(claim_id))

    try:
        spine_rows = qr(claim_sql.claim_spine_sql(cid, db))
        role_rows = qr(claim_sql.claim_roles_sql(cid, db))
    except Exception as exc:
        return json.dumps({"error": str(exc), "claim_id": cid, "database": db})

    if not spine_rows:
        return json.dumps(
            {
                "error": f"Claim {cid} not found",
                "claim_id": cid,
                "database": db,
            }
        )

    spine = _bool_fields(
        spine_rows[0],
        [
            "litigation_indicator",
            "subrogation_indicator",
            "fraudulent_claim_indicator",
            "total_loss_indicator",
            "policy_covers_vehicle",
        ],
    )
    roles = [
        _bool_fields(r, ["is_current_assignment"])
        for r in role_rows
        if isinstance(r, dict)
    ]
    return json.dumps(
        {
            "claim_id": int(cid),
            "database": db,
            "spine": spine,
            "roles": roles,
        },
        default=str,
    )


def get_claim_routing_signals(
    claim_id: str,
    database: str | None = None,
    *,
    query_rows: QueryFn | None = None,
) -> str:
    """Return existence / routing flags for playbook probe inputs.

    JSON shape::

        {
          "claim_id": ...,
          "signals": { ... },
          "injury_ids": [...],
          "offers": [...],
          "insured_operators": [...],
          "payment_ids": [...],
          "recovery_ids": [...],
          "database": "..."
        }
    """
    qr = query_rows
    if qr is None:
        from entry_ops_mcp.trino_db import query_rows as _qr

        qr = _qr
    db = claim_sql.validate_ident(_default_database(database), "database")
    cid = str(int(claim_id))

    bool_keys = [
        "has_subrogation_case",
        "has_litigation_case",
        "has_injury",
        "has_police_report",
        "has_fault_determination",
        "has_incident_report_number",
        "has_collect_incident_sms",
        "has_offer",
        "has_unresolved_offer",
        "has_accepted_offer",
        "has_loss_payment",
        "has_recovery",
        "has_current_reserve",
        "has_siu_suspected",
        "has_document",
    ]

    try:
        if query_rows is None:
            from entry_ops_mcp.trino_db import refresh_table

            for table in (
                "loss_driver",
                "claim",
                "police_report",
                "fault_determination",
                "claim_police_intake",
                "claim_outbound_message",
            ):
                try:
                    refresh_table(db, table)
                except Exception:
                    pass
        signal_rows = qr(claim_sql.claim_routing_signals_sql(cid, db))
        injuries = qr(claim_sql.claim_injury_ids_sql(cid, db))
        offers = qr(claim_sql.claim_offers_sql(cid, db))
        operators = qr(claim_sql.claim_insured_operators_sql(cid, db))
        payments = qr(claim_sql.claim_payment_ids_sql(cid, db))
        recoveries = qr(claim_sql.claim_recovery_ids_sql(cid, db))
        checkpoint_rows = qr(latest_checkpoint_sql("claims", cid))
        checkpoints = checkpoints_from_rows(checkpoint_rows)
        latest_notes = checkpoint_notes_from_rows(checkpoint_rows)
        amounts = subrogation_amounts_sql(db, int(cid))
        paid_rows = qr(amounts["paid_loss_amount"])
        deductible_rows = qr(amounts["deductible_amount"])
        fault_rows = qr(amounts["fault"])
    except Exception as exc:
        return json.dumps({"error": str(exc), "claim_id": cid, "database": db})

    signals = _bool_fields(signal_rows[0] if signal_rows else {}, bool_keys)
    signals["checkpoints"] = checkpoints
    signals["subro_decision_has_notes"] = bool(
        (latest_notes.get("subro_waiver_approved") or "").strip()
    )
    signals["paid_loss_amount"] = float((paid_rows[0].get("paid_loss_amount") if paid_rows else 0) or 0)
    signals["deductible_amount"] = float(
        (deductible_rows[0].get("deductible_amount") if deductible_rows else 0) or 0
    )
    fault = fault_rows[0] if fault_rows else {}
    signals["adverse_fault_percent"] = float(fault.get("adverse_fault_percent") or 0)
    signals["fault_basis_code"] = fault.get("fault_basis_code") or ""
    signals["net_recoverable_amount"] = (
        signals["paid_loss_amount"] + signals["deductible_amount"]
    ) * (signals["adverse_fault_percent"] / 100.0)
    return json.dumps(
        {
            "claim_id": int(cid),
            "database": db,
            "signals": signals,
            "injury_ids": [r.get("claim_injury_id") for r in injuries],
            "offers": offers,
            "insured_operators": [
                _normalize_operator(r)
                for r in operators
                if isinstance(r, dict)
            ],
            "payment_ids": [r.get("claim_payment_id") for r in payments],
            "recovery_ids": [r.get("claim_recovery_id") for r in recoveries],
        },
        default=str,
    )


def list_adjuster_open_claims(
    party_id: str,
    database: str | None = None,
    *,
    query_rows: QueryFn | None = None,
) -> str:
    """Return non-CLOSED claims currently assigned to an adjuster."""
    qr = query_rows
    if qr is None:
        from entry_ops_mcp.trino_db import query_rows as _qr

        qr = _qr
    db = claim_sql.validate_ident(_default_database(database), "database")
    try:
        pid = int(party_id)
    except (TypeError, ValueError) as exc:
        return json.dumps({"error": f"invalid party_id: {exc}", "party_id": party_id})

    try:
        rows = qr(claim_sql.list_adjuster_open_claims_sql(pid, db))
    except Exception as exc:
        return json.dumps({"error": str(exc), "party_id": pid, "database": db})

    claims = [
        {
            "claim_id": r.get("claim_id"),
            "claim_number": r.get("claim_number"),
            "claim_status_code": r.get("claim_status_code"),
        }
        for r in rows
    ]
    first = rows[0] if rows else {}
    first_name = first.get("first_name")
    last_name = first.get("last_name")
    adjuster_name = None
    parts = [str(p).strip() for p in (first_name, last_name) if p not in (None, "")]
    if parts:
        adjuster_name = " ".join(parts)
    return json.dumps(
        {
            "party_id": pid,
            "adjuster_name": adjuster_name,
            "database": db,
            "claims": claims,
        },
        default=str,
    )
