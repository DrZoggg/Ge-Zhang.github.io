// Local regression for subject preservation, not a semantic-relevance benchmark.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const root = path.resolve(__dirname, '..');
const MiniSearch = require(path.join(root, 'assets/vendor/minisearch-7.2.0/minisearch.js'));
const {createEngine} = require(path.join(root, 'assets/evidence-search.js'));
const doc = (id, text, category='Title') => ({id, text, category, title:'Fixture', doi:'10.1000/fixture', url:'https://example.test/fixture#'+id, result_kind:'paper', limitation:false});
const synthetic = createEngine(MiniSearch, {documents:[
  doc(0,'Bone development'),
  doc(1,'Search related articles discuss stage, phase and day follow-up.','Citation use case'),
]});
for (const symbol of ['QWER123','QWER-123']) {
  const result = synthetic(`Search articles related ${symbol} bone development`);
  assert.equal(result.length,0);
  assert.equal(result.retrievalDecision,'needs_query_clarification');
  assert(result.topicAssessment.rejected_candidates.every(row=>row.missing_specific_identifiers.includes('qwer123')));
}
// Time/count labels are not guessed to be biomedical identities. The missing
// exact stage/day is not claimed as an answer; existing related context remains.
for (const label of ['stage3','stage-3','day7','day-7','phase2','phase-2']) {
  assert(synthetic(`Search articles related ${label} bone development`).length>0,label);
}
const known = createEngine(MiniSearch,{documents:[
  doc(0,'ZXCV-17 bone development'),
  doc(1,'Search related articles.','Citation use case'),
]});
for (const symbol of ['ZXCV17','ZXCV-17']) assert(known(`Search articles related ${symbol} bone development`).length>0,symbol);

const generic = createEngine(MiniSearch,{documents:[doc(0,'Treatment'),doc(1,'Therapy options','Research question')]});
assert(generic('treatment therapy options').length>0,'Broad methods/therapy topic is not mechanically emptied');

const forms = createEngine(MiniSearch,{documents:[
  doc(0,'Channel surface'),
  doc(1,'Surface channels are measured in culture.','Evidence summary'),
]});
const repeated = forms('surface surfaces channel channels zebra otter marmot');
assert.equal(repeated.length,0);
assert.deepEqual(repeated.topicAssessment.rejected_candidates[0].matched_topic_terms,['surface','channel']);
const background = forms('surfaces channel surface channels zebra');
assert(background.broaderRelated.some(hit=>hit.doi==='10.1000/fixture'));

const corpus = JSON.parse(fs.readFileSync(path.join(root,'assets/evidence-search.json'),'utf8'));
const search = createEngine(MiniSearch,corpus);
const denial = search('How large is the clinical treatment benefit of Kenpaullone in patients with atherosclerosis?');
const answer = denial.find(hit=>hit.url.endsWith('/doi-10-1172-jci194175.html#qa-8'));
assert(answer);
assert.match(answer.text,/no human atherosclerosis treatment efficacy or safety was tested/i);
assert(search('prospectively validated early diagnostic').some(hit=>hit.limitation));
console.log('TOPIC GATE PASS: symmetric identifiers; count-label context; broad methods; accurate clinical denial retained.');
