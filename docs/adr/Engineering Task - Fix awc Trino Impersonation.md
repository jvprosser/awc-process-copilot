# Engineering Task (Execute): Replace `"awc"` Trino User Fallback in `pack-authoring-mcp`

## Scope
Execute **Workstream 1 + `TRINO_JWT` manifest parity only**. Leave `agent_bundles/pack-studio-copilot/config.json` and `agent_bundles/pack-studio-copilot/mcp.json` **untouched** (keep existing `api.github.com` and literal Trino host egress rules intact), and do not touch any operational bundles, `entry-ops-core`, `entry-ops-mcp`, `packs/`, or `ddl/`.

## Changes
1. **`mcp_tools/pack-authoring-mcp/src/pack_authoring_mcp/trino_readonly.py`:**
   - Do not import `entry_ops_mcp`. Add a local `session_user(token: str = "") -> str` helper matching `entry_ops_mcp/trino_db.py`:
     - If `os.getenv("TRINO_USER", "").strip()` is non-empty, return it.
     - Otherwise decode the JWT payload (`token` or `(os.getenv("KNOX_JWT") or os.getenv("TRINO_JWT") or "").strip()`) using base64url normalization and check claims in order: `sub`, `preferred_username`, `username`, `user_name`, `upn`, `unique_name`.
     - If no non-empty string principal (`<= 256` chars) is found, raise `RuntimeError("Trino auth failed closed: knox_jwt has no principal (user_config.knox_jwt)")`.
   - Replace `os.getenv("TRINO_USER") or "awc"` in both `introspect()` and `query_rows()` with `session_user(jwt)` (always pass a non-empty `user` string to `trino.dbapi.connect`; do not pass `user=None`).
   - Preserve `introspect_trino_schema`'s offline return path when `TRINO_HOST` or JWT is unconfigured or `TRINO_STUB_MODE` is enabled.

2. **`mcp_tools/pack-authoring-mcp/src/pack_authoring_mcp/precedent_store.py`:**
   - Replace `os.getenv("TRINO_USER") or "awc"` in `_execute_precedent_dml()` with `trino_readonly.session_user(jwt)`.
   - Keep `_caller_jwt_sub()` strict (`sub` claim only) for `reviewed_by` provenance.

3. **`mcp_tools/pack-authoring-mcp/manifest.json`:**
   - Add `"TRINO_JWT": "${user_config.knox_jwt}"` alongside `"KNOX_JWT": "${user_config.knox_jwt}"` under `server.mcp_config.env`. Leave all `user_config` keys and `tools` entries unchanged.

4. **Tests (`mcp_tools/pack-authoring-mcp/tests/test_precedent_store.py`):**
   - Call `monkeypatch.delenv("TRINO_USER", raising=False)` in session-user tests so shell env vars cannot mask regressions.
   - Update `test_query_rows_accepts_knox_jwt_alone` to assert `kwargs["user"] == "policy-lead"` (the default `_jwt()` subject).
   - Add tests verifying:
     - With `TRINO_USER` unset and `KNOX_JWT` subject `"jprosser"`, `introspect`, `query_rows`, and `_execute_precedent_dml` pass `user="jprosser"` to `trino.dbapi.connect`.
     - Fallback claim resolution works when `sub` is absent and `preferred_username` is set (for `session_user`), while `_caller_jwt_sub()` still requires `sub`.
     - Explicit `TRINO_USER="override_user"` overrides the JWT principal.
     - Token with no principal claim fails closed (`RuntimeError`) when `TRINO_USER` is unset.
     - No `"awc"` fallback user remains anywhere under `mcp_tools/pack-authoring-mcp/src/`.

## Verification & Rebuild
1. Run pytest and report before/after counts:
   ```bash
   cd mcp_tools/pack-authoring-mcp && PYTHONPATH=src:../../packages/entry-ops-core/src python3 -m pytest
   python3 -m pytest tests/
   ```
2. Rebuild only `pack-studio-copilot` and run the unpacked `tools/list` check:
   ```bash
   python3 scripts/build_awc_bundles.py --bundle pack-studio-copilot
   rm -rf ~/Downloads/check_ps && mkdir -p ~/Downloads/check_ps
   tar -xzf agent_bundles/pack-studio-copilot.tar.gz -C ~/Downloads/check_ps
   printf '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2024-11-05","capabilities":{},"clientInfo":{"name":"t","version":"1"}}}\n{"jsonrpc":"2.0","method":"notifications/initialized"}\n{"jsonrpc":"2.0","id":2,"method":"tools/list","params":{}}\n' \
     | TRINO_STUB_MODE=1 uv run --directory ~/Downloads/check_ps/tools/pack-authoring-mcp python -m pack_authoring_mcp.server
   ```
3. Confirm `agent_bundles/pack-studio-copilot/config.json` and `mcp.json` have no new diff.