"""Focused deterministic discovery checks, without network or build side effects."""
import hashlib
import html
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.parse import urlsplit
from evidence_discovery import publication_card_status, search_corpus, visible_text, without_evidence_ui
from sync_common import ROOT, is_withdrawn, load_master
from build_publications import load_deep_content


def check_inline_locator_visibility():
    with TemporaryDirectory() as temporary:
        root = Path(temporary)
        (root / 'papers').mkdir()
        page = ('<p>Methods; <a href="https://doi.org/10.1021/acs.jproteome.4c00522.s005">'
                'Table S5</a></p><script>Script-only claim</script><style>Style-only claim</style>'
                '<!-- EVIDENCE_UI_START --><button>UI-only label</button><!-- EVIDENCE_UI_END -->')
        (root / 'papers/fixture.html').write_text(page, encoding='utf-8')
        publication = {'slug': 'fixture', 'paper_url': 'https://example.org/fixture.html',
                       'title': 'Methods; Table S5', 'doi': '', 'authors': [], 'journal': '',
                       'type': 'Article', 'paper_geo_status': 'none', 'deep_geo': False}
        with patch('research_guides.search_documents', return_value=[]), \
                patch('research_guides.comparison_search_documents', return_value=[]), \
                patch('research_guides.cited_source_search_documents', return_value=[]):
            corpus = search_corpus(root, [publication], {})
            assert corpus['documents'][0]['text'] == publication['title']
            for hidden in ('Script-only claim', 'Style-only claim'):
                try:
                    search_corpus(root, [{**publication, 'title': hidden}], {})
                except ValueError as error:
                    assert 'not visibly present' in str(error)
                else:
                    raise AssertionError('Hidden text entered the visible corpus')
        assert 'UI-only label' not in visible_text(page)


def check_numeric_snapshot_boundaries(public, content):
    """Check all rendered snapshots as a reader that joins dt and dd text."""
    from build_publications import v2_snapshot_items, snapshot_term
    assert snapshot_term("GSE120521", "4 samples") == "GSE120521 — "
    assert snapshot_term("p<0.05", "33") == "p&lt;0.05 — "
    assert snapshot_term("Figure 1", "n=4") == "Figure 1"
    assert snapshot_term("Panel 1 ", " 6") == "Panel 1  — "
    for item in public:
        study = content.get(item.get('doi'))
        if not study:
            continue
        page = (ROOT / 'papers' / (item['slug'] + '.html')).read_text(encoding='utf-8')
        for label, value in v2_snapshot_items(study):
            if label.strip()[-1:].isdigit() and value.strip()[:1].isdigit():
                pair = '<dt>' + html.escape(label) + ' — </dt><dd>' + html.escape(value) + '</dd>'
                assert pair in page, (item['slug'], label, value)


def check_article_context(public, content):
    # Context, study relationships and endpoint caveats need to reach article readers.
    from html.parser import HTMLParser

    class ContextParser(HTMLParser):
        def __init__(self):
            super().__init__()
            self.in_main = False
            self.skipped = []
            self.found = []

        def handle_starttag(self, tag, attrs):
            if tag == 'main':
                self.in_main = True
            attrs = dict(attrs)
            if tag in ('aside', 'nav', 'footer', 'header') or attrs.get('role') == 'complementary':
                self.skipped.append(tag)
            if (attrs.get('id') in ('paper-discovery', 'trial-registration-context', 'reviewed-backlinks')
                    or 'evidence-guide-navigation' in attrs.get('class', '').split()):
                assert self.in_main and not self.skipped, (attrs, self.skipped)
                self.found.append(attrs.get('id'))

        def handle_endtag(self, tag):
            if tag == 'main':
                self.in_main = False
            if self.skipped and self.skipped[-1] == tag:
                self.skipped.pop()

    for item in public:
        parser = ContextParser()
        parser.feed((ROOT / 'papers' / (item['slug'] + '.html')).read_text(encoding='utf-8'))
        assert parser.found.count('paper-discovery') == int(item.get('doi') in content), item['slug']


