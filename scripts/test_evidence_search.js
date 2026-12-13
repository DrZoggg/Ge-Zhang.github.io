const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const root = path.join(__dirname, '..');
const MiniSearch = require(path.join(root, 'assets/vendor/minisearch-7.2.0/minisearch.js'));
const {createEngine} = require(path.join(root, 'assets/evidence-search.js'));
const corpus = JSON.parse(fs.readFileSync(path.join(root, 'assets/evidence-search.json'), 'utf8'));
const search = createEngine(MiniSearch, corpus);
assert(search('GPX4').some(x => x.doi === '10.1016/j.ejphar.2023.175569'));
assert(search('MCC950').some(x => x.doi === '10.1136/jitc-2024-010127'));
assert.equal(search(' HTTPS://DOI.ORG/10.1002/MDR2.70052 ')[0].doi, '10.1002/mdr2.70052');
assert.equal(search('10.1002/mdr2.999999').length, 0);
// Preserve exact matches and resolve only unique typographic variants.
const hyphenPapers = corpus.documents.filter(d => d.result_kind === 'paper'
  && d.category === 'Title' && d.doi && d.doi.includes('-'));
assert(hyphenPapers.length);
for (const paper of hyphenPapers) {
  const query = 'doi: ' + paper.doi.replace(/-/gu, '\u2010');
  const [hit] = search(query);
  assert.equal(hit.doi, paper.doi);
  assert.equal(hit.category, 'DOI hyphen variant');
  assert.equal(hit.doiMatch.input, query);
  assert.equal(hit.doiMatch.requires_identity_check, true);
  assert.equal(search(paper.doi)[0].category, 'Exact DOI');
}
const variantPaper = hyphenPapers[0];
const variant = variantPaper.doi.replace('-', '\u2010');
const collision = {...variantPaper, id:99999999, url:'https://example.org/other'};
const minimal = documents => createEngine(MiniSearch, {documents});
assert.equal(minimal([variantPaper, collision])(variant).length, 0);
assert.equal(minimal([variantPaper, {...collision, doi:variant}])(variant)[0].url, collision.url);
assert.equal(search('10.1234/unrelated\u2010paper').length, 0);
assert.equal(search(variant + '/another').length, 0);
assert.equal(search(variantPaper.doi.replace('-', '\u2013')).length, 0);

