"""The project must not contain personal-machine paths or project-specific setup."""

import unittest

from helpers import PROJECT

# Built from pieces so this file does not match its own scan.
FORBIDDEN = [
    "/home/" + "hetezia",
    "hetezia",
    "g" + "ss",
    "t" + "3 code",
    "t" + "3code",
    ".t" + "3",
    "opencode-go",
    "ai-" + "library",
    "ai-skill-save",
]


class HygieneTests(unittest.TestCase):
    def test_no_machine_or_project_specific_strings(self):
        offenders = []
        for path in PROJECT.rglob("*"):
            if not path.is_file() or ".git" in path.parts:
                continue
            # Interpreter bytecode (e.g. written by the test runner itself) holds
            # constant-folded copies of the split words above.
            if "__pycache__" in path.parts or path.suffix == ".pyc":
                continue
            if path.name == "test_hygiene.py":
                continue
            text = path.read_text(errors="replace").lower()
            offenders += [f"{path.relative_to(PROJECT)}: {word}" for word in FORBIDDEN if word.lower() in text]
        self.assertEqual(offenders, [])

    def test_no_bytecode_in_project(self):
        # tests/ is gitignored runner output (the unittest loader itself writes
        # tests/__pycache__ when importing test modules), so it is ignored here.
        # Anything elsewhere would come from running the tool or its scripts.
        tests_dir = PROJECT / "tests"
        found = [
            str(p.relative_to(PROJECT))
            for p in PROJECT.rglob("*")
            if (p.name == "__pycache__" or p.suffix == ".pyc") and tests_dir not in p.parents
        ]
        self.assertEqual(found, [], "the tool or its scripts wrote bytecode into the project")

    def test_gitignore_covers_bytecode(self):
        lines = (PROJECT / ".gitignore").read_text().split()
        self.assertIn("__pycache__/", lines)
        self.assertIn("*.pyc", lines)

    def test_no_bundled_assets(self):
        for name in ("library", ".agents", ".opencode", "AGENTS.md", "CLAUDE.md"):
            self.assertFalse((PROJECT / name).exists(), name)


if __name__ == "__main__":
    unittest.main()
