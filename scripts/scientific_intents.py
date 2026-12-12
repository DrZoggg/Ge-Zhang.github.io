"""Source-bound navigation from research intents to existing reviewed evidence.

This controller contains questions and references, not a second answer store.
Work and Q&A identities resolve against the unchanged question-discovery export;
optional contextual answers are derived from source-linked research guides.
"""
import copy
import html
import json
import re
from datetime import date
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urlsplit

from sync_common import ROOT

CONFIG_PATH = 'data/scientific_discovery_intents.json'
TOPIC_METADATA = {
    'tumour-immunity-therapy': (
        'Tumour immunity, cancer treatment and cardiac injury',
        'Reviewed evidence on tumour immunity, cancer treatment, and cardiac injury, with study scope, original-source locators, and formal citations.',
    ),
    'vascular-biomaterials-engineering': (
        'Vascular biomaterials engineering',
        'Reviewed evidence on vascular biomaterial coatings, bioprinting, and endothelial responses, with source locators and formal citations.',
    ),
    'microbiome-cardiovascular-ai': (
        'Microbiome and imaging for cardiovascular risk',
        'Reviewed narrative evidence on microbiome and imaging for cardiovascular risk research, with source locators and formal citations.',
    ),
}
TOPIC_PATHS = {
    'microbiome-cardiovascular-ai': 'research/topics/microbiome-imaging-cardiovascular-risk.html',
}
_ID = re.compile(r'[a-z][a-z0-9]*(?:-[a-z0-9]+)*')
_DOI = re.compile(r'10\.\d{4,9}/[^\s<>"]+', re.I)
_SOURCE_CONTEXT_LABELS = {'review': 'Review context:',
                          'original_research': 'Original research context:',
                          'letter': 'Letter context:'}


def _keys(value, expected, label):
    if not isinstance(value, dict) or set(value) != set(expected):
        raise ValueError('Intent navigation fields differ: ' + label)


def _text(value, label):
    if (not isinstance(value, str) or not value or value != value.strip()
            or any(ord(char) < 32 for char in value)):
        raise ValueError('Intent navigation requires plain non-empty text: ' + label)
    return value


def _identifier(value, label):
    if not isinstance(value, str) or not _ID.fullmatch(value):
        raise ValueError('Unsafe intent navigation ID: ' + label)
    return value


def _unique(values, label):
    if (not isinstance(values, list)
            or any(not isinstance(value, str) or not value or value != value.strip() for value in values)
            or len(values) != len(set(values))):
        raise ValueError('Intent navigation list is invalid or duplicated: ' + label)
    return values


def _https(value, label):
    value = _text(value, label)
    try:
        url = urlsplit(value)
        valid = url.scheme == 'https' and url.hostname and not url.username and not url.password
    except ValueError:
        valid = False
    if not valid:
        raise ValueError('Intent navigation URL requires public HTTPS: ' + label)
    return value


def _lookup(discovery):
    works = {work['id']: work for work in discovery['works']}
    questions = {question['id']: question for question in discovery['all_questions']}
    if (len(works) != len(discovery['works'])
            or len(questions) != len(discovery['all_questions'])):
        raise ValueError('Duplicate underlying intent work or question identity')
    return works, questions


def _note_previews(work, headings):
    """Select original limited-note sections, never controller-supplied prose."""
    headings = _unique(headings, work['id'] + '/preview note headings')
    note = work.get('author_evidence_note')
    if not headings or work.get('evidence_status') != 'limited' or not note:
        raise ValueError('Author-note previews require an existing limited author evidence note')
    _keys(note, ('reviewed_on', 'source_record', 'sections'), 'author evidence note')
    reviewed_on = _text(note['reviewed_on'], 'author note review date')
    if date.fromisoformat(reviewed_on).isoformat() != reviewed_on:
        raise ValueError('Invalid author note review date')
    doi = work.get('doi')
    pointer = 'data/limited_evidence.json#/papers/' + str(doi).replace('~', '~0').replace('/', '~1')
    if not doi or note['source_record'] != pointer:
        raise ValueError('Author note source record must belong to its limited work')
    if not isinstance(note['sections'], list) or not note['sections']:
        raise ValueError('Author note requires existing source sections')
    for section in note['sections']:
        _keys(section, ('heading', 'text', 'source_url', 'source_locator'), 'author note section')
        for field in ('heading', 'text', 'source_locator'):
            _text(section[field], 'author note/' + field)
        _https(section['source_url'], 'author note/source URL')
    previews = []
    for heading in headings:
        matches = [section for section in note['sections'] if section['heading'] == heading]
        if len(matches) != 1:
            raise ValueError('Author note heading must match exactly one existing section')
        previews.append({**copy.deepcopy(matches[0]), 'reviewed_on': reviewed_on,
                         'source_record': note['source_record']})
    return previews


