import json
import os
import stat
import time
import unittest

from helpers import LAUNCHER, PROJECT, SandboxCase, snapshot_tree


class SaveSkillTests(SandboxCase):
    def test_saves_skill_from_custom_path_to_default_xdg_dir(self):
        skill = self.make_skill(self.tmp / "anywhere", "My Skill")
        (skill / "refs").mkdir()
        (skill / "refs" / "notes.md").write_text("notes\n")
        run = self.save_skill(str(skill))
        self.assertEqual(run.code, 0, run.err)
        saved = self.default_library / "skills" / "my-skill"
        self.assertEqual((saved / "SKILL.md").read_text(), "# Demo\n")
        self.assertEqual((saved / "refs" / "notes.md").read_text(), "notes\n")
        catalog = json.loads((self.default_library / "catalog.json").read_text())
        self.assertEqual(catalog["skills"][0]["name"], "my-skill")
        self.assertEqual(catalog["skills"][0]["path"], "skills/my-skill")
        self.assertEqual(catalog["skills"][0]["source"], "not recorded by installer")
        self.assertEqual(stat.S_IMODE((saved / "SKILL.md").stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(self.default_library.stat().st_mode), 0o700)

    def test_default_without_xdg_data_home_uses_home_local_share(self):
        skill = self.make_skill(self.tmp / "src")
        run = self.save_skill(str(skill), XDG_DATA_HOME=None)
        self.assertEqual(run.code, 0, run.err)
        self.assertTrue(
            (self.home / ".local" / "share" / "skill-stash" / "skills" / "demo-skill" / "SKILL.md").is_file()
        )
        self.assertFalse(self.default_library.exists())

    def test_empty_or_relative_xdg_data_home_is_ignored(self):
        for value in ("", "relative/dir"):
            with self.subTest(value=value):
                skill = self.make_skill(self.tmp / f"src{len(value)}")
                run = self.save_skill(str(skill), XDG_DATA_HOME=value)
                self.assertEqual(run.code, 0, run.err)
                self.assertTrue(
                    (self.home / ".local/share/skill-stash/skills/demo-skill/SKILL.md").is_file()
                )
                self.assertFalse((self.cwd / "relative").exists())
                (self.home / ".local/share/skill-stash/skills/demo-skill").rename(self.tmp / f"gone{len(value)}")
                (self.home / ".local/share/skill-stash/catalog.json").unlink()

    def test_library_dir_override(self):
        skill = self.make_skill(self.tmp / "src")
        library = self.tmp / "my" / "library"
        run = self.save_skill(str(skill), "--library-dir", str(library))
        self.assertEqual(run.code, 0, run.err)
        self.assertTrue((library / "skills" / "demo-skill" / "SKILL.md").is_file())
        self.assertTrue((library / "catalog.json").is_file())
        self.assertFalse(self.default_library.exists())

    def test_library_dir_tilde_and_relative(self):
        skill = self.make_skill(self.tmp / "src")
        run = self.save_skill(str(skill), "--library-dir", "~/lib")
        self.assertEqual(run.code, 0, run.err)
        self.assertTrue((self.home / "lib" / "skills" / "demo-skill").is_dir())
        other = self.make_skill(self.tmp / "src2", "other")
        run = self.save_skill(str(other), "--library-dir", "rel-lib")
        self.assertEqual(run.code, 0, run.err)
        self.assertTrue((self.cwd / "rel-lib" / "skills" / "other").is_dir())

    def test_library_dir_that_is_a_file_is_rejected(self):
        skill = self.make_skill(self.tmp / "src")
        (self.tmp / "afile").write_text("x")
        run = self.save_skill(str(skill), "--library-dir", str(self.tmp / "afile"))
        self.assertNotEqual(run.code, 0)
        self.assertIn("not a directory", run.err)

    def test_refuses_duplicate(self):
        skill = self.make_skill(self.tmp / "src")
        self.assertEqual(self.save_skill(str(skill)).code, 0)
        run = self.save_skill(str(skill))
        self.assertEqual(run.code, 1)
        self.assertIn("already exists", run.err)

    def test_refuses_catalog_duplicate_name(self):
        skill = self.make_skill(self.tmp / "src")
        self.default_library.mkdir()
        (self.default_library / "catalog.json").write_text(
            json.dumps({"skills": [{"name": "demo-skill"}]})
        )
        run = self.save_skill(str(skill))
        self.assertEqual(run.code, 1)
        self.assertIn("already in the catalog", run.err)

    def test_refuses_invalid_catalog_without_changing_it(self):
        skill = self.make_skill(self.tmp / "src")
        self.default_library.mkdir()
        (self.default_library / "catalog.json").write_text("{not json")
        run = self.save_skill(str(skill))
        self.assertEqual(run.code, 1)
        self.assertEqual((self.default_library / "catalog.json").read_text(), "{not json")
        self.assertFalse((self.default_library / "skills" / "demo-skill").exists())

    def test_requires_skill_md(self):
        folder = self.tmp / "plain"
        folder.mkdir()
        run = self.save_skill(str(folder))
        self.assertNotEqual(run.code, 0)
        self.assertIn("SKILL.md", run.err)

    def test_missing_path_with_slash_is_not_a_name_lookup(self):
        run = self.save_skill(str(self.tmp / "nope" / "demo-skill"))
        self.assertNotEqual(run.code, 0)
        self.assertIn("not a directory", run.err)

    def test_refuses_inline_credential_and_saves_nothing(self):
        skill = self.make_skill(self.tmp / "src")
        (skill / "run.sh").write_text("TOKEN=ghp_" + "a" * 30 + "\n")
        run = self.save_skill(str(skill))
        self.assertEqual(run.code, 1)
        self.assertIn("possible inline credential", run.err)
        self.assertFalse((self.default_library / "skills").exists())

    def test_ordinary_words_ending_in_sk_are_not_flagged(self):
        skill = self.make_skill(self.tmp / "src", body="use task_description_for_agents here\n")
        run = self.save_skill(str(skill))
        self.assertEqual(run.code, 0, run.err)

    def test_refuses_credential_like_json_field(self):
        skill = self.make_skill(self.tmp / "src")
        (skill / "config.json").write_text(json.dumps({"api_key": "hunter2"}))
        run = self.save_skill(str(skill))
        self.assertEqual(run.code, 1)
        self.assertIn("credential-like field", run.err)

    def test_allows_env_reference_in_json(self):
        skill = self.make_skill(self.tmp / "src")
        (skill / "config.json").write_text(json.dumps({"api_key": "${MY_API_KEY}"}))
        run = self.save_skill(str(skill))
        self.assertEqual(run.code, 0, run.err)

    def test_excludes_credential_files_and_junk_dirs(self):
        skill = self.make_skill(self.tmp / "src")
        (skill / ".env").write_text("A=1\n")
        (skill / "id.pem").write_text("x")
        (skill / "node_modules").mkdir()
        (skill / "node_modules" / "m.js").write_text("x")
        (skill / "keep.txt").write_text("ok")
        run = self.save_skill(str(skill))
        self.assertEqual(run.code, 0, run.err)
        saved = self.default_library / "skills" / "demo-skill"
        self.assertTrue((saved / "keep.txt").is_file())
        self.assertFalse((saved / ".env").exists())
        self.assertFalse((saved / "id.pem").exists())
        self.assertFalse((saved / "node_modules").exists())
        self.assertIn("Skipped (excluded): .env", run.out)

    def test_refuses_symlinks_inside_skill(self):
        skill = self.make_skill(self.tmp / "src")
        (self.tmp / "outside.txt").write_text("outside")
        os.symlink(self.tmp / "outside.txt", skill / "link.txt")
        run = self.save_skill(str(skill))
        self.assertEqual(run.code, 1)
        self.assertIn("symlink is not copied", run.err)
        self.assertFalse((self.default_library / "skills").exists())

    def test_preserves_executable_bit_as_owner_only(self):
        skill = self.make_skill(self.tmp / "src")
        script = skill / "go.sh"
        script.write_text("#!/bin/sh\n")
        script.chmod(0o755)
        self.assertEqual(self.save_skill(str(skill)).code, 0)
        saved = self.default_library / "skills" / "demo-skill" / "go.sh"
        self.assertEqual(stat.S_IMODE(saved.stat().st_mode), 0o700)

    def test_lookup_by_name_in_search_dir(self):
        self.make_skill(self.tmp / "my-skills", "findme")
        run = self.save_skill("findme", "--search-dir", str(self.tmp / "my-skills"))
        self.assertEqual(run.code, 0, run.err)
        self.assertTrue((self.default_library / "skills" / "findme" / "SKILL.md").is_file())

    def test_lookup_by_name_in_standard_home_and_cwd_locations(self):
        self.make_skill(self.home / ".claude" / "skills", "from-home")
        self.make_skill(self.cwd / ".agents" / "skills", "from-cwd")
        for name in ("from-home", "from-cwd"):
            run = self.save_skill(name)
            self.assertEqual(run.code, 0, run.err)
            self.assertTrue((self.default_library / "skills" / name).is_dir())

    def test_lookup_prefers_most_recently_modified_and_records_install_location(self):
        old = self.make_skill(self.home / ".claude" / "skills", "dup", body="old\n")
        new = self.make_skill(self.tmp / "extra", "dup", body="new\n")
        past = time.time() - 1000
        os.utime(old / "SKILL.md", (past, past))
        run = self.save_skill("dup", "--search-dir", str(self.tmp / "extra"))
        self.assertEqual(run.code, 0, run.err)
        self.assertEqual((self.default_library / "skills/dup/SKILL.md").read_text(), "new\n")
        catalog = json.loads((self.default_library / "catalog.json").read_text())
        self.assertEqual(catalog["skills"][0]["install_to"], str(new))

    def test_install_location_under_home_is_recorded_with_tilde(self):
        self.make_skill(self.home / ".claude" / "skills", "tilded")
        self.assertEqual(self.save_skill("tilded").code, 0)
        catalog = json.loads((self.default_library / "catalog.json").read_text())
        self.assertEqual(catalog["skills"][0]["install_to"], "~/.claude/skills/tilded")

    def test_no_machine_specific_discovery(self):
        # Skills under ~/repos/<anything>/ are only found when asked for.
        self.make_skill(self.home / "repos" / "proj" / ".agents" / "skills", "hidden")
        run = self.save_skill("hidden")
        self.assertNotEqual(run.code, 0)
        self.assertIn("could not find installed skill", run.err)
        run = self.save_skill(
            "hidden", "--search-dir", str(self.home / "repos" / "proj" / ".agents" / "skills")
        )
        self.assertEqual(run.code, 0, run.err)

    def test_not_found_by_name(self):
        run = self.save_skill("does-not-exist")
        self.assertNotEqual(run.code, 0)
        self.assertIn("could not find installed skill", run.err)

    def test_source_flag_and_lockfile_source(self):
        skill = self.make_skill(self.tmp / "src")
        run = self.save_skill(str(skill), "--source", "https://example.com/r", "--install-to", "~/x")
        self.assertEqual(run.code, 0, run.err)
        record = json.loads((self.default_library / "catalog.json").read_text())["skills"][0]
        self.assertEqual(record["source"], "https://example.com/r")
        self.assertEqual(record["install_to"], "~/x")

        installed = self.make_skill(self.home / ".claude" / "skills", "locked")
        (self.home / ".agents").mkdir()
        (self.home / ".agents" / "skills-lock.json").write_text(
            json.dumps({"skills": {"locked": {"source": "owner/repo"}}})
        )
        self.assertEqual(self.save_skill(str(installed)).code, 0)
        records = json.loads((self.default_library / "catalog.json").read_text())["skills"]
        self.assertEqual([r["source"] for r in records if r["name"] == "locked"], ["owner/repo"])

    def test_never_writes_into_project_tree(self):
        # Recursive snapshot (files, directories, __pycache__ included) taken
        # before and after running every entry point.
        before = snapshot_tree(PROJECT)
        skill = self.make_skill(self.tmp / "src")
        self.assertEqual(self.save_skill(str(skill)).code, 0)
        self.assertEqual(self.run_cmd([str(LAUNCHER), str(self.make_skill(self.tmp / "s2", "two"))]).code, 0)
        settings = self.tmp / "settings.json"
        settings.write_text('{"theme": "dark"}')
        self.assertEqual(self.import_settings(str(settings)).code, 0)
        self.assertEqual(self.save_skill("--help").code, 0)
        self.assertEqual(snapshot_tree(PROJECT), before)

    def test_kebab_case_words_starting_with_sk_are_not_flagged(self):
        words = "skill-installation-guide Skills-Directory-Layout sketch-of-the-architecture"
        skill = self.make_skill(
            self.tmp / "src", body=f"---\nname: skill-installation-guide\n---\n{words}\n"
        )
        (skill / "meta.json").write_text(json.dumps({"name": "skill-installation-guide", "doc": words}))
        run = self.save_skill(str(skill))
        self.assertEqual(run.code, 0, run.err)

    def test_real_looking_tokens_are_still_flagged(self):
        tokens = {
            "anthropic": "sk-ant-api03-" + "a1B2" * 6,
            "openai-project": "sk-proj-" + "Ab3_" * 8,
            "openai": "sk-" + "x" * 32,
            "github": "ghp_" + "a" * 30,
            "github-pat": "github_pat_" + "A1" * 12,
            "slack": "xoxb-1234567890-abcdefghij",
        }
        for label, token in tokens.items():
            with self.subTest(label=label):
                skill = self.make_skill(self.tmp / f"src-{label}", f"tok-{label}")
                (skill / "run.sh").write_text(f"KEY={token}\n")
                run = self.save_skill(str(skill))
                self.assertEqual(run.code, 1)
                self.assertIn("possible inline credential", run.err)
        self.assertFalse((self.default_library / "skills").exists())

    def test_deeply_nested_json_in_skill_is_refused_cleanly(self):
        skill = self.make_skill(self.tmp / "src")
        (skill / "deep.json").write_text('{"a":' * 60000 + "1" + "}" * 60000)
        run = self.save_skill(str(skill))
        self.assertEqual(run.code, 1)
        self.assertIn("nested too deeply", run.err)
        self.assertNotIn("Traceback", run.err)
        self.assertFalse((self.default_library / "skills").exists())

    def test_deeply_nested_lockfile_does_not_lose_the_catalog_entry(self):
        installed = self.make_skill(self.home / ".claude" / "skills", "locked")
        (self.home / ".agents").mkdir()
        (self.home / ".agents" / "skills-lock.json").write_text(
            '{"a":' * 60000 + "1" + "}" * 60000
        )
        run = self.save_skill(str(installed))
        self.assertEqual(run.code, 0, run.err)
        self.assertNotIn("Traceback", run.err)
        records = json.loads((self.default_library / "catalog.json").read_text())["skills"]
        self.assertEqual([r["name"] for r in records], ["locked"])
        self.assertEqual(records[0]["source"], "not recorded by installer")
        self.assertTrue((self.default_library / "skills" / "locked" / "SKILL.md").is_file())

    def test_deeply_nested_catalog_is_refused_cleanly(self):
        self.default_library.mkdir(parents=True)
        (self.default_library / "catalog.json").write_text('{"a":' * 60000 + "1" + "}" * 60000)
        run = self.save_skill(str(self.make_skill(self.tmp / "src")))
        self.assertEqual(run.code, 1)
        self.assertIn("invalid catalog", run.err)
        self.assertNotIn("Traceback", run.err)

    def test_dangling_symlink_at_destination_is_a_clean_refusal(self):
        skills = self.default_library / "skills"
        skills.mkdir(parents=True)
        os.symlink(self.tmp / "nowhere", skills / "demo-skill")
        run = self.save_skill(str(self.make_skill(self.tmp / "src")))
        self.assertEqual(run.code, 1)
        self.assertIn("already exists", run.err)
        self.assertNotIn("Traceback", run.err)
        self.assertTrue(os.path.islink(skills / "demo-skill"))

    def test_unwritable_skills_location_is_a_clean_refusal(self):
        self.default_library.mkdir(parents=True)
        (self.default_library / "skills").write_text("not a directory")
        run = self.save_skill(str(self.make_skill(self.tmp / "src")))
        self.assertEqual(run.code, 1)
        self.assertIn("Refused skill", run.err)
        self.assertNotIn("Traceback", run.err)

    def test_help_points_to_import_settings(self):
        run = self.save_skill("--help")
        self.assertIn("See also: stash-skill import-settings --help", run.out)

    def test_help(self):
        run = self.save_skill("--help")
        self.assertEqual(run.code, 0)
        self.assertIn("--library-dir", run.out)
        self.assertIn("--search-dir", run.out)


if __name__ == "__main__":
    unittest.main()
