"""Generic entry tools: build, validate, route, pre-route, and artifacts.

Case JSON field names stay claim-shaped where the playbook CEL expects them.
``entry_id`` / ``entry_type`` / ``pack_id`` are the tool contract.
"""

from __future__ import annotations

import json
import os
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from entry_ops_core.graph.case_json import build_claim_graph, build_fnol_case
from entry_ops_core.graph.build_case_graph import build_case_graph
from entry_ops_core.graph.route_claim import route_claim
from entry_ops_core.graph.validate_graph import validate_claim_graph
from entry_ops_core.ontology_sync import load_cel_field_types
from entry_ops_core.pack import load_pack
from entry_ops_core.paths import _walk_repo
from entry_ops_core.pre_router.route_text import route_unstructured
from entry_ops_core.studio_io import _safe_claim_id, write_text_artifact


def packs_root() -> Path:
    env = os.environ.get("ENTRY_PACKS_ROOT")
    if env:
        return Path(env).expanduser().resolve()
    repo = _walk_repo()
    if repo is None:
        raise FileNotFoundError("packs/ directory not found")
    return repo / "packs"


def resolve_pack(pack_id: str) -> Path:
    root = packs_root() / pack_id
    if not (root / "pack.yaml").is_file():
        raise FileNotFoundError(f"unknown pack_id {pack_id}")
    return root


def session_dir() -> Path:
    return Path(os.environ.get("ENTRY_SESSION_DIR", os.environ.get("SESSION_DIRECTORY", "/tmp/entry_runtime"))).expanduser()


def _safe_id(entry_id: str | int) -> str:
    return _safe_claim_id(entry_id)


def case_path(pack_id: str, entry_id: str | int) -> Path:
    return session_dir() / f"entry_{pack_id}_{_safe_id(entry_id)}_case.json"


def _read_json(value: Any) -> dict[str, Any]:
    if isinstance(value, dict):
        return value
    if value in (None, ""):
        return {}
    if isinstance(value, str):
        parsed = json.loads(value)
        if not isinstance(parsed, dict):
            raise TypeError("JSON payload must be an object")
        return parsed
    raise TypeError("JSON payload must be an object or string")


@contextmanager
def _use_pack(root: Path) -> Iterator[None]:
    old = os.environ.get("PACK_ROOT")
    os.environ["PACK_ROOT"] = str(root)
    try:
        yield
    finally:
        if old is None:
            os.environ.pop("PACK_ROOT", None)
        else:
            os.environ["PACK_ROOT"] = old


def _summary(case: dict[str, Any]) -> dict[str, Any]:
    keys = (
        "claim_exists",
        "fnol_exists",
        "case_exists",
        "triangle",
        "has_policy",
        "has_vehicle",
        "claim_status_code",
        "triage_status_code",
        "converted_claim_id",
    )
    return {key: case.get(key) for key in keys if key in case}


def build_entry_graph(
    pack_id: str,
    entry_type: str,
    entry_id: str | int,
    spine_json: Any,
    signals_json: Any,
) -> dict[str, Any]:
    pack_root = resolve_pack(pack_id)
    pack = load_pack(pack_root)
    spine = _read_json(spine_json)
    signals = _read_json(signals_json)
    builder = str(pack.graph.get("builder") or "generic")
    with _use_pack(pack_root):
        if builder == "fnol":
            case = build_fnol_case(entry_id, spine=spine, signals=signals)
        elif builder == "triangle":
            case = build_claim_graph(entry_id, spine=spine, signals=signals)
        else:
            case = build_case_graph(entry_id, pack=pack, spine=spine, signals=signals)
    case["pack_id"] = pack_id
    case["entry_type"] = entry_type
    case["entry_id"] = str(entry_id)
    path = case_path(pack_id, entry_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(case, default=str, indent=2) + "\n", encoding="utf-8")
    return {
        "status": "ok",
        "pack_id": pack_id,
        "entry_id": str(entry_id),
        "entry_type": entry_type,
        "artifact_path": str(path),
        "summary": _summary(case),
    }


def _load_case(pack_id: str, entry_id: str | int, entry_json: Any = None) -> dict[str, Any]:
    if entry_json not in (None, ""):
        return _read_json(entry_json)
    path = case_path(pack_id, entry_id)
    if not path.is_file():
        raise FileNotFoundError(f"no session case for {pack_id} {entry_id}")
    return json.loads(path.read_text(encoding="utf-8"))


def validate_entry_graph(
    pack_id: str,
    entry_id: str | int,
    entry_json: Any = None,
) -> dict[str, Any]:
    pack_root = resolve_pack(pack_id)
    case = _load_case(pack_id, entry_id, entry_json)
    with _use_pack(pack_root):
        report = validate_claim_graph(case, entry_id)
    report["pack_id"] = pack_id
    report["entry_id"] = str(entry_id)
    report["valid"] = bool(report.get("passed"))
    return report


def route_entry(
    pack_id: str,
    entry_id: str | int,
    entry_json: Any = None,
) -> dict[str, Any]:
    pack_root = resolve_pack(pack_id)
    pack = load_pack(pack_root)
    case = _load_case(pack_id, entry_id, entry_json)
    playbook = pack_root / "playbook" / "playbook.yaml"
    field_types = load_cel_field_types(pack_root, pack)
    with _use_pack(pack_root):
        decision = route_claim(
            case, entry_id, playbook_path=playbook, field_types=field_types
        )
    decision["pack_id"] = pack_id
    decision["entry_id"] = str(entry_id)
    return decision


def pre_route_text(pack_id: str, text: str, entry_id: str | None = None) -> dict[str, Any]:
    pack_root = resolve_pack(pack_id)
    exemplars = pack_root / "exemplars.yaml"
    if not exemplars.is_file():
        return {
            "needs_llm": True,
            "reason": "no_exemplars_for_pack",
            "label": None,
            "pack_id": pack_id,
            "entry_id": str(entry_id) if entry_id else None,
        }
    result = route_unstructured(
        text,
        claim_id=str(entry_id) if entry_id else None,
        exemplars_path=exemplars,
    )
    result["pack_id"] = pack_id
    result["entry_id"] = str(entry_id) if entry_id else None
    result["structured_intake_supersedes"] = bool(entry_id)
    if entry_id:
        result["authority"] = "advisory"
    return result


def save_entry_artifact(
    pack_id: str,
    entry_id: str | int,
    artifact_type: str,
    content: str,
    *,
    user_requested: bool = False,
    sms_written: bool = False,
    playbook_required: bool = False,
) -> dict[str, Any]:
    kind = (artifact_type or "").strip().lower()
    if kind not in {"letter", "sms"}:
        raise ValueError("artifact_type must be letter or sms")
    if kind == "letter" and not user_requested and not playbook_required:
        raise ValueError("letters are written only when the user asks")
    if kind == "sms" and not sms_written:
        raise ValueError("SMS is written only when sms_written is true")
    text = (content or "").strip()
    if not text:
        raise ValueError("content is required")
    if not text.endswith("\n"):
        text += "\n"
    filename = f"entry_{pack_id}_{_safe_id(entry_id)}_{kind}.txt"
    path = session_dir() / filename
    write_text_artifact(path, text)
    return {
        "status": "ok",
        "file_path": str(path.resolve()),
        "bytes_written": len(text.encode("utf-8")),
    }
