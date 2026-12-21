"""Pull requests stay inside packs/<pack_id>/ and require a valid draft."""

from __future__ import annotations

import json
import os
import urllib.request
from pathlib import Path

from pack_authoring_mcp.validate import validate_pack_draft


def _confined(pack_id: str, relative: str) -> None:
    text = str(relative or "").strip()
    if not text.startswith(f"packs/{pack_id}/") or text.startswith("/") or ".." in Path(text).parts:
        raise ValueError("path escapes the pack")


def create_pack_pull_request(
    pack_root: Path,
    *,
    pack_id: str,
    branch_name: str,
    pr_title: str,
    pr_body: str,
    base_branch: str = "main",
    staged_paths: list[str] | None = None,
    baseline: Path | None = None,
    registry: dict | None = None,
) -> dict:
    report = validate_pack_draft(pack_root, baseline=baseline, registry=registry)
    if report["errors"]:
        return {"ok": False, "reason": "invalid_draft", "errors": report["errors"]}
    try:
        for rel in staged_paths or []:
            _confined(pack_id, rel)
    except ValueError as exc:
        return {"ok": False, "reason": "path_outside_pack", "error": str(exc)}
    host = os.getenv("GIT_API_HOST", "").strip()
    repo = os.getenv("GIT_REPO", "").strip()
    token = os.getenv("GIT_TOKEN", "").strip()
    if not host or not repo or not token:
        return {
            "ok": False,
            "reason": "git_not_configured",
            "hint": "Use export_pack_patch to download the unified diff.",
        }
    label = "tier-1-policy" if report["governance_tier"] == "TIER_1_SELF_SERVICE" else "tier-2-engineering"
    payload = {
        "title": pr_title,
        "body": pr_body,
        "head": branch_name,
        "base": base_branch,
        "labels": [label],
    }
    request = urllib.request.Request(
        f"{host.rstrip('/')}/repos/{repo}/pulls",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            body = json.loads(response.read().decode("utf-8"))
    except Exception as exc:
        return {"ok": False, "reason": "git_request_failed", "error": str(exc)}
    return {"ok": True, "url": body.get("html_url"), "governance_tier": report["governance_tier"]}