def check():
    check_inline_locator_visibility()
    for kind, status, deep, expected in [
        ('Article', 'v2', True, 'Deep GEO · Complete'),
        ('Article', 'v2', False, 'Paper GEO V2'),
        ('Article', 'v1', True, 'Deep GEO · V1'),
        ('Article', 'pending', True, 'Deep GEO · Pending'),
        ('Article', 'none', False, 'Full evidence pending'),
        ('Preprint', 'v2', True, 'Preprint'),
        ('Patent', 'v2', True, 'Patent'),
    ]:
        assert publication_card_status({'type':kind, 'paper_geo_status':status, 'deep_geo':deep}) == expected
    public = json.loads((ROOT / 'publications.json').read_text(encoding='utf-8'))
    # Scientific V2 status is independent of the 29 manually selected Deep GEO
    # members; ordinary V2 pages also contribute their full evidence to search.
    content = {p.get('doi',''): load_deep_content(p, allow_missing=True) for p in public if p.get('paper_geo_status')=='v2'}
    check_article_context(public, content)
    check_numeric_snapshot_boundaries(public, content)
    data = json.loads((ROOT / 'assets/evidence-search.json').read_text(encoding='utf-8'))
    assert data == search_corpus(ROOT, public, content)
    assert {d['doi'] for d in data['documents'] if d['category']=='Research & review context'} == set(content)
    assert len({d['url'].split('#')[0] for d in data['documents'] if d['result_kind']=='paper'}) == len(public)
    guides = [d for d in data['documents'] if d['result_kind']=='guide']
    by_url = {p['paper_url']:p for p in public}
    for d in data['documents']:
        if d['result_kind']=='paper':
            assert d['paper_status_label'] == publication_card_status(by_url[d['url'].split('#')[0]])
        else:
            assert 'paper_status_label' not in d
    from research_guides import urls as guide_urls
    from scientific_intents import TOPIC_METADATA, topic_path
    expected_guides = set(guide_urls()) | {'https://drgezhang.com/'+topic_path(topic) for topic in TOPIC_METADATA}
    assert {d['url'].split('#')[0] for d in guides} == expected_guides and all(d['doi']=='' for d in guides)
    assert {d['url'] for d in guides if d['category']=='Title'} == expected_guides
    cited = [d for d in guides if d['category'] in ('Cited source title', 'Cited source question')]
    assert {d['url'].split('#')[0] for d in cited} == set(guide_urls())
    assert all(d['source_doi'] in d['text'] for d in cited)
    from research_guides import comparison_packet, load_comparisons
    for guide in load_comparisons(ROOT):
        packet = comparison_packet(guide, ROOT)
        indexed = {d['source_doi'] for d in cited if d['url'].split('#')[0]==packet['canonical_url']}
        assert {source['doi'] for source in packet.get('research_use', {}).get('sources', [])} <= indexed
        assert {source['doi'] for row in packet.get('evidence_navigation', {}).get('rows', [])
                for source in row['links']} <= indexed
    resources = [d for d in data['documents'] if d['result_kind']=='resource']
    assert resources and all(d['doi']=='' and d['parent_url'] for d in resources)
    evidence_urls = {d['url'] for d in resources if d['resource_type'] == 'Study-level evidence table (CSV)'}
    assert len(evidence_urls) == len(content)
    from urllib.parse import urljoin
    assert evidence_urls == {urljoin(p['paper_url'], '/assets/evidence/'+p['slug']+'.csv')
                             for p in public if p.get('paper_geo_status')=='v2'}
    comparison_urls = {d['url'] for d in resources if d['resource_type'].startswith('Study comparison (')}
    assert comparison_urls == {
        'https://drgezhang.com/assets/research/nlrp3-ici-model-timing.md',
        'https://drgezhang.com/assets/research/nlrp3-ici-model-timing.csv',
    }
    assert all(d['source_doi'] == '10.1136/jitc-2024-010127'
               for d in resources if d['url'] in comparison_urls)
    for d in data['documents']:
        u = urlsplit(d['url'])
        page = (ROOT / u.path.lstrip('/')).read_text(encoding='utf-8')
        assert not u.fragment or f'id="{u.fragment}"' in page
        if d.get('parent_url'):
            parent = urlsplit(d['parent_url'])
            context = (ROOT / parent.path.lstrip('/')).read_text(encoding='utf-8')
            assert not parent.fragment or f'id="{parent.fragment}"' in context
    withdrawn = [p for p in load_master() if is_withdrawn(p)]
    assert not any(d['doi'] == p.get('doi') for d in data['documents'] for p in withdrawn)
    page = (ROOT / 'publications.html').read_text(encoding='utf-8')
    assert page.count('data-paper-record="true"') == len(public)
    for item in json.loads((ROOT / 'data/evidence_navigation.json').read_text(encoding='utf-8')):
        assert html.escape(item['question']) in page
    source = json.loads((ROOT / 'assets/vendor/minisearch-7.2.0/SOURCE.json').read_text())
    for name, digest in source['files'].items():
        # Both vendored text files match their pinned upstream bytes in Git.
        # Account only for Windows checkout CRLF conversion, not content edits.
        vendor_bytes = (ROOT / 'assets/vendor/minisearch-7.2.0' / name).read_bytes()
        assert hashlib.sha256(vendor_bytes.replace(b'\r\n', b'\n')).hexdigest() == digest
    a='<p>Scientific qualifier: not validated.</p>'
    b=a+'<!-- EVIDENCE_UI_START --><button>UI</button><!-- EVIDENCE_UI_END -->'
    assert without_evidence_ui(a)==without_evidence_ui(b)
    assert without_evidence_ui(a)!=without_evidence_ui(a.replace('not validated','validated'))
    print(f'DISCOVERY PASS: exact deterministic visible corpus, anchors, {len(public)} static records, {len(content)} V2 contexts, withdrawn exclusion, vendor hashes, content-date boundary')


if __name__ == '__main__':
    check()