assert(search('ＣＬＯＣＫ').length > 0);
assert(search(corpus.documents.find(x => x.category === 'Title').text).some(x => x.category === 'Title'));
assert(search('Nature Communications').some(x => x.category === 'Journal'));
assert.equal(search('gpx5zz').length, 0); // fuzzy disabled
assert.equal(search('<script>alert("injection")</script>xxxx').length, 0);
assert(search('prospectively validated early diagnostic').some(x => x.limitation && x.category.includes('Limitations')));
const publications = JSON.parse(fs.readFileSync(path.join(root, 'publications.json'), 'utf8'));
assert.equal(new Set(corpus.documents.filter(x => x.result_kind === 'paper').map(x => x.url.split('#')[0])).size, publications.length);
const qas = corpus.documents.filter(x => x.category === 'Q&A' && x.result_kind === 'paper');
assert(qas.length > 0 && qas.every(x => /#qa-\d+$/u.test(x.url)));
// An exact reviewed question lands on that same answer, not the paper top.
for (const qa of qas) {
  const hits = search(qa.text.split('\n')[0]);
  assert(hits.some(hit => hit.url === qa.url), qa.url);
}
assert(search('DCM-HF circulating biomarkers').some(x => x.result_kind === 'guide' && x.doi === ''));
assert(search('10.1021/acs.jproteome.4c00522').every(x => x.result_kind === 'paper'));
assert(search('complete discovery participant count').some(x => x.result_kind === 'guide' && x.limitation));
// Paraphrase regression: aggregate paper relevance must not select the first
// Q&A (human tissue) when the matching passage concerns pooled aortic libraries.
assert(search('How many independent aortic single cell libraries came from five Kif13b mice?')
  .some(x => x.url === 'https://drgezhang.com/papers/doi-10-1093-eurheartj-ehaf523.html#qa-3'));
assert(!corpus.documents.some(x => x.category === 'Official Abstract'));
// A broad fallback must retain a rare explicit query term. Duplicating that
// term in many sections of the same work must not make it appear common.
const fixture = (id, doi, text) => ({id, doi, text, title:text, url:'https://example.test/' + doi,
  category:'Title', result_kind:'paper', limitation:false});
const guarded = createEngine(MiniSearch, {documents:[
  ...Array.from({length:4}, (_, i) => fixture('a' + i, '10.1000/a', 'cedar widget calibration field specimen')),
  fixture('b', '10.1000/b', 'widget calibration field specimen'),
  fixture('c', '10.1000/c', 'unrelated control material')
]});
const guardedHits = guarded('cedar widget calibration field specimen unusual');
assert(guardedHits.broaderRelated.some(hit => hit.doi === '10.1000/a'));
assert(!guardedHits.some(hit => hit.doi === '10.1000/b'));
const coverage = guardedHits.broaderRelated.find(hit => hit.doi === '10.1000/a').queryCoverage;
assert.deepEqual(coverage.unmatched_query_terms, ['unusual']);
assert.deepEqual(coverage.matched_query_terms, ['cedar', 'widget', 'calibration', 'field', 'specimen']);
assert.deepEqual(coverage.evaluated_query_terms, [...coverage.matched_query_terms, 'unusual']);
assert.match(coverage.basis, /Whole-work/);
assert.equal(guarded('10.1000/b')[0].doi, '10.1000/b');
assert.equal(guarded('10.1000/b')[0].queryCoverage, undefined);
assert(guarded('widget calibration').bestMatches.some(hit => hit.doi === '10.1000/b'));
// A disclosed diagnostic negative is a regression, not a new held-out score.
const drugPremise = search('How large is the clinical treatment benefit of Kenpaullone in patients with atherosclerosis?');
assert(!drugPremise.some(hit => hit.doi === '10.1002/mdr2.70052'));
// Natural wording must retain the original reviewed-answer route.
assert(search('What happened after knocking down SYNE1 in CRC cells?')
  .some(hit => hit.url === 'https://drgezhang.com/papers/doi-10-1038-s41698-026-01699-1.html#qa-6'));

// A missing DOI must not remove an existing guide or research resource from
// ordinary lexical retrieval. Object identity follows each stable destination.
const pah = 'https://drgezhang.com/research/pulmonary-hypertension-cell-state-evidence.html';
assert(search('pulmonary hypertension endothelial cell state').some(hit => hit.url.split('#')[0] === pah));
assert.equal(search('Pulmonary arterial hypertension: cell states and lineage')[0].url, pah);
const worksheet = 'https://drgezhang.com/research/cardiovascular-prediction-evidence.worksheet.csv';
assert(search('compare heart failure model validation cohorts worksheet')
  .some(hit => hit.result_kind === 'resource' && hit.url === worksheet));
for (const guide of corpus.documents.filter(d => d.result_kind === 'guide' && d.category === 'Title')) {
  assert(search(guide.text).some(hit => hit.url.split('#')[0] === guide.url), guide.url);
}
for (const paper of publications) {
  assert(search(paper.title).some(hit => hit.result_kind === 'paper'
    && hit.url.split('#')[0] === paper.paper_url), paper.paper_url);
}
assert(search('cancer omics validation cohort worksheet')
  .some(hit => hit.url.endsWith('/cancer-omics-validation.worksheet.csv')));
assert(search('vascular bioprinting bioinks evidence table csv')
  .some(hit => hit.result_kind === 'resource' && hit.source_doi === '10.18063/ijb.740'));
const timingTable = 'https://drgezhang.com/assets/research/nlrp3-ici-model-timing.csv';
assert(search('ICI cardiotoxicity model timing cardiac tumor endpoints')
  .some(hit => hit.url === timingTable && hit.source_doi === '10.1136/jitc-2024-010127'));
assert.equal(search('quantum entanglement satellite encryption').length, 0);
const independentObjects = createEngine(MiniSearch, {documents:[
  {...fixture(1, '10.1000/shared', 'Shared comparison title'), result_kind:'paper'},
  {...fixture(2, '', 'Shared comparison title'), result_kind:'guide', url:'https://example.test/guide'},
  {...fixture(3, '', 'Shared comparison title'), result_kind:'resource', url:'https://example.test/table.csv'},
]});
assert.equal(independentObjects('Shared comparison title').length, 3);
assert(corpus.documents.filter(d => d.result_kind === 'resource').every(d => !d.doi && d.parent_url));

// Known diagnostic regressions after the independent PR336 assessment. These
// reused questions measure the repair and are not a new held-out score.
assert(search('Which GIST resection approaches depend on esophageal versus gastric junction location?')
  .some(hit => hit.url.split('#')[0] === 'https://drgezhang.com/research/gist-resection-evidence.html'));
for (const title of ['Tumour immunity, cancer treatment and cardiac injury',
  'Vascular biomaterials engineering', 'Microbiome and imaging for cardiovascular risk']) {
  assert(search(title).some(hit => hit.result_kind === 'guide' && hit.url.includes('/research/topics/')), title);
}
const source = corpus.documents.find(d => d.category === 'Cited source title'
  && d.url.includes('/gist-resection-evidence.html') && d.source_doi === '10.1038/s41598-025-98859-3');
assert(source && source.doi === '' && source.text.includes('10.1038/s41598-025-98859-3'));
console.log(`SEARCH PASS: official MiniSearch, DOI, Unicode, limitations, direct reviewed answer anchors; ${publications.length} public records`);