def _additional_front_qa_refs(refs, discovery, root):
    """Resolve curated front links from existing Gold, without adding an intent or answer."""
    if not isinstance(refs, list):
        raise ValueError('Additional front Q&A references must be an array')
    works, questions = _lookup(discovery)
    resolved, seen = [], set()
    for ref in refs:
        _keys(ref, ('work_id', 'qa_id', 'label_source', 'question_zh'), 'additional front Q&A reference')
        _identifier(ref['work_id'], 'additional front work')
        _text(ref['qa_id'], 'additional front answer')
        work = works.get(ref['work_id'])
        question = questions.get(ref['qa_id'])
        if (not work or work.get('evidence_status') != 'reviewed_v2' or not question
                or question['work_id'] != work['id'] or question['id'] in seen):
            raise ValueError('Additional front Q&A must reference one existing reviewed work and answer')
        if ref['label_source'] != 'research_question':
            raise ValueError('Additional front label must use the existing Gold research question')
        _text(ref['question_zh'], 'additional front navigation translation')
        source = 'data/deep_geo/' + work['id'] + '.json'
        if work.get('gold_source') != source:
            raise ValueError('Additional front Q&A Gold source must belong to its work')
        gold = json.loads((Path(root) / source).read_text(encoding='utf-8'))
        if _text(gold.get('doi'), 'Gold DOI').casefold() != work['doi'].casefold():
            raise ValueError('Additional front Q&A Gold DOI must match its work')
        qa_index = question['qa_index'] - 1
        qa_source = source + '#/qa/' + str(qa_index)
        if (qa_index < 0 or qa_index >= len(gold['qa'])
                or question['id'] != work['id'] + '--qa-' + str(question['qa_index'])
                or question['answer_url'] != work['paper_url'] + '#qa-' + str(question['qa_index'])
                or question['question_source'] != qa_source + '/question'
                or question['answer_source'] != qa_source + '/answer'
                or question['question'] != gold['qa'][qa_index]['question']
                or question['answer'] != gold['qa'][qa_index]['answer']):
            raise ValueError('Additional front Q&A must match its original Gold source')
        seen.add(question['id'])
        resolved.append({
            'id': question['id'], 'work_id': work['id'], 'qa_id': question['id'],
            'question': _text(gold['research_question'], 'Gold research question'),
            'question_zh': ref['question_zh'], 'label_source': source + '#/research_question',
            'qa_question_source': question['question_source'],
            'answer_source': question['answer_source'], 'answer_sha256': question['answer_sha256'],
            'evidence_refs': list(question['evidence_refs']),
            'context': {key: copy.deepcopy(work.get(key)) for key in
                        ('title', 'type', 'doi', 'pmid', 'authors', 'scientific_role')},
            'work_refs': [{'work_id': work['id'], 'question_ids': [question['id']],
                           'paper_url': work['paper_url'], 'answer_url': question['answer_url'],
                           'doi': work['doi'], 'doi_url': work['doi_url']}],
        })
    return resolved


def _research_resource(work, ref, root):
    """Resolve an existing comparison pair from the same work's provenance."""
    _keys(ref, ('key', 'title'), 'research resource')
    key = _text(ref['key'], 'research resource provenance key')
    if not re.fullmatch(r'[a-z]+(?:_[a-z]+)*', key):
        raise ValueError('Unsafe research resource provenance key')
    provenance = work.get('provenance') or {}
    resource = {'title': _text(ref['title'], 'research resource title'),
                'scope': _text(provenance.get(key + '_scope'), key + ' scope'),
                'source_doi': work['doi']}
    for name, suffix, ext in [('reading_url', '_url', '.md'), ('table_url', '_csv_url', '.csv')]:
        url = _https(provenance.get(key + suffix), key + suffix)
        path = urlsplit(url).path
        if (url != 'https://drgezhang.com' + path
                or not re.fullmatch(r'/assets/research/[a-z0-9-]+' + re.escape(ext), path)
                or not (Path(root) / path.lstrip('/')).is_file()):
            raise ValueError('Research resource must be an existing public comparison file')
        resource[name] = url
    return resource


