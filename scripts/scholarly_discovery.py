"""Static discovery interfaces derived only from approved publication sources."""
import html
import hashlib
import copy
import json
import re
from datetime import date
from urllib.parse import urlparse
from sync_common import ROOT

QUESTION_PATH = 'research/questions.html'
QUESTION_JSON_PATH = 'research/questions.json'
# Keep existing reviewed navigation when a new incoming edge would otherwise suppress it.
RETAINED_BACKLINKS = frozenset({
    ('10.3389/fonc.2021.659217', '10.1200/po.24.00089'),
    ('10.1016/j.ejso.2024.108527', '10.1038/s41598-025-98859-3'),
    ('10.1016/j.isci.2025.114320', '10.1093/hmg/ddae189'),
    ('10.1111/jcmm.70475', '10.1016/j.intimp.2024.112574'),
    ('10.1111/jcmm.70475', '10.2147/jir.s495784'),
    ('10.1186/s12931-024-02978-w', '10.1111/jcmm.70475'),
    ('10.2147/cia.s493841', '10.1177/00368504261499186'),
})
MIME_SUFFIXES = {
    'application/vnd.citationstyles.csl+json': '.csl.json',
    'application/x-bibtex': '.bib',
    'application/x-research-info-systems': '.ris',
}


def load_identifiers(items, metadata, root=ROOT):
    payload = json.loads((root / 'data/scholarly_identifiers.json').read_text(encoding='utf-8'))
    if payload.get('version') != 1 or set(payload) != {'version', 'papers'}:
        raise ValueError('Unsupported scholarly identifier contract')
    allowed = {p['doi'] for p in items if p.get('doi')}
    patterns = {'pmid': r'[1-9]\d*', 'pmcid': r'PMC[1-9]\d*',
                'openalex_id': r'https://openalex.org/W[1-9]\d*',
                'semantic_scholar_id': r'[0-9a-f]{40}'}
    for doi, row in payload['papers'].items():
        if doi not in allowed or set(row) - (set(patterns) | {
            'publisher_url', 'verified_sources', 'verified_at', 'trial_registry_context',
        }):
            raise ValueError('Unrecognized or non-public scholarly identity')
        for key, pattern in patterns.items():
            if key in row and not re.fullmatch(pattern, row[key]):
                raise ValueError('Invalid scholarly identifier: ' + key)
            if key in ('pmid','pmcid') and row.get(key) and metadata.get(doi,{}).get(key) not in (None,row[key]):
                raise ValueError('Scholarly identity conflicts with verified citation metadata')
        if not row.get('verified_sources') or date.fromisoformat(row['verified_at']).isoformat() != row['verified_at']:
            raise ValueError('Missing identifier provenance')
        for url in row['verified_sources'] + ([row['publisher_url']] if row.get('publisher_url') else []):
            if urlparse(url).scheme != 'https' or not urlparse(url).netloc:
                raise ValueError('Unsafe scholarly source URL')
        if 'trial_registry_context' in row:
            context = row['trial_registry_context']
            required = {'registry_id', 'registry_last_posted', 'registered_primary_endpoint',
                        'published_primary_endpoint', 'published_methods_url'}
            if (not isinstance(context, dict) or set(context) != required
                    or any(not isinstance(value, str) or not value or value != value.strip()
                           or '\n' in value or '\r' in value for value in context.values())
                    or not re.fullmatch(r'NCT[0-9]{8}', context['registry_id'])):
                raise ValueError('Invalid trial registry context for ' + doi)
            if date.fromisoformat(context['registry_last_posted']).isoformat() != context['registry_last_posted']:
                raise ValueError('Invalid trial registry posting date for ' + doi)
            methods = urlparse(context['published_methods_url'])
            publisher = urlparse(row.get('publisher_url', ''))
            if (methods.scheme != 'https' or not methods.hostname
                    or methods.netloc.casefold() != publisher.netloc.casefold()
                    or methods.username is not None or methods.query or not methods.fragment
                    or not re.search(r'/' + re.escape(doi) + r'(?:/|$)', methods.path, re.I)):
                raise ValueError('Trial context must link to the formal publication Methods for ' + doi)
    return payload['papers']


def reviewed_backlinks(items, contents):
    """Expose existing directed relationships for V2 works with no incoming edge.

    This is navigation to the author's reviewed relation, not a reversed
    scientific claim or evidence of a formal article-to-article citation.
    """
    public = {p['doi']: p for p in items if p.get('doi')}
    v2 = {doi: c for doi, c in contents.items() if c and c.get('version') == 2}
    incoming = {r['doi'] for c in v2.values() for r in c.get('related_papers', [])}
    result = {}
    for item in items:
        doi = item.get('doi')
        if doi not in v2:
            continue
        for relation in v2[doi].get('related_papers', []):
            target = relation['doi']
            if target not in public or target == doi:
                continue
            if doi in incoming and (doi, target) not in RETAINED_BACKLINKS:
                continue
            result.setdefault(target, []).append({
                'source_doi': doi, 'title': item['title'],
                'url': item['paper_url'], 'relationship': relation['relationship'],
            })
    return result


def backlink_html(rows):
    if not rows:
        return ''
    escape = html.escape
    links = ''.join(
        '<li><a href="' + escape(r['url'], quote=True) + '">' + escape(r['title'])
        + '</a><p><strong>Relationship stated on that evidence page:</strong> '
        + escape(r['relationship']) + '</p></li>' for r in rows)
    return ('<div role="group" id="reviewed-backlinks" aria-label="Existing research relationships">'
            '<p><strong>Explore an existing research relationship</strong></p>'
            '<p>The following author-maintained evidence pages already list this work in their Related Research section. '
            'This navigation does not establish a formal citation or shared validation.</p><ul>'
            + links + '</ul></div>')


