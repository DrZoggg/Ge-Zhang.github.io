'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const root = path.resolve(__dirname, '..');
const source = fs.readFileSync(path.join(root, 'assets/evidence-search.js'), 'utf8');
const corpus = JSON.parse(fs.readFileSync(path.join(root, 'assets/evidence-search.json'), 'utf8'));
const publications = JSON.parse(fs.readFileSync(path.join(root, 'publications.json'), 'utf8'));
const MiniSearch = require(path.join(root, 'assets/vendor/minisearch-7.2.0/minisearch.js'));

// A local DOM contract test runs the actual browser closure and real vendored
// engine. It does not automate a browser or make a network request.
class Element {
  constructor(tag) { this.tagName = tag.toUpperCase(); this.children = []; this.listeners = {}; this.value = ''; this._text = ''; }
  set textContent(value) { this._text = String(value); this.children = []; }
  get textContent() { return this._text + this.children.map(c => typeof c === 'string' ? c : c.textContent).join(''); }
  append(...values) { this.children.push(...values); }
  setAttribute(name, value) { this[name] = value; }
  replaceChildren(...values) { this._text = ''; this.children = values; }
  addEventListener(event, listener) { this.listeners[event] = listener; }
}
function descendants(node) {
  return [node, ...node.children.filter(c => typeof c !== 'string').flatMap(descendants)];
}
function badges(card) {
  return descendants(card).filter(n => String(n.className || '').split(' ').includes('pub-status'));
}
function install(data, withDirectory = false, topics = null, crypto = require('node:crypto').webcrypto) {
  const box = new Element('input'), results = new Element('section'), status = new Element('p');
  const elements = {pubSearch:box, evidenceResults:results, evidenceSearchStatus:status};
  if (withDirectory) elements.evidenceResultIndex = new Element('div');
  if (topics) elements['research-intents'] = topics;
  let fetches = 0;
  const document = {
    currentScript:{src:'https://drgezhang.com/assets/evidence-search.js'},
    getElementById:id => elements[id], createElement:tag => new Element(tag),
    head:{append() { throw Error('Preloaded official MiniSearch should be reused'); }},
  };
  const navigation = {}, history = {state:null, replaceState(state) { this.state = state; }};
  const window = {document, MiniSearch, history, crypto, location:{hash:''},
    addEventListener(event, listener) { navigation[event] = listener; },
    performance:{getEntriesByType:() => [{type:'back_forward'}]}};
  box.scrollIntoView = () => {};
  vm.runInNewContext(source, {window, document, TextEncoder, URL, fetch:async url => {
    assert.equal(String(url), 'https://drgezhang.com/assets/evidence-search.json');
    fetches += 1;
    return {ok:true, json:async () => data};
  }}, {timeout:1000});
  return {box, results, status, history, navigation, directory:elements.evidenceResultIndex, fetches:() => fetches, async query(text) {
    box.value = text; await box.listeners.input();
    return results.children.filter(n => n.className === 'evidence-search-result');
  }};
}

