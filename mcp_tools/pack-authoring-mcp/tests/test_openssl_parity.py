"""OpenSSL config parity with entry-ops-mcp for Studio Linux MCPB HTTPS."""

from __future__ import annotations

import json
from pathlib import Path

REPO = next(path for path in Path(__file__).resolve().parents if (path / "packs" / "claims" / "pack.yaml").is_file())


def test_openssl_cnf_matches_entry_ops_mcp():
    studio = REPO / "mcp_tools" / "pack-authoring-mcp" / "openssl.cnf"
    entry_ops = REPO / "mcp_tools" / "entry-ops-mcp" / "openssl.cnf"
    assert studio.is_file()
    assert studio.read_bytes() == entry_ops.read_bytes()


def test_manifest_sets_openssl_conf():
    manifest = json.loads(
        (REPO / "mcp_tools" / "pack-authoring-mcp" / "manifest.json").read_text(encoding="utf-8")
    )
    env = manifest["server"]["mcp_config"]["env"]
    assert env["OPENSSL_CONF"] == "${__dirname}/openssl.cnf"


def test_pack_studio_forwards_claims_trino_connection_keys():
    keys = ("trino_port", "trino_http_scheme", "trino_user")
    env = {
        "trino_port": "TRINO_PORT",
        "trino_http_scheme": "TRINO_HTTP_SCHEME",
        "trino_user": "TRINO_USER",
    }
    config = json.loads((REPO / "agent_bundles" / "pack-studio-copilot" / "config.json").read_text(encoding="utf-8"))
    mcp = json.loads((REPO / "agent_bundles" / "pack-studio-copilot" / "mcp.json").read_text(encoding="utf-8"))
    manifest = json.loads(
        (REPO / "mcp_tools" / "pack-authoring-mcp" / "manifest.json").read_text(encoding="utf-8")
    )
    forwarded = mcp["mcpServers"]["pack-authoring-mcp"]["user_config"]
    manifest_env = manifest["server"]["mcp_config"]["env"]
    for key in keys:
        assert key in config["user_config"]
        assert forwarded[key] == f"${{user_config.{key}}}"
        assert key in manifest["user_config"]
        assert manifest["user_config"][key]["required"] is False
        assert manifest_env[env[key]] == f"${{user_config.{key}}}"
