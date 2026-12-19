"""One reviewed, selective guide. Source drift requires explicit scientific re-review.

The frozen-text digest is a contract check, not independent scientific verification.
No network, new publication records, citation exports, or scientific inference.
"""
import hashlib
import copy
import csv
import html
import io
import json
import re
from pathlib import Path
from urllib.parse import unquote, urlsplit
from build_changes import ensure_directory, modifying
from sync_common import ROOT, is_withdrawn
from paper_discovery import scientific_content
from theme_shell import with_theme_shell, without_theme_shell
from site_analytics import with_research_measurement, without_ga4_tag
import search_metadata

SLUG = 'dcm-hf-circulating-biomarkers'
URL = 'https://drgezhang.com/research/' + SLUG + '.html'
DATA = 'data/research_guides/' + SLUG + '.json'
CONTRACT_SHA256 = 'ef5950d9b06a5518ee72fceb733ff164e468a91eb975394e09b53ccf7e0cbf77'
SCOPE_STYLE = ' style="padding:4px 20px;border-left:4px solid var(--strong-line,#52738b);background:var(--soft,#eef3f6)"'
GUIDE_READING_STYLE = '<style>body{font:17px/1.65 system-ui,sans-serif;color:#172b3a;background:#fafcfd;margin:0}main{max-width:1120px;margin:auto;padding:24px;overflow-wrap:anywhere}h1{font-size:clamp(1.7rem,4vw,2.4rem);line-height:1.2}h2{margin-top:2rem}a{color:#075d93}aside{padding:4px 20px;border-left:4px solid #52738b;background:#eef3f6}.eyebrow{color:#486275}.comparison{max-width:100%;overflow-x:auto;margin:2rem 0}table{border-collapse:collapse;min-width:900px;width:100%;font-size:15px}caption{text-align:left;font-weight:bold;padding:12px}th,td{border:1px solid #bdcdd8;padding:14px;vertical-align:top;text-align:left}thead{background:#e7eff5}th[scope=row]{min-width:170px}td{min-width:150px}article{margin:2rem 0}li{margin:.4rem 0}@media(max-width:480px){main{padding:16px}}</style>'
FIELDS = [('discovery', 'Material / discovery'), ('follow_up', 'Follow-up'),
          ('candidates', 'Candidates'), ('additional', 'Additional evaluation'),
          ('use', 'Appropriate use'), ('boundary', 'Boundary')]


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                                     separators=(',', ':')).encode('utf-8')).hexdigest()


def load(root=ROOT):
    return json.loads((root / DATA).read_text(encoding='utf-8'))


def require(ok, message):
    if not ok:
        raise ValueError(message)


def resolve(data, root=ROOT, master=None):
    master = master if master is not None else json.loads((root / 'data/publications_master.json').read_text(encoding='utf-8'))
    require(not any(p.get('slug') == SLUG or p.get('paper_url') == URL or p.get('title') == data['title']
                    for p in master), 'Guide must not enter publication master')
    public = {p.get('doi', '').lower(): p for p in master if not is_withdrawn(p)}
    sources = {}
    guide = data['citation_guide']
    source_rows = data['studies'] + [guide['related']]
    for row in source_rows:
        require(row['id'] not in sources, 'Duplicate guide study')
        doi = row['source_doi']
        require(doi in public, 'Missing public source DOI: ' + doi)
        path = root / row['source_json']
        require(path.resolve().is_relative_to((root / 'data/deep_geo').resolve()), 'Unsafe scientific source path')
        c = json.loads(path.read_text(encoding='utf-8'))
        require(c['doi'] == doi and c['version'] == 2, 'Source identity/version mismatch')
        require(fingerprint(scientific_content(c)) == row['source_fingerprint'], 'Scientific source changed: re-review guide before publishing')
        p = public[doi]
        url = 'https://drgezhang.com/papers/' + p['slug'] + '.html'
        page = (root / 'papers' / (p['slug'] + '.html')).read_text(encoding='utf-8')
        findings = {f['id']: f for f in c['key_findings']}
        for ref in row['evidence_refs']:
            require(ref in findings and findings[ref].get('source_locator'), 'Missing source KF/locator: ' + ref)
            require('id="' + ref.lower() + '"' in page, 'Missing canonical KF anchor: ' + ref)
        sources[row['id']] = {'title': p['title'], 'doi': doi, 'url': url, 'slug': p['slug'],
                              'findings': findings, 'pmc_url': c['provenance'].get('pmc_url')}
    for item in guide['items']:
        row = next((x for x in source_rows if x['id'] == item['study']), None)
        require(row and set(item['refs']) <= set(row['evidence_refs']), 'Unknown evidence for citation guide')
        require(sources[item['study']]['pmc_url'] == 'https://pmc.ncbi.nlm.nih.gov/articles/' + item['pmc'] + '/',
                'Citation guide PMCID mismatch')
    for section in data['sections'] + data['qa']:
        for key, refs in section['refs'].items():
            require(key in sources, 'Unknown source reference')
            row = next(r for r in data['studies'] if r['id'] == key)
            require(set(refs) <= set(row['evidence_refs']), 'Unknown section KF reference')
    require(fingerprint(data) == CONTRACT_SHA256,
            'Frozen guide contract changed: scientific re-review required (not automatic synthesis)')
    return sources


def references(refs, sources, markdown=False):
    groups = []
    for key, ids in refs.items():
        s = sources[key]
        link = (lambda label, url: '[' + label + '](' + url + ')') if markdown else (
            lambda label, url: '<a href="' + html.escape(url, quote=True) + '">' + html.escape(label) + '</a>')
        groups.append(link(s['doi'], 'https://doi.org/' + s['doi']) + ': ' + ', '.join(
            link(ref, s['url'] + '#' + ref.lower()) for ref in ids))
    return '; '.join(groups)


# Only reviewed article-specific paragraph IDs are links. Other locator text
# (including figure and table numbers) remains subject to its own source rules.
_QA_PARAGRAPHS = {
    '10.1038/s41467-024-50415-9': ('PMC11310499', ('Par7', 'Par100', 'Par10', 'Par30', 'Par58')),
    '10.1016/j.isci.2023.107587': ('PMC10470306', ('p0195',)),
    '10.1186/s12967-022-03795-9': ('PMC9724432', ('Par42', 'Par38')),
}


