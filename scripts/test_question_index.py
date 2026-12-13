"""One faithful question route per current V2, without new scientific prose."""
import json
import hashlib
import html
import tempfile
import re
import copy
import unittest
from pathlib import Path
from sync_common import ROOT
from test_machine_interfaces import Document, local
from urllib.parse import urlparse

def validate_questions():
    items=json.loads((ROOT/'publications.json').read_text(encoding='utf-8'))
    rows=json.loads((ROOT/'research/questions.json').read_text(encoding='utf-8'))['questions']
    expected={p['doi'] for p in items if p['paper_geo_status']=='v2'}
    assert {r['doi'] for r in rows}==expected and len(rows)==len(expected)
    assert len({r['question'] for r in rows})==len(rows)
    page=(ROOT/'research/questions.html').read_text(encoding='utf-8');document=Document(page)
    assert 'research program' in page and 'reviewed findings and original-paper sources' in page
    assert str(len(rows)) + ' full evidence pages' in page and 'Machine-readable question index' in page
    assert page.count('<strong>Does not establish:</strong>') == len(rows)
    assert 'FAQPage' not in page and 'QAPage' not in page and 'ScholarlyArticle' not in page
    for row in rows:
        file,pointer=row['source'].split('#')
        source=json.loads((ROOT/file).read_text(encoding='utf-8'))
        for key in pointer.strip('/').split('/'):
            source=source[int(key)] if isinstance(source,list) else source[key]
        assert source==row['question']
        target=Document(local(row['answer_url']).read_text(encoding='utf-8'))
        assert target.ids.count(urlparse(row['answer_url']).fragment)==1
        assert any(l.get('href')==row['answer_url'] for l in document.links)
        content=json.loads((ROOT/'data/deep_geo'/f'{row["id"]}.json').read_text(encoding='utf-8'))
        assert row['evidence_scope'] in content['evidence_scope']['does_not_establish']
        assert row['evidence_scope_kind'] == 'does_not_establish'
        assert row['concepts']==[v for values in content['concepts'].values() for v in values]
    return len(rows)
