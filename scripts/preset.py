#!/usr/bin/env python3
"""Manage presets: named selections of saved skills and settings files.

A preset references members by catalog name; the library stays the source of
truth. Preset definitions and their install records live together in
catalog.json. `preset install` copies each saved skill into a target directory
and each setting back to its recorded live path. Before writing anything it
checks that every member (and its saved content) resolved and every destination
was free or --force was given. If a write still fails partway through, what
already landed is recorded in the ledger and the command exits non-zero.
"""

from __future__ import annotations

import argparse
import os
import shutil
import sys
import tempfile
from pathlib import Path

sys.dont_write_bytecode = True  # never write .pyc files next to the scripts

import stash_common as common  # noqa: E402


def find_preset(catalog: dict, name: str) -> dict | None:
    for item in catalog["presets"]:
        if item.get("name") == name:
            return item
    return None


def remove_entry(catalog: dict, entry: dict) -> None:
    """Remove a preset entry by identity (dict equality could match another)."""
    for index, item in enumerate(catalog["presets"]):
        if item is entry:
            del catalog["presets"][index]
            return


def member_records(catalog: dict) -> tuple[dict, dict]:
    """Name -> record maps for saved skills and saved settings."""
    skills = {item["name"]: item for item in catalog["skills"] if isinstance(item.get("name"), str)}
    assets = {item["name"]: item for item in catalog["assets"] if isinstance(item.get("name"), str)}
    return skills, assets


def describe(preset: dict) -> str:
    skills = preset.get("skills", [])
    settings = preset.get("settings", [])
    return (
        f"{preset['name']}: {len(skills)} skills ({', '.join(skills)}), "
        f"{len(settings)} settings ({', '.join(settings)})"
    )


def print_installs(installs: list) -> None:
    for install in installs:
        parts = []
        if install.get("skills_to"):
            parts.append(f"skills at {install['skills_to']}")
        if install.get("settings"):
            parts.append(f"settings at {', '.join(install['settings'])}")
        print(f"  installed: {', '.join(parts) if parts else 'nothing recorded'}")


def record_install(catalog: dict, name: str, skills_to: str | None, settings: list[str]) -> None:
    """Record an install: one entry per skills location, settings merged in."""
    entry = find_preset(catalog, name)
    if entry is None:
        entry = {"name": name, "skills": [], "settings": [], "installs": []}
        catalog["presets"].append(entry)
    installs = entry.setdefault("installs", [])

    if skills_to is not None:
        # A partial re-install must not add a second record for a location that
        # is already on the ledger. Keep the union of settings that landed.
        existing = next(
            (item for item in installs if item.get("skills_to") == skills_to), None
        )
        if existing is not None:
            merged = list(existing.get("settings", []))
            merged.extend(setting for setting in settings if setting not in merged)
            existing["settings"] = merged
            return
        installs.append({"skills_to": skills_to, "settings": list(settings)})
        return

    # Settings-only install: no skills destination to key on, so dedupe on the
    # settings themselves.
    key = tuple(settings)
    if not any(
        item.get("skills_to") is None and tuple(item.get("settings", [])) == key
        for item in installs
    ):
        installs.append({"settings": list(settings)})


def copy_skill(source: Path, staging: Path) -> None:
    """Copy a saved skill directory into a staging directory (exec bits kept)."""
    # os.walk() is silent on a missing directory; without this guard a deleted
    # saved skill would be staged as an empty box and reported as installed.
    if not source.is_dir() or not (source / "SKILL.md").is_file():
        raise ValueError(f"saved skill is missing or incomplete: {source}")
    for current, dirnames, filenames in os.walk(source):
        here = Path(current)
        for dirname in dirnames:
            path = here / dirname
            if path.is_symlink():
                raise ValueError(f"symlink is not copied: {path.relative_to(source)}")
        for filename in filenames:
            path = here / filename
            relative = path.relative_to(source)
            if path.is_symlink() or not path.is_file():
                raise ValueError(f"not a regular file: {relative}")
            target = staging / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(path.read_bytes())
            target.chmod(0o700 if path.stat().st_mode & 0o111 else 0o600)