def supporting_locator(text, doi, markdown=False, file_fallback=False):
    """Link reviewed original-source locators without changing their wording."""
    rendered = text if markdown else html.escape(text)
    article = _QA_PARAGRAPHS.get((doi or '').lower())
    if article:
        pmcid, anchors = article
        linked = []
        for anchor in re.findall(r'\b(?:Par|p)\d+\b', text):
            if anchor in anchors and anchor not in linked:
                linked.append(anchor)
        if linked:
            def paragraph_link(anchor):
                url = f'https://pmc.ncbi.nlm.nih.gov/articles/{pmcid}/#{anchor}'
                return f'[PMC {anchor}]({url})' if markdown else f'<a href="{url}">PMC {anchor}</a>'
            return rendered + ' (' + ' · '.join(map(paragraph_link, linked)) + ')'
    if (doi or '').lower() == '10.1038/s41598-024-65236-5':
        figures = {
            'Methods: Construction and validation of the CRD-related subtypes of CAD; Results: subtype identification; Fig. 3A-E': (3, 'Original Figure 3, including sample labels in panel E'),
            'Methods, nearest template prediction. Results, Fig. 4A (expression across four series) and Fig. 4B (survival in GSE59867).': (4, 'Original Figure 4, expression and survival'),
        }
        if text in figures:
            number, label = figures[text]
            url = f'https://www.nature.com/articles/s41598-024-65236-5/figures/{number}'
            link = f'[{label}]({url})' if markdown else f'<a href="{url}">{label}</a>'
            return rendered + ' (' + link + ')'
    if (doi or '').lower() == '10.18063/ijb.740' and 'Pluronic F-127 (sec3-6;' in text:
        url = 'https://article.accscience.com/journal/IJB/9/4/ijb_740/ijb_740.pdf#page=12'
        label = 'Original Section 3.2.1: Pluronic F-127'
        link = f'[{label}]({url})' if markdown else f'<a href="{url}">{label}</a>'
        return rendered + ' (' + link + ')'
    if (doi or '').lower() == '10.1371/journal.pone.0346326':
        links = []
        for locator, tables in (('Tables 3-4, specifically starred renal/urinary', (3, 4)),
                                ('Table 5 frequency-ranked rows 1-5', (5,))):
            if locator in text:
                for table in tables:
                    url = ('https://journals.plos.org/plosone/article?id=10.1371/journal.pone.0346326'
                           f'#pone-0346326-t{table:03d}')
                    label = f'Publisher Table {table}'
                    links.append(f'[{label}]({url})' if markdown else f'<a href="{url}">{label}</a>')
        if links:
            return rendered + ' (' + ' · '.join(links) + ')'
    if ((doi or '').lower() == '10.1177/00368504261499186'
            and 'Publisher supplement, Table S5, PDF p. 5' in text):
        url = ('https://journals.sagepub.com/doi/suppl/10.1177/00368504261499186/'
               'suppl_file/sj-pdf-1-sci-10.1177_00368504261499186.pdf#page=5')
        label = 'Publisher Table S5, renal adjustment'
        link = f'[{label}]({url})' if markdown else f'<a href="{url}">{label}</a>'
        return rendered + ' (' + link + ')'
    if (doi or '').lower() == '10.1016/j.jma.2023.05.007' and text.startswith(
        'Publisher VOR PDF: Methods §2.4 and Results §3.3, Table 1 and adjacent text, PDF p.8'
    ):
        url = ('https://wqketang.cn-beijing.oss.aliyuncs.com/office/journal_prod/'
               '2025-12-23/53fd6da7-88bb-49ac-b1f6-23e9feb00d85.pdf#page=8')
        label = 'Original Table 1 and adjacent text'
        link = f'[{label}]({url})' if markdown else f'<a href="{url}">{label}</a>'
        return rendered + ' (' + link + ')'
    if (doi or '').lower() == '10.1111/jcmm.70258' and text in (
        'Methods 2.1 and 2.7; Fig. 1A; Results 3.7',
        'Results 3.2; Table 1; Fig. 2B-C',
        'Methods 2.9; Results 3.7; Fig. 5',
    ):
        pmc = 'https://pmc.ncbi.nlm.nih.gov/articles/PMC11668728/#'
        links = []
        for locator, label, anchor in (
            ('Table 1', 'Original Table 1', 'jcmm70258-tbl-0001'),
            ('Results 3.7', 'Original Results 3.7', 'jcmm70258-sec-0024'),
            ('Methods 2.9', 'Original Methods 2.9', 'jcmm70258-sec-0011'),
            ('2.7', 'Original Methods 2.7', 'jcmm70258-sec-0009'),
            ('Fig. 5', 'Original Figure 5', 'jcmm70258-fig-0005'),
        ):
            if locator in text:
                links.append(f'[{label}]({pmc}{anchor})' if markdown else f'<a href="{pmc}{anchor}">{label}</a>')
        return rendered + (' (' + ' · '.join(links) + ')' if links else '')
    if ((doi or '').lower() == '10.1186/s10020-024-00963-z'
            and 'Additional file 13, Table S7' in text):
        table_url = 'https://doi.org/10.6084/m9.figshare.27312363.v1'
        file_url = ('https://static-content.springer.com/esm/'
                    'art%3A10.1186%2Fs10020-024-00963-z/MediaObjects/'
                    '10020_2024_963_MOESM13_ESM.xlsx')
        if markdown:
            return rendered + ' ([Original Table S7 workbook (publisher)](' + file_url + '); [Supplement DOI](' + table_url + '))'
        return (rendered + ' (<a href="' + file_url + '">Original Table S7 workbook (publisher)</a>; '
                '<a href="' + table_url + '">Supplement DOI</a>)')
    if (doi or '').lower() == '10.1038/s41467-024-50415-9':
        url = 'https://www.ebi.ac.uk/biostudies/files/S-EPMC11310499/41467_2024_50415_MOESM1_ESM.pdf#page=63'
        title = 'Supplementary Figures 5–6 (BioStudies), pp. 63–64'
        for label in ('comparator predictor-set refitting',):
            link = ('[' + label + '](' + url + ' "' + title + '")') if markdown else (
                '<a href="' + url + '" title="' + title + '">' + label + '</a>')
            rendered = rendered.replace(label, link)
        return rendered
    if (doi or '').lower() != '10.1021/acs.jproteome.4c00522' or 'Table S5' not in text:
        return rendered
    def link(label, url):
        return ('[' + label + '](' + url + ')') if markdown else (
            '<a href="' + html.escape(url, quote=True) + '">' + html.escape(label) + '</a>')
    rendered = rendered.replace('Table S5', link('Table S5',
        'https://doi.org/10.1021/acs.jproteome.4c00522.s005'))
    file_url = 'https://www.ebi.ac.uk/biostudies/files/S-EPMC11385702/pr4c00522_si_005.xlsx'
    if 'raw ELISA validation data' in text:
        rendered = rendered.replace('raw ELISA validation data', link('raw ELISA validation data', file_url))
    elif file_fallback:
        rendered += ' (' + link('Original supplement (BioStudies)', file_url) + ')'
    return rendered


def citation_guide(guide, sources):
    # Keep the related experiment outside the human comparison and its counts.
    esc = html.escape
    body = ['<section id="rna-evidence"><h2>' + esc(guide['heading']) + '</h2>']
    md = ['## ' + guide['heading']]
    for item in guide['items']:
        refs = {item['study']: item['refs']}
        links = [references(refs, sources)]
        md_links = [references(refs, sources, True)]
        for target in [item] + ([item['extra']] if 'extra' in item else []):
            href = 'https://pmc.ncbi.nlm.nih.gov/articles/' + item['pmc'] + '/#' + target['anchor']
            label = 'Original ' + target['locator']
            links.append('<a href="' + esc(href, quote=True) + '">' + esc(label) + '</a>')
            md_links.append('[' + label + '](' + href + ')')
        body.append('<p>' + esc(item['text']) + ' ' + ' · '.join(links) + '</p>')
        md.append(item['text'] + ' ' + ' · '.join(md_links))
    return body + ['</section>'], md


