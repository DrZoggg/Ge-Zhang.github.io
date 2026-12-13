"""Regression checks for visible attribution in isolated V2 evidence blocks."""
import html
import json
from pathlib import Path
import re
import unittest

import build_publications as publications


class EvidenceAttributionTest(unittest.TestCase):
    def test_jci_blocks(self):
        path = Path(__file__).resolve().parents[1] / "data/deep_geo/doi-10-1172-jci194175.json"
        content = json.loads(path.read_text(encoding="utf-8"))
        page = publications.render_deep_v2_html(content, [])
        md = publications.render_deep_v2_markdown(content, [])
        finding = content["key_findings"][0]
        qa = content["qa"][0]
        doi = content["doi"]
        self.assertEqual(qa["evidence_refs"], [finding["id"]])
        for attr, heading, text in (
            ('id="qa-1"', qa["question"], qa["answer"]),
            ('data-key-finding-id="KF1"', "KF1: " + finding["claim"], finding["context"]),
        ):
            article = page.split(attr, 1)[1].split("</article>", 1)[0]
            section = heading + md.split("### " + heading + "\n", 1)[1].split("\n##", 1)[0]
            self.assertIn(f'href="https://doi.org/{doi}">DOI {doi}</a>', article)
            self.assertIn(f"[DOI {doi}](https://doi.org/{doi})", section)
            for block in (html.unescape(re.sub(r"<[^>]*>", "", article)), section):
                self.assertIn(text, block)
                self.assertIn(finding["source_locator"], block)
                self.assertIn("KF1", block)
                self.assertEqual(block.count("DOI " + doi), 1)

    def test_direct_and_multiple_locators(self):
        refs = {"KF1": {"source_locator": "Table 1"}, "KF2": {"source_locator": "Figure 3"}}
        for markdown in (False, True):
            def source(**item):
                return publications.render_v2_source(item, "10.1172/jci194175", refs, markdown=markdown)

            direct = source(source_locator="Abstract")
            self.assertNotIn("KF", direct)
            self.assertIn("Abstract", direct)
            self.assertIn("DOI 10.1172/jci194175", direct)
            both = source(evidence_refs=["KF2", "KF1"], source_locator="Methods")
            self.assertIn("KF2, KF1", both)
            self.assertIn("Methods", both)
            self.assertLess(both.index("KF2 — Figure 3"), both.index("KF1 — Table 1"))
            duplicate = source(evidence_refs=["KF1"], source_locator="Table 1")
            self.assertEqual(duplicate.count("Table 1"), 1)
            self.assertNotIn("Source locator", source())


if __name__ == "__main__":
    unittest.main()
