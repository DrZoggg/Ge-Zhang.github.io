"""Offline checks for the cited writing client's Pandoc DOCX handoff."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[1]
PANDOC = os.environ.get("PANDOC", "pandoc")
FILTER = "--lua-filter=scripts/cited_docx.lua"


def pandoc(data, source, target, *options):
    return subprocess.check_output(
        [PANDOC, "-f", source, "-t", target, *options, "-o", "-"],
        input=data, cwd=ROOT,
    )


def elements(value, kind):
    if isinstance(value, list):
        for child in value:
            yield from elements(child, kind)
    elif isinstance(value, dict):
        if value.get("t") == kind:
            yield value["c"]
        yield from elements(value.get("c"), kind)


@unittest.skipUnless(shutil.which(PANDOC), "Requires Pandoc with Lua support")
class TestCitationBookmarks(unittest.TestCase):
    def test_read_back_repeated_and_distinct_sources(self):
        ids = ["aihflevel--qa-4", "doi-10-2147-cia-s493841#KF3", "aihflevel#KF4"]
        request = json.dumps({"ids": ids}).encode()
        command = ["node", "scripts/cited_writing.cjs"]
        checked = json.loads(subprocess.check_output(command, input=request, cwd=ROOT))
        expected = ["https://doi.org/" + c["doi"] for c in checked["claims"]]
        self.assertEqual(len(set(expected)), 2)
        source = subprocess.check_output(command + ["--pandoc"], input=request, cwd=ROOT)
        doc = pandoc(source, "markdown-smart", "docx", "--citeproc", FILTER)
        raw = pandoc(source, "markdown-smart", "docx", "--citeproc")
        self.assertEqual(pandoc(doc, "docx", "plain"), pandoc(raw, "docx", "plain"))
        blocks = json.loads(pandoc(doc, "docx", "json"))["blocks"]
        refs = {}
        links = [dest[0][1:] for _, _, dest in elements(blocks, "Link") if dest[0].startswith("#")]
        for para in elements(blocks, "Para"):
            urls = [dest[0] for _, _, dest in elements(para, "Link")]
            for (key, _, _), _ in elements(para, "Span"):
                if key:
                    self.assertNotIn(key, refs)
                    refs[key] = [url for url in urls if url.startswith("https://doi.org/")]
        self.assertEqual([refs.get(key) for key in links], [[url] for url in expected])
        self.assertEqual(len(set(links)), 2)
        self.assertEqual(pandoc(source, "markdown-smart", "html", "--citeproc", FILTER),
                         pandoc(source, "markdown-smart", "html", "--citeproc"))

    def test_leave_unrelated_bookmarks_alone(self):
        source = b'::: {#ref-note .csl-entry}\nOrdinary paragraph.\n:::\n'
        def read_back(*options):
            return pandoc(pandoc(source, "markdown", "docx", *options), "docx", "json")
        self.assertEqual(read_back(FILTER), read_back())


if __name__ == "__main__":
    unittest.main()