def render(data, sources):
    esc = html.escape
    body = ['<nav><a href="../publications.html">Publications</a> · <a href="' + SLUG + '.md">Markdown version</a></nav>',
            '<p class="eyebrow">Selected evidence guide · not a research article</p>',
            '<h1>' + esc(data['title']) + '</h1>', '<h2>Primary question</h2><p>' + esc(data['question']) + '</p>',
            '<div id="scope"' + SCOPE_STYLE + '><h2>Scope</h2><p>' + esc(data['scope']) + '</p></div>',
            '<p>' + esc(data['answer']) + '</p>']
    note, note_md = citation_guide(data['citation_guide'], sources)
    body.extend(note)
    body += ['<div class="comparison" role="region" aria-label="Study comparison" tabindex="0">',
            '<table><caption>Three selected studies — different analytes and evaluation units</caption><thead><tr>'
            '<th scope="col">Study / source</th><th scope="col">Material / discovery</th><th scope="col">Follow-up / additional evaluation</th>'
            '<th scope="col">Appropriate use</th><th scope="col">Boundary</th></tr></thead><tbody>']
    md = ['# ' + data['title'], '**Selected evidence guide — not a research article**',
          '[Canonical guide](' + URL + ')', '## Primary question', data['question'], '## Scope', data['scope'], data['answer'], *note_md, '## Three selected studies']

    for row in data['studies']:
        s = sources[row['id']]
        ref = {row['id']: row['evidence_refs']}
        body.append('<tr><th scope="row"><a href="#' + row['id'] + '">' + esc(row['label']) + '</a><p>' +
                    references(ref, sources) + '</p></th><td>' + esc(row['discovery']) + '</td><td>' +
                    ''.join('<p>' + esc(row[k]) + '</p>' for k in ('follow_up', 'candidates', 'additional') if k in row) +
                    '</td><td>' + esc(row['use']) + '</td><td>' + esc(row['boundary']) + '</td></tr>')
        md += ['### ' + row['label']] + ['**' + label + ':** ' + row[k] for k, label in FIELDS if k in row]
        md.append(references(ref, sources, True))
    body.append('</tbody></table></div>')
    for i, section in enumerate(data['sections'] + data['qa']):
        label = section.get('label')
        body.append('<section id="question-' + str(i+1) + '"><h2>' + esc(section['heading']) + '</h2>' +
                    ('<p><strong>' + esc(label) + '</strong></p>' if label else '') + '<p>' + esc(section['text']) +
                    '</p><p>' + references(section['refs'], sources) + '</p></section>')
        md += ['## ' + section['heading']] + (['**' + label + '**'] if label else []) + [section['text'], references(section['refs'], sources, True)]
    body.append('<section><h2>Read and reuse the evidence</h2>')
    md.append('## Read and reuse the evidence')
    for row in data['studies']:
        s = sources[row['id']]
        links = [('Original paper page', s['url']), ('Formal DOI', 'https://doi.org/' + s['doi']),
                 ('Study-level CSV', 'https://drgezhang.com/assets/evidence/' + s['slug'] + '.csv')]
        links += [(label, 'https://drgezhang.com/citations/' + s['slug'] + ext) for label, ext in [('BibTeX', '.bib'), ('RIS', '.ris'), ('CSL JSON', '.csl.json')]]
        body.append('<article id="' + row['id'] + '"><h3>' + esc(s['title']) + '</h3><ul>' +
                    ''.join('<li><a href="' + esc(url, quote=True) + '">' + esc(label) + '</a></li>' for label, url in links) + '</ul><h4>Source locators</h4><ul>')
        md += ['### ' + s['title']] + ['- [' + label + '](' + url + ')' for label, url in links] + ['**Source locators**']
        for ref in row['evidence_refs']:
            locator = s['findings'][ref]['source_locator']
            body.append('<li>' + references({row['id']: [ref]}, sources) + ' — ' + supporting_locator(locator, s['doi'], file_fallback=True) + '</li>')
            md.append('- ' + references({row['id']: [ref]}, sources, True) + ' — ' + supporting_locator(locator, s['doi'], markdown=True, file_fallback=True))
        body.append('</ul></article>')
    body.append('</section><p>' + esc(data['closing']) + '</p>')
    md.append(data['closing'])
    schema = {'@context': 'https://schema.org', '@type': 'WebPage', 'name': data['title'], 'url': URL, 'description': data['scope']}
    page = '<!doctype html>\n<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">\n'
    page += '<title>' + esc(data['title']) + '</title><meta name="description" content="' + esc(data['scope'], quote=True) + '">\n'
    page += '<link rel="canonical" href="' + URL + '"><link rel="alternate" type="text/markdown" href="' + URL[:-5] + '.md">\n'
    page += '<link rel="icon" type="image/svg+xml" href="/assets/favicon.svg">\n'
    for prop, value in [('og:type', 'website'), ('og:title', data['title']), ('og:description', data['scope']), ('og:url', URL)]:
        page += '<meta property="' + prop + '" content="' + esc(value, quote=True) + '">\n'
    page += '<script type="application/ld+json">' + json.dumps(schema, ensure_ascii=False).replace('<', '\\u003c') + '</script>\n'
    page += GUIDE_READING_STYLE + '</head><body><main>\n'
    page = with_theme_shell(page + '\n'.join(body) + '\n</main></body></html>\n', guide=True)
    return with_research_measurement(page), '\n\n'.join(md) + '\n'


def validate_page(page, expected_url=URL):
    from html.parser import HTMLParser
    class Identity(HTMLParser):
        def __init__(self):
            super().__init__(); self.h1 = 0; self.canonical = []
        def handle_starttag(self, tag, attrs):
            a = dict(attrs)
            if tag == 'h1': self.h1 += 1
            require(not (tag == 'meta' and a.get('name', '').lower() == 'citation_doi'), 'Guide cannot have citation_doi')
            if tag == 'link' and a.get('rel') == 'canonical': self.canonical.append(a.get('href'))
    p = Identity(); p.feed(page)
    require(p.h1 == 1 and p.canonical == [expected_url], 'Guide identity/canonical mismatch')
    require('ScholarlyArticle' not in page and 'FAQPage' not in page, 'Guide is WebPage only')


def build(root=ROOT, *, search_overrides=None):
    data = load(root); sources = resolve(data, root)
    if search_overrides is None:
        search_overrides = search_metadata.load(root)
    page, markdown = render(data, sources)
    rendered = search_metadata.project(page, search_overrides.get(search_metadata.route(URL))), markdown
    validate_page(rendered[0])
    changed = False
    for extension, text in zip(('html', 'md'), rendered):
        path = root / 'research' / (SLUG + '.' + extension)
        previous = path.read_text(encoding='utf-8') if path.exists() else None
        different = previous != text
        if different:
            ensure_directory(path.parent)
            with modifying(path):
                path.write_text(text, encoding='utf-8')
        if extension == 'html':
            changed = previous is None or (
                without_theme_shell(without_ga4_tag(previous))
                != without_theme_shell(without_ga4_tag(text))
            )
    return changed


def validate(root=ROOT, *, search_overrides=None):
    data = load(root); sources = resolve(data, root)
    if search_overrides is None:
        search_overrides = search_metadata.load(root)
    page, markdown = render(data, sources)
    expected = search_metadata.project(page, search_overrides.get(search_metadata.route(URL))), markdown
    for ext, text in zip(('html', 'md'), expected):
        require((root / 'research' / (SLUG + '.' + ext)).read_text(encoding='utf-8') == text, 'Guide differs from reviewed rendering')
    validate_page(expected[0])
    return {'guides': 1, 'sources': 3, 'source_KFs': 11}


def directory_links():
    return [(URL, load()['title'])] + [
        (comparison_url(guide), guide['title']) for guide in load_comparisons()
    ]


def navigation():
    data = load()
    extra = ''.join('<p><a href="' + comparison_url(d) + '">' + html.escape(d['title']) + '</a></p><p>' + html.escape(d['scope']) + '</p>' for d in load_comparisons())
    return '<section id="selected-evidence-guides"><h2>Selected evidence guides</h2><p><a href="' + URL + '">' + html.escape(data['title']) + '</a></p><p>' + html.escape(data['scope']) + '</p>' + extra + '</section>'


def search_documents(root, start):
    from evidence_discovery import visible_text
    data = load(root)
    page = (root/'research'/(SLUG+'.html')).read_text(encoding='utf-8')
    visible = visible_text(page)
    docs = []
    def add(category, text, anchor='', limitation=False):
        require(text in visible, 'Guide search field is not visibly present')
        require(not anchor or 'id="'+anchor+'"' in page, 'Guide search anchor missing')
        docs.append({'id': start+len(docs), 'result_kind':'guide', 'doi':'', 'title':data['title'],
                     'category':category, 'text':text, 'url':URL+('#'+anchor if anchor else ''), 'limitation':limitation})
    for key in ['title','question','answer','scope','closing']:
        add(key.title(), data[key], 'scope' if key=='scope' else '', key=='scope')
    for row in data['studies']:
        add('Study', row['label'])
        for key, label in FIELDS:
            if key in row: add(label, row[key], limitation=key=='boundary')
    for i, section in enumerate(data['sections']+data['qa']):
        add('Question', section['heading'], 'question-'+str(i+1))
        add('Comparison' if i<3 else 'Q&A', section['text'], 'question-'+str(i+1), i in (1,2,4,5))
    guide = data['citation_guide']
    add('Question', guide['heading'], 'rna-evidence')
    for item in guide['items']:
        add('Comparison', item['text'], 'rna-evidence')
    return docs


# Extractive comparisons reuse this guide pipeline. The original frozen guide
# and its contract above remain unchanged; each new selection is reviewed alone.
COMPARISONS = {
    'circadian-evidence-levels': 'aefbfd3666e325988b9ff9d1208bdac3175f97f192b5c1763225ca6376981524',
    'cardiovascular-prediction-evidence': '4dba9c6931fb63858a744cbdc1e4d96f7be8c282a9cbe14ccfb1aa079bdabb61',
    'atherosclerosis-cell-mechanisms': '7070db30f82b6fff541a6eff64f827e9e0de3e48f508f46b2c03ca791c52f327',
    'cancer-omics-validation': '4179009ea40f13b8f96f83370d8b5a11116a74032ec47a5817fcb7968da28062',
    'gist-resection-evidence': 'ed62e919fd50ac2a335796f99e32361644f3e8994f0d8e864ca8c01164d0346f',
    'pulmonary-hypertension-cell-state-evidence': '247b3e083aa255394e875318cd23dca850de4b5bd37ad98d5cf32760594e882c',
}


