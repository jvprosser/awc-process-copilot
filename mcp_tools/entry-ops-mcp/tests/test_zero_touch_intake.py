"""Intake reads pack.yaml. A pack with no queue does not run a query."""

from __future__ import annotations

from pathlib import Path

from entry_ops_mcp.intake import intake_and_route, list_open_entries, record_checkpoint_and_route


def _pack(tmp_path: Path) -> None:
    pack = tmp_path / "packs" / "demo_widget"
    (pack / "playbook").mkdir(parents=True)
    (pack / "catalog").mkdir()
    (pack / "pack.yaml").write_text(
        "id: demo_widget\n"
        "entry_type: widget\n"
        "playbook: playbook/playbook.yaml\n"
        "intake:\n"
        "  spine_label: get_widget_spine\n"
        "  signals_label: get_widget_signals\n",
        encoding="utf-8",
    )
    (pack / "playbook" / "playbook.yaml").write_text(
        "version: 1\n"
        "priorities: [R0]\n"
        "probes:\n"
        "  R0:\n"
        "    form: ASK\n"
        "    title: Widget exists\n"
        "    when_true: present\n"
        "    when_false: missing\n"
        "    cel: 'case_exists == true'\n"
        "actions:\n"
        "  R0:\n"
        "    - when: ASK_TRUE\n"
        "      step: ReviewWidget\n"
        "      agent: Reviewer\n"
        "      coworker: Reviewer\n"
        "      lane: REVIEW\n"
        "      write: write_audit_event\n"
        "      checkpoint_key: demo_gate\n"
        "      allowed_values: ['YES', 'NO']\n"
        "default_action:\n"
        "  title: hold\n"
        "  step: Hold\n"
        "  agent: Reviewer\n"
        "  coworker: Reviewer\n"
        "  lane: REVIEW\n"
        "  write: write_audit_event\n",
        encoding="utf-8",
    )
    (pack / "catalog" / "catalog.yaml").write_text(
        "version: 1\ndatabase: demo\nreads: {}\nwrites: {}\n",
        encoding="utf-8",
    )


def _query(pack_id, op, label, entry_id=None, params=None):
    if label == "get_widget_spine":
        return {"spine": {"name": "widget"}}
    return {"signals": {}}


def test_synthetic_pack_intake_checkpoint_and_empty_queue(tmp_path, monkeypatch):
    _pack(tmp_path)
    monkeypatch.setenv("ENTRY_PACKS_ROOT", str(tmp_path / "packs"))
    monkeypatch.setenv("ENTRY_SESSION_DIR", str(tmp_path / "session"))
    monkeypatch.setattr(
        "entry_ops_mcp.trino_db.execute_dml",
        lambda statement, params=None: "OK",
    )
    queued = list_open_entries("demo_widget", "4", query=_query)
    assert queued == {
        "ok": False,
        "error": "no queue for this pack",
        "pack_id": "demo_widget",
    }
    route = intake_and_route("demo_widget", "widget", "1", query=_query)
    assert route["next_step"] == "ReviewWidget"
    assert route["entry_type"] == "widget"
    written = record_checkpoint_and_route(
        "demo_widget",
        "widget",
        "1",
        "run-1",
        "demo_gate",
        "YES",
        query=_query,
    )
    assert written["checkpoint_write"]["ok"] is True
    assert written["checkpoint_write"]["checkpoint_id"]
    assert written["next_step"] == "ReviewWidget"


def test_platform_and_fnol_do_not_import_the_claims_package():
    root = Path(__file__).resolve().parents[3]
    targets = [
        root / "mcp_tools" / "entry-ops-mcp" / "src" / "entry_ops_mcp",
        root / "packs" / "fnol",
    ]
    for base in targets:
        for path in base.rglob("*.py"):
            text = path.read_text(encoding="utf-8")
            assert "iceberg_mcp_server_claims" not in text, path
