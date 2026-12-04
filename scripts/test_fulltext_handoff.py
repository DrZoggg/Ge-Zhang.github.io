"""Verify source identity and actual text handoff through the existing exports."""
import copy
import hashlib
import json
import subprocess
import unittest
from urllib.parse import urlparse

from citation_common import load_citation_metadata, validate_fulltext_text
from sync_common import ROOT


class FulltextHandoffTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.items = json.loads((ROOT / 'publications.json').read_text(encoding='utf-8'))
        cls.doi = '10.1016/j.medd.2026.100004'
        cls.paper = next(p for p in cls.items if p.get('doi') == cls.doi)
        cls.metadata = load_citation_metadata(cls.items)
        cls.record = cls.metadata[cls.doi]
        cls.source = cls.record['fulltext_text']

    def test_same_reviewed_source_bytes_and_identity(self):
        relative = urlparse(self.source['url']).path.lstrip('/')
        raw = (ROOT / relative).read_bytes()
        original = subprocess.check_output(['git', 'show', 'HEAD:' + relative], cwd=ROOT)
        self.assertEqual(raw, original)
        self.assertEqual(hashlib.sha256(raw).hexdigest(), self.source['sha256'])
        self.assertIn('Formal DOI: https://doi.org/' + self.doi, raw.decode('utf-8'))
        self.assertIn('Figure artwork', raw.decode('utf-8'))
        self.assertEqual(self.source['version'], 'publisher_html_text_extract')

    def test_identity_or_provenance_conflicts_rejected(self):
        for changes in [
            {'doi': '10.1097/re9.0000000000000037'},
            {'version': 'publisher_accepted_manuscript'},
            {'content_type': 'text/html'},
            {'sha256': '0' * 64},
            {'source_url': 'https://example.org/unverified'},
            {'url': self.source['url'] + '?different=1'},
            {'license_url': 'https://example.org/permission'},
            {'captured_at': '2026-10-27T08:48:14Z'},
        ]:
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                validate_fulltext_text(dict(self.source, **changes), self.paper,
                                       self.record['verified_sources'])

    def test_one_source_reaches_existing_index_question_export_and_reader_links(self):
        index = json.loads((ROOT / 'paper_index.json').read_text(encoding='utf-8'))['papers']
        questions = json.loads((ROOT / 'research/questions.json').read_text(encoding='utf-8'))
        works = questions['works']
        for collection in [index, works]:
            row = next(p for p in collection if p.get('doi') == self.doi)
            self.assertEqual(row['fulltext_text'], self.source)
            self.assertEqual(row['title'], self.paper['title'])
        slug = self.paper['slug']
        page = (ROOT / 'papers' / (slug + '.html')).read_text(encoding='utf-8')
        md = (ROOT / 'papers' / (slug + '.md')).read_text(encoding='utf-8')
        ris = (ROOT / 'citations' / (slug + '.ris')).read_text(encoding='utf-8')
        self.assertIn('type="text/plain" href="' + self.source['url'] + '"', page)
        self.assertIn('[Read publisher text](' + self.source['url'] + ')', md)
        self.assertIn(self.source['scope'], md)
        self.assertIn('L2  - ' + self.source['url'], ris)
        self.assertIn('DO  - ' + self.doi, ris)

    def test_existing_cr_and_pdf_sources_survive_question_export(self):
        questions = json.loads((ROOT / 'research/questions.json').read_text(encoding='utf-8'))
        cr = next(w for w in questions['works'] if w.get('doi') == '10.1097/re9.0000000000000037')
        self.assertEqual(cr['fulltext_html'], self.metadata[cr['doi']]['fulltext_html'])
        self.assertEqual(cr['fulltext_pdf'], self.metadata[cr['doi']]['fulltext_pdf'])
        self.assertEqual(cr['fulltext_html']['version'], 'publisher_accepted_manuscript')


if __name__ == '__main__':
    unittest.main()
