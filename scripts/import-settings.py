#!/usr/bin/env python3
"""Save AI tool settings files (JSON) into your skill stash.

You choose the files: pass one or more JSON settings files. Each is checked
for credentials (best-effort) and, if it passes, copied to
<library>/config/<name>.json and recorded in the catalog. Live config files
are never modified.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

sys.dont_write_bytecode = True  # never write .pyc files next to the scripts

import stash_common as common  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(
        prog="stash-skill import-settings",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("sources", nargs="+", metavar="FILE", help="JSON settings file to save")
    parser.add_argument(
        "--name",
        help="name to save a single file under (default: derived from its file name)",
    )
    common.add_library_argument(parser)
    parser.add_argument(
        "--force",
        action="store_true",
        help="replace a saved file that came from a different source",
    )
    args = parser.parse_args()
    os.umask(0o077)  # everything we create is private to the user

    if args.name is not None:
        if len(args.sources) != 1:
            parser.error("--name can only be used with a single FILE")
        if not common.SAFE_NAME.fullmatch(args.name):
            parser.error("--name must match [a-z0-9][a-z0-9._-]*")

    try:
        library = common.resolve_library_dir(args.library_dir)
        catalog = common.load_catalog(library)
    except (ValueError, common.CatalogError) as error:
        print(f"Refused: {error}", file=sys.stderr)
        return 1
    assets = catalog["assets"]

    # Inspect everything before any destination is changed.
    planned: list[tuple[Path, Path, bytes, dict]] = []
    used_names: dict[str, Path] = {}
    for raw in args.sources:
        source = Path(os.path.abspath(Path(raw).expanduser()))
        if not source.exists() and not source.is_symlink():
            print(f"Refused: not found: {source}", file=sys.stderr)
            return 1
        if source.is_symlink() or not source.is_file():
            print(f"Refused (not a regular file; pass the real path): {source}", file=sys.stderr)
            return 1

        name = args.name or common.sanitize_name(source.stem)
        if not name or not common.SAFE_NAME.fullmatch(name):
            print(f"Refused {source}: cannot derive a safe name; use --name", file=sys.stderr)
            return 1
        if name in used_names:
            print(
                f"Refused: {source} and {used_names[name]} would both be saved as "
                f"{name!r}; import them separately with --name",
                file=sys.stderr,
            )
            return 1
        used_names[name] = source

        try:
            data = source.read_bytes()
            parsed = json.loads(data)
            if not isinstance(parsed, dict):
                raise common.Unsafe("top-level JSON value must be an object")
            common.inspect_json_value(parsed)
            if common.INLINE_SECRET_BYTES.search(data):
                raise common.Unsafe("possible inline credential")
        except (OSError, UnicodeDecodeError, json.JSONDecodeError, RecursionError) as error:
            print(f"Refused {source}: invalid or unreadable JSON ({error})", file=sys.stderr)
            return 1
        except common.Unsafe as error:
            print(f"Refused {source}: {error}; file was not copied", file=sys.stderr)
            return 1

        config_dir = library / "config"
        destination = config_dir / f"{name}.json"
        if config_dir.exists() and not config_dir.is_dir():
            print(f"Refused: {config_dir} exists and is not a directory", file=sys.stderr)
            return 1
        if os.path.lexists(destination) and (
            destination.is_symlink() or not destination.is_file()
        ):
            print(
                f"Refused: {destination} exists and is not a regular file",
                file=sys.stderr,
            )
            return 1
        record = {
            "name": name,
            "path": f"config/{name}.json",
            "source": common.tilde(source),
            "install_to": common.tilde(source),
        }
        previous = [item for item in assets if item.get("path") == record["path"]]
        if destination.exists() and not args.force:
            if not previous or any(item.get("source") != record["source"] for item in previous):
                print(
                    f"Refused: {destination} already exists and was not saved from "
                    f"{record['source']}; use --force to replace it",
                    file=sys.stderr,
                )
                return 1
        planned.append((source, destination, data, record))

    failed = False
    saved = 0
    for source, destination, data, record in planned:
        try:
            common.write_private_file(destination, data)
        except OSError as error:
            print(f"Error: could not write {destination}: {error}", file=sys.stderr)
            failed = True
            break
        assets[:] = [item for item in assets if item.get("path") != record["path"]]
        assets.append(record)
        saved += 1
        print(f"Imported: {source} -> {destination}")

    # Record whatever was saved, even if a later file failed.
    if saved:
        try:
            common.write_catalog(library, catalog)
        except OSError as error:
            print(f"Error: could not update catalog: {error}", file=sys.stderr)
            return 1
    if failed:
        return 1
    print("Review saved files before sharing them; secret scanning is best-effort.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
