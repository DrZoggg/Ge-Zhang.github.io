"""Reviewed presentation choices for paper evidence."""
import html
import json
from html.parser import HTMLParser
from sync_common import ROOT, norm_doi
from evidence_discovery import ui
import research_guides

STANDALONE_V2 = 'standalone-v2-v1'
MIGRATED_LIMITED_V2 = 'standalone-v2-from-limited-v1'
PILOT_DOIS = frozenset(('10.1021/acs.jproteome.4c00522', '10.1111/jcmm.17789',
                        '10.1186/s12915-025-02400-x', '10.1038/s41467-024-50415-9',
                        '10.1186/s12967-022-03795-9', '10.1136/jitc-2024-010127'))
STYLESHEET = '<link rel="stylesheet" href="../assets/evidence-presentation.css">'
PAPER_GUIDE_LINKS = {
    ('10.1038/s41698-026-01699-1', 'circadian-evidence-levels'): {
        'anchor': 'cancer-survival',
        'label': 'Compare circadian expression and survival in colorectal, liver and lung cancers',
    },
    ('10.1016/j.joim.2025.06.003', 'circadian-evidence-levels'): {
        'anchor': 'cancer-survival',
        'label': 'Compare circadian expression and survival in colorectal, liver and lung cancers',
    },
    ('10.71321/fy14v342', 'circadian-evidence-levels'): {
        'anchor': 'cancer-survival',
        'label': 'Compare circadian expression and survival in colorectal, liver and lung cancers',
    },
    ('10.1038/s41598-025-98859-3', 'gist-resection-evidence'): {
        'anchor': 'resection-evidence-task-workspace',
        'label': 'Check patient overlap between junctional and gastric GIST reports',
    },
    ('10.1186/s10020-024-00963-z', 'pulmonary-hypertension-cell-state-evidence'): {
        'anchor': 'pah-cell-state-evidence',
        'label': 'Compare the PETS analysis and immune estimates from GSE117261',
    },
    ('10.1186/s12931-024-02978-w', 'pulmonary-hypertension-cell-state-evidence'): {
        'anchor': 'pah-cell-state-evidence',
        'label': 'Compare inferred immune composition and classifier evaluation in GSE117261',
    },
    ('10.1007/s10238-024-01439-4', 'cancer-omics-validation'): {
        'anchor': 'luad-biomarker-evidence',
        'label': 'Compare survival scores evaluated in GSE31210',
    },
    ('10.1111/jcmm.18408', 'cancer-omics-validation'): {
        'anchor': 'luad-biomarker-evidence',
        'label': 'Compare LPAS and other survival scores evaluated in GSE31210',
    },
    ('10.1200/po.24.00089', 'cancer-omics-validation'): {
        'anchor': 'cancer-validation-task-selection',
        'label': 'Compare clinical prognosis, local recurrence and surgical associations',
    },
    ('10.1016/j.joim.2025.06.003', 'cancer-omics-validation'): {
        'anchor': 'cancer-validation-task-selection',
        'label': 'Compare HCC subtype transfer and survival-score evaluation',
    },
    ('10.1038/s41467-024-50415-9', 'cardiovascular-prediction-evidence'): {
        'anchor': 'model-evaluation',
        'label': 'Author-maintained comparison guide: heart-failure model validation',
    },
    ('10.1177/00368504261499186', 'cardiovascular-prediction-evidence'): {
        'anchor': 'model-evaluation-source-easix-ckm',
        'label': 'Compare EASIX and mortality analyses across overlapping NHANES cycles',
    },
    ('10.1038/s41598-024-65236-5', 'circadian-evidence-levels'): {
        'anchor': 'scope',
        'label': 'Author-maintained comparison of circadian expression scores, cell perturbation and clinical timing',
    },
}


def guide_navigation(doi, markdown=False):
    """Preserve the DCM backlink; require guide-wide or paper-specific opt-in."""
    key = doi.lower()
    legacy = ''
    if not markdown:
        guide = research_guides.load()
        if key in {row['source_doi'].lower() for row in guide['studies']}:
            legacy = ui('<div role="group" class="evidence-guide-navigation" aria-labelledby="related-evidence-guide">'
                        '<h2 id="related-evidence-guide">Related evidence guide</h2><p><a href="'
                        + research_guides.URL + '">' + html.escape(guide['title']) + '</a></p>'
                        '<p>Compare the specimens, molecular layers and evaluation designs of these selected studies. '
                        'This guide is not a systematic review or a jointly validated diagnostic panel.</p></div>')
    links = []
    for guide in research_guides.load_comparisons():
        scoped = PAPER_GUIDE_LINKS.get((key, guide['slug']))
        if guide.get('paper_navigation') is not True and scoped is None:
            continue
        sources = {row['source_doi'].lower() for row in guide['studies']}
        sources.update(row['doi'].lower() for row in guide.get('research_use', {}).get('sources', []))
        navigation = guide.get('evidence_navigation')
        if scoped and navigation and scoped['anchor'] == navigation['id']:
            sources.update(row['source_doi'].lower() for row in navigation['sources'])
        if key not in sources:
            continue
        url = research_guides.comparison_url(guide)
        label = guide['title']
        if scoped:
            url += '#' + scoped['anchor']
            label = scoped['label']
        if markdown:
            title = html.escape(label).replace('\\', '\\\\').replace('[', '\\[').replace(']', '\\]')
            links.append('- [' + title + '](' + url + ')')
        else:
            links.append('<li><a href="' + html.escape(url, quote=True) + '">'
                         + html.escape(label) + '</a></li>')
    if not links:
        return legacy
    if markdown:
        return '## Related research resource\n\n' + '\n'.join(links)
    return legacy + ui('<div role="group" class="evidence-guide-navigation" aria-label="Related research resource">'
                       '<h2>Related research resource</h2><ul>' + ''.join(links) + '</ul></div>')


