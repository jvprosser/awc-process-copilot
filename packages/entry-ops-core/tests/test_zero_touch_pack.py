"""A new pack is SQL plus an optional local handler. Core stays free of Trino."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from entry_ops_core.entry import build_entry_graph, pre_route_text
from entry_ops_core.named_catalog import execute

ROOT = Path(__file__).resolve().parents[3]
CORE_SRC = ROOT / "packages" / "entry-ops-core" / "src"


def _pack(tmp_path: Path) -> Path:
    pack = tmp_path / "packs" / "demo_widget"
    (pack / "playbook").mkdir(parents=True)
    (pack / "catalog" / "sql").mkdir(parents=True)
    (pack / "handlers").mkdir()
    (pack / "pack.yaml").write_text(
        "id: demo_widget\n"
        "entry_type: widget\n"
        "playbook: playbook/playbook.yaml\n"
        "intake:\n"
        "  spine_label: ping\n"
        "  signals_label: ping\n",
        encoding="utf-8",
    )
    (pack / "playbook" / "playbook.yaml").write_text(
        "version: 1\npriorities: []\nprobes: {}\nactions: {}\n"
        "default_action:\n  step: Hold\n  lane: REVIEW\n",
        encoding="utf-8",
    )
    (pack / "catalog" / "catalog.yaml").write_text(
        "version: 1\n"
        "database: demo\n"
        "handlers:\n"
        "  - handlers/catalog_handlers.py\n"
        "reads:\n"
        "  ping:\n"
        "    sql: sql/ping.sql\n"
        "  widget:\n"
        "    handler: widget_status\n"
        "writes: {}\n",
        encoding="utf-8",
    )
    (pack / "catalog" / "sql" / "ping.sql").write_text(
        "SELECT 1 AS ok\n",
        encoding="utf-8",
    )
    (pack / "handlers" / "catalog_handlers.py").write_text(
        "def get_handlers():\n"
        "    return {'widget_status': lambda params: '{\"ok\": true, \"widget\": true}'}\n",
        encoding="utf-8",
    )
    return pack


def test_synthetic_pack_resolves_sql_and_local_handler(tmp_path, monkeypatch):
    pack = _pack(tmp_path)
    monkeypatch.setenv("ENTRY_PACKS_ROOT", str(tmp_path / "packs"))
    monkeypatch.setenv("ENTRY_SESSION_DIR", str(tmp_path / "session"))
    catalog = pack / "catalog" / "catalog.yaml"
    sql = execute(
        op="query",
        label="ping",
        catalog_file=catalog,
        query_rows=lambda statement, params=None: [{"ok": 1}],
    )
    assert sql.get("error") != "unknown package"
    assert sql["rows"] == [{"ok": 1}]
    handler = execute(op="query", label="widget", catalog_file=catalog)
    assert handler.get("error") != "unknown package"
    assert handler["widget"] is True
    route = pre_route_text("demo_widget", "hello widget")
    assert route["needs_llm"] is True
    assert route["reason"] == "no_exemplars_for_pack"
    built = build_entry_graph("demo_widget", "widget", "1", {"spine": {}}, {"signals": {}})
    assert built["summary"]["case_exists"] is True
    assert "triangle" not in built["summary"]


def test_entry_ops_core_does_not_import_trino():
    root = str(CORE_SRC)
    code = (
        "import entry_ops_core, sys; "
        "raise SystemExit(0 if 'trino' not in sys.modules else 1)"
    )
    env = os.environ.copy()
    env["PYTHONPATH"] = root
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    completed = subprocess.run(
        [sys.executable, "-c", code],
        cwd=root,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr


def test_core_has_no_claims_database_or_claims_handler_import():
    for path in CORE_SRC.rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        assert "car_insurance_claims" not in text, path
        assert "iceberg_mcp_server_claims" not in text, path