def build_intent_layer(discovery, root=ROOT):
    """Validate an optional navigation controller and resolve its reference IDs.

    Existing fixture roots without this optional controller keep the old export
    contract. The production controller is deterministic; no network is involved.
    """
    path = Path(root) / CONFIG_PATH
    if not path.exists():
        return {}
    config = json.loads(path.read_text(encoding='utf-8'))
    controller_keys = ('version', 'sources', 'intents')
    if isinstance(config, dict) and 'additional_front_qa_refs' in config:
        controller_keys += ('additional_front_qa_refs',)
    _keys(config, controller_keys, 'controller')
    if type(config['version']) is not int or config['version'] != 1:
        raise ValueError('Unsupported intent navigation version')
    if (not isinstance(config['sources'], list) or not config['sources']
            or not isinstance(config['intents'], list) or not config['intents']):
        raise ValueError('Intent sources and intents must be non-empty arrays')
    works, questions = _lookup(discovery)
    sources = {}
    for source in config['sources']:
        source_keys = ('id', 'title', 'doi', 'url', 'year', 'locator')
        if isinstance(source, dict) and 'index_label' in source:
            _text(source['index_label'], 'source index label')
            source_keys += ('index_label',)
        _keys(source, source_keys, 'review source')
        sid = _identifier(source['id'], 'source')
        if sid in sources:
            raise ValueError('Duplicate intent review-source ID')
        for key in ('title', 'locator'):
            _text(source[key], sid + '/' + key)
        if not isinstance(source['doi'], str) or not _DOI.fullmatch(source['doi']):
            raise ValueError('Invalid intent review-source DOI')
        source_url = urlsplit(_https(source['url'], sid + '/url'))
        if (source_url.hostname in ('doi.org', 'dx.doi.org')
                and unquote(source_url.path.lstrip('/')).casefold() != source['doi'].casefold()):
            raise ValueError('Intent review-source DOI URL refers to a different work')
        if type(source['year']) is not int or not 1000 <= source['year'] <= 9999:
            raise ValueError('Invalid intent review-source year')
        sources[sid] = copy.deepcopy(source)
    seen, intents = set(), []
    for intent in config['intents']:
        intent_keys = ('id', 'question', 'question_zh', 'source_ids', 'focused_queries')
        if isinstance(intent, dict) and 'source_context_kind' in intent:
            intent_keys += ('source_context_kind',)
        _keys(intent, intent_keys, 'broad intent')
        if 'source_context_kind' in intent:
            kind = intent['source_context_kind']
            if not isinstance(kind, str) or kind not in _SOURCE_CONTEXT_LABELS:
                raise ValueError('Unsupported intent source context kind')
        iid = _identifier(intent['id'], 'broad intent')
        if iid in seen:
            raise ValueError('Duplicate broad intent ID')
        seen.add(iid)
        for key in ('question', 'question_zh'):
            _text(intent[key], iid + '/' + key)
        refs = _unique(intent['source_ids'], iid + '/source IDs')
        if not refs or any(source not in sources for source in refs):
            raise ValueError('Unknown or absent intent review-source reference')
        if not isinstance(intent['focused_queries'], list) or not intent['focused_queries']:
            raise ValueError('A broad intent requires focused queries')
        focused, seen_queries = [], set()
        for query in intent['focused_queries']:
            query_keys = ('id', 'question', 'question_zh', 'work_refs')
            if isinstance(query, dict):
                query_keys += tuple(key for key in ('guide_ref', 'source_ids') if key in query)
            _keys(query, query_keys, 'focused query')
            qid = _identifier(query['id'], iid + '/focused query')
            if qid in seen_queries:
                raise ValueError('Duplicate focused query ID within an intent')
            seen_queries.add(qid)
            for key in ('question', 'question_zh'):
                _text(query[key], qid + '/' + key)
            if not isinstance(query['work_refs'], list) or not query['work_refs']:
                raise ValueError('A focused query requires existing work references')
            links, seen_works = [], set()
            for ref in query['work_refs']:
                ref_keys = ('work_id', 'question_ids', 'preview_question_id')
                if isinstance(ref, dict) and 'index_label' in ref:
                    _text(ref['index_label'], 'work index label')
                    ref_keys += ('index_label',)
                if isinstance(ref, dict) and 'preview_finding_ids' in ref:
                    ref_keys += ('preview_finding_ids',)
                if isinstance(ref, dict) and 'preview_note_headings' in ref:
                    ref_keys += ('preview_note_headings',)
                if isinstance(ref, dict) and 'comparison_resource' in ref:
                    ref_keys += ('comparison_resource',)
                _keys(ref, ref_keys, 'work reference')
                wid = ref['work_id']
                if not isinstance(wid, str) or wid not in works or wid in seen_works:
                    raise ValueError('Unknown or duplicate intent work reference')
                seen_works.add(wid)
                work = works[wid]
                paper_url = _https(work['paper_url'], wid + '/paper URL')
                qrefs = _unique(ref['question_ids'], wid + '/question IDs')
                if qrefs and work.get('evidence_status') != 'reviewed_v2':
                    raise ValueError('Unreviewed intent work cannot acquire reviewed answers')
                for question_id in qrefs:
                    qa = questions.get(question_id)
                    if not qa or qa['work_id'] != wid:
                        raise ValueError('Intent question reference belongs to another or unknown work')
                    if not qa['answer_url'].startswith(paper_url + '#qa-'):
                        raise ValueError('Intent question URL differs from its canonical work')
                preview = ref['preview_question_id']
                if preview is not None:
                    if preview not in qrefs:
                        raise ValueError('Intent preview must be one of its referenced questions')
                    qa = questions[preview]
                    findings = {finding['id'] for finding in work['key_findings']}
                    if (qa.get('evidence_refs_status') != 'resolved' or not qa.get('evidence_refs')
                            or any(fid not in findings for fid in qa['evidence_refs'])):
                        raise ValueError('Intent preview requires encoded, resolved finding references')
                scope_url = (paper_url + '#ev-scope' if work.get('evidence_status') == 'reviewed_v2'
                             else work.get('evidence_url') or paper_url)
                links.append({'work_id': wid, 'question_ids': list(qrefs), 'preview_question_id': preview,
                              'paper_url': paper_url, 'doi': work.get('doi'),
                              'doi_url': work.get('doi_url'), 'scope_url': scope_url,
                              'citation_url': paper_url + '#cite-this-paper'
                              if work.get('citation_csl_json_url') else None})
                if 'index_label' in ref:
                    if len(query['work_refs']) == 1 or not work.get('doi'):
                        raise ValueError('Comparison labels require multiple papers and a DOI')
                    links[-1]['index_label'] = ref['index_label']
                if 'preview_finding_ids' in ref:
                    fids = _unique(ref['preview_finding_ids'], wid + '/preview finding IDs')
                    if not fids or work.get('evidence_status') != 'reviewed_v2':
                        raise ValueError('Finding previews require existing reviewed work and findings')
                    findings = {finding['id']: finding for finding in work['key_findings']}
                    encoded = {fid for qid in qrefs
                               if questions[qid].get('evidence_refs_status') == 'resolved'
                               for fid in questions[qid].get('evidence_refs', [])}
                    previews = []
                    for fid in fids:
                        if fid not in findings or fid not in encoded:
                            raise ValueError('Finding preview must belong to this work and its referenced questions')
                        finding = findings[fid]
                        for field in ('claim', 'context', 'source_locator'):
                            _text(finding.get(field), wid + '/' + fid + '/' + field)
                        target = urlsplit(_https(finding['evidence_url'], wid + '/' + fid + '/evidence URL'))
                        canonical = urlsplit(paper_url)
                        if ((target.scheme, target.netloc, target.path) != (canonical.scheme, canonical.netloc, canonical.path)
                                or target.fragment != fid.lower()):
                            raise ValueError('Finding preview must use its canonical finding URL')
                        previews.append(copy.deepcopy(finding))
                    links[-1]['finding_previews'] = previews
                if 'preview_note_headings' in ref:
                    links[-1]['author_note_previews'] = _note_previews(work, ref['preview_note_headings'])
                if 'comparison_resource' in ref:
                    links[-1]['comparison_resource'] = _research_resource(work, ref['comparison_resource'], root)
            resolved = {**{key: query[key] for key in ('id', 'question', 'question_zh')}, 'work_refs': links}
            if 'source_ids' in query:
                source_refs = _unique(query['source_ids'], qid + '/focused source IDs')
                if not source_refs or any(sid not in sources for sid in source_refs):
                    raise ValueError('Unknown or absent focused source reference')
                resolved['related_sources'] = [copy.deepcopy(sources[sid]) for sid in source_refs]
            if 'guide_ref' in query:
                ref = query['guide_ref']
                _keys(ref, ('slug', 'section_id'), 'research guide reference')
                _identifier(ref['slug'], 'guide slug')
                _identifier(ref['section_id'], 'guide section')
                from research_guides import resolve_research_use
                use = resolve_research_use(ref['slug'], ref['section_id'], root)
                if (use['question'] != query['question'] or use['question_zh'] != query['question_zh']
                        or not seen_works <= {row['work_id'] for row in use['study_roles']}):
                    raise ValueError('Intent guide answer differs from question or related work identities')
                answer_source_ids = use['answer_source_ids']
                resolved['guide_ref'] = copy.deepcopy(ref)
                resolved['context_answer'] = {
                    'kind': use['kind'], 'answer': use['answer'], 'answer_zh': use['answer_zh'],
                    'guide_url': use['guide_url'],
                    'sources': [copy.deepcopy(s) for s in use['sources'] if s['id'] in answer_source_ids]}
            focused.append(resolved)
        intents.append({**{key: intent[key] for key in ('id', 'question', 'question_zh')},
                        'source_ids': list(refs), 'focused_queries': focused})
        if 'source_context_kind' in intent:
            intents[-1]['source_context_kind'] = intent['source_context_kind']
    payload = {'intent_layer_version': 1, 'intent_sources': list(sources.values()), 'intents': intents}
    if 'additional_front_qa_refs' in config:
        payload['additional_front_qa_refs'] = _additional_front_qa_refs(
            config['additional_front_qa_refs'], discovery, root)
    return payload


