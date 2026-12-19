"""Offline coverage for section-aware, article-specific citation shortcuts."""
import json
import re
import unittest

from build_publications import reading_rail
from evidence_presentation import PILOT_DOIS, STYLESHEET
from sync_common import ROOT


class ArticleShortcuts(unittest.TestCase):
    def test_scholarly_first_pages_keep_order_and_link_to_their_own_sources(self):
        papers = json.loads((ROOT / "publications.json").read_text(encoding="utf-8"))
        records = json.loads((ROOT / "data/scholarly_identifiers.json").read_text(encoding="utf-8"))["papers"]
        selected = {p["doi"]: p for p in papers if p.get("doi") in PILOT_DOIS}
        self.assertEqual(set(selected), PILOT_DOIS)
        for doi, paper in selected.items():
            with self.subTest(doi=doi):
                page = (ROOT / "papers" / (paper["slug"] + ".html")).read_text(encoding="utf-8")
                self.assertEqual(page.count(STYLESHEET), 1)
                self.assertEqual(page.count('class="reading-rail"'), 1)
                self.assertEqual(page.count('href="#article-shortcuts"'), 1)
                self.assertEqual(page.count('id="article-shortcuts"'), 1)
                article, rest = page.split("</article></main>", 1)
                order = ['class="paper-geo-v2__authors"', 'id="official-abstract"',
                         'data-v2-section="research-question"', 'id="ev-summary"',
                         'id="cite-this-paper"', 'data-v2-section="evidence-snapshot"']
                positions = [article.index(marker) for marker in order]
                self.assertEqual(positions, sorted(positions))
                rail = rest.split('<aside class="reading-rail"', 1)[1].split("</aside>", 1)[0]
                anchors = re.findall('href="#([^"]+)"', rail)
                self.assertIn("ev-findings", anchors)
                self.assertIn("cite-this-paper", anchors)
                for anchor in anchors:
                    self.assertEqual(article.count(f' id="{anchor}"'), 1)
                ids = records[doi]
                self.assertCountEqual(re.findall('href="(https://[^"]+)"', rail), [
                    f"https://doi.org/{doi}",
                    f"https://pubmed.ncbi.nlm.nih.gov/{ids['pmid']}/",
                    f"https://pmc.ncbi.nlm.nih.gov/articles/{ids['pmcid']}/",
                ])

    def render(self, content, sections, identifiers=None, abstract=False):
        return reading_rail('10.1234/paper', 'One & Two', '2026', identifiers or {},
                            content, sections, abstract)

    def test_missing_abstract_and_different_matrix(self):
        html = self.render(
            {'study_profile': {'profile_type': 'narrative_review',
                               'narrative_genre': 'correspondence'}},
            '<section id="ev-summary"></section><section id="ev-findings"></section>'
            '<section id="chronotherapy-evidence-matrix"></section>')
        self.assertIn('href="#ev-summary"', html)
        self.assertIn('href="#ev-findings">Key arguments<', html)
        self.assertIn('href="#chronotherapy-evidence-matrix"', html)
        for target in ('#official-abstract', '#evidence-matrix', '#qa', '#ev-scope'):
            self.assertNotIn('href="' + target + '"', html)
        self.assertIn('One &amp; Two', html)

    def test_referenced_article_does_not_supply_own_identifiers(self):
        html = self.render({}, '<a href="https://pmc.ncbi.nlm.nih.gov/articles/PMC123/">Later report</a>',
                           {'publisher_url': 'https://publisher.example/other'})
        self.assertIn('href="https://doi.org/10.1234/paper"', html)
        self.assertIn('href="#cite-this-paper"', html)
        self.assertNotIn('PMC123', html)
        self.assertNotIn('publisher.example', html)

    def test_verified_sources_and_available_sections_only(self):
        html = self.render({}, '<section id="ev-findings"></section><section id="qa"></section>',
                           {'pmid': '101', 'pmcid': 'PMC202'}, abstract=True)
        self.assertIn('href="#ev-findings">Key findings<', html)
        self.assertIn('href="#qa"', html)
        self.assertIn('href="#official-abstract"', html)
        self.assertIn('href="https://pubmed.ncbi.nlm.nih.gov/101/"', html)
        self.assertIn('href="https://pmc.ncbi.nlm.nih.gov/articles/PMC202/"', html)
        self.assertNotIn('href="#evidence-matrix"', html)


if __name__ == '__main__':
    unittest.main()
