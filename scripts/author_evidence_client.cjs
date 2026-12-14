#!/usr/bin/env node
/* Opt-in, read-only consumer of the public author-maintained evidence export.
 * This is not a search provider, MCP server, medical answer generator or proof
 * of natural discovery. Query text stays local; --live downloads two fixed URLs.
 */
'use strict';

const fs = require('node:fs');
const path = require('node:path');
const crypto = require('node:crypto');
const {setTimeout: wait} = require('node:timers/promises');
const MiniSearch = require('../assets/vendor/minisearch-7.2.0/minisearch.js');
const {createEngine} = require('../assets/evidence-search.js');

const ROOT = path.resolve(__dirname, '..');
const ORIGIN = 'https://drgezhang.com';
const EVIDENCE_CSV_ROOT = ORIGIN + '/assets/evidence/';
const PATHS = {questions:'research/questions.json', search:'assets/evidence-search.json'};
const MAX_BYTES = 4 * 1024 * 1024;
const TIMEOUT_MS = 15000;
const RETRY_DELAY_MS = 250;
const MAX_RETRY_BODY_BYTES = 8192;
const SOURCE_KIND = 'author_maintained_supplemental_evidence';
const clone = value => JSON.parse(JSON.stringify(value));
const digest = text => crypto.createHash('sha256').update(text.replace(/\r\n/g, '\n'), 'utf8').digest('hex');