def load_comparisons(root=ROOT):
    result = []
    for slug, contract in COMPARISONS.items():
        data = json.loads((root / 'data/research_guides' / (slug + '.json')).read_text(encoding='utf-8'))
        require(data['slug'] == slug and fingerprint(data) == contract,
                'Comparison selection changed: independent review required')
        result.append(data)
    return result


def comparison_url(data):
    return 'https://drgezhang.com/research/' + data['slug'] + '.html'


def research_use_packet(value, studies):
    """Validate reviewed synthesis separately from the unchanged Gold answers.

    The enclosing guide digest binds the new prose and source selection. These
    guards additionally keep sentence references and formal study identities
    intact when the controller is reviewed or extended.
    """
    def fields(row, keys):
        require(isinstance(row, dict) and set(row) == set(keys), 'Research-use fields differ')
    def text(value):
        require(isinstance(value, str) and value and value == value.strip()
                and not any(ord(c) < 32 for c in value), 'Research-use text must be plain and non-empty')
    def identifier(value):
        text(value)
        require(re.fullmatch(r'[a-z][a-z0-9]*(?:-[a-z0-9]+)*', value), 'Unsafe research-use ID')
    def rows(value):
        require(isinstance(value, list) and value, 'Research-use arrays must be non-empty')
    required = ('id', 'question', 'question_zh', 'answer', 'answer_zh', 'answer_source_ids',
                'sources', 'checklist', 'study_roles', 'comparison', 'comparison_note',
                'comparison_note_source_ids', 'research_uses')
    fields(value, required + (('task_workspace',) if isinstance(value, dict) and 'task_workspace' in value else ()))
    identifier(value['id'])
    for key in ('question', 'question_zh', 'answer', 'answer_zh', 'comparison_note'):
        text(value[key])
    sources = {}
    rows(value['sources'])
    for source in value['sources']:
        fields(source, ('id', 'title', 'doi', 'url', 'locator'))
        identifier(source['id'])
        require(source['id'] not in sources, 'Duplicate research-use source ID')
        for key in ('title', 'doi', 'url', 'locator'):
            text(source[key])
        require(re.fullmatch(r'10\.\d{4,9}/[^\s<>\"]+', source['doi'], re.I), 'Invalid research-use source DOI')
        try:
            url = urlsplit(source['url'])
            valid = url.scheme == 'https' and url.hostname and not url.username and not url.password
        except ValueError:
            valid = False
        require(valid, 'Research-use sources require public HTTPS')
        if url.hostname in ('doi.org', 'dx.doi.org'):
            require(unquote(url.path.lstrip('/')).casefold() == source['doi'].casefold(),
                    'Research-use source DOI URL mismatch')
        sources[source['id']] = source
    def refs(value):
        rows(value)
        require(all(isinstance(s, str) and s in sources for s in value)
                and len(set(value)) == len(value), 'Unknown or duplicate research-use source reference')
    refs(value['answer_source_ids'])
    refs(value['comparison_note_source_ids'])
    for key, title in (('checklist', 'dimension'), ('research_uses', 'use')):
        rows(value[key])
        for row in value[key]:
            fields(row, (title, 'text', 'source_ids'))
            text(row[title]); text(row['text']); refs(row['source_ids'])
    study_by_id = {study['id']: study for study in studies}
    rows(value['study_roles'])
    require([row.get('work_id') for row in value['study_roles']] == list(study_by_id),
            'Research-use roles must retain selected study identities and order')
    for row in value['study_roles']:
        fields(row, ('work_id', 'role', 'text', 'source_ids'))
        text(row['role']); text(row['text']); refs(row['source_ids'])
        require(row['work_id'] in row['source_ids'], 'Research-use study role needs its original source')
    fields(value['comparison'], ('caption', 'rows'))
    text(value['comparison']['caption'])
    rows(value['comparison']['rows'])
    require([row.get('work_id') for row in value['comparison']['rows']] == list(study_by_id),
            'Research-use comparison must retain selected study identities and order')
    for row in value['comparison']['rows']:
        fields(row, ('work_id', 'design', 'population', 'endpoint', 'validation', 'metrics', 'doi', 'source_ids'))
        for key in ('design', 'population', 'endpoint', 'validation', 'metrics', 'doi'):
            text(row[key])
        refs(row['source_ids'])
        wid = row['work_id']
        require(wid in sources and wid in row['source_ids'] and row['doi'] == study_by_id[wid]['doi']
                and sources[wid]['doi'] == row['doi'] and sources[wid]['title'] == study_by_id[wid]['title'],
                'Research-use comparison original identity/DOI mismatch')
    if 'task_workspace' in value:
        workspace = value['task_workspace']
        fields(workspace, ('title', 'intro', 'columns', 'display_columns', 'examples', 'decisions'))
        text(workspace['title']); text(workspace['intro'])
        rows(workspace['columns'])
        require(len(workspace['columns']) <= 16, 'Task worksheet has too many columns')
        column_ids = []
        for column in workspace['columns']:
            fields(column, ('id', 'label'))
            text(column['id'])
            require(re.fullmatch(r'[a-z][a-z0-9_-]*', column['id']), 'Unsafe task worksheet column ID')
            text(column['label']); worksheet_csv_cell(column['label'])
            require(column['id'] not in column_ids, 'Duplicate task worksheet column ID')
            column_ids.append(column['id'])
        rows(workspace['display_columns'])
        require(all(isinstance(key, str) and key in column_ids for key in workspace['display_columns'])
                and len(set(workspace['display_columns'])) == len(workspace['display_columns']),
                'Unknown or duplicate displayed worksheet column')
        rows(workspace['examples'])
        require(len(workspace['examples']) <= 12, 'Task worksheet has too many examples')
        for example in workspace['examples']:
            fields(example, ('cells', 'source_ids'))
            fields(example['cells'], column_ids)
            for cell in example['cells'].values():
                text(cell); worksheet_csv_cell(cell)
            refs(example['source_ids'])
        rows(workspace['decisions'])
        for decision in workspace['decisions']:
            fields(decision, ('rule', 'text', 'source_ids'))
            text(decision['rule']); text(decision['text']); refs(decision['source_ids'])
    return {'kind': 'source_linked_methodological_synthesis', **copy.deepcopy(value)}


def worksheet_csv_cell(value):
    """Keep reviewed CSV text literal; allow a numeric negative, not a formula."""
    require(isinstance(value, str) and value and value == value.strip()
            and not any(ord(c) < 32 for c in value), 'Worksheet cell must be plain non-empty text')
    numeric_negative = re.fullmatch(r'-\d+(?:\.\d+)?(?:[eE][+-]?\d+)?', value)
    require(value[0] not in '=+@' and (value[0] != '-' or numeric_negative is not None),
            'Worksheet cell must not start a spreadsheet formula')
    return value


def task_workspace_csv(workspace, blank=False):
    """Static UTF-8 CSV, with all reviewed columns and no executable cells."""
    columns = workspace['columns']
    stream = io.StringIO(newline='')
    writer = csv.writer(stream, lineterminator='\n')
    writer.writerow([worksheet_csv_cell(column['label']) for column in columns])
    if blank:
        writer.writerow([''] * len(columns))
    else:
        for example in workspace['examples']:
            writer.writerow([worksheet_csv_cell(example['cells'][column['id']]) for column in columns])
    return stream.getvalue()


def resolve_research_use(slug, section_id, root=ROOT):
    """Resolve a navigation reference from the sole reviewed guide controller."""
    require(slug in COMPARISONS, 'Unknown research-use guide reference')
    data = json.loads((Path(root) / 'data/research_guides' / (slug + '.json')).read_text(encoding='utf-8'))
    packet = comparison_packet(data, root)
    use = packet.get('research_use')
    require(use and use['id'] == section_id, 'Unknown research-use section reference')
    return {**copy.deepcopy(use), 'guide_url': packet['canonical_url'] + '#' + use['id']}


def urls(root=ROOT):
    return [URL] + [comparison_url(d) for d in load_comparisons(root)]


