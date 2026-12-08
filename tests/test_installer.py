import os
import subprocess
import unittest

from helpers import INSTALLER, LAUNCHER, SandboxCase


class InstallerTests(SandboxCase):
    def install(self, *args, **env):
        return self.run_cmd(["sh", str(INSTALLER), *args], **env)

    @property
    def bin_dir(self):
        return self.home / ".local" / "bin"

    @property
    def target(self):
        return self.bin_dir / "stash-skill"

    def test_installs_symlink_under_temporary_home(self):
        run = self.install()
        self.assertEqual(run.code, 0, run.err)
        self.assertTrue(self.target.is_symlink())
        self.assertEqual(os.readlink(self.target), str(LAUNCHER))
        self.assertIn("Installed:", run.out)
        self.assertIn("not currently on PATH", run.out)

    def test_no_path_note_when_bin_dir_is_on_path(self):
        run = self.install(PATH=f"{self.bin_dir}:/usr/bin:/bin")
        self.assertEqual(run.code, 0, run.err)
        self.assertNotIn("not currently on PATH", run.out)

    def test_trailing_slash_in_bin_dir_does_not_cause_false_path_note(self):
        bin_dir = self.tmp / "custom-bin"
        for suffix in ("/", "//"):
            with self.subTest(suffix=suffix):
                run = self.install("--bin-dir", f"{bin_dir}{suffix}", PATH=f"{bin_dir}:/usr/bin:/bin")
                self.assertEqual(run.code, 0, run.err)
                self.assertNotIn("not currently on PATH", run.out)
                self.assertIn(f"{bin_dir}/stash-skill", run.out)
                self.assertNotIn("//", run.out.replace("://", ""))

    def test_is_idempotent(self):
        self.assertEqual(self.install().code, 0)
        run = self.install()
        self.assertEqual(run.code, 0, run.err)
        self.assertIn("Already installed", run.out)
        self.assertEqual(os.readlink(self.target), str(LAUNCHER))

    def test_refuses_to_clobber_existing_file(self):
        self.bin_dir.mkdir(parents=True)
        self.target.write_text("my own script\n")
        run = self.install()
        self.assertEqual(run.code, 1)
        self.assertIn("Refusing to replace existing file", run.err)
        self.assertEqual(self.target.read_text(), "my own script\n")
        self.assertFalse(self.target.is_symlink())

    def test_refuses_to_replace_foreign_symlink(self):
        self.bin_dir.mkdir(parents=True)
        other = self.tmp / "other-tool"
        other.write_text("x")
        os.symlink(other, self.target)
        run = self.install()
        self.assertEqual(run.code, 1)
        self.assertIn("Refusing to replace existing symlink", run.err)
        self.assertEqual(os.readlink(self.target), str(other))

    def test_refuses_to_replace_dangling_foreign_symlink(self):
        self.bin_dir.mkdir(parents=True)
        os.symlink(self.tmp / "gone", self.target)
        run = self.install()
        self.assertEqual(run.code, 1)
        self.assertEqual(os.readlink(self.target), str(self.tmp / "gone"))

    def test_leaves_unrelated_files_alone(self):
        self.bin_dir.mkdir(parents=True)
        (self.bin_dir / "other-command").write_text("keep")
        self.assertEqual(self.install().code, 0)
        self.assertEqual((self.bin_dir / "other-command").read_text(), "keep")
        self.assertEqual(sorted(p.name for p in self.bin_dir.iterdir()), ["other-command", "stash-skill"])

    def test_bin_dir_option(self):
        custom = self.tmp / "custom bin"
        run = self.install("--bin-dir", str(custom))
        self.assertEqual(run.code, 0, run.err)
        self.assertEqual(os.readlink(custom / "stash-skill"), str(LAUNCHER))
        self.assertFalse(self.bin_dir.exists())

    def test_requires_home_or_bin_dir(self):
        run = self.run_cmd(["sh", str(INSTALLER)], HOME=None)
        self.assertEqual(run.code, 1)
        self.assertIn("HOME is not set", run.err)

    def test_unknown_argument(self):
        run = self.install("--bogus")
        self.assertEqual(run.code, 2)
        self.assertFalse(self.bin_dir.exists())

    def test_installed_command_works_from_another_directory(self):
        self.assertEqual(self.install().code, 0)
        skill = self.make_skill(self.tmp / "src")
        elsewhere = self.tmp / "elsewhere"
        elsewhere.mkdir()
        run = self.run_cmd([str(self.target), str(skill)], cwd=elsewhere)
        self.assertEqual(run.code, 0, run.err)
        self.assertTrue((self.default_library / "skills" / "demo-skill" / "SKILL.md").is_file())

    def test_uninstall_removes_only_our_symlink(self):
        self.assertEqual(self.install().code, 0)
        run = self.install("--uninstall")
        self.assertEqual(run.code, 0, run.err)
        self.assertFalse(self.target.exists() or self.target.is_symlink())
        self.assertIn("Not installed", self.install("--uninstall").out)

    def test_uninstall_refuses_foreign_file(self):
        self.bin_dir.mkdir(parents=True)
        self.target.write_text("mine")
        run = self.install("--uninstall")
        self.assertEqual(run.code, 1)
        self.assertEqual(self.target.read_text(), "mine")

    def test_help(self):
        run = self.install("--help")
        self.assertEqual(run.code, 0)
        self.assertIn("Usage: install-stash-skill", run.out)

    def test_shell_syntax(self):
        for script in (LAUNCHER, INSTALLER):
            result = subprocess.run(["sh", "-n", str(script)], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()
