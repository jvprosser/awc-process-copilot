"""SQL shapes for a handler-free generic pack."""

from __future__ import annotations

import json
from pathlib import Path

import yaml

from entry_ops_core.entry import build_entry_graph, route_entry, validate_entry_graph
from entry_ops_core.graph.case_json import build_pack_case
from entry_ops_core.named_catalog import execute
from entry_ops_core.pack import load_pack


def _pack(root: Path) -> None:
    pack = root / "widget"
    (pack / "catalog" / "sql").mkdir(parents=True)
    (pack / "playbook").mkdir()
    (pack / "ontology").mkdir()
    (pack / "pack.yaml").write_text(
        yaml.safe_dump(
            {
                "id": "widget",
                "entry_type": "widget",
                "graph": {
                    "builder": "generic",
                    "case_class": "Widget",
                    "literals": ["status"],
                    "booleans": [],
                },
                "intake": {
                    "spine_label": "get_widget_spine",
                    "signals_label": "get_widget_routing_signals",
                },
            }
        ),
        encoding="utf-8",
    )
    (pack / "catalog" / "catalog.yaml").write_text(
        yaml.safe_dump(
            {
                "version": 1,
                "package": "widget",
                "database": "widget",
                "reads": {
                    "get_widget_spine": {
                        "sql": "sql/spine.sql",
                        "shape": "generic_spine",
                        "required": ["entry_id"],
                    },
                    "get_widget_routing_signals": {
                        "sql": "sql/signals.sql",
                        "shape": "generic_signals",
                        "checkpoints": True,
                        "required": ["entry_id"],
                    },
                },
                "writes": {},
            }
        ),
        encoding="utf-8",
    )
    spine_sql = 'SELECT status FROM "{catalog}"."{schema}".widget WHERE widget_id = ${entry_id}\n'
    (pack / "catalog" / "sql" / "spine.sql").write_text(spine_sql, encoding="utf-8")
    (pack / "catalog" / "sql" / "signals.sql").write_text(
        'SELECT status FROM "{catalog}"."{schema}".widget_signals WHERE widget_id = ${entry_id}\n',
        encoding="utf-8",
    )
    (pack / "playbook" / "playbook.yaml").write_text(
        yaml.safe_dump(
            {
                "priorities": ["W1"],
                "probes": {"W1": {"cel": "case_exists == true && status == 'OPEN'"}},
                "actions": {
                    "W1": [
                        {
                            "when": "ASK_TRUE",
                            "step": "ReviewWidget",
                            "coworker": "Example Review Specialist",
                            "terminal": True,
                        }
                    ]
                },
            }
        ),
        encoding="utf-8",
    )
    (pack / "ontology" / "widget.json").write_text(
        json.dumps({"case_class": "Widget", "fields": {"status": {"type": "string"}}}),
        encoding="utf-8",
    )


def test_generic_sql_pack_routes_and_rejects_a_missing_row(tmp_path, monkeypatch):
    _pack(tmp_path)
    monkeypatch.setenv("ENTRY_PACKS_ROOT", str(tmp_path))
    monkeypatch.setenv("ENTRY_SESSION_DIR", str(tmp_path / "session"))
    calls: list[str] = []

    def query_rows(sql: str, params=None):
        calls.append(sql)
        if "ROW_NUMBER" in sql:
            return [
                {
                    "checkpoint_key": "gate",
                    "response_value": "YES",
                    "response_notes": "noted",
                }
            ]
        entry = (params or [None])[0]
        if "widget_signals" in sql:
            return [{"status": "OPEN"}]
        if entry in (None, "9999"):
            return []
        return [{"status": "OPEN", "case_exists": True}]

    catalog = tmp_path / "widget" / "catalog" / "catalog.yaml"
    spine = execute(
        op="query",
        label="get_widget_spine",
        params={"entry_id": "1001"},
        catalog_file=catalog,
        query_rows=query_rows,
    )
    signals = execute(
        op="query",
        label="get_widget_routing_signals",
        params={"entry_id": "1001"},
        catalog_file=catalog,
        query_rows=query_rows,
    )
    assert spine["case_exists"] is True
    assert signals["checkpoints"] == {"gate": "YES"}
    checkpoint_sql = next(sql for sql in calls if "ROW_NUMBER" in sql)
    assert "pack_id = 'widget'" in checkpoint_sql
    assert "entry_id = '1001'" in checkpoint_sql
    assert "response_notes" in checkpoint_sql
    assert '"agent_ops".entry_checkpoint_response' in checkpoint_sql
    built = build_entry_graph("widget", "widget", "1001", spine, signals)
    case = json.loads(Path(built["artifact_path"]).read_text(encoding="utf-8"))
    assert case["case_exists"] is True
    report = validate_entry_graph("widget", "1001", case)
    assert report["valid"] is True
    decision = route_entry("widget", "1001", case)
    assert decision["next_step"] == "ReviewWidget"

    missing = execute(
        op="query",
        label="get_widget_spine",
        params={"entry_id": "9999"},
        catalog_file=catalog,
        query_rows=query_rows,
    )
    assert missing["case_exists"] is False
    built_missing = build_entry_graph("widget", "widget", "9999", missing, {"status": "OPEN"})
    missing_case = json.loads(Path(built_missing["artifact_path"]).read_text(encoding="utf-8"))
    assert missing_case["case_exists"] is False
    invalid = validate_entry_graph("widget", "9999", missing_case)
    assert invalid["valid"] is False


def test_inner_case_exists_cannot_override_the_envelope(tmp_path):
    _pack(tmp_path)
    pack = load_pack(tmp_path / "widget")
    case = build_pack_case(
        "1001",
        pack=pack,
        spine={"case_exists": False, "spine": {"case_exists": True, "status": "OPEN"}},
        signals={"status": "OPEN"},
    )
    assert case["case_exists"] is False
