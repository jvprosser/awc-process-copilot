"""uv MCPB for pack inspection, validation, simulation, and pull requests."""

from __future__ import annotations

import difflib
import json
import os
import re
from pathlib import Path
from typing import Any

from pack_authoring_mcp.git_bridge import create_pack_pull_request as open_pull_request
from pack_authoring_mcp.simulate import simulate_pack_diff as diff_routes
from pack_authoring_mcp.trino_readonly import introspect
from pack_authoring_mcp.validate import validate_pack_draft as run_validation
from pack_authoring_mcp.workspace import baseline_packs, stage_files, workspace_pack

_EMAIL = re.compile(r"\b[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}\b")
_SSN = re.compile(r"\b\d{3}-\d{2}-\d{4}\b")
_PHONE = re.compile(r"\b\d{3}[-.\s]\d{3}[-.\s]\d{4}\b")


def list_packs_and_bundles(git_ref: str = "") -> dict[str, Any]:
    """List baseline packs and the bundles that own them."""
    packs = sorted(path.name for path in baseline_packs().iterdir() if (path / "pack.yaml").is_file())
    return {"packs": packs, "registry": _registry(), "git_ref": git_ref}


def inspect_pack(
    pack_id: str,
    workspace_id: str = "default",
    git_ref: str = "",
    include_files_csv: str = "",
) -> dict[str, Any]:
    """Explain the current pack in business terms. File text is opt-in."""
    root = workspace_pack(workspace_id, pack_id)
    playbook = _yaml(root / "playbook" / "playbook.yaml")
    steps = []
    for probe_id, action in (playbook.get("actions") or {}).items():
        rows = action if isinstance(action, list) else [action]
        for row in rows:
            if isinstance(row, dict):
                steps.append(
                    {
                        "probe_id": probe_id,
                        "step": row.get("step"),
                        "coworker": row.get("coworker"),
                    }
                )
    files = {}
    for rel in [part.strip() for part in include_files_csv.split(",") if part.strip()]:
        path = root / rel
        if path.is_file() and root.resolve() in path.resolve().parents:
            files[rel] = path.read_text(encoding="utf-8")
    return {"pack_id": pack_id, "git_ref": git_ref, "steps": steps, "files": files}


def stage_pack_files(
    pack_id: str,
    files_json: str,
    delete_paths_csv: str = "",
    workspace_id: str = "default",
) -> dict[str, Any]:
    """Write draft files inside the pack workspace."""
    return stage_files(pack_id, files_json, delete_paths_csv, workspace_id)


def sync_ontology_in_workspace(
    pack_id: str,
    init_fixtures: bool = False,
    workspace_id: str = "default",
) -> dict[str, Any]:
    """Run the ontology compiler inside the scratch workspace."""
    from entry_ops_core.ontology_sync import sync_pack

    root = workspace_pack(workspace_id, pack_id)
    result = sync_pack(root, write=True, init_fixtures=init_fixtures)
    return {"ok": True, "mode": result.mode, "changed": result.changed, "pack_id": pack_id}


def introspect_trino_schema(schema_name: str, table_name: str = "") -> dict[str, Any]:
    """Describe a schema or table. Offline when Trino is not configured."""
    return introspect(schema_name, table_name)


def list_precedent_candidates(
    pack_id: str,
    checkpoint_key: str = "",
    min_citations: int = 3,
) -> dict[str, Any]:
    """Preview scrubbed checkpoint precedent candidates. Read-only."""
    from pack_authoring_mcp.precedent_store import list_precedent_candidates as run

    return run(pack_id, checkpoint_key, min_citations)


def sync_precedent_candidates(
    pack_id: str,
    checkpoint_key: str = "",
    min_citations: int = 3,
) -> dict[str, Any]:
    """Write CANDIDATE checkpoint_precedent rows. Requires approval."""
    from pack_authoring_mcp.precedent_store import sync_precedent_candidates as run

    return run(pack_id, checkpoint_key, min_citations)


def review_precedent(
    pack_id: str,
    precedent_id: str,
    decision: str,
    summary_text: str = "",
) -> dict[str, Any]:
    """Approve, reject, or graduate one precedent. Requires approval."""
    from pack_authoring_mcp.precedent_store import review_precedent as run

    return run(pack_id, precedent_id, decision, summary_text)


def preview_pack_read(
    pack_id: str,
    label: str,
    entry_id: str = "",
    params_json: str = "{}",
    workspace_id: str = "default",
) -> dict[str, Any]:
    """Return at most five redacted fixture rows for a read label."""
    root = workspace_pack(workspace_id, pack_id)
    folder = root / "fixtures" / label
    rows = []
    if folder.is_dir():
        paths = sorted(folder.glob("*.json"))
        if entry_id:
            paths = [folder / f"{entry_id}.json"]
        for path in paths[:5]:
            if path.is_file():
                rows.append(_redact(json.loads(path.read_text(encoding="utf-8"))))
    return {"ok": True, "label": label, "params_json": params_json, "rows": rows[:5]}


def validate_pack_draft(
    pack_id: str,
    target_bundle: str = "",
    check_trino_types: bool = False,
    workspace_id: str = "default",
) -> dict[str, Any]:
    """Run the rule matrix. valid is true only when errors is empty."""
    root = workspace_pack(workspace_id, pack_id)
    baseline = baseline_packs() / pack_id
    return run_validation(
        root,
        target_bundle=target_bundle,
        check_trino_types=check_trino_types,
        baseline=baseline if baseline.is_dir() else None,
        registry=_registry(),
    )


