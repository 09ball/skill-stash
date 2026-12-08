import json
import os
import shutil
import unittest

from helpers import LAUNCHER, PROJECT, SandboxCase


class LauncherTests(SandboxCase):
    def test_runs_from_outside_project_directory(self):
        skill = self.make_skill(self.tmp / "src")
        run = self.run_cmd([str(LAUNCHER), str(skill)])
        self.assertEqual(run.code, 0, run.err)
        self.assertTrue((self.default_library / "skills" / "demo-skill" / "SKILL.md").is_file())

    def test_runs_through_symlink_and_symlink_chain(self):
        bin1 = self.tmp / "bin1"
        bin2 = self.tmp / "bin2"
        bin1.mkdir()
        bin2.mkdir()
        os.symlink(LAUNCHER, bin1 / "stash-skill")
        os.symlink("../bin1/stash-skill", bin2 / "alias")  # relative link to a link
        for index, command in enumerate((bin1 / "stash-skill", bin2 / "alias")):
            with self.subTest(command=command.name):
                skill = self.make_skill(self.tmp / f"src{index}", f"skill-{index}")
                run = self.run_cmd([str(command), str(skill)])
                self.assertEqual(run.code, 0, run.err)
                self.assertTrue((self.default_library / "skills" / f"skill-{index}").is_dir())

    def test_relative_symlink_inside_symlinked_directory(self):
        # real/bin/stash-skill -> ../../other/repo/stash-skill, linkbin -> real/bin
        repo = self.tmp / "other" / "repo"
        shutil.copytree(PROJECT, repo, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        (self.tmp / "real" / "bin").mkdir(parents=True)
        os.symlink("../../other/repo/stash-skill", self.tmp / "real" / "bin" / "stash-skill")
        os.symlink("real/bin", self.tmp / "linkbin")
        skill = self.make_skill(self.tmp / "src")
        run = self.run_cmd([str(self.tmp / "linkbin" / "stash-skill"), str(skill)])
        self.assertEqual(run.code, 0, run.err)
        self.assertTrue((self.default_library / "skills" / "demo-skill" / "SKILL.md").is_file())

    def test_runs_by_name_on_path(self):
        bin_dir = self.tmp / "bin"
        bin_dir.mkdir()
        os.symlink(LAUNCHER, bin_dir / "stash-skill")
        skill = self.make_skill(self.tmp / "src")
        run = self.run_cmd(
            ["stash-skill", str(skill)], PATH=f"{bin_dir}:{os.environ.get('PATH', '')}"
        )
        self.assertEqual(run.code, 0, run.err)

    def test_import_settings_subcommand(self):
        source = self.tmp / "settings.json"
        source.write_text(json.dumps({"theme": "dark"}))
        run = self.run_cmd([str(LAUNCHER), "import-settings", str(source), "--library-dir", str(self.tmp / "lib")])
        self.assertEqual(run.code, 0, run.err)
        self.assertTrue((self.tmp / "lib" / "config" / "settings.json").is_file())

    def test_arguments_with_spaces_are_preserved(self):
        skill = self.make_skill(self.tmp / "dir with space", "spaced")
        run = self.run_cmd([str(LAUNCHER), str(skill), "--library-dir", str(self.tmp / "my lib")])
        self.assertEqual(run.code, 0, run.err)
        self.assertTrue((self.tmp / "my lib" / "skills" / "spaced").is_dir())

    def test_help(self):
        run = self.run_cmd([str(LAUNCHER), "--help"])
        self.assertEqual(run.code, 0)
        self.assertIn("usage: stash-skill", run.out)


if __name__ == "__main__":
    unittest.main()