def validate_backlink_html(page, rows, *, historical=False):
    expected = backlink_html(rows)
    tag = 'aside' if historical else 'div'
    if historical:
        expected = expected.replace('<div role="group"', '<aside', 1).replace('</div>', '</aside>', 1)
    actual = re.findall(rf'<{tag}\b[^>]*\bid="reviewed-backlinks"[^>]*>.*?</{tag}>', page, re.S)
    if actual != ([expected] if expected else []) or page.count('id="reviewed-backlinks"') != len(actual):
        raise ValueError('Reviewed relationship navigation differs from approved sources')
    return expected


def identity_links(row):
    links = []
    if row.get('publisher_url'): links.append(('Publisher record', row['publisher_url']))
    if row.get('pmid'): links.append(('PubMed ' + row['pmid'], 'https://pubmed.ncbi.nlm.nih.gov/' + row['pmid'] + '/'))
    if row.get('pmcid'): links.append(('PMC ' + row['pmcid'], 'https://pmc.ncbi.nlm.nih.gov/articles/' + row['pmcid'] + '/'))
    return links


def markdown_record_links(doi, citation, identifiers, lines):
    """Carry missing, verified scholarly record links into the paper's Links section."""
    if not doi or not citation or citation.get('doi') != doi or not identifiers:
        return []
    records = {}
    for key in ('pmid', 'pmcid'):
        value = identifiers.get(key)
        if value and citation.get(key) in (None, value):
            records[key] = value
    verified = citation.get('verified_sources', [])
    body = '\n'.join(lines)
    links = []
    for label, url in identity_links(records):
        if url in verified and url not in body:
            if label.startswith('PMC '):
                label = 'PubMed Central · ' + records['pmcid']
            links.append(f'- [{label}]({url})')
    return links


def identifier_html(row):
    if not row: return ''
    links = identity_links(row)
    if row.get('openalex_id'): links.append(('OpenAlex record', row['openalex_id']))
    if row.get('semantic_scholar_id'): links.append(('Semantic Scholar record', 'https://www.semanticscholar.org/paper/' + row['semantic_scholar_id']))
    return ('<section id="scholarly-records"><h2>Verify publication identity</h2>'
            '<p>These records identify the same original work; database inclusion is not evidence of scientific validity or clinical benefit.</p>'
            '<div class="links">' + ' '.join('<a href="' + html.escape(url,quote=True) + '">' + html.escape(label) + '</a>' for label,url in links) + '</div></section>')


def trial_registry_rows(context):
    return [
        ('ClinicalTrials.gov ' + context['registry_id'], context['registry_url'],
         f"The record last posted on {context['registry_last_posted']} lists "
         f"{context['registered_primary_endpoint']} as the primary outcome."),
        ('Published Methods', context['published_methods_url'],
         f"The article names {context['published_primary_endpoint']} as the primary endpoint."),
    ]


def trial_registry_html(context):
    if not context:
        return ''
    rows = ''.join(f'<li><a href="{html.escape(url, quote=True)}">{html.escape(label)}</a>. '
                   f'{html.escape(text)}</li>' for label, url, text in trial_registry_rows(context))
    data_url = html.escape(context['registry_data_url'], quote=True)
    return ('<div role="group" id="trial-registration-context" aria-labelledby="trial-registration-context-title">'
            '<h3 id="trial-registration-context-title">Trial registration and published endpoints</h3><ul>'
            + rows + f'</ul><p><a href="{data_url}">ClinicalTrials.gov record data (JSON)</a></p></div>')


def trial_registry_markdown(context):
    if not context:
        return ''
    rows = [f'- [{label}]({url}). {text}' for label, url, text in trial_registry_rows(context)]
    return '\n'.join(['### Trial registration and published endpoints', '', *rows, '',
                      f"[ClinicalTrials.gov record data (JSON)]({context['registry_data_url']})"])


def citation_head(record):
    if not record:
        return ''
    links = [f'<link rel="cite-as" href="{html.escape(record["doi_url"], quote=True)}">']
    for mime, suffix in MIME_SUFFIXES.items():
        links.append(f'<link rel="alternate" type="{mime}" href="../citations/{record["id"]}{suffix}">')
    if text := record.get('fulltext_text'):
        links.append(f'<link rel="alternate" type="text/plain" href="{html.escape(text["url"], quote=True)}">')
    return '\n'.join(links)


