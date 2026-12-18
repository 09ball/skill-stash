#!/usr/bin/env python3
"""Manage what is already saved in the library: list, show and remove.

`list` shows saved skills and settings (optionally filtered), `show` prints one
item's catalog record and content, and `remove` deletes an item from the
library after confirmation. Remove never touches installed copies, refuses
while a preset references the item (unless --force), and only ever deletes
paths that stay inside the library directory.
"""

from __future__ import annotations

import argparse
import difflib
import json
import os
import shutil
import sys
from pathlib import Path

sys.dont_write_bytecode = True  # never write .pyc files next to the scripts

import stash_common as common  # noqa: E402

KINDS = ("skill", "setting")
CATALOG_KEYS = {"skill": "skills", "setting": "assets"}
PRESET_KEYS = {"skill": "skills", "setting": "settings"}


class Refused(ValueError):
    """A request that must not be carried out."""


# ---- catalog lookups ------------------------------------------------------


def entries(catalog: dict):
    """Yield (kind, record) for every named saved item, skills first."""
    for kind in KINDS:
        for item in catalog[CATALOG_KEYS[kind]]:
            if isinstance(item.get("name"), str):
                yield kind, item


def pick_entry(catalog: dict, name: str, kind: str | None) -> tuple[str, dict]:
    """The one saved item called name, or Refused when it is missing or ambiguous."""
    hits = [(k, item) for k, item in entries(catalog) if item["name"] == name]
    if kind is not None:
        hits = [hit for hit in hits if hit[0] == kind]
    if not hits:
        known = sorted({item["name"] for _, item in entries(catalog)})
        hint = difflib.get_close_matches(name, known, n=3)
        message = f"no saved {' or '.join(KINDS) if kind is None else kind} named {name!r}"
        if hint:
            message += f"; did you mean: {', '.join(hint)}?"
        raise Refused(message)
    if len(hits) > 1:
        raise Refused(f"{name!r} is both a skill and a setting; pass --kind skill or --kind setting")
    return hits[0]


def saved_path(library: Path, record: dict) -> Path:
    path = record.get("path")
    if not isinstance(path, str) or not path:
        raise Refused(f"catalog entry {record.get('name')!r} has no path")
    return library / path


def presets_using(catalog: dict, kind: str, name: str) -> list[str]:
    key = PRESET_KEYS[kind]
    return [preset["name"] for preset in catalog["presets"] if name in preset.get(key, [])]


# ---- list -----------------------------------------------------------------


def skill_matches(library: Path, record: dict, query: str) -> bool:
    if query in record["name"].lower():
        return True
    try:
        return query in (saved_path(library, record) / "SKILL.md").read_text().lower()
    except (OSError, UnicodeDecodeError):
        return False


def group(catalog: dict, kind: str, query: str, library: Path) -> list[dict]:
    found = []
    for entry_kind, item in entries(catalog):
        if entry_kind != kind:
            continue
        if query and not (skill_matches(library, item, query) if kind == "skill" else query in item["name"].lower()):
            continue
        found.append(item)
    return found


def print_group(label: str, items: list[dict]) -> None:
    print(f"{label} ({len(items)}):")
    if not items:
        return
    width = max(len(item["name"]) for item in items)
    for item in items:
        where = item.get("install_to") or "install location not recorded"
        print(f"  {item['name']:<{width}}  {where}")


def cmd_list(args: argparse.Namespace, library: Path, catalog: dict) -> int:
    query = (args.query or "").strip().lower()
    if args.json:
        data = {
            CATALOG_KEYS[kind]: group(catalog, kind, query, library)
            for kind in KINDS
            if args.kind in (None, kind)
        }
        print(json.dumps(data, indent=2, sort_keys=True))
        return 0
    if not catalog["skills"] and not catalog["assets"]:
        print("No saved skills or settings yet. Save one with: stash-skill PATH")
        return 0
    shown = 0
    for kind, label in (("skill", "Skills"), ("setting", "Settings")):
        if args.kind not in (None, kind):
            continue
        items = group(catalog, kind, query, library)
        if query and not items:
            continue  # a search hides the groups it found nothing in
        print_group(label, items)
        shown += 1
    if query and shown == 0:
        print(f"No saved items match {query!r}.")
    return 0


# ---- show -----------------------------------------------------------------