def topic_path(intent_id):
    return TOPIC_PATHS.get(intent_id, f'research/topics/{intent_id}.html')


def topic_search_documents(root, start):
    """Reuse reviewed topic questions and their existing static destinations."""
    from evidence_discovery import visible_text
    path = Path(root) / 'research/questions.json'
    if not path.exists():
        return []
    discovery = json.loads(path.read_text(encoding='utf-8'))
    intents = {intent['id']: intent for intent in discovery.get('intents', [])}
    docs = []
    for topic_id, (title, _) in TOPIC_METADATA.items():
        intent = intents[topic_id]
        route = topic_path(topic_id)
        page = (Path(root) / route).read_text(encoding='utf-8')
        visible = visible_text(page)
        url = 'https://drgezhang.com/' + route
        fields = [('Title', title, ''),
                  ('Research question', intent['question']+'\n'+intent['question_zh'], 'intent-'+topic_id)]
        for row in intent['focused_queries']:
            fields.append(('Research question', row['question']+'\n'+row['question_zh'],
                           'intent-'+topic_id+'--'+row['id']))
        for category, text, anchor in fields:
            if any(value not in visible for value in text.split('\n')):
                raise ValueError('Topic search text is not visibly present: ' + topic_id)
            if anchor and 'id="'+anchor+'"' not in page:
                raise ValueError('Topic search anchor missing: ' + anchor)
            docs.append({'id':start+len(docs), 'result_kind':'guide', 'doi':'',
                         'title':title, 'category':category, 'text':text,
                         'url':url+('#'+anchor if anchor else ''), 'limitation':False})
    # Append resources after existing topic questions to preserve their record IDs.
    seen = set()
    for topic_id, intent in intents.items():
        for query in intent['focused_queries']:
            for ref in query['work_refs']:
                resource = ref.get('comparison_resource')
                if not resource:
                    continue
                route = topic_path(topic_id) if topic_id in TOPIC_METADATA else 'research/questions.html'
                parent = 'https://drgezhang.com/' + route + '#intent-' + topic_id + '--' + query['id']
                for target, label in [(resource['reading_url'], 'Study comparison (Markdown)'),
                                      (resource['table_url'], 'Study comparison (CSV)')]:
                    if target in seen:
                        continue
                    seen.add(target)
                    title = resource['title'] + ' — ' + label
                    for category, text in [('Title', title), ('Resource purpose', resource['scope']),
                                           ('Research question', query['question'] + '\n' + query['question_zh'])]:
                        docs.append({'id':start+len(docs), 'result_kind':'resource', 'doi':'',
                                     'title':title, 'category':category, 'text':text, 'url':target,
                                     'parent_url':parent, 'resource_type':label,
                                     'source_doi':resource['source_doi'], 'limitation':False})
    return docs


