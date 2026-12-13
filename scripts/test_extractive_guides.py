"""Source-bound extraction and fail-closed selection; not scientific proof."""
import copy
import html
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import research_guides as g


class ExtractiveGuideTests(unittest.TestCase):
    def setUp(self): self.data = g.load_comparisons()[0]

    def test_verbatim_profile_scope_answers_and_source_locator_parity(self):
        packet = g.comparison_packet(self.data)
        page, md, raw = g.render_comparison(packet)
        self.assertEqual(json.loads(raw), packet)
        g.validate_page(page, packet['canonical_url'])
        self.assertEqual(len({s['evidence_unit'] for s in packet['studies']}), 3)
        for row,s in zip(self.data['studies'], packet['studies']):
            c = json.loads((g.ROOT/row['source_json']).read_text(encoding='utf-8'))
            for key in ('study_profile','evidence_scope','limitations'):
                self.assertEqual(c[key], s[key])
            for n,qa in zip(row['qa_indices'],s['selected_questions']):
                original = c['qa'][n-1]
                for key in original: self.assertEqual(original[key], qa[key])
                self.assertIn(html.escape(qa['answer']), page)
                self.assertIn(qa['answer'], md)
                self.assertIn(qa['answer_url'],page)
                for ref in qa['supporting_evidence']:
                    self.assertEqual(ref,next(f for f in c['key_findings'] if f['id']==ref['id']))
                    self.assertIn(html.escape(ref['source_locator']), page)
                    self.assertIn(ref['source_locator'],md)
            self.assertIn(c['study_profile']['counting_note'],md)
            for limit in c['limitations']: self.assertIn(limit,md)
        self.assertIn('not a systematic review',packet['scope'])
        self.assertNotIn('ScholarlyArticle',page)

    def test_original_figure_and_workbook_routes_preserve_source_identity(self):
        guides = {d['slug']: d for d in g.load_comparisons()}
        for slug, doi, fragment, urls in (
                ('circadian-evidence-levels', '10.1038/s41598-024-65236-5', 'Fig. 3A-E',
                 ('https://www.nature.com/articles/s41598-024-65236-5/figures/3',)),
                ('circadian-evidence-levels', '10.1038/s41598-024-65236-5', 'Fig. 4B',
                 ('https://www.nature.com/articles/s41598-024-65236-5/figures/4',)),
                ('pulmonary-hypertension-cell-state-evidence', '10.1186/s10020-024-00963-z',
                 'Additional file 13, Table S7', ('10020_2024_963_MOESM13_ESM.xlsx',
                                                 'https://doi.org/10.6084/m9.figshare.27312363.v1'))):
            with self.subTest(slug=slug, locator=fragment):
                packet = g.comparison_packet(guides[slug])
                study = next(s for s in packet['studies'] if s['doi'] == doi)
                locator = next(f['source_locator'] for q in study['selected_questions']
                               for f in q['supporting_evidence'] if fragment in f['source_locator'])
                page, md, _ = g.render_comparison(packet)
                for url in urls:
                    self.assertIn(url, page)
                    self.assertIn(url, md)
                    self.assertIn(url, g.supporting_locator(locator, doi))
                    self.assertNotIn(url, g.supporting_locator(locator, '10.1000/unrelated'))
                    self.assertNotIn(url, g.supporting_locator('Fig. 4', doi))

    def test_cancer_survival_routes_and_conflicting_source_statistics(self):
        from evidence_presentation import guide_navigation
        guide = next(d for d in g.load_comparisons() if d['slug'] == 'circadian-evidence-levels')
        packet = g.comparison_packet(guide)
        page, md, _ = g.render_comparison(packet)
        nav = packet['evidence_navigation']
        self.assertIn('stage and treatment', nav['intro'])
        self.assertEqual([row['role'] for row in nav['rows']],
                         ['Colorectal cancer', 'Hepatocellular carcinoma', 'Lung adenocarcinoma'])
        for row, doi in zip(nav['rows'], ('10.1038/s41698-026-01699-1',
                                         '10.1016/j.joim.2025.06.003', '10.71321/fy14v342')):
            self.assertEqual({link['doi'] for link in row['links']}, {doi})
            self.assertIn('https://doi.org/' + doi, md[:6000])
            self.assertIn(packet['canonical_url'] + '#' + nav['id'], guide_navigation(doi))
            for link in row['links']:
                self.assertIn(link['answer_url'], page)
                self.assertTrue(link['supporting_evidence'])
        crc = nav['rows'][0]['links'][0]
        locator = crc['supporting_evidence'][0]['source_locator']
        for fact in ('Fig. 3B', 'P<0.01', 'P=0.03472'):
            self.assertIn(fact, locator)

    def test_changed_selection_cannot_silently_publish(self):
        changed = copy.deepcopy(self.data)
        changed['studies'][0]['qa_indices'] = [1]
        with self.assertRaisesRegex(ValueError,'contract'): g.comparison_packet(changed)

    def test_scientific_source_drift_fails_even_if_selection_unchanged(self):
        original = Path.read_text
        source = self.data['studies'][0]['source_json']
        def read(path,*args,**kwargs):
            text = original(path,*args,**kwargs)
            if path.as_posix().endswith(source):
                c = json.loads(text); c['qa'][1]['answer'] += ' Unreviewed assertion.'
                return json.dumps(c)
            return text
        with patch.object(Path,'read_text',read):
            with self.assertRaisesRegex(ValueError,'source changed'): g.comparison_packet(self.data)

    def test_known_scope_traps_kept_with_source_identity(self):
        packet = g.comparison_packet(self.data)
        ihd, crc, review = packet['studies']
        self.assertIn('not 436 independent patients',ihd['study_profile']['counting_note'])
        self.assertIn('not to CRC diagnosis or patient-level prediction',crc['selected_questions'][1]['answer'])
        self.assertIn('not a systematic count of independent studies',review['selected_questions'][2]['answer'])
        self.assertTrue(all(s['doi_url'].endswith(s['doi']) for s in packet['studies']))


if __name__ == '__main__': unittest.main()