def comparison_sources(rows, root, public, contribution_first=False):
    studies = []
    for row in rows:
        path = root / row['source_json']
        require(path.resolve().is_relative_to((root / 'data/deep_geo').resolve()), 'Unsafe comparison source path')
        c = json.loads(path.read_text(encoding='utf-8'))
        require(c['doi'] == row['source_doi'] and c['version'] == 2 and c['doi'] in public,
                'Comparison source identity/version mismatch')
        require(fingerprint(scientific_content(c)) == row['source_fingerprint'],
                'Comparison scientific source changed: re-review required')
        p = public[c['doi']]
        require(p['slug'] == row['id'], 'Comparison source slug mismatch')
        url = 'https://drgezhang.com/papers/' + p['slug'] + '.html'
        page = (root / 'papers' / (p['slug'] + '.html')).read_text(encoding='utf-8')
        findings = {f['id']: f for f in c['key_findings']}
        selected = []
        for index in row['qa_indices']:
            require(isinstance(index, int) and 1 <= index <= len(c['qa']), 'Invalid reviewed question index')
            qa = c['qa'][index - 1]
            refs = qa.get('evidence_refs', [])
            require(refs and all(ref in findings and findings[ref].get('source_locator') for ref in refs),
                    'Selected comparison answer needs encoded source locators')
            require('id="qa-' + str(index) + '"' in page, 'Missing comparison answer anchor')
            for ref in refs:
                require('id="' + ref.lower() + '"' in page, 'Missing comparison finding anchor')
            selected.append({**qa, 'answer_url': url + '#qa-' + str(index),
                             'source_pointer': row['source_json'] + '#/qa/' + str(index - 1),
                             'supporting_evidence': [findings[ref] for ref in refs]})
        studies.append({'id': row['id'], 'task': row['task'], 'doi': c['doi'], 'title': p['title'],
                        'evidence_unit': 'doi:' + c['doi'], 'paper_url': url,
                        'doi_url': 'https://doi.org/' + c['doi'],
                        'source_json': row['source_json'], 'source_fingerprint': row['source_fingerprint'],
                        'study_profile': c['study_profile'], 'selected_questions': selected,
                        'evidence_scope': c['evidence_scope'], 'limitations': c['limitations']})
        if contribution_first:
            studies[-1]['publication'] = {key: p[key] for key in ('authors', 'year', 'journal', 'type') if key in p}
    require(len({s['doi'] for s in studies}) == len(studies), 'Duplicate DOI in comparison')
    return studies


def evidence_navigation_packet(data, root, public):
    """Resolve short guide routes through the same reviewed QA/source contract."""
    require(set(data) == {'id', 'title', 'intro', 'sources', 'rows'}
            and re.fullmatch(r'[a-z][a-z0-9]*(?:-[a-z0-9]+)*', data['id'])
            and all(isinstance(data[key], str) and data[key].strip() for key in ('title', 'intro')),
            'Invalid evidence navigation block')
    sources = comparison_sources(data['sources'], root, public)
    require(sources and len({s['id'] for s in sources}) == len(sources),
            'Evidence navigation needs unique reviewed sources')
    answers = {(s['id'], index): (s, qa)
               for row, s in zip(data['sources'], sources)
               for index, qa in zip(row['qa_indices'], s['selected_questions'])}
    rows, used = [], set()
    for row in data['rows']:
        require(set(row) == {'role', 'observation', 'boundary', 'refs'}
                and all(isinstance(row[key], str) and row[key].strip()
                        for key in ('role', 'observation', 'boundary'))
                and isinstance(row['refs'], dict) and row['refs'],
                'Invalid evidence navigation row')
        links = []
        for key, indices in row['refs'].items():
            require(isinstance(indices, list) and indices
                    and all(type(index) is int and (key, index) in answers for index in indices),
                    'Unknown evidence navigation answer')
            for index in indices:
                source, qa = answers[key, index]
                links.append({'work_id': key, 'title': source['title'],
                              'doi': source['doi'], 'doi_url': source['doi_url'],
                              'question': qa['question'], 'answer_url': qa['answer_url'],
                              'source_pointer': qa['source_pointer'],
                              'source_fingerprint': source['source_fingerprint'],
                              'supporting_evidence': [
                                  {'id': f['id'], 'source_locator': f['source_locator'],
                                   'finding_url': source['paper_url'] + '#' + f['id'].lower()}
                                  for f in qa['supporting_evidence']]})
                used.add((key, index))
        rows.append({key: row[key] for key in ('role', 'observation', 'boundary')} | {'links': links})
    require(rows and used == set(answers), 'Unused evidence navigation answer binding')
    return {key: data[key] for key in ('id', 'title', 'intro')} | {'rows': rows}


def render_evidence_navigation(nav):
    esc = html.escape
    def link(label, url):
        return '<a href="' + esc(url, quote=True) + '">' + esc(label) + '</a>'
    body = ['<section id="' + nav['id'] + '"><h2>' + esc(nav['title']) + '</h2><p>'
            + esc(nav['intro']) + '</p>',
            '<div class="comparison" role="region" aria-label="' + esc(nav['title'], quote=True)
            + '" tabindex="0"><table><caption>' + esc(nav['title']) + '</caption><thead><tr>'
            '<th scope="col">Evidence role</th><th scope="col">Reviewed contribution</th>'
            '<th scope="col">Scope</th><th scope="col">Direct source answers</th></tr></thead><tbody>']
    md = ['## ' + nav['title'], nav['intro']]
    table_lines = ['| Evidence role | Reviewed contribution | Scope | Direct source answers |',
                   '| --- | --- | --- | --- |']
    for row in nav['rows']:
        dois = dict.fromkeys((source['doi'], source['doi_url']) for source in row['links'])
        answers_html = '<br>'.join(link(source['question'], source['answer_url']) for source in row['links'])
        answers_md = '; '.join('[' + source['question'] + '](' + source['answer_url'] + ')'
                               for source in row['links'])
        doi_html = ' · '.join(link(doi, url) for doi, url in dois)
        doi_md = ' · '.join('[' + doi + '](' + url + ')' for doi, url in dois)
        body.append('<tr><th scope="row">' + esc(row['role']) + '</th><td>'
                    + esc(row['observation']) + '</td><td>' + esc(row['boundary'])
                    + '</td><td>' + answers_html + '<p>' + doi_html + '</p></td></tr>')
        table_lines.append('| ' + ' | '.join(row[key].replace('|', '\\|')
                                    for key in ('role', 'observation', 'boundary'))
                  + ' | ' + answers_md + '; DOI: ' + doi_md + ' |')
    body.append('</tbody></table></div></section>')
    return '\n'.join(body), md + ['\n'.join(table_lines)]


def comparison_packet(data, root=ROOT):
    require(data['slug'] in COMPARISONS and fingerprint(data) == COMPARISONS[data['slug']],
            'Comparison contract changed: independent review required')
    master = json.loads((root / 'data/publications_master.json').read_text(encoding='utf-8'))
    public = {p.get('doi', '').lower(): p for p in master if not is_withdrawn(p)}
    require(not any(p.get('slug') == data['slug'] or p.get('title') == data['title'] for p in master),
            'Comparison must not enter publication master')
    studies = comparison_sources(data['studies'], root, public, data.get('contribution_first') is True)
    packet = {'version': 1, 'kind': 'selective_author_evidence_comparison',
            **{k: data[k] for k in ('title', 'question', 'scope', 'reading_rule')},
            'canonical_url': comparison_url(data), 'studies': studies}
    require('contribution_first' not in data or type(data['contribution_first']) is bool,
            'Comparison presentation flag must be boolean')
    if data.get('contribution_first') is True:
        packet['presentation'] = 'contribution-first-v1'
    if 'evidence_navigation' in data:
        packet['evidence_navigation'] = evidence_navigation_packet(data['evidence_navigation'], root, public)
    if 'research_use' in data:
        packet['research_use'] = research_use_packet(data['research_use'], studies)
    if 'related_primary_source' in data:
        source = data['related_primary_source']
        require(isinstance(source, dict) and set(source) == {'title', 'doi', 'summary'}
                and all(isinstance(value, str) and value.strip() == value and value
                        for value in source.values()), 'Invalid related primary source')
        doi = source['doi']
        require(re.fullmatch(r'10\.\d{4,9}/[-./()_A-Za-z0-9]+', doi)
                and all(doi.casefold() != study['doi'].casefold() for study in studies),
                'Related primary source requires a separate DOI')
        packet['related_primary_source'] = {**source, 'doi_url': 'https://doi.org/' + doi}
    return packet


