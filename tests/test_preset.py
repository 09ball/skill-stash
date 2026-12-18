"""Preset management: add/remove/list/show and install with tracked locations."""

import json
import os
import stat
import unittest
from pathlib import Path

from helpers import LAUNCHER, SandboxCase


class PresetTests(SandboxCase):
    def setUp(self) -> None:
        super().setUp()
        self.lib = self.tmp / "lib"
        self.target = self.tmp / "targets" / "claude"

    # ---- helpers ----------------------------------------------------------

    def catalog(self) -> dict:
        return json.loads((self.lib / "catalog.json").read_text())

    def presets_file(self) -> dict:
        return json.loads((self.lib / "presets.json").read_text())

    def save(self, name: str = "alpha") -> None:
        skill = self.make_skill(self.tmp / "src", name)
        if name == "alpha":
            script = skill / "run.sh"
            script.write_text("#!/bin/sh\n")
            script.chmod(0o755)
        run = self.save_skill(str(skill), "--library-dir", str(self.lib))
        self.assertEqual(run.code, 0, run.err)

    def save_settings(self, name: str = "claude-global", content: str = '{"theme": "dark"}\n') -> None:
        live = self.home / ".claude" / "settings.json"
        live.parent.mkdir(parents=True)
        live.write_text(content)
        run = self.import_settings(
            str(live), "--name", name, "--library-dir", str(self.lib)
        )
        self.assertEqual(run.code, 0, run.err)

    def live_settings(self) -> Path:
        return self.home / ".claude" / "settings.json"

    # ---- add ---------------------------------------------------------------

    def test_add_creates_preset_from_saved_members(self):
        self.save("alpha")
        self.save("beta")
        self.save_settings()
        run = self.preset("add", "frontend", "alpha", "beta", "--settings", "claude-global",
                          "--library-dir", str(self.lib))
        self.assertEqual(run.code, 0, run.err)
        stored = self.presets_file()["presets"]
        self.assertEqual(len(stored), 1)
        self.assertEqual(stored[0]["name"], "frontend")
        self.assertEqual(stored[0]["skills"], ["alpha", "beta"])
        self.assertEqual(stored[0]["settings"], ["claude-global"])

    def test_add_extends_existing_preset_and_dedupes(self):
        self.save("alpha")
        self.save("beta")
        self.preset("add", "frontend", "alpha", "--library-dir", str(self.lib))
        run = self.preset("add", "frontend", "alpha", "beta", "--library-dir", str(self.lib))
        self.assertEqual(run.code, 0, run.err)
        stored = self.presets_file()["presets"]
        self.assertEqual(len(stored), 1)
        self.assertEqual(stored[0]["skills"], ["alpha", "beta"])

    def test_add_refuses_unknown_member_and_names_it(self):
        self.save("alpha")
        run = self.preset("add", "frontend", "alpha", "gamma", "--library-dir", str(self.lib))
        self.assertEqual(run.code, 1)
        self.assertIn("gamma", run.err)
        self.assertFalse((self.lib / "presets.json").exists())

    def test_add_refuses_unknown_setting(self):
        self.save("alpha")
        run = self.preset("add", "frontend", "alpha", "--settings", "nope",
                          "--library-dir", str(self.lib))
        self.assertEqual(run.code, 1)
        self.assertIn("nope", run.err)

    def test_add_refuses_preset_without_members(self):
        self.save("alpha")
        run = self.preset("add", "frontend", "--library-dir", str(self.lib))
        self.assertEqual(run.code, 1)
        self.assertIn("nothing to add", run.err)

    def test_add_refuses_unsafe_name(self):
        self.save("alpha")
        run = self.preset("add", "Frontend!", "alpha", "--library-dir", str(self.lib))
        self.assertEqual(run.code, 1)

    # ---- remove -------------------------------------------------------------

    def test_remove_member_keeps_preset(self):
        self.save("alpha")
        self.save("beta")
        self.preset("add", "frontend", "alpha", "beta", "--library-dir", str(self.lib))
        run = self.preset("remove", "frontend", "--skill", "alpha", "--library-dir", str(self.lib))
        self.assertEqual(run.code, 0, run.err)
        stored = self.presets_file()["presets"]
        self.assertEqual(stored[0]["skills"], ["beta"])

    def test_remove_last_member_drops_preset_and_install_records(self):
        self.save("alpha")
        self.preset("add", "frontend", "alpha", "--library-dir", str(self.lib))
        install = self.preset("install", "frontend", "--to", str(self.target),
                              "--library-dir", str(self.lib))
        self.assertEqual(install.code, 0, install.err)
        self.assertTrue(self.catalog()["presets"][0]["installs"])
        run = self.preset("remove", "frontend", "--skill", "alpha", "--library-dir", str(self.lib))
        self.assertEqual(run.code, 0, run.err)
        self.assertEqual(self.presets_file()["presets"], [])
        self.assertEqual(self.catalog()["presets"], [])

    def test_remove_without_flags_drops_whole_preset(self):
        self.save("alpha")
        self.preset("add", "frontend", "alpha", "--library-dir", str(self.lib))
        self.preset("install", "frontend", "--to", str(self.target), "--library-dir", str(self.lib))
        run = self.preset("remove", "frontend", "--library-dir", str(self.lib))
        self.assertEqual(run.code, 0, run.err)
        self.assertEqual(self.presets_file()["presets"], [])
        self.assertEqual(self.catalog()["presets"], [])

    def test_remove_unknown_preset_is_clean(self):
        run = self.preset("remove", "ghost", "--library-dir", str(self.lib))
        self.assertEqual(run.code, 1)
        self.assertIn("no preset named", run.err)

    def test_remove_unknown_member_is_refused(self):
        self.save("alpha")
        self.preset("add", "frontend", "alpha", "--library-dir", str(self.lib))
        run = self.preset("remove", "frontend", "--skill", "ghost", "--library-dir", str(self.lib))
        self.assertEqual(run.code, 1)
        self.assertIn("ghost", run.err)

    # ---- list / show ----------------------------------------------------------

    def test_list_reports_no_presets(self):
        run = self.preset("list", "--library-dir", str(self.lib))
        self.assertEqual(run.code, 0, run.err)
        self.assertIn("No presets yet", run.out)

    def test_list_shows_members_and_install_locations(self):
        self.save("alpha")
        self.save_settings()
        self.preset("add", "frontend", "alpha", "--settings", "claude-global",
                    "--library-dir", str(self.lib))
        self.preset("install", "frontend", "--to", str(self.target), "--library-dir", str(self.lib))
        run = self.preset("list", "--library-dir", str(self.lib))
        self.assertEqual(run.code, 0, run.err)
        self.assertIn("frontend", run.out)
        self.assertIn("alpha", run.out)
        self.assertIn("claude-global", run.out)
        self.assertIn(str(self.target), run.out)
        self.assertIn(".claude/settings.json", run.out)

    def test_show_reports_one_preset(self):
        self.save("alpha")
        self.save("beta")
        self.preset("add", "frontend", "alpha", "--library-dir", str(self.lib))
        self.preset("add", "backend", "beta", "--library-dir", str(self.lib))
        run = self.preset("show", "backend", "--library-dir", str(self.lib))
        self.assertEqual(run.code, 0, run.err)
        self.assertIn("backend", run.out)
        self.assertIn("beta", run.out)
        self.assertNotIn("alpha", run.out)

    def test_show_unknown_preset(self):
        run = self.preset("show", "ghost", "--library-dir", str(self.lib))
        self.assertEqual(run.code, 1)
        self.assertIn("no preset named", run.err)

    # ---- install ---------------------------------------------------------------

    def test_install_copies_skills_and_preserves_exec_bit(self):
        self.save("alpha")
        self.preset("add", "frontend", "alpha", "--library-dir", str(self.lib))
        run = self.preset("install", "frontend", "--to", str(self.target),
                          "--library-dir", str(self.lib))
        self.assertEqual(run.code, 0, run.err)
        installed = self.target / "alpha"
        self.assertTrue((installed / "SKILL.md").is_file())
        script = installed / "run.sh"
        self.assertTrue(script.is_file())
        self.assertTrue(script.stat().st_mode & stat.S_IXUSR)
        self.assertEqual(script.read_text(), "#!/bin/sh\n")

    def test_install_settings_refresh_their_own_live_path(self):
        self.save_settings()
        self.preset("add", "env", "--settings", "claude-global", "--library-dir", str(self.lib))
        live = self.live_settings()
        live.write_text('{"theme": "stale"}\n')  # user edited the live file
        run = self.preset("install", "env", "--to", str(self.target), "--library-dir", str(self.lib))
        self.assertEqual(run.code, 0, run.err)
        self.assertEqual(live.read_text(), '{"theme": "dark"}\n')
        entry = self.catalog()["presets"][0]
        self.assertNotIn("skills_to", entry["installs"][0])
        self.assertEqual(entry["installs"][0]["settings"], ["~/.claude/settings.json"])

    def test_install_setting_from_a_different_source_needs_force(self):
        self.save_settings()
        catalog = self.catalog()
        for item in catalog["assets"]:
            item["source"] = "/somewhere/else/settings.json"
        (self.lib / "catalog.json").write_text(json.dumps(catalog))
        self.preset("add", "env", "--settings", "claude-global", "--library-dir", str(self.lib))
        run = self.preset("install", "env", "--to", str(self.target), "--library-dir", str(self.lib))
        self.assertEqual(run.code, 1)
        self.assertIn(".claude/settings.json", run.err)
        forced = self.preset("install", "env", "--to", str(self.target), "--force",
                             "--library-dir", str(self.lib))
        self.assertEqual(forced.code, 0, forced.err)

    def test_install_missing_members_are_all_listed_and_nothing_is_written(self):
        self.save("alpha")
        self.save_settings()
        self.preset("add", "frontend", "alpha", "--library-dir", str(self.lib))
        data = self.presets_file()
        data["presets"][0]["skills"].append("gamma")
        data["presets"][0]["settings"].append("gone")
        (self.lib / "presets.json").write_text(json.dumps(data))
        run = self.preset("install", "frontend", "--to", str(self.target),
                          "--library-dir", str(self.lib))
        self.assertEqual(run.code, 1)
        self.assertIn("skill: gamma", run.err)
        self.assertIn("setting: gone", run.err)
        self.assertFalse(self.target.exists())

    def test_install_skill_destination_exists_is_refused_then_forced(self):
        self.save("alpha")
        self.preset("add", "frontend", "alpha", "--library-dir", str(self.lib))
        self.preset("install", "frontend", "--to", str(self.target), "--library-dir", str(self.lib))
        (self.target / "alpha" / "SKILL.md").write_text("# edited\n")
        run = self.preset("install", "frontend", "--to", str(self.target),
                          "--library-dir", str(self.lib))
        self.assertEqual(run.code, 1)
        self.assertIn("skill:", run.err)
        forced = self.preset("install", "frontend", "--to", str(self.target), "--force",
                             "--library-dir", str(self.lib))
        self.assertEqual(forced.code, 0, forced.err)
        self.assertEqual((self.target / "alpha" / "SKILL.md").read_text(), "# Demo\n")

    def test_install_records_ledger_and_dedupes_same_location(self):
        self.save("alpha")
        self.preset("add", "frontend", "alpha", "--library-dir", str(self.lib))
        self.preset("install", "frontend", "--to", str(self.target), "--library-dir", str(self.lib))
        self.preset("install", "frontend", "--to", str(self.target), "--library-dir", str(self.lib))
        installs = self.catalog()["presets"][0]["installs"]
        self.assertEqual(len(installs), 1)
        other = self.tmp / "targets" / "agents"
        self.preset("install", "frontend", "--to", str(other), "--library-dir", str(self.lib))
        installs = self.catalog()["presets"][0]["installs"]
        self.assertEqual(len(installs), 2)
        self.assertEqual(installs[1]["skills_to"], str(other))

    def test_install_unknown_preset(self):
        run = self.preset("install", "ghost", "--to", str(self.target), "--library-dir", str(self.lib))
        self.assertEqual(run.code, 1)
        self.assertIn("no preset named", run.err)

    def test_install_target_that_is_a_file_is_refused(self):
        self.save("alpha")
        self.preset("add", "frontend", "alpha", "--library-dir", str(self.lib))
        self.target.parent.mkdir(parents=True)
        self.target.write_text("not a directory")
        run = self.preset("install", "frontend", "--to", str(self.target),
                          "--library-dir", str(self.lib))
        self.assertEqual(run.code, 1)
        self.assertIn("not a directory", run.err)

    def test_invalid_presets_file_is_refused_cleanly(self):
        self.save("alpha")
        self.preset("add", "frontend", "alpha", "--library-dir", str(self.lib))
        (self.lib / "presets.json").write_text("{not json")
        run = self.preset("list", "--library-dir", str(self.lib))
        self.assertEqual(run.code, 1)
        self.assertIn("invalid presets", run.err)

    def test_help(self):
        run = self.preset("--help")
        self.assertEqual(run.code, 0)
        self.assertIn("stash-skill preset", run.out)


class PresetLauncherTests(SandboxCase):
    def test_preset_subcommand_through_launcher(self):
        skill = self.make_skill(self.tmp / "src")
        save = self.run_cmd([str(LAUNCHER), str(skill), "--library-dir", str(self.tmp / "lib")])
        self.assertEqual(save.code, 0, save.err)
        added = self.run_cmd(
            [str(LAUNCHER), "preset", "add", "frontend", "demo-skill",
             "--library-dir", str(self.tmp / "lib")]
        )
        self.assertEqual(added.code, 0, added.err)
        install = self.run_cmd(
            [str(LAUNCHER), "preset", "install", "frontend",
             "--to", str(self.tmp / "dest"), "--library-dir", str(self.tmp / "lib")]
        )
        self.assertEqual(install.code, 0, install.err)
        self.assertTrue((self.tmp / "dest" / "demo-skill" / "SKILL.md").is_file())


if __name__ == "__main__":
    unittest.main()