def render_intent_navigation(discovery):
    """Keep the complete theme chooser usable before the long evidence directory."""
    escape = html.escape
    navigation = []
    for intent in discovery.get('intents', []):
        anchor = 'intent-' + intent['id']
        topic_link = '<a href="#' + escape(anchor, quote=True) + '">' + escape(intent['question']) + '</a>'
        for query in intent['focused_queries']:
            if query['id'] == 'gist-site-management-3' and query.get('context_answer'):
                guide_url = escape(query['context_answer']['guide_url'], quote=True)
                topic_link += ' · <a href="' + guide_url + '">GIST resection evidence guide</a>'
            if (intent['id'] == 'musculoskeletal-fusion'
                    and query['id'] == 'symptom-representation-and-evaluation'
                    and query.get('related_sources')):
                paper_url = escape(query['work_refs'][0]['paper_url'], quote=True)
                peer_url = escape(query['related_sources'][0]['url'], quote=True)
                topic_link = ('<a href="#' + escape(anchor, quote=True) + '">Lab tests and symptom text</a>'
                              + ' · <a href="' + paper_url + '">MDR study</a>'
                              + ' · <a href="' + peer_url + '">Shimada et al.</a>')
        navigation.append('<li>' + topic_link + '</li>')
    if not navigation:
        return ''
    return ('<details class="intent-picker" id="research-topic-navigation">'
            + '<summary>Choose a research theme · all ' + str(len(navigation)) + ' topics</summary>'
            + '<nav class="intent-navigation" aria-label="Research questions"><ol>'
            + ''.join(navigation) + '</ol></nav></details>')


