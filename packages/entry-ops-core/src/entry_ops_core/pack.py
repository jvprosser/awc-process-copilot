"""Load a domain pack (pack.yaml) from WORKFLOW_DATA / PACK_ROOT."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml


@dataclass(frozen=True)
class Pack:
    id: str
    root: Path
    case_id_param: str = "claim_id"
    schema: str = "ontology/claims.json"
    playbook: str = "playbook/playbook.yaml"
    exemplars: str = "exemplars.yaml"
    entry_type: str = ""
    intake: dict[str, Any] = field(default_factory=dict)
    graph: dict[str, Any] = field(default_factory=dict)
    catalog: dict[str, Any] = field(default_factory=dict)
    cosine_labels: tuple[str, ...] = ()
    raw: dict[str, Any] = field(default_factory=dict)

    def path(self, rel: str) -> Path:
        return (self.root / rel).resolve()

    @property
    def schema_path(self) -> Path:
        return self.path(self.schema)

    @property
    def ontology_path(self) -> Path:
        return self.schema_path

    @property
    def playbook_path(self) -> Path:
        return self.path(self.playbook)

    @property
    def exemplars_path(self) -> Path:
        return self.path(self.exemplars)


def _string_list(value: Any, label: str) -> list[str]:
    if value in (None, ""):
        return []
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise ValueError(f"{label} must be a list of strings")
    return [str(item) for item in value]


def _validate_graph(graph: Any) -> dict[str, Any]:
    if graph in (None, ""):
        return {}
    if not isinstance(graph, dict):
        raise ValueError("graph must be a mapping")
    builder = graph.get("builder")
    if builder not in (None, "", "generic"):
        raise ValueError(f"unsupported builder {builder}")
    literals = _string_list(graph.get("literals"), "graph.literals") if "literals" in graph else []
    booleans = _string_list(graph.get("booleans"), "graph.booleans") if "booleans" in graph else []
    optional = (
        _string_list(graph.get("optional_booleans"), "graph.optional_booleans")
        if "optional_booleans" in graph
        else []
    )
    if set(literals) & set(booleans) or set(literals) & set(optional) or set(booleans) & set(optional):
        raise ValueError("graph.literals, graph.booleans, and graph.optional_booleans must be disjoint")
    if "id_aliases" in graph:
        _string_list(graph.get("id_aliases"), "graph.id_aliases")
    if "exclude_keys" in graph:
        _string_list(graph.get("exclude_keys"), "graph.exclude_keys")
    fallbacks = graph.get("source_fallbacks")
    if fallbacks not in (None, ""):
        if not isinstance(fallbacks, list):
            raise ValueError("graph.source_fallbacks must be a list")
        for entry in fallbacks:
            if not isinstance(entry, dict) or not str(entry.get("name") or "").strip():
                raise ValueError("graph.source_fallbacks entries need a name")
            paths = entry.get("from")
            if not isinstance(paths, list) or not paths or not all(isinstance(item, str) for item in paths):
                raise ValueError("graph.source_fallbacks from must be a non-empty string list")
            if str(entry.get("coerce") or "") not in {"id_str", "optional_bool"}:
                raise ValueError("graph.source_fallbacks coerce must be id_str or optional_bool")
    derived = graph.get("derived_cel")
    if derived not in (None, ""):
        if not isinstance(derived, list):
            raise ValueError("graph.derived_cel must be a list")
        for entry in derived:
            if not isinstance(entry, dict) or not str(entry.get("name") or "").strip():
                raise ValueError("graph.derived_cel entries need a name")
            if not str(entry.get("cel") or "").strip():
                raise ValueError("graph.derived_cel entries need cel")
    invariants = graph.get("invariants")
    if invariants not in (None, ""):
        if not isinstance(invariants, list):
            raise ValueError("graph.invariants must be a list")
        for entry in invariants:
            if not isinstance(entry, dict) or not str(entry.get("id") or "").strip():
                raise ValueError("graph.invariants entries need an id")
            if not str(entry.get("cel") or "").strip():
                raise ValueError("graph.invariants entries need cel")
    return dict(graph)


def load_pack(root: str | Path) -> Pack:
    root_path = Path(root).expanduser().resolve()
    pack_file = root_path / "pack.yaml"
    if not pack_file.is_file():
        raise FileNotFoundError(f"pack.yaml not found under {root_path}")
    raw = yaml.safe_load(pack_file.read_text(encoding="utf-8")) or {}
    graph = _validate_graph(raw.get("graph") or {})
    return Pack(
        id=str(raw.get("id") or root_path.name),
        root=root_path,
        case_id_param=str(raw.get("case_id_param") or "claim_id"),
        schema=str(
            raw.get("schema")
            or raw.get("ontology")
            or "ontology/claims.json"
        ),
        playbook=str(raw.get("playbook") or "playbook/playbook.yaml"),
        exemplars=str(raw.get("exemplars") or "exemplars.yaml"),
        entry_type=str(raw.get("entry_type") or ""),
        intake=dict(raw.get("intake") or {}),
        graph=graph,
        catalog=dict(raw.get("catalog") or {}),
        cosine_labels=tuple(raw.get("cosine_labels") or ()),
        raw=raw,
    )


def is_pack_root(candidate: Path) -> bool:
    return (candidate / "pack.yaml").is_file()


def is_legacy_claims_root(candidate: Path) -> bool:
    playbook = (candidate / "playbook" / "playbook.yaml").is_file()
    schema = (candidate / "ontology" / "claims.json").is_file()
    return playbook and schema
