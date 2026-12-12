"""Pilot-only layout and exact content contracts; no extractor dependencies."""
import collections
import json
import re
import subprocess
import unittest
from html.parser import HTMLParser
from evidence_presentation import PILOT_DOIS, STYLESHEET, enabled, guide_navigation
from sync_common import ROOT, load_master
from test_abstract_additions import without_approved_abstract
from discovery_test_contract import without_discovery_additions

BASE = '72075bc52098e0fab8a22bd33828e15601fe6c6a'
VOID = {'area','base','br','col','embed','hr','img','input','link','meta','param','source','track','wbr'}
# Independently reviewed R2 fixtures; not a production PMCID data source.
PMC_LINKS = {
    '10.1038/s41467-024-50415-9': 'PMC11310499',
    '10.1021/acs.jproteome.4c00522': 'PMC11385702',
    '10.1186/s12967-022-03795-9': 'PMC9724432',
    '10.1016/j.isci.2023.107587': 'PMC10470306',
    '10.1172/jci194175': 'PMC12987658',
}


def without_approved_pmc_link(before, after, doi):
    pmcid = PMC_LINKS.get(doi)
    if not pmcid:
        return after
    url = f'https://pmc.ncbi.nlm.nih.gov/articles/{pmcid}/'
    plain = f'<dt>PMCID</dt><dd>{pmcid}</dd>'
    linked = f'<dt>PMCID</dt><dd><a href="{url}">{pmcid}</a></dd>'
    pattern = r'(<section[^>]* data-v2-section="provenance">)(.*?)(</section>)'
    old = list(re.finditer(pattern, before, re.S))
    new = list(re.finditer(pattern, after, re.S))
    if len(old) != 1 or len(new) != 1 or old[0][2].count(plain) != 1:
        raise ValueError('Missing original PMCID provenance fixture')
    if new[0][2] != old[0][2].replace(plain, linked, 1):
        raise ValueError('Missing/changed/moved/duplicated PMC provenance link')
    # Remove only this independently checked wrapper, in this exact section.
    return after[:new[0].start(2)] + new[0][2].replace(linked, plain, 1) + after[new[0].end(2):]


class Contract(HTMLParser):
    def __init__(self, source):
        super().__init__(convert_charrefs=False)
        self.source=source; self.stack=[]; self.text=[]; self.nodes=[]; self.ids=[]; self.fields=collections.defaultdict(list)
        self.offsets=[0]
        for line in source.splitlines(keepends=True):self.offsets.append(self.offsets[-1]+len(line))
        self.ranges={}; self.feed(source)
        if self.stack:raise ValueError('Unclosed HTML tags')
    def pos(self):
        line,col=self.getpos();return self.offsets[line-1]+col
    def handle_starttag(self, tag, attrs):
        a=dict(attrs); token=tag
        if a.get('id'):self.ids.append(a['id'])
        if tag=='section' and a.get('class')=='paper-geo-v2__finding':token='article'
        if not (tag=='article' and not attrs) and not (tag=='link' and a.get('href')=='../assets/evidence-presentation.css'):
            self.nodes.append((token,tuple(attrs)))
        keys=[]
        if a.get('data-v2-section'):keys.append('section:'+a['data-v2-section'])
        if a.get('class')=='paper-geo-v2__finding':keys.append('finding:'+a['data-key-finding-id'])
        if a.get('class')=='paper-geo-v2__author':keys.append('authors')
        if tag=='script':keys.append('scripts')
        if tag not in VOID:self.stack.append((tag,keys,a.get('id'),self.pos()))
    def handle_endtag(self, tag):
        if tag in VOID:return
        if not self.stack or self.stack[-1][0]!=tag:raise ValueError('Unbalanced HTML: '+tag)
        _,_,identifier,start=self.stack.pop()
        if identifier:self.ranges[identifier]=(start,self.pos()+len('</'+tag+'>'))
    def handle_data(self, data):
        if data.strip():self.text.append(data)
        for _,keys,_,_ in self.stack:
            for key in keys:self.fields[key].append(data)
    def handle_entityref(self,name):self.handle_data('&'+name+';')
    def handle_charref(self,name):self.handle_data('&#'+name+';')