def simulate_pack_diff(
    pack_id: str,
    entry_ids_csv: str = "",
    inline_cases_json: str = "[]",
    source: str = "fixtures",
    workspace_id: str = "default",
) -> dict[str, Any]:
    """Compare baseline and draft routes without returning lake rows."""
    draft = workspace_pack(workspace_id, pack_id)
    baseline = baseline_packs() / pack_id
    entry_ids = [part.strip() for part in entry_ids_csv.split(",") if part.strip()]
    try:
        inline = json.loads(inline_cases_json or "[]")
    except json.JSONDecodeError as exc:
        return {"ok": False, "error": str(exc)}
    if not isinstance(inline, list):
        return {"ok": False, "error": "inline_cases_json must be a list"}
    return diff_routes(
        baseline,
        draft,
        entry_ids=entry_ids,
        inline_cases=inline,
        source=source,
    )


def export_pack_patch(pack_id: str, workspace_id: str = "default") -> dict[str, Any]:
    """Unified diff of the draft plus the route transitions."""
    draft = workspace_pack(workspace_id, pack_id)
    baseline = baseline_packs() / pack_id
    diff = _unified(baseline, draft, pack_id)
    routes = diff_routes(baseline, draft)
    return {"ok": True, "patch": diff, "regression": routes}


def create_pack_pull_request(
    pack_id: str,
    branch_name: str,
    pr_title: str,
    pr_body: str,
    base_branch: str = "main",
    workspace_id: str = "default",
) -> dict[str, Any]:
    """Open a pull request after validation. Refuses an invalid draft."""
    draft = workspace_pack(workspace_id, pack_id)
    baseline = baseline_packs() / pack_id
    paths = []
    for path in draft.rglob("*"):
        if path.is_file():
            rel = path.relative_to(draft).as_posix()
            other = baseline / rel
            if not other.is_file() or other.read_bytes() != path.read_bytes():
                paths.append(f"packs/{pack_id}/{rel}")
    return open_pull_request(
        draft,
        pack_id=pack_id,
        branch_name=branch_name,
        pr_title=pr_title,
        pr_body=pr_body,
        base_branch=base_branch,
        staged_paths=paths,
        baseline=baseline if baseline.is_dir() else None,
        registry=_registry(),
    )


def _registry() -> dict[str, Any]:
    bundled = Path(__file__).resolve().parents[2] / "baseline" / "bundle_registry.json"
    if bundled.is_file():
        return json.loads(bundled.read_text(encoding="utf-8"))
    repo = None
    for candidate in Path(__file__).resolve().parents:
        if (candidate / "agent_bundles" / "underwriting-copilot" / "AGENTS.md").is_file():
            repo = candidate
            break
    if repo is None:
        return {"bundles": {}, "pack_owners": {}}
    from pack_authoring_mcp.registry import registry_from_repo

    return registry_from_repo(repo)


def _yaml(path: Path) -> dict[str, Any]:
    import yaml

    if not path.is_file():
        return {}
    loaded = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return loaded if isinstance(loaded, dict) else {}


def _redact(value: Any) -> Any:
    if isinstance(value, str):
        text = _EMAIL.sub("[email]", value)
        text = _SSN.sub("[ssn]", text)
        return _PHONE.sub("[phone]", text)
    if isinstance(value, dict):
        return {key: _redact(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_redact(item) for item in value]
    return value


def _skip_patch_path(rel: str) -> bool:
    parts = Path(rel).parts
    name = Path(rel).name
    return (
        "__pycache__" in parts
        or name.endswith(".pyc")
        or name == ".DS_Store"
    )


def _read_patch_lines(path: Path) -> list[str] | None:
    if not path.is_file():
        return []
    try:
        return path.read_text(encoding="utf-8").splitlines(keepends=True)
    except UnicodeDecodeError:
        return None


def _unified(baseline: Path, draft: Path, pack_id: str) -> str:
    chunks = []
    files = {path.relative_to(draft).as_posix() for path in draft.rglob("*") if path.is_file()}
    if baseline.is_dir():
        files.update(path.relative_to(baseline).as_posix() for path in baseline.rglob("*") if path.is_file())
    for rel in sorted(files):
        if _skip_patch_path(rel):
            continue
        before = _read_patch_lines(baseline / rel)
        after = _read_patch_lines(draft / rel)
        if before is None or after is None:
            continue
        if before == after:
            continue
        chunks.extend(
            difflib.unified_diff(before, after, fromfile=f"a/packs/{pack_id}/{rel}", tofile=f"b/packs/{pack_id}/{rel}")
        )
    return "".join(chunks)


def main() -> None:
    from mcp.server.fastmcp import FastMCP

    mcp = FastMCP("pack-authoring-mcp")
    read_only = {"readOnlyHint": True, "destructiveHint": False}
    draft = {"readOnlyHint": False, "destructiveHint": False}
    destructive = {"readOnlyHint": False, "destructiveHint": True}
    for fn in (
        list_packs_and_bundles,
        inspect_pack,
        introspect_trino_schema,
        preview_pack_read,
        validate_pack_draft,
        simulate_pack_diff,
        export_pack_patch,
        list_precedent_candidates,
    ):
        mcp.tool(annotations=read_only)(fn)
    for fn in (stage_pack_files, sync_ontology_in_workspace):
        mcp.tool(annotations=draft)(fn)
    for fn in (create_pack_pull_request, sync_precedent_candidates, review_precedent):
        mcp.tool(annotations=destructive)(fn)
    mcp.run(transport=os.getenv("MCP_TRANSPORT", "stdio"))


if __name__ == "__main__":
    main()