def cmd_show(args: argparse.Namespace, library: Path, catalog: dict) -> int:
    kind, record = pick_entry(catalog, args.name, args.kind)
    path = saved_path(library, record)
    content = ""
    if kind == "skill":
        try:
            content = (path / "SKILL.md").read_text()
        except (OSError, UnicodeDecodeError):
            content = ""
    else:
        try:
            content = path.read_text()
        except (OSError, UnicodeDecodeError):
            content = ""
    if args.json:
        print(json.dumps({"kind": kind, "record": record, "content": content}, indent=2, sort_keys=True))
        return 0
    print(f"{kind}: {record['name']}")
    print(f"  saved at:   {record.get('path')}")
    print(f"  source:     {record.get('source', 'not recorded')}")
    print(f"  install to: {record.get('install_to', 'not recorded')}")
    label = "SKILL.md" if kind == "skill" else "content"
    print(f"--- {label} ---")
    print(content.rstrip("\n") if content else "(content is missing)")
    return 0


# ---- remove ---------------------------------------------------------------


def ensure_inside(library: Path, path: Path) -> Path:
    """The path to delete, once proven to stay strictly inside the library."""
    if path.is_symlink():
        raise Refused(f"saved path is a symlink; refusing to follow it: {path}")
    resolved = path.resolve()
    root = library.resolve()
    if resolved == root or not resolved.is_relative_to(root):
        raise Refused(f"saved path points outside the library: {path} -> {resolved}")
    return path


def cmd_remove(args: argparse.Namespace, library: Path, catalog: dict) -> int:
    kind, record = pick_entry(catalog, args.name, args.kind)
    name = record["name"]
    path = ensure_inside(library, saved_path(library, record))
    users = presets_using(catalog, kind, name)
    if users and not args.force:
        raise Refused(
            f"{kind} {name!r} is used by preset(s): {', '.join(users)}; "
            "remove it from them first, or pass --force"
        )
    exists = os.path.lexists(path)
    if not exists:
        print(f"Note: the saved files for {name!r} are already gone: {path}")
    if args.dry_run:
        print(f"Would remove {kind} {name!r} from the library: {record.get('path')}")
    else:
        if not args.yes:
            answer = input(
                f"Remove {kind} {name!r} from the library? Installed copies are not touched. [y/N] "
            )
            if answer.strip().lower() not in ("y", "yes"):
                print("Nothing removed.")
                return 1
        if exists:
            try:
                if path.is_dir():
                    shutil.rmtree(path)
                else:
                    path.unlink()
            except OSError as error:
                raise Refused(f"could not delete {path}: {error}") from error
        catalog[CATALOG_KEYS[kind]].remove(record)
        try:
            common.write_catalog(library, catalog)
        except OSError as error:
            print(f"Error: files removed but the catalog was not updated: {error}", file=sys.stderr)
            return 1
        print(f"Removed {kind} {name!r} from the library.")
    if users:
        print(f"Preset(s) {', '.join(users)} still reference {name!r}; they will report it missing.")
    return 0


# ---- main -----------------------------------------------------------------


def main() -> int:
    parser = argparse.ArgumentParser(
        prog="stash-skill",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    sub = parser.add_subparsers(dest="command", required=True)

    list_parser = sub.add_parser("list", help="show saved skills and settings")
    list_parser.add_argument("query", nargs="?", default=None,
                             help="only items whose name (or skill text) contains this")
    list_parser.add_argument("--kind", choices=KINDS, help="only skills or only settings")
    list_parser.add_argument("--json", action="store_true", help="print catalog records as JSON")
    common.add_library_argument(list_parser)

    show = sub.add_parser("show", help="print one saved item and its content")
    show.add_argument("name", help="saved item name")
    show.add_argument("--kind", choices=KINDS, help="needed when a skill and a setting share the name")
    show.add_argument("--json", action="store_true", help="print the record and content as JSON")
    common.add_library_argument(show)

    remove = sub.add_parser("remove", help="delete a saved item from the library")
    remove.add_argument("name", help="saved item name")
    remove.add_argument("--kind", choices=KINDS, help="needed when a skill and a setting share the name")
    remove.add_argument("--force", action="store_true", help="remove even while a preset references it")
    remove.add_argument("--yes", action="store_true", help="do not ask for confirmation")
    remove.add_argument("--dry-run", action="store_true", help="show what would be removed and stop")
    common.add_library_argument(remove)

    args = parser.parse_args()
    os.umask(0o077)
    handlers = {"list": cmd_list, "show": cmd_show, "remove": cmd_remove}
    try:
        library = common.resolve_library_dir(args.library_dir)
        catalog = common.load_catalog(library)
        return handlers[args.command](args, library, catalog)
    except Refused as error:
        print(f"Refused: {error}", file=sys.stderr)
        return 1
    except (ValueError, common.CatalogError) as error:
        print(f"Refused: {error}", file=sys.stderr)
        return 1
    except EOFError:
        print("Nothing removed.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
