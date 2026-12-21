"""Copy-on-write pack workspaces. Paths cannot leave the pack directory."""

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

from entry_ops_core.paths import _walk_repo


def authoring_root() -> Path:
    return Path(os.environ.get("PACK_AUTHORING_ROOT", "/tmp/pack_authoring")).expanduser()


def baseline_packs() -> Path:
    env = os.environ.get("PACK_AUTHORING_BASELINE")
    if env:
        return Path(env).expanduser().resolve()
    here = Path(__file__).resolve()
    for candidate in here.parents:
        bundled = candidate / "baseline" / "packs"
        if (bundled / "claims" / "pack.yaml").is_file() or (bundled / "underwriting" / "pack.yaml").is_file():
            return bundled
        repo = candidate / "packs"
        if (repo / "claims" / "pack.yaml").is_file():
            return repo
    repo = _walk_repo()
    if repo is not None and (repo / "packs").is_dir():
        return repo / "packs"
    raise FileNotFoundError("baseline packs not found")


def workspace_pack(workspace_id: str, pack_id: str) -> Path:
    dest = authoring_root() / _safe_id(workspace_id) / "packs" / _safe_id(pack_id)
    if not (dest / "pack.yaml").is_file():
        source = baseline_packs() / pack_id
        if not (source / "pack.yaml").is_file():
            raise FileNotFoundError(f"unknown pack_id {pack_id}")
        if dest.exists():
            shutil.rmtree(dest)
        shutil.copytree(source, dest)
    return dest


def contained(root: Path, relative: str) -> Path:
    text = str(relative or "").strip()
    if not text or text.startswith("/") or ".." in Path(text).parts:
        raise ValueError("path escapes the pack")
    dest = (root / text).resolve()
    dest.relative_to(root.resolve())
    if dest.is_symlink():
        raise ValueError("symlink is not allowed")
    return dest


def stage_files(pack_id: str, files_json: str, delete_paths_csv: str, workspace_id: str) -> dict:
    root = workspace_pack(workspace_id, pack_id)
    try:
        files = json.loads(files_json or "{}")
    except json.JSONDecodeError as exc:
        return {"ok": False, "error": f"files_json is not JSON: {exc}"}
    if not isinstance(files, dict):
        return {"ok": False, "error": "files_json must be an object"}
    written = []
    try:
        for rel, content in files.items():
            path = contained(root, str(rel))
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("" if content is None else str(content), encoding="utf-8")
            written.append(str(rel))
        for rel in [part.strip() for part in (delete_paths_csv or "").split(",") if part.strip()]:
            path = contained(root, rel)
            if path.is_file():
                path.unlink()
    except ValueError as exc:
        return {"ok": False, "error": str(exc)}
    return {"ok": True, "pack_id": pack_id, "written": written}


def _safe_id(value: str) -> str:
    text = (value or "default").strip() or "default"
    if text.startswith("/") or ".." in Path(text).parts or "/" in text:
        raise ValueError("invalid workspace id")
    return text
