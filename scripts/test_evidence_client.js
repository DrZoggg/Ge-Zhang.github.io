'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const crypto = require('node:crypto');
const {createClient,loadLocal,loadLive,fetchDataset,digest,MAX_BYTES} = require('./author_evidence_client.cjs');

async function run() {
  const networkCalls=[];
  const originalFetch=globalThis.fetch;
  globalThis.fetch=(...args)=>{networkCalls.push(args);throw Error('Unexpected network request in local client');};
  const loaded = loadLocal(), catalog = loaded.questions;
  const client = createClient(catalog, loaded.search, loaded.retrieval);
  const selected = [];
  for (const work of catalog.works) {
    for (const f of work.key_findings) selected.push(work.id + '#' + f.id);
  }
  for (const qa of catalog.all_questions) {
    selected.push(qa.id);
    if (qa.source_locator) {
      const [claim] = client.compose([qa.id]).claims;
      assert.deepEqual(claim.locations[0], {kind:'answer', id:qa.id,
        locator:qa.source_locator, evidence_url:qa.answer_url});
      assert.equal(claim.locations.length, qa.evidence_refs.length + 1);
    }
  }
  const missing = structuredClone(catalog);
  const unbound = missing.all_questions.find(q => !q.evidence_refs.length);
  if (unbound) {
    unbound.source_locator = ' ';
    const incomplete = createClient(missing, loaded.search, loaded.retrieval);
    assert.throws(() => incomplete.compose([unbound.id]), /locator/);
  }
  const written = client.compose(selected);
  assert.equal(written.claims.length, selected.length);
  assert.equal(written.references.length, catalog.works.filter(w => w.evidence_status === 'reviewed_v2').length);
  assert.equal(client.verify(selected, written).retention, 1);
  assert.equal(client.verify([], client.compose([])).retention, null);
  for (const c of written.claims) {
    const ref = written.references[c.reference - 1];
    assert.equal(ref.doi, c.doi);
    assert(ref.text.includes('https://doi.org/' + c.doi));
    assert(written.markdown.includes(c.text + ' [' + ref.number + ']'));
    assert(c.locations.length && c.locations.every(f => f.locator && f.evidence_url));
  }
  for (const ref of written.references) {
    const csl = JSON.parse(fs.readFileSync(path.join(__dirname,'..','citations',ref.work_id + '.csl.json'),'utf8'));
    assert.equal(csl.DOI.toLowerCase(), ref.doi);
    assert.equal(csl.PMID || null, ref.pmid);
    assert.equal(csl.PMCID || null, ref.pmcid);
    assert(ref.text.includes(csl.title));
  }
  const both = [selected[0], selected.at(-1), selected[0]];
  const draft = client.compose(both);
  assert.equal(draft.references.length, 2);
  assert.equal(client.verify(both, draft).retained, 3);
  assert.throws(() => client.verify(both, client.compose(both.slice(1))), /differs/);
  assert.deepEqual(draft.claims.map(c => c.reference), [1,2,1]);
  for (const mutate of [
    d => { d.markdown = d.markdown.replace(' [1]', ''); },
    d => { d.markdown = d.markdown.replace(' [1]', ' [2]'); },
    d => { d.claims[0].doi = d.references[1].doi; },
    d => { d.claims[0].locations = []; },
    d => { d.references[0].pmid = '0'; },
    d => { d.references.pop(); },
    d => { d.claims.shift(); },
    d => { d.markdown += ' This extrapolation was not reviewed.'; }
  ]) {
    const changed = structuredClone(draft);
    mutate(changed);
    assert.throws(() => client.verify(both, changed), /differs/);
  }
  assert.throws(() => client.compose(['missing#KF1']), /reviewed/);
  assert.throws(() => client.compose([selected[0].split('#')[0] + '#KF999999']), /finding/);
  console.log('CITATION INTEGRITY PASS', written.claims.length, written.references.length);
  const works = new Map(catalog.works.map(work => [work.id,work]));
  function assertXmlRoute(packet) {
    const primary=packet.primary_sources, routes=primary.reading_routes;
    const api=routes.filter(route=>route.kind==='full_text_xml_api');
    if (!primary.identifiers.pmcid) {assert.deepEqual(api,[]);return;}
    assert.equal(api.length,1);assert.equal(routes.at(-1),api[0]);
    const archive=routes.find(route=>route.kind==='full_text_archive');
    assert(archive);assert.deepEqual(api[0].source_fields,archive.source_fields);
    assert.equal(api[0].provider,'PMC');assert.equal(api[0].availability,'not_checked');
    const url=new URL(api[0].url);
    assert.equal(url.origin,'https://eutils.ncbi.nlm.nih.gov');
    assert.equal(url.pathname,'/entrez/eutils/efetch.fcgi');
    assert.equal(url.username,'');assert.equal(url.password,'');assert.equal(url.hash,'');
    assert.deepEqual([...url.searchParams.keys()].sort(),['db','id','retmode']);
    assert.equal(url.searchParams.get('db'),'pmc');assert.equal(url.searchParams.get('retmode'),'xml');
    assert.equal('PMC'+url.searchParams.get('id'),primary.identifiers.pmcid);
    assert.equal(new URL(archive.url).pathname,`/articles/${primary.identifiers.pmcid}/`);
  }
  assert.equal(catalog.works.length, new Set(catalog.works.map(work=>work.id)).size);
  let nonEncoded = 0;
  for (const question of catalog.all_questions) {
    const packet = client.fetch(question.id), work = works.get(question.work_id);
    assertXmlRoute(packet);
    assert.equal(packet.question,question.question);assert.equal(packet.answer,question.answer);
    assert.deepEqual(packet.available_questions,[]);
    assert.equal(packet.publication.title,work.title);assert.equal(packet.publication.doi,work.doi);
    assert.equal(packet.publication.type,work.type);
    assert.equal(packet.study_type.profile_type,work.profile_type);
    assert.deepEqual(packet.evidence_scope,work.evidence_scope);
    assert.deepEqual(packet.limitations,work.limitations);
    assert.deepEqual(packet.provenance,work.provenance);
    assert.deepEqual(packet.trial_registry_context,work.trial_registry_context);
    assert.deepEqual(packet.study_profile,work.study_profile);
    assert.deepEqual(packet.model_profile,work.model_profile);
    assert.equal(packet.source_pointers.study_profile_source,work.study_profile_source);
    assert.equal(packet.source_pointers.model_profile_source,work.model_profile_source);
    assert.equal(packet.links.answer_url,question.answer_url);
    assert.equal(packet.links.original_doi_url,work.doi_url);
    assert.equal(packet.content_version.answer_sha256,question.answer_sha256);
    assert(packet.content_version.answer_sha256_verified);
    assert.deepEqual(packet.supporting_evidence.map(ref=>ref.id),question.evidence_refs);
    assert(packet.supporting_evidence.every(ref=>typeof ref.source_locator==='string'&&ref.source_locator));
    assert.deepEqual(packet.supporting_evidence,question.evidence_refs.map(id=>work.key_findings.find(ref=>ref.id===id)));
    const order=Object.keys(packet);
    assert(order.indexOf('publication')<order.indexOf('question'));
    assert(order.indexOf('answer')<order.indexOf('supporting_evidence'));
    assert(order.indexOf('supporting_evidence')<order.indexOf('study_profile'));
    assert(order.indexOf('provenance')<order.indexOf('evidence_scope'));
    assert(order.indexOf('source_pointers')<order.indexOf('limitations'));
    if (question.evidence_refs_status==='not_encoded') {
      nonEncoded++;assert.equal(packet.evidence_refs_status,'not_encoded');assert.deepEqual(packet.supporting_evidence,[]);
    }
  }
  assert.equal(nonEncoded,catalog.all_questions.filter(q=>q.evidence_refs_status==='not_encoded').length);
  for (const work of catalog.works) {
    const packet = client.fetch(work.id);
    assertXmlRoute(packet);
    assert.equal(packet.answer,null);assert.equal(packet.question,null);
    assert.deepEqual(packet.available_questions,catalog.all_questions.filter(q=>q.work_id===work.id)
      .map(q=>({id:q.id,question:q.question,answer_url:q.answer_url,evidence_refs_status:q.evidence_refs_status})));
    assert.deepEqual(packet.evidence_scope,work.evidence_scope);
    assert.deepEqual(packet.limitations,work.limitations);
    if (work.evidence_status!=='reviewed_v2') {
      assert.equal(packet.study_profile,null);assert.equal(packet.model_profile,null);
      assert.equal(packet.available_scope,work.scope || null);
      assert.deepEqual(packet.supporting_evidence,[]);
      assert.deepEqual(packet.available_questions,[]);
    }
    if (work.type==='Patent') {
      assert.equal(packet.publication.doi,null);assert.equal(packet.links.original_doi_url,null);
      assert.equal(packet.links.citation_bibtex_url,null);
      assert(packet.evidence_unit.id.startsWith('site_record:'));
    }
  }
  const limitedSource=JSON.parse(fs.readFileSync(path.join(__dirname,'../data/limited_evidence.json'),'utf8')).papers;
  const limitedWorks=catalog.works.filter(work=>work.evidence_status==='limited');
  assert.equal(limitedWorks.length,Object.keys(limitedSource).length);
  assert.equal(limitedWorks.reduce((count,work)=>count+work.author_evidence_note.sections.length,0),
    Object.values(limitedSource).reduce((count,record)=>count+record.sections.length,0));
  for (const work of catalog.works) {
    const packet=client.fetch(work.id);
    if (work.evidence_status!=='limited') {
      assert(!Object.hasOwn(work,'author_evidence_note'));assert(!Object.hasOwn(packet,'author_evidence_note'));
      continue;
    }
    const note=packet.author_evidence_note, source=limitedSource[work.doi];
    assert.deepEqual(note.sections,source.sections);assert.equal(note.reviewed_on,source.reviewed_on);
    assert.deepEqual(note,work.author_evidence_note);assert.equal(packet.answer,null);
    assert.deepEqual(packet.available_questions,[]);assert.deepEqual(packet.work_key_findings,[]);
    assert.equal(packet.publication.type,work.type);assert.equal(packet.publication.evidence_status,'limited');
    assert.deepEqual(packet.limitations,source.limitations);
    assert(Object.keys(packet).indexOf('author_evidence_note')<Object.keys(packet).indexOf('available_scope'));
    const [relative,pointer]=note.source_record.split('#');assert.equal(relative,'data/limited_evidence.json');
    let record={papers:limitedSource};
    for (const token of pointer.slice(1).split('/')) record=record[token.replace(/~1/g,'/').replace(/~0/g,'~')];
    assert.deepEqual(record,source);
    note.sections[0].text='Local packet mutation';
    assert.equal(client.fetch(work.id).author_evidence_note.sections[0].text,source.sections[0].text);
  }
  // An older snapshot's omission is not an empty note or an evidence upgrade.
  const oldSnapshot=structuredClone(catalog);
  for (const work of oldSnapshot.works) delete work.author_evidence_note;
  const oldClient=createClient(oldSnapshot,loaded.search,loaded.retrieval);
  const limitedArticle=limitedWorks.find(work=>work.type==='Article');
  assert(limitedArticle);
  for (const id of [limitedArticle.id,'doi-10-2139-ssrn-4857099']) {
    const packet=client.fetch(id),oldPacket=oldClient.fetch(id);
    assert(packet.author_evidence_note);assert(!Object.hasOwn(oldPacket,'author_evidence_note'));
    delete packet.author_evidence_note;assert.deepEqual(packet,oldPacket);
  }
  const noteCases=[
    note=>{note.source_record='data/limited_evidence.json#/papers/10.0000~1other';},
    note=>{note.reviewed_on='2026-02-30';},
    note=>{note.sections=[];},
    note=>{delete note.sections[0].source_locator;},
    note=>{note.sections[0].source_url='http://example.org/paper';},
    note=>{note.sections[0].source_url='javascript:alert(1)';},
    note=>{note.sections[0].source_url='https://user:password@example.org/paper';},
    note=>{note.sections[0].text='<p>Unapproved markup</p>';},
    note=>{note.extra='Not part of the source record';},
  ];
  for (const mutate of noteCases) {
    const fixture=structuredClone(catalog),work=fixture.works.find(work=>work.id===limitedArticle.id);
    mutate(work.author_evidence_note);
    assert.throws(()=>createClient(fixture,loaded.search),/source-bound author evidence note/);
  }
  for (const role of ['reviewed_v2','patent_record']) {
    const fixture=structuredClone(catalog),work=fixture.works.find(work=>work.evidence_status===role);
    work.author_evidence_note=structuredClone(limitedWorks[0].author_evidence_note);
    assert.throws(()=>createClient(fixture,loaded.search),/source-bound author evidence note/);
  }
  const hyphenated = catalog.works.find(w => w.doi?.includes('-'));
  const incoming = 'https://doi.org/' + hyphenated.doi.replace(/-/gu, '\u2010');
  const [candidate] = client.search(incoming).best_matches;
  assert.equal(client.fetch(candidate.id).publication.doi, hyphenated.doi);
  assert.deepEqual(candidate.doi_match, {input:incoming, canonical:hyphenated.doi,
    rule:'typographic_hyphen', requires_identity_check:true});
  const exact = catalog.all_questions.find(q=>q.work_id==='aihflevel');
  const found=client.search(exact.question);
  assert(found.best_matches.some(hit=>hit.id===exact.id));
  assert.equal(found.query_transmitted_to_source,false);assert.equal(found.natural_discovery_proven,false);
  const worksheet=client.search('compare heart failure model validation cohorts worksheet');
  const resource=worksheet.broader_related.find(hit=>hit.url.endsWith('cardiovascular-prediction-evidence.worksheet.csv'));
  assert.equal(resource.record_kind,'resource');
  assert.equal(resource.doi,null);
  assert.equal(resource.fetch_context_available,false);
  assert(resource.parent_url.endsWith('#model-evaluation-task-workspace'));
  assert(resource.result_context.length);
  const tables=client.search('vascular bioprinting bioinks evidence table csv');
  const ijbTable=tables.broader_related.find(hit=>hit.record_kind==='resource'
    && hit.source_doi==='10.18063/ijb.740' && hit.parent_url.endsWith('doi-10-18063-ijb-740.html'));
  assert(ijbTable);
  assert.equal(ijbTable.id, 'doi-10-18063-ijb-740');
  assert.equal(ijbTable.fetch_context_available, true);
  assert.equal(ijbTable.doi, null);
  assert.deepEqual(client.fetch(ijbTable.id),client.fetch(ijbTable.url));
  // Two questions from Ai2 OpenSciLM (outer whitespace trimmed), CC BY 4.0.
  // https://huggingface.co/datasets/allenai/openscilm_queries
  // https://creativecommons.org/licenses/by/4.0/
  for (const [question, work] of [
    ['How to find differentially expressed proteins in heart failure','olink-dcm'],
    ['What are the challenges for car T cells in solid tumors','time-cart'],
  ]) {
    const results = client.search(question);
    const table = [...results.best_matches, ...results.broader_related]
      .find(hit => hit.url.endsWith('/assets/evidence/' + work + '.csv'));
    assert(table && table.fetch_context_available);
    assert.equal(table.record_kind,'resource');
    assert.equal(table.id,work);
    assert.equal(table.doi,null);
    const packet = client.fetch(table.id);
    assert.equal(packet.publication.doi,table.source_doi);
    assert.equal(packet.links.canonical_paper_url,table.parent_url);
    assert.deepEqual(packet,client.fetch(table.url));
    assert(packet.work_key_findings.length);
  }
  assert.deepEqual(client.fetch(ijbTable.url),client.fetch('doi-10-18063-ijb-740'));
  const jdiTable=loaded.search.documents.find(doc=>doc.source_doi==='10.1111/jdi.70462'
    && doc.url.endsWith('/assets/evidence/doi-10-1111-jdi-70462.csv'));
  assert.deepEqual(client.fetch(jdiTable.url),client.fetch('doi-10-1111-jdi-70462'));
  assert.throws(()=>client.fetch(resource.url),/Unknown stable/);
  assert.throws(()=>client.fetch(ijbTable.url.replace('drgezhang.com','example.org')),/Unknown stable/);
  const conflictingTables=structuredClone(loaded.search);
  conflictingTables.documents.find(doc=>doc.url===ijbTable.url).source_doi=jdiTable.source_doi;
  const conflictingClient=createClient(catalog,conflictingTables);
  assert.throws(()=>conflictingClient.fetch(ijbTable.url),/Unknown stable/);
  const blocked = conflictingClient.search('vascular bioprinting bioinks evidence table csv')
    .broader_related.find(hit=>hit.url===ijbTable.url);
  assert(blocked && !blocked.fetch_context_available);
  assert.equal(blocked.id,null);
  assert.equal(conflictingClient.fetch('doi-10-18063-ijb-740').publication.doi,'10.18063/ijb.740');
  const paraphrase=client.search('What happened after knocking down SYNE1 in CRC cells?');
  assert(paraphrase.broader_related.some(hit=>hit.id==='doi-10-1038-s41698-026-01699-1--qa-6'));
  const partial=client.search('KIF13B KCTD10 KLF4 vascular smooth muscle coveragefixtureunseen');
  assert(partial.broader_related.length > 0);
  assert(partial.broader_related.every(hit=>hit.query_coverage.unmatched_query_terms.includes('coveragefixtureunseen')));
  assert(partial.broader_related.every(hit=>hit.query_coverage.interpretation.includes('do not validate the query premise')));
  assert(found.best_matches.every(hit=>hit.query_coverage===undefined));
  const unrelated=client.search('James Webb exoplanet transit atmosphere methane detection');
  assert.equal(unrelated.best_matches.length,0);assert.equal(unrelated.broader_related.length,0);
  assert.throws(()=>client.fetch('not-a-known-id'),/Unknown stable/);
  assert.throws(()=>client.search(''),/non-empty/);
  const copy=client.fetch(exact.id);copy.limitations.push('Mutation must not persist');
  assert(!client.fetch(exact.id).limitations.includes('Mutation must not persist'));
  const malformed=structuredClone(catalog);malformed.all_questions[0].work_id='missing';
  assert.throws(()=>createClient(malformed,loaded.search),/relationship/);
  const tampered=structuredClone(catalog);tampered.all_questions[0].answer='A tampered answer.';
  assert.throws(()=>createClient(tampered,loaded.search),/hash/);
  const badRef=structuredClone(catalog);badRef.all_questions[0].evidence_refs=['MISSING'];
  assert.throws(()=>createClient(badRef,loaded.search),/evidence/);
  const qaDocIndex=loaded.search.documents.findIndex(doc=>doc.result_kind==='paper'&&doc.category==='Q&A');
  assert(qaDocIndex>=0);
  const mixedText=structuredClone(loaded.search);
  mixedText.documents[qaDocIndex].text+=' A stale export must not be joined.';
  assert.throws(()=>createClient(catalog,mixedText),/do not match/);
  const missingRoute=structuredClone(loaded.search);missingRoute.documents.splice(qaDocIndex,1);
  assert.throws(()=>createClient(catalog,missingRoute),/missing reviewed answer route/);
  const duplicateRoute=structuredClone(loaded.search);duplicateRoute.documents.push(structuredClone(duplicateRoute.documents[qaDocIndex]));
  assert.throws(()=>createClient(catalog,duplicateRoute),/duplicate/);
  const mixedIdentity=structuredClone(loaded.search);mixedIdentity.documents[qaDocIndex].doi='10.0000/wrong';
  assert.throws(()=>createClient(catalog,mixedIdentity),/do not match/);
  const missingProfile=structuredClone(catalog);delete missingProfile.works.find(w=>w.evidence_status==='reviewed_v2').study_profile;
  assert.throws(()=>createClient(missingProfile,loaded.search),/source-bound profile/);
  const staleFinding=structuredClone(catalog);
  staleFinding.works.find(w=>w.id==='aihflevel').key_findings[0].evidence[0].value='0.999';
  assert.throws(()=>createClient(staleFinding,loaded.search),/work context do not match/);
  const staleScope=structuredClone(catalog);
  staleScope.works.find(w=>w.id==='aihflevel').evidence_scope.does_not_establish[0]='A stale limitation';
  assert.throws(()=>createClient(staleScope,loaded.search),/work context do not match/);
  // Denominators and study design are source context, not counts to add up.
  const hf=client.fetch('aihflevel--qa-1');
  assert.equal(hf.study_profile.unique_total_n,1736);
  assert.equal(hf.study_profile.cohorts.find(c=>c.name==='CRCCD Discovery').subset_of,'CRCCD Meta');
  assert.equal(hf.model_profile.final_predictor_count,12);
  assert.equal(hf.model_profile.final_predictors.length,12);
  const plaque=client.fetch('apvs--qa-7');
  assert(plaque.study_profile.counting_note.includes('not combined'));
  assert(plaque.study_profile.scale_metrics.some(row=>row.value.includes('43,964 cells')));
  const sameStudy=client.fetch('aihflevel--qa-3');
  assert.equal(hf.evidence_unit.id,sameStudy.evidence_unit.id);
  const absentRef=client.fetch('aihflevel--qa-6');
  assert.equal(absentRef.evidence_refs_status,'not_encoded');assert.deepEqual(absentRef.supporting_evidence,[]);
  assert.deepEqual(absentRef.model_profile,hf.model_profile);
  // Real identifiers and alternatives come from this same exported work. A
  // route is an available source pointer, not a successful network/body read.
  for (const work of catalog.works) {
    const packet = client.fetch(work.id), primary = packet.primary_sources;
    assert.deepEqual(primary,client.fetch(catalog.all_questions.find(q=>q.work_id===work.id)?.id || work.id).primary_sources);
    for (const route of primary.reading_routes) {
      const url = new URL(route.url);
      assert.equal(url.protocol,'https:');assert.equal(url.username,'');assert.equal(url.password,'');
      assert.equal(route.availability,'not_checked');assert(route.source_fields.length);
    }
    if (primary.identifiers.pmid) assert.equal(packet.links.pubmed_url,`https://pubmed.ncbi.nlm.nih.gov/${primary.identifiers.pmid}/`);
    if (primary.identifiers.pmcid) assert.equal(packet.links.pmc_url,`https://pmc.ncbi.nlm.nih.gov/articles/${primary.identifiers.pmcid}/`);
  }
  const b4=client.fetch('b4galt2');
  assert.equal(b4.links.publisher_url,'https://jitc.bmj.com/content/13/2/e010787');
  assert.deepEqual(b4.primary_sources.identifiers,{pmid:'40010763',pmcid:'PMC11865799',openalex_id:'https://openalex.org/W4407984543',
    semantic_scholar_id:'2acd4d3e51dff57806754cd27bfc0e36ae7d7393'});
  assert.equal(b4.provenance.correction_doi_url,'https://doi.org/10.1136/jitc-2024-010787corr1');
  assert.equal(b4.provenance.correction_pmc_url,'https://pmc.ncbi.nlm.nih.gov/articles/PMC12164647/');
  assert(!b4.primary_sources.reading_routes.some(route=>route.url.includes('PMC12164647')));
  assert.equal(client.fetch('time-cart').links.publisher_url,'https://link.springer.com/article/10.1186/s12943-024-02047-2');
  assert.equal(hf.links.pubmed_url,'https://pubmed.ncbi.nlm.nih.gov/39117613/');
  assert.equal(hf.links.pmc_url,'https://pmc.ncbi.nlm.nih.gov/articles/PMC11310499/');
  let sourceRouteCases=0;
  function routeFixture(overrides) {
    const fixture=structuredClone(catalog),work=fixture.works.find(w=>w.id==='aihflevel');
    delete work.openalex_id; delete work.semantic_scholar_id;
    // These route cases intentionally replace provenance. Clear the optional
    // provenance-bound routes as well, so each case isolates its stated field.
    delete work.publisher_pdf_url; delete work.fulltext_pdf; delete work.fulltext_html;
    Object.assign(work,{pmid:null,pmcid:null,publisher_url:null,provenance:null},overrides);
    const packet=createClient(fixture,loaded.search).fetch('aihflevel--qa-3');sourceRouteCases++;
    assert.equal(packet.publication.doi,hf.publication.doi);
    assert.equal(packet.answer,client.fetch('aihflevel--qa-3').answer);
    assert.deepEqual(packet.evidence_scope,hf.evidence_scope);assert.deepEqual(packet.limitations,hf.limitations);
    assertXmlRoute(packet);
    return packet;
  }
  const noIdentifiers=routeFixture({provenance:[{url:'https://example.org/a-supplement',label:'Source'}]});
  assert.deepEqual(noIdentifiers.primary_sources.identifiers,{pmid:null,pmcid:null});
  assert.deepEqual(noIdentifiers.primary_sources.reading_routes,[]);
  const openalexId='https://openalex.org/W4401424168';
  assert.equal(sameStudy.primary_sources.identifiers.openalex_id,openalexId);
  const indexProvenance=[{openalex_id:openalexId}];
  const missingOpenAlex=routeFixture({provenance:indexProvenance});
  assert.deepEqual(missingOpenAlex.primary_sources,noIdentifiers.primary_sources);
  const nullOpenAlex=routeFixture({openalex_id:null,provenance:indexProvenance});
  assert.deepEqual(nullOpenAlex.primary_sources,noIdentifiers.primary_sources);
  for (const openalex_id of ['',42,`${openalexId}\n`,`${openalexId}?key=secret`,
    'https://openalex.org:443/W4401424168','https://api.openalex.org/works/W4401424168','https://openalex.org/W0']) {
    const badOpenAlex=routeFixture({openalex_id,provenance:indexProvenance});
    assert.deepEqual(badOpenAlex.primary_sources.identifiers,noIdentifiers.primary_sources.identifiers);
    assert.deepEqual(badOpenAlex.primary_sources.reading_routes,[]);
    assert.deepEqual(badOpenAlex.primary_sources.metadata_issues,[{field:'work.openalex_id',reason:'invalid_identifier'}]);
  }
  const listed=routeFixture({provenance:[null,'not a record',{pmid:'39117613',pmcid:'pmc11310499',publisher_url:'https://www.nature.com/articles/s41467-024-50415-9'}]});
  assert.equal(listed.links.pubmed_url,hf.links.pubmed_url);assert.equal(listed.links.pmc_url,hf.links.pmc_url);
  assert(listed.primary_sources.reading_routes.every(route=>route.source_fields.some(field=>field.startsWith('work.provenance[2]'))));
  const conflict=routeFixture({pmid:'39117613',pmcid:'PMC11310499',provenance:{pmid:'40010763'}});
  assert.equal(conflict.primary_sources.identifiers.pmid,null);assert.equal(conflict.links.pubmed_url,null);
  assert.equal(conflict.links.pmc_url,hf.links.pmc_url);
  assert(conflict.primary_sources.metadata_issues.some(issue=>issue.reason==='conflicting_identifiers'));
  const conflictingUrl=routeFixture({pmid:'39117613',pmcid:'PMC11310499',provenance:{pubmed_url:'https://pubmed.ncbi.nlm.nih.gov/40010763/'}});
  assert.equal(conflictingUrl.links.pubmed_url,null);assert.equal(conflictingUrl.links.pmc_url,hf.links.pmc_url);
  const invalid=routeFixture({pmid:'bad/id',pmcid:false,publisher_url:'https://user:secret@example.org/paper',provenance:{pubmed_url:'http://pubmed.ncbi.nlm.nih.gov/39117613/',pmc_url:'https://evil.invalid/articles/PMC11310499/'}});
  assert.deepEqual(invalid.primary_sources.reading_routes,[]);assert.equal(invalid.primary_sources.metadata_issues.length,5);
  assert(!JSON.stringify(invalid.primary_sources.metadata_issues).includes('secret'));
  const invalidTop=routeFixture({pmid:'bad/id',publisher_url:'http://example.org/paper',provenance:{pubmed_url:'https://pubmed.ncbi.nlm.nih.gov/39117613/',publisher_url:'https://www.nature.com/articles/s41467-024-50415-9'}});
  assert.equal(invalidTop.links.pubmed_url,hf.links.pubmed_url);
  assert.equal(invalidTop.links.publisher_url,'https://www.nature.com/articles/s41467-024-50415-9');
  assert.equal(invalidTop.primary_sources.metadata_issues.length,2);
  const fallbackConflict=routeFixture({pmid:'39117613',provenance:[{publisher_url:'https://example.org/one'},{publisher_url:'https://example.org/two'}]});
  assert.equal(fallbackConflict.links.publisher_url,null);assert.equal(fallbackConflict.links.pubmed_url,hf.links.pubmed_url);
  assert(fallbackConflict.primary_sources.metadata_issues.some(issue=>issue.reason==='conflicting_fallback_urls'));
  const preferred=routeFixture({publisher_url:'https://www.nature.com/articles/s41467-024-50415-9',provenance:{publisher_url:'https://doi.org/10.1038/s41467-024-50415-9'}});
  assert.equal(preferred.links.publisher_url,'https://www.nature.com/articles/s41467-024-50415-9');
  const wrongDoi=routeFixture({publisher_url:'https://doi.org/10.0000/wrong'});
  assert.equal(wrongDoi.links.publisher_url,null);assert.equal(wrongDoi.primary_sources.metadata_issues[0].reason,'conflicting_doi_url');
  const badDoi=routeFixture({publisher_url:'https://doi.org/%'});
  assert.equal(badDoi.links.publisher_url,null);assert.equal(badDoi.primary_sources.metadata_issues[0].reason,'invalid_doi_url');
  const resolver=routeFixture({publisher_url:'https://doi.org/10.1038/s41467-024-50415-9'});
  assert.equal(resolver.primary_sources.reading_routes[0].kind,'doi_resolver');
  const misplaced=routeFixture({pmid:39117613,publisher_url:'https://pubmed.ncbi.nlm.nih.gov/39117613/'});
  assert.equal(misplaced.links.pubmed_url,hf.links.pubmed_url);assert.equal(misplaced.links.publisher_url,null);
  assert.equal(misplaced.primary_sources.metadata_issues[0].reason,'database_url_in_publisher_field');
  const pmcConflict=routeFixture({pmcid:'PMC11310499',provenance:{pmcid:'PMC11865799'}});
  assert.equal(pmcConflict.primary_sources.identifiers.pmcid,null);
  assert(pmcConflict.primary_sources.metadata_issues.some(issue=>issue.field==='pmcid'&&issue.reason==='conflicting_identifiers'));
  const pmcUrlConflict=routeFixture({pmcid:'PMC11310499',provenance:{pmc_url:'https://pmc.ncbi.nlm.nih.gov/articles/PMC11865799/'}});
  assert.equal(pmcUrlConflict.primary_sources.identifiers.pmcid,null);
  const pmcUrlOnly=routeFixture({provenance:{pmc_url:'https://pmc.ncbi.nlm.nih.gov/articles/PMC11310499/'}});
  assert.equal(pmcUrlOnly.primary_sources.identifiers.pmcid,'PMC11310499');
  const validFallback=routeFixture({pmcid:'invalid',provenance:{pmcid:'pmc11310499'}});
  assert.equal(validFallback.primary_sources.identifiers.pmcid,'PMC11310499');
  for (const pmcid of ['PMC0','PMC001','PMC-7','11310499','PMC12345678901','PMC11310499?id=other']) {
    const malformed=routeFixture({pmcid});
    assert.equal(malformed.primary_sources.identifiers.pmcid,null);
    assert(malformed.primary_sources.metadata_issues.some(issue=>issue.reason==='invalid_identifier'));
  }
  const unrelatedPmc=routeFixture({references:[{pmcid:'PMC11865799'}],provenance:{correction_pmc_url:'https://pmc.ncbi.nlm.nih.gov/articles/PMC12164647/',url:'https://pmc.ncbi.nlm.nih.gov/articles/PMC11865799/'}});
  assert.equal(unrelatedPmc.primary_sources.identifiers.pmcid,null);
  assert.equal(sourceRouteCases,32);
  const slc=client.fetch('doi-10-1038-s41598-024-80885-2');
  const oaiRoute=slc.primary_sources.reading_routes.find(route=>route.kind==='full_text_xml_oai');
  const pmcOaiUrl='https://pmc.ncbi.nlm.nih.gov/api/oai/v1/mh/?verb=GetRecord&identifier=oai%3Apubmedcentral.nih.gov%3A11680768&metadataPrefix=pmc';
  assert.equal(oaiRoute?.url,pmcOaiUrl);
  assert.equal(oaiRoute.availability,'not_checked');
  assert(oaiRoute.source_fields.includes('work.provenance.pmc_oai_xml_url'));
  const slcCloud=slc.primary_sources.reading_routes.find(route=>route.kind==='full_text_xml_cloud');
  assert.equal(slcCloud?.url,'https://pmc-oa-opendata.s3.amazonaws.com/PMC11680768.1/PMC11680768.1.xml');
  assert.equal(slcCloud.availability,'not_checked');
  assert(slcCloud.source_fields.includes('work.provenance.pmc_cloud_xml_url'));
  assertXmlRoute(slc);
  const oaiSource={url:pmcOaiUrl};
  const testOai=packet=>packet.primary_sources.reading_routes.filter(route=>route.kind==='full_text_xml_oai');
  assert.equal(testOai(routeFixture({pmcid:'PMC11680768',provenance:[oaiSource,oaiSource]})).length,1);
  assert.deepEqual(testOai(routeFixture({provenance:[oaiSource]})),[]);
  assert.deepEqual(testOai(routeFixture({pmcid:'PMC11310499',provenance:[oaiSource]})),[]);
  assert.deepEqual(testOai(routeFixture({pmcid:'PMC11680768',provenance:[oaiSource,{pmcid:'PMC11310499'}]})),[]);
  for (const url of [pmcOaiUrl+'&verb=GetRecord',pmcOaiUrl+'#body',
    pmcOaiUrl.replace('metadataPrefix=pmc','metadataPrefix=pmc_fm'),
    pmcOaiUrl.replace('pmc.ncbi.nlm.nih.gov','pmc.ncbi.nlm.nih.gov.example.org')]) {
    assert.deepEqual(testOai(routeFixture({pmcid:'PMC11680768',provenance:[{url}]})),[]);
  }
  const cloudUrl='https://pmc-oa-opendata.s3.amazonaws.com/PMC11897062.1/PMC11897062.1.xml';
  const supplementUrl='https://pmc-oa-opendata.s3.amazonaws.com/PMC11897062.1/JCMM-29-e70475-s001.docx';
  const cloudSource={url:cloudUrl,format:'Machine-readable full text (JATS XML)'};
  const cloudRoutes=packet=>packet.primary_sources.reading_routes.filter(route=>route.kind==='full_text_xml_cloud');
  const jcmm=client.fetch('doi-10-1111-jcmm-70475');
  assert.deepEqual(jcmm.primary_sources.reading_routes.slice(-3).map(route=>route.kind),[
    'full_text_xml_cloud','full_text_xml_oai','full_text_xml_api']);
  assert.deepEqual(cloudRoutes(jcmm),[{
    provider:'PMC',kind:'full_text_xml_cloud',url:cloudUrl,archive_version:'PMC11897062.1',
    source_fields:['work.provenance.pmc_cloud_xml_url','work.pmcid','work.provenance.pmcid'],availability:'not_checked'}]);
  const jcmmOaiUrl=pmcOaiUrl.replace('11680768','11897062');
  assert.equal(testOai(jcmm)[0].url,jcmmOaiUrl);
  assert.deepEqual(testOai(jcmm)[0].source_fields,['work.provenance.pmc_oai_xml_url','work.pmcid','work.provenance.pmcid']);
  assert.equal(jcmm.provenance.original_xml_url,cloudUrl);
  assert.equal(jcmm.provenance.supplement_url,supplementUrl);
  assert(!jcmm.primary_sources.reading_routes.some(route=>route.url===supplementUrl));
  assert.deepEqual(cloudRoutes(slc),[slcCloud]);
  assert.equal(cloudRoutes(routeFixture({pmcid:'PMC11897062',provenance:[cloudSource,cloudSource]})).length,1);
  for (const fields of [
    {provenance:[cloudSource]},
    {pmcid:'PMC11680768',provenance:[cloudSource]},
    {pmcid:'PMC11897062',provenance:[cloudSource,{pmcid:'PMC11680768'}]},
    {pmcid:'PMC11897062',provenance:[{url:cloudUrl,label:'PMC full text'}]},
  ]) assert.deepEqual(cloudRoutes(routeFixture(fields)),[]);
  for (const url of [
    cloudUrl.replace('/PMC11897062.1.xml','/PMC11897062.2.xml'),
    cloudUrl.replaceAll('PMC11897062.1','PMC11897062.0'),
    cloudUrl.replace('amazonaws.com','amazonaws.com.example.org'),
    cloudUrl.replace('amazonaws.com','amazonaws.com:443'),
    cloudUrl.replace('https:','http:'),
    cloudUrl.replace('.xml','.pdf'),
    supplementUrl,
    cloudUrl.replace('amazonaws.com/','amazonaws.com/other/../'),
    cloudUrl+'?download=1',cloudUrl+'#section',
  ]) {
    const packet=routeFixture({pmcid:'PMC11897062',provenance:[{...cloudSource,url}]});
    assert.deepEqual(cloudRoutes(packet),[]);
  }
  const jdiCloudUrl='https://pmc-oa-opendata.s3.amazonaws.com/PMC13651581.1/PMC13651581.1.xml';
  const jdi=client.fetch('doi-10-1111-jdi-70462');
  assert.deepEqual(cloudRoutes(jdi),[{
    provider:'PMC',kind:'full_text_xml_cloud',url:jdiCloudUrl,archive_version:'PMC13651581.1',
    source_fields:['work.provenance.pmc_cloud_xml_url','work.pmcid','work.provenance.pmcid'],availability:'not_checked'}]);
  assert(jdi.primary_sources.reading_routes.some(route=>route.kind==='full_text_xml_api'));
  assert.equal(jdi.provenance.supporting_material_url,
    'https://pmc-oa-opendata.s3.amazonaws.com/PMC13651581.1/JDI-9999-0-s001.docx');
  const v2Source={pmc_cloud_xml_url:jdiCloudUrl};
  for (const fields of [
    {provenance:{supporting_material_url:jdiCloudUrl}},
    {provenance:[v2Source]},
    {provenance:v2Source,pmcid:'PMC11897062'},
    {provenance:{pmc_cloud_xml_url:jdiCloudUrl+'#methods'}},
  ]) assert.deepEqual(cloudRoutes(routeFixture({pmcid:'PMC13651581',...fields})),[]);
  const limitedCloudFixture=structuredClone(catalog);
  const limitedFixtureId='doi-10-2139-ssrn-5292589';
  const limitedFixtureWork=limitedCloudFixture.works.find(work=>work.id===limitedFixtureId);
  assert.equal(limitedFixtureWork.evidence_status,'limited');
  limitedFixtureWork.pmcid='PMC11897062';
  delete limitedFixtureWork.pmc_url;
  limitedFixtureWork.provenance={pmc_cloud_xml_url:cloudUrl,pmc_oai_xml_url:jcmmOaiUrl};
  const limitedClient=createClient(limitedCloudFixture,loaded.search);
  assert.deepEqual(cloudRoutes(limitedClient.fetch(limitedFixtureId)),[]);
  assert.deepEqual(testOai(limitedClient.fetch(limitedFixtureId)),[]);
  limitedFixtureWork.provenance=[cloudSource,{url:jcmmOaiUrl},{url:supplementUrl}];
  const legacyPacket=createClient(limitedCloudFixture,loaded.search).fetch(limitedFixtureId);
  assert.equal(cloudRoutes(legacyPacket)[0].url,cloudUrl);
  assert.equal(testOai(legacyPacket)[0].url,jcmmOaiUrl);
  assert(!legacyPacket.primary_sources.reading_routes.some(route=>route.url===supplementUrl));
  for (const invalid of [jcmmOaiUrl.replace('11897062','11680768'),jcmmOaiUrl+'#page',
    jcmmOaiUrl.replace('nih.gov','nih.gov.example'),jcmmOaiUrl+'&metadataPrefix=pmc']) {
    assert.deepEqual(testOai(routeFixture({pmcid:'PMC11897062',provenance:{pmc_oai_xml_url:invalid}})),[]);
  }
  assert.equal(testOai(routeFixture({pmcid:'PMC11897062',provenance:{pmc_oai_xml_url:jcmmOaiUrl}}))[0].url,jcmmOaiUrl);
  sourceRouteCases++;
  // An explicit same-work repository PDF is a reading route; an arbitrary
  // provenance link (even one labelled "full text") remains just provenance.
  const repositorySource={url:'https://repository.example.org/paper.pdf',label:'Institutional full text',
    reading_route:{kind:'institutional_repository_pdf',doi:hf.publication.doi,version:'journal_pre_proof'}};
  const repository=routeFixture({provenance:[repositorySource]});
  assert.deepEqual(repository.primary_sources.reading_routes,[{
    provider:'Institutional repository',kind:'institutional_repository_pdf',url:repositorySource.url,
    doi:hf.publication.doi,version:'journal_pre_proof',
    source_fields:['work.provenance[0].url','work.provenance[0].reading_route'],availability:'not_checked'}]);
  assert.equal(repository.links.publisher_url,null);
  const repositoryAndPmc=routeFixture({pmcid:'PMC11310499',provenance:[repositorySource]});
  assert.equal(repositoryAndPmc.primary_sources.reading_routes.at(-1).kind,'full_text_xml_api');
  assert.equal(repositoryAndPmc.primary_sources.reading_routes.filter(route=>route.kind==='institutional_repository_pdf').length,1);
  const untyped=routeFixture({provenance:[{url:repositorySource.url,label:'Publisher full text'}]});
  assert.deepEqual(untyped.primary_sources.reading_routes,[]);
  for (const changed of [
    {reading_route:{...repositorySource.reading_route,doi:'10.0000/another-work'}},
    {reading_route:{...repositorySource.reading_route,doi:''}},
    {reading_route:{...repositorySource.reading_route,version:'latest'}},
    {reading_route:{...repositorySource.reading_route,kind:'metadata'}},
    {reading_route:null},
    {url:'https://api.crossref.org/works/' + hf.publication.doi},
    {url:'file:///private/author-copy.pdf'},
    {url:'http://repository.example.org/paper.pdf'},
    {url:'https://user:secret@repository.example.org/paper.pdf'},
    {url:'https://repository.example.org/paper.pdf?token=secret'},
  ]) {
    const invalidRepository=routeFixture({provenance:[{...repositorySource,...changed}]});
    assert.deepEqual(invalidRepository.primary_sources.reading_routes,[]);
    assert.equal(invalidRepository.primary_sources.metadata_issues[0].reason,'invalid_same_work_repository_route');
    assert(!JSON.stringify(invalidRepository.primary_sources.metadata_issues).includes('secret'));
  }
  const cardiacId='doi-10-1097-re9-0000000000000037';
  const cardiac=client.fetch(cardiacId);
  const accepted=catalog.works.find(work=>work.id===cardiacId).fulltext_pdf;
  assert.equal(cardiac.primary_sources.reading_routes[0].provider,'Publisher');
  assert.equal(cardiac.primary_sources.reading_routes[0].url,cardiac.links.publisher_url);
  assert.deepEqual(cardiac.primary_sources.reading_routes[1],{
    provider:'Author site',kind:'licensed_accepted_manuscript_pdf',
    url:'https://drgezhang.com/papers/doi-10-1097-re9-0000000000000037.pdf',
    doi:cardiac.publication.doi,version:'accepted_manuscript',
    license_url:'https://creativecommons.org/licenses/by/4.0/',
    sha256:'9cf98783d861852e896eb58b1d2e1a6d55761248b2161ddd5ee58c753eea7511',
    source_fields:['work.fulltext_pdf','work.paper_url','work.doi_url'],availability:'not_checked',
  });
  const rendition = works.get(cardiacId).fulltext_html;
  assert.equal(cardiac.primary_sources.reading_routes.length,3);
  assert.deepEqual(cardiac.primary_sources.reading_routes[2],{
    provider:'Author site',kind:'licensed_accepted_manuscript_html',
    url:'https://drgezhang.com/assets/fulltext/re9-0000000000000037-aam.html',
    doi:cardiac.publication.doi,version:accepted.version,license_url:accepted.license_url,
    sha256:rendition.sha256,source_pdf_url:accepted.url,source_pdf_sha256:accepted.sha256,
    source_fields:['work.fulltext_html','work.fulltext_pdf','work.paper_url','work.doi_url'],availability:'not_checked',
  });
  const renditionPath = new URL(rendition.url).pathname.slice(1);
  const renditionBytes = fs.readFileSync(path.join(__dirname, '..', renditionPath));
  assert.equal(crypto.createHash('sha256').update(renditionBytes).digest('hex'),rendition.sha256);
  for (const change of [
    {doi:'10.1002/ctm2.70900'}, {version:'version_of_record'}, {license_url:'https://example.org/'},
    {source_pdf_url:rendition.url}, {source_pdf_sha256:'0'.repeat(64)},
    {sha256:'invalid'}, {url:rendition.url + '#page-1'},
  ]) {
    const invalid = structuredClone(catalog);
    Object.assign(invalid.works.find(work => work.id === cardiacId).fulltext_html, change);
    const primary = createClient(invalid, loaded.search).fetch(cardiacId).primary_sources;
    assert.deepEqual(primary.reading_routes,cardiac.primary_sources.reading_routes.slice(0,2));
    assert(primary.metadata_issues.some(issue => issue.reason === 'invalid_bound_manuscript_text_route'));
  }
  const wrongManuscript=routeFixture({fulltext_pdf:accepted});
  assert.deepEqual(wrongManuscript.primary_sources.reading_routes,[]);
  assert.equal(wrongManuscript.primary_sources.metadata_issues[0].reason,'invalid_same_work_licensed_accepted_manuscript');
  const wrongLicense=structuredClone(catalog);
  wrongLicense.works.find(work=>work.id===cardiacId).fulltext_pdf.license_url='https://example.org/license';
  const unlicensed=createClient(wrongLicense,loaded.search).fetch(cardiacId);
  assert.deepEqual(unlicensed.primary_sources.reading_routes,cardiac.primary_sources.reading_routes.slice(0,1));
  assert(unlicensed.primary_sources.metadata_issues.some(issue=>issue.reason==='invalid_same_work_licensed_accepted_manuscript'));
  const ctmId = 'doi-10-1002-ctm2-70900';
  const ctm = client.fetch(ctmId);
  const ctmRoutes = ctm.primary_sources.reading_routes;
  const vor = ctmRoutes.find(route => route.kind === 'licensed_version_of_record_pdf');
  assert.deepEqual(vor, {
    provider:'Author site',kind:'licensed_version_of_record_pdf',
    url:'https://drgezhang.com/papers/doi-10-1002-ctm2-70900.pdf',
    doi:'10.1002/ctm2.70900',version:'version_of_record',
    license_url:'https://creativecommons.org/licenses/by/4.0/',
    sha256:'9d689d55465340f13018aea57e1a89002ed11729091a7021e77df050cb4bd998',
    source_url:'https://drgezhang.com/assets/fulltext/ctm2-70900.pdf',
    source_fields:['work.fulltext_pdf','work.paper_url','work.doi_url'],availability:'not_checked',
  });
  assert(!ctmRoutes.some(route => route.kind === 'licensed_accepted_manuscript_pdf'));
  assertXmlRoute(ctm);
  for (const url of [vor.url, vor.source_url]) {
    const bytes = fs.readFileSync(path.join(__dirname, '..', new URL(url).pathname.slice(1)));
    assert.equal(bytes.subarray(0, 5).toString('ascii'), '%PDF-');
    assert.equal(crypto.createHash('sha256').update(bytes).digest('hex'), vor.sha256);
  }
  for (const invalid of [
    {version:'unknown'}, {license_url:'https://example.org/license'},
    {url:accepted.url},
  ]) {
    const unsafe = structuredClone(catalog);
    Object.assign(unsafe.works.find(work => work.id === ctmId).fulltext_pdf, invalid);
    const primary = createClient(unsafe, loaded.search).fetch(ctmId).primary_sources;
    assert.deepEqual(primary.reading_routes, ctmRoutes.filter(route => route !== vor));
    assert(primary.metadata_issues.some(issue => issue.reason === 'invalid_same_work_licensed_pdf'));
  }
  // Graph results can omit DOI, and list positions can vary between providers.
  for (const work of catalog.works) {
    const s2 = work.semantic_scholar_id, oa = work.openalex_id;
    for (const key of [
      ...(s2 ? [s2, 'https://www.semanticscholar.org/paper/' + s2, 'http://www.semanticscholar.org/paper/' + s2] : []),
      ...(oa ? [oa, oa.split('/').pop()] : []),
      ...(work.pmid ? ['pmid:' + work.pmid, 'https://pubmed.ncbi.nlm.nih.gov/' + work.pmid,
        'https://pubmed.ncbi.nlm.nih.gov/' + work.pmid + '/'] : []),
      ...(work.pmcid ? ['pmcid:' + work.pmcid, work.pmcid,
        'https://pmc.ncbi.nlm.nih.gov/articles/' + work.pmcid,
        'https://pmc.ncbi.nlm.nih.gov/articles/' + work.pmcid + '/',
        'https://www.ncbi.nlm.nih.gov/pmc/articles/' + work.pmcid.slice(3)] : []),
    ]) {
      const packet = client.fetch(key);
      assert.equal(packet.work_id, work.id);
      assert.equal(packet.publication.doi, work.doi);
      assert.deepEqual(packet.publication.authors, work.authors);
    }
  }
  const crId = 'doi-10-1097-re9-0000000000000037';
  const cr = works.get(crId), crPacket = client.fetch(crId);
  for (const key of [cr.doi, `doi:${cr.doi}`, cr.doi_url,
    'https://doi.org/10.1097/RE9.0000000000000037', 'https://dx.doi.org/10.1097%2Fre9.0000000000000037']) {
    assert.deepEqual(client.fetch(key), crPacket);
  }
  for (const key of ['https://example.org/' + cr.doi, cr.doi_url + '?q=1', cr.doi_url + '#page',
    'https://doi.org/%QQ', cr.doi + ' ', '10.1056/nejmc2518964',
    '10.1002/ctm2-70900', '10.2139/ssrn.5292589']) {
    assert.throws(() => client.fetch(key), /Unknown stable/);
  }
  const duplicateDoi = structuredClone(catalog);
  const duplicated = duplicateDoi.works.find(w => w.type === 'Preprint');
  delete duplicated.author_evidence_note;
  Object.assign(duplicated, {doi:cr.doi.toUpperCase(),doi_url:cr.doi_url});
  const doiCollision = createClient(duplicateDoi, loaded.search);
  assert.throws(() => doiCollision.fetch(cr.doi), /Unknown stable/);
  assert.equal(doiCollision.fetch(crId).publication.doi, cr.doi);
  const inconsistentDoi = structuredClone(catalog);
  const inconsistentArticle = inconsistentDoi.works.find(w => w.id === crId);
  for (const fields of [
    {doi_url:'https://doi.org/10.1000/unrelated'},
    {doi_url:cr.doi},
    {doi_url:cr.doi_url,provenance:[{doi_url:'https://doi.org/10.1000/unrelated'}]},
  ]) {
    Object.assign(inconsistentArticle, fields);
    assert.throws(() => createClient(inconsistentDoi, loaded.search).fetch(cr.doi), /Unknown stable/);
  }
  const cviaId = 'doi-10-15212-cvia-2024-0023';
  const cvia = works.get(cviaId), s2Id = '6048b64d39131b59b78315c0d39227fcdb0c445d';
  assert.deepEqual(client.fetch(s2Id),client.fetch(cviaId));
  assert.deepEqual(client.fetch('W4394787832'),client.fetch(cviaId));
  for (const key of [s2Id + ' ', s2Id.toUpperCase(), 'https://example.org/paper/' + s2Id,
    'https://www.semanticscholar.org/paper/' + s2Id + '?q=1', 'W04394787832', 'W4394787832#ref',
    // Other signed correspondence and the reply share this letter's DOI.
    'W7133488087', '0e388291ddc5efdcbd2b1c343459b2e8380089d4']) {
    assert.throws(() => client.fetch(key), /Unknown stable/);
  }
  const ambiguous = structuredClone(catalog);
  Object.assign(ambiguous.works.find(w => w.id === 'aihflevel'),
    {semantic_scholar_id:s2Id,openalex_id:cvia.openalex_id});
  const mixed = createClient(ambiguous,loaded.search);
  for (const key of [s2Id,'W4394787832']) assert.throws(() => mixed.fetch(key), /Unknown stable/);
  assert.equal(mixed.fetch(cviaId).publication.doi, cvia.doi);
  assert.equal(routeFixture({semantic_scholar_id:'bad'}).primary_sources.metadata_issues[0].field,
    'work.semantic_scholar_id');
  assert.deepEqual(client.fetch('pmcid:PMC11310499'), client.fetch('aihflevel'));
  assert.equal(client.fetch('pmid:41780015').publication.doi, '10.1056/nejmc2518964');
  for (const key of ['pmid:41780014', 'https://pubmed.ncbi.nlm.nih.gov/41780014',
    'pmid:41780016', 'pmid:41780017', '39117613', 'pmid:039117613', 'pmid:39117613 ',
    'pmcid:11310499', 'pmcid:PMC11310499.1', 'pmid:PMC11310499', 'pmcid:PMC011310499',
    'https://pubmed.ncbi.nlm.nih.gov/39117613/?x=1',
    'https://pmc.ncbi.nlm.nih.gov/articles/PMC11310499/#ref',
    'https://pmc.ncbi.nlm.nih.gov.example.org/articles/PMC11310499/']) {
    assert.throws(() => client.fetch(key), /Unknown stable/);
  }
  // An identifier disagreement affects only the disputed namespace.
  const contested = structuredClone(catalog);
  const disputed = contested.works.find(w => w.id === 'aihflevel');
  disputed.provenance = {pmid:'9999999999'};
  const conflictingPmid = createClient(contested,loaded.search);
  for (const key of ['pmid:39117613','pmid:9999999999']) {
    assert.throws(() => conflictingPmid.fetch(key), /Unknown stable/);
  }
  assert.equal(conflictingPmid.fetch('PMC11310499').work_id, disputed.id);
  disputed.provenance = null;
  const duplicate = contested.works.find(w => w.id === cviaId);
  Object.assign(duplicate,{pmid:disputed.pmid,pmcid:disputed.pmcid,provenance:null});
  const collision = createClient(contested,loaded.search);
  for (const key of ['pmid:39117613','pmcid:PMC11310499','https://pubmed.ncbi.nlm.nih.gov/39117613',
    'https://www.ncbi.nlm.nih.gov/pmc/articles/11310499']) {
    assert.throws(() => collision.fetch(key), /Unknown stable/);
  }
  assert.equal(collision.fetch(disputed.id).work_id, disputed.id);
  const publisherPdfCases = [
    ['doi-10-1016-j-jma-2023-05-007',
      'https://wqketang.cn-beijing.oss.aliyuncs.com/office/journal_prod/2025-12-23/53fd6da7-88bb-49ac-b1f6-23e9feb00d85.pdf',
      'formal_pdf_url','https://creativecommons.org/licenses/by-nc-nd/4.0/'],
    ['doi-10-18063-ijb-740',
      'https://article.accscience.com/journal/IJB/9/4/ijb_740/ijb_740.pdf',
      'formal_pdf_url','https://creativecommons.org/licenses/by-nc/4.0/'],
    ['doi-10-3980-j-issn-1672-5123-2020-12-13',
      'https://gjyk.ijournals.cn/gjykcn/article/pdf/202012013','publisher_pdf_url',undefined],
    [cviaId,
      'https://www.scienceopen.com/document_file/3a9f8227-43e7-4923-ad30-2636c91cca88/ScienceOpen/CVIA.2024.0023.pdf',
      'publisher_pdf_url','https://creativecommons.org/licenses/by-nc/4.0/','publisher_pdf_license'],
  ];
  const publisherPdfs = packet => packet.primary_sources.reading_routes
    .filter(route => route.kind === 'publisher_version_of_record_pdf');
  const registered = catalog.works.filter(work => work.fulltext_pdf || work.fulltext_text);
  for (const work of catalog.works) {
    const {reading_routes,metadata_issues} = client.fetch(work.id).primary_sources;
    assert.deepEqual(metadata_issues.filter(i => /pdf|fulltext/.test(i.field)), [], work.id);
    for (const f of [work.fulltext_pdf, work.fulltext_text, work.fulltext_html].filter(Boolean)) {
      const matches = reading_routes.filter(r => r.url === f.url);
      assert.equal(matches.length, 1, work.id);
      const [route] = matches;
      assert.equal(route.sha256, f.sha256);
      assert.equal(route.doi, work.doi);
      assert.equal(route.file_license_url || route.license_url, f.license_url);
      assert.equal(route.version, route.kind === 'licensed_accepted_manuscript_pdf' ? 'accepted_manuscript' : f.version);
    }
  }
  assert(registered.length >= 11);
  const broken = structuredClone(catalog);
  const brokenById = new Map(broken.works.map(w => [w.id,w]));
  const changed = [];
  function corrupt(id, change, field='fulltext_pdf') {
    const rec = brokenById.get(id);
    changed.push([id, rec[field].url]);
    Object.assign(rec[field],change);
  }
  corrupt('olink-dcm', {source_url:'https://example.org/not-archive.xml'});
  corrupt('doi-10-1016-j-isci-2025-114320',works.get('olink-dcm').fulltext_pdf);
  corrupt('doi-10-1038-s41698-026-01699-1',{version:'version_of_record'});
  corrupt('doi-10-71321-fy14v342',{source_url:'https://example.org/article'});
  corrupt('doi-10-1177-00368504261499186',{license_url:'https://creativecommons.org/licenses/by/4.0/'});
  corrupt('doi-10-1016-j-medd-2026-100004',{doi:'10.1000/wrong'},'fulltext_text');
  corrupt(cardiacId,{version:'version_of_record'});
  const corruptClient = createClient(broken, loaded.search);
  for (const [key,url] of changed) {
    const primary = corruptClient.fetch(key).primary_sources;
    assert(!primary.reading_routes.some(r => r.url === url || r.sha256), key);
    assert(primary.metadata_issues.some(i=>i.field.startsWith('work.fulltext_')),key);
  }
  const licenses = structuredClone(catalog);
  for (const key of ['olink-dcm',publisherPdfCases[0][0]]) {
    licenses.works.find(w=>w.id===key).fulltext_pdf.license_url='https://creativecommons.org/licenses/by/4.0/';
  }
  const licenseCheck = createClient(licenses,loaded.search);
  for (const key of ['olink-dcm',publisherPdfCases[0][0]]) {
    const primary = licenseCheck.fetch(key).primary_sources;
    assert(!primary.reading_routes.some(r=>r.sha256));
    assert(primary.metadata_issues.some(i=>i.field==='work.fulltext_pdf'));
  }
  for (const [id, url, field, licenseUrl, notice = 'license'] of publisherPdfCases) {
    const packet = client.fetch(id), work = works.get(id);
    const [route] = publisherPdfs(packet);
    assert.equal(publisherPdfs(packet).length, 1);
    assert.equal(work.publisher_pdf_url, url);
    assert.deepEqual(route, {
      provider:'Publisher',kind:'publisher_version_of_record_pdf',url,doi:work.doi,
      ...(work.fulltext_pdf ? {sha256:work.fulltext_pdf.sha256,file_license_url:work.fulltext_pdf.license_url} : {}),
      ...(work.provenance.publisher_pdf_sha256 ? {sha256:work.provenance.publisher_pdf_sha256} : {}),
      version:'version_of_record',version_context:work.provenance.version_of_record,license:work.provenance[notice],
      ...(licenseUrl ? {license_url:licenseUrl} : {}),
      source_fields:['work.publisher_pdf_url','work.provenance.' + field,'work.provenance.doi_url',
        'work.provenance.version_of_record','work.provenance.' + notice,
        ...(licenseUrl ? ['work.provenance.' + notice + '_url'] : []),
        ...(work.provenance.publisher_pdf_sha256 ? ['work.provenance.publisher_pdf_sha256'] : []),
        ...(work.fulltext_pdf ? ['work.fulltext_pdf'] : [])],
      availability:'not_checked',
    });
    const routes = packet.primary_sources.reading_routes;
    assert.equal(routes[routes.indexOf(route) - 1].kind, 'publisher_source');
    assertXmlRoute(packet);
  }
  assert.match(works.get(publisherPdfCases[2][0]).provenance.license, /No article-level open redistribution licence/);
  const publisherPdfIds = new Set(catalog.works.filter(work => publisherPdfs(client.fetch(work.id)).length)
    .map(work => work.id));
  assert.deepEqual(publisherPdfIds, new Set(publisherPdfCases.map(([id]) => id)));
  const publisherFixture = structuredClone(catalog);
  const [jmaId, ijbId, rpeId] = publisherPdfCases.map(([id]) => id);
  const rpeDigestFixture = structuredClone(catalog);
  rpeDigestFixture.works.find(work => work.id === rpeId).provenance.publisher_pdf_sha256 = 'malformed';
  const invalidDigest = createClient(rpeDigestFixture, loaded.search).fetch(rpeId);
  assert.equal(publisherPdfs(invalidDigest)[0].sha256, undefined);
  assert(invalidDigest.primary_sources.metadata_issues.some(issue =>
    issue.reason === 'invalid_publisher_pdf_digest'));
  const fixtureWorks = new Map(publisherFixture.works.map(work => [work.id, work]));
  fixtureWorks.get(jmaId).provenance.doi_url = works.get(ijbId).doi_url;
  fixtureWorks.get(ijbId).publisher_pdf_url = works.get(rpeId).publisher_pdf_url;
  delete fixtureWorks.get(rpeId).publisher_pdf_url;
  assert.equal(cvia.provenance.license_url,'https://creativecommons.org/licenses/by/4.0/');
  assert.match(publisherPdfs(client.fetch(s2Id))[0].license,/NonCommercial/);
  delete fixtureWorks.get(cviaId).provenance.publisher_pdf_license_url;
  const publisherFixtureClient = createClient(publisherFixture, loaded.search);
  for (const [id] of publisherPdfCases) {
    const primary = publisherFixtureClient.fetch(id).primary_sources;
    assert.deepEqual(primary.reading_routes, client.fetch(id).primary_sources.reading_routes
      .filter(route => route.kind !== 'publisher_version_of_record_pdf'));
    assert.equal(primary.metadata_issues.some(issue => issue.reason === 'invalid_same_work_publisher_pdf_route'),
      id !== rpeId);
  }
  const genes=client.fetch('doi-10-1016-j-gendis-2026-102480');
  assert.equal(genes.primary_sources.identifiers.openalex_id,'https://openalex.org/W7213554484');
  const geneRoutes=genes.primary_sources.reading_routes;
  const genePdf='https://orca.cardiff.ac.uk/id/eprint/189812/1/1-s2.0-S2352304226004526-main.pdf';
  assert.equal(geneRoutes.length,2);
  assert.equal(geneRoutes[0].kind,'publisher_source');
  assert.equal(genes.provenance.original_preproof_url,genePdf);
  assert.deepEqual(geneRoutes[1],{
    provider:'Institutional repository',kind:'institutional_repository_pdf',url:genePdf,
    doi:'10.1016/j.gendis.2026.102480',version:'journal_pre_proof',
    source_fields:['work.provenance.original_preproof_url','work.provenance.doi_url'],
    availability:'not_checked',
  });
  assert.equal(genes.answer,null);
  assert.equal(genes.available_questions.length,8);
  assert.equal(genes.publication.evidence_status,'reviewed_v2');
  assert.equal(genes.links.publisher_url,'https://www.sciencedirect.com/science/article/pii/S2352304226004526');
  const reviewedRepository={original_preproof_url:repositorySource.url,doi_url:'https://doi.org/'+hf.publication.doi};
  for (const changed of [
    {doi_url:'https://doi.org/10.0000/another-work'},
    {doi_url:null},
    {original_preproof_url:repositorySource.url+'?token=secret'},
    {original_preproof_url:repositorySource.url+'#page=2'},
    {original_preproof_url:'https://user:secret@repository.example.org/paper.pdf'},
    {original_preproof_url:'https://repository.example.org/paper.txt'},
  ]) {
    const invalidRepository=routeFixture({provenance:{...reviewedRepository,...changed}});
    assert.deepEqual(invalidRepository.primary_sources.reading_routes,[]);
    assert.equal(invalidRepository.primary_sources.metadata_issues[0].reason,'invalid_same_work_repository_route');
    assert(!JSON.stringify(invalidRepository.primary_sources.metadata_issues).includes('secret'));
  }
  const limitedPreproofFixture=structuredClone(catalog);
  const limitedPreproofWork=limitedPreproofFixture.works.find(work=>work.id===limitedFixtureId);
  limitedPreproofWork.provenance={...reviewedRepository,doi_url:limitedPreproofWork.doi_url};
  assert(!createClient(limitedPreproofFixture,loaded.search).fetch(limitedFixtureId)
    .primary_sources.reading_routes.some(route=>route.kind==='institutional_repository_pdf'));
  assert(!client.fetch('doi-10-1016-j-colsurfb-2026-116261').primary_sources.reading_routes
    .some(route=>route.kind==='institutional_repository_pdf'));
  const rap=client.fetch('doi-10-1200-po-24-00089--qa-5');
  const authorCopyKey='researchgate_author_shared_copy_url';
  assert.deepEqual(rap.primary_sources.reading_routes.filter(route=>route.kind==='author_shared_copy'),[
    {provider:'ResearchGate',kind:'author_shared_copy',url:rap.provenance[authorCopyKey],
      doi:'10.1200/po.24.00089',source_fields:[`work.provenance.${authorCopyKey}`,'work.provenance.doi_url'],
      availability:'not_checked'},
  ]);
  assert.equal(rap.links.publisher_url,'https://ascopubs.org/doi/10.1200/PO.24.00089');
  const rep=client.fetch('doi-10-1007-s11426-026-3629-x');
  assert(rep.primary_sources.reading_routes.some(route=>route.kind==='author_shared_copy'
    && route.doi===rep.publication.doi && route.url===rep.provenance[authorCopyKey]));
  const organoid=client.fetch('doi-10-1016-j-cbi-2025-111421');
  assert(organoid.provenance.source_record_url.includes('researchgate.net'));
  assert(!organoid.primary_sources.reading_routes.some(route=>route.kind==='author_shared_copy'));
  const shared={doi_url:hf.links.original_doi_url,[authorCopyKey]:'https://www.researchgate.net/publication/123_Example'};
  assert.equal(routeFixture({provenance:[shared,shared]}).primary_sources.reading_routes.length,1);
  for (const invalid of [
    {doi_url:null}, {doi_url:'https://doi.org/10.0000/wrong'},
    {[authorCopyKey]:'https://www.researchgate.net.example.org/publication/123'},
    {[authorCopyKey]:'https://user:secret@www.researchgate.net/publication/123'},
    {[authorCopyKey]:'https://www.researchgate.net:8080/publication/123'},
    {[authorCopyKey]:'https://www.researchgate.net/publication/123?ref=other'},
    {[authorCopyKey]:'https://www.researchgate.net/publication/123/links/download.pdf'},
  ]) {
    const rejected=routeFixture({provenance:{...shared,...invalid}});
    assert.deepEqual(rejected.primary_sources.reading_routes,[]);
    assert.equal(rejected.primary_sources.metadata_issues[0].reason,'invalid_same_work_author_shared_route');
    assert(!JSON.stringify(rejected.primary_sources.metadata_issues).includes('secret'));
  }
  assert.equal(digest('{\r\n}'),digest('{\n}'));
  const calls=[];
  const fake=async(url,options)=>{
    calls.push({url,options});
    const data=url.endsWith('research/questions.json')?catalog:loaded.search;
    const response=new Response(JSON.stringify(data),{headers:{'content-type':'application/json; charset=utf-8',etag:'"fixture"'}});
    Object.defineProperty(response,'url',{value:url});return response;
  };
  const live=await loadLive(fake);assert.equal(calls.length,2);
  assert(calls.every(call=>call.url.startsWith('https://drgezhang.com/')&&!new URL(call.url).search));
  assert(calls.every(call=>call.options.redirect==='error'&&call.options.signal));
  assert.equal(live.retrieval.mode,'public_https');
  const liveClient=createClient(live.questions,live.search,live.retrieval);
  assert.equal(liveClient.fetch(exact.id).answer,exact.answer);
  assert.deepEqual(liveClient.fetch(genes.id).primary_sources,genes.primary_sources);
  assert.equal(calls.length,2);
  await assert.rejects(()=>fetchDataset('../secret',fake),/fixed public/);
  await assert.rejects(()=>fetchDataset('research/questions.json',async()=>({ok:false,status:429})),/HTTP 429/);
  const wrongOrigin=async()=>{const response=new Response('{}',{headers:{'content-type':'application/json'}});Object.defineProperty(response,'url',{value:'https://other.invalid/questions.json'});return response;};
  await assert.rejects(()=>fetchDataset('research/questions.json',wrongOrigin),/Unexpected/);
  const badType=async(url)=>{const response=new Response('{}',{headers:{'content-type':'text/html'}});Object.defineProperty(response,'url',{value:url});return response;};
  await assert.rejects(()=>fetchDataset('research/questions.json',badType),/not JSON/);
  const tooLarge=async(url)=>{const response=new Response(new Uint8Array(MAX_BYTES+1),{headers:{'content-type':'application/json'}});Object.defineProperty(response,'url',{value:url});return response;};
  await assert.rejects(()=>fetchDataset('research/questions.json',tooLarge),/exceeds/);
  const recoveryCases=[];
  async function recoveryCase(name, check) { await check(); recoveryCases.push(name); }
  function responseAt(url, body='{}', status=200, headers={}) {
    const response=new Response(body,{status,headers:{'content-type':'application/json',...headers}});
    Object.defineProperty(response,'url',{value:url});return response;
  }
  function sequence(steps) {
    const calls=[];
    return {calls,fetch:async(url,options)=>{
      calls.push({url,options});
      assert(calls.length<=steps.length,'Recovery requested an unplanned extra response');
      return steps[calls.length-1](url,options);
    }};
  }
  const unavailable=(url,headers={})=>responseAt(url,'{"error":"temporarily unavailable"}',503,{'retry-after':'0',...headers});
  await recoveryCase('503-then200 retains exact evidence and records only recovered dataset',async()=>{
    const byPath=new Map(),calls=[];
    const fetch=async(url,options)=>{
      const attempt=(byPath.get(url)||0)+1;byPath.set(url,attempt);calls.push({url,options});
      if(url.endsWith('assets/evidence-search.json')&&attempt===1)return unavailable(url);
      return responseAt(url,JSON.stringify(url.endsWith('research/questions.json')?catalog:loaded.search));
    };
    const recovered=await loadLive(fetch),packet=createClient(recovered.questions,recovered.search,recovered.retrieval).fetch(exact.id);
    const baseline=client.fetch(exact.id);delete baseline.content_version;delete packet.content_version;
    assert.deepEqual(packet,baseline);assert.equal(calls.length,3);
    const retried=calls.filter(row=>row.url.endsWith('assets/evidence-search.json'));
    assert.strictEqual(retried[0].options.signal,retried[1].options.signal);
    assert.strictEqual(retried[0].options,retried[1].options);
    assert.deepEqual(retried[0].options.headers,{Accept:'application/json'});
    assert.equal(retried[0].options.redirect,'error');
    assert(!Object.hasOwn(recovered.retrieval.datasets.questions,'recovery'));
    assert.deepEqual(recovered.retrieval.datasets.search.recovery,
      {attempts:2,initial_http_status:503,delay_ms:0,retry_after:'0'});
  });
  await recoveryCase('first successful response keeps old metadata shape and one request',async()=>{
    const fixture=sequence([url=>responseAt(url,'{"same":true}')]);
    const result=await fetchDataset('research/questions.json',fixture.fetch);
    assert.equal(fixture.calls.length,1);assert.deepEqual(result.value,{same:true});
    assert.deepEqual(Object.keys(result.metadata).sort(),
      ['source','sha256_lf','mode','etag','last_modified','http_status'].sort());
    assert.equal(result.metadata.sha256_lf,digest('{"same":true}'));
  });
  await recoveryCase('missing Retry-After uses fixed small delay and releases first body',async()=>{
    let first;const fixture=sequence([url=>(first=responseAt(url,'Temporary service outage',503,{'content-type':'text/plain'})),url=>responseAt(url,'{"ready":true}')]);
    const started=performance.now(),result=await fetchDataset('research/questions.json',fixture.fetch);
    assert(performance.now()-started>=200);assert(first.bodyUsed);
    assert.equal(result.metadata.recovery.delay_ms,250);assert.equal(result.metadata.recovery.retry_after,null);
  });
  await recoveryCase('small complete ordinary maintenance HTML can recover',async()=>{
    const fixture=sequence([url=>responseAt(url,'<h1>503 Service Unavailable</h1>',503,{'content-type':'text/html','retry-after':'0'}),url=>responseAt(url)]);
    const result=await fetchDataset('research/questions.json',fixture.fetch);
    assert.equal(fixture.calls.length,2);assert.equal(result.metadata.recovery.initial_http_status,503);
  });
  await recoveryCase('integer Retry-After is not shortened',async()=>{
    const fixture=sequence([url=>unavailable(url,{'retry-after':'1'}),url=>responseAt(url)]);
    const started=performance.now(),result=await fetchDataset('research/questions.json',fixture.fetch);
    assert(performance.now()-started>=900);assert.equal(result.metadata.recovery.delay_ms,1000);
  });
  await recoveryCase('future HTTP-date is respected',async()=>{
    const header=new Date(Date.now()+1800).toUTCString();let secondAt=0;
    const fixture=sequence([url=>unavailable(url,{'retry-after':header}),url=>{secondAt=Date.now();return responseAt(url);}]);
    const result=await fetchDataset('research/questions.json',fixture.fetch);
    assert(secondAt>=Date.parse(header));assert.equal(result.metadata.recovery.retry_after,header);
  });
  await recoveryCase('obsolete valid HTTP-date forms remain accepted',async()=>{
    for(const header of ['Sunday, 06-Nov-94 08:49:37 GMT','Sun Nov  6 08:49:37 1994']) {
      const fixture=sequence([url=>unavailable(url,{'retry-after':header}),url=>responseAt(url)]);
      const result=await fetchDataset('research/questions.json',fixture.fetch);
      assert.equal(fixture.calls.length,2);assert.equal(result.metadata.recovery.delay_ms,0);
    }
  });
  await recoveryCase('persistent503 has at most two requests and releases both bodies',async()=>{
    const bodies=[];const fixture=sequence([url=>{const r=unavailable(url);bodies.push(r);return r;},url=>{const r=unavailable(url);bodies.push(r);return r;}]);
    await assert.rejects(()=>fetchDataset('research/questions.json',fixture.fetch),/HTTP 503.*after one bounded retry/);
    assert.equal(fixture.calls.length,2);assert(bodies.every(response=>response.bodyUsed));
  });
  await recoveryCase('403429 and other HTTP failures are never retried',async()=>{
    for(const status of [403,429,500,502,504]) {
      const fixture=sequence([url=>responseAt(url,'{}',status,{'retry-after':'0'})]);
      await assert.rejects(()=>fetchDataset('research/questions.json',fixture.fetch),new RegExp('HTTP '+status));
      assert.equal(fixture.calls.length,1);
    }
  });
  await recoveryCase('network failure gets no speculative retry',async()=>{
    const fixture=sequence([()=>{throw Error('Fixture connection failure');}]);
    await assert.rejects(()=>fetchDataset('research/questions.json',fixture.fetch),/Fixture connection failure/);
    assert.equal(fixture.calls.length,1);
  });
  await recoveryCase('long Retry-After does not wait or grant a new timeout',async()=>{
    const fixture=sequence([url=>unavailable(url,{'retry-after':'60'})]),started=performance.now();
    await assert.rejects(()=>fetchDataset('research/questions.json',fixture.fetch),/exceeds remaining.*deadline/);
    assert.equal(fixture.calls.length,1);assert(performance.now()-started<1000);
  });
  await recoveryCase('invalid explicit Retry-After is not replaced by the short default',async()=>{
    for(const header of ['', '-1', '1.5', 'tomorrow', '999999999999999999999999', 'Sat, 31 Feb 2024 00:00:00 GMT',
                         'SundayX, 06-Nov-94 08:49:37 GMT', 'Sun, 06-Nov-94 08:49:37 GMT']) {
      const fixture=sequence([url=>unavailable(url,{'retry-after':header})]);
      await assert.rejects(()=>fetchDataset('research/questions.json',fixture.fetch),/Invalid Retry-After/);
      assert.equal(fixture.calls.length,1);
    }
  });
  await recoveryCase('time already spent on first response reduces remaining deadline',async()=>{
    const descriptor=Object.getOwnPropertyDescriptor(performance,'now');let clock=0;
    Object.defineProperty(performance,'now',{configurable:true,value:()=>clock});
    try {
      const fixture=sequence([url=>{clock=14950;return unavailable(url,{'retry-after':'1'});}]);
      await assert.rejects(()=>fetchDataset('research/questions.json',fixture.fetch),/exceeds remaining.*deadline/);
      assert.equal(fixture.calls.length,1);
    } finally {if(descriptor)Object.defineProperty(performance,'now',descriptor);else delete performance.now;}
  });
  await recoveryCase('error-body time also stays inside the same deadline',async()=>{
    const descriptor=Object.getOwnPropertyDescriptor(performance,'now');let clock=0;
    Object.defineProperty(performance,'now',{configurable:true,value:()=>clock});
    try {
      const fixture=sequence([url=>responseAt(url,new ReadableStream({pull(controller){
        clock=15001;controller.enqueue(new TextEncoder().encode('Temporary outage'));controller.close();
      }}),503,{'retry-after':'0','content-type':'text/plain'})]);
      await assert.rejects(()=>fetchDataset('research/questions.json',fixture.fetch),/exceeds remaining.*deadline/);
      assert.equal(fixture.calls.length,1);
    } finally {if(descriptor)Object.defineProperty(performance,'now',descriptor);else delete performance.now;}
  });
  await recoveryCase('explicit security headers and interstitial bodies get no retry',async()=>{
    const headers=[{'cf-mitigated':'challenge'},{'www-authenticate':'Basic realm="fixture"'},{'x-amzn-waf-action':'captcha'}];
    const bodies=['{"challenge":"required"}','<html><script>verify()</script></html>','Verify that you are human','x'.repeat(8193),new Uint8Array([0xff]),'opaque','<html>One more step</html>'];
    const fixtures=[...headers.map(header=>url=>unavailable(url,header)),...bodies.map((body,index)=>url=>responseAt(url,body,503,{'retry-after':'0','content-type':index===5?'application/octet-stream':'text/html'}))];
    for(const response of fixtures) {
      const fixture=sequence([response]);
      await assert.rejects(()=>fetchDataset('research/questions.json',fixture.fetch),/safety state is unclear/);
      assert.equal(fixture.calls.length,1);
    }
  });
  await recoveryCase('wrong503 URL cannot gain a second request',async()=>{
    const fixture=sequence([()=>unavailable('https://other.invalid/research/questions.json')]);
    await assert.rejects(()=>fetchDataset('research/questions.json',fixture.fetch),/Unexpected public export URL/);
    assert.equal(fixture.calls.length,1);
  });
  await recoveryCase('recovery never bypasses success URL type JSON UTF8 or size guards',async()=>{
    const invalid=[()=>responseAt('https://other.invalid/research/questions.json'),
      url=>responseAt(url,'{}',200,{'content-type':'text/html'}),url=>responseAt(url,'{bad json'),
      url=>responseAt(url,new Uint8Array([0xff])),
      url=>responseAt(url,'{}',200,{'content-length':String(MAX_BYTES+1)}),
      url=>responseAt(url,new Uint8Array(MAX_BYTES+1))];
    for(const response of invalid) {
      const fixture=sequence([url=>unavailable(url),response]);
      await assert.rejects(()=>fetchDataset('research/questions.json',fixture.fetch));
      assert.equal(fixture.calls.length,2);
    }
  });
  await recoveryCase('mixed-version scientific content still fails after transport recovery',async()=>{
    const calls=new Map();let total=0;
    const recovered=await loadLive(async(url)=>{
      const n=(calls.get(url)||0)+1;calls.set(url,n);total++;
      if(url.endsWith('assets/evidence-search.json')&&n===1)return unavailable(url);
      return responseAt(url,JSON.stringify(url.endsWith('research/questions.json')?catalog:mixedText));
    });
    assert.throws(()=>createClient(recovered.questions,recovered.search,recovered.retrieval),/do not match/);
    assert.equal(total,3);
  });
  assert.deepEqual(networkCalls,[]);globalThis.fetch=originalFetch;
  console.log('OFFLINE BOUNDED503 CHECKS: '+JSON.stringify({cases:recoveryCases.length,passed:recoveryCases,network_calls:networkCalls.length}));
  console.log(`EVIDENCE CLIENT PASS: ${catalog.all_questions.length} source-exact question packets, ${catalog.works.length} work identities, ${nonEncoded} not_encoded preserved, scope/refs/citations joined; ${sourceRouteCases} source-route fixtures, ${limitedWorks.length} source-exact limited notes, ${noteCases.length+2} invalid-note cases and fixed-host bounded transport failures tested offline`);
}
run().catch(error=>{console.error(error);process.exitCode=1;});