def validate_pair(before, after, doi):
    after = without_discovery_additions(before, after, doi)
    after = without_approved_abstract(before, after, doi)
    after = without_approved_pmc_link(before, after, doi)
    navigation = guide_navigation(doi)
    if navigation:
        if after.count(navigation) != 1:raise ValueError('Missing/changed/duplicated guide navigation')
        after = after.replace(navigation, '', 1)
    if 'id="related-evidence-guide"' in after:raise ValueError('Unfounded guide navigation')
    if not enabled(doi):
        if before!=after:raise ValueError('Non-allowlist page changed')
        return
    old,new=Contract(before),Contract(after)
    if collections.Counter(old.text)!=collections.Counter(new.text):raise ValueError('Original text/payload changed')
    if collections.Counter(old.nodes)!=collections.Counter(new.nodes):raise ValueError('Original metadata/attributes changed')
    if old.fields!=new.fields:raise ValueError('Scientific context, authors, citation or copy payload changed')
    if len(new.ids)!=len(set(new.ids)) or collections.Counter(old.ids)!=collections.Counter(new.ids):raise ValueError('Duplicate/lost anchor')
    if after.count(STYLESHEET)!=1:raise ValueError('Missing unique pilot stylesheet')
    positions=[after.index(s) for s in ['class="paper-geo-v2__authors"','id="official-abstract"','data-v2-section="research-question"','id="ev-summary"','id="cite-this-paper"','data-v2-section="evidence-snapshot"']]
    if positions!=sorted(positions):raise ValueError('Official Abstract/summary reading order changed')
    if after.count('<main class="wrap"><article>')!=1:raise ValueError('Missing main article')


def baseline(path):return subprocess.check_output(['git','show',BASE+':'+path],cwd=ROOT).decode('utf-8')


def validate_css(css):
    for selector, declarations in re.findall(r'([^{}]+)\{([^{}]*)\}', css):
        if re.search(r'\b(?:html|body)\b', selector) and re.search(r'overflow(?:-x)?\s*:\s*(?:hidden|clip)', declarations):
            raise ValueError('Whole-page overflow masking is not a repair')


class PresentationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doi='10.1021/acs.jproteome.4c00522';cls.before=baseline('papers/olink-dcm.html')
        cls.after=(ROOT/'papers/olink-dcm.html').read_text(encoding='utf-8')
    def reject(self, value):
        with self.assertRaises(ValueError):validate_pair(self.before,value,self.doi)
    def test_all_current_pages(self):
        # The historical pilot negatives below retain their original baseline.
        # Full-site preservation starts at the reviewed pre-batch main: only six
        # hash-frozen source upgrades and exact derived relationship panels vary.
        from build_publications import render_paper_html
        from citation_common import citation_record, load_citation_metadata
        from official_abstracts import load_official_abstracts
        from scholarly_discovery import load_identifiers, reviewed_backlinks, validate_backlink_html
        from site_common import deep_content_path, load_site_config
        from test_v2_coverage import BASE as batch_base, FIXTURE, old, newline_hashes, with_reviewed_backlinks
        from v2_coverage import coverage_rows

        fixture = json.loads(FIXTURE.read_text(encoding='utf-8'))
        self.assertEqual(fixture['base_sha'], batch_base)
        self.assertEqual(len(fixture['papers']), 6)
        previous = json.loads(old('publications.json'))
        current = json.loads((ROOT/'publications.json').read_text(encoding='utf-8'))
        self.assertEqual(len(previous), 77)
        self.assertEqual(len(current), len(previous))
        before_by_slug = {p['slug']: p for p in previous}
        self.assertEqual(set(before_by_slug), {p['slug'] for p in current})
        contents = {}
        for p in current:
            path = deep_content_path(p)
            if path.exists():
                content = json.loads(path.read_text(encoding='utf-8'))
                if content.get('version') == 2:
                    contents[p['doi']] = content
        prior_contents = {p['doi']: json.loads(old(f'data/deep_geo/{p["slug"]}.json'))
                          for p in previous if p.get('paper_geo_status') == 'v2'}
        old_backlinks = reviewed_backlinks(previous, prior_contents)
        new_backlinks = reviewed_backlinks(current, contents)
        config = load_site_config()
        metadata = load_citation_metadata(current)
        abstracts = load_official_abstracts(current)
        identifiers = load_identifiers(current, metadata)
        public_by_doi = {p['doi']: p for p in current if p.get('doi')}
        for p in current:
            doi = p.get('doi', '')
            path = f'papers/{p["slug"]}.html'
            after = (ROOT/path).read_text(encoding='utf-8')
            before = old(path).decode('utf-8').replace('\r\n', '\n')
            with self.subTest(page=path):
                validate_backlink_html(after, new_backlinks.get(doi))
                expected_identity = dict(before_by_slug[p['slug']])
                if doi in fixture['papers']:
                    reviewed = fixture['papers'][doi]
                    expected_identity['paper_geo_status'] = 'v2'
                    self.assertEqual(p, expected_identity)
                    self.assertFalse(p['deep_geo'])
                    self.assertFalse(p['featured'])
                    self.assertEqual(p['slug'], reviewed['slug'])
                    self.assertIn(reviewed['content_sha256'], newline_hashes(deep_content_path(p).read_bytes()))
                    row = coverage_rows([p], {doi: contents[doi]}, ROOT)[0]
                    self.assertEqual(row['status'], 'PASS', row['problems'])
                    expected = render_paper_html(
                        p, config=config, deep_content=contents[doi],
                        public_by_doi=public_by_doi,
                        citation_data=citation_record(p, metadata, config['site_url']),
                        official_abstract=abstracts.get(doi),
                        identifiers=identifiers.get(doi),
                        reviewed_backlinks=new_backlinks.get(doi))
                    self.assertEqual(after, expected.replace('\r\n', '\n'))
                else:
                    self.assertEqual(p, expected_identity)
                    self.assertEqual(after, with_reviewed_backlinks(
                        before, old_backlinks.get(doi), new_backlinks.get(doi)))
    def test_hidden_abstract(self):self.reject(self.after.replace('id="official-abstract"','id="official-abstract" hidden',1))
    def test_abstract_at_end(self):
        a,b=Contract(self.after).ranges['official-abstract'];section=self.after[a:b]
        self.reject((self.after[:a]+self.after[b:]).replace('</main>',section+'</main>',1))
    def test_author_missing_or_reordered(self):
        self.reject(self.after.replace('<li class="paper-geo-v2__author">Shuai Xu</li>','',1))
        self.reject(self.after.replace('>Shuai Xu</li><li class="paper-geo-v2__author">Ge Zhang</li>','>Ge Zhang</li><li class="paper-geo-v2__author">Shuai Xu</li>',1))
    def test_number_retained_unit_or_qualification_lost(self):
        self.reject(self.after.replace('20 DCM-HF and 18 healthy controls','20 and 18',1))
        self.reject(self.after.replace('not prospective incident-DCM prediction','prospective incident-DCM prediction',1))
    def test_duplicate_kf_anchor(self):self.reject(self.after.replace('id="kf2"','id="kf1"',1))
    def test_nonallowlist_change(self):
        before=baseline('papers/apvs.html')
        after=(ROOT/'papers/apvs.html').read_text(encoding='utf-8')
        with self.assertRaisesRegex(ValueError,'Non-allowlist'):
            validate_pair(before,after.replace('</main>','<p>Unauthorized change</p></main>',1),'10.1016/j.isci.2023.107587')
    def test_citation_or_copy_payload_change(self):
        self.reject(self.after.replace('Plain citation','Changed citation',1))
        self.reject(self.after.replace('"finding_id": "KF1"','"finding_id": "KF9"',1))
    def test_no_page_overflow_masking(self):
        validate_css((ROOT/'assets/evidence-presentation.css').read_text(encoding='utf-8'))
        for bad in ['html,body{overflow-x:hidden}', 'body {overflow:clip}']:
            with self.assertRaises(ValueError):validate_css(bad)
    def test_guide_navigation_source_mapping(self):
        # Reviewed resources and paper-specific research tasks.
        expected = {'10.1021/acs.jproteome.4c00522','10.1111/jcmm.17789','10.1111/jcmm.70258',
                    '10.1016/j.joim.2025.06.003','10.1007/s13402-023-00912-8',
                    '10.1111/jcmm.18408','10.3389/fonc.2025.1538574','10.1002/mdr2.70004',
                    '10.1038/s41467-024-50415-9','10.1200/po.24.00089',
                    '10.1038/s41598-024-65236-5','10.1177/00368504261499186',
                    '10.1186/s10020-024-00963-z','10.1186/s12931-024-02978-w',
                    '10.1007/s10238-024-01439-4','10.1038/s41598-025-98859-3'}
        self.assertEqual({p['doi'].lower() for p in load_master() if guide_navigation(p.get('doi',''))}, expected)
        self.reject(self.after.replace('related-evidence-guide', 'unexpected-guide', 1))
        self.reject(self.after + guide_navigation(self.doi))
        with self.assertRaises(ValueError):
            validate_pair('original', 'original' + guide_navigation(self.doi), '10.1016/j.isci.2023.107587')


if __name__=='__main__':unittest.main()
