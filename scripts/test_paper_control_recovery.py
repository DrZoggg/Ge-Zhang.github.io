"""Offline rollback regressions. Run with python scripts/test_paper_control_recovery.py."""

import tempfile
import unittest
from pathlib import Path

import test_paper_control as suite
from build_changes import ensure_directory, modifying, undo_on_error
from build_publications import GENERATED_MARKER


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()

    def test_controller_failures(self):
        repo = suite.copy_fixture(self.root, "source")
        data = repo / "data"
        featured = suite.controller_tokens(repo, "featured_papers.json")
        deep = suite.controller_tokens(repo, "deep_geo_papers.json")
        first, second = [
            item for item in suite.load(data / "publications_master.json")
            if item.get("doi") and suite.token(item) in featured & deep
        ][:2]
        # Preserve local formatting and edits, including the order of both lists.
        for name in ("publications_master", "deep_geo_papers", "featured_papers"):
            path = data / (name + ".json")
            path.write_bytes(b" \r\n" + path.read_bytes().rstrip() + b"\n")

        def rejected(message, *args):
            before = suite.digest(repo)
            result = suite.run(repo, *args, success=False)
            self.assertIn(message, result.stderr)
            self.assertNotIn("Rollback incomplete", result.stderr)
            self.assertEqual(suite.digest(repo), before)

        single = ("--paper", first["doi"], "--deep-geo", "disable")
        rejected("Featured position must be", *single, "--featured-position", "bad")
        content = data / "deep_geo" / (first["slug"] + ".json")
        valid = content.read_bytes()
        content.write_bytes(b'{"version":99}\n')
        rejected("must use version 1 or 2", *single, "--featured", "remove")
        content.write_bytes(valid)

        # Fail late in the builder, after creating, rewriting and pruning files.
        (repo / "papers/obsolete.md").write_bytes(GENERATED_MARKER.encode() + b"\r\nold\n")
        (repo / "papers/notes.md").write_bytes(b"unrelated\r\n")
        (repo / "papers" / (first["slug"] + ".html")).unlink()
        next((repo / "citations").glob("*.ris")).unlink()
        next((repo / "assets/evidence").glob("*.csv")).unlink()
        next((repo / "research").glob("*.worksheet.csv")).write_bytes(b"local draft\r\n")
        home = repo / "index.html"
        valid = home.read_bytes()
        home.write_bytes(valid.replace(b"<!-- HOME_QUESTIONS_START -->", b""))
        batch = "\n".join([first["doi"], second["slug"], first["slug"], second["slug"]])
        rejected("home question marker pair", "--paper", batch, "--deep-geo", "disable")
        home.write_bytes(valid)

        (data / "indexnow_config.json").write_bytes(b'{"enabled":false}\n')
        rejected("IndexNow notifications must be enabled", *single,
                 "--featured-position", "2", "--featured-summary", "Temporary text")

    def test_interrupted_write_and_new_directories(self):
        existing = self.root / "edited"
        existing.write_bytes(b"user\r\nedit\n")
        folder = self.root / "new/nested"
        with self.assertRaisesRegex(OSError, "partial write"):
            with undo_on_error(self.root):
                ensure_directory(folder)
                with modifying(folder / "output") as path:
                    path.write_bytes(b"new")
                with modifying(existing):
                    existing.write_bytes(b"partial")
                    raise OSError("partial write")
        self.assertEqual(existing.read_bytes(), b"user\r\nedit\n")
        self.assertFalse(folder.parent.exists())

    def test_preserve_other_writes_and_report_conflicts(self):
        output = self.root / "output"
        with self.assertRaisesRegex(RuntimeError, "Rollback incomplete"):
            with undo_on_error(self.root):
                with modifying(self.root / "temporary") as path:
                    path.write_bytes(b"generated")
                with modifying(output):
                    output.write_bytes(b"ours")
                output.write_bytes(b"subsequent edit")
                (self.root / "unrelated").write_bytes(b"new note")
                raise ValueError("build failed")
        self.assertEqual(output.read_bytes(), b"subsequent edit")
        self.assertEqual((self.root / "unrelated").read_bytes(), b"new note")
        self.assertFalse((self.root / "temporary").exists())


if __name__ == "__main__":
    unittest.main()