def index_fields(item, record, content, abstract, site_url, identifiers=None):
    """Absent identifiers/exports are null; observed counts are integers, not guesses."""
    v2 = content if content and content.get('version') == 2 else None
    base = f'{site_url}/citations/{item["slug"]}'
    identifiers = identifiers or {}
    registry_fields = {}
    fulltext_pdf = (record or {}).get('fulltext_pdf')
    fulltext_html = (record or {}).get('fulltext_html')
    fulltext_text = (record or {}).get('fulltext_text')
    publisher_pdf_url = (record or {}).get('publisher_pdf_url')
    if context := identifiers.get('trial_registry_context'):
        reported = (v2 or {}).get('provenance', {}).get('trial_registration', '')
        registry_id = context['registry_id']
        if not re.search(rf'\b{registry_id}\b', reported):
            raise ValueError('Trial registry context is not bound to the reviewed publication ' + item['slug'])
        registry_fields['trial_registry_context'] = {
            **context, 'registry_url': 'https://clinicaltrials.gov/study/' + registry_id,
            'registry_data_url': 'https://clinicaltrials.gov/api/v2/studies/' + registry_id,
        }
    return {
        'doi_url': record['doi_url'] if record else (f'https://doi.org/{item["doi"]}' if item.get('doi') else None),
        'publisher_url': identifiers.get('publisher_url'),
        'citation_bibtex_url': base + '.bib' if record else None,
        'citation_ris_url': base + '.ris' if record else None,
        'citation_csl_json_url': base + '.csl.json' if record else None,
        'pmid': identifiers.get('pmid') or (record or {}).get('pmid'),
        'pmcid': identifiers.get('pmcid') or (record or {}).get('pmcid'),
        'openalex_id': identifiers.get('openalex_id'),
        'semantic_scholar_id': identifiers.get('semantic_scholar_id'),
        'official_abstract_available': bool(abstract),
        **{key: record[key] for key in ('publication_date', 'online_publication_date')
           if record and record.get(key)},
        'evidence_csv_url': f'{site_url}/assets/evidence/{item["slug"]}.csv' if v2 else None,
        'question_count': len(v2['qa']) if v2 else 0,
        'concept_count': sum(len(values) for values in v2['concepts'].values()) if v2 else 0,
        **({'discovery_layer': content['discovery_layer']} if v2 and content.get('discovery_layer') else {}),
        **({'fulltext_pdf': fulltext_pdf}
           if fulltext_pdf and fulltext_pdf['version'] in {
               'publisher_accepted_manuscript', 'version_of_record', 'article_in_press',
           } else {}),
        **({'fulltext_html': fulltext_html} if fulltext_html else {}),
        **({'fulltext_text': fulltext_text} if fulltext_text else {}),
        **({'publisher_pdf_url': publisher_pdf_url} if publisher_pdf_url else {}),
        **registry_fields,
    }


def question_records(items, contents, fields, root=ROOT):
    """One context-bound, exact reviewed question per V2; never synthesize answers."""
    settings = json.loads((root / 'data/question_index.json').read_text(encoding='utf-8'))
    selection = settings['papers']
    previews = settings.get('answer_previews', [])
    if (not isinstance(previews, list) or len(previews) > 6
            or len(previews) != len(set(previews)) or set(previews) - set(selection)):
        raise ValueError('Reviewed answer preview pilot must select at most six distinct question routes')
    navigation = json.loads((root / 'data/evidence_navigation.json').read_text(encoding='utf-8'))
    mapping = {r['doi']: (i, r) for i, r in enumerate(navigation)}
    eligible = {p['doi'] for p in items if contents.get(p.get('doi', '').lower(), {}).get('version') == 2}
    if set(selection) != eligible:
        raise ValueError('Question selection must cover exactly current reviewed V2 works')
    rows = []
    for item in items:
        content = contents.get(item.get('doi', '').lower())
        if not content or content.get('version') != 2:
            continue
        choice = selection[item['doi']]
        if choice == {'navigation': True}:
            i, original = mapping[item['doi']]
            question, anchor = original['question'], original['anchor']
            source = f'data/evidence_navigation.json#/{i}/question'
        elif set(choice) == {'qa_index'} and type(choice['qa_index']) is int and 1 <= choice['qa_index'] <= len(content['qa']):
            i = choice['qa_index']
            question, anchor = content['qa'][i-1]['question'], f'qa-{i}'
            source = f'data/deep_geo/{item["slug"]}.json#/qa/{i-1}/question'
        else:
            raise ValueError('Invalid reviewed question selector: ' + item['doi'])
        source_path = f'data/deep_geo/{item["slug"]}.json'
        refs = content['qa'][choice['qa_index'] - 1].get('evidence_refs', []) if 'qa_index' in choice else []
        finding_index = 0
        if refs:
            matching = [n for n, finding in enumerate(content['key_findings']) if finding['id'] == refs[0]]
            if len(matching) != 1:
                raise ValueError('Question card lacks its encoded finding reference: ' + item['doi'])
            finding_index = matching[0]
        finding = content['key_findings'][finding_index]
        row = {
                'id': item['slug'], 'question': question,
                'title': item['title'], 'doi': item['doi'], 'paper_url': item['paper_url'],
                'answer_url': item['paper_url'] + '#' + anchor,
                'key_finding': {
                    **copy.deepcopy(finding),
                    'source': source_path + f'#/key_findings/{finding_index}',
                    'evidence_url': item['paper_url'] + '#' + finding['id'].lower(),
                },
                'key_finding_basis': 'question_evidence_ref' if refs else 'work',
                'source': source,
                'profile_type': content['study_profile']['profile_type'],
                'narrative_genre': content['study_profile'].get('narrative_genre'),
                **({'publication_type': item['type']} if item.get('type') == 'Letter' else {}),
                'evidence_scope': content['evidence_scope']['does_not_establish'][0],
                'evidence_scope_kind': 'does_not_establish',
                'concepts': [v for values in content['concepts'].values() for v in values],
                'citation_bibtex_url': fields[item['slug']]['citation_bibtex_url'],
                'citation_ris_url': fields[item['slug']]['citation_ris_url'],
                'citation_csl_json_url': fields[item['slug']]['citation_csl_json_url'],
                **({'field_entry': content['discovery_layer']['field_entry'],
                    'review_topics': content['discovery_layer']['review_topics'],
                    'discovery_url': item['paper_url'] + '#paper-discovery'}
                   if content.get('discovery_layer') else {}),
        }
        if item['doi'] in previews:
            # Navigation questions are not interchangeable with a Gold Q&A.
            # Only an exact, already-selected Q&A is eligible for this pilot.
            if 'qa_index' not in choice:
                raise ValueError('Answer preview requires an exact reviewed Q&A selector: ' + item['doi'])
            qa = content['qa'][choice['qa_index'] - 1]
            findings = {f['id']: (n, f) for n, f in enumerate(content['key_findings'])}
            refs = list(qa.get('evidence_refs', []))
            if not refs or any(ref not in findings for ref in refs):
                raise ValueError('Answer preview lacks resolved reviewed evidence: ' + item['doi'])
            row['answer_preview'] = {
                'answer': qa['answer'],
                'source': source_path + f'#/qa/{choice["qa_index"] - 1}/answer',
                'source_content_sha256': hashlib.sha256(
                    (root / source_path).read_text(encoding='utf-8').encode('utf-8')).hexdigest(),
                'answer_sha256': hashlib.sha256(qa['answer'].encode('utf-8')).hexdigest(),
                'evidence_refs': refs,
                'evidence_sources': [{
                    'id': ref,
                    'source': source_path + f'#/key_findings/{findings[ref][0]}',
                    'source_locator': findings[ref][1]['source_locator'],
                    'evidence_url': item['paper_url'] + '#' + ref.lower(),
                } for ref in refs],
                'does_not_establish': list(content['evidence_scope']['does_not_establish']),
                'scope_source': source_path + '#/evidence_scope/does_not_establish',
            }
        # Keep answer/finding text ahead of qualification fields in JSON readers.
        first = ('id', 'title', 'doi', 'paper_url', 'question', 'answer_url', 'answer_preview', 'key_finding', 'key_finding_basis')
        last = ('evidence_scope_kind', 'evidence_scope')
        rows.append({**{k: row[k] for k in first if k in row},
                     **{k: v for k, v in row.items() if k not in first + last},
                     **{k: row[k] for k in last}})
    return rows


