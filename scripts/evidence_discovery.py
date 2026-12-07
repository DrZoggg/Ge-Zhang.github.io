"""Deterministic, visible-text-only discovery helpers; no network dependencies."""
import html
import json
import re
from html.parser import HTMLParser
from urllib.parse import urljoin

UI_START = '<!-- EVIDENCE_UI_START -->'
UI_END = '<!-- EVIDENCE_UI_END -->'


def publication_card_status(publication):
    publication_type = (publication.get("type") or "").casefold()
    if publication_type in {"preprint", "patent"}:
        return publication_type.capitalize()
    status = publication["paper_geo_status"]
    if status == "v2":
        return "Deep GEO · Complete" if publication["deep_geo"] else "Paper GEO V2"
    if status == "v1":
        return "Deep GEO · V1"
    if status == "pending":
        return "Deep GEO · Pending"
    return "Full evidence pending"


def ui(markup):
    return UI_START + markup + UI_END


def without_evidence_ui(page):
    """Exclude explicitly marked navigation/controls from content-date comparison.

    Does not exclude any scientific text. IndexNow still diffs actual HTML bytes.
    The legacy publications filter is replaced by progressive discovery UI.
    """
    page = re.sub(re.escape(UI_START) + r'.*?' + re.escape(UI_END), '', page, flags=re.S)
    page = re.sub(r' id="ev-(?:summary|findings|scope)"', '', page)
    page = re.sub(r'<script>\s*const box=document.getElementById\(\'pubSearch\'\);.*?</script>', '', page, flags=re.S)
    return page