async function main() {
  const staticPage = fs.readFileSync(path.join(root, 'publications.html'), 'utf8');
  const staticStatuses = new Map([...staticPage.matchAll(/<article class="pub"[^>]*>[\s\S]*?<a href="([^"]+)"[\s\S]*?<span class="badge pub-status">([^<]*)<\/span>/g)]
    .map(m => [new URL(m[1], 'https://drgezhang.com/publications.html').href, m[2]]));
  assert.equal(staticStatuses.size, publications.length);
  const ui = install(corpus), observed = new Map();
  for (const paper of publications) {
    const cards = await ui.query(paper.doi || paper.title);
    const card = cards.find(c => descendants(c).some(n => n.tagName === 'A' && n.href?.split('#')[0] === paper.paper_url));
    assert(card, paper.paper_url);
    assert.equal(badges(card).length, 1, paper.paper_url);
    assert.equal(badges(card)[0].textContent, staticStatuses.get(paper.paper_url), paper.paper_url);
    observed.set(paper.paper_url, badges(card)[0].textContent);
  }
  assert.equal(observed.size, publications.length);
  assert.equal(ui.fetches(), 1, 'Corpus and actual engine are reused across input events');
  const guideCards = await ui.query('DCM-HF circulating biomarkers');
  const guides = guideCards.filter(c => c.textContent.includes('Research guide — source-linked evidence comparison'));
  assert(guides.length);
  assert(guides.every(c => badges(c).length === 0));
  const worksheets = await ui.query('compare heart failure model validation cohorts worksheet');
  const completed = worksheets.find(c => c.textContent.includes('Completed worksheet (CSV) — research resource'));
  assert(completed, 'Existing worksheets participate in ordinary natural-language retrieval');
  assert(descendants(completed).some(n => n.href?.endsWith('cardiovascular-prediction-evidence.worksheet.csv')));
  assert(descendants(completed).some(n => n.href?.endsWith('#model-evaluation-task-workspace')));
  assert.equal(badges(completed).length, 0, 'A worksheet is distinct from a formal paper');
  const tables = await ui.query('vascular bioprinting bioinks evidence table csv');
  const table = tables.find(c => c.textContent.includes('Study-level evidence table (CSV) — research resource'));
  assert(table);
  assert.match(table.textContent, /Study-level author-maintained evidence summary/);
  assert(descendants(table).some(n => n.href === 'https://doi.org/10.18063/ijb.740'));
  const magnesium = (await ui.query('magnesium stent endothelialization'))
    .find(c => c.textContent.includes('10.1016/j.jma.2023.05.007'));
  assert(magnesium, 'The existing magnesium result is retained');
  const findings = descendants(magnesium).find(n => n.tagName === 'DETAILS');
  assert.equal(findings.open, true, 'Broader matches expose the reviewed source choices without expansion');
  assert(descendants(findings).some(n => n.href?.endsWith('#kf3')),
    'The endothelial evidence locator is directly available');
  assert.match(magnesium.textContent, /Small rat aortic wire histology/,
    'The original matched section is preserved');
  const exactPaper = (await ui.query('10.1016/j.jma.2023.05.007'))[0];
  assert.equal(descendants(exactPaper).find(n => n.tagName === 'DETAILS').open, false,
    'Exact paper queries retain their existing disclosure state');
  assert.equal((await ui.query('')).length, 0);
  assert.match(ui.status.textContent, /complete publication list/);

  // Only Questions opts into the compact view. It mirrors the rendered cards,
  // including when a CSV and its source paper share a citation.
  const questions = install(corpus, true);
  const distinctLabels = corpus.documents.filter(d => d.result_kind === 'paper'
    && d.category === 'Title' && ['Patent','Preprint','Full evidence pending'].includes(d.paper_status_label));
  assert(distinctLabels.some(d => d.paper_status_label === 'Patent'));
  assert(distinctLabels.some(d => d.paper_status_label === 'Preprint'));
  for (const doc of distinctLabels) {
    await questions.query(doc.doi || doc.title);
    const row = descendants(questions.directory).find(el => el.tagName === 'LI' && el.textContent.includes(doc.title));
    assert(row?.textContent.includes(doc.paper_status_label), doc.title);
  }
  const pending = questions.query('stroke');
  assert.equal(questions.directory['aria-busy'], 'true');
  await questions.query('');
  await pending;
  assert.equal(questions.directory['aria-busy'], 'false');
  assert.equal(questions.directory.children.length, 0);
  for (const query of ['plaque vulnerability', 'DCM-HF circulating biomarkers',
      'magnesium stent endothelialization', 'prospectively validated early diagnostic']) {
    const cards = await questions.query(query);
    const original = await ui.query(query);
    assert.deepEqual(cards.map(c => c.textContent), original.map(c => c.textContent));
    assert.equal(descendants(ui.results).some(n => n.tagName === 'NAV'), false);
    const nodes = descendants(questions.directory);
    const items = nodes.filter(n => n.tagName === 'LI');
    assert.equal(items.length, cards.length);
    assert(cards.length && new Set(cards.map(c => c.id)).size === cards.length);
    items.forEach((item, i) => {
      const card = cards[i];
      const [jump, source] = descendants(item).filter(n => n.tagName === 'A');
      assert.equal(jump.textContent, card.children[0].textContent);
      assert.equal(jump.href, '#' + card.id);
      assert.equal(card.tabIndex, -1);
      const links = descendants(card).filter(n => n.tagName === 'A');
      const doi = links.find(n => n.href.startsWith('https://doi.org/'));
      assert.equal(source.href, (doi || links[0]).href);
      if (card.textContent.includes(' — research resource') && doi) assert.match(source.textContent, /^Source DOI /);
      if (card.textContent.includes('LIMITATION / DOES NOT ESTABLISH')) assert.match(item.textContent, /Limitation/);
    });
  }
  await questions.query('unlisted_topic_71283');
  assert.equal(questions.directory['aria-busy'], 'false');
  assert.equal(questions.directory.children.length, 0);
  await Promise.all([questions.query('GPX4'), questions.query('')]);
  assert.equal(questions.directory.children.length, 0);
  assert.equal(questions.results.children.length, 0);

  // A full document reload on Back loses autocomplete=off input. Only the
  // public passage references can be recovered, never the search string.
  const term = 'GPX4';
  const original = await questions.query(term);
  questions.navigation.pagehide();
  assert(!JSON.stringify(questions.history.state).includes(term));
  const returned = install(corpus, true);
  returned.history.state = questions.history.state;
  await returned.navigation.pageshow({persisted:false});
  assert.equal(returned.box.value, '');
  const rendered = returned.results.children.filter(el => el.tagName === 'ARTICLE');
  assert.equal(rendered.length, 3);
  assert.deepEqual(rendered.map(el => el.textContent), original.map(el => el.textContent));
  const id = original[0].id.slice('evidence-hit-'.length);
  for (const override of [{url:'https://example.org/other'}, {text:'Different passage with the same URL and field'}]) {
    const documents = corpus.documents.slice();
    documents[id] = {...documents[id], ...override};
    const changed = install({...corpus, documents}, true);
    changed.history.state = returned.history.state;
    await changed.navigation.pageshow({persisted:false});
    assert.match(changed.status.textContent, /index has changed/);
    assert.equal(changed.results.children.length, 0);
  }
  const noSnapshot = install(corpus, true, null, null);
  assert.equal((await noSnapshot.query(term)).length, 3);
  noSnapshot.navigation.pagehide();
  assert.equal(noSnapshot.history.state, null);
  await returned.query('');
  assert.equal(returned.history.state.evidencePassages, null);
  returned.navigation.pagehide();
  assert.equal(returned.history.state.evidencePassages, null);

  const browse = install(corpus, true, {querySelectorAll: () => [
    {id:'intent-1', querySelector:selector => ({textContent:selector==='h3' ? 'First topic' : '第一项'})},
    {id:'intent-2', querySelector:selector => selector==='h3' ? {textContent:'Second topic'} : null},
  ]});
  assert.equal((await browse.query('测试词条')).length, 0);
  assert.equal(browse.directory.children[0].className, 'search-topic-fallback');
  const topicLinks = descendants(browse.directory).filter(n => n.tagName === 'A');
  assert.deepEqual(topicLinks.map(a => [a.textContent, a.href]), [['第一项','#intent-1'],['Second topic','#intent-2']]);
  assert.equal(topicLinks[1].lang, 'en');
  const found = await browse.query('plaque vulnerability');
  assert(found.length);
  assert.equal(browse.directory.children[0].className, 'evidence-result-index');
  await browse.query('');
  assert.equal(browse.directory.children.length, 0);
  const first = corpus.documents.find(d => d.result_kind === 'paper' && d.category === 'Title');
  // The display consumes the canonical exported label; it must not infer Deep
  // completion from V2 content or from static publication cards on this page.
  const ordinary = install({documents:[{...first, id:0, paper_status_label:'Paper GEO V2'}]});
  assert.equal(badges((await ordinary.query(first.doi))[0])[0].textContent, 'Paper GEO V2');
  const guide = install({documents:[{...first, id:0, doi:'', result_kind:'guide', paper_status_label:'Deep GEO · Complete'}]});
  assert.equal(badges((await guide.query(first.title))[0]).length, 0);
  const legacy = {...first, id:0}; delete legacy.paper_status_label;
  const oldCache = install({documents:[legacy]});
  assert.equal(badges((await oldCache.query(first.doi))[0]).length, 0, 'Absent old metadata is not guessed');
  console.log(`SEARCH UI STATUS PASS: ${observed.size} real records match static status; guide, non-Deep V2, legacy metadata and clear-input cases passed; no network`);
}
main().catch(error => { console.error(error); process.exitCode = 1; });
