"""Claim-only subrogation SQL. Checkpoint writes live in entry_ops_mcp.checkpoint_writer."""

from __future__ import annotations

from entry_ops_mcp.checkpoint_writer import (
    checkpoints_from_rows,
    latest_checkpoint_sql,
    record_checkpoint_input,
)
from entry_ops_mcp.sql_utils import qualify, validate_ident

__all__ = [
    "checkpoints_from_rows",
    "latest_checkpoint_sql",
    "record_checkpoint_input",
    "subrogation_amounts_sql",
]


def subrogation_amounts_sql(database: str, claim_id: int) -> dict[str, str]:
    db = validate_ident(database, "database")
    cid = int(claim_id)
    paid = f"""
SELECT COALESCE(SUM(payment_amount), 0) AS paid_loss_amount
FROM {qualify(db)}.claim_payment
WHERE claim_id = {cid}
  AND payment_category_code = 'LOSS'
  AND payment_status_code NOT IN ('VOID', 'STOPPED')
""".strip()
    deductible = f"""
SELECT pc.deductible_amount
FROM {qualify(db)}.claim_payment p
INNER JOIN {qualify(db)}.policy_coverage pc
  ON pc.policy_coverage_id = p.policy_coverage_id
WHERE p.claim_id = {cid}
  AND p.payment_category_code = 'LOSS'
  AND p.payment_status_code NOT IN ('VOID', 'STOPPED')
  AND p.policy_coverage_id IS NOT NULL
ORDER BY p.payment_datetime DESC
LIMIT 1
""".strip()
    fault = f"""
SELECT adverse_fault_percent, fault_basis_code
FROM {qualify(db)}.fault_determination
WHERE claim_id = {cid}
  AND determination_status_code = 'FINAL'
ORDER BY determination_datetime DESC
LIMIT 1
""".strip()
    return {"paid_loss_amount": paid, "deductible_amount": deductible, "fault": fault}
