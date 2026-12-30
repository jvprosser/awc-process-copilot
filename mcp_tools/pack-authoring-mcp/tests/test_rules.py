"""One positive or negative case for every authoring rule."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import yaml

from pack_authoring_mcp.git_bridge import create_pack_pull_request
from pack_authoring_mcp.server import export_pack_patch, simulate_pack_diff, stage_pack_files, validate_pack_draft
from pack_authoring_mcp.trino_readonly import validate_readonly_sql
from pack_authoring_mcp.validate import validate_pack_draft as validate_root

REPO = next(path for path in Path(__file__).resolve().parents if (path / "packs" / "underwriting" / "pack.yaml").is_file())


def _base(root: Path, pack_id: str = "demo") -> Path:
    pack = root / pack_id
    (pack / "playbook").mkdir(parents=True)
    (pack / "ontology").mkdir()
    (pack / "catalog").mkdir()
    (pack / "pack.yaml").write_text(
        yaml.safe_dump(
            {
                "id": pack_id,
                "entry_type": "demo_case",
                "ontology": "ontology/demo.json",
                "graph": {"builder": "generic", "literals": ["status"], "booleans": []},
                "intake": {"spine_label": "get_demo_spine", "signals_label": "get_demo_signals"},
            }
        ),
        encoding="utf-8",
    )
    (pack / "catalog" / "catalog.yaml").write_text(
        yaml.safe_dump(
            {
                "package": "demo",
                "database": "demo",
                "reads": {
                    "get_demo_spine": {"handler": "get_demo_spine", "required": ["entry_id"]},
                    "get_demo_signals": {"handler": "get_demo_signals", "required": ["entry_id"]},
                },
                "writes": {"write_note": {"handler": "write_note", "required": ["entry_id"]}},
            }
        ),
        encoding="utf-8",
    )
    (pack / "playbook" / "playbook.yaml").write_text(
        yaml.safe_dump(
            {
                "priorities": ["D1"],
                "probes": {"D1": {"cel": "case_exists == true"}},
                "actions": {"D1": [{"when": "ASK_TRUE", "step": "Review", "coworker": "Example Review Specialist"}]},
            }
        ),
        encoding="utf-8",
    )
    (pack / "ontology" / "demo.json").write_text(
        json.dumps({"fields": {"status": {"type": "string"}, "amount": {"type": "number"}}}),
        encoding="utf-8",
    )
    return pack


def _rules(report: dict) -> set[str]:
    return {item["rule"] for item in report["errors"]}


def test_manifest_catalog_sql_and_playbook_rules(tmp_path):
    pack = _base(tmp_path)
    raw = yaml.safe_load((pack / "pack.yaml").read_text(encoding="utf-8"))
    raw["pack_id"] = "nope"
    (pack / "pack.yaml").write_text(yaml.safe_dump(raw), encoding="utf-8")
    assert "R-MANIFEST-01" in _rules(validate_root(pack))

    pack = _base(tmp_path / "b")
    raw = yaml.safe_load((pack / "pack.yaml").read_text(encoding="utf-8"))
    raw["graph"]["builder"] = "magic"
    raw["graph"]["booleans"] = ["status"]
    (pack / "pack.yaml").write_text(yaml.safe_dump(raw), encoding="utf-8")
    assert "R-MANIFEST-02" in _rules(validate_root(pack))

    pack = _base(tmp_path / "c")
    raw = yaml.safe_load((pack / "pack.yaml").read_text(encoding="utf-8"))
    raw["intake"]["queue_label"] = "missing_queue"
    (pack / "pack.yaml").write_text(yaml.safe_dump(raw), encoding="utf-8")
    assert "R-MANIFEST-03" in _rules(validate_root(pack))

    pack = _base(tmp_path / "d")
    catalog = yaml.safe_load((pack / "catalog" / "catalog.yaml").read_text(encoding="utf-8"))
    catalog["queries"] = {}
    catalog.pop("database")
    (pack / "catalog" / "catalog.yaml").write_text(yaml.safe_dump(catalog), encoding="utf-8")
    assert "R-CAT-01" in _rules(validate_root(pack))

    pack = _base(tmp_path / "e")
    catalog = yaml.safe_load((pack / "catalog" / "catalog.yaml").read_text(encoding="utf-8"))
    catalog["reads"]["get_demo_spine"]["params"] = {"entry_id": "x"}
    (pack / "catalog" / "catalog.yaml").write_text(yaml.safe_dump(catalog), encoding="utf-8")
    assert "R-CAT-02" in _rules(validate_root(pack))

    pack = _base(tmp_path / "f")
    catalog = yaml.safe_load((pack / "catalog" / "catalog.yaml").read_text(encoding="utf-8"))
    catalog["writes"]["record_checkpoint_input"] = {"handler": "record_checkpoint_input"}
    (pack / "catalog" / "catalog.yaml").write_text(yaml.safe_dump(catalog), encoding="utf-8")
    assert "R-CAT-03" in _rules(validate_root(pack))

    pack = _base(tmp_path / "g")
    (pack / "catalog" / "sql").mkdir()
    (pack / "catalog" / "sql" / "spine.sql").write_text("SELECT 1 FROM demo\n", encoding="utf-8")
    catalog = yaml.safe_load((pack / "catalog" / "catalog.yaml").read_text(encoding="utf-8"))
    catalog["reads"]["get_demo_spine"] = {"sql": "sql/spine.sql", "required": ["entry_id"]}
    (pack / "catalog" / "catalog.yaml").write_text(yaml.safe_dump(catalog), encoding="utf-8")
    assert "R-CAT-04" in _rules(validate_root(pack))

    pack = _base(tmp_path / "h")
    catalog = yaml.safe_load((pack / "catalog" / "catalog.yaml").read_text(encoding="utf-8"))
    catalog["reads"]["get_demo_spine"]["fixture"] = "fixtures/missing"
    (pack / "catalog" / "catalog.yaml").write_text(yaml.safe_dump(catalog), encoding="utf-8")
    assert "R-CAT-05" in _rules(validate_root(pack))


def test_package_identifiers_and_fixture_mode(tmp_path):
    pack = _base(tmp_path)
    catalog = yaml.safe_load((pack / "catalog" / "catalog.yaml").read_text(encoding="utf-8"))
    catalog["package"] = "underwriting"
    (pack / "catalog" / "catalog.yaml").write_text(yaml.safe_dump(catalog), encoding="utf-8")
    assert "R-CAT-01" not in _rules(validate_root(pack))
    catalog["package"] = "finserv"
    (pack / "catalog" / "catalog.yaml").write_text(yaml.safe_dump(catalog), encoding="utf-8")
    assert "R-CAT-01" not in _rules(validate_root(pack))
    catalog["package"] = "fixtures"
    catalog.pop("database")
    for label, spec in catalog["reads"].items():
        spec.pop("handler", None)
        spec["fixture"] = f"fixtures/{label}"
        (pack / "fixtures" / label).mkdir(parents=True)
        (pack / "fixtures" / label / "1.json").write_text("{}", encoding="utf-8")
    catalog["writes"] = {"write_audit_event": {"fixture_write": True, "required": ["run_id"]}}
    (pack / "catalog" / "catalog.yaml").write_text(yaml.safe_dump(catalog), encoding="utf-8")
    report = validate_root(pack)
    assert "R-CAT-01" not in _rules(report)
    assert "R-CAT-03" not in _rules(report)


def test_sql_playbook_cel_and_optional_files(tmp_path):
    pack = _base(tmp_path)
    (pack / "catalog" / "sql").mkdir()
    (pack / "catalog" / "sql" / "spine.sql").write_text(
        'SELECT status FROM "{catalog}"."{schema}".demo WHERE id = ${entry_id}; SELECT 1\n',
        encoding="utf-8",
    )
    catalog = yaml.safe_load((pack / "catalog" / "catalog.yaml").read_text(encoding="utf-8"))
    catalog["reads"]["get_demo_spine"] = {
        "sql": "sql/spine.sql",
        "shape": "generic_spine",
        "required": ["entry_id"],
    }
    (pack / "catalog" / "catalog.yaml").write_text(yaml.safe_dump(catalog), encoding="utf-8")
    assert "R-SQL-01" in _rules(validate_root(pack))

    pack = _base(tmp_path / "sql2")
    (pack / "catalog" / "sql").mkdir()
    (pack / "catalog" / "sql" / "spine.sql").write_text("SELECT status FROM demo WHERE id = ?\n", encoding="utf-8")
    catalog = yaml.safe_load((pack / "catalog" / "catalog.yaml").read_text(encoding="utf-8"))
    catalog["reads"]["get_demo_spine"] = {"sql": "sql/spine.sql", "shape": "generic_spine", "required": ["entry_id"]}
    (pack / "catalog" / "catalog.yaml").write_text(yaml.safe_dump(catalog), encoding="utf-8")
    assert "R-SQL-02" in _rules(validate_root(pack))

    pack = _base(tmp_path / "pb")
    play = yaml.safe_load((pack / "playbook" / "playbook.yaml").read_text(encoding="utf-8"))
    play["actions"]["D1"] = {"step": "Review"}
    (pack / "playbook" / "playbook.yaml").write_text(yaml.safe_dump(play), encoding="utf-8")
    assert "R-PB-01" in _rules(validate_root(pack))

    pack = _base(tmp_path / "lanes")
    play = yaml.safe_load((pack / "playbook" / "playbook.yaml").read_text(encoding="utf-8"))
    play["routing_mode"] = "parallel_lanes"
    play["exception_probes"] = ["D1"]
    play["blocking_priorities"] = ["D1"]
    play["lanes"] = {"only": ["D1"]}
    play["exception_review"] = {"step": "Review"}
    (pack / "playbook" / "playbook.yaml").write_text(yaml.safe_dump(play), encoding="utf-8")
    assert "R-PB-02" in _rules(validate_root(pack))

    pack = _base(tmp_path / "late")
    play = {
        "routing_mode": "parallel_lanes",
        "priorities": ["L1", "B1"],
        "exception_probes": [],
        "blocking_priorities": ["B1"],
        "lanes": {"only": ["L1"]},
        "exception_review": {"step": "Review"},
        "probes": {"L1": {"cel": "case_exists == true"}, "B1": {"cel": "case_exists == false"}},
        "actions": {
            "L1": [{"when": "ASK_TRUE", "step": "Lane"}],
            "B1": [{"when": "ASK_TRUE", "step": "Block"}],
        },
    }
    (pack / "playbook" / "playbook.yaml").write_text(yaml.safe_dump(play), encoding="utf-8")
    report = validate_root(pack)
    assert any(item["rule"] == "R-PB-03" for item in report["warnings"])
    assert report["valid"] is True

    pack = _base(tmp_path / "ckpt")
    play = yaml.safe_load((pack / "playbook" / "playbook.yaml").read_text(encoding="utf-8"))
    play["actions"]["D1"][0]["checkpoint_key"] = "bad key"
    (pack / "playbook" / "playbook.yaml").write_text(yaml.safe_dump(play), encoding="utf-8")
    assert "R-PB-04" in _rules(validate_root(pack))

    pack = _base(tmp_path / "write")
    play = yaml.safe_load((pack / "playbook" / "playbook.yaml").read_text(encoding="utf-8"))
    play["actions"]["D1"][0]["write"] = "missing_write"
    (pack / "playbook" / "playbook.yaml").write_text(yaml.safe_dump(play), encoding="utf-8")
    assert "R-PB-05" in _rules(validate_root(pack))

    pack = _base(tmp_path / "cel")
    play = yaml.safe_load((pack / "playbook" / "playbook.yaml").read_text(encoding="utf-8"))
    play["probes"]["D1"]["cel"] = "status > 1"
    (pack / "playbook" / "playbook.yaml").write_text(yaml.safe_dump(play), encoding="utf-8")
    rules = _rules(validate_root(pack))
    assert "R-CEL-01" in rules or "R-CEL-02" in rules

    pack = _base(tmp_path / "enum")
    ontology = json.loads((pack / "ontology" / "demo.json").read_text(encoding="utf-8"))
    ontology["fields"]["status"]["enum"] = ["OPEN"]
    (pack / "ontology" / "demo.json").write_text(json.dumps(ontology), encoding="utf-8")
    play = yaml.safe_load((pack / "playbook" / "playbook.yaml").read_text(encoding="utf-8"))
    play["probes"]["D1"]["cel"] = "status == 'SHUT'"
    (pack / "playbook" / "playbook.yaml").write_text(yaml.safe_dump(play), encoding="utf-8")
    assert "R-CEL-02" in _rules(validate_root(pack))

    pack = _base(tmp_path / "opt")
    assert "R-OPT-01" not in _rules(validate_root(pack))
    (pack / "precedents").mkdir()
    (pack / "precedents" / "not_a_gate.md").write_text("user@example.com\n", encoding="utf-8")
    assert "R-OPT-01" in _rules(validate_root(pack))


def test_bundle_and_governance(tmp_path):
    pack = _base(tmp_path)
    registry = {"bundles": {"demo-copilot": {"packs": ["demo"], "coworkers": ["Known Person"]}}, "pack_owners": {"demo": "demo-copilot"}}
    play = yaml.safe_load((pack / "playbook" / "playbook.yaml").read_text(encoding="utf-8"))
    play["actions"]["D1"][0]["coworker"] = "Missing Person"
    (pack / "playbook" / "playbook.yaml").write_text(yaml.safe_dump(play), encoding="utf-8")
    report = validate_root(pack, registry=registry, baseline=pack)
    assert "R-BND-01" in _rules(report)
    assert report["governance_tier"] == "TIER_2_ENGINEERING_REQUIRED"


def test_underwriting_threshold_edit_simulates_without_rows(tmp_path, monkeypatch):
    monkeypatch.setenv("PACK_AUTHORING_ROOT", str(tmp_path / "work"))
    monkeypatch.setenv("PACK_AUTHORING_BASELINE", str(REPO / "packs"))
    source = (REPO / "packs" / "underwriting" / "playbook" / "playbook.yaml").read_text(encoding="utf-8")
    edited = source.replace("total_insured_value > 5000000", "total_insured_value > 1", 1)
    staged = stage_pack_files(
        "underwriting",
        json.dumps({"playbook/playbook.yaml": edited}),
        "",
        "draft",
    )
    assert staged["ok"] is True
    report = validate_pack_draft("underwriting", workspace_id="draft")
    assert report["valid"] is True
    assert report["governance_tier"] == "TIER_1_SELF_SERVICE"
    assert any(item["rule"] == "R-PB-03" for item in report["warnings"])
    assert not (REPO / "packs" / "underwriting" / "templates.yaml").exists()
    simulated = simulate_pack_diff("underwriting", workspace_id="draft")
    blob = json.dumps(simulated)
    assert "spine" not in blob
    assert "signals" not in blob
    assert simulated["total_cases"] > 0
    exported = export_pack_patch("underwriting", workspace_id="draft")
    assert "total_insured_value > 1" in exported["patch"]
    shutil.rmtree(tmp_path / "work", ignore_errors=True)


def test_security_boundaries(tmp_path, monkeypatch):
    monkeypatch.setenv("PACK_AUTHORING_ROOT", str(tmp_path / "work"))
    monkeypatch.setenv("PACK_AUTHORING_BASELINE", str(tmp_path / "base"))
    base = _base(tmp_path / "base")
    assert base.name == "demo"
    try:
        validate_readonly_sql("DELETE FROM demo")
    except ValueError as exc:
        assert "read-only" in str(exc)
    else:
        raise AssertionError("DML was accepted")
    try:
        validate_readonly_sql("SELECT 1; SELECT 2")
    except ValueError as exc:
        assert "one statement" in str(exc)
    else:
        raise AssertionError("semicolon was accepted")
    staged = stage_pack_files("demo", json.dumps({"../secret.txt": "nope"}), "", "draft")
    assert staged["ok"] is False
    refused = create_pack_pull_request(
        base,
        pack_id="demo",
        branch_name="policy",
        pr_title="nope",
        pr_body="nope",
        staged_paths=["../secret.txt"],
    )
    assert refused["ok"] is False
    raw = yaml.safe_load((base / "pack.yaml").read_text(encoding="utf-8"))
    raw["pack_id"] = "extra"
    (base / "pack.yaml").write_text(yaml.safe_dump(raw), encoding="utf-8")
    invalid = create_pack_pull_request(
        base,
        pack_id="demo",
        branch_name="policy",
        pr_title="nope",
        pr_body="nope",
        staged_paths=[f"packs/demo/pack.yaml"],
    )
    assert invalid["reason"] == "invalid_draft"


def test_fnol_voice_playbook_accepts_voice_and_rejects_a_bad_rate(tmp_path, monkeypatch):
    monkeypatch.setenv("PACK_AUTHORING_ROOT", str(tmp_path / "work"))
    monkeypatch.setenv("PACK_AUTHORING_BASELINE", str(REPO / "packs"))
    report = validate_pack_draft("fnol_voice", workspace_id="voice-ok")
    assert report["valid"] is True
    play = yaml.safe_load((REPO / "packs" / "fnol_voice" / "playbook" / "playbook.yaml").read_text(encoding="utf-8"))
    play["actions"]["F0"][0]["voice"]["sample_rate_hz"] = 24000
    staged = stage_pack_files(
        "fnol_voice",
        json.dumps({"playbook/playbook.yaml": yaml.safe_dump(play)}),
        "",
        "voice-bad",
    )
    assert staged["ok"] is True
    invalid = validate_pack_draft("fnol_voice", workspace_id="voice-bad")
    assert invalid["valid"] is False
    assert "R-PB-04" in _rules(invalid)


def test_claims_reason_codes_validate_and_invalid_taxonomy_is_r_pb_04(tmp_path):
    report = validate_root(REPO / "packs" / "claims")
    assert report["valid"] is True
    pack = tmp_path / "claims"
    shutil.copytree(REPO / "packs" / "claims", pack)
    play_path = pack / "playbook" / "playbook.yaml"
    play = yaml.safe_load(play_path.read_text(encoding="utf-8"))
    play["checkpoint_reason_codes"]["subro_waiver_approved"]["PURSUE"]["bad-code"] = "Nope"
    play_path.write_text(yaml.safe_dump(play), encoding="utf-8")
    invalid = validate_root(pack)
    assert invalid["valid"] is False
    assert "R-PB-04" in _rules(invalid)