def configured_modes():
    config = json.loads((ROOT/'data/evidence_presentation.json').read_text(encoding='utf-8'))
    for doi, mode in config.items():
        if not doi.startswith('10.') or norm_doi(doi) != doi:
            raise ValueError('Invalid paper presentation DOI')
        if mode in {STANDALONE_V2, MIGRATED_LIMITED_V2}:
            continue
        if mode != 'scholarly-first-v1' or doi not in PILOT_DOIS:
            raise ValueError('Unsupported paper presentation scope/version')
    return config


def enabled(doi):
    return configured_modes().get(doi.lower()) == 'scholarly-first-v1'


def standalone_v2(doi):
    return configured_modes().get(doi.lower()) in {STANDALONE_V2, MIGRATED_LIMITED_V2}


def migrated_limited_v2(doi):
    return configured_modes().get(doi.lower()) == MIGRATED_LIMITED_V2


def myocardial_expression_sources(doi, content, citation, *, markdown=False):
    """Keep data reuse and the original assay panels separate from the official abstract."""
    if doi != '10.1111/jcmm.70475' or not content:
        return ''
    src = content['provenance']
    paper = 'https://pmc.ncbi.nlm.nih.gov/articles/PMC11897062/'
    geo = 'https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc='
    if (norm_doi(content['doi']) != doi or src.get('pmcid') != 'PMC11897062'
            or (citation or {}).get('pmcid') != src['pmcid'] or src.get('article_url') != paper
            or src.get('official_geo_gse57338_url') != geo + 'GSE57338'
            or src.get('reported_comparison_geo_gse57345_url') != geo + 'GSE57345'):
        raise ValueError('Check the myocardial expression paper and GEO sources')

    def link(label, url):
        if markdown:
            return f'[{label}]({url})'
        return f'<a href="{html.escape(url, quote=True)}">{html.escape(label)}</a>'

    heading = 'Interpreting the five-gene signature'
    scope = (
        'Tan et al. profiled human myocardium '
        + link('(Fig. 2D–E)', paper + '#jcmm70475-sec-0021')
        + ' and measured the five proteins in male mouse myocardium '
        + link('(Fig. 9A–B)', paper + '#jcmm70475-fig-0009')
        + '. These expression differences do not establish that disulfidptosis occurred.'
    )
    validation = (
        'For ischaemic cardiomyopathy versus controls, the authors reported an AUC of 0.967 '
        'with fivefold cross-validation in ' + link('GSE57345', geo + 'GSE57345') + ' '
        + link('(Fig. 5F)', paper + '#jcmm70475-fig-0005')
        + '. The discovery series ' + link('GSE57338', geo + 'GSE57338')
        + ' is part of GSE57345, so independence from the training samples remains unverified. '
        + link('Ding et al. (§6.1.1)', 'https://pmc.ncbi.nlm.nih.gov/articles/PMC13598392/#s6a1')
        + ' also used GSE57338 in a broader heart failure analysis.'
    )
    if markdown:
        return f'**{heading}**\n\n{scope}\n\n{validation}\n'
    return (f'<div class="paper-geo-v2__section" id="myocardial-expression-evidence">'
            f'<p><strong>{heading}</strong></p><p>{scope}</p><p>{validation}</p></div>\n')


def question_summary(content, *, anchor=False, legacy_limited=False):
    return ('<section class="paper-geo-v2__section" data-v2-section="research-question"><h2>Research Question</h2><p>'
            + html.escape(content['research_question']) + '</p></section>\n'
            + '<section class="paper-geo-v2__section" data-v2-section="author-summary"'
            + (' id="ev-summary"' if anchor else '') + '>'
            + ('<span id="limited-evidence"></span>' if legacy_limited else '')
            + ('<h2 id="limited-evidence-title">' if legacy_limited else '<h2>')
            + 'Author Evidence Summary</h2><p>'
            + html.escape(content['author_summary']) + '</p></section>\n')


def finding_sections(markup):
    """Change only finding wrapper tag tokens, after unchanged copy controls attach.

    Parse source offsets in the generated V2 fragment; never serialize or rewrite
    its content, attributes, scripts, Q&A articles, or the whole HTML document.
    """
    offsets=[0]
    for line in markup.splitlines(keepends=True): offsets.append(offsets[-1]+len(line))
    class Findings(HTMLParser):
        def __init__(self): super().__init__(convert_charrefs=False); self.stack=[]; self.edits=[]
        def position(self):
            line,col=self.getpos(); return offsets[line-1]+col
        def handle_starttag(self,tag,attrs):
            if tag=='article':
                finding='paper-geo-v2__finding' in dict(attrs).get('class','').split()
                self.stack.append(finding)
                if finding:self.edits.append((self.position()+1,7,'section'))
        def handle_endtag(self,tag):
            if tag=='article':
                if not self.stack:raise ValueError('Unbalanced generated article')
                if self.stack.pop():self.edits.append((self.position()+2,7,'section'))
    parser=Findings();parser.feed(markup)
    if parser.stack:raise ValueError('Unclosed generated article')
    for start,length,value in reversed(parser.edits):markup=markup[:start]+value+markup[start+length:]
    return markup