def render_research_topic(topic_id, config, discovery):
    from scientific_intents import TOPIC_METADATA, render_intent_layer, topic_path
    from site_analytics import with_research_measurement
    from theme_shell import with_theme_shell

    title, description = TOPIC_METADATA[topic_id]
    url = config['site_url'] + '/' + topic_path(topic_id)
    hub = config['site_url'] + '/' + QUESTION_PATH
    schema = json.dumps({
        '@context': 'https://schema.org', '@type': 'CollectionPage',
        'name': title, 'description': description, 'url': url,
        'isPartOf': {'@type': 'CollectionPage', '@id': hub},
    }, ensure_ascii=False).replace('</', '<\\/')
    article = render_intent_layer(discovery, topic_id=topic_id)
    root_url = html.escape(config['site_url'], quote=True)
    page = f'''<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{html.escape(title)}</title>
<meta name="description" content="{html.escape(description, quote=True)}">
<link rel="canonical" href="{html.escape(url, quote=True)}">
<link rel="icon" type="image/svg+xml" href="/assets/favicon.svg">
<link rel="stylesheet" href="/assets/style.css"><link rel="stylesheet" href="/assets/question-discovery.css">
<script type="application/ld+json">{schema}</script></head><body class="scientific-discovery">
<header><nav><a class="brand" href="/">{html.escape(config['researcher_name'])}</a><div class="navlinks">
<a href="/research/questions.html">Scientific questions</a><a href="/publications.html">All publications</a></div></nav></header>
<main class="wrap">{article}
<p><a href="{root_url}/research/questions.html#intent-{topic_id}">This topic in the complete question index</a></p>
</main></body></html>
'''
    return with_research_measurement(with_theme_shell(page))


def _record_answers(work, answer_ids, answers):
    """Keep the comparison and its scope together without duplicating the evidence data."""
    from research_guides import supporting_locator

    if not answer_ids:
        return ''
    if work['paper_geo_status'] != 'v2' or len(answer_ids) != len(set(answer_ids)):
        raise ValueError('Record previews require distinct reviewed answers')
    findings = {f['id']: f for f in work['key_findings']}
    sources = [(work['pmcid'], url) for label, url in identity_links(work) if label.startswith('PMC ')]
    archived = work.get('fulltext_text')
    if archived and archived['version'] == 'publisher_html_text_extract':
        if archived['doi'] != work['doi'] or archived['source_url'] != work['publisher_url']:
            raise ValueError('Inconsistent archived publication for ' + work['id'])
        sources.append(('Archived publisher text', archived['url']))
    parts = ['<p>' + html.escape(work['study_profile']['study_design'])]
    for label, url in sources:
        parts.append(' · <a href="' + html.escape(url, quote=True) + '">' + html.escape(label) + '</a>')
    parts.append('</p>')
    for answer_id in answer_ids:
        answer = answers.get(answer_id)
        if not answer or answer['work_id'] != work['id']:
            raise ValueError('Record answer does not belong to ' + work['id'])
        parts.append('<p><a href="' + html.escape(answer['answer_url'], quote=True) + '">'
                     + html.escape(answer['question']) + '</a> ' + html.escape(answer['answer']))
        if answer.get('source_locator'):
            parts.append(' · ' + supporting_locator(answer['source_locator'], work['doi']))
        for fid in answer['evidence_refs']:
            finding = findings[fid]
            parts.append(' · <a href="' + html.escape(finding['evidence_url'], quote=True)
                         + '">' + html.escape(finding['source_locator']) + '</a>')
        parts.append('</p>')
    return ''.join(parts)


