"""Named catalog tool: allow-list, SQL files, handler dispatch."""

from __future__ import annotations

from pathlib import Path

import pytest

from entry_ops_core.named_catalog import (
    _IDENT,
    execute,
    load_catalog,
    prepare_sql,
    render_sql,
)

ROOT = Path(__file__).resolve().parents[3]
CATALOG = ROOT / "packs" / "claims" / "catalog" / "catalog.yaml"
FNOL_CATALOG = ROOT / "packs" / "fnol" / "catalog" / "catalog.yaml"


def test_claims_catalog_labels_are_handler_or_sql():
    catalog = load_catalog(CATALOG)
    assert catalog["database"] == "car_insurance_claims"
    labels = []
    for section in ("reads", "writes"):
        for label, spec in catalog[section].items():
            labels.append(label)
            assert ("handler" in spec) ^ ("sql" in spec)
            if "handler" in spec:
                assert str(spec["handler"]).strip()
            else:
                assert (CATALOG.parent / spec["sql"]).is_file()
    assert "get_claim_spine" in labels
    assert "deny_claim" in labels
    assert "get_fnol_spine" not in labels
    assert "get_distribution_spine" not in labels
    fnol = load_catalog(FNOL_CATALOG)
    assert fnol["package"] == "fnol"
    assert "get_fnol_spine" in fnol["reads"]
    assert "sql" in fnol["reads"]["get_fnol_spine"]
    assert fnol["reads"]["get_fnol_routing_signals"]["handler"] == "get_fnol_routing_signals"
    assert "convert_fnol_to_claim" in fnol["writes"]


def test_unknown_label_and_wrong_op_fail_closed():
    missing = execute(op="query", label="deny_claim", catalog_file=CATALOG, params={"claim_id": "401"})
    assert missing["ok"] is False
    assert "write" in missing["error"]
    unknown = execute(op="query", label="get_distribution_spine", catalog_file=CATALOG)
    assert unknown["ok"] is False
    assert unknown["error"] == "unknown label"


def test_fnol_spine_sql_shapes_the_collision_row(monkeypatch):
    monkeypatch.delenv("TRINO_CATALOG", raising=False)
    seen: list[tuple[str, list]] = []

    def query_rows(sql: str, params: list):
        seen.append((sql, params))
        return [
            {
                "fnol_id": 88,
                "deductible_amount": 1000,
                "coverage_type_code": "COLLISION",
                "vehicle_listed_on_policy": "true",
                "peril_covered": 1,
            }
        ]

    result = execute(
        op="query",
        label="get_fnol_spine",
        params={"fnol_id": "FNOL-2026-00088"},
        catalog_file=FNOL_CATALOG,
        query_rows=query_rows,
    )
    assert result["named_op"] == "get_fnol_spine"
    assert result["fnol_id"] == 88
    assert result["spine"]["deductible_amount"] == 1000
    assert result["spine"]["vehicle_listed_on_policy"] is True
    assert result["spine"]["peril_covered"] is True
    sql, params = seen[0]
    assert "pc.coverage_id = cov.coverage_id" in sql
    assert "fnol_id = CAST(? AS BIGINT)" in sql
    assert '"iceberg-base"."car_insurance_claims".fnol' in sql
    assert params == ["88"] or params == [88]


def test_sql_read_rejects_a_write_statement(tmp_path: Path):
    catalog = tmp_path / "catalog"
    sql_dir = catalog / "sql"
    sql_dir.mkdir(parents=True)
    (catalog / "catalog.yaml").write_text(
        "version: 1\ndatabase: car_insurance_claims\nreads:\n"
        "  bad:\n    required: [claim_id]\n    sql: sql/bad.sql\nwrites: {}\n",
        encoding="utf-8",
    )
    (sql_dir / "bad.sql").write_text(
        "DELETE FROM ${database}.claim WHERE claim_id = ${claim_id}\n",
        encoding="utf-8",
    )
    result = execute(
        op="query",
        label="bad",
        params={"claim_id": "401"},
        catalog_file=catalog / "catalog.yaml",
        query_rows=lambda sql: [],
    )
    assert result["ok"] is False
    assert "SELECT" in result["error"]


def test_handler_dispatch_does_not_call_other_labels():
    called: list[str] = []

    def get_claim_spine(params: dict) -> str:
        called.append(params["claim_id"])
        return '{"claim_id": 401, "spine": {}}'

    result = execute(
        op="query",
        label="get_claim_spine",
        params={"claim_id": "401"},
        catalog_file=CATALOG,
        handlers={"get_claim_spine": get_claim_spine},
    )
    assert called == ["401"]
    assert result["named_op"] == "get_claim_spine"
    assert result["spine"] == {}


