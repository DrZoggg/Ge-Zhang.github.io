"""Literal reference placement in the optional JATS citation output."""
import json
from pathlib import Path
import subprocess
import sys
import unittest

READER = Path(__file__).parent / "jats-reader" / "jats_to_text.py"


def read(body, *flags):
    refs = "".join(
        f'<ref id="r{i}"><label>{i}</label><mixed-citation>Study {i}.'
        f'<pub-id pub-id-type="doi">10.1234/p{i}</pub-id></mixed-citation></ref>'
        for i in (1, 2, 3)
    )
    xml = f"<article><body><sec><title>Results</title><p>{body}</p></sec></body><back><ref-list>{refs}</ref-list></back></article>"
    return json.loads(subprocess.check_output(
        [sys.executable, "-B", str(READER), "-", *flags], input=xml.encode()))


class MarkerTests(unittest.TestCase):
    def context(self, body):
        return read(body, "--include-cited-references")["citation_contexts"][0]

    def test_distinct_claims_and_repeated_marker(self):
        body = ('Outcome <italic>A</italic> [<xref ref-type="bibr" rid="r2">2</xref>]. '
                'Outcome B<sup><xref ref-type="bibr" rid="r1"><bold>1</bold></xref></sup>. '
                'Again <xref ref-type="bibr" rid="r2">2</xref>.')
        ctx = self.context(body)
        runs = ctx["citation_segments"]
        self.assertEqual([s.get("text", s.get("marker")) for s in runs],
                         ["Outcome A [", "2", "]. Outcome B", "1", ". Again", "2", "."])
        self.assertEqual([s["reference_ids"] for s in runs if "marker" in s], [["r2"], ["r1"], ["r2"]])
        self.assertTrue(runs[3]["xref_locator"].endswith("/sup[1]/xref[1]"))
        self.assertNotEqual(runs[1]["xref_locator"], runs[5]["xref_locator"])
        self.assertNotIn("citation_contexts", read(body))
        self.assertEqual(read(body)["sections"], read(body, "--include-cited-references")["sections"])

    def test_mixed_citation_prose_keeps_its_source_and_role(self):
        body = 'See <xref ref-type="bibr" rid="r1">1</xref>.'
        out = read(body, "--include-cited-references")
        ref = out["bibliography_references"][0]
        self.assertIsNone(ref["title"])
        self.assertEqual(ref["citation_text"], "Study 1.")
        self.assertEqual(ref["identifiers"]["doi"], "10.1234/p1")
        linked = out["citation_contexts"][0]["references"][0]
        self.assertEqual(linked["citation_text"], ref["citation_text"])
        self.assertTrue(linked["citation_text_locator"].endswith("/ref[1]/mixed-citation[1]"))
        self.assertNotIn("citation_text", json.dumps(read(body)))

    def test_mixed_alternatives_preserve_order_and_tagged_title(self):
        refs = (
            '<ref id="a"><citation-alternatives>'
            '<mixed-citation>Lee. <italic>Cell</italic> states. <pub-id pub-id-type="pmid">12</pub-id>'
            '2024.<response>Foreign</response></mixed-citation>Outside'
            '<mixed-citation>Another rendering.</mixed-citation></citation-alternatives></ref>'
            '<ref id="b"><citation-alternatives><mixed-citation>Unparsed.</mixed-citation>'
            '<element-citation><article-title>Named</article-title></element-citation>'
            '</citation-alternatives></ref>'
            '<ref id="c"><mixed-citation><pub-id pub-id-type="pmid">14</pub-id></mixed-citation></ref>'
            '<ref id="d"><mixed-citation>Prose 10.1234/test</mixed-citation></ref>'
        )
        xml = f"<article><body><p>Body</p></body><back><ref-list>{refs}</ref-list></back></article>"
        out = json.loads(subprocess.check_output(
            [sys.executable, "-B", str(READER), "-", "--include-cited-references"], input=xml.encode()))
        a, b, c, d = out["bibliography_references"]
        self.assertEqual(a["citation_text"], "Lee. Cell states. 2024.")
        self.assertTrue(a["citation_text_locator"].endswith("/citation-alternatives[1]/mixed-citation[1]"))
        self.assertEqual(b["title"], "Named")
        self.assertNotIn("citation_text", b)
        self.assertNotIn("citation_text", c)
        self.assertFalse(d["identifiers"])
        self.assertIsNone(d["title"])

    def test_link_only_and_empty_alternatives_do_not_hide_a_readable_record(self):
        refs = (
            '<ref id="a"><citation-alternatives>'
            '<mixed-citation>doi: <pub-id pub-id-type="doi">10.1234/p1</pub-id>.</mixed-citation>'
            '<mixed-citation><ext-link ext-link-type="doi">10.1234/p1</ext-link></mixed-citation>'
            '<mixed-citation>Lee, et al. Limb development. 2024.</mixed-citation>'
            '</citation-alternatives></ref>'
            '<ref id="b"><citation-alternatives>'
            '<mixed-citation><article-title/>. J Med 2024.</mixed-citation>'
            '<mixed-citation><article-title>Cell <italic>growth</italic></article-title>. Journal.</mixed-citation>'
            '</citation-alternatives></ref>'
            '<ref id="c"><mixed-citation><article-title/>Smith. Embryology. J Med 2024.</mixed-citation></ref>'
        )
        xml = f"<article><body><p>Body</p></body><back><ref-list>{refs}</ref-list></back></article>"
        out = json.loads(subprocess.check_output(
            [sys.executable, "-B", str(READER), "-", "--include-cited-references"], input=xml.encode()))
        a, b, c = out["bibliography_references"]
        self.assertEqual(a["citation_text"], "Lee, et al. Limb development. 2024.")
        self.assertTrue(a["citation_text_locator"].endswith("/mixed-citation[3]"))
        self.assertEqual(a["identifiers"]["doi"], "10.1234/p1")
        self.assertEqual(b["title"], "Cell growth")
        self.assertNotIn("citation_text", b)
        self.assertIsNone(c["title"])
        self.assertEqual(c["citation_text"], "Smith. Embryology. J Med 2024.")

    def test_ranges_foreign_material_and_unknowns(self):
        ctx = self.context('Range <xref ref-type="bibr" rid="r1">1</xref>–<xref ref-type="bibr" rid="r3">3</xref>. '
                           '<xref ref-type="fig" rid="fig1">Fig. 1</xref>Then '
                           '<xref ref-type="bibr" rid="r1 missing">1,4</xref> and <xref ref-type="bibr">?</xref>.'
                           '<response><xref ref-type="bibr" rid="foreign">8</xref></response>End.')
        runs = ctx["citation_segments"]
        self.assertEqual([s["marker"] for s in runs if "marker" in s], ["1", "3", "1,4", "?"])
        self.assertEqual([s["reference_ids"] for s in runs if "marker" in s],
                         [["r1"], ["r3"], ["r1", "missing"], []])
        self.assertIn("r2", ctx["reference_ids"])
        self.assertEqual(ctx["unresolved_reference_ids"], ["missing"])
        self.assertTrue(runs[-1]["text"].endswith("End."))


if __name__ == "__main__":
    unittest.main()