def question_directories(config, discovery):
    from research_guides import directory_links
    from scientific_intents import TOPIC_METADATA, topic_path

    escape = html.escape
    guide_entries = directory_links() + [
        (config['site_url'] + '/' + topic_path(topic_id), metadata[0])
        for topic_id, metadata in TOPIC_METADATA.items()
    ]
    guides = ''.join(
        '<li><a href="' + escape(url, quote=True) + '">' + escape(title) + '</a></li>'
        for url, title in guide_entries
    )
    sections = ('<section id="focused-evidence-guides" aria-labelledby="focused-evidence-guides-title">'
                '<h2 id="focused-evidence-guides-title">Focused evidence guides and topics</h2><ul>'
                + guides + '</ul></section>')
    if not discovery['works']:
        return sections
    # Reuse reviewed answers and locators for directory questions that need a source preview.
    preview_ids = set(config.get('question_index_source_previews', []))
    answers = {answer['id']: answer for answer in discovery['all_questions']}
    works = {work['id']: work for work in discovery['works']}
    focused = []
    for intent in discovery.get('intents', []):
        for query in intent['focused_queries']:
            refs = query['work_refs']
            label = escape(query['question'])
            if len(refs) == 1:
                ref = refs[0]
                if 'index_label' in ref:
                    label += ' · ' + escape(ref['index_label']) + ' · ' + escape(ref['doi'])
                label = '<a href="' + escape(ref['paper_url'], quote=True) + '">' + label + '</a>'
            label += ' <span lang="zh">' + escape(query['question_zh']) + '</span>'
            if len(refs) > 1:
                label += ' · ' + ' · '.join(
                    '<a href="' + escape(ref['paper_url'], quote=True) + '">'
                    + (escape(ref['index_label']) + ' · ' if 'index_label' in ref else '')
                    + escape(ref['doi'] or 'Paper evidence') + '</a>' for ref in refs
                )
            if query['id'] in preview_ids:
                if len(refs) != 1 or not refs[0]['preview_question_id']:
                    raise ValueError('An index source preview requires one reviewed paper answer')
                ref = refs[0]
                answer = answers[ref['preview_question_id']]
                findings = {f['id']: f for f in works[ref['work_id']]['key_findings']}
                label += '<p>' + escape(answer['answer']) + '</p>'
                for fid in answer['evidence_refs']:
                    finding = findings[fid]
                    label += ('<a href="' + escape(finding['evidence_url'], quote=True) + '">'
                              + escape(finding['source_locator']) + '</a> ')
                label += '<a href="' + escape(ref['doi_url'], quote=True) + '">DOI ' + escape(ref['doi']) + '</a>'
            if query.get('context_answer'):
                label += (' · <a href="' + escape(query['context_answer']['guide_url'], quote=True)
                          + '">Evidence guide</a>')
            for source in query.get('related_sources', []):
                label += (' · <a href="' + escape(source['url'], quote=True) + '">'
                          + escape(source.get('index_label', source['title'])) + '</a>')
            focused.append('<li data-early-focused-query="' + escape(query['id'], quote=True)
                           + '">' + label + '</li>')
    for query in discovery.get('additional_front_qa_refs', []):
        context = query['context']
        label = escape(context['title']) + ' · ' + escape(context['type'])
        if context.get('pmid'):
            label += ' · PMID ' + escape(context['pmid'])
        label += ' · <a href="' + escape(query['work_refs'][0]['answer_url'], quote=True) + '">'
        label += escape(query['question']) + '</a> <span lang="zh">' + escape(query['question_zh']) + '</span>'
        focused.append('<li data-early-focused-query="' + escape(query['id'], quote=True)
                       + '">' + label + '</li>')
    if focused:
        sections += ('<section id="reviewed-focused-questions" aria-labelledby="reviewed-focused-questions-title">'
                     '<h2 id="reviewed-focused-questions-title">Focused question-to-paper index</h2>'
                     '<p>See available evidence, source locators and study scope.</p><ol>'
                     + ''.join(focused) + '</ol></section>')
    record_answers = config.get('question_record_answers', {})
    if set(record_answers) - works.keys():
        raise ValueError('Unknown work in question_record_answers')
    records = []
    for work in discovery['works']:
        kind = work['type']
        if kind in {'Preprint', 'Patent'}:
            availability = kind + ' record'
        elif work['paper_geo_status'] == 'v2':
            availability = kind + ' · Q&A'
        else:
            availability = kind + ' · Full evidence pending'
        doi_link = ''
        if work.get('doi'):
            if work.get('doi_url') != 'https://doi.org/' + work['doi']:
                raise ValueError('Inconsistent DOI for ' + work['id'])
            doi_link = (' · <a href="' + escape(work['doi_url'], quote=True) + '">DOI '
                        + escape(work['doi']) + '</a>')
        preview = _record_answers(work, record_answers.get(work['id']), answers)
        records.append('<li><a href="' + escape(work['paper_url'], quote=True) + '">'
                       + escape(work['title']) + '</a> <span>(' + escape(availability) + ')</span>'
                       + doi_link + preview + '</li>')
    return (sections + '<section id="all-paper-records" aria-labelledby="all-paper-records-title">'
            + '<h2 id="all-paper-records-title">All ' + str(len(records)) + ' paper and work records</h2>'
            + '<p>Q&amp;A marks papers with reviewed answers and full evidence pages.</p>'
            + '<ol>' + ''.join(records) + '</ol></section>')