def test_claims_package_is_bound_onto_the_handler():
    seen: list[str] = []

    def get_claim_spine(params: dict) -> str:
        seen.append(params["pack_id"])
        return '{"claim_id": 401, "spine": {}}'

    result = execute(
        op="query",
        label="get_claim_spine",
        params={"claim_id": "401"},
        catalog_file=CATALOG,
        handlers={"get_claim_spine": get_claim_spine},
    )
    assert seen == ["claims"]
    assert result["named_op"] == "get_claim_spine"
    assert result["spine"] == {}


def test_finserv_package_is_bound_onto_the_handler(tmp_path: Path):
    seen: list[str] = []

    def write_audit_event(params: dict) -> str:
        seen.append(params["pack_id"])
        return '{"ok": true}'

    catalog = tmp_path / "catalog"
    catalog.mkdir()
    (catalog / "catalog.yaml").write_text(
        "version: 1\npackage: finserv\ndatabase: retirement_distributions\n"
        "reads: {}\nwrites:\n  write_audit_event:\n"
        "    required: [run_id, event_json]\n    handler: write_audit_event\n",
        encoding="utf-8",
    )
    result = execute(
        op="write",
        label="write_audit_event",
        params={"run_id": "demo-7002", "event_json": "{}"},
        catalog_file=catalog / "catalog.yaml",
        handlers={"write_audit_event": write_audit_event},
    )
    assert seen == ["finserv"]
    assert result["ok"] is True
    assert result["named_op"] == "write_audit_event"


def test_submission_id_is_the_numeric_surrogate(tmp_path: Path):
    seen: list[str] = []

    def get_submission_spine(params: dict) -> str:
        seen.append(params["claim_id"])
        return '{"spine": {}}'

    catalog = tmp_path / "catalog"
    catalog.mkdir()
    (catalog / "catalog.yaml").write_text(
        "version: 1\npackage: underwriting\ndatabase: underwriting\nreads:\n"
        "  get_submission_spine:\n    required: [claim_id]\n"
        "    optional: [submission_id]\n    handler: get_submission_spine\nwrites: {}\n",
        encoding="utf-8",
    )
    result = execute(
        op="query",
        label="get_submission_spine",
        params={"claim_id": "9200"},
        catalog_file=catalog / "catalog.yaml",
        handlers={"get_submission_spine": get_submission_spine},
    )
    assert seen == ["9200"]
    assert result["named_op"] == "get_submission_spine"


def test_rollover_fixture_read_and_write():
    catalog = ROOT / "packs" / "retirement_rollovers" / "catalog" / "catalog.yaml"
    read = execute(
        op="query",
        label="get_rollover_spine",
        params={"claim_id": "8001"},
        catalog_file=catalog,
    )
    assert read["fixture"] is True
    assert read["claim_id"] == "8001"
    assert read["spine"]["rollover_type_code"] == "DIRECT_ROLLOVER"
    assert read["named_op"] == "get_rollover_spine"
    write = execute(
        op="write",
        label="write_audit_event",
        params={"run_id": "demo-8001-erisa", "event_json": "{}"},
        catalog_file=catalog,
    )
    assert write["ok"] is True
    assert write["fixture"] is True
    assert write["run_id"] == "demo-8001-erisa"
    assert write["named_op"] == "write_audit_event"
    assert "Impala" in write["note"]


def test_unknown_package_name_is_not_an_allow_list(tmp_path: Path):
    catalog = tmp_path / "catalog"
    catalog.mkdir()
    (catalog / "catalog.yaml").write_text(
        "version: 1\npackage: other\ndatabase: demo\nreads: {}\nwrites: {}\n",
        encoding="utf-8",
    )
    result = execute(op="list", catalog_file=catalog / "catalog.yaml")
    assert result.get("ok") is not False
    assert result["database"] == "demo"


def test_pack_catalog_handlers_are_declared():
    dist = load_catalog(ROOT / "packs" / "retirement_distributions" / "catalog" / "catalog.yaml")
    assert dist["package"] == "finserv"
    assert dist["database"] == "retirement_distributions"
    assert "handlers/handlers.py" in dist["handlers"]
    uw = load_catalog(ROOT / "packs" / "underwriting" / "catalog" / "catalog.yaml")
    assert uw["package"] == "underwriting"
    assert "handlers/handlers.py" in uw["handlers"]
    for catalog in (dist, uw):
        for section in ("reads", "writes"):
            for spec in catalog[section].values():
                sources = [key for key in ("handler", "sql", "fixture") if spec.get(key)]
                assert len(sources) == 1
                assert "fixture" not in spec


