"""Re-export the shared audit writer for claims callers and tests."""

from entry_ops_mcp.audit_writer import (
    _parse_json_arg,
    abandon_agent_audit_run,
    append_agent_audit_event,
    append_agent_audit_evidence,
    begin_agent_audit_run,
    get_handlers,
    insert_audit_event_sql,
    insert_audit_evidence_sql,
    promote_agent_audit_run,
    validate_run_id,
)

__all__ = [
    "_parse_json_arg",
    "abandon_agent_audit_run",
    "append_agent_audit_event",
    "append_agent_audit_evidence",
    "begin_agent_audit_run",
    "get_handlers",
    "insert_audit_event_sql",
    "insert_audit_evidence_sql",
    "promote_agent_audit_run",
    "validate_run_id",
]