def render_intent_layer(discovery, *, topic_id=None, include_navigation=True):
    """Render public navigation and verbatim answers in ordinary static HTML."""
    intents = discovery.get('intents', [])
    flat = topic_id is not None
    if flat:
        if topic_id not in TOPIC_METADATA:
            raise ValueError('Unknown standalone research topic')
        intents = [intent for intent in intents if intent['id'] == topic_id]
        if len(intents) != 1:
            raise ValueError('Standalone research topic is missing its reviewed intent')
    elif not intents:
        return ''
    escape = html.escape

    def block(attributes, content):
        return content if flat else f'<div {attributes}>{content}</div>'

    works, questions = _lookup(discovery)
    sources = {source['id']: source for source in discovery['intent_sources']}
    sections = []
    for intent in intents:
        anchor = 'intent-' + intent['id']
        queries = []
        for query in intent['focused_queries']:
            evidence = []
            context_answer = ''
            if query.get('context_answer'):
                answer = query['context_answer']
                context_identity = 'data-intent-context-answer="' + escape(query['id'], quote=True) + '"'
                context_answer = block('class="intent-context-answer" ' + context_identity,
                                  ('<p ' + context_identity + '>' if flat else '<p>')
                                  + '<strong>Source-linked methodological synthesis:</strong> '
                                  + escape(answer['answer']) + '</p><p lang="zh">' + escape(answer['answer_zh'])
                                  + '</p><p><a href="' + escape(answer['guide_url'], quote=True)
                                  + '">Evaluation checklist, study comparison and source locators</a></p>'
                                  + '<p class="intent-reviews">Sources: ' + ' · '.join('<a href="'
                                  + escape(source['url'], quote=True) + '">' + escape(source['title'])
                                  + '</a> (DOI: <a href="https://doi.org/' + escape(source['doi'], quote=True) + '">'
                                  + escape(source['doi']) + '</a>)' for source in answer['sources']) + '</p>')
            for ref in query['work_refs']:
                work = works[ref['work_id']]
                original_questions = [questions[qid] for qid in ref['question_ids']]
                preview = questions.get(ref['preview_question_id'])
                principal = ''
                if ref.get('finding_previews'):
                    principal = block('class="intent-findings"', '<p><strong>Principal findings from this paper:</strong></p><ul>'
                                 + ''.join('<li data-intent-finding="' + escape(work['id'] + '--' + finding['id'], quote=True) + '">'
                                           + '<p>' + escape(finding['claim']) + '</p>'
                                           + '<details><summary>Study context and source</summary><p>' + escape(finding['context']) + '</p>'
                                           + '<p><a href="' + escape(finding['evidence_url'], quote=True) + '">' + escape(finding['id'])
                                           + '</a> · ' + escape(finding['source_locator']) + '</p></details></li>'
                                           for finding in ref['finding_previews']) + '</ul>')
                answer = ''
                if preview:
                    findings = {finding['id']: finding for finding in work['key_findings']}
                    answer = ('<p class="intent-answer"><strong>Reviewed answer from this paper:</strong> '
                              + '<span data-intent-answer="' + escape(preview['id'], quote=True) + '">'
                              + escape(preview['answer']) + '</span></p><ul class="intent-locators">'
                              + ''.join('<li><a href="' + escape(findings[fid]['evidence_url'], quote=True)
                                        + '">' + escape(fid) + '</a> · '
                                        + escape(findings[fid]['source_locator']) + '</li>'
                                        for fid in preview['evidence_refs']) + '</ul>')
                note_context = ''
                if ref.get('author_note_previews'):
                    note_context = block('class="intent-author-context"', '<p><strong>Author-reviewed research context:</strong></p><ul>'
                                    + ''.join('<li data-intent-note="' + escape(work['id'] + '--' + note['heading'], quote=True) + '">'
                                              + '<p><strong>' + escape(note['heading']) + ':</strong> ' + escape(note['text']) + '</p>'
                                              + '<details><summary>Original source and review</summary><p><a href="'
                                              + escape(note['source_url'], quote=True) + '">Original source</a> · '
                                              + escape(note['source_locator']) + '</p><p>Reviewed ' + escape(note['reviewed_on'])
                                              + '</p></details></li>' for note in ref['author_note_previews']) + '</ul>')
                resource_links = ''
                if ref.get('comparison_resource'):
                    resource = ref['comparison_resource']
                    resource_links = ('<p class="links"><a href="' + escape(resource['reading_url'], quote=True)
                                      + '">' + escape(resource['title']) + '</a> · <a href="'
                                      + escape(resource['table_url'], quote=True) + '">Comparison table (CSV)</a></p>')
                links = ('<a data-intent-paper href="' + escape(ref['paper_url'], quote=True)
                         + '">Paper evidence</a>')
                if ref['doi_url']:
                    links += ' · <a href="' + escape(ref['doi_url'], quote=True) + '">DOI: ' + escape(ref['doi']) + '</a>'
                if ref['citation_url']:
                    links += ' · <a href="' + escape(ref['citation_url'], quote=True) + '">Cite</a>'
                links += ' · <a href="' + escape(ref['scope_url'], quote=True) + '">Study evidence scope</a>'
                question_links = ('<ul class="intent-question-links">'
                                  + ''.join('<li><a data-intent-question href="'
                                            + escape(qa['answer_url'], quote=True) + '">'
                                            + escape(qa['question']) + '</a></li>' for qa in original_questions)
                                  + '</ul>') if original_questions else ''
                identity = ' · '.join(str(work.get(key) or '') for key in ('journal', 'year', 'type')).strip(' ·')
                profile = work.get('study_profile') or {}
                detail = ''
                if work.get('authors') or profile.get('study_design'):
                    detail = ('<details class="intent-study"><summary>Authors and study profile</summary>'
                              + ('<p>' + escape('; '.join(work['authors'])) + '</p>' if work.get('authors') else '')
                              + ('<p>' + escape(profile['study_design']) + '</p>' if profile.get('study_design') else '')
                              + '</details>')
                work_marker = 'data-intent-work="' + escape(work['id'], quote=True) + '"'
                title_link = '<a href="' + escape(ref['paper_url'], quote=True) + '">' + escape(work['title']) + '</a>'
                heading = '<h3 ' + work_marker + '>' + title_link + '</h3>' if flat else '<h5>' + title_link + '</h5>'
                available = ''
                if flat and work.get('evidence_status') == 'limited':
                    available = ('<p><strong>Full evidence pending.</strong> '
                                 + escape(work.get('scope') or '') + '</p>')
                evidence.append(block('class="intent-evidence" ' + work_marker, heading
                                + '<p class="meta">' + escape(identity) + '</p>' + available
                                + principal + answer + note_context + resource_links + detail + question_links
                                + '<p class="links">' + links + '</p>'))
            related_sources = ''
            if query.get('related_sources'):
                related_sources = block('class="intent-reviews"', '<p><strong>Related research sources</strong></p>'
                                   + '<ul class="intent-locators">' + ''.join('<li data-intent-related-source="'
                                   + escape(source['id'], quote=True) + '"><a href="'
                                   + escape(source['url'], quote=True) + '">' + escape(source['title'])
                                   + '</a> · ' + escape(source['locator']) + '</li>'
                                   for source in query['related_sources']) + '</ul>')
            query_attributes = ('id="' + escape(anchor + '--' + query['id'], quote=True)
                                + '" data-intent-focused="' + escape(query['id'], quote=True) + '"')
            content = ('<p class="intent-translation" lang="zh">' + escape(query['question_zh']) + '</p>'
                       + context_answer + ''.join(evidence) + related_sources)
            title = escape(query['question'])
            if flat:
                queries.append('<h2 ' + query_attributes + '>' + title + '</h2>' + content)
            else:
                queries.append('<section class="intent-focused" ' + query_attributes + '><h4>'
                               + title + '</h4>' + content + '</section>')
        context_label = ('Original source context:' if any(ref.get('author_note_previews')
                         for query in intent['focused_queries'] for ref in query['work_refs']) else 'Review context:')
        if 'source_context_kind' in intent:
            context_label = _SOURCE_CONTEXT_LABELS[intent['source_context_kind']]
        context = '<p class="intent-reviews"><strong>' + context_label + '</strong> ' + ' · '.join(
            '<a href="' + escape(sources[sid]['url'], quote=True) + '">'
            + escape(sources[sid]['title']) + ' (' + str(sources[sid]['year']) + ')</a>'
            for sid in intent['source_ids']) + '</p>'
        class_name = 'research-topic-content' if flat else 'intent-topic'
        heading_tag = 'h1' if flat else 'h3'
        sections.append('<article class="' + class_name + '" id="' + escape(anchor, quote=True)
                        + '" data-research-intent="' + escape(intent['id'], quote=True) + '"><' + heading_tag + '>'
                        + escape(intent['question']) + '</' + heading_tag + '><p class="intent-translation" lang="zh">'
                        + escape(intent['question_zh']) + '</p>' + ''.join(queries) + context + '</article>')
    if flat:
        return sections[0]
    return ('<section class="intent-layer" id="research-intents" data-intent-layer="1" aria-labelledby="intent-layer-title">'
            + '<h2 id="intent-layer-title">Start with a research question</h2>'
            + '<p>Explore broad research directions, focused questions and source-linked evidence from this research program. '
            + 'Related publications retain their original study identities and DOIs.</p>'
            + (render_intent_navigation(discovery) if include_navigation else '')
            + ''.join(sections) + '</section>')


