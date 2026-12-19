"""Offline coverage for section-aware, article-specific citation shortcuts."""
import unittest

from build_publications import reading_rail


class ArticleShortcuts(unittest.TestCase):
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