def test_prepare_sql_accepts_iceberg_base_catalog(monkeypatch):
    monkeypatch.setenv("TRINO_CATALOG", "iceberg-base")
    sql, params = prepare_sql(
        'SELECT 1 FROM "{catalog}"."{schema}".fnol WHERE fnol_id = ${fnol_id}',
        {"database": "car_insurance_claims", "fnol_id": "88"},
    )
    assert '"iceberg-base"."car_insurance_claims".fnol' in sql
    assert params == ["88"]


def test_prepare_sql_rejects_hyphen_space_semicolon_and_quote_in_schema():
    statement = 'SELECT 1 FROM "{catalog}"."{schema}".claim'
    for bad in ("car-insurance", "bad name", "a;b", 'a"b'):
        with pytest.raises(ValueError, match="invalid database"):
            prepare_sql(statement, {"database": bad})


def test_table_identifier_rejects_hyphen_space_semicolon_and_quote():
    assert _IDENT.match("claim")
    for bad in ("bad-table", "bad name", "a;b", 'a"b'):
        assert not _IDENT.match(bad)


def test_render_sql_rejects_a_second_statement():
    try:
        render_sql("SELECT 1; SELECT 2", {"database": "car_insurance_claims"})
    except ValueError as exc:
        assert "one statement" in str(exc)
    else:
        raise AssertionError("expected ValueError")


UW_CATALOG = ROOT / "packs" / "underwriting" / "catalog" / "catalog.yaml"


def test_adjuster_queue_binds_numeric_party_id(monkeypatch):
    monkeypatch.delenv("TRINO_CATALOG", raising=False)
    seen: list[tuple[str, list]] = []

    def query_rows(sql: str, params: list):
        seen.append((sql, params))
        return []

    result = execute(
        op="query",
        label="list_adjuster_open_claims",
        params={"party_id": "4"},
        catalog_file=CATALOG,
        query_rows=query_rows,
    )
    assert result.get("ok") is not False
    sql, params = seen[0]
    assert "r.party_id = CAST(? AS BIGINT)" in sql
    assert "'4'" not in sql
    assert params == [4]
    assert all(isinstance(value, int) for value in params)
    import sqlglot

    parsed = sqlglot.parse(sql, read="trino")
    assert parsed and parsed[0] is not None


@pytest.mark.parametrize("party_id", ["4 OR 1=1", "abc"])
def test_adjuster_queue_rejects_non_numeric_party_id(party_id):
    called: list[str] = []

    def query_rows(sql: str, params: list):
        called.append(sql)
        return []

    result = execute(
        op="query",
        label="list_adjuster_open_claims",
        params={"party_id": party_id},
        catalog_file=CATALOG,
        query_rows=query_rows,
    )
    assert result["ok"] is False
    assert "party_id" in result["error"]
    assert called == []


def test_underwriter_queue_binds_numeric_party_id(monkeypatch):
    monkeypatch.delenv("TRINO_CATALOG", raising=False)
    seen: list[tuple[str, list]] = []

    def query_rows(sql: str, params: list):
        seen.append((sql, params))
        return []

    result = execute(
        op="query",
        label="list_underwriter_open_submissions",
        params={"party_id": "14"},
        catalog_file=UW_CATALOG,
        query_rows=query_rows,
    )
    assert result.get("ok") is not False
    sql, params = seen[0]
    assert "r.party_id = CAST(? AS BIGINT)" in sql
    assert "'14'" not in sql
    assert params == [14]
    import sqlglot

    parsed = sqlglot.parse(sql, read="trino")
    assert parsed and parsed[0] is not None


@pytest.mark.parametrize("party_id", ["4 OR 1=1", "abc"])
def test_underwriter_queue_rejects_non_numeric_party_id(party_id):
    called: list[str] = []

    def query_rows(sql: str, params: list):
        called.append(sql)
        return []

    result = execute(
        op="query",
        label="list_underwriter_open_submissions",
        params={"party_id": party_id},
        catalog_file=UW_CATALOG,
        query_rows=query_rows,
    )
    assert result["ok"] is False
    assert "party_id" in result["error"]
    assert called == []
