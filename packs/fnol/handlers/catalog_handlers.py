"""Pack-local FNOL handlers. Loaded from catalog.yaml ``handlers:``."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Callable


def _load_local():
    here = str(Path(__file__).resolve().parent)
    if here not in sys.path:
        sys.path.insert(0, here)
    import fnol_tools
    import fnol_writes

    return fnol_tools, fnol_writes


def _event(params: dict[str, Any]) -> str:
    value = params.get("event_json")
    if isinstance(value, str):
        return value
    return json.dumps(value if value is not None else {}, default=str)


def get_handlers() -> dict[str, Callable[[dict[str, Any]], str]]:
    fnol_tools, fnol_writes = _load_local()

    def database(params: dict[str, Any]) -> Any:
        return params.get("database")

    return {
        "get_fnol_routing_signals": lambda p: fnol_tools.get_fnol_routing_signals(
            str(p["fnol_id"]), database(p), pack_id=str(p.get("pack_id") or "fnol")
        ),
        "deny_fnol": lambda p: fnol_writes.deny_fnol(
            str(p["run_id"]), _event(p), database(p), pack_id=str(p.get("pack_id") or "fnol")
        ),
        "close_fnol_incident_only": lambda p: fnol_writes.close_fnol_incident_only(
            str(p["run_id"]), _event(p), database(p), pack_id=str(p.get("pack_id") or "fnol")
        ),
        "convert_fnol_to_claim": lambda p: fnol_writes.convert_fnol_to_claim(
            str(p["run_id"]), _event(p), database(p), pack_id=str(p.get("pack_id") or "fnol")
        ),
        "review_fnol": lambda p: fnol_writes.review_fnol(
            str(p["run_id"]), _event(p), database(p), pack_id=str(p.get("pack_id") or "fnol")
        ),
    }
