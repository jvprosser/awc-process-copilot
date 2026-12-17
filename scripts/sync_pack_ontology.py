"""Sync pack ontology JSON into YAML and SQL. Mode 2 packs are not rewritten."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "packages" / "entry-ops-core" / "src"))

from entry_ops_core.ontology_sync import sync_pack  # noqa: E402


def _packs(selected: str, all_packs: bool) -> list[Path]:
    root = ROOT / "packs"
    if all_packs:
        return sorted(path.parent for path in root.glob("*/pack.yaml"))
    path = root / selected
    if not (path / "pack.yaml").is_file():
        raise SystemExit(f"unknown pack {selected}")
    return [path]


def main() -> None:
    parser = argparse.ArgumentParser(description="Compile ontology JSON into a pack")
    parser.add_argument("--pack", default="")
    parser.add_argument("--all", action="store_true")
    parser.add_argument("--write", action="store_true")
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--init-fixtures", action="store_true")
    args = parser.parse_args()
    if not args.all and not args.pack:
        raise SystemExit("pass --pack or --all")
    drifted = False
    for pack_root in _packs(args.pack, args.all):
        result = sync_pack(pack_root, write=args.write, init_fixtures=args.init_fixtures)
        state = "drift" if result.changed else "ok"
        print(f"{result.pack_id}: {result.mode} {state}")
        if args.check and result.changed:
            drifted = True
    if drifted:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