def remove_existing(path: Path) -> None:
    """Delete a destination that --force is replacing."""
    if path.is_symlink() or not path.is_dir():
        path.unlink()
    else:
        shutil.rmtree(path)


# ---------------------------------------------------------------- subcommands


def cmd_add(args: argparse.Namespace) -> int:
    if not common.SAFE_NAME.fullmatch(args.name):
        print(f"Refused: preset name must match [a-z0-9][a-z0-9._-]*: {args.name!r}", file=sys.stderr)
        return 1
    skills = list(dict.fromkeys(args.skills))
    settings = list(dict.fromkeys(args.settings))
    if not skills and not settings:
        print(f"Refused: nothing to add to {args.name!r}; pass skills or --settings NAME", file=sys.stderr)
        return 1
    try:
        library = common.resolve_library_dir(args.library_dir)
        catalog = common.load_catalog(library)
    except (ValueError, common.CatalogError) as error:
        print(f"Refused: {error}", file=sys.stderr)
        return 1
    skill_records, asset_records = member_records(catalog)
    missing_skill = [name for name in skills if name not in skill_records]
    missing_setting = [name for name in settings if name not in asset_records]
    if missing_skill or missing_setting:
        problems = [f"  skill: {name}" for name in missing_skill] + [
            f"  setting: {name}" for name in missing_setting
        ]
        print(
            "Refused: members not yet saved in the library:\n" + "\n".join(problems),
            file=sys.stderr,
        )
        return 1

    entry = find_preset(catalog, args.name)
    created = entry is None
    if created:
        entry = {"name": args.name, "skills": [], "settings": [], "installs": []}
        catalog["presets"].append(entry)
    entry["skills"] = list(dict.fromkeys(entry.get("skills", []) + skills))
    entry["settings"] = list(dict.fromkeys(entry.get("settings", []) + settings))
    try:
        common.write_catalog(library, catalog)
    except OSError as error:
        print(f"Refused: could not write catalog: {error}", file=sys.stderr)
        return 1
    verb = "Created" if created else "Updated"
    print(f"{verb} preset {args.name}: {len(entry['skills'])} skills, {len(entry['settings'])} settings")
    return 0


def cmd_remove(args: argparse.Namespace) -> int:
    try:
        library = common.resolve_library_dir(args.library_dir)
        catalog = common.load_catalog(library)
    except (ValueError, common.CatalogError) as error:
        print(f"Refused: {error}", file=sys.stderr)
        return 1
    entry = find_preset(catalog, args.name)
    if entry is None:
        print(f"Refused: no preset named {args.name!r}", file=sys.stderr)
        return 1
    drop_skills = list(args.skill or [])
    drop_settings = list(args.setting or [])
    if drop_skills or drop_settings:
        unknown = [
            f"  skill: {name}" for name in drop_skills if name not in entry.get("skills", [])
        ] + [f"  setting: {name}" for name in drop_settings if name not in entry.get("settings", [])]
        if unknown:
            print("Refused: not a member of the preset: \n" + "\n".join(unknown), file=sys.stderr)
            return 1
        entry["skills"] = [m for m in entry.get("skills", []) if m not in drop_skills]
        entry["settings"] = [m for m in entry.get("settings", []) if m not in drop_settings]
    # No member flags, or the last member was removed: drop the whole preset.
    removed_whole = not (drop_skills or drop_settings) or (
        not entry.get("skills") and not entry.get("settings")
    )
    if removed_whole:
        # No members left (or no member flags at all): drop the whole preset,
        # install records included, in the same single catalog write.
        remove_entry(catalog, entry)
    try:
        common.write_catalog(library, catalog)
    except OSError as error:
        print(f"Refused: could not write catalog: {error}", file=sys.stderr)
        return 1
    if removed_whole:
        print(f"Removed preset {args.name} together with its install records")
    else:
        print(
            f"Removed from preset {args.name}: "
            f"{len(entry['skills'])} skills, {len(entry['settings'])} settings remain"
        )
    return 0