class QuestionTests(unittest.TestCase):
    def test_work_directory_preserves_identity_and_source_scoped_answers(self):
        data = json.loads((ROOT/'research/questions.json').read_text(encoding='utf-8'))
        config = json.loads((ROOT/'data/site_config.json').read_text(encoding='utf-8'))
        previews = config['question_record_answers']
        page = (ROOT/'research/questions.html').read_text(encoding='utf-8')
        directory = re.search(r'<section id="all-paper-records"[^>]*>(.*?)</section>', page, re.S)[1]
        entries = re.findall(r'<li>(.*?)</li>', directory, re.S)
        self.assertEqual(len(entries), len(data['works']))
        answers = {q['id']: q for q in data['all_questions']}
        for work, entry in zip(data['works'], entries):
            with self.subTest(work=work['id']):
                self.assertIn(html.escape(work['title']), entry)
                self.assertIn(html.escape(work['type']), entry)
                self.assertEqual(' · Q&amp;A)' in entry, work['paper_geo_status'] == 'v2')
                expected = [work['paper_url']]
                if work['doi']:
                    expected.append('https://doi.org/' + work['doi'])
                    self.assertIn('>DOI ' + html.escape(work['doi']) + '</a>', entry)
                else:
                    self.assertNotIn('>DOI ', entry)
                findings = {f['id']: f for f in work['key_findings']}
                if work['id'] in previews:
                    if work.get('pmcid'):
                        expected.append('https://pmc.ncbi.nlm.nih.gov/articles/' + work['pmcid'] + '/')
                    if (work.get('fulltext_text') or {}).get('version') == 'publisher_html_text_extract':
                        expected.append(work['fulltext_text']['url'])
                for aid in previews.get(work['id'], []):
                    q = answers[aid]
                    self.assertEqual(q['work_id'], work['id'])
                    self.assertIn(html.escape(work['study_profile']['study_design']), entry)
                    self.assertIn(html.escape(q['question']), entry)
                    self.assertIn(html.escape(q['answer']), entry)
                    expected.append(q['answer_url'])
                    if q.get('source_locator'):
                        self.assertIn(html.escape(q['source_locator']), entry)
                        for anchor in re.findall(r'\b(?:Par|p)\d+\b', q['source_locator']):
                            expected.append(f"https://pmc.ncbi.nlm.nih.gov/articles/{work['pmcid']}/#{anchor}")
                    for fid in q['evidence_refs']:
                        self.assertIn(html.escape(findings[fid]['source_locator']), entry)
                        expected.append(findings[fid]['evidence_url'])
                self.assertEqual([a['href'] for a in Document(entry).links], expected)

    def test_record_comparison_rejects_mixed_studies_and_wrong_doi(self):
        from scholarly_discovery import question_directories
        data = json.loads((ROOT/'research/questions.json').read_text(encoding='utf-8'))
        config = json.loads((ROOT/'data/site_config.json').read_text(encoding='utf-8'))
        medd = next(w for w in data['works'] if w['id'] == 'doi-10-1016-j-medd-2026-100004')
        original = medd['fulltext_text']['doi']
        medd['fulltext_text']['doi'] = '10.1038/s41467-024-50415-9'
        with self.assertRaisesRegex(ValueError, 'Inconsistent archived publication'):
            question_directories(config, data)
        medd['fulltext_text']['doi'] = original
        config['question_record_answers'] = {'olink-dcm': ['aihflevel--qa-3']}
        with self.assertRaisesRegex(ValueError, 'does not belong'):
            question_directories(config, data)
        config['question_record_answers'] = {}
        work = next(w for w in data['works'] if w['id'] == 'olink-dcm')
        work['doi_url'] = 'https://doi.org/10.1038/s41467-024-50415-9'
        with self.assertRaisesRegex(ValueError, 'Inconsistent DOI'):
            question_directories(config, data)

    def test_source_bound_routes(self):validate_questions()
    def test_task_controls_precede_the_static_directory_and_retain_all_themes(self):
        payload=json.loads((ROOT/'research/questions.json').read_text(encoding='utf-8'))
        page=(ROOT/'research/questions.html').read_text(encoding='utf-8')
        chooser=re.search(r'<details class="intent-picker" id="research-topic-navigation">(.*?)</details>',page,re.S)[1]
        links=[link['href'] for link in Document(chooser).links if link.get('href','').startswith('#intent-')]
        self.assertEqual(links,['#intent-'+intent['id'] for intent in payload['intents']])
        self.assertLess(page.index('id="pubSearch"'),page.index('id="research-topic-navigation"'))
        self.assertLess(page.index('id="research-topic-navigation"'),page.index('id="focused-evidence-guides"'))
        self.assertEqual(page.count('id="pubSearch"'),1)
        self.assertIn('query text is not sent to a server',page)
    def test_plain_text_directory_reachable_before_long_sections(self):
        page = (ROOT/'research/questions.html').read_text(encoding='utf-8')
        before = page.split('id="focused-evidence-guides"', 1)[0]
        target = '../llms-full.txt'
        self.assertEqual([link.get('href') for link in Document(before).links
                          if link.get('href') == target], [target])
        catalogue = (ROOT/'research'/target).read_text(encoding='utf-8')
        data = json.loads((ROOT/'research/questions.json').read_text(encoding='utf-8'))
        records = catalogue.split('\n## ')[1:]
        self.assertEqual(len(records), len(data['works']))
        by_url = {r['paper_url']: r for r in data['works']}
        for record in records:
            url = next(line[8:] for line in record.splitlines() if line.startswith('- HTML: '))
            work = by_url.pop(url)
            self.assertEqual(record.splitlines()[0], work['title'])
            if work.get('doi'):
                self.assertIn('- DOI: ' + work['doi'], record.splitlines())
        self.assertFalse(by_url)

    def test_guide_names_and_original_rna_evidence_are_links(self):
        from research_guides import directory_links
        data = json.loads((ROOT/'research/questions.json').read_text(encoding='utf-8'))
        page = (ROOT/'research/questions.html').read_text(encoding='utf-8')
        early = page.split('id="all-paper-records"', 1)[0]
        for url, title in directory_links():
            self.assertIn('<a href="' + html.escape(url, quote=True) + '">' + html.escape(title) + '</a>', early)
        queries = {q['id']: q for group in data['intents'] for q in group['focused_queries']}
        works = {w['id']: w for w in data['works']}
        for key, fragment in [('dcm-vesicle-rna-1', 'jcmm70258-sec-0009'),
                              ('cardiac-microrna-delivery-1', 's0003-s2003')]:
            query = queries[key]
            work = works[query['work_refs'][0]['work_id']]
            source = query['related_sources'][0]
            self.assertEqual(source['doi'].lower(), work['doi'].lower())
            self.assertEqual(source['url'], 'https://pmc.ncbi.nlm.nih.gov/articles/' + work['pmcid'] + '/#' + fragment)
            self.assertIn(source['url'], early)

    def test_aneurysm_question_pairs_circulating_proteins_and_tissue_profiles(self):
        data = json.loads((ROOT/'research/questions.json').read_text(encoding='utf-8'))
        query, = [q for group in data['intents'] for q in group['focused_queries']
                  if q['id'] == 'cardiovascular-biomarkers-2']
        for term in ('circulating extracellular vesicle proteins', 'tissue T cells', 'abdominal aortic aneurysm'):
            self.assertIn(term, query['question'])
        self.assertIn('腹主动脉瘤', query['question_zh'])
        ev, tissue = query['work_refs']
        self.assertEqual(ev['doi'].lower(), '10.1111/jcmm.70725')
        self.assertEqual(tissue['doi'].lower(), '10.1186/s12915-025-02400-x')
        self.assertEqual(tissue['question_ids'], [tissue['work_id'] + '--qa-' + n for n in ('1', '2')])
        self.assertEqual(tissue['preview_question_id'], tissue['question_ids'][0])

    def test_vascular_comparisons_keep_roles_and_citing_review_separate(self):
        payload = json.loads((ROOT/'research/questions.json').read_text(encoding='utf-8'))
        queries = {q['id']: q for group in payload['intents'] for q in group['focused_queries']}
        page = (ROOT/'research/questions.html').read_text(encoding='utf-8')
        early = page.split('id="all-paper-records"', 1)[0]
        for key, expected in {
            'multiomics-subtypes-3': [('10.1186/s10020-024-00963-z', 'PAH endothelial pseudotime, Fig. 4'),
                                      ('10.1186/s12931-024-02978-w', 'PH immune estimates, Fig. S3')],
            'vascular-cell-states-3': [('10.1172/jci194175', 'KLF4 turnover, Figs. 7–8'),
                                       ('10.1093/eurheartj/ehaf523', 'MERTK rescue, Fig. 5')],
        }.items():
            entry = early.split(f'data-early-focused-query="{key}">', 1)[1].split('</li>', 1)[0]
            refs = queries[key]['work_refs']
            self.assertEqual([(r['doi'].lower(), r['index_label']) for r in refs], expected)
            for ref in refs:
                self.assertIn(f'<a href="{ref["paper_url"]}">{ref["index_label"]} · {ref["doi"]}</a>', entry)
        lung = queries['multiomics-subtypes-3']['work_refs'][1]
        self.assertEqual(lung['preview_question_id'], lung['work_id'] + '--qa-3')
        self.assertEqual(lung['finding_previews'][0]['id'], 'KF2')
        guide = json.loads((ROOT/'research/pulmonary-hypertension-cell-state-evidence.json').read_text(encoding='utf-8'))
        role, = [r for r in guide['research_use']['study_roles'] if r['work_id'] == lung['work_id']]
        self.assertIn('48 and 10 (Results, paragraph accompanying Figure 3E)', role['text'])
        self.assertIn('activated dendritic cells (Supplementary Figure S3)', role['text'])
        review, = queries['vascular-cell-states-3']['related_sources']
        self.assertEqual(review['doi'], '10.1016/j.cophys.2026.101000')
        self.assertEqual(review['url'], 'https://pmc.ncbi.nlm.nih.gov/articles/PMC13855292/#R47')
        self.assertIn('10.1172/JCI194175', review['locator'])
        for q in queries.values():
            for src in q.get('related_sources', []):
                if 'index_label' in src:
                    self.assertIn(f'<a href="{src["url"]}">{html.escape(src["index_label"])}</a>', early)
                    self.assertIn(html.escape(src['title']), page)
                    self.assertIn(html.escape(src['locator']), page)

    def test_review_pointers_distinguish_original_experiments_and_abstract_scope(self):
        data = json.loads((ROOT/'research/questions.json').read_text(encoding='utf-8'))
        queries = {q['id']: q for group in data['intents'] for q in group['focused_queries']}
        page = (ROOT/'research/questions.html').read_text(encoding='utf-8')
        for key, doi, scope in [('tumour-immunity-therapy-3', '10.1016/j.canlet.2024.217079', 'Review abstract'),
                                ('vascular-biomaterials-engineering-1', '10.18063/ijb.740', 'Review §§3.1–3.2')]:
            ref, = queries[key]['work_refs']
            self.assertEqual(ref['doi'].lower(), doi)
            self.assertTrue(ref['index_label'].startswith(scope))
            entry = page.split(f'data-early-focused-query="{key}">', 1)[1].split('</li>', 1)[0]
            self.assertIn(f'{ref["index_label"]} · {ref["doi"]}</a>', entry)
        self.assertFalse(queries['tumour-immunity-therapy-3']['work_refs'][0]['question_ids'])
        template, tube = queries['vascular-biomaterials-engineering-1']['related_sources']
        bath, fresh = queries['vascular-biomaterials-engineering-2']['related_sources']
        for source, doi, number in [(template, '10.3390/ma11091581', 66),
                                    (tube, '10.1016/j.biomaterials.2016.07.038', 175),
                                    (fresh, '10.1126/sciadv.1500758', 196)]:
            self.assertEqual(source['doi'], doi)
            self.assertIn(f'ref. {number}', source['index_label'])
            self.assertIn(f'reference {number}', source['locator'])
        self.assertTrue(fresh['url'].endswith('/PMC4646826/#F3'))
        self.assertIn('Retained support', bath['index_label'])

    def test_als_index_distinguishes_shared_series_from_original_sampling(self):
        payload = json.loads((ROOT/'research/questions.json').read_text(encoding='utf-8'))
        query = next(q for i in payload['intents'] for q in i['focused_queries']
                     if q['id'] == 'als-molecular-biomarkers-1')
        paper, = query['work_refs']
        peer, original = query['related_sources']
        page = (ROOT/'research/questions.html').read_text(encoding='utf-8')
        entry = page.split('data-early-focused-query="als-molecular-biomarkers-1">', 1)[1].split('</li>', 1)[0]
        self.assertIn('GSE112676 development → GSE112680 evaluation', paper['index_label'])
        self.assertIn('Fig. 5K', paper['index_label'])
        self.assertIn(f"{paper['index_label']} · 10.1016/j.isci.2025.114320</a>", entry)
        self.assertIn('same two series', peer['index_label'])
        self.assertIn('GSE112681', original['index_label'])
        for src, doi in [(peer, '10.1007/s12021-026-09780-7'), (original, '10.1371/journal.pone.0198874')]:
            self.assertEqual(src['doi'], doi)
            self.assertIn(f"""href="{src['url']}">{src['index_label']}</a>""", entry)

    def test_question_directory_keeps_short_original_routes(self):
        page = (ROOT/'research/questions.html').read_text(encoding='utf-8')
        first = page.split('id="focused-evidence-guides"', 1)[0]
        self.assertIn('for="pubSearch"', first)
        self.assertIn('query text is not sent to a server', first)
        self.assertIn('No answer is generated', first)
        self.assertIn('text/plain', first)
        # A longer intro previously pushed a DOI beyond a 25k-character reader.
        # This checks the static copy only. Verify conversion budgets on the live output.
        intro = first.split('<main', 1)[1].split('>', 1)[1].rsplit('<section', 1)[0]
        intro = re.sub(r'<noscript>.*?</noscript>|<details .*?</details>', '', intro, flags=re.S)
        visible = ' '.join(html.unescape(re.sub('<[^<>]+>', ' ', intro)).split())
        self.assertLessEqual(len(visible), 520)

    def test_early_focused_index_preserves_reviewed_labels_and_every_paper_relationship(self):
        payload=json.loads((ROOT/'research/questions.json').read_text(encoding='utf-8'))
        page=(ROOT/'research/questions.html').read_text(encoding='utf-8')
        block=re.search(r'<section id="reviewed-focused-questions"[^>]*>(.*?)</section>',page,re.S)[1]
        self.assertIn('Focused question-to-paper index',block)
        self.assertIn('available evidence, source locators and study scope',block)
        entries=re.findall(r'<li data-early-focused-query="([^"]+)">(.*?)</li>',block,re.S)
        queries=[q for intent in payload['intents'] for q in intent['focused_queries']]
        queries += payload.get('additional_front_qa_refs', [])
        self.assertEqual([qid for qid,_ in entries],[q['id'] for q in queries])
        self.assertEqual(len({qid for qid,_ in entries}),len(entries))
        config = json.loads((ROOT/'data/site_config.json').read_text(encoding='utf-8'))
        preview_ids = set(config.get('question_index_source_previews', []))
        self.assertTrue(preview_ids.issubset({q['id'] for q in queries}))
        answers = {q['id']: q for q in payload['all_questions']}
        findings_by_work = {w['id']: {f['id']: f for f in w['key_findings']} for w in payload['works']}
        for (_,entry),query in zip(entries,queries):
            self.assertIn(html.escape(query['question']),entry)
            self.assertIn(html.escape(query['question_zh']),entry)
            expected_links = [ref.get('answer_url', ref['paper_url']) for ref in query['work_refs']]
            if query['id'] in preview_ids:
                ref, = query['work_refs']
                answer = answers[ref['preview_question_id']]
                self.assertIn('<p>' + html.escape(answer['answer']) + '</p>', entry)
                for fid in answer['evidence_refs']:
                    finding = findings_by_work[ref['work_id']][fid]
                    self.assertIn(html.escape(finding['source_locator']), entry)
                    expected_links.append(finding['evidence_url'])
                expected_links.append(ref['doi_url'])
            if query.get('context_answer'):
                expected_links.append(query['context_answer']['guide_url'])
            expected_links.extend(source['url'] for source in query.get('related_sources', []))
            self.assertEqual([a['href'] for a in Document(entry).links], expected_links)
            if 'context' in query:
                for key in ('title', 'type', 'pmid'):
                    self.assertIn(html.escape(query['context'][key]), entry)
        self.assertLess(page.index('id="focused-evidence-guides"'),page.index('id="reviewed-focused-questions"'))
        self.assertLess(page.index('id="reviewed-focused-questions"'),page.index('id="all-paper-records"'))
        self.assertLess(page.index('id="all-paper-records"'),page.index('id="research-intents"'))
    def test_additional_front_ref_rejects_foreign_answers_or_freeform_labels(self):
        from scientific_intents import _additional_front_qa_refs
        payload=json.loads((ROOT/'research/questions.json').read_text(encoding='utf-8'))
        controller=json.loads((ROOT/'data/scientific_discovery_intents.json').read_text(encoding='utf-8'))
        ref=controller['additional_front_qa_refs'][0]
        row=_additional_front_qa_refs([ref],payload,ROOT)[0]
        gold=json.loads((ROOT/'data/deep_geo'/f'{ref["work_id"]}.json').read_text(encoding='utf-8'))
        self.assertEqual(row['question'],gold['research_question'])
        self.assertEqual(row['evidence_refs'],gold['qa'][2]['evidence_refs'])
        for replacement in ({'qa_id':'missing-answer'},
                            {'work_id':'doi-10-1016-j-jtemb-2024-127543'},
                            {'label_source':'arbitrary_english'}):
            with self.subTest(replacement=replacement),self.assertRaises(ValueError):
                _additional_front_qa_refs([{**ref,**replacement}],payload,ROOT)
        with self.assertRaises(ValueError):
            _additional_front_qa_refs([ref,ref],payload,ROOT)
        foreign=copy.deepcopy(payload)
        next(q for q in foreign['all_questions'] if q['id']==ref['qa_id'])['answer_url'] += '-other'
        with self.assertRaises(ValueError):
            _additional_front_qa_refs([ref],foreign,ROOT)
    def test_each_card_leads_with_a_complete_work_finding_and_readable_full_scope(self):
        payload=json.loads((ROOT/'research/questions.json').read_text(encoding='utf-8'))
        page=(ROOT/'research/questions.html').read_text(encoding='utf-8')
        works={work['id']:work for work in payload['works']}
        selections=json.loads((ROOT/'data/question_index.json').read_text(encoding='utf-8'))['papers']
        self.assertEqual(page.count('data-work-key-finding='),len(payload['questions']))
        self.assertEqual(page.count('class="discovery-scope"'),len(payload['questions']))
        for row in payload['questions']:
            gold=json.loads((ROOT/'data/deep_geo'/f'{row["id"]}.json').read_text(encoding='utf-8'))
            choice=selections[row['doi']]
            refs=gold['qa'][choice['qa_index']-1].get('evidence_refs',[]) if 'qa_index' in choice else []
            index=next(i for i,f in enumerate(gold['key_findings']) if f['id']==refs[0]) if refs else 0
            finding=row['key_finding'];original=gold['key_findings'][index]
            self.assertEqual({key:finding[key] for key in original},original)
            self.assertEqual(finding,works[row['id']]['key_findings'][index])
            self.assertEqual(row['key_finding_basis'],'question_evidence_ref' if refs else 'work')
            self.assertEqual(finding['source'],f'data/deep_geo/{row["id"]}.json#/key_findings/{index}')
            card=re.search(r'<article class="card" id="'+re.escape(row['id'])+r'">(.*?)</article>',page,re.S)[1]
            contribution=re.search(r'<div class="work-key-finding".*?</div>',card,re.S)[0]
            self.assertIn('Supporting key finding' if refs else 'Key finding from this work',contribution)
            self.assertNotIn('data-reviewed-answer',contribution)
            for value in [original['claim'],original['context'],original['source_locator']]:
                self.assertIn(html.escape(value),contribution)
            for evidence in original['evidence']:
                for value in evidence.values():self.assertIn(html.escape(value),contribution)
            scope=re.search(r'<details class="discovery-scope">(.*?)</details>',card,re.S)[1]
            self.assertIn('<summary>Evidence scope and limitations</summary>',scope)
            for value in [*gold['evidence_scope']['supports'],*gold['evidence_scope']['does_not_establish'],*gold['limitations']]:
                self.assertIn(html.escape(value),scope)
            self.assertLess(card.index('data-work-key-finding='),card.index('class="discovery-scope"'))
            self.assertIn(row['paper_url']+'#ev-scope',scope)
        self.assertNotIn('These labels describe the paper context; they are not independent claims',page)
    def test_complete_question_catalog_is_static_and_points_to_existing_answers(self):
        payload=json.loads((ROOT/'research/questions.json').read_text(encoding='utf-8'))
        public=json.loads((ROOT/'publications.json').read_text(encoding='utf-8'))
        self.assertEqual(payload['version'],1)
        self.assertEqual(payload['discovery_version'],2)
        self.assertEqual([w['id'] for w in payload['works']],[p['slug'] for p in public])
        page=(ROOT/'research/questions.html').read_text(encoding='utf-8');document=Document(page)
        self.assertEqual(page.count('data-question-route'),len(payload['all_questions']))
        self.assertEqual(len(document.ids),len(set(document.ids)))
        for work in payload['works']:
            self.assertTrue(any(link.get('href')==work['paper_url'] for link in document.links))
        for question in payload['all_questions']:
            self.assertIn(html.escape(question['question']),page)
            self.assertIn(html.escape(question['answer_url'],quote=True),page)
            target=Document(local(question['answer_url']).read_text(encoding='utf-8'))
            self.assertEqual(target.ids.count(urlparse(question['answer_url']).fragment),1)
        self.assertIn('<noscript>',page)
        self.assertNotIn('https://drgezhang.com/data/',page)
    def test_reviewed_answer_previews_are_complete_source_bound_and_additive(self):
        rows=json.loads((ROOT/'research/questions.json').read_text(encoding='utf-8'))['questions']
        settings=json.loads((ROOT/'data/question_index.json').read_text(encoding='utf-8'))
        previews=[row for row in rows if 'answer_preview' in row]
        self.assertEqual({r['doi'] for r in previews},set(settings['answer_previews']))
        self.assertLessEqual(len(previews),6)
        page=(ROOT/'research/questions.html').read_text(encoding='utf-8')
        self.assertEqual(page.count('data-reviewed-answer='),len(previews))
        for row in previews:
            preview=row['answer_preview'];path,pointer=preview['source'].split('#')
            text=(ROOT/path).read_text(encoding='utf-8');gold=json.loads(text)
            choice=settings['papers'][row['doi']];qa=gold['qa'][choice['qa_index']-1]
            self.assertEqual(pointer,f"/qa/{choice['qa_index']-1}/answer")
            self.assertEqual(row['question'],qa['question'])
            self.assertEqual(preview['answer'],qa['answer'])
            self.assertEqual(preview['answer_sha256'],hashlib.sha256(qa['answer'].encode('utf-8')).hexdigest())
            self.assertEqual(preview['source_content_sha256'],hashlib.sha256(text.encode('utf-8')).hexdigest())
            self.assertEqual(preview['does_not_establish'],gold['evidence_scope']['does_not_establish'])
            self.assertEqual(preview['evidence_refs'],qa['evidence_refs'])
            self.assertIn(html.escape(preview['answer']),page)
            target=Document(local(row['paper_url']).read_text(encoding='utf-8'))
            for ref in preview['evidence_sources']:
                kf=next(f for f in gold['key_findings'] if f['id']==ref['id'])
                self.assertEqual(ref['source_locator'],kf['source_locator'])
                self.assertEqual(ref['source'],path+'#/key_findings/'+str(gold['key_findings'].index(kf)))
                self.assertEqual(target.ids.count(urlparse(ref['evidence_url']).fragment),1)
                self.assertIn(html.escape(ref['evidence_url'],quote=True),page)

    def test_preview_pilot_rejects_overflow_and_navigation_answer_guessing(self):
        from scholarly_discovery import question_records
        items=json.loads((ROOT/'publications.json').read_text(encoding='utf-8'))
        contents={p['doi']:json.loads((ROOT/'data/deep_geo'/f"{p['slug']}.json").read_text(encoding='utf-8'))
                  for p in items if p['paper_geo_status']=='v2'}
        fields={p['slug']:{k:None for k in ['citation_bibtex_url','citation_ris_url','citation_csl_json_url']} for p in items}
        settings=json.loads((ROOT/'data/question_index.json').read_text(encoding='utf-8'))
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);(root/'data').mkdir()
            (root/'data/evidence_navigation.json').write_text((ROOT/'data/evidence_navigation.json').read_text(encoding='utf-8'),encoding='utf-8')
            for selected in [list(settings['papers'])[:7],['10.1038/s41467-024-50415-9']]:
                settings['answer_previews']=selected
                (root/'data/question_index.json').write_text(json.dumps(settings),encoding='utf-8')
                with self.assertRaises(ValueError):question_records(items,contents,fields,root)

    def test_unencoded_question_uses_labeled_work_finding_and_invalid_ref_is_rejected(self):
        from scholarly_discovery import question_records
        items=json.loads((ROOT/'publications.json').read_text(encoding='utf-8'))
        contents={p['doi']:json.loads((ROOT/'data/deep_geo'/f"{p['slug']}.json").read_text(encoding='utf-8'))
                  for p in items if p['paper_geo_status']=='v2'}
        fields={p['slug']:{k:None for k in ['citation_bibtex_url','citation_ris_url','citation_csl_json_url']} for p in items}
        doi,index=next((doi,index) for doi,gold in contents.items()
                       for index,qa in enumerate(gold['qa'],1) if not qa.get('evidence_refs'))
        settings=json.loads((ROOT/'data/question_index.json').read_text(encoding='utf-8'))
        settings['answer_previews']=[];settings['papers'][doi]={'qa_index':index}
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);(root/'data').mkdir()
            (root/'data/evidence_navigation.json').write_text((ROOT/'data/evidence_navigation.json').read_text(encoding='utf-8'),encoding='utf-8')
            (root/'data/question_index.json').write_text(json.dumps(settings),encoding='utf-8')
            row=next(row for row in question_records(items,contents,fields,root) if row['doi']==doi)
            self.assertEqual(row['key_finding_basis'],'work')
            self.assertEqual(row['key_finding']['id'],contents[doi]['key_findings'][0]['id'])
            self.assertEqual(row['question'],contents[doi]['qa'][index-1]['question'])
            tampered=copy.deepcopy(contents);tampered[doi]['qa'][index-1]['evidence_refs']=['NOT_ENCODED']
            with self.assertRaisesRegex(ValueError,'encoded finding reference'):
                question_records(items,tampered,fields,root)
if __name__=='__main__':unittest.main()
