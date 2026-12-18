"""Managing saved items: list, show and remove."""

import json
import os
import unittest

from helpers import LAUNCHER, SandboxCase


class LibraryTests(SandboxCase):
    def setUp(self) -> None:
        super().setUp()
        self.lib = self.tmp / "lib"

    # ---- helpers ----------------------------------------------------------

    def catalog(self) -> dict:
        return json.loads((self.lib / "catalog.json").read_text())

    def stash_skill(self, name: str = "alpha", body: str = "# Alpha\nUseful alpha skill.\n") -> None:
        skill = self.make_skill(self.tmp / "src", name, body)
        run = self.save_skill(str(skill), "--library-dir", str(self.lib))
        self.assertEqual(run.code, 0, run.err)

    def stash_settings(self, name: str = "claude-global", content: str = '{"theme": "dark"}\n') -> None:
        live = self.home / ".claude" / "settings.json"
        live.parent.mkdir(parents=True)
        live.write_text(content)
        run = self.import_settings(str(live), "--name", name, "--library-dir", str(self.lib))
        self.assertEqual(run.code, 0, run.err)

    def lib_cmd(self, *args: str, stdin: str | None = None):
        return self.library_cmd(*args, "--library-dir", str(self.lib), stdin=stdin)

    # ---- list -------------------------------------------------------------

    def test_empty_library(self):
        run = self.lib_cmd("list")
        self.assertEqual(run.code, 0, run.err)
        self.assertIn("No saved skills or settings yet", run.out)

    def test_list_groups_and_shows_install_locations(self):
        self.stash_skill("alpha")
        self.stash_skill("beta")
        self.stash_settings()
        run = self.lib_cmd("list")
        self.assertEqual(run.code, 0, run.err)
        self.assertIn("Skills (2):", run.out)
        self.assertIn("Settings (1):", run.out)
        self.assertLess(run.out.index("alpha"), run.out.index("beta"))
        self.assertIn("~/.claude/settings.json", run.out)  # tilde from the temp HOME
        self.assertIn(str(self.tmp / "src" / "alpha"), run.out)  # skill install location

    def test_list_kind_filter(self):
        self.stash_skill()
        self.stash_settings()
        run = self.lib_cmd("list", "--kind", "setting")
        self.assertIn("Settings (1):", run.out)
        self.assertNotIn("Skills", run.out)

    def test_list_query_matches_name_and_skill_text_but_not_settings_content(self):
        self.stash_skill("alpha", "# Alpha\nmentions zebra\n")
        self.stash_skill("beta", "# Beta\n")
        self.stash_settings(content='{"zebra": true}\n')
        by_name = self.lib_cmd("list", "ALP")
        self.assertIn("alpha", by_name.out)
        self.assertNotIn("beta", by_name.out)
        by_text = self.lib_cmd("list", "zebra")
        self.assertIn("Skills (1):", by_text.out)
        self.assertIn("alpha", by_text.out)
        self.assertNotIn("Settings", by_text.out)

    def test_list_json(self):
        self.stash_skill("alpha")
        self.stash_settings()
        run = self.lib_cmd("list", "--json")
        self.assertEqual(run.code, 0, run.err)
        data = json.loads(run.out)
        self.assertEqual([item["name"] for item in data["skills"]], ["alpha"])
        self.assertEqual([item["name"] for item in data["assets"]], ["claude-global"])

    # ---- show -------------------------------------------------------------

    def test_show_skill_prints_record_and_content(self):
        self.stash_skill("alpha", "# Alpha\nDo alpha things.\n")
        run = self.lib_cmd("show", "alpha")
        self.assertEqual(run.code, 0, run.err)
        self.assertIn("skill: alpha", run.out)
        self.assertIn("saved at:   skills/alpha", run.out)
        self.assertIn("--- SKILL.md ---", run.out)
        self.assertIn("Do alpha things.", run.out)

    def test_show_setting_prints_json(self):
        self.stash_settings()
        run = self.lib_cmd("show", "claude-global")
        self.assertEqual(run.code, 0, run.err)
        self.assertIn("setting: claude-global", run.out)
        self.assertIn('"theme": "dark"', run.out)

    def test_show_json(self):
        self.stash_skill()
        data = json.loads(self.lib_cmd("show", "alpha", "--json").out)
        self.assertEqual(data["kind"], "skill")
        self.assertEqual(data["record"]["name"], "alpha")
        self.assertIn("# Alpha", data["content"])

    def test_show_ambiguous_name_needs_kind(self):
        self.stash_skill("same")
        self.stash_settings(name="same")
        run = self.lib_cmd("show", "same")
        self.assertEqual(run.code, 1)
        self.assertIn("--kind", run.err)
        self.assertEqual(self.lib_cmd("show", "same", "--kind", "setting").code, 0)

    def test_show_unknown_name_suggests_close_matches(self):
        self.stash_skill("alpha")
        run = self.lib_cmd("show", "alpa")
        self.assertEqual(run.code, 1)
        self.assertIn("Refused:", run.err)
        self.assertIn("alpha", run.err)

    # ---- remove -----------------------------------------------------------

    def test_remove_declined_keeps_everything(self):
        self.stash_skill()
        run = self.lib_cmd("remove", "alpha", stdin="n\n")
        self.assertEqual(run.code, 1)
        self.assertIn("Nothing removed", run.out)
        self.assertTrue((self.lib / "skills" / "alpha").is_dir())
        self.assertEqual(len(self.catalog()["skills"]), 1)

    def test_remove_confirmed_deletes_files_and_catalog_entry(self):
        self.stash_skill()
        run = self.lib_cmd("remove", "alpha", stdin="y\n")
        self.assertEqual(run.code, 0, run.err)
        self.assertIn("Removed skill 'alpha'", run.out)
        self.assertFalse((self.lib / "skills" / "alpha").exists())
        self.assertEqual(self.catalog()["skills"], [])

    def test_remove_yes_skips_the_prompt(self):
        self.stash_settings()
        run = self.lib_cmd("remove", "claude-global", "--yes")
        self.assertEqual(run.code, 0, run.err)
        self.assertFalse((self.lib / "config" / "claude-global.json").exists())
        self.assertEqual(self.catalog()["assets"], [])

    def test_remove_dry_run_changes_nothing(self):
        self.stash_skill()
        run = self.lib_cmd("remove", "alpha", "--dry-run")
        self.assertEqual(run.code, 0, run.err)
        self.assertIn("Would remove skill 'alpha'", run.out)
        self.assertTrue((self.lib / "skills" / "alpha").is_dir())
        self.assertEqual(len(self.catalog()["skills"]), 1)

    def test_remove_refuses_while_a_preset_uses_it_then_force_removes(self):
        self.stash_skill()
        run = self.preset("add", "frontend", "alpha", "--library-dir", str(self.lib))
        self.assertEqual(run.code, 0, run.err)
        refused = self.lib_cmd("remove", "alpha", "--yes")
        self.assertEqual(refused.code, 1)
        self.assertIn("frontend", refused.err)
        self.assertTrue((self.lib / "skills" / "alpha").is_dir())
        forced = self.lib_cmd("remove", "alpha", "--yes", "--force")
        self.assertEqual(forced.code, 0, forced.err)
        self.assertIn("frontend", forced.out)
        self.assertFalse((self.lib / "skills" / "alpha").exists())
        self.assertEqual(self.catalog()["presets"][0]["skills"], ["alpha"])

    def test_remove_cleans_catalog_when_files_are_gone(self):
        self.stash_skill()
        os.rename(self.lib / "skills" / "alpha", self.tmp / "moved")
        run = self.lib_cmd("remove", "alpha", "--yes")
        self.assertEqual(run.code, 0, run.err)
        self.assertIn("already gone", run.out)
        self.assertEqual(self.catalog()["skills"], [])
        self.assertTrue((self.tmp / "moved" / "SKILL.md").is_file())

    def test_remove_refuses_catalog_path_outside_library(self):
        outside = self.tmp / "outside"
        outside.mkdir()
        (outside / "keep.txt").write_text("keep\n")
        self.lib.mkdir()
        (self.lib / "catalog.json").write_text(json.dumps({
            "skills": [{"name": "evil", "path": "../outside"}],
            "assets": [], "presets": [],
        }))
        run = self.lib_cmd("remove", "evil", "--yes")
        self.assertEqual(run.code, 1)
        self.assertIn("outside the library", run.err)
        self.assertTrue((outside / "keep.txt").is_file())

    def test_remove_refuses_symlink(self):
        outside = self.tmp / "outside"
        outside.mkdir()
        (outside / "keep.txt").write_text("keep\n")
        self.lib.mkdir()
        (self.lib / "skills").mkdir()
        os.symlink(outside, self.lib / "skills" / "link")
        (self.lib / "catalog.json").write_text(json.dumps({
            "skills": [{"name": "link", "path": "skills/link"}],
            "assets": [], "presets": [],
        }))
        run = self.lib_cmd("remove", "link", "--yes")
        self.assertEqual(run.code, 1)
        self.assertIn("symlink", run.err)
        self.assertTrue((outside / "keep.txt").is_file())

    # ---- launcher ---------------------------------------------------------

    def test_launcher_dispatches_library_commands(self):
        self.stash_skill()
        for args in (["list"], ["show", "alpha"]):
            run = self.run_cmd([str(LAUNCHER), *args, "--library-dir", str(self.lib)])
            self.assertEqual(run.code, 0, run.err)
            self.assertIn("alpha", run.out)
        run = self.run_cmd([str(LAUNCHER), "remove", "alpha", "--yes", "--library-dir", str(self.lib)])
        self.assertEqual(run.code, 0, run.err)


if __name__ == "__main__":
    unittest.main()