function validateAuthorEvidenceNote(work) {
  if (!Object.hasOwn(work, 'author_evidence_note')) return; // Older export snapshots remain readable.
  const note = work.author_evidence_note;
  const object = value => value && typeof value === 'object' && !Array.isArray(value);
  const keys = (value, expected) => object(value)
    && Object.keys(value).sort().join(',') === expected.slice().sort().join(',');
  const plain = (value, maximum) => typeof value === 'string' && value.length > 0
    && value.length <= maximum && value === value.trim() && !/[\r\n<>]/.test(value);
  const invalid = () => { throw Error('Invalid source-bound author evidence note: ' + work.id); };
  if (work.evidence_status !== 'limited' || work.paper_geo_status === 'v2'
      || work.type === 'Patent' || typeof work.doi !== 'string' || !work.doi
      || !keys(note, ['reviewed_on', 'source_record', 'sections'])) invalid();
  const pointer = 'data/limited_evidence.json#/papers/' + work.doi.replace(/~/g, '~0').replace(/\//g, '~1');
  const day = note.reviewed_on;
  const parsedDay = typeof day === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(day)
    && !day.startsWith('0000-') ? Date.parse(day + 'T00:00:00Z') : NaN;
  if (note.source_record !== pointer || !Number.isFinite(parsedDay)
      || new Date(parsedDay).toISOString().slice(0, 10) !== day
      || !Array.isArray(note.sections) || note.sections.length < 1 || note.sections.length > 4) invalid();
  for (const section of note.sections) {
    if (!keys(section, ['heading', 'text', 'source_url', 'source_locator'])
        || !plain(section.heading, 100) || !plain(section.text, 1800)
        || !plain(section.source_locator, 600) || typeof section.source_url !== 'string') invalid();
    let url;
    try { url = new URL(section.source_url); } catch { invalid(); }
    if (url.protocol !== 'https:' || !url.hostname || url.username || url.password) invalid();
  }
}

function parseDataset(text, label) {
  const value = JSON.parse(text);
  if (!value || typeof value !== 'object') throw Error('Invalid dataset: ' + label);
  return value;
}

const localRoots = new WeakMap();
function loadLocal(root = ROOT) {
  const data = {}, datasets = {};
  for (const [key, relative] of Object.entries(PATHS)) {
    const bytes = fs.readFileSync(path.join(root, relative));
    if (bytes.length > MAX_BYTES) throw Error('Local dataset exceeds 4 MiB: ' + relative);
    const text = new TextDecoder('utf-8', {fatal:true}).decode(bytes);
    data[key] = parseDataset(text, relative);
    datasets[key] = {source:relative, sha256_lf:digest(text), mode:'local_snapshot'};
  }
  const loaded = {...data, retrieval:{mode:'local_snapshot', retrieved_at:new Date().toISOString(), datasets}};
  localRoots.set(loaded, path.resolve(root));
  return loaded;
}

function retryDelay(value) {
  if (value === null) return RETRY_DELAY_MS;
  if (/^\d+$/.test(value)) {
    const milliseconds = Number(value) * 1000;
    if (Number.isSafeInteger(milliseconds)) return milliseconds;
  }
  // Normalize the two obsolete HTTP-date forms before strict calendar checking.
  const normalized = value.replace(/^(Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday), (\d{2})-([A-Za-z]{3})-(\d{2}) (\d{2}:\d{2}:\d{2}) GMT$/,
    (_, weekday, day, month, shortYear, time) => {
      const currentYear = new Date().getUTCFullYear();
      let year = Math.floor(currentYear / 100) * 100 + Number(shortYear);
      if (year > currentYear + 50) year -= 100;
      return `${weekday.slice(0, 3)}, ${day} ${month} ${year} ${time} GMT`;
    }).replace(/^([A-Za-z]{3}) ([A-Za-z]{3}) ([ \d]\d) (\d{2}:\d{2}:\d{2}) (\d{4})$/,
      (_, weekday, month, day, time, year) => `${weekday}, ${day.trim().padStart(2, '0')} ${month} ${year} ${time} GMT`);
  const httpDate = /^[A-Za-z]{3}, \d{2} [A-Za-z]{3} \d{4} \d{2}:\d{2}:\d{2} GMT$/;
  const timestamp = httpDate.test(normalized) ? Date.parse(normalized) : NaN;
  if (Number.isFinite(timestamp) && new Date(timestamp).toUTCString() === normalized) {
    return Math.max(0, timestamp - Date.now());
  }
  throw Error('Invalid Retry-After; public export HTTP 503 was not retried');
}

async function releaseErrorBody(response) {
  if (response.body) await response.body.cancel();
}

async function ordinary503(response, signal) {
  const get = name => response.headers.get(name) || '';
  if (get('cf-mitigated') || get('www-authenticate')
      || /challenge|captcha/i.test(get('x-amzn-waf-action'))) {
    await releaseErrorBody(response);
    return false;
  }
  if (!response.body) return true;
  if (!/^(?:application\/json|text\/(?:plain|html))(?:;|$)/i.test(get('content-type'))) {
    await releaseErrorBody(response);
    return false;
  }
  // A small complete error message can be classified without executing it.
  // Truncated/binary bodies and security interstitials get no second request.
  const reader = response.body.getReader(), chunks = [];
  let size = 0;
  try {
    for (;;) {
      signal.throwIfAborted();
      const {done, value} = await reader.read();
      if (done) break;
      size += value.byteLength;
      if (size > MAX_RETRY_BODY_BYTES) { await reader.cancel(); return false; }
      chunks.push(value);
    }
  } finally { reader.releaseLock(); }
  let message;
  try { message = new TextDecoder('utf-8', {fatal:true}).decode(Buffer.concat(chunks)); }
  catch { return false; }
  const ordinaryHtml = !/^text\/html(?:;|$)/i.test(get('content-type'))
    || /503|service (?:temporarily )?unavailable|temporarily unavailable|temporary outage/i.test(message);
  return ordinaryHtml
    && !/captcha|challenge|verify.{0,40}human|unusual traffic|access denied|automated (?:requests|traffic)|enable.{0,30}(?:javascript|cookies)|<script\b|<form\b|<iframe\b/i.test(message);
}

async function fetchDataset(relative, fetchImpl = globalThis.fetch) {
  if (!Object.values(PATHS).includes(relative)) throw Error('Only fixed public export paths are allowed');
  return readPublicJson(relative, fetchImpl);
}

// The dataset allowlist stays closed. A selected citation has its own fixed
// directory and filename, checked here before either local or live I/O.
async function loadCitation(id, url, loaded, live, fetchImpl = globalThis.fetch) {
  if (typeof id !== 'string' || !/^[a-z0-9]+(?:-[a-z0-9]+)*$/.test(id)) throw Error('Invalid citation ID');
  const relative = 'citations/' + id + '.csl.json';
  if (url !== ORIGIN + '/' + relative) throw Error('Unexpected citation URL');
  if (live === true) return readPublicJson(relative, fetchImpl);
  if (!localRoots.has(loaded)) throw Error('Unknown local snapshot root');
  const file = path.join(localRoots.get(loaded), relative);
  if (fs.statSync(file).size > MAX_BYTES) throw Error('Local citation exceeds 4 MiB');
  const bytes = fs.readFileSync(file);
  if (bytes.length > MAX_BYTES) throw Error('Local citation exceeds 4 MiB');
  const text = new TextDecoder('utf-8', {fatal:true}).decode(bytes);
  return {value:parseDataset(text, relative), metadata:{source:relative, sha256_lf:digest(text), mode:'local_snapshot'}};
}

async function readPublicJson(relative, fetchImpl) {
  const url = ORIGIN + '/' + relative;
  const deadline = performance.now() + TIMEOUT_MS, signal = AbortSignal.timeout(TIMEOUT_MS);
  const options = {redirect:'error', signal, headers:{Accept:'application/json'}};
  let response, recovery;
  for (let attempt = 1; attempt <= 2; attempt++) {
    signal.throwIfAborted();
    if (performance.now() >= deadline) throw Error('Public export deadline expired: ' + relative);
    response = await fetchImpl(url, options);
    if (response.ok) break;
    if (response.status !== 503 || attempt === 2) {
      await releaseErrorBody(response);
      throw Error('Public export returned HTTP ' + response.status + ': ' + relative
        + (attempt === 2 ? ' (after one bounded retry)' : ''));
    }
    if (response.url !== url) {
      await releaseErrorBody(response);
      throw Error('Unexpected public export URL');
    }
    let delay;
    try { delay = retryDelay(response.headers.get('retry-after')); }
    catch (error) { await releaseErrorBody(response); throw error; }
    if (delay >= deadline - performance.now()) {
      await releaseErrorBody(response);
      throw Error('Retry-After exceeds remaining public export deadline: ' + relative);
    }
    if (!await ordinary503(response, signal)) throw Error('Public export HTTP 503 safety state is unclear; not retried');
    if (delay >= deadline - performance.now()) throw Error('Retry-After exceeds remaining public export deadline: ' + relative);
    await wait(delay, undefined, {signal});
    recovery = {attempts:2, initial_http_status:503, delay_ms:delay,
      retry_after:response.headers.get('retry-after')};
  }
  // No arbitrary redirects, alternate hosts, credentials or query parameters.
  if (response.url !== url || new URL(response.url).origin !== ORIGIN) throw Error('Unexpected public export URL');
  if (!/^application\/json(?:;|$)/i.test(response.headers.get('content-type') || '')) throw Error('Public export is not JSON');
  const declared = Number(response.headers.get('content-length'));
  if (Number.isFinite(declared) && declared > MAX_BYTES) throw Error('Public export exceeds 4 MiB');
  if (!response.body) throw Error('Public export has no body');
  const reader = response.body.getReader();
  const chunks = [];
  let size = 0;
  try {
    for (;;) {
      const {done, value} = await reader.read();
      if (done) break;
      size += value.byteLength;
      if (size > MAX_BYTES) { await reader.cancel(); throw Error('Public export exceeds 4 MiB'); }
      chunks.push(value);
    }
  } finally { reader.releaseLock(); }
  const text = new TextDecoder('utf-8', {fatal:true}).decode(Buffer.concat(chunks));
  return {value:parseDataset(text, relative), metadata:{source:url, sha256_lf:digest(text), mode:'public_https',
    etag:response.headers.get('etag'), last_modified:response.headers.get('last-modified'), http_status:response.status,
    ...(recovery ? {recovery} : {})}};
}

async function loadLive(fetchImpl = globalThis.fetch) {
  const entries = await Promise.all(Object.entries(PATHS).map(async ([key, relative]) => [key, await fetchDataset(relative, fetchImpl)]));
  const data = {}, datasets = {};
  for (const [key, loaded] of entries) { data[key] = loaded.value; datasets[key] = loaded.metadata; }
  return {...data, retrieval:{mode:'public_https', retrieved_at:new Date().toISOString(), datasets}};
}

// Resolve exact native graph keys locally. Never open caller-supplied URLs.
function validS2(id) {
  return typeof id === 'string' && /^[0-9a-f]{40}$/.test(id);
}
function validOpenAlex(url) {
  return typeof url === 'string' && /^https:\/\/openalex\.org\/W[1-9][0-9]*$/.test(url);
}
const DOI_RESOLVER = /^https:\/\/(?:dx\.)?doi\.org\//i;
function formalDoiKey(value) {
  if (typeof value !== 'string') return null;
  if (DOI_RESOLVER.test(value)) {
    try { value = decodeURIComponent(value.replace(DOI_RESOLVER, '')); }
    catch { return null; }
  } else {
    value = value.replace(/^doi:/i, '');
  }
  return /^10\.[0-9]{4,9}\/[-._;()/:0-9a-z]+$/i.test(value) ? value.toLowerCase() : null;
}
function graphKeys(work) {
  const keys = [], s2 = work.semantic_scholar_id, oa = work.openalex_id;
  if (validS2(s2)) keys.push(s2, 'https://www.semanticscholar.org/paper/' + s2,
    'http://www.semanticscholar.org/paper/' + s2);
  if (validOpenAlex(oa)) keys.push(oa, oa.split('/').pop());
  // Use explicit work IDs consistent with any valid provenance fields.
  // Firecrawl and OpenAlex use different representations.
  const {identifiers} = primarySources(work);
  const {pmid, pmcid} = identifiers;
  if (pmid && work.pmid === pmid) {
    const base = 'https://pubmed.ncbi.nlm.nih.gov/' + pmid;
    keys.push('pmid:' + pmid, base, base + '/');
  }
  if (pmcid && work.pmcid === pmcid) {
    const base = 'https://pmc.ncbi.nlm.nih.gov/articles/' + pmcid;
    keys.push('pmcid:' + pmcid, pmcid, base, base + '/',
      'https://www.ncbi.nlm.nih.gov/pmc/articles/' + pmcid.slice(3));
  }
  return keys;
}

function primarySources(work) {
  const issues = [], routes = [];
  const present = value => value !== null && value !== undefined && value !== '';
  // Read explicit identity/link fields and reviewed same-DOI repository routes.
  // Never infer article identity from arbitrary source URLs or display labels.
  const provenance = Array.isArray(work.provenance) ? work.provenance
    .map((value,index) => ({value,path:`work.provenance[${index}]`}))
    : [{value:work.provenance,path:'work.provenance'}];
  const records = [{value:work,path:'work'}, ...provenance]
    .filter(row => row.value && typeof row.value === 'object' && !Array.isArray(row.value));
  const fields = key => records.filter(row => present(row.value[key]))
    .map(row => ({value:row.value[key],field:row.path + '.' + key}));
  const issue = (field,reason,source_fields) => issues.push({field,reason,...(source_fields ? {source_fields} : {})});
  function https(value) {
    if (typeof value !== 'string' || !value || value !== value.trim()) return null;
    try {
      const url = new URL(value);
      return url.protocol === 'https:' && !url.username && !url.password ? url : null;
    } catch { return null; }
  }
  const idFormat = {pmid:/^[1-9][0-9]{0,9}$/,pmcid:/^PMC[1-9][0-9]{0,9}$/i};
  function identifier(key,urlKey) {
    const claims = [];
    for (const row of fields(key)) {
      const value = typeof row.value === 'string' ? row.value.trim()
        : Number.isSafeInteger(row.value) && row.value > 0 ? String(row.value) : '';
      if (!idFormat[key].test(value)) issue(row.field,'invalid_identifier');
      else claims.push({value:key === 'pmcid' ? value.toUpperCase() : value,field:row.field});
    }
    for (const row of fields(urlKey)) {
      const url = https(row.value);
      const match = url && !url.search && !url.hash && (key === 'pmid'
        ? url.hostname === 'pubmed.ncbi.nlm.nih.gov' && url.pathname.match(/^\/([1-9][0-9]{0,9})\/?$/)
        : url.hostname === 'pmc.ncbi.nlm.nih.gov' && url.pathname.match(/^\/articles\/(PMC[1-9][0-9]{0,9})\/?$/i));
      if (!match) issue(row.field,'invalid_database_url');
      else claims.push({value:key === 'pmcid' ? match[1].toUpperCase() : match[1],field:row.field});
    }
    const values = [...new Set(claims.map(row => row.value))];
    if (values.length > 1) {
      issue(key,'conflicting_identifiers',claims.map(row => row.field));
      return {value:null,source_fields:[]};
    }
    return {value:values[0] || null,source_fields:claims.map(row => row.field)};
  }
  const pmid = identifier('pmid','pubmed_url'), pmcid = identifier('pmcid','pmc_url');
  const pubmed = pmid.value ? `https://pubmed.ncbi.nlm.nih.gov/${pmid.value}/` : null;
  const pmc = pmcid.value ? `https://pmc.ncbi.nlm.nih.gov/articles/${pmcid.value}/` : null;
  if (pubmed) routes.push({provider:'PubMed',kind:'database_record',url:pubmed,source_fields:pmid.source_fields,availability:'not_checked'});
  if (pmc) routes.push({provider:'PMC',kind:'full_text_archive',url:pmc,source_fields:pmcid.source_fields,availability:'not_checked'});
  const publisherFields = fields('publisher_url'), validPublishers = [];
  for (const row of publisherFields) {
    const url = https(row.value);
    if (!url) { issue(row.field,'invalid_https_url'); continue; }
    if (['pubmed.ncbi.nlm.nih.gov','pmc.ncbi.nlm.nih.gov'].includes(url.hostname)) {
      issue(row.field,'database_url_in_publisher_field'); continue;
    }
    if (['doi.org','dx.doi.org'].includes(url.hostname)) {
      let doi = null;
      try { doi = decodeURIComponent(url.pathname.slice(1)); } catch {}
      if (!doi) { issue(row.field,'invalid_doi_url'); continue; }
      if (typeof work.doi !== 'string' || doi.toLowerCase() !== work.doi.toLowerCase()) {
        issue(row.field,'conflicting_doi_url'); continue;
      }
    }
    validPublishers.push({...row,url:url.href});
  }
  // The explicit work identity field is the preferred source. Only use a
  // provenance fallback when that field is missing or invalid; do not guess
  // between different fallback locations.
  let publisher = validPublishers.find(row => row.field === 'work.publisher_url') || null;
  if (!publisher) {
    const alternatives = [...new Set(validPublishers.map(row => row.url))];
    if (alternatives.length === 1) publisher = validPublishers[0];
    else if (alternatives.length > 1) issue('publisher_url','conflicting_fallback_urls',validPublishers.map(row => row.field));
  }
  if (publisher) {
    const resolver = ['doi.org','dx.doi.org'].includes(new URL(publisher.url).hostname);
    routes.push({provider:resolver ? 'DOI' : 'Publisher',kind:resolver ? 'doi_resolver' : 'publisher_source',
      url:publisher.url,source_fields:[publisher.field],availability:'not_checked'});
  }
  // Optional file fields are explicitly null in the public question export.
  // A registered file has a separate version and licence from the landing page.
  const fileIdentity = work.evidence_status === 'reviewed_v2'
    && typeof work.doi === 'string' && /^10\.\d{4,9}\/\S+$/.test(work.doi)
    && typeof work.doi_url === 'string' && work.doi_url.toLowerCase() === 'https://doi.org/' + work.doi.toLowerCase()
    && (!present(work.provenance?.doi_url) || work.provenance.doi_url === work.doi_url)
    && /^[a-z0-9][a-z0-9-]*$/.test(work.id)
    && work.paper_url === `${ORIGIN}/papers/${work.id}.html`;
  const pdf = work.fulltext_pdf;
  const remote = https(pdf?.url);
  const registeredPublisherFile = fileIdentity && remote && remote.origin !== ORIGIN
    && !remote.port && !remote.search && !remote.hash && remote.href === pdf.url
    && pdf.url === work.publisher_pdf_url && pdf.source_url === publisher?.url
    && remote.origin === https(pdf.source_url)?.origin
    && (pdf.version === 'article_in_press'
      ? pdf.source_url.endsWith('/' + work.doi.split('/').at(-1)) && pdf.url === pdf.source_url + '_reference.pdf'
      : pdf.version === 'version_of_record' && work.provenance?.official_pdf_url === pdf.url
        && work.provenance?.publisher_ojs_url === pdf.source_url
        && pdf.source_url.endsWith('/' + work.doi.split('/').at(-1)));
  if (work.publisher_pdf_url != null && !registeredPublisherFile) {
    const url = https(work.publisher_pdf_url), source = work.provenance;
    const key = ['publisher_pdf_url', 'formal_pdf_url']
      .find(field => source?.[field] === work.publisher_pdf_url);
    const doi = typeof work.doi === 'string' && /^10\.\d{4,9}\/\S+$/.test(work.doi)
      ? 'https://doi.org/' + work.doi.toLowerCase() : null;
    // A PDF can carry a different notice from the publisher's HTML page.
    const pdfNotice = source && (Object.hasOwn(source, 'publisher_pdf_license')
      || Object.hasOwn(source, 'publisher_pdf_license_url'));
    const licenseField = pdfNotice ? 'publisher_pdf_license' : 'license';
    const license = source?.[licenseField];
    const licenseUrl = https(source?.[licenseField + '_url']);
    const publisherDigest = source?.publisher_pdf_sha256;
    const validDigest = typeof publisherDigest === 'string' && /^[0-9a-f]{64}$/.test(publisherDigest);
    if (work.evidence_status !== 'reviewed_v2'
        || !['Article', 'Letter', 'Correspondence'].includes(work.type)
        || !url || url.hostname === new URL(ORIGIN).hostname || url.port || url.search || url.hash
        || !key || !doi || https(work.doi_url)?.href.toLowerCase() !== doi
        || https(source.doi_url)?.href.toLowerCase() !== doi
        || typeof source.version_of_record !== 'string' || !source.version_of_record.trim()
        || typeof license !== 'string' || !license.trim()
        || ((pdfNotice || present(source.license_url)) && !licenseUrl)) {
      issue('work.publisher_pdf_url', 'invalid_same_work_publisher_pdf_route');
    } else if (!routes.some(route => route.url === url.href)) {
      if (present(publisherDigest) && (!validDigest || key !== 'publisher_pdf_url')) {
        issue('work.provenance.publisher_pdf_sha256', 'invalid_publisher_pdf_digest');
      }
      const verifiedDigest = validDigest && key === 'publisher_pdf_url';
      routes.push({
        provider:'Publisher',kind:'publisher_version_of_record_pdf',url:url.href,
        doi:work.doi,version:'version_of_record',version_context:source.version_of_record,license,
        ...(licenseUrl ? {license_url:licenseUrl.href} : {}),
        ...(verifiedDigest ? {sha256:publisherDigest} : {}),
        source_fields:['work.publisher_pdf_url','work.provenance.' + key,'work.provenance.doi_url',
          'work.provenance.version_of_record','work.provenance.' + licenseField,
          ...(licenseUrl ? ['work.provenance.' + licenseField + '_url'] : []),
          ...(verifiedDigest ? ['work.provenance.publisher_pdf_sha256'] : [])],
        availability:'not_checked',
      });
    }
  }
  for (const row of provenance) {
    if (!row.value || typeof row.value !== 'object') continue;
    const reviewedPreproof = row.path === 'work.provenance' && work.evidence_status === 'reviewed_v2'
      && present(row.value.original_preproof_url);
    if (!reviewedPreproof && !Object.hasOwn(row.value, 'reading_route')) continue;
    const urlKey = reviewedPreproof ? 'original_preproof_url' : 'url';
    const bindingKey = reviewedPreproof ? 'doi_url' : 'reading_route';
    const route = reviewedPreproof
      ? {kind:'institutional_repository_pdf',doi:work.doi,version:'journal_pre_proof'}
      : row.value.reading_route;
    const url = https(row.value[urlKey]);
    const reviewedDoiMatches = !reviewedPreproof || (typeof work.doi === 'string'
      && typeof row.value.doi_url === 'string'
      && row.value.doi_url.toLowerCase() === 'https://doi.org/' + work.doi.toLowerCase());
    if (!reviewedDoiMatches || !route || typeof route !== 'object' || Array.isArray(route)
        || Object.keys(route).sort().join(',') !== 'doi,kind,version'
        || route.kind !== 'institutional_repository_pdf'
        || typeof work.doi !== 'string' || typeof route.doi !== 'string'
        || !/^10\.\d{4,9}\/\S+$/.test(route.doi) || route.doi.toLowerCase() !== work.doi.toLowerCase()
        || !['journal_pre_proof','accepted_manuscript','version_of_record'].includes(route.version)
        || !url || !url.pathname.toLowerCase().endsWith('.pdf') || url.search || url.hash) {
      issue(row.path + '.' + (reviewedPreproof ? urlKey : bindingKey),'invalid_same_work_repository_route');
      continue;
    }
    if (routes.some(existing => existing.url === url.href && existing.version === route.version)) continue;
    routes.push({provider:'Institutional repository',kind:route.kind,url:url.href,
      doi:route.doi,version:route.version,
      source_fields:[row.path + '.' + urlKey,row.path + '.' + bindingKey],availability:'not_checked'});
  }
  const copyKey = 'researchgate_author_shared_copy_url';
  for (const row of provenance) {
    if (!present(row.value?.[copyKey])) continue;
    const field = row.path + '.' + copyKey;
    const url = https(row.value[copyKey]), doiUrl = row.value.doi_url;
    // Surface only the reviewed provenance role, bound to this work's formal DOI.
    if (typeof work.doi !== 'string' || !/^10\.\d{4,9}\/\S+$/.test(work.doi)
        || typeof doiUrl !== 'string' || doiUrl.toLowerCase() !== 'https://doi.org/' + work.doi.toLowerCase()
        || !url || url.hostname !== 'www.researchgate.net' || url.port || url.search || url.hash
        || !/^\/publication\/[1-9]\d*(?:_[A-Za-z0-9_-]+)?\/?$/.test(url.pathname)) {
      issue(field,'invalid_same_work_author_shared_route');
      continue;
    }
    if (routes.some(existing => existing.kind === 'author_shared_copy' && existing.url === url.href)) continue;
    routes.push({provider:'ResearchGate',kind:'author_shared_copy',url:url.href,doi:work.doi,
      source_fields:[field,row.path + '.doi_url'],availability:'not_checked'});
  }
  if (pmcid.value) {
    const archiveId = pmcid.value.slice(3);
    const cloudOrigin = 'https://pmc-oa-opendata.s3.amazonaws.com';
    for (const row of provenance) {
      const v2CloudField = row.path === 'work.provenance' && work.evidence_status === 'reviewed_v2'
        && present(row.value?.pmc_cloud_xml_url);
      if (!v2CloudField && row.value?.format !== 'Machine-readable full text (JATS XML)') continue;
      const key = v2CloudField ? 'pmc_cloud_xml_url' : 'url';
      const link = row.value[key];
      const url = https(link);
      if (!url || url.origin !== cloudOrigin || link !== cloudOrigin + url.pathname) continue;
      const versioned = url.pathname.match(/^\/(PMC[1-9][0-9]{0,9}\.[1-9][0-9]*)\/\1\.xml$/);
      if (!versioned || versioned[1].split('.')[0] !== pmcid.value
          || routes.some(route => route.url === url.href && route.kind === 'full_text_xml_cloud')) continue;
      routes.push({provider:'PMC',kind:'full_text_xml_cloud',url:url.href,archive_version:versioned[1],
        source_fields:[row.path + '.' + key,...pmcid.source_fields],availability:'not_checked'});
    }
    for (const row of provenance) {
      const v2OaiField = row.path === 'work.provenance' && work.evidence_status === 'reviewed_v2'
        && present(row.value?.pmc_oai_xml_url);
      const key = v2OaiField ? 'pmc_oai_xml_url' : 'url';
      const url = https(row.value?.[key]);
      if (!url || url.origin !== 'https://pmc.ncbi.nlm.nih.gov'
          || url.pathname !== '/api/oai/v1/mh/' || url.hash) continue;
      const query = url.searchParams;
      if ([...query.keys()].length !== 3 || query.get('verb') !== 'GetRecord'
          || query.get('metadataPrefix') !== 'pmc'
          || query.get('identifier') !== 'oai:pubmedcentral.nih.gov:' + archiveId) continue;
      routes.push({provider:'PMC',kind:'full_text_xml_oai',url:url.href,
        source_fields:[row.path + '.' + key,...pmcid.source_fields],availability:'not_checked'});
      break;
    }
    routes.push({provider:'PMC',kind:'full_text_xml_api',
      url:`https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi?db=pmc&id=${archiveId}&retmode=xml`,
      source_fields:pmcid.source_fields,availability:'not_checked'});
  }
  if (pdf != null) {
    const acceptedManuscript = pdf?.version === 'publisher_accepted_manuscript';
    const versionOfRecord = pdf?.version === 'version_of_record';
    const url = https(pdf?.url), source = https(pdf?.source_url);
    const archive = url?.href.match(/^https:\/\/pmc-oa-opendata\.s3\.amazonaws\.com\/((PMC\d+)\.[1-9]\d*)\/\1\.pdf$/);
    const notice = work.provenance?.license?.match?.(/\bCC (BY(?:-NC)?(?:-ND|-SA)?) 4\.0\b/i)?.[1];
    const archiveLicense = work.provenance?.license_url
      || (notice && 'https://creativecommons.org/licenses/' + notice.toLowerCase() + '/4.0/');
    const cloud = archive && archive[2] === pmcid.value && versionOfRecord
      && pdf.license_url === archiveLicense
      && pdf.url === url.href && pdf.source_url === pdf.url.replace(/\.pdf$/, '.xml');
    const existing = routes.find(r => r.kind === 'publisher_version_of_record_pdf' && r.url === pdf.url);
    // An article-level PMC notice can differ from the publisher's file.
    const publisherCopy = existing && versionOfRecord && pdf.source_url === existing.url
      && (existing.license_url === pdf.license_url ||
          (pmcid.value && /article-level licen[cs]e in PMC/i.test(existing.license)));
    const manuscript = work.provenance?.accepted_manuscript_url;
    const hosted = url?.href === `${ORIGIN}/papers/${work.id}.pdf`
      && pdf.url === url.href && (manuscript ? acceptedManuscript && manuscript === pdf.url : versionOfRecord)
      && source?.origin === ORIGIN && /^\/assets\/fulltext\/[A-Za-z0-9._-]+\.pdf$/.test(source.pathname)
      && source.href === pdf.source_url && !source.search && !source.hash
      && (/\bCC BY-NC 4\.0\b/.test(work.provenance?.license)
        ? versionOfRecord && pdf.license_url === 'https://creativecommons.org/licenses/by-nc/4.0/'
        : pdf.license_url === 'https://creativecommons.org/licenses/by/4.0/');
    if (!pdf || typeof pdf !== 'object' || Array.isArray(pdf)
        || Object.keys(pdf).sort().join(',') !== 'license_url,sha256,source_url,url,version'
        || !fileIdentity || !(hosted || cloud || registeredPublisherFile || publisherCopy)
        || typeof pdf.license_url !== 'string'
        || !/^https:\/\/creativecommons\.org\/licenses\/by(?:-nc)?(?:-nd|-sa)?\/4\.0\/$/.test(pdf.license_url)
        || typeof pdf.sha256 !== 'string' || !/^[0-9a-f]{64}$/.test(pdf.sha256)) {
      issue('work.fulltext_pdf', acceptedManuscript
        ? 'invalid_same_work_licensed_accepted_manuscript' : 'invalid_same_work_licensed_pdf');
    } else if (existing) {
      if (existing.sha256 && existing.sha256 !== pdf.sha256) {
        issue('work.fulltext_pdf', 'conflicting_publisher_pdf_digest');
        delete existing.sha256;
      } else {
        existing.sha256 = pdf.sha256;
      }
      existing.source_fields.push('work.fulltext_pdf');
      existing.file_license_url = pdf.license_url;
    } else {
      const kind = cloud ? 'pmc_archive_pdf' : registeredPublisherFile
        ? (versionOfRecord ? 'publisher_record_pdf' : 'publisher_article_in_press_pdf')
        : (versionOfRecord ? 'licensed_version_of_record_pdf' : 'licensed_accepted_manuscript_pdf');
      const route = {
        provider:cloud ? 'PMC' : registeredPublisherFile ? 'Publisher' : 'Author site',kind,
        url:url.href,doi:work.doi,version:acceptedManuscript ? 'accepted_manuscript' : pdf.version,
        license_url:pdf.license_url,sha256:pdf.sha256,
        ...(!acceptedManuscript ? {source_url:source.href} : {}),
        source_fields:['work.fulltext_pdf','work.paper_url','work.doi_url',
          ...(cloud ? pmcid.source_fields : registeredPublisherFile ? ['work.publisher_pdf_url','work.publisher_url'] : [])],
        availability:'not_checked',
      };
      // Keep the existing PMC XML API fallback last when the VoR is available.
      if (versionOfRecord && routes.at(-1)?.kind === 'full_text_xml_api') {
        routes.splice(-1, 0, route);
      } else {
        routes.push(route);
      }
    }
  }
  if (work.fulltext_text != null) {
    const t = work.fulltext_text, url = https(t.url);
    if (!fileIdentity || t.doi !== work.doi || t.version !== 'publisher_html_text_extract'
        || t.content_type !== 'text/plain' || t.license_url !== 'https://creativecommons.org/licenses/by/4.0/'
        || !url || url.origin !== ORIGIN || t.url !== ORIGIN + url.pathname
        || !/^\/assets\/fulltext\/[A-Za-z0-9._-]+\.txt$/.test(url.pathname)
        || !publisher || t.source_url !== publisher.url || work.provenance?.archived_publisher_article_text_url !== t.url
        || work.provenance?.doi_url !== work.doi_url || typeof t.sha256 !== 'string' || !/^[a-f0-9]{64}$/.test(t.sha256)
        || typeof t.captured_at !== 'string' || !/^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$/.test(t.captured_at)
        || !Number.isFinite(Date.parse(t.captured_at)) || typeof t.scope !== 'string' || !t.scope.trim()) {
      issue('work.fulltext_text','invalid_bound_publisher_text');
    } else {
      routes.push({provider:'Author site',kind:'archived_publisher_text',url:t.url,source_url:t.source_url,
        doi:t.doi,version:t.version,license_url:t.license_url,sha256:t.sha256,scope:t.scope,captured_at:t.captured_at,
        source_fields:['work.fulltext_text','work.provenance.archived_publisher_article_text_url','work.doi_url'],
        availability:'not_checked'});
    }
  }
  if (work.fulltext_html != null) {
    const text = work.fulltext_html;
    const pdf = routes.find(route => route.kind === 'licensed_accepted_manuscript_pdf');
    const source = pdf && https(work.fulltext_pdf.source_url);
    const url = https(text?.url);
    const expectedUrl = source && source.href.replace(/\.pdf$/, '-aam.html');
    if (!text || typeof text !== 'object' || Array.isArray(text)
        || Object.keys(text).sort().join(',') !== 'doi,license_url,sha256,source_pdf_sha256,source_pdf_url,url,version'
        || !pdf || text.doi !== pdf.doi || text.version !== work.fulltext_pdf.version
        || text.source_pdf_url !== pdf.url || text.source_pdf_sha256 !== pdf.sha256
        || text.license_url !== pdf.license_url || url?.href !== expectedUrl
        || typeof text.sha256 !== 'string' || !/^[0-9a-f]{64}$/.test(text.sha256)) {
      issue('work.fulltext_html','invalid_bound_manuscript_text_route');
    } else {
      routes.push({provider:'Author site',kind:'licensed_accepted_manuscript_html',
        url:url.href,doi:text.doi,version:text.version,license_url:text.license_url,
        sha256:text.sha256,source_pdf_url:text.source_pdf_url,source_pdf_sha256:text.source_pdf_sha256,
        source_fields:['work.fulltext_html','work.fulltext_pdf','work.paper_url','work.doi_url'],availability:'not_checked'});
    }
  }
  const identifiers = {pmid:pmid.value,pmcid:pmcid.value};
  const openAlexId = work.openalex_id;
  if (openAlexId !== null && openAlexId !== undefined) {
    if (validOpenAlex(openAlexId)) {
      identifiers.openalex_id = openAlexId;
    } else {
      issue('work.openalex_id','invalid_identifier');
    }
  }
  if (work.semantic_scholar_id != null) {
    if (validS2(work.semantic_scholar_id)) identifiers.semantic_scholar_id = work.semantic_scholar_id;
    else issue('work.semantic_scholar_id','invalid_identifier');
  }
  return {identifiers,reading_routes:routes,metadata_issues:issues,
    links:{pubmed_url:pubmed,pmc_url:pmc,publisher_url:publisher ? publisher.url : null}};
}

function createClient(questions, searchCorpus, retrieval = {}) {
  if (questions.version !== 1 || questions.discovery_version !== 2 || !Array.isArray(questions.works)
      || !Array.isArray(questions.all_questions) || searchCorpus.version !== 1 || !Array.isArray(searchCorpus.documents)) {
    throw Error('Unsupported public discovery contract');
  }
  const works = new Map(), qas = new Map(), workByUrl = new Map(), qaByUrl = new Map();
  const workByEvidenceCsv = new Map(), workByGraphKey = new Map(), workByDoi = new Map();
  for (const work of questions.works) {
    if (!work.id || works.has(work.id) || typeof work.title !== 'string' || !Array.isArray(work.limitations)
        || !Array.isArray(work.key_findings)) throw Error('Invalid or duplicate work identity');
    validateAuthorEvidenceNote(work);
    if (work.evidence_status === 'reviewed_v2' && (!work.evidence_scope || !Array.isArray(work.evidence_scope.does_not_establish))) {
      throw Error('Reviewed work lacks complete evidence scope');
    }
    if (work.evidence_status === 'reviewed_v2' && (!work.study_profile
        || work.study_profile.profile_type !== work.profile_type
        || work.study_profile_source !== work.gold_source + '#/study_profile'
        || (work.model_profile && work.model_profile_source !== work.gold_source + '#/model_profile')
        || work.key_findings.some(ref => typeof ref.claim !== 'string'
          || typeof ref.context !== 'string' || !Array.isArray(ref.evidence)))) {
      throw Error('Reviewed work lacks complete source-bound profile or findings; refresh the public export');
    }
    if (!work.paper_url || workByUrl.has(work.paper_url)) throw Error('Invalid or duplicate canonical work URL');
    works.set(work.id, work); workByUrl.set(work.paper_url, work);
    const doi = formalDoiKey(work.doi);
    if (doi) {
      // One DOI can identify multiple signed letters. Reserve it even for an
      // ineligible row so a conflicting catalog entry cannot claim the alias.
      const provenance = Array.isArray(work.provenance) ? work.provenance : [work.provenance];
      const links = [work.doi_url, ...provenance.map(row => row?.doi_url).filter(Boolean)];
      const eligible = work.type === 'Article' && work.narrative_genre !== 'correspondence'
        && links.every(url => typeof url === 'string' && DOI_RESOLVER.test(url) && formalDoiKey(url) === doi);
      workByDoi.set(doi, eligible && !workByDoi.has(doi) ? work : null);
    }
    for (const key of graphKeys(work)) {
      workByGraphKey.set(key, workByGraphKey.has(key) ? null : work);
    }
  }
  for (const qa of questions.all_questions) {
    const work = works.get(qa.work_id);
    if (!qa.id || qas.has(qa.id) || !work || work.evidence_status !== 'reviewed_v2'
        || typeof qa.question !== 'string' || typeof qa.answer !== 'string' || !Array.isArray(qa.evidence_refs)) {
      throw Error('Invalid question-to-work relationship');
    }
    const expectedUrl = work.paper_url + '#qa-' + qa.qa_index;
    const refs = new Set(work.key_findings.map(ref => ref.id));
    if (qa.answer_url !== expectedUrl || qaByUrl.has(qa.answer_url)
        || qa.evidence_refs.some(ref => !refs.has(ref))
        || qa.evidence_refs_status !== (qa.evidence_refs.length ? 'resolved' : 'not_encoded')
        || crypto.createHash('sha256').update(qa.answer, 'utf8').digest('hex') !== qa.answer_sha256) {
      throw Error('Invalid question evidence, anchor or answer hash');
    }
    qas.set(qa.id, qa); qaByUrl.set(qa.answer_url, qa);
  }
  // Independent static files may be cached at different deployment versions.
  // Refuse a mixed snapshot rather than joining a stale search hit to an answer.
  const seenQaDocuments = new Set();
  for (const document of searchCorpus.documents) {
    if (document.result_kind === 'resource' && typeof document.url === 'string'
        && document.url.startsWith(EVIDENCE_CSV_ROOT)
        && /^[a-z0-9-]+\.csv$/.test(document.url.slice(EVIDENCE_CSV_ROOT.length))) {
      const parent = workByUrl.get(document.parent_url);
      const work = parent?.doi && parent.doi === document.source_doi ? parent : null;
      // Several passages can share a table URL. Resolve it only if they agree on the formal work.
      if (!workByEvidenceCsv.has(document.url)) workByEvidenceCsv.set(document.url, work);
      else if (workByEvidenceCsv.get(document.url) !== work) workByEvidenceCsv.set(document.url, null);
    }
    if (document.result_kind !== 'paper' || document.category !== 'Q&A') continue;
    const qa = qaByUrl.get(document.url);
    const work = qa && works.get(qa.work_id);
    if (!qa || seenQaDocuments.has(document.url)
        || document.text !== qa.question + '\n' + qa.answer
        || document.doi !== work.doi || document.title !== work.title) {
      throw Error('Search corpus and reviewed Q&A export do not match: stale, duplicate or unknown answer route');
    }
    seenQaDocuments.add(document.url);
  }
  if (seenQaDocuments.size !== qas.size || [...qaByUrl.keys()].some(url => !seenQaDocuments.has(url))) {
    throw Error('Search corpus and reviewed Q&A export do not match: missing reviewed answer route');
  }
  // Compare the shared scientific context as well as answers. Profiles are
  // carried only by the single questions snapshot; they are not joined from
  // search excerpts. No source or denominator is inferred from nearest text.
  for (const work of works.values()) {
    if (work.evidence_status !== 'reviewed_v2') continue;
    const shared = [
      ...work.key_findings.map(ref => ({url:ref.evidence_url,
        categories:['Key finding','Key argument'],
        text:[ref.claim,ref.context,...ref.evidence.flatMap(row => [row.label,row.value]),ref.source_locator].filter(Boolean).join('\n')})),
      {url:work.paper_url + '#ev-scope',categories:['Evidence scope — supports'],text:work.evidence_scope.supports.join('\n')},
      {url:work.paper_url + '#ev-scope',categories:['Limitations — does not establish'],text:work.evidence_scope.does_not_establish.join('\n')},
      {url:work.paper_url + '#ev-scope',categories:['Limitations'],text:work.limitations.join('\n')}
    ];
    for (const expected of shared) {
      const matches = searchCorpus.documents.filter(doc => doc.result_kind === 'paper'
        && doc.url === expected.url && expected.categories.includes(doc.category));
      if (matches.length !== 1 || matches[0].text !== expected.text
          || matches[0].doi !== work.doi || matches[0].title !== work.title) {
        throw Error('Search corpus and reviewed work context do not match: stale or missing finding/scope');
      }
    }
  }
  const engine = createEngine(MiniSearch, searchCorpus);
  function evidenceUnit(work) {
    return {id:work.doi ? 'doi:' + work.doi : 'site_record:' + work.id,
      doi:work.doi || null, multiple_representations_are_not_independent_studies:true};
  }
  function fetchRecord(id) {
    const doi = formalDoiKey(id);
    const qa = doi ? null : qas.get(id) || null;
    const work = qa ? works.get(qa.work_id)
      : doi ? workByDoi.get(doi) : works.get(id) || workByEvidenceCsv.get(id) || workByGraphKey.get(id);
    if (!work) throw Error('Unknown stable evidence ID: ' + id);
    const supporting = qa ? qa.evidence_refs.map(id => work.key_findings.find(ref => ref.id === id)) : [];
    const primary = primarySources(work);
    return clone({
      id:qa ? qa.id : work.id, work_id:work.id, source_kind:SOURCE_KIND,
      source_description:'Author-maintained explanation of an existing work; cite the original work using its stated publication type and available identifiers.',
      evidence_unit:evidenceUnit(work),
      publication:{title:work.title, doi:work.doi || null, type:work.type, year:work.year, journal:work.journal,
        authors:work.authors, paper_geo_status:work.paper_geo_status, evidence_status:work.evidence_status},
      question:qa ? qa.question : null, answer:qa ? qa.answer : null,
      evidence_refs:qa ? qa.evidence_refs : [], evidence_refs_status:qa ? qa.evidence_refs_status : 'not_applicable',
      supporting_evidence:supporting,
      work_key_findings:qa ? [] : work.key_findings,
      available_questions:qa ? [] : questions.all_questions.filter(row => row.work_id === work.id)
        .map(row => ({id:row.id, question:row.question, answer_url:row.answer_url,
          evidence_refs_status:row.evidence_refs_status})),
      study_type:{publication_type:work.type, profile_type:work.profile_type || null,
        narrative_genre:work.narrative_genre || null, scientific_role:work.scientific_role || null,
        evidence_position:work.evidence_position || null},
      study_profile:work.study_profile || null,
      model_profile:work.model_profile || null,
      primary_sources:{identifiers:primary.identifiers,reading_routes:primary.reading_routes,metadata_issues:primary.metadata_issues},
      links:{canonical_paper_url:work.paper_url, answer_url:qa ? qa.answer_url : null,
        markdown_url:work.markdown_url, original_doi_url:work.doi_url || null,
        publisher_url:primary.links.publisher_url, pubmed_url:primary.links.pubmed_url, pmc_url:primary.links.pmc_url,
        citation_bibtex_url:work.citation_bibtex_url || null,
        citation_ris_url:work.citation_ris_url || null, citation_csl_json_url:work.citation_csl_json_url || null,
        gold_source_url:work.gold_source_url || null},
      provenance:work.provenance || null,
      ...(work.trial_registry_context ? {trial_registry_context:work.trial_registry_context} : {}),
      source_pointers:{gold_source:work.gold_source || null, scope_source:work.scope_source || null,
        study_profile_source:work.study_profile_source || null,
        model_profile_source:work.model_profile_source || null,
        question_source:qa ? qa.question_source : null, answer_source:qa ? qa.answer_source : null},
      content_version:{...retrieval, gold_content_sha256_from_export:work.gold_content_sha256 || null,
        answer_sha256:qa ? qa.answer_sha256 : null, answer_sha256_verified:Boolean(qa)},
      ...(Object.hasOwn(work, 'author_evidence_note') ? {author_evidence_note:work.author_evidence_note} : {}),
      evidence_scope:work.evidence_scope, available_scope:work.scope || null,
      limitations:work.limitations,
      interpretation:'Text and context are returned unchanged. Retrieval relevance does not validate a query premise or establish treatment benefit.'
    });
  }
  function searchRecords(query, limit = 5) {
    if (typeof query !== 'string' || !query.trim()) throw Error('A non-empty query is required');
    if (!Number.isInteger(limit) || limit < 1 || limit > 100) throw Error('Invalid display limit');
    const result = engine(query);
    const format = hit => {
      const work = workByUrl.get(hit.url.split('#')[0]);
      const qa = qaByUrl.get(hit.url);
      // A verified study table can supply the same context as fetch(table.url).
      // Keep the resource distinct from its parent paper and its publication DOI.
      const tableWork = hit.result_kind === 'resource' ? workByEvidenceCsv.get(hit.url) : null;
      return {id:qa ? qa.id : work?.id ?? tableWork?.id ?? null,
        record_kind:qa ? 'reviewed_question' : work ? 'work' : hit.result_kind,
        title:hit.title, doi:hit.doi || null, publication_type:work ? work.type : null,
        evidence_status:work ? work.evidence_status : null, evidence_unit:work ? evidenceUnit(work) : null,
        url:hit.url, matched_section:hit.category, matched_text:hit.text,
        ...(hit.doiMatch ? {doi_match:clone(hit.doiMatch)} : {}),
        limitation:Boolean(hit.limitation), match_group:hit.matchGroup,
        fetch_context_available:Boolean(work || tableWork),
        ...(hit.result_kind === 'resource' ? {resource_type:hit.resource_type,
          parent_url:hit.parent_url, source_doi:hit.source_doi || null} : {}),
        ...(hit.resultContext?.length ? {result_context:clone(hit.resultContext)} : {}),
        ...(hit.queryCoverage ? {query_coverage:{...clone(hit.queryCoverage),
          interpretation:'Partial lexical matching only. Unmatched terms may include a different entity or intervention; verify them before using this record. Matched terms do not validate the query premise. This is not entity recognition, semantic coverage or proof that absent terms are scientifically false.'}} : {})};
    };
    return clone({source_kind:SOURCE_KIND, channel:'explicitly_connected_readonly_client', query,
      query_transmitted_to_source:false, natural_discovery_proven:false,
      ranking:'MiniSearch question/answer lexical relevance with English word-form normalization; not evidence strength or a generated scientific answer',
      best_matches:result.bestMatches.slice(0,limit).map(format),
      broader_related:result.broaderRelated.slice(0,limit).map(format),
      total_best_matches:result.bestMatches.length, total_broader_related:result.broaderRelated.length,
      content_version:retrieval,
      context_requirement:'Use fetch with a returned stable ID or a study-level evidence CSV URL to retrieve the formal paper, scope and source locators. Cite the original paper.'});
  }
  // Only the calling research task selects evidence. Neither search nor fetch
  // creates an adoption event. Rebuild citations from the same verified export.
  function compose(ids) {
    if (!Array.isArray(ids) || !ids.every(id => typeof id === 'string' && id.trim())) {
      throw Error('Expected an array of selected answer or finding IDs');
    }
    const references = [], byDoi = new Map();
    const claims = ids.map(id => {
      const [key, finding, ...extra] = id.split('#');
      const qa = qas.get(key);
      if (extra.length || (qa ? finding !== undefined : !/^KF[1-9]\d*$/.test(finding || ''))) {
        throw Error('Select an answer ID or a work ID with #KF number');
      }
      const work = works.get(qa ? qa.work_id : key);
      if (!work || work.evidence_status !== 'reviewed_v2' || !work.doi ||
          work.doi_url !== 'https://doi.org/' + work.doi || !work.authors?.length ||
          !work.title || !work.journal || !work.year) throw Error('Missing formal paper or reviewed evidence');
      const keys = qa ? qa.evidence_refs : [finding];
      const direct = typeof qa?.source_locator === 'string' && qa.source_locator.trim();
      if (!keys.length && !direct) throw Error('Missing reviewed source locator for ' + id);
      const evidence = keys.map(k => {
        const matches = work.key_findings.filter(f => f.id === k);
        const f = matches[0];
        if (matches.length !== 1 || !f.source_locator?.trim() || !f.claim.trim() ||
            f.evidence_url !== work.paper_url + '#' + k.toLowerCase()) {
          throw Error('Unresolved or mismatched finding for ' + id);
        }
        return f;
      });
      const doi = work.doi.toLowerCase();
      let entry = byDoi.get(doi);
      if (entry && entry.work_id !== work.id) throw Error('Ambiguous signed unit for DOI');
      if (!entry) {
        const names = work.authors.slice(0, 3).join(', ') + (work.authors.length > 3 ? ', et al.' : '.');
        const pmid = work.pmid ? ' PMID ' + work.pmid + '.' : '';
        entry = {number:references.length + 1, work_id:work.id, doi, pmid:work.pmid || null,
          pmcid:work.pmcid || null, type:work.type, csl_json:work.citation_csl_json_url,
          text:names + ' ' + work.title + ' [' + work.type + ']. ' + work.journal + '. ' +
            work.year + '.' + pmid + ' ' + work.doi_url};
        references.push(entry);
        byDoi.set(doi, entry);
      }
      const text = qa ? qa.answer : [evidence[0].claim, evidence[0].context].filter(Boolean).join(' ');
      const locations = evidence.map(f => ({kind:'finding', id:f.id, locator:f.source_locator,
        evidence_url:f.evidence_url}));
      // Some answers cite a primary passage directly, with no matching finding.
      // Keep that locator distinct. Never infer a finding or a PMC fragment.
      if (direct) locations.unshift({kind:'answer', id:qa.id, locator:qa.source_locator,
        evidence_url:qa.answer_url});
      return {id, doi, reference:entry.number, text, question:qa?.question || null,
        read_from:qa ? qa.answer_url : evidence[0].evidence_url, locations};
    });
    const body = claims.map(c => (c.question ? c.question + '\n\n' : '') + c.text + ' [' + c.reference + ']');
    const bibliography = references.map(r => '[' + r.number + '] ' + r.text);
    return {source_kind:SOURCE_KIND, original_full_text_read:false, natural_discovery_proven:false,
      claims, references,
      markdown:claims.length ? [...body, '## References', ...bibliography].join('\n\n') : ''};
  }

  function verify(ids, output) {
    const expected = compose(ids);
    if (!require('node:util').isDeepStrictEqual(output, expected)) {
      throw Error('Evidence, locator, inline citation or reference differs from the selected records');
    }
    // Count covered selections, including repeated use of the same paper.
    // This measures citation retention in the exact extract, never retrieval.
    const retained = output.claims.filter((c, i) => {
      const ref = output.references[c.reference - 1];
      return c.id === ids[i] && c.locations.length && ref?.doi === c.doi &&
        output.markdown.includes(c.text + ' [' + c.reference + ']') &&
        output.markdown.includes('[' + c.reference + '] ' + ref.text);
    }).length;
    if (retained !== ids.length) throw Error('Incomplete claim-to-reference link');
    return {verified:true, claims:ids.length, references:output.references.length,
      retained, retention:ids.length ? retained / ids.length : null};
  }
  return {search:searchRecords, fetch:fetchRecord, compose, verify};
}

async function main(argv = process.argv.slice(2)) {
  const live = argv.includes('--live');
  const args = argv.filter(arg => arg !== '--live');
  if (!args.length || args[0] === '--help' || args[0] === '-h') {
    console.log('Read-only author evidence client (explicit opt-in; not natural AI adoption)\n'
      + '  node scripts/author_evidence_client.cjs search "question, concept or DOI" [--live]\n'
      + '  node scripts/author_evidence_client.cjs fetch <stable-id-or-graph-key-or-evidence-csv-url> [--live]\n'
      + '  node scripts/author_evidence_client.cjs compose [--live] < selection.json\n'
      + '  node scripts/author_evidence_client.cjs verify [--live] < delivery.json\n'
      + 'Default: current repository JSON snapshot. --live: two fixed public HTTPS JSON exports, no query upload.');
    return;
  }
  const writing = ['compose', 'verify'].includes(args[0]);
  if (writing ? args.length !== 1 : (!['search','fetch'].includes(args[0]) || args.length !== 2 || args.some(arg => arg.startsWith('--')))) {
    throw Error('Expected search <query>, fetch <id-or-graph-key-or-csv-url>, compose or verify, with optional --live');
  }
  const loaded = live ? await loadLive() : loadLocal();
  const client = createClient(loaded.questions, loaded.search, loaded.retrieval);
  if (writing) {
    const input = JSON.parse(fs.readFileSync(0, 'utf8').replace(/^\uFEFF/, ''));
    if (args[0] === 'verify') {
      console.log(JSON.stringify(client.verify(input.ids, input.output)));
    } else {
      const output = client.compose(input.ids);
      client.verify(input.ids, output);
      console.log(JSON.stringify({ids:input.ids, output}, null, 2));
    }
    return;
  }
  console.log(JSON.stringify(args[0] === 'search' ? client.search(args[1]) : client.fetch(args[1]), null, 2));
}

module.exports = {createClient, loadLocal, loadLive, fetchDataset, loadCitation, digest, MAX_BYTES, main};
if (require.main === module) main().catch(error => {
  console.error(JSON.stringify({error:error.message, source_kind:SOURCE_KIND, no_answer_generated:true}));
  process.exitCode = 1;
});