def render_questions(rows, config, discovery=None):
    escape = html.escape
    discovery = discovery or {'works': [], 'all_questions': []}
    from scientific_intents import render_intent_layer, render_intent_navigation
    intent_layer = render_intent_layer(discovery, include_navigation=False)
    intent_navigation = render_intent_navigation(discovery)
    directories = question_directories(config, discovery)
    works = {work['id']: work for work in discovery['works']}
    by_work = {}
    for question in discovery['all_questions']:
        by_work.setdefault(question['work_id'], []).append(question)
    cards = []
    for row in rows:
        citation = (f'<a href="{escape(row["paper_url"], quote=True)}#cite-this-paper">Cite</a>'
                    if row['citation_csl_json_url'] else '')
        context = ''
        if row.get('field_entry'):
            from evidence_discovery import ui
            context = ui('<p class="meta">Research fields: ' + escape('; '.join(row['field_entry']))
                         + '</p><p><strong>Review topics:</strong> ' + escape('; '.join(row['review_topics']))
                         + '</p><p><a href="' + escape(row['discovery_url'], quote=True)
                         + '">Research &amp; review context</a></p>')
        preview = row.get('answer_preview')
        answer = ''
        work = works.get(row['id'], {})
        finding = row['key_finding']
        finding_label = ('Supporting key finding' if row['key_finding_basis'] == 'question_evidence_ref'
                         else 'Key finding from this work')
        finding_html = ('<div class="work-key-finding" data-work-key-finding="'
                        + escape(row['id'], quote=True) + '" data-key-finding-id="'
                        + escape(finding['id'], quote=True) + '">'
                        + '<h3>' + finding_label + '</h3><p data-finding-claim>'
                        + escape(finding['claim']) + '</p><p>' + escape(finding['context']) + '</p><ul>'
                        + ''.join('<li><strong>' + escape(item['label']) + ':</strong> '
                                  + escape(item['value']) + '</li>' for item in finding['evidence'])
                        + '</ul><p><strong>Original-source locator:</strong> <a href="'
                        + escape(finding['evidence_url'], quote=True) + '">'
                        + escape(finding['id']) + '</a> · ' + escape(finding['source_locator'])
                        + '</p></div>')
        full_scope = work.get('evidence_scope') or {'supports': [], 'does_not_establish': [row['evidence_scope']]}
        scope = ('<details class="discovery-scope"><summary>Evidence scope and limitations</summary>'
                 + ('<h3>Supports</h3><ul>' + ''.join('<li>' + escape(item) + '</li>'
                    for item in full_scope['supports']) + '</ul>' if full_scope['supports'] else '')
                 + '<p><strong>Does not establish:</strong></p><ul>'
                 + ''.join('<li>' + escape(item) + '</li>' for item in full_scope['does_not_establish'])
                 + '</ul><h3>Limitations</h3><ul>'
                 + ''.join('<li>' + escape(item) + '</li>' for item in work.get('limitations', []))
                 + '</ul><p><a href="' + escape(row['paper_url'], quote=True)
                 + '#ev-scope">Full paper evidence scope</a></p></details>')
        if preview:
            evidence = ''.join(
                '<li><a href="' + escape(ref['evidence_url'], quote=True) + '">'
                + escape(ref['id']) + '</a>: ' + escape(ref['source_locator']) + '</li>'
                for ref in preview['evidence_sources'])
            answer = ('<div class="reviewed-answer-preview"><p><strong>Reviewed answer:</strong> '
                      + '<span data-reviewed-answer="' + escape(row['id'], quote=True) + '">'
                      + escape(preview['answer']) + '</span></p><p><a href="'
                      + escape(row['answer_url'], quote=True) + '">Read the paper evidence</a></p>'
                      + '<p><strong>Evidence and original-source locators:</strong></p><ul>'
                      + evidence + '</ul><details><summary>Reviewed answer provenance</summary>'
                      + '<p>Gold source: <code>' + escape(preview['source']) + '</code></p>'
                      + '<p>Gold content SHA-256: <code>' + escape(preview['source_content_sha256'])
                      + '</code></p><p>Answer SHA-256: <code>' + escape(preview['answer_sha256'])
                      + '</code></p></details></div>')
        complete = ''
        questions = by_work.get(row['id'], [])
        if questions:
            links = ''.join(
                '<li id="question-' + escape(q['id'], quote=True) + '"><a data-question-route href="'
                + escape(q['answer_url'], quote=True) + '">' + escape(q['question']) + '</a>'
                + ('<small>Question-level finding references are not encoded; consult the paper context and provenance.</small>'
                   if q['evidence_refs_status'] == 'not_encoded' else '') + '</li>'
                for q in questions)
            concepts = [str(v) for values in works[row['id']].get('concepts', {}).values() for v in values]
            complete = ('<details class="discovery-questions"><summary>' + str(len(questions))
                        + ' reviewed questions — direct answers and evidence</summary>'
                        + '<p>Open the reviewed answer and supporting evidence on the paper page.</p><ol>'
                        + links + '</ol></details>')
            if concepts:
                complete += ('<details class="discovery-concepts"><summary>Paper-level research concepts</summary>'
                             + '<ul>'
                             + ''.join('<li>' + escape(c) + '</li>' for c in concepts) + '</ul></details>')
        cards.append(
            f'<article class="card" id="{escape(row["id"], quote=True)}">'
            f'<h2><a href="{escape(row["answer_url"], quote=True)}">{escape(row["question"])}</a></h2>'
            f'<p>Paper context: {escape(row["title"])}</p><p class="meta">{escape(row.get("publication_type") or row["profile_type"].replace("_", " "))}</p>'
            + finding_html + answer +
            f'<p class="links"><a href="{escape(row["paper_url"], quote=True)}">Paper evidence and provenance</a> '
            f'<a href="https://doi.org/{escape(row["doi"], quote=True)}">Original article DOI</a>'
            f' {citation}</p>' + context + scope + complete + '</article>')
    other = []
    selected = {row['id'] for row in rows}
    for work in discovery['works']:
        if work['id'] in selected:
            continue
        scope = work.get('scope') or ''
        limitations = work.get('limitations', [])
        note = work.get('author_evidence_note') or {}
        sections = note.get('sections') or []
        has_note = work.get('evidence_status') == 'limited' and bool(sections)
        preview = ''
        if has_note:
            first = sections[0]
            preview = ('<p><strong>Author evidence note</strong></p><h3>'
                       + escape(first['heading']) + '</h3><p>' + escape(first['text']) + '</p>'
                       + '<p class="muted">Source: <a href="' + escape(first['source_url'], quote=True)
                       + '">' + escape(first['source_locator']) + '</a></p>')
        other.append('<article class="card" id="' + escape(work['id'], quote=True) + '"'
                     + (' style="scroll-margin-top:108px"' if has_note else '') + '>'
                     + '<h2><a href="' + escape(work['paper_url'], quote=True) + '">'
                     + escape(work['title']) + '</a></h2><p class="meta">'
                     + escape(str(work.get('type') or 'Work')) + ' · ' + escape(str(work.get('year') or ''))
                     + ' · ' + escape(str(work.get('journal') or '')) + '</p>'
                     + preview
                     + '<p><strong>Available evidence scope:</strong> ' + escape(scope) + '</p>'
                     + ('<ul>' + ''.join('<li>' + escape(text) + '</li>' for text in limitations) + '</ul>' if limitations else '')
                     + ('' if has_note else '<p>No full reviewed Gold Q&amp;A is indexed for this record. Follow the existing page for its available sources and limits.</p>')
                     + '<p class="links"><a href="' + escape(work['paper_url'], quote=True) + '">Record and source evidence</a>'
                     + (' <a href="https://doi.org/' + escape(work['doi'], quote=True) + '">Original DOI</a>' if work.get('doi') else '')
                     + (' <a href="' + escape(work['paper_url'], quote=True) + '#cite-this-paper">Cite</a>' if work.get('citation_csl_json_url') else '')
                     + '</p></article>')
    extra = ('<section id="other-public-works"><h2>Other public works: identity and source limits</h2>'
             + '<p>These records retain their limited-evidence or patent boundaries; no reviewed answer is inferred.</p>'
             + '<div class="question-index">' + ''.join(other) + '</div></section>') if other else ''
    counts = (str(len(discovery['all_questions'])) + ' reviewed Q&amp;A across ' + str(len(rows))
              + ' full evidence pages; ' + str(len(discovery['works'])) + ' public works.') if works else ''
    url = config['site_url'] + '/' + QUESTION_PATH
    return f'''<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Scientific questions | {escape(config['researcher_name'])}</title>
<meta name="description" content="Browse reviewed scientific questions, key findings and original article citations from this research program.">
<link rel="canonical" href="{url}"><link rel="alternate" type="application/json" href="questions.json">
<link rel="stylesheet" href="../assets/style.css"><link rel="stylesheet" href="../assets/question-discovery.css">
<script src="../assets/evidence-search.js" defer></script></head><body class="scientific-discovery" data-question-directory>
<header><nav><a class="brand" href="../index.html">{escape(config['researcher_name'])}</a><div class="navlinks"><a href="../publications.html">All publications</a></div></nav></header>
<main class="wrap"><section class="discovery-intro"><div class="eyebrow">Research discovery</div><h1>Scientific questions</h1>
<p class="lead">Browse reviewed findings and original-paper sources by question.</p>
</section>
<section class="discovery-search" aria-labelledby="discovery-search-title">
<div class="discovery-query"><h2 id="discovery-search-title">Find evidence</h2>
<label for="pubSearch">Question, concept, title or DOI</label>
<input id="pubSearch" type="search" autocomplete="off" placeholder="Question, research concept or DOI" aria-describedby="evidenceSearchStatus">
<p id="evidenceSearchStatus" role="status" aria-live="polite">No answer is generated and query text is not sent to a server.</p>
<noscript><p>Interactive search needs JavaScript. Every indexed question and work link remains in the HTML below.</p></noscript>
</div>
<div id="evidenceResultIndex"></div>
{intent_navigation}
<p class="discovery-shortcuts"><a href="#reviewed-focused-questions">Focused questions</a> · <a href="#all-paper-records">All works</a> · <a href="questions.json">Machine-readable question index</a> · <a href="../publications.html">Publications</a></p>
<div id="evidenceResults"></div></section>
<div class="discovery-coverage">
<p><a href="../llms-full.txt" type="text/plain">All works (text)</a></p>
<p>{counts}</p>
</div>
{directories}{intent_layer}
<div class="question-index">{''.join(cards)}</div>{extra}</main>
<footer><div class="wrap">{escape(config['researcher_name'])} · Academic evidence hub</div></footer></body></html>
'''