class _LayerParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids = []
        self.markers = {}

    def handle_starttag(self, tag, attributes):
        for key, value in attributes:
            if key == 'id':
                self.ids.append(value)
            if key.startswith('data-intent-') or key == 'data-research-intent':
                self.markers[key] = self.markers.get(key, 0) + 1


def validate_intent_html(page, discovery, root=None, *, separate_navigation=False):
    """Normal Pages validation includes this source-bound additive contract."""
    expected = render_intent_layer(discovery, include_navigation=not separate_navigation)
    if expected and page.count(expected) != 1:
        raise ValueError('Scientific intent HTML differs from its source-bound navigation')
    if not expected and 'data-intent-layer=' in page:
        raise ValueError('Unexpected scientific intent HTML')
    navigation = render_intent_navigation(discovery)
    if navigation and page.count(navigation) != 1:
        raise ValueError('Scientific intent theme chooser differs from reviewed navigation')
    parsed = _LayerParser()
    parsed.feed(page)
    if len(parsed.ids) != len(set(parsed.ids)):
        raise ValueError('Scientific intent HTML has duplicate IDs')
    intents = discovery.get('intents', [])
    queries = [query for intent in intents for query in intent['focused_queries']]
    refs = [ref for query in queries for ref in query['work_refs']]
    expected_markers = {'data-intent-layer': int(bool(intents)), 'data-research-intent': len(intents),
                        'data-intent-focused': len(queries), 'data-intent-paper': len(refs),
                        'data-intent-question': sum(len(ref['question_ids']) for ref in refs),
                        'data-intent-answer': sum(ref['preview_question_id'] is not None for ref in refs),
                        'data-intent-finding': sum(len(ref.get('finding_previews', [])) for ref in refs),
                        'data-intent-note': sum(len(ref.get('author_note_previews', [])) for ref in refs),
                        'data-intent-context-answer': sum(bool(query.get('context_answer')) for query in queries),
                        'data-intent-related-source': sum(len(query.get('related_sources', [])) for query in queries)}
    if any(parsed.markers.get(key, 0) != count for key, count in expected_markers.items()):
        raise ValueError('Scientific intent HTML reference or answer inventory differs')
    if root is not None:
        works, questions = _lookup(discovery)
        documents = {}
        for ref in refs:
            wid = ref['work_id']
            if wid not in documents:
                document = _LayerParser()
                document.feed((Path(root) / 'papers' / (wid + '.html')).read_text(encoding='utf-8'))
                documents[wid] = document.ids
            urls = [ref['scope_url'], *(questions[qid]['answer_url'] for qid in ref['question_ids'])]
            urls += [finding['evidence_url'] for finding in ref.get('finding_previews', [])]
            if ref['preview_question_id']:
                qa = questions[ref['preview_question_id']]
                findings = {finding['id']: finding for finding in works[wid]['key_findings']}
                urls += [findings[fid]['evidence_url'] for fid in qa['evidence_refs']]
            canonical = urlsplit(works[wid]['paper_url'])
            for url in urls:
                target = urlsplit(url)
                if ((target.scheme, target.netloc, target.path) != (canonical.scheme, canonical.netloc, canonical.path)
                        or (target.fragment and documents[wid].count(target.fragment) != 1)):
                    raise ValueError('Intent evidence or scope anchor is missing or outside its canonical paper')
    return {'broad_intents': len(intents), 'focused_queries': len(queries)}