def cmd_list(args: argparse.Namespace) -> int:
    try:
        library = common.resolve_library_dir(args.library_dir)
        catalog = common.load_catalog(library)
    except (ValueError, common.CatalogError) as error:
        print(f"Refused: {error}", file=sys.stderr)
        return 1
    if not catalog["presets"]:
        print("No presets yet. Create one with: stash-skill preset add NAME SKILL...")
        return 0
    for preset in sorted(catalog["presets"], key=lambda item: item["name"]):
        print(describe(preset))
        print_installs(preset.get("installs", []))
    return 0


def cmd_show(args: argparse.Namespace) -> int:
    try:
        library = common.resolve_library_dir(args.library_dir)
        catalog = common.load_catalog(library)
    except (ValueError, common.CatalogError) as error:
        print(f"Refused: {error}", file=sys.stderr)
        return 1
    entry = find_preset(catalog, args.name)
    if entry is None:
        print(f"Refused: no preset named {args.name!r}", file=sys.stderr)
        return 1
    print(describe(entry))
    print_installs(entry.get("installs", []))
    return 0


def cmd_install(args: argparse.Namespace) -> int:
    try:
        library = common.resolve_library_dir(args.library_dir)
        catalog = common.load_catalog(library)
    except (ValueError, common.CatalogError) as error:
        print(f"Refused: {error}", file=sys.stderr)
        return 1
    entry = find_preset(catalog, args.name)
    if entry is None:
        print(f"Refused: no preset named {args.name!r}", file=sys.stderr)
        return 1
    skills = entry.get("skills", [])
    settings = entry.get("settings", [])

    # Resolve every member against the catalog before anything is written.
    skill_records, asset_records = member_records(catalog)
    missing = [f"skill: {name}" for name in skills if name not in skill_records] + [
        f"setting: {name}" for name in settings if name not in asset_records
    ]
    # A catalog record is not enough: its saved content may have been deleted.
    # Check that too, so every problem is reported before anything is written.
    for name in skills:
        if name not in skill_records:
            continue
        record = skill_records[name]
        path = record.get("path")
        source = library / path if isinstance(path, str) else None
        if source is None or not source.is_dir() or not (source / "SKILL.md").is_file():
            missing.append(f"skill content: {name}")
    if missing:
        print(
            "Refused: preset references members missing from the library:\n"
            + "\n".join(f"  {line}" for line in missing),
            file=sys.stderr,
        )
        return 1

    target = Path(os.path.abspath(Path(args.to).expanduser()))
    if target.exists() and not target.is_dir():
        print(f"Refused: install target is not a directory: {target}", file=sys.stderr)
        return 1

    setting_dests = {
        name: common.expand_home(
            asset_records[name].get("install_to") or asset_records[name]["path"]
        )
        for name in settings
    }

    # Collect every destination conflict before writing anything. lexists() so
    # a dangling symlink counts too. With --force, whatever exists at a
    # destination is replaced; without it, a settings file that came from this
    # very path refreshes in place (like import-settings) and anything else
    # is refused.
    conflicts: list[str] = []
    for name in skills:
        if not args.force and os.path.lexists(target / name):
            conflicts.append(f"skill: {target / name}")
    for name, dest in setting_dests.items():
        if not args.force and os.path.lexists(dest):
            if dest.is_symlink() or not dest.is_file():
                conflicts.append(f"setting: {dest}")
            elif asset_records[name].get("source") != common.tilde(dest):
                conflicts.append(f"setting: {dest}")
    if conflicts:
        print(
            "Refused: destination already exists (use --force to replace):\n"
            + "\n".join(f"  {line}" for line in dict.fromkeys(conflicts)),
            file=sys.stderr,
        )
        return 1

    # Stage every skill next to the target first; rename only when all copies
    # succeeded, so a copy failure leaves nothing half-installed.
    staged: list[tuple[str, Path]] = []
    try:
        if skills:
            target.mkdir(parents=True, exist_ok=True)
        for name in skills:
            source = library / skill_records[name]["path"]
            box = Path(tempfile.mkdtemp(prefix=f".{name}-", dir=target))
            staged.append((name, box))
            copy_skill(source, box)
    except (ValueError, OSError) as error:
        for _, box in staged:
            shutil.rmtree(box, ignore_errors=True)
        print(f"Refused: could not install skills into {target}: {error}", file=sys.stderr)
        return 1
    except BaseException:
        for _, box in staged:
            shutil.rmtree(box, ignore_errors=True)
        raise

    installed_skills: list[str] = []
    failure: Exception | None = None
    try:
        for name, box in staged:
            dest = target / name
            if os.path.lexists(dest):
                remove_existing(dest)
            os.rename(box, dest)
            installed_skills.append(name)
    except OSError as error:
        failure = error
    for _, box in staged:
        if box.exists():
            shutil.rmtree(box, ignore_errors=True)

    # Settings go back to their recorded live paths.
    installed_settings: list[str] = []
    try:
        for name in settings:
            dest = setting_dests[name]
            if os.path.lexists(dest) and args.force:
                remove_existing(dest)
            dest.parent.mkdir(parents=True, exist_ok=True)
            common.write_private_file(
                dest, (library / asset_records[name]["path"]).read_bytes()
            )
            installed_settings.append(common.tilde(dest))
    except OSError as error:
        if failure is None:
            failure = error

    # Record whatever landed, even if a later step failed, so the ledger never
    # silently omits a partially installed preset.
    if installed_skills or installed_settings:
        record_install(
            catalog,
            args.name,
            common.tilde(target) if installed_skills else None,
            installed_settings,
        )
        try:
            common.write_catalog(library, catalog)
        except OSError as error:
            print(f"Error: could not update catalog: {error}", file=sys.stderr)

    if failure is not None:
        if installed_skills:
            print(f"Installed {len(installed_skills)} skills into {target}")
        print(f"Error: {failure}", file=sys.stderr)
        return 1

    if skills:
        print(f"Installed {len(skills)} skills into {target}")
    if settings:
        print(f"Installed {len(settings)} settings: {', '.join(installed_settings)}")
    print(f"Preset {args.name!r} recorded as installed")
    print("Review saved files before sharing them; secret scanning is best-effort.")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(
        prog="stash-skill preset",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    sub = parser.add_subparsers(dest="command", required=True)

    add = sub.add_parser("add", help="create or extend a preset")
    add.add_argument("name", help="preset name to create or extend")
    add.add_argument("skills", nargs="*", metavar="SKILL", help="saved skill names to include")
    add.add_argument("--settings", action="append", default=[], metavar="NAME",
                      help="saved settings file to include (repeatable)")
    common.add_library_argument(add)

    remove = sub.add_parser("remove", help="drop members or the whole preset")
    remove.add_argument("name", help="preset name")
    remove.add_argument("--skill", action="append", default=[], metavar="NAME",
                        help="skill member to drop (repeatable)")
    remove.add_argument("--setting", action="append", default=[], metavar="NAME",
                        help="settings member to drop (repeatable)")
    common.add_library_argument(remove)

    list_parser = sub.add_parser("list", help="show presets and where they are installed")
    common.add_library_argument(list_parser)

    show = sub.add_parser("show", help="show one preset in detail")
    show.add_argument("name", help="preset name")
    common.add_library_argument(show)

    install = sub.add_parser("install", help="install a preset's skills and settings")
    install.add_argument("name", help="preset name to install")
    install.add_argument("--to", required=True, metavar="DIR",
                          help="directory to install skills into (e.g. ~/.claude/skills)")
    install.add_argument("--force", action="store_true",
                          help="replace whatever already exists at every destination")
    common.add_library_argument(install)

    args = parser.parse_args()
    os.umask(0o077)

    handlers = {
        "add": cmd_add,
        "remove": cmd_remove,
        "list": cmd_list,
        "show": cmd_show,
        "install": cmd_install,
    }
    return handlers[args.command](args)


if __name__ == "__main__":
    raise SystemExit(main())
