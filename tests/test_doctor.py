"""doctor: read-only checks of the library and installation."""

import json
import os
import sys
import unittest

from helpers import DOCTOR, LAUNCHER, SandboxCase


class DoctorTests(SandboxCase):
    def setUp(self) -> None:
        super().setUp()
        self.lib = self.tmp / "lib"

    # ---- helpers ----------------------------------------------------------

    def doctor(self, *args: str):
        return self.run_cmd([sys.executable, str(DOCTOR), "--library-dir", str(self.lib), *args])

    def stash_skill(self, name: str = "alpha") -> None:
        skill = self.make_skill(self.tmp / "src", name)
        run = self.save_skill(str(skill), "--library-dir", str(self.lib))
        self.assertEqual(run.code, 0, run.err)

    def stash_settings(self, name: str = "claude-global") -> None:
        live = self.home / ".claude" / "settings.json"
        live.parent.mkdir(parents=True)
        live.write_text('{"theme": "dark"}\n')
        run = self.import_settings(str(live), "--name", name, "--library-dir", str(self.lib))
        self.assertEqual(run.code, 0, run.err)

    def catalog_path(self):
        return self.lib / "catalog.json"

    def catalog(self) -> dict:
        return json.loads(self.catalog_path().read_text())

    def write_catalog(self, data: dict) -> None:
        self.lib.mkdir(exist_ok=True)
        self.catalog_path().write_text(json.dumps(data))

    # ---- healthy ----------------------------------------------------------

    def test_healthy_library(self):
        self.stash_skill()
        self.stash_settings()
        run = self.preset("add", "env", "alpha", "--settings", "claude-global",
                          "--library-dir", str(self.lib))
        self.assertEqual(run.code, 0, run.err)
        report = self.doctor()
        self.assertEqual(report.code, 0, report.out + report.err)
        self.assertIn("0 error(s)", report.out)
        self.assertIn("saved skill(s) are complete", report.out)
        self.assertIn("preset(s) checked", report.out)

    def test_no_library_yet(self):
        run = self.doctor()
        self.assertEqual(run.code, 0, run.err)
        self.assertIn("nothing to check", run.out)

    # ---- errors -----------------------------------------------------------

    def test_missing_skill_files(self):
        self.stash_skill()
        os.rename(self.lib / "skills" / "alpha", self.tmp / "moved")
        run = self.doctor()
        self.assertEqual(run.code, 1)
        self.assertIn("skill 'alpha': saved files are missing", run.out)

    def test_missing_skill_md(self):
        self.stash_skill()
        (self.lib / "skills" / "alpha" / "SKILL.md").unlink()
        run = self.doctor()
        self.assertEqual(run.code, 1)
        self.assertIn("has no SKILL.md", run.out)

    def test_symlinked_saved_path(self):
        outside = self.tmp / "outside"
        outside.mkdir()
        (outside / "SKILL.md").write_text("# x\n")
        self.lib.mkdir()
        (self.lib / "skills").mkdir()
        os.symlink(outside, self.lib / "skills" / "link")
        self.write_catalog({"skills": [{"name": "link", "path": "skills/link"}], "assets": [], "presets": []})
        run = self.doctor()
        self.assertEqual(run.code, 1)
        self.assertIn("is a symlink", run.out)

    def test_catalog_path_outside_library(self):
        outside = self.tmp / "outside"
        outside.mkdir()
        (outside / "SKILL.md").write_text("# x\n")
        self.write_catalog({"skills": [{"name": "evil", "path": "../outside"}], "assets": [], "presets": []})
        run = self.doctor()
        self.assertEqual(run.code, 1)
        self.assertIn("outside the library", run.out)

    def test_preset_referencing_vanished_member(self):
        self.stash_skill()
        self.preset("add", "frontend", "alpha", "--library-dir", str(self.lib))
        catalog = self.catalog()
        catalog["skills"] = []
        self.write_catalog(catalog)
        run = self.doctor()
        self.assertEqual(run.code, 1)
        self.assertIn("preset 'frontend' references a missing skill: 'alpha'", run.out)

    def test_duplicate_names(self):
        self.stash_skill()
        catalog = self.catalog()
        catalog["skills"].append(dict(catalog["skills"][0]))
        self.write_catalog(catalog)
        run = self.doctor()
        self.assertEqual(run.code, 1)
        self.assertIn("duplicate skill name", run.out)

    def test_invalid_catalog(self):
        self.lib.mkdir()
        self.catalog_path().write_text("not json")
        run = self.doctor()
        self.assertEqual(run.code, 1)
        self.assertIn("invalid catalog", run.out)

    # ---- info and warnings ------------------------------------------------

    def test_same_name_as_skill_and_setting_is_info_only(self):
        self.stash_skill("same")
        self.stash_settings("same")
        run = self.doctor()
        self.assertEqual(run.code, 0, run.out + run.err)
        self.assertIn("both a skill and a setting", run.out)

    def test_invalid_settings_json_warns_but_passes(self):
        self.stash_settings()
        (self.lib / "config" / "claude-global.json").write_text("{broken")
        run = self.doctor()
        self.assertEqual(run.code, 0, run.out)
        self.assertIn("is not valid JSON", run.out)
        self.assertIn("1 warning(s)", run.out)

    def test_loose_permissions_warn(self):
        self.stash_settings()
        os.chmod(self.lib / "config" / "claude-global.json", 0o644)
        run = self.doctor()
        self.assertEqual(run.code, 0, run.out)
        self.assertIn("readable by group/others", run.out)

    def test_dangling_install_link_warns(self):
        bin_dir = self.home / ".local" / "bin"
        bin_dir.mkdir(parents=True)
        os.symlink(self.tmp / "gone" / "stash-skill", bin_dir / "stash-skill")
        run = self.doctor()
        self.assertEqual(run.code, 0, run.out)
        self.assertIn("points at a missing launcher", run.out)

    def test_json_output(self):
        self.stash_skill()
        run = self.doctor("--json")
        self.assertEqual(run.code, 0, run.err)
        data = json.loads(run.out)
        self.assertEqual(sorted(data), ["errors", "info", "ok", "warnings"])
        self.assertEqual(data["errors"], [])
        self.assertTrue(any("skill" in line for line in data["ok"]))

    # ---- launcher ---------------------------------------------------------

    def test_launcher_dispatches_doctor(self):
        run = self.run_cmd([str(LAUNCHER), "doctor", "--library-dir", str(self.lib)])
        self.assertEqual(run.code, 0, run.err)


if __name__ == "__main__":
    unittest.main()
