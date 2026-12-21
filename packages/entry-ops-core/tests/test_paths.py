from entry_ops_core.entry import resolve_pack
from entry_ops_core.paths import (
    default_ontology_path,
    default_playbook_path,
)


def test_repo_assets_exist():
    assert default_ontology_path().is_file()
    assert default_ontology_path().name == "claims.json"
    assert default_playbook_path().is_file()


def test_resolve_underwriting_pack_without_claims(tmp_path, monkeypatch):
    tool = tmp_path / "entry-ops-mcp"
    pack = tool / "packs" / "underwriting"
    pack.mkdir(parents=True)
    (pack / "pack.yaml").write_text("id: underwriting\n", encoding="utf-8")
    nested = tool / "vendor" / "entry-ops-core" / "src" / "entry_ops_core"
    nested.mkdir(parents=True)
    monkeypatch.delenv("ENTRY_PACKS_ROOT", raising=False)
    monkeypatch.setattr("entry_ops_core.paths.PACKAGE_DIR", nested)
    assert resolve_pack("underwriting") == pack.resolve()
