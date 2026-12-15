'use strict';
const assert = require('node:assert/strict');
const {loadLocal, fetchDataset, loadCitation, MAX_BYTES} = require('./author_evidence_client.cjs');
const {createWriter, binding} = require('./cited_writing.cjs');

async function test() {
  const snapshot = loadLocal();
  const w = createWriter(snapshot);
  const id = 'aihflevel--qa-4', other = 'doi-10-2147-cia-s493841#KF3';
  const p = w.client.fetch(id);
  const q = w.client.search('mortality');
  assert(!p.then && !q.then && !p.citation);
  const a = await w.attachCitation(p);
  const {citation, citation_source, ...rest} = a;
  assert.deepEqual(rest,p);
  assert.equal(citation.DOI,p.publication.doi);
  assert.equal(citation_source.mode,'local_snapshot');
  const article = {reference_id:'B18',title:p.publication.title,identifier_issues:[],
    identifiers:{doi:p.publication.doi,pmid:'39117613',pmcid:'PMC11310499'}};
  const letter = {reference_id:'B21',title:'Aspirin after PCI in Acute Coronary Syndromes',
    identifier_issues:[],identifiers:{doi:'10.1056/NEJMc2518964',pmid:'41780015'}};
  const signed = 'doi-10-1056-nejmc2518964';
  assert.equal(w.resolveReference(article).work_id,p.work_id);
  assert.equal(w.resolveReference(letter).work_id,signed);
  // Four separately signed items share the NEJM DOI.
  for (const pmid of ['41780014','41780016','41780017']) {
    assert.throws(()=>w.resolveReference({...letter,identifiers:{...letter.identifiers,pmid}}));
  }
  assert.throws(()=>w.resolveReference({...letter,identifiers:{doi:letter.identifiers.doi}}));
  // The publication controller can list correspondence under Article.
  for (const [workId,pmid] of [
    ['doi-10-1002-ctm2-70900','43034282'],
    ['doi-10-1200-po-24-00875','39787464'],
    ['doi-10-1016-j-curpro-2025-100054',null],
  ]) {
    const signedArticle = w.client.fetch(workId);
    const row = {title:signedArticle.publication.title,identifiers:{doi:signedArticle.publication.doi}};
    assert.throws(()=>w.resolveReference(row), /own PMID/);
    if (signedArticle.links.pmc_url) {
      const pmcid = signedArticle.links.pmc_url.match(/PMC\d+/)[0];
      assert.throws(()=>w.resolveReference({...row,identifiers:{...row.identifiers,pmcid}}), /own PMID/);
    }
    if (pmid) {
      const exact = {...row,identifiers:{...row.identifiers,pmid}};
      assert.deepEqual(w.resolveReference(exact),signedArticle);
      const cited = await w.deliver({ids:[signedArticle.available_questions[0].id],references:[exact]});
      assert.equal(cited.bibliography[0].csl.DOI, row.identifiers.doi);
      assert.equal(cited.bibliography[0].csl.PMID, pmid);
    }
  }
  for (const change of [{title:letter.title},{identifier_issues:['conflicting DOI']},
    {identifiers:{...article.identifiers,doi:letter.identifiers.doi}},
    {identifiers:{...article.identifiers,pmcid:'PMC12673264'}},
    {identifiers:{doi:'10.9999/unknown'}}]) {
    assert.throws(()=>w.resolveReference({...article,...change}));
  }
  const vascular = {title:'Three-dimensional bioprinting of artificial blood vessel: Process, bioinks, and challenges',
    identifiers:{doi:'10.18063/ijb.740',pmid:'37323481',pmcid:'PMC10261152'}};
  for (const hyphen of ['\u2010','\u2011']) {
    const row = {...vascular,title:vascular.title.replace('-',hyphen)};
    const match = w.resolveReference(row);
    assert.equal(match.publication.title,vascular.title);
    const linkedRow = await w.deliver({ids:[match.work_id+'#KF2'],references:[row]});
    assert.equal(linkedRow.claims[0].external_reference.title,row.title);
    assert.equal(linkedRow.bibliography[0].csl.DOI,vascular.identifiers.doi);
  }
  for (const issue of [{reference_id_status:'ambiguous_duplicate'},
      {identifier_conflicts:{doi:{status:'unresolved',candidates:[vascular.identifiers.doi,'10.9999/other']}}}]) {
    assert.throws(()=>w.resolveReference({identifiers:{pmid:vascular.identifiers.pmid},...issue}));
  }
  for (const title_lookup_status of ['unverified_pubmed_record','ambiguous_pubmed_record']) {
    assert.throws(()=>w.resolveReference({...vascular,title:null,title_lookup_status}));
  }
  for (const separator of ['',' ', '\u2212','\u2013']) {
    assert.throws(()=>w.resolveReference({...vascular,title:vascular.title.replace('-',separator)}));
  }
  assert.throws(()=>w.resolveReference({...vascular,identifiers:{...vascular.identifiers,pmid:'39117613'}}));
  const pubmedTitle = "Integrated multi-omics analysis revealed the molecular networks and potential targets of cellular senescence in Alzheimer's disease.";
  const pubmedRef = {title:pubmedTitle,identifiers:{doi:'10.1093/hmg/ddae189',pmid:'39690817'}};
  const matched = w.resolveReference(pubmedRef);
  assert.equal(matched.publication.title,pubmedTitle.slice(0,-1).replace("'",'\u2019'));
  for (const replacement of ['', ' ', '\u2032', '\u2018', '-']) {
    assert.throws(()=>w.resolveReference({...pubmedRef,title:pubmedTitle.replace("'",replacement)}), /conflicting reference title/);
  }
  assert.throws(()=>w.resolveReference({...pubmedRef,identifiers:{...pubmedRef.identifiers,pmid:'39117613'}}));
  const citedTitle = await w.deliver({ids:[matched.work_id+'#KF1'],references:[pubmedRef]});
  assert.equal(citedTitle.claims[0].external_reference.title,pubmedTitle);
  assert.equal(citedTitle.bibliography[0].csl.DOI,pubmedRef.identifiers.doi);
  const selected = [id,signed+'--qa-1','aihflevel#KF4'];
  const linked = await w.deliver({ids:selected,references:[article,letter,article]});
  assert.deepEqual(linked.claims.map(c=>c.external_reference.reference_id),['B18','B21','B18']);
  assert(w.client.verify(selected,linked.source).verified);
  const md = await w.pandoc({ids:selected,references:[article,letter,article]});
  const header = /^---\nlink-citations: true\nreferences: (.+)\n---\n\n/.exec(md);
  assert(header);
  const refs = JSON.parse(header[1]);
  assert.deepEqual(refs.map(r=>[r.id,r.DOI]),[[p.work_id,citation.DOI],[signed,linked.packets[1].citation.DOI]]);
  assert(refs.every(r=>!('abstract' in r)));
  const body = md.slice(header[0].length);
  assert.deepEqual(body.match(/\[@[^\]]+\]/g),linked.claims.map(c=>'[@'+c.work_id+']'));
  const doiOnly = {identifiers:{doi:'https://doi.org/' + citation.DOI.toUpperCase()}};
  assert.equal(w.resolveReference(doiOnly).work_id,p.work_id);
  assert.throws(()=>w.resolveReference({...doiOnly,pmid:'12345'}));
  for (const references of [[article,letter],[letter,article,article]]) {
    await assert.rejects(w.deliver({ids:selected,references}));
    await assert.rejects(w.pandoc({ids:selected,references}));
  }
  const empty = await w.deliver({ids:[]});
  assert.equal(empty.markdown,'');
  assert.equal(await w.pandoc({ids:[]}),'');
  assert.equal(empty.retention,null);
  await assert.rejects(w.deliver({ids:[],exported:'## References\n\n[1] ' + citation.URL}));
  await assert.rejects(w.attachCitation({...p,work_id:'other'}));
  await assert.rejects(w.attachCitation(w.client.fetch('icd-cart')));
  await assert.rejects(w.attachCitation(w.client.fetch('doi-10-2139-ssrn-5292589')));
  const ids = [id,other,'aihflevel#KF4'];
  const extract = await w.deliver({ids});
  assert.equal(extract.bibliography.length,2);
  assert.deepEqual(extract.claims.map(c => c.reference),[1,2,1]);
  assert(extract.markdown.startsWith(p.question + ' ' + p.answer));
  for (const c of extract.claims) {
    assert.equal(extract.markdown.slice(c.start,c.marker_start-1),c.text);
    assert.equal(extract.markdown.slice(c.marker_start,c.marker_start+3),'['+c.reference+']');
  }
  const {source, packets} = await w.prepare([id]);
  function review(text) {
    const item = {id,text,doi:citation.DOI,primary_url:p.links.pmc_url,locator:'Figures 2e and 6d'};
    return {...item,binding:binding(source.claims[0],packets[0],item)};
  }
  const reviewed = [review('The external one-year AUC was 0.788.')];
  const input = {ids:[id],reviewed};
  const final = await w.deliver(input);
  assert.equal(final.claims[0].reviewed_at_source,p.links.pmc_url);
  assert.equal(final.claims[0].read_from,p.links.answer_url);
  const abstractId = 'idebenone-ferroptosis#KF2';
  const {claims:[abstractClaim],packets:[abstractPacket]} = await w.prepare([abstractId]);
  assert.equal(abstractPacket.links.pmc_url,null);
  function abstractReview(overrides = {}) {
    const item = {id:abstractId,doi:abstractClaim.doi,primary_url:abstractPacket.links.pubmed_url,
      locator:'Abstract, RSL3 result',
      text:'Li and colleagues reported that idebenone inhibited RSL3-induced ferroptosis in their experimental study.',
      ...overrides};
    return {ids:[abstractId],reviewed:[{...item,binding:binding(abstractClaim,abstractPacket,item)}]};
  }
  const abstractOnly = await w.deliver(abstractReview());
  assert.equal(abstractOnly.claims[0].reviewed_at_source,'https://pubmed.ncbi.nlm.nih.gov/36740037/');
  assert.equal(abstractOnly.claims[0].reviewed_basis,'pubmed_abstract');
  assert.equal(abstractOnly.bibliography[0].csl.DOI,'10.1016/j.ejphar.2023.175569');
  assert.equal(abstractOnly.retained,1);
  for (const overrides of [{primary_url:p.links.pubmed_url},{locator:'Figure 2'},
    {doi:'10.1111/different'}]) {
    await assert.rejects(w.deliver(abstractReview(overrides)),/Review claim, source and version again/);
  }
  const rpeId = 'doi-10-3980-j-issn-1672-5123-2020-12-13--qa-5';
  const {claims:[rpeClaim],packets:[rpePacket]} = await w.prepare([rpeId]);
  const rpeFile = rpePacket.primary_sources.reading_routes
    .find(route => route.kind === 'publisher_version_of_record_pdf');
  const rpeReview = {id:rpeId,doi:rpeClaim.doi,primary_url:rpeFile.url,
    file_sha256:'e40f91f6583c36edd56bee91eb7a4f81575a05ab6cffa1dd7c7ae5d81923e560',
    locator:'Section 3.3, journal page 2081 and reference 37',
    text:'The review distinguishes marker and morphology readouts from cell-line-dependent barrier outcomes in its discussion of endothelial coculture.'};
  rpeReview.binding = binding(rpeClaim,rpePacket,rpeReview);
  const rpe = await w.deliver({ids:[rpeId],reviewed:[rpeReview]});
  assert.equal(rpe.claims[0].reviewed_basis,'publisher_version_of_record_pdf');
  assert.equal(rpe.claims[0].reviewed_file.file_license_url,undefined);
  assert.equal(rpe.bibliography[0].csl.DOI,rpeReview.doi);
  await assert.rejects(w.deliver({ids:[rpeId],reviewed:[{...rpeReview,file_sha256:'0'.repeat(64)}]}),
    /Reviewed file differs from selected source/);
  // A summary and a checked article extract are two distinct read origins.
  const evidenceId = 'doi-10-1016-j-medd-2026-100004--qa-3';
  const prepared = await w.prepare([evidenceId]);
  const packet = prepared.packets[0];
  const file = packet.primary_sources.reading_routes.find(r=>r.kind==='archived_publisher_text');
  const raw = require('node:fs').readFileSync(require('node:path').join(__dirname,'..',new URL(file.url).pathname));
  const item = {id:evidenceId,doi:file.doi,primary_url:file.url,
    file_sha256:require('node:crypto').createHash('sha256').update(raw).digest('hex'),
    text:'The correspondence discusses selective prediction.',locator:'Article text'};
  const signedFile = {...item,binding:binding(prepared.claims[0],packet,item)};
  const result = await w.deliver({ids:[evidenceId],reviewed:[signedFile]});
  assert.equal(result.claims[0].reviewed_basis,file.kind);
  assert.equal(result.claims[0].reviewed_file.sha256,file.sha256);
  assert.notEqual(result.claims[0].read_from,file.url);
  assert.equal(result.bibliography[0].csl.DOI,file.doi);
  for (const delta of [{file_sha256:undefined},{file_sha256:'0'.repeat(64)},{primary_url:p.links.pmc_url}]) {
    await assert.rejects(w.deliver({ids:[evidenceId],reviewed:[{...signedFile,...delta}]}));
  }
  const edited = structuredClone(packet);
  edited.primary_sources.reading_routes.find(r=>r.kind===file.kind).version = 'version_of_record';
  assert.notEqual(binding(prepared.claims[0],edited,item),signedFile.binding);
  const missing = final.markdown.split('\n\n')[0].replace(' [1]','');
  const indented = await w.pandoc({ids:[id],reviewed:[review('    (a) Data & @key.')]});
  assert(indented.endsWith('\\(a) Data \\& \\@key. [@aihflevel]\n'));
  const repaired = await w.deliver({...input,exported:missing});
  assert.equal(repaired.markdown,final.markdown);
  assert((await w.pandoc({...input,exported:missing})).includes(reviewed[0].text+' [@'+p.work_id+']'));
  assert.deepEqual(repaired.repairs.map(r=>r.missing),['inline','heading','reference']);
  const plain = final.markdown.replace('## References', 'References');
  for (const eol of ['\n','\r\n']) {
    for (const [text, lost] of [[plain,[]], [plain.replace(' [1]', ''),['inline']],
      [missing,['inline','heading','reference']], [final.markdown,[]]]) {
      const exported = text.replace(/\n/g, eol) + eol;
      const checked = await w.deliver({...input,exported});
      assert.equal(checked.markdown, final.markdown);
      assert.deepEqual(checked.repairs.map(r=>r.missing), lost);
      assert.equal(await w.pandoc({...input,exported}), await w.pandoc(input));
    }
  }
  const multiple = extract.markdown.replace('## References','References');
  const truncated = multiple.split('\n\n').slice(0,-1).join('\n\n') + '\n';
  const fixed = await w.deliver({ids,exported:truncated});
  assert.equal(fixed.markdown, extract.markdown);
  assert.deepEqual(fixed.repairs,[{missing:'reference',number:2}]);
  for (const bad of [plain.replace('0.788','0.978'), plain.replace('[1]', '[2]'),
    plain.replace(citation.DOI,'10.9999/other'), plain + '\n\n[2] Other',
    plain.replace('References','References for review'), plain + ' ', plain + '\n']) {
    await assert.rejects(w.deliver({...input,exported:bad+'\r\n'}));
    await assert.rejects(w.pandoc({...input,exported:bad+'\r\n'}));
  }
  const stars = {ids:['doi-10-1186-s12931-024-02978-w--qa-3']};
  const marked = await w.deliver(stars);
  const starClaim = marked.claims[0];
  assert(starClaim.text.includes('(**)'));
  const escaped = marked.markdown.slice(starClaim.start,starClaim.marker_start-1);
  assert(escaped.includes('(\\*\\*)') && escaped.includes('\\*\\* P < 0.01'));
  const starDraft = await w.pandoc(stars);
  assert(starDraft.includes('(\\*\\*)') && starDraft.includes('\\*\\* P \\< 0.01'));
  const rendered = marked.markdown.replace(/\\\*/g, '*');
  assert.equal((await w.deliver({...stars,exported:rendered})).markdown,marked.markdown);
  await assert.rejects(w.deliver({...stars,exported:rendered.replace('(**)','()')}));
  const rows = extract.markdown.split('\n\n');
  rows.splice(2,1);
  assert.equal((await w.deliver({ids,exported:rows.join('\n\n')})).markdown,extract.markdown);
  for (const bad of [final.markdown.replace('0.788','0.988'),final.markdown.replace('[1]','[2]'),
    final.markdown.replace(citation.DOI,'10.9999/other'),final.markdown + '\n\n[2] Other']) {
    await assert.rejects(w.deliver({...input,exported:bad}));
    await assert.rejects(w.pandoc({...input,exported:bad}));
  }
  for (const change of [{text:'The treatment prevented death.'},{id:other},{primary_url:'https://example.org/'},
    {doi:'10.9999/other'},{locator:'Other'},{binding:'arbitrary'}]) {
    await assert.rejects(w.deliver({...input,reviewed:[{...reviewed[0],...change}]}));
    await assert.rejects(w.pandoc({...input,reviewed:[{...reviewed[0],...change}]}));
  }
  const stats = 'A group with 0.10 < FI < 0.25, P<0.001, ratio >= 1 and (**) P < 0.01.';
  const numeric = {ids:[id],reviewed:[review(stats)],exported:stats};
  const quantitative = await w.deliver(numeric);
  const qClaim = quantitative.claims[0];
  assert.equal(qClaim.text,stats);
  assert.equal(quantitative.markdown.slice(qClaim.start,qClaim.marker_start-1),
    stats.replace(/[<>*]/g,'\\$&'));
  assert.equal(quantitative.markdown.slice(qClaim.marker_start,qClaim.marker_start+3),'[1]');
  assert.equal((await w.deliver({...numeric,exported:quantitative.markdown})).repairs.length,0);
  assert((await w.pandoc(numeric)).includes('P\\<0.001'));
  for (const changed of ['P>0.001','P<0.01','P≤0.001']) {
    await assert.rejects(w.deliver({...numeric,exported:stats.replace('P<0.001',changed)}));
  }
  for (const s of ['<em>hidden</em>', '<ref>', '> quote', '* bullet', '<!-- hidden','Claim [1, 2]','Claim\n# Heading']) {
    await assert.rejects(w.deliver({ids:[id],reviewed:[review(s)]}));
  }
  const calls = [];
  function response(url, value) {
    const r = new Response(JSON.stringify(value),{headers:{'content-type':'application/json'}});
    Object.defineProperty(r,'url',{value:url});
    return r;
  }
  const online = {...snapshot,retrieval:{...snapshot.retrieval,mode:'public_https'}};
  const live = createWriter(online,{live:true,fetchImpl:async(url,options)=>{
    assert.equal(options.redirect,'error');
    calls.push(url);
    return response(url,citation);
  }});
  live.client.search('mortality');
  live.client.fetch(other.split('#')[0]);
  assert.equal(calls.length,0);
  const ready = await live.deliver({ids:[id,'aihflevel#KF4']});
  assert.deepEqual(calls,[p.links.citation_csl_json_url]);
  ready.packets[0].citation.title='changed';
  assert.deepEqual((await live.attachCitation(live.client.fetch(id))).citation,citation);
  for (const change of [{DOI:'10.9999/other'},{type:'manuscript'},{id:'another'},
    {title:'Different'},{author:[]},{issued:{'date-parts':[[2011]]}},{PMID:'0'}]) {
    const broken=createWriter(online,{live:true,fetchImpl:async url=>response(url,{...citation,...change})});
    await assert.rejects(broken.deliver({ids:[id]}),/mismatch/);
  }
  await assert.rejects(fetchDataset('citations/aihflevel.csl.json'),/fixed/);
  await assert.rejects(loadCitation('../aihflevel',p.links.citation_csl_json_url,online,true),/Invalid/);
  await assert.rejects(loadCitation('aihflevel','https://example.org/',online,true),/Unexpected/);
  for (const fetchImpl of [async()=>response('https://example.org/',citation),
    async url=>response(url,'x'.repeat(MAX_BYTES)), async()=>{throw Error('offline');}]) {
    await assert.rejects(createWriter(online,{live:true,fetchImpl}).deliver({ids:[id]}));
  }
  // No real network or hit counters. Check every applicable *local* CSL once.
  const eligible = snapshot.questions.works.filter(work=>work.evidence_status==='reviewed_v2');
  for (const work of eligible) {
    const c = await w.attachCitation(w.client.fetch(work.id));
    assert.equal(c.citation.id,work.id);
    assert.equal(c.citation.type,'article-journal');
  }
  console.log('Verified ' + eligible.length + ' local CSL identities, selected-only loading, snapshot integrity, omission repair and negative cases');
}
const previous = globalThis.fetch;
globalThis.fetch=()=>{throw Error('Unexpected network access');};
test().catch(e=>{console.error(e);process.exitCode=1;}).finally(()=>{globalThis.fetch=previous;});