def render_task_workspace(workspace, guide_url, section_id, refs, md_refs):
    """A compact visible comparison with the full reviewed worksheet download."""
    require(isinstance(guide_url, str) and re.fullmatch(
        r'https://drgezhang\.com/research/[a-z][a-z0-9]*(?:-[a-z0-9]+)*\.html', guide_url),
        'Task worksheet requires its canonical guide URL')
    esc = html.escape
    csv_url = guide_url[:-5] + '.worksheet.csv'
    blank_url = guide_url[:-5] + '.blank.csv'
    labels = {column['id']: column['label'] for column in workspace['columns']}
    shown = workspace['display_columns']
    body = ['<section id="' + section_id + '-task-workspace" class="task-workspace"><h3>'
            + esc(workspace['title']) + '</h3><p>' + esc(workspace['intro']) + '</p>',
            '<p id="' + section_id + '-downloads" tabindex="-1"><a href="' + esc(csv_url, quote=True) + '" download>Download completed worksheet (CSV)</a> · '
            '<a href="' + esc(blank_url, quote=True) + '" download>Download blank worksheet (CSV)</a></p>',
            '<div id="' + section_id + '-worksheet" class="comparison" role="region" aria-label="' + esc(workspace['title'], quote=True)
            + '" tabindex="0"><table><caption>' + esc(workspace['title']) + '</caption><thead><tr>'
            + ''.join('<th scope="col">' + esc(labels[key]) + '</th>' for key in shown)
            + '<th scope="col">Sources</th></tr></thead><tbody>']
    md = ['### ' + workspace['title'], workspace['intro'],
          '[Download completed worksheet (CSV)](' + csv_url + ') · [Download blank worksheet (CSV)](' + blank_url + ')',
          '| ' + ' | '.join(labels[key].replace('|', '\\|') for key in shown) + ' | Sources |',
          '| ' + ' | '.join('---' for _ in range(len(shown) + 1)) + ' |']
    for example in workspace['examples']:
        cells = [example['cells'][key] for key in shown]
        body.append('<tr><th scope="row">' + esc(cells[0]) + '</th>'
                    + ''.join('<td>' + esc(cell) + '</td>' for cell in cells[1:])
                    + '<td>' + refs(example['source_ids']) + '</td></tr>')
        md.append('| ' + ' | '.join(cell.replace('|', '\\|') for cell in cells)
                  + ' | ' + md_refs(example['source_ids']) + ' |')
    body.append('</tbody></table></div><h4>Decisions from the comparison</h4><ul>')
    md.append('#### Decisions from the comparison')
    for decision in workspace['decisions']:
        body.append('<li><strong>' + esc(decision['rule']) + ':</strong> ' + esc(decision['text'])
                    + ' ' + refs(decision['source_ids']) + '</li>')
        md.append('- **' + decision['rule'] + ':** ' + decision['text'] + ' ' + md_refs(decision['source_ids']))
    body.append('</ul></section>')
    return '\n'.join(body), md


CELL_GUIDE = 'https://drgezhang.com/research/atherosclerosis-cell-mechanisms.html'


def render_research_use(use, studies, guide_url=None):
    """Public, source-linked answer, metric table and research uses in HTML/MD."""
    esc = html.escape
    sid = use['id']
    source_by_id = {source['id']: source for source in use['sources']}
    study_by_id = {study['id']: study for study in studies}
    def refs(ids):
        return ' '.join('<a href="#' + sid + '-source-' + source + '">['
                        + str(list(source_by_id).index(source) + 1) + ']</a>' for source in ids)
    def md_refs(ids):
        return ' '.join('[' + str(list(source_by_id).index(source) + 1) + ']('
                        + source_by_id[source]['url'] + ')' for source in ids)
    # Keep the task and formal article together even if a reader stops before
    # the source table. Only the reviewed studies belong in this short list.
    body = ['<section id="' + sid + '" class="research-use"><h2>' + esc(use['question']) + '</h2>',
            '<p lang="zh">' + esc(use['question_zh']) + '</p>',
            '<p><strong>Selected papers by research task</strong></p><ul>']
    md = ['## ' + use['question'], use['question_zh'], '**Selected papers by research task**']
    study_links = []
    for study in studies:
        task, paper = study['task'], study['paper_url']
        doi, resolver = study['doi'], study['doi_url']
        body.append('<li><a href="' + esc(paper, quote=True) + '">' + esc(task)
                    + '</a> · <a href="' + esc(resolver, quote=True) + '">' + esc(doi) + '</a></li>')
        study_links.append('- [' + task + '](' + paper + ') · [' + doi + '](' + resolver + ')')
    body += ['</ul>', '<p><strong>Source-linked methodological synthesis:</strong> ' + esc(use['answer']) + ' '
             + refs(use['answer_source_ids']) + '</p>',
             '<p lang="zh">' + esc(use['answer_zh']) + '</p><h3>Evaluation checklist</h3><ul>']
    md += ['\n'.join(study_links), '**Source-linked methodological synthesis:** '
           + use['answer'] + ' ' + md_refs(use['answer_source_ids']), use['answer_zh'], '### Evaluation checklist']
    for row in use['checklist']:
        body.append('<li><strong>' + esc(row['dimension']) + ':</strong> ' + esc(row['text']) + ' ' + refs(row['source_ids']) + '</li>')
        md.append('- **' + row['dimension'] + ':** ' + row['text'] + ' ' + md_refs(row['source_ids']))
    if 'task_workspace' in use:
        workspace_html, workspace_md = render_task_workspace(
            use['task_workspace'], guide_url, sid, refs, md_refs)
        body += ['</ul>', workspace_html, '<h3>How the selected papers contribute</h3><ul>']
        md += workspace_md
    else:
        body.append('</ul><h3>How the selected papers contribute</h3><ul>')
    md.append('### How the selected papers contribute')
    for row in use['study_roles']:
        study = study_by_id[row['work_id']]
        body.append('<li><strong><a href="#' + study['id'] + '">' + esc(row['role'])
                    + '</a>:</strong> ' + esc(row['text']) + ' ' + refs(row['source_ids']) + '</li>')
        md.append('- **[' + row['role'] + '](' + study['paper_url'] + '):** ' + row['text'] + ' ' + md_refs(row['source_ids']))
    mechanism = guide_url == CELL_GUIDE
    headings = (('Study / design', 'Population or model', 'Readouts', 'Evidence and limits', 'Sample sizes and timing', 'Original source')
                if mechanism else
                ('Paper / design', 'Population', 'Endpoint / horizon', 'Validation', 'Reported evaluation', 'Original source'))
    label = ('id="cell-type-mechanisms-comparison" aria-labelledby="mechanism-caption"'
             if mechanism else 'aria-label="Model evaluation evidence"')
    caption = '<caption id="mechanism-caption">' if mechanism else '<caption>'
    body.append('</ul><div class="comparison" role="region" ' + label + ' tabindex="0"><table>' + caption
                + esc(use['comparison']['caption']) + '</caption><thead><tr>'
                + ''.join('<th>' + heading + '</th>' for heading in headings) + '</tr></thead><tbody>')
    md.append('### ' + use['comparison']['caption'])
    table_md = ['| ' + ' | '.join(headings) + ' |', '| --- | --- | --- | --- | --- | --- |']
    for row in use['comparison']['rows']:
        study = study_by_id[row['work_id']]
        body.append('<tr><th scope="row"><a href="' + esc(study['paper_url'], quote=True) + '">' + esc(study['title'])
                    + '</a><br>' + esc(row['design']) + '</th>'
                    + ''.join('<td>' + esc(row[key]) + '</td>' for key in ('population', 'endpoint', 'validation', 'metrics'))
                    + '<td><a href="' + esc(study['doi_url'], quote=True) + '">' + esc(row['doi']) + '</a> '
                    + refs(row['source_ids']) + '</td></tr>')
        cells = ['[' + study['title'] + '](' + study['paper_url'] + '); ' + row['design']]
        cells += [row[key] for key in ('population', 'endpoint', 'validation', 'metrics')]
        cells += ['[' + row['doi'] + '](' + study['doi_url'] + ') ' + md_refs(row['source_ids'])]
        table_md.append('| ' + ' | '.join(cell.replace('|', '\\|') for cell in cells) + ' |')
    # Markdown tables require adjacent lines. Preserve the other guides verbatim.
    md.append(('\n' if mechanism else '\n\n').join(table_md))
    body.append('</tbody></table></div><p>' + esc(use['comparison_note']) + ' ' + refs(use['comparison_note_source_ids']) + '</p><h3>Research applications</h3><ul>')
    md += [use['comparison_note'] + ' ' + md_refs(use['comparison_note_source_ids']), '### Research applications']
    for row in use['research_uses']:
        body.append('<li><strong>' + esc(row['use']) + ':</strong> ' + esc(row['text']) + ' ' + refs(row['source_ids']) + '</li>')
        md.append('- **' + row['use'] + ':** ' + row['text'] + ' ' + md_refs(row['source_ids']))
    source_anchor = ' id="mechanism-sources"' if mechanism else ''
    body.append('</ul><h3' + source_anchor + '>Sources and locators</h3><ol>')
    md.append('### Sources and locators')
    for source in use['sources']:
        locator_doi = source['doi'] if (guide_url == 'https://drgezhang.com/research/cardiovascular-prediction-evidence.html'
                                        and source['id'] in ('aihflevel', 'easix-ckm')) else ''
        body.append('<li id="' + sid + '-source-' + source['id'] + '"><a href="' + esc(source['url'], quote=True) + '">'
                    + esc(source['title']) + '</a> · DOI: <a href="https://doi.org/' + esc(source['doi'], quote=True) + '">'
                    + esc(source['doi']) + '</a> — ' + supporting_locator(source['locator'], locator_doi) + '</li>')
        md.append('- [' + source['title'] + '](' + source['url'] + ') · DOI: [' + source['doi']
                  + '](https://doi.org/' + source['doi'] + ') — ' + supporting_locator(source['locator'], locator_doi, markdown=True))
    body.append('</ol></section>')
    return '\n'.join(body), md


