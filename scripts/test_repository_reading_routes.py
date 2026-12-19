"""Validate explicit repository provenance without changing scientific notes."""
import copy
import hashlib
import json
import unittest
from unittest.mock import patch
from sync_common import ROOT
import limited_evidence as notes


class RepositoryReadingRoutes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doi = '10.1016/j.gendis.2026.102480'
        # This paper moved to V2. Exercise the original limited-note validator
        # against its last annotated note (3059c03), independent of the live tier.
        fixtures = ROOT / 'scripts/fixtures'
        intake = fixtures / 'verified_work_intake_20261105.json'
        audit = json.loads(intake.read_text(encoding='utf-8'))['papers'][cls.doi]
        cls.publication = dict(audit['identity'], paper_geo_status='none')
        cls.note_digest = audit['note_sha256']
        with patch.object(notes, 'PATH', fixtures / 'repository_preproof.json'):
            cls.record = notes.load([cls.publication])[cls.doi]

    def test_current_article_keeps_the_versioned_repository_link(self):
        publications = json.loads((ROOT / 'publications.json').read_text(encoding='utf-8'))
        article = next(p for p in publications if p.get('doi') == self.doi)
        self.assertEqual(article['paper_geo_status'], 'v2')
        self.assertNotIn(self.doi, notes.load(publications))
        with self.assertRaises(ValueError):
            notes.validate_record(self.doi, self.record, article)
        pdf = self.record['sources'][0]['url']
        label = 'Full text PDF · Journal Pre-proof (Cardiff)'
        page = ROOT / 'papers' / self.publication['slug']
        self.assertIn(f'href="{pdf}">{label}</a>', page.with_suffix('.html').read_text(encoding='utf-8'))
        self.assertIn(f'[{label}]({pdf})', page.with_suffix('.md').read_text(encoding='utf-8'))

    def test_annotation_preserves_rendered_scientific_text(self):
        before = copy.deepcopy(self.record)
        before['sources'][0].pop('reading_route')
        canonical = json.dumps(before, ensure_ascii=False, sort_keys=True, separators=(',', ':'))
        self.assertEqual(hashlib.sha256(canonical.encode()).hexdigest(), self.note_digest)
        notes.validate_record(self.doi, before, self.publication)
        for render in [notes.render_html, notes.render_markdown]:
            self.assertEqual(render(before), render(self.record))

    def test_wrong_identity_or_ambiguous_version_cannot_be_published(self):
        invalid = [None, {}, {'kind': 'metadata', 'doi': self.doi, 'version': 'journal_pre_proof'},
                   {'kind': 'institutional_repository_pdf', 'doi': '10.0000/other', 'version': 'journal_pre_proof'},
                   {'kind': 'institutional_repository_pdf', 'doi': self.doi, 'version': 'unknown'},
                   {'kind': 'institutional_repository_pdf', 'doi': self.doi, 'version': []}]
        for route in invalid:
            with self.subTest(route=route):
                record = copy.deepcopy(self.record)
                record['sources'][0]['reading_route'] = route
                with self.assertRaises(ValueError):
                    notes.validate_record(self.doi, record, self.publication)

    def test_local_signed_or_metadata_urls_cannot_be_published_as_pdfs(self):
        for url in ['file:///private/copy.pdf', 'https://example.org/paper.pdf?token=secret',
                    'https://api.crossref.org/works/' + self.doi, 'https://example.org/paper.pdf#page=2',
                    'https://user:secret@example.org/paper.pdf']:
            with self.subTest(url=url):
                record = copy.deepcopy(self.record)
                record['sources'][0]['url'] = url
                with self.assertRaises(ValueError):
                    notes.validate_record(self.doi, record, self.publication)


if __name__ == '__main__':
    unittest.main()