class VisibleText(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []
        self.skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in ('script', 'style'):
            self.skip += 1

    def handle_endtag(self, tag):
        if tag in ('script', 'style'):
            self.skip -= 1

    def handle_data(self, data):
        if not self.skip:
            self.parts.append(data)


def visible_text(page, *, include_navigation=False):
    parser = VisibleText()
    parser.feed(page if include_navigation else without_evidence_ui(page))
    return '\n'.join(parser.parts)


def navigation_html(root, items):
    entries = json.loads((root / 'data/evidence_navigation.json').read_text(encoding='utf-8'))
    by_doi = {p.get('doi', '').lower(): p for p in items}
    rows = []
    for entry in entries:
        p = by_doi[entry['doi']]
        url = p['paper_url']
        page = (root / 'papers' / (p['slug'] + '.html')).read_text(encoding='utf-8')
        anchor = entry.get('anchor')
        if anchor and f'id="{anchor}"' in page:
            url += '#' + anchor
        rows.append('<li><a href="' + html.escape(url, quote=True) + '">' + html.escape(entry['question'])
                    + '</a><p>' + html.escape(p['title']) + '</p></li>')
    return ui('<section id="scientific-questions"><h2>Browse by scientific question</h2>'
              '<p>Selected questions addressed by publications in this research program; '
              'not a systematic or exhaustive review of the field.</p><ol>' + ''.join(rows) + '</ol></section>')


def search_corpus(root, items, contents):
    """Each document is a visible field/section, preserving negative-field context."""
    from evidence_reuse import EXPORT_NOTICE
    documents = []
    discovery_documents = []
    work_contexts = {}
    for p in items:
        url = p['paper_url']
        status_label = publication_card_status(p)
        page = (root / 'papers' / (p['slug'] + '.html')).read_text(encoding='utf-8')
        visible = visible_text(page, include_navigation=True)
        def add(category, texts, anchor='', limitation=False, destination=None):
            texts = [str(t) for t in texts if t]
            # Authors may not be visibly rendered on metadata-incomplete records.
            if not texts:
                return
            for text in texts:
                if ' '.join(text.split()) not in ' '.join(visible.split()):
                    raise ValueError(f'Search text not visibly present: {p["slug"]}/{category}: {text}')
            if anchor and f'id="{anchor}"' not in page:
                anchor = ''
            target = documents if destination is None else destination
            target.append({'id': len(target), 'result_kind': 'paper', 'doi': p.get('doi', ''), 'title': p['title'],
                              'category': category, 'text': '\n'.join(texts),
                              'url': url + ('#' + anchor if anchor else ''), 'limitation': limitation,
                              'paper_status_label': status_label})
        add('Title', [p['title']])
        add('Journal', [p.get('journal')])
        add('DOI', [p['doi']] if p.get('doi') and p['doi'] in visible else [])
        add('Authors', [a for a in p.get('authors', []) if a in visible])
        c = contents.get(p.get('doi', '').lower())
        if not c or c.get('version') != 2:
            continue
        # Display context is separate from indexed passages: it must not alter
        # recall, passage selection, scores or the order of existing records.
        contribution = c['what_this_adds']
        if isinstance(contribution, str):
            contribution = [contribution]
        context = {
            'research_question': c['research_question'],
            'study_design': c['study_profile']['study_design'],
            'contribution': contribution,
            'paper_url': url,
            'evidence_url': url + '#ev-summary',
            'findings': [{'claim': finding['claim'], 'url': url + '#' + finding['id'].lower()}
                         for finding in c['key_findings']],
        }
        for text in [context['research_question'], context['study_design'], *contribution]:
            if ' '.join(text.split()) not in ' '.join(visible.split()):
                raise ValueError(f'Search context not visibly present: {p["slug"]}: {text}')
        work_contexts[p['doi'].lower()] = context
        if c.get('discovery_layer'):
            from paper_discovery import search_text
            # One coherent, qualified document; no independent evidence ranking.
            add('Research & review context', search_text(c['discovery_layer']).split('\n'),
                'paper-discovery', destination=discovery_documents)
        add('Research question', [c['research_question']])
        add('Evidence summary', [c['summary'], c['author_summary']], 'ev-summary')
        add('Concepts', [s for values in c.get('concepts', {}).values() for s in values])
        argument = c['study_profile'].get('narrative_genre') in ('perspective', 'correspondence')
        for f in c['key_findings']:
            add('Key argument' if argument else 'Key finding',
                [f['claim'], f['context'], *[x[k] for x in f['evidence'] for k in ('label','value')], f['source_locator']], f['id'].lower())
        for position, q in enumerate(c['qa'], 1):
            add('Q&A', [q['question'], q['answer']], f'qa-{position}')
        for row in c.get('citation_layer', {}).get('citation_use_cases', []):
            add('Citation use case', [row['query'], row['supported_scope']], row['id'].lower())
        add('Evidence scope — supports', c['evidence_scope']['supports'], 'ev-scope')
        add('Limitations — does not establish', c['evidence_scope']['does_not_establish'], 'ev-scope', True)
        add('Limitations', c['limitations'], 'ev-scope', True)
    from research_guides import search_documents
    documents.extend(search_documents(root, len(documents)))
    # Append navigation after existing evidence/guide records: preserve their IDs.
    for document in discovery_documents:
        document['id'] = len(documents)
        documents.append(document)
    from research_guides import comparison_search_documents
    documents.extend(comparison_search_documents(root, len(documents)))
    # Existing CSV exports are first-class resources with their own stable URL.
    # Keep their source DOI separate from the identity of the author-maintained
    # summary. Reuse the same reviewed content that generates each CSV.
    for p in items:
        c = contents.get(p.get('doi', '').lower())
        if not c or c.get('version') != 2:
            continue
        relative = 'assets/evidence/' + p['slug'] + '.csv'
        if not (root / relative).is_file():
            raise ValueError('Evidence resource is missing: ' + relative)
        fields = [('Title', p['title'] + ' — Study-level evidence table (CSV)'),
                  ('Study design', c['study_profile']['study_design'])]
        fields.append(('Resource purpose', EXPORT_NOTICE))
        fields += [('Key finding', f['claim'] + '\n' + f['context'] + '\n' + f['source_locator'])
                   for f in c['key_findings']]
        for category, value in fields:
            documents.append({'id':len(documents), 'result_kind':'resource', 'doi':'',
                              'title':p['title'] + ' — Study-level evidence table (CSV)',
                              'category':category, 'text':value,
                              'url':urljoin(p['paper_url'], '/' + relative),
                              'resource_type':'Study-level evidence table (CSV)',
                              'parent_url':p['paper_url'], 'source_doi':c['doi'],
                              'limitation':False})
    # New contextual routes append after every previously published record.
    from research_guides import cited_source_search_documents
    from scientific_intents import topic_search_documents
    documents.extend(cited_source_search_documents(root, len(documents)))
    documents.extend(topic_search_documents(root, len(documents)))
    return {'version': 1, 'description': 'Visible public text for local text-relevance search; no generated answers or evidence-strength ranking.', 'documents': documents, 'work_contexts': work_contexts}