def render_comparison(packet):
    esc = html.escape
    url = packet['canonical_url']
    contribution_first = packet.get('presentation') == 'contribution-first-v1'
    label = 'Selected author evidence guide' if contribution_first else 'Selected evidence comparison · not a research article'
    link = lambda label, href: '<a href="' + esc(href, quote=True) + '">' + esc(label) + '</a>'
    def value_html(value):
        if isinstance(value, dict):
            return '<dl>' + ''.join('<dt>' + esc(k.replace('_', ' ')) + '</dt><dd>' + value_html(v) + '</dd>' for k, v in value.items()) + '</dl>'
        if isinstance(value, list): return '<ul>' + ''.join('<li>' + value_html(v) + '</li>' for v in value) + '</ul>'
        return esc(json.dumps(value) if not isinstance(value, str) else value)
    def value_md(value, level=0):
        if isinstance(value, dict):
            return '\n'.join('  '*level + '- **' + k.replace('_', ' ') + ':**\n' + value_md(v, level+1) for k,v in value.items())
        if isinstance(value, list): return '\n'.join('  '*level + '- ' + value_md(v, level+1).lstrip() for v in value)
        return '  '*level + (json.dumps(value) if not isinstance(value, str) else value)
    body = ['<nav>' + link('Publications', '../publications.html') + ' · ' + link('Markdown', url[:-5]+'.md') + ' · ' + link('Source matrix JSON', url[:-5]+'.json') + '</nav>',
            '<p class="eyebrow">' + label + '</p>',
            '<h1>' + esc(packet['title']) + '</h1><h2>' + esc(packet['question']) + '</h2>',
            '<div id="scope"' + SCOPE_STYLE + '><p>' + esc(packet['scope']) + '</p><p>' + esc(packet['reading_rule']) + '</p></div>',
            '<div class="comparison" role="region" aria-label="Research task comparison" tabindex="0"><table><caption>Different research tasks and evidence types</caption><thead><tr><th>Research task</th><th>Reviewed design</th><th>Reviewed evidence type</th></tr></thead><tbody>']
    md = ['# ' + packet['title'], '**Selected author evidence guide**' if contribution_first else '**Selected evidence comparison — not a research article**',
          '[Canonical comparison](' + url + ')', '## ' + packet['question'], packet['scope'], packet['reading_rule']]
    use = packet.get('research_use')
    if use and use.get('task_workspace'):
        sid = esc(use['id'], quote=True)
        # Keep the two native fragment links between the research question and scope.
        body.insert(3, '<nav class="worksheet-links" aria-label="Study comparison">'
                    '<a class="btn primary" href="#' + sid + '-worksheet">Compare studies</a>'
                    '<a class="btn" href="#' + sid + '-downloads">Get CSV files</a></nav>')
    if url == CELL_GUIDE:
        # The same research question already opens the bilingual synthesis.
        require(packet['question'] == packet['research_use']['question'], 'Mechanism guide questions differ')
        body[0] = ('<nav class="guide-tools" aria-label="Guide resources">'
                   '<a class="brand" href="../index.html">Ge Zhang</a>'
                   + link('Publications', '../publications.html') + link('Questions', 'questions.html')
                   + link('Markdown', url[:-5]+'.md') + link('Source matrix JSON', url[:-5]+'.json') + '</nav>')
        title = esc(packet['title']).replace('smooth-muscle', '<span>smooth-muscle</span>')
        body[1:3] = [
            '<div class="mechanism-intro">' + body[1] + '<h1>' + title + '</h1>'
            '<nav aria-label="In this guide"><a class="btn primary" href="#cell-type-mechanisms-comparison">'
            'Compare studies <span aria-hidden="true">↓</span></a>'
            '<a href="#cell-type-mechanisms">Research question</a>'
            '<a href="#mechanism-sources">Sources and locators</a></nav></div>']
        md = [line for line in md if line != '## ' + packet['question']]
    if packet.get('evidence_navigation'):
        navigation_html, navigation_md = render_evidence_navigation(packet['evidence_navigation'])
        body.insert(-1, navigation_html)
        md += navigation_md
    if packet.get('related_primary_source'):
        source = packet['related_primary_source']
        heading = 'Related primary evidence in continuing care'
        body.insert(-1, '<section id="related-primary-source"><h2>' + esc(heading) + '</h2><p>'
                    + link(source['title'], source['doi_url']) + '</p><p>'
                    + esc(source['summary']) + '</p></section>')
        md += ['## ' + heading, '[' + source['title'] + '](' + source['doi_url'] + ')', source['summary']]
    if use:
        synthesis_html, synthesis_md = render_research_use(use, packet['studies'], url)
        # Keep every legacy guide byte-identical when the optional section is absent.
        body.insert(-1, synthesis_html)
        md += synthesis_md
    for s in packet['studies']:
        body.append('<tr><th scope="row">' + link(s['task'], '#'+s['id']) + '</th><td>' + esc(s['study_profile']['study_design']) + '</td><td>' + esc(s['study_profile']['evidence_type']) + '</td></tr>')
    body.append('</tbody></table></div>')
    for s in packet['studies']:
        base = 'https://drgezhang.com/citations/' + s['id']
        links = [('Author evidence page',s['paper_url']), ('Formal publication DOI',s['doi_url']),
                 ('BibTeX',base+'.bib'), ('RIS',base+'.ris'), ('CSL JSON',base+'.csl.json')]
        body += ['<article id="' + s['id'] + '"><h2>' + esc(s['task']) + '</h2><h3>' + esc(s['title']) + '</h3>']
        md += ['## ' + s['task'], '### ' + s['title']]
        if contribution_first:
            publication = s['publication']
            if 'authors' in publication:
                authors = '; '.join(publication['authors'])
                body.append('<p class="guide-publication-authors"><strong>Authors:</strong> ' + esc(authors) + '</p>')
                md.append('**Authors:** ' + authors)
            details = [(label, str(publication[key])) for key, label in
                       (('year', 'Year'), ('journal', 'Journal'), ('type', 'Publication type')) if key in publication]
            if details:
                body.append('<p class="guide-publication-details">' + esc(' · '.join(label + ': ' + value for label, value in details)) + '</p>')
                md.append(' · '.join('**' + label + ':** ' + value for label, value in details))
        body.append('<p>' + ' · '.join(link(label,href) for label,href in links) + '</p>')
        md.append(' · '.join('['+label+']('+href+')' for label,href in links))
        if not contribution_first:
            body.append('<h3>Reviewed study profile</h3>' + value_html(s['study_profile']))
            md += ['### Reviewed study profile', value_md(s['study_profile'])]
        for qa in s['selected_questions']:
            body.append('<section><h3>' + link(qa['question'], qa['answer_url']) + '</h3><p>' + esc(qa['answer']) + '</p><ul>')
            md += ['### ' + qa['question'], qa['answer'], '[Unchanged reviewed answer](' + qa['answer_url'] + ')']
            for f in qa['supporting_evidence']:
                href = s['paper_url'] + '#' + f['id'].lower()
                body.append('<li>' + link(f['id'],href) + ' — ' + supporting_locator(f['source_locator'], s['doi']) + '</li>')
                md.append('- ['+f['id']+']('+href+') — '+supporting_locator(f['source_locator'], s['doi'], markdown=True))
            body.append('</ul></section>')
        if contribution_first:
            body.append('<h3>Reviewed study profile</h3>' + value_html(s['study_profile']))
            md += ['### Reviewed study profile', value_md(s['study_profile'])]
        for key,label in [('evidence_scope','Complete reviewed evidence scope'),('limitations','Complete reviewed limitations')]:
            body.append('<h3>' + label + '</h3>' + value_html(s[key]))
            md += ['### ' + label, value_md(s[key])]
        body.append('</article>')
    # Reuse the existing guide's minimal reading styles, not a new UI system.
    schema = {'@context':'https://schema.org', '@type':'WebPage', 'name':packet['title'], 'url':url, 'description':packet['scope']}
    head = '<!doctype html>\n<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
    head += '<title>'+esc(packet['title'])+'</title><meta name="description" content="'+esc(packet['scope'],quote=True)+'">'
    head += '<link rel="canonical" href="'+url+'"><link rel="alternate" type="text/markdown" href="'+url[:-5]+'.md">'
    head += '<link rel="alternate" type="application/json" href="'+url[:-5]+'.json">'
    head += '<script type="application/ld+json">'+json.dumps(schema,ensure_ascii=False).replace('<','\\u003c')+'</script>'
    extra = '<link rel="stylesheet" href="../assets/mechanisms.css">' if url == CELL_GUIDE else ''
    page = with_theme_shell(head + GUIDE_READING_STYLE + extra + '</head><body><main>\n' + '\n'.join(body) + '\n</main></body></html>\n', guide=True)
    validate_page(page, url)
    return with_research_measurement(page), '\n\n'.join(md)+'\n', json.dumps(packet,ensure_ascii=False,indent=2)+'\n'


