import contextlib
import importlib.util
import io
import json
import os
import stat
import sys
import unittest
from unittest import mock

from helpers import IMPORT_SETTINGS, PROJECT, SandboxCase


class ImportSettingsTests(SandboxCase):
    def write_json(self, relative, value):
        path = self.tmp / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(value if isinstance(value, str) else json.dumps(value))
        return path

    def catalog(self, library=None):
        return json.loads(((library or self.default_library) / "catalog.json").read_text())

    def test_imports_custom_source_to_default_library(self):
        source = self.write_json("somewhere/Tool Settings.json", {"theme": "dark"})
        run = self.import_settings(str(source))
        self.assertEqual(run.code, 0, run.err)
        saved = self.default_library / "config" / "tool-settings.json"
        self.assertEqual(json.loads(saved.read_text()), {"theme": "dark"})
        self.assertEqual(stat.S_IMODE(saved.stat().st_mode), 0o600)
        record = self.catalog()["assets"][0]
        self.assertEqual(record["name"], "tool-settings")
        self.assertEqual(record["path"], "config/tool-settings.json")
        self.assertEqual(record["source"], str(source))
        self.assertEqual(self.catalog()["skills"], [])

    def test_library_dir_override_and_home_tilde(self):
        source = self.write_json("home/.claude/settings.json", {"theme": "dark"})
        library = self.tmp / "lib"
        run = self.import_settings(str(source), "--library-dir", str(library))
        self.assertEqual(run.code, 0, run.err)
        self.assertTrue((library / "config" / "settings.json").is_file())
        self.assertFalse(self.default_library.exists())
        self.assertEqual(self.catalog(library)["assets"][0]["source"], "~/.claude/settings.json")

    def test_name_option(self):
        source = self.write_json("a/settings.json", {"a": 1})
        run = self.import_settings(str(source), "--name", "claude-global")
        self.assertEqual(run.code, 0, run.err)
        self.assertTrue((self.default_library / "config" / "claude-global.json").is_file())

    def test_name_requires_single_file_and_valid_name(self):
        a = self.write_json("a/one.json", {})
        b = self.write_json("b/two.json", {})
        self.assertEqual(self.import_settings(str(a), str(b), "--name", "x").code, 2)
        self.assertEqual(self.import_settings(str(a), "--name", "../evil").code, 2)
        self.assertFalse(self.default_library.exists())

    def test_no_arguments_is_usage_error_and_touches_nothing(self):
        run = self.import_settings()
        self.assertEqual(run.code, 2)
        self.assertFalse(self.default_library.exists())

    def test_missing_source_is_an_error_and_nothing_is_written(self):
        good = self.write_json("good.json", {"a": 1})
        run = self.import_settings(str(good), str(self.tmp / "missing.json"))
        self.assertEqual(run.code, 1)
        self.assertIn("not found", run.err)
        self.assertFalse(self.default_library.exists())

    def test_refuses_credential_like_field(self):
        source = self.write_json("s.json", {"provider": {"apiKey": "abc123"}})
        run = self.import_settings(str(source))
        self.assertEqual(run.code, 1)
        self.assertIn("credential-like field at $.provider.apiKey", run.err)
        self.assertFalse(self.default_library.exists())

    def test_allows_env_references_and_empty_values(self):
        source = self.write_json(
            "s.json",
            {"a": {"apiKey": "{env:OPENAI_API_KEY}", "token": "", "secret": None, "auth": False,
                   "password": "$MY_PASSWORD", "x": "${OTHER_ENV}"}},
        )
        run = self.import_settings(str(source))
        self.assertEqual(run.code, 0, run.err)

    def test_refuses_inline_secret_in_value_and_raw_text(self):
        value = self.write_json("v.json", {"note": "key AKIA" + "A" * 16})
        run = self.import_settings(str(value))
        self.assertEqual(run.code, 1)
        self.assertIn("inline credential", run.err)
        raw = self.write_json("r.json", '{"url": "https://x/?k=ghp_' + "b" * 30 + '"}')
        run = self.import_settings(str(raw))
        self.assertEqual(run.code, 1)
        self.assertIn("inline credential", run.err)
        self.assertFalse(self.default_library.exists())

    def test_refuses_invalid_json_and_non_object(self):
        bad = self.write_json("bad.json", "{oops")
        self.assertEqual(self.import_settings(str(bad)).code, 1)
        arr = self.write_json("arr.json", "[1, 2]")
        run = self.import_settings(str(arr))
        self.assertEqual(run.code, 1)
        self.assertIn("must be an object", run.err)

    def test_refuses_symlink_and_directory_sources(self):
        real = self.write_json("real.json", {"a": 1})
        link = self.tmp / "link.json"
        os.symlink(real, link)
        run = self.import_settings(str(link))
        self.assertEqual(run.code, 1)
        self.assertIn("not a regular file", run.err)
        run = self.import_settings(str(self.tmp))
        self.assertEqual(run.code, 1)

    def test_one_bad_source_prevents_all_writes(self):
        good = self.write_json("good.json", {"a": 1})
        bad = self.write_json("bad.json", {"password": "x"})
        run = self.import_settings(str(good), str(bad))
        self.assertEqual(run.code, 1)
        self.assertFalse(self.default_library.exists())

    def test_same_derived_name_in_one_run_is_refused(self):
        a = self.write_json("a/settings.json", {})
        b = self.write_json("b/settings.json", {})
        run = self.import_settings(str(a), str(b))
        self.assertEqual(run.code, 1)
        self.assertIn("import them separately with --name", run.err)
        self.assertFalse(self.default_library.exists())

    def test_refresh_same_source_overwrites_and_keeps_one_record(self):
        source = self.write_json("s/settings.json", {"v": 1})
        self.assertEqual(self.import_settings(str(source)).code, 0)
        source.write_text(json.dumps({"v": 2}))
        self.assertEqual(self.import_settings(str(source)).code, 0)
        saved = self.default_library / "config" / "settings.json"
        self.assertEqual(json.loads(saved.read_text()), {"v": 2})
        self.assertEqual(len(self.catalog()["assets"]), 1)

    def test_different_source_same_name_needs_force(self):
        a = self.write_json("a/settings.json", {"from": "a"})
        b = self.write_json("b/settings.json", {"from": "b"})
        self.assertEqual(self.import_settings(str(a)).code, 0)
        run = self.import_settings(str(b))
        self.assertEqual(run.code, 1)
        self.assertIn("--force", run.err)
        saved = self.default_library / "config" / "settings.json"
        self.assertEqual(json.loads(saved.read_text()), {"from": "a"})
        self.assertEqual(self.import_settings(str(b), "--force").code, 0)
        self.assertEqual(json.loads(saved.read_text()), {"from": "b"})

    def test_existing_unrecorded_file_is_not_overwritten(self):
        (self.default_library / "config").mkdir(parents=True)
        (self.default_library / "config" / "settings.json").write_text("mine")
        source = self.write_json("s/settings.json", {"a": 1})
        run = self.import_settings(str(source))
        self.assertEqual(run.code, 1)
        self.assertEqual((self.default_library / "config" / "settings.json").read_text(), "mine")

    def test_preserves_existing_skills_in_catalog(self):
        self.default_library.mkdir()
        (self.default_library / "catalog.json").write_text(
            json.dumps({"skills": [{"name": "keep"}]})
        )
        source = self.write_json("s.json", {"a": 1})
        self.assertEqual(self.import_settings(str(source)).code, 0)
        self.assertEqual(self.catalog()["skills"], [{"name": "keep"}])

    def test_kebab_case_sk_words_are_not_flagged(self):
        source = self.write_json(
            "ok.json", {"name": "skill-installation-guide", "doc": "Skills-Directory-Layout sketch-of-the-architecture"}
        )
        run = self.import_settings(str(source))
        self.assertEqual(run.code, 0, run.err)

    def test_destination_that_is_not_a_regular_file_is_refused_before_any_write(self):
        good = self.write_json("good.json", {"a": 1})
        bad = self.write_json("bad.json", {"b": 2})
        (self.default_library / "config" / "bad.json").mkdir(parents=True)  # a directory
        run = self.import_settings(str(good), str(bad))
        self.assertEqual(run.code, 1)
        self.assertIn("not a regular file", run.err)
        self.assertNotIn("Traceback", run.err)
        self.assertFalse((self.default_library / "config" / "good.json").exists())
        self.assertFalse((self.default_library / "catalog.json").exists())

    def test_config_location_that_is_a_file_is_refused_cleanly(self):
        self.default_library.mkdir(parents=True)
        (self.default_library / "config").write_text("not a directory")
        run = self.import_settings(str(self.write_json("a.json", {"a": 1})))
        self.assertEqual(run.code, 1)
        self.assertIn("not a directory", run.err)
        self.assertNotIn("Traceback", run.err)

    @unittest.skipIf(os.geteuid() == 0, "permissions are not enforced for root")
    def test_write_failure_is_a_clean_error(self):
        config = self.default_library / "config"
        config.mkdir(parents=True)
        config.chmod(0o500)
        self.addCleanup(config.chmod, 0o700)
        run = self.import_settings(str(self.write_json("a.json", {"a": 1})))
        self.assertEqual(run.code, 1)
        self.assertIn("could not write", run.err)
        self.assertNotIn("Traceback", run.err)

    def test_write_failure_midway_still_catalogs_files_already_saved(self):
        scripts = str(PROJECT / "scripts")
        sys.dont_write_bytecode = True
        sys.path.insert(0, scripts)
        self.addCleanup(sys.path.remove, scripts)
        spec = importlib.util.spec_from_file_location("import_settings_under_test", IMPORT_SETTINGS)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        real_write = module.common.write_private_file
        calls = []

        def flaky(path, data, mode=0o600):
            calls.append(path)
            if len(calls) == 2:
                raise OSError(28, "No space left on device")
            return real_write(path, data, mode)

        first = self.write_json("first.json", {"a": 1})
        second = self.write_json("second.json", {"b": 2})
        stderr = io.StringIO()
        with mock.patch.dict(os.environ, self.env()), \
                mock.patch.object(module.common, "write_private_file", flaky), \
                mock.patch.object(sys, "argv", ["import-settings", str(first), str(second)]), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(stderr):
            code = module.main()
        self.assertEqual(code, 1)
        self.assertIn("could not write", stderr.getvalue())
        self.assertEqual([r["name"] for r in self.catalog()["assets"]], ["first"])
        self.assertTrue((self.default_library / "config" / "first.json").is_file())
        self.assertFalse((self.default_library / "config" / "second.json").exists())

    def test_deeply_nested_json_is_refused_cleanly(self):
        source = self.write_json("deep.json", '{"a":' * 60000 + "1" + "}" * 60000)
        run = self.import_settings(str(source))
        self.assertEqual(run.code, 1)
        self.assertIn("invalid or unreadable JSON", run.err)
        self.assertNotIn("Traceback", run.err)
        self.assertFalse(self.default_library.exists())

    def test_deeply_nested_catalog_is_refused_cleanly(self):
        self.default_library.mkdir(parents=True)
        (self.default_library / "catalog.json").write_text('{"a":' * 60000 + "1" + "}" * 60000)
        run = self.import_settings(str(self.write_json("a.json", {"a": 1})))
        self.assertEqual(run.code, 1)
        self.assertIn("invalid catalog", run.err)
        self.assertNotIn("Traceback", run.err)

    def test_real_looking_tokens_are_still_flagged(self):
        for label, token in {
            "anthropic": "sk-ant-api03-" + "a1B2" * 6,
            "openai-project": "sk-proj-" + "Ab3_" * 8,
            "github": "ghp_" + "a" * 30,
            "slack": "xoxb-1234567890-abcdefghij",
        }.items():
            with self.subTest(label=label):
                run = self.import_settings(str(self.write_json(f"{label}.json", {"note": f"k {token}"})))
                self.assertEqual(run.code, 1)
                self.assertIn("inline credential", run.err)

    def test_help(self):
        run = self.import_settings("--help")
        self.assertEqual(run.code, 0)
        self.assertIn("--library-dir", run.out)


if __name__ == "__main__":
    unittest.main()