def validate_generated(items, config, root=ROOT):
    """Check the additive contract during normal Pages validation, without network."""
    from citation_common import citation_record, load_citation_metadata
    from official_abstracts import load_official_abstracts
    metadata = load_citation_metadata(items)
    abstracts = load_official_abstracts(items, citation_metadata=metadata)
    identities = load_identifiers(items, metadata, root)
    contents = {}
    fields = {}
    for item in items:
        path = root / 'data/deep_geo' / (item['slug'] + '.json')
        content = json.loads(path.read_text(encoding='utf-8')) if path.exists() else None
        if content and not item.get('deep_geo') and content.get('version') == 1:
            content = None
        if content: contents[item['doi']] = content
        record = citation_record(item, metadata, config['site_url'])
        fields[item['slug']] = index_fields(item, record, content, abstracts.get(item.get('doi')), config['site_url'], identities.get(item.get('doi')))
    index = json.loads((root / 'paper_index.json').read_text(encoding='utf-8'))
    backlinks = reviewed_backlinks(items, contents)
    if index.get('version') != 2 or len(index['papers']) != len(items):
        raise ValueError('Machine discovery index version/inventory mismatch')
    for item, indexed in zip(items,index['papers']):
        if indexed['paper_url'] != item['paper_url'] or any(indexed.get(k) != v for k,v in fields[item['slug']].items()):
            raise ValueError('Machine discovery field drift: ' + item['slug'])
        page = (root / 'papers' / (item['slug'] + '.html')).read_text(encoding='utf-8')
        validate_backlink_html(page, backlinks.get(item.get('doi')))
        context = fields[item['slug']].get('trial_registry_context')
        if context:
            markdown = (root / 'papers' / (item['slug'] + '.md')).read_text(encoding='utf-8')
            if page.count(trial_registry_html(context)) != 1 or markdown.count(trial_registry_markdown(context)) != 1:
                raise ValueError('Trial registry context differs from its verified source: ' + item['slug'])
    expected = question_records(items, contents, fields, root)
    actual = json.loads((root / QUESTION_JSON_PATH).read_text(encoding='utf-8'))
    from question_discovery import build_discovery
    discovery = build_discovery(items, contents, fields, root)
    if actual != {'version':1,'questions':expected, **discovery}:
        raise ValueError('Question index differs from reviewed sources')
    page = (root / QUESTION_PATH).read_text(encoding='utf-8')
    from scientific_intents import TOPIC_METADATA, topic_path, validate_intent_html
    from search_metadata import load as load_search_metadata, project
    intent_counts = validate_intent_html(page, discovery, root, separate_navigation=True)
    if page.count(question_directories(config, discovery)) != 1:
        raise ValueError('Question-index work and guide directories differ from their source records')
    search_overrides = load_search_metadata(root)
    for topic_id in TOPIC_METADATA:
        route = topic_path(topic_id)
        expected_topic = project(render_research_topic(topic_id, config, discovery), search_overrides.get(route))
        if (root / route).read_text(encoding='utf-8') != expected_topic:
            raise ValueError('Standalone research topic differs from its reviewed source: ' + topic_id)
        if page.count(f'href="{config["site_url"]}/{route}"') != 1:
            raise ValueError('Standalone research topic requires one direct link in the question index: ' + topic_id)
    if page.count('data-question-route') != len(discovery['all_questions']):
        raise ValueError('Complete reviewed question HTML inventory differs from Gold')
    for question in discovery['all_questions']:
        target = (root / 'papers' / (question['work_id'] + '.html')).read_text(encoding='utf-8')
        anchor = question['answer_url'].split('#')[1]
        if target.count('id="' + anchor + '"') != 1 or html.escape(question['answer_url'], quote=True) not in page:
            raise ValueError('Full reviewed question is not directly reachable')
    for work in discovery['works']:
        if html.escape(work['paper_url'], quote=True) not in page:
            raise ValueError('A public work is missing its discovery link')
    for row in expected:
        slug = row['id']; anchor = row['answer_url'].split('#')[1]
        target = (root / 'papers' / (slug + '.html')).read_text(encoding='utf-8')
        if target.count('id="'+anchor+'"') != 1 or html.escape(row['answer_url'],quote=True) not in page:
            raise ValueError('Missing or ambiguous scientific question route')
        card = re.search(r'<article class="card" id="' + re.escape(slug) + r'">(.*?)</article>', page, re.S)
        work = next(work for work in discovery['works'] if work['id'] == slug)
        finding = row['key_finding']
        qa = next((q for q in discovery['all_questions'] if q['answer_url'] == row['answer_url']
                   and q['question'] == row['question']), None)
        refs = qa['evidence_refs'] if qa else []
        expected_finding = (next(f for f in work['key_findings'] if f['id'] == refs[0])
                            if refs else work['key_findings'][0])
        if (finding != expected_finding
                or row['key_finding_basis'] != ('question_evidence_ref' if refs else 'work')):
            raise ValueError('Question card finding differs from its encoded QA reference or work fallback')
        finding_text = [finding['claim'], finding['context'], finding['source_locator']]
        finding_text += [value for evidence in finding['evidence'] for value in evidence.values()]
        scope_text = [*work['evidence_scope']['supports'], *work['evidence_scope']['does_not_establish'], *work['limitations']]
        if (not card or any(html.escape(value) not in card.group(1) for value in finding_text + scope_text)
                or card.group(1).index('data-work-key-finding=') > card.group(1).index('class="discovery-scope"')
                or target.count('id="ev-scope"') != 1
                or html.escape(finding['evidence_url'], quote=True) not in card.group(1)):
            raise ValueError('Question card finding or complete readable scope differs from Gold')
        if row.get('answer_preview'):
            preview = row['answer_preview']
            if (not card or html.escape(preview['answer']) not in card.group(1)
                    or any(html.escape(limit) not in card.group(1) for limit in preview['does_not_establish'])
                    or preview['answer_sha256'] not in card.group(1)
                    or preview['source_content_sha256'] not in card.group(1)):
                raise ValueError('Reviewed answer or complete limitations differ from Gold')
            for ref in preview['evidence_sources']:
                if (target.count('id="' + ref['id'].lower() + '"') != 1
                        or html.escape(ref['evidence_url'], quote=True) not in card.group(1)
                        or html.escape(ref['source_locator']) not in card.group(1)):
                    raise ValueError('Reviewed answer evidence reference is not resolvable')
    return {**intent_counts, 'question_routes':len(expected),'identity_records':len(identities),
            'reviewed_backlink_edges':sum(len(rows) for rows in backlinks.values())}