def build_comparisons(root=ROOT, validate_only=False, *, search_overrides=None):
    if search_overrides is None:
        search_overrides = search_metadata.load(root)
    changed = {}
    for data in load_comparisons(root):
        packet = comparison_packet(data, root)
        page, markdown, machine = render_comparison(packet)
        route = search_metadata.route(comparison_url(data))
        page = search_metadata.project(page, search_overrides.get(route))
        outputs = [('html', page), ('md', markdown), ('json', machine)]
        workspace = packet.get('research_use', {}).get('task_workspace')
        if workspace is not None:
            outputs += [('worksheet.csv', task_workspace_csv(workspace)),
                        ('blank.csv', task_workspace_csv(workspace, blank=True))]
        for ext,text in outputs:
            path = root/'research'/(data['slug']+'.'+ext)
            is_csv = ext.endswith('.csv')
            previous = ((path.read_bytes().decode('utf-8') if is_csv else path.read_text(encoding='utf-8'))
                        if path.exists() else None)
            if validate_only: require(previous == text, 'Comparison differs from source-bound rendering: '+ext)
            elif previous != text:
                with modifying(path):
                    if is_csv: path.write_bytes(text.encode('utf-8'))
                    else: path.write_text(text,encoding='utf-8')
            if ext == 'html':
                changed[comparison_url(data)] = previous is None or (
                    without_theme_shell(without_ga4_tag(previous))
                    != without_theme_shell(without_ga4_tag(text))
                )
    return changed


def comparison_search_documents(root, start):
    """Append guide navigation without renumbering existing paper/QA records."""
    docs = []
    research_uses = []
    packets = []
    for data in load_comparisons(root):
        packet = comparison_packet(data, root)
        packets.append(packet)
        if packet.get('research_use'):
            research_uses.append((packet, packet['research_use']))
        for s in packet['studies']:
            for qa in s['selected_questions']:
                docs.append({'id':start+len(docs), 'result_kind':'guide', 'doi':'',
                             'title':packet['title'], 'category':'Selected evidence comparison',
                             'text':qa['question']+'\n'+qa['answer'],
                             'url':packet['canonical_url']+'#'+s['id'], 'limitation':False})
    # Keep existing guide IDs stable; the new answer comes from the same
    # reviewed controller and visible section, not a second answer database.
    for packet, use in research_uses:
        docs.append({'id':start+len(docs), 'result_kind':'guide', 'doi':'',
                     'title':packet['title'], 'category':'Research-use answer',
                     'text':use['question']+'\n'+use['answer'],
                     'url':packet['canonical_url']+'#'+use['id'], 'limitation':False})
    # Append object identities after the established passage IDs. A guide title
    # and purpose must be searchable even when no selected Q&A repeats them.
    for packet in packets:
        url = packet['canonical_url']
        for category, key in [('Title', 'title'), ('Research question', 'question'),
                              ('Guide scope', 'scope'), ('Reading rule', 'reading_rule')]:
            docs.append({'id':start+len(docs), 'result_kind':'guide', 'doi':'',
                         'title':packet['title'], 'category':category, 'text':packet[key],
                         'url':url, 'limitation':False})
        use = packet.get('research_use', {})
        workspace = use.get('task_workspace')
        if not workspace:
            continue
        parent = url + '#' + use['id'] + '-task-workspace'
        for suffix, label in [('worksheet.csv', 'Completed worksheet (CSV)'),
                              ('blank.csv', 'Blank worksheet (CSV)')]:
            target = url[:-5] + '.' + suffix
            for category, value in [('Title', workspace['title'] + ' — ' + label),
                                     ('Resource purpose', workspace['intro']),
                                     ('Resource contents', '\n'.join(c['label'] for c in workspace['columns']))]:
                docs.append({'id':start+len(docs), 'result_kind':'resource', 'doi':'',
                             'title':workspace['title'] + ' — ' + label,
                             'category':category, 'text':value, 'url':target,
                             'parent_url':parent, 'resource_type':label, 'limitation':False})
    return docs


def cited_source_search_documents(root, start):
    """Index visible citation titles/questions with their existing formal DOIs."""
    from evidence_discovery import visible_text
    original = load(root)
    sources = resolve(original, root)
    rows = [(sources[row['id']]['title'], sources[row['id']]['doi'], row['id'], 'Cited source title')
            for row in original['studies']]
    entries = [(URL, original['title'], rows)]
    for data in load_comparisons(root):
        packet = comparison_packet(data, root)
        rows = [(study['title'], study['doi'], study['id'], 'Cited source title') for study in packet['studies']]
        use = packet.get('research_use')
        if use:
            rows += [(source['title'], source['doi'], use['id'], 'Cited source title') for source in use['sources']]
        navigation = packet.get('evidence_navigation')
        if navigation:
            rows += [(source['question'], source['doi'], navigation['id'], 'Cited source question')
                     for row in navigation['rows'] for source in row['links']]
        related = packet.get('related_primary_source')
        if related:
            rows.append((related['title'], related['doi'], 'related-primary-source', 'Cited source title'))
        entries.append((packet['canonical_url'], packet['title'], rows))
    docs = []
    for url, title, rows in entries:
        page = (root / urlsplit(url).path.lstrip('/')).read_text(encoding='utf-8')
        visible = visible_text(page)
        seen = set()
        for source_text, doi, anchor, category in rows:
            if doi.casefold() in seen:
                continue
            seen.add(doi.casefold())
            require(source_text in visible and ('https://doi.org/'+doi).casefold() in page.casefold(),
                    'Guide source identity is not visible: '+url+' / '+doi)
            require('id="' + anchor + '"' in page, 'Guide source context anchor missing')
            docs.append({'id':start+len(docs), 'result_kind':'guide', 'doi':'',
                         'title':title, 'category':category, 'text':source_text+'\n'+doi,
                         'url':url+'#'+anchor, 'source_doi':doi, 'limitation':False})
    return docs


if __name__ == "__main__":
    build()
    build_comparisons()
    print('GUIDE PASS:', validate())
