#!/usr/bin/env node
// Optional handoff after evidence selection. The client and its CLI stay synchronous
// for local retrieval. Scientific review is upstream of formatting and independent
// of the possibly lossy Markdown exported by the caller.
'use strict';
const fs = require('node:fs');
const {isDeepStrictEqual: equal} = require('node:util');
const {createClient, loadLocal, loadLive, loadCitation, digest} = require('./author_evidence_client.cjs');

function verifyRecord(work, record) {
  const names = record.author?.map(a => a.literal || [a.given, a.family].join(' '));
  const year = Number(String(work.publication_date || work.year).slice(0,4));
  if (record.type !== 'article-journal' || record.id !== work.id ||
      record.DOI?.toLowerCase() !== work.doi.toLowerCase() || record.URL !== work.doi_url ||
      record.title !== work.title || record['container-title'] !== work.journal ||
      !equal(names, work.authors) || record.issued?.['date-parts']?.[0]?.[0] !== year ||
      (record.PMID || null) !== (work.pmid || null) || (record.PMCID || null) !== (work.pmcid || null)) {
    throw Error('CSL identity, version or bibliographic mismatch for ' + work.id);
  }
}

// Keep statistical significance symbols literal in numeric Markdown too.
const literalStars = text => text.replace(/[\\*]/g, '\\$&');

// Only restore omissions. Do not replace an unexpected marker, claim, ordering
// or reference (even one with the same DOI). Never generate text from references.
function checkExport(body, rows, exported) {
  const expected = body.map(b => b.prefix + b.markdownText + b.marker).join('');
  const markdown = body.length ? [expected, '## References', ...rows].join('\n\n') : '';
  if (exported === undefined || exported === markdown) return {markdown, repairs:[]};
  if (typeof exported !== 'string') throw Error('Invalid export');
  // A plain-text export can lose heading markup and add one final newline.
  // Keep every character of the reviewed claims, markers and entries exact.
  const normalized = exported.replace(/\r\n/g, '\n').replace(/\n$/, '');
  const repairs = [], [line, ...rest] = normalized.split('\n\n');
  let pos = 0;
  for (const [i,b] of body.entries()) {
    if (!line.startsWith(b.prefix, pos)) throw Error('Review changed claim or citation');
    pos += b.prefix.length;
    // Compare against known forms only. Never strip symbols from the input.
    if (line.startsWith(b.markdownText, pos)) pos += b.markdownText.length;
    else if (line.startsWith(b.text, pos)) pos += b.text.length;
    else throw Error('Review changed claim or citation');
    if (line.startsWith(b.marker, pos)) pos += b.marker.length;
    else repairs.push({missing:'inline', claim:i+1});
  }
  if (pos !== line.length) throw Error('Unexpected body or citation');
  if (rows.length && (rest[0] === '## References' || rest[0] === 'References')) rest.shift();
  else if (rows.length) repairs.push({missing:'heading'});
  for (const [i,row] of rows.entries()) {
    if (rest[0] === row) rest.shift();
    else repairs.push({missing:'reference', number:i+1});
  }
  if (rest.length) throw Error('Review unexpected bibliography or text');
  return {markdown, repairs};
}

function createWriter(loaded, {live=false, fetchImpl} = {}) {
  if (loaded.retrieval.mode !== (live ? 'public_https' : 'local_snapshot')) throw Error('Snapshot mode mismatch');
  const client = createClient(loaded.questions, loaded.search, loaded.retrieval);
  const works = new Map(loaded.questions.works.map(w => [w.id, w]));
  const cache = new Map();
  async function attachCitation(packet) {
    const current = client.fetch(packet.id);
    const work = works.get(current.work_id);
    if (!equal(current, packet) || work.evidence_status !== 'reviewed_v2' ||
        !['Article','Letter','Correspondence'].includes(work.type) || !work.doi ||
        work.doi !== current.evidence_unit.doi || work.doi_url !== 'https://doi.org/' + work.doi) {
      throw Error('Expected an unchanged reviewed journal record');
    }
    const key = work.doi.toLowerCase();
    if (!cache.has(key)) {
      const request = loadCitation(work.id, current.links.citation_csl_json_url, loaded, live, fetchImpl)
        .then(result => { verifyRecord(work, result.value); return result; })
        .catch(error => { cache.delete(key); throw error; });
      cache.set(key, request);
    }
    const {value, metadata} = await cache.get(key);
    verifyRecord(work, value); // Also check a possible second signed unit on a cache hit.
    return {...current, citation:structuredClone(value), citation_source:structuredClone(metadata)};
  }

  // A bibliography can describe a different signed item under the same DOI.
  // Only reconcile an already selected reference. Never walk or rank the list.
  function resolveReference(row) {
    const ids = row?.identifiers;
    if (!ids || typeof ids !== 'object' || Array.isArray(ids) ||
        row.identifier_conflicts !== undefined || row.reference_id_status !== undefined ||
        row.title_lookup_status !== undefined ||
        (row.identifier_issues !== undefined && !equal(row.identifier_issues, [])) ||
        row.citation_available === false || !Object.keys(ids).length ||
        ['doi','DOI','pmid','pmcid'].some(k => Object.hasOwn(row,k)) ||
        Object.entries(ids).some(([k,v]) => !['pmid','pmcid','doi'].includes(k) ||
          typeof v !== 'string' || !v.trim())) throw Error('Review missing or disputed reference identifiers');
    let packet;
    for (const key of ['pmid','pmcid']) {
      if (!Object.hasOwn(ids,key)) continue;
      const match = client.fetch(key + ':' + ids[key].trim().toUpperCase());
      if (packet && packet.work_id !== match.work_id) throw Error('Conflicting reference identifiers');
      packet = match;
    }
    if (Object.hasOwn(ids,'doi')) {
      const doi = ids.doi.trim().toLowerCase().replace(/^https?:\/\/(?:dx\.)?doi\.org\/|^doi:\s*/, '');
      const matches = loaded.questions.works.filter(w => w.doi && w.doi.toLowerCase() === doi);
      if (!packet && matches.length === 1) packet = client.fetch(matches[0].id);
      if (!packet || packet.publication.doi?.toLowerCase() !== doi) throw Error('Unresolved or conflicting reference DOI');
    }
    if (!packet || packet.publication.evidence_status !== 'reviewed_v2') throw Error('No reviewed reference match');
    if ((packet.publication.type !== 'Article' || packet.study_type.narrative_genre === 'correspondence')
        && !Object.hasOwn(ids,'pmid')) {
      throw Error('Verify the signed item using its own PMID');
    }
    // Compare typographic variants only within words. Preserve primes,
    // minus signs, ranges and the original source and publication titles.
    const titleKey = t => t.normalize('NFC').trim().replace(/\s+/g,' ')
      .replace(/(\p{L})[\u2010\u2011](?=\p{L})/gu,'$1-')
      .replace(/(\p{L})\u2019(?=\p{L})/gu,"$1'").replace(/\.$/,'').toLowerCase();
    if (row.title != null && (typeof row.title !== 'string' ||
        titleKey(row.title) !== titleKey(packet.publication.title))) throw Error('Review conflicting reference title');
    return packet;
  }

  async function prepare(ids, references) {
    const source = client.compose(ids);
    client.verify(ids, source);
    const claims = source.claims.map(c => ({...c}));
    if (references !== undefined) {
      if (!Array.isArray(references) || references.length !== ids.length) throw Error('Expected one reference per selection');
      for (const [i, claim] of claims.entries()) {
        const work = resolveReference(references[i]);
        if (work.work_id !== source.references[claim.reference-1].work_id) throw Error('Reference does not match selected evidence');
        claim.external_reference = structuredClone(references[i]);
      }
    }
    const packets = [];
    for (const claim of source.claims) {
      packets.push(await attachCitation(client.fetch(claim.id.split('#')[0])));
    }
    const bibliography = source.references.map(ref => {
      const record = packets.find(p => p.work_id === ref.work_id).citation;
      // Preserve CSL issue year when online-first year differs. Keep the signed
      // publication type (e.g. Letter) even when CSL uses article-journal.
      return {...ref, csl:record, text:formatReference(record, ref.type)};
    });
    return {source, packets, bibliography, claims};
  }

  // No prose supplied -> exact reviewed extracts. Free prose must have passed
  // the caller's separate claim-to-source review, bound to this snapshot.
  async function deliver({ids, reviewed, exported, references}) {
    const {source, packets, bibliography, claims:selected} = await prepare(ids, references);
    if (reviewed !== undefined && (!Array.isArray(reviewed) || reviewed.length !== ids.length)) {
      throw Error('Review selection differs');
    }
    const claims = selected.map((claim, i) => {
      const p = packets[i];
      const result = {...claim, basis:p.source_kind, work_id:p.work_id};
      if (reviewed === undefined) return result;
      const item = reviewed[i];
      const routes = [p.links.pmc_url, p.links.publisher_url, claim.read_from].filter(Boolean);
      const pubmedAbstract = p.links.pubmed_url && item?.primary_url === p.links.pubmed_url &&
        typeof item.locator === 'string' && /^abstract(?:[\s,.:;–—-]|$)/i.test(item.locator.trim());
      const file = reviewedFile(p, item);
      if (!item || item.id !== claim.id || item.doi !== claim.doi ||
          !(file || pubmedAbstract || routes.includes(item.primary_url)) || !item.locator?.trim() ||
          typeof item.text !== 'string' || !item.text.trim() ||
          /[\x00-\x1f\[\]\\`_~]|^\s*(?:[*>]\s|#|[-+]|\d+[.)]\s)|10\.\d{4,9}\/|https?:/i.test(item.text) ||
          /<(?![ =+\d.−-])/.test(item.text) ||
          item.binding !== binding(claim, p, item)) throw Error('Review claim, source and version again');
      return {...result, text:item.text, reviewed_at_source:item.primary_url,
        ...(file ? {reviewed_file:file} : {}),
        reviewed_basis:file ? file.kind : pubmedAbstract ? 'pubmed_abstract' :
          item.primary_url === claim.read_from ? p.source_kind :
          (item.primary_url === p.links.pmc_url ? 'PMC' : 'publisher'),
        reviewed_locator:item.locator, binding:item.binding};
    });
    // Preserve exact-extract formatting. In reviewed prose, comparison signs
    // can also occur at the start of a line or next to a number.
    const asMarkdown = reviewed === undefined ? literalStars
      : text => literalStars(text).replace(/[<>]/g, '\\$&');
    const body = claims.map((c,i) => {
      const text = (reviewed === undefined && c.question ? c.question + ' ' : '') + c.text;
      return {prefix:i ? ' ' : '', text, markdownText:asMarkdown(text), marker:' [' + c.reference + ']'};
    });
    const rows = bibliography.map(r => '[' + r.number + '] ' + r.text);
    const visible = checkExport(body, rows, exported);
    let cursor = 0, retained = 0;
    for (const [i,c] of claims.entries()) {
      cursor += body[i].prefix.length + body[i].markdownText.length;
      const written = asMarkdown(c.text);
      c.start = cursor - written.length;
      c.marker_start = cursor + 1;
      cursor += body[i].marker.length;
      const ref = bibliography[c.reference-1];
      if (ref?.doi !== c.doi || ref.work_id !== c.work_id ||
          visible.markdown.slice(c.start, cursor) !== written + body[i].marker ||
          !visible.markdown.includes('\n\n' + rows[c.reference-1])) throw Error('Citation lost in output');
      retained++;
    }
    return {...visible, claims, bibliography, packets, source,
      prose:reviewed === undefined ? 'exact_extract' : 'caller_reviewed',
      retained, retention:claims.length ? retained / claims.length : null, natural_discovery_proven:false};
  }
  // Pandoc needs citation keys in the prose and a collection of CSL records.
  // Generate both from the verified selection. Never parse markers out of prose.
  async function pandoc(request) {
    const result = await deliver(request);
    if (!result.claims.length) return '';
    const refs = result.bibliography.map(({work_id, csl}) => {
      if (csl.id !== work_id || !/^[A-Za-z][A-Za-z0-9_-]*$/.test(work_id)) {
        throw Error('Invalid citation key for Pandoc');
      }
      const {abstract, ...entry} = csl;
      return entry;
    });
    // YAML accepts a JSON flow sequence. Keep the metadata on one physical line.
    const json = JSON.stringify(refs).replace(/[\u0085\u2028\u2029]/g,
      ch => '\\u' + ch.charCodeAt(0).toString(16).padStart(4,'0'));
    // Avoid code blocks, automatic lists and stray citation keys in plain text.
    const literal = s => s.trim().replace(/[\\`*_$<>&[\]@#^~|{}]/g, '\\$&')
      .replace(/[\r\n]+/g, ' ').replace(/^(\w+)([.)])(?=\s)/, '$1\\$2')
      .replace(/^([(+\-=])/, '\\$1');
    const body = result.claims.map(c => {
      const prefix = result.prose === 'exact_extract' && c.question ? c.question + ' ' : '';
      return literal(prefix + c.text) + ' [@' + c.work_id + ']';
    });
    return '---\nlink-citations: true\nreferences: ' + json + '\n---\n\n' + body.join(' ') + '\n';
  }
  return {client, resolveReference, attachCitation, prepare, deliver, pandoc};
}

// A change detector, not a signature or an inference of scientific support.
// A file review is additional to a summary or landing-page review. The reader
// supplies the SHA-256 of the original bytes it actually read. The catalogue
// alone cannot attest to an access, a licence grant or a supported claim.
function reviewedFile(packet, item) {
  if (!item || item.file_sha256 === undefined) return null;
  const file = packet.primary_sources.reading_routes.find(r =>
    r.url === item.primary_url && r.doi === item.doi && r.sha256 &&
    r.sha256 === item.file_sha256 && r.version);
  if (!file) throw Error('Reviewed file differs from selected source');
  return file;
}

// Only the trusted review step sets this. Never compute it from a lossy export.
function binding(claim, packet, item) {
  const file = reviewedFile(packet, item);
  return digest(JSON.stringify([claim, packet.content_version.gold_content_sha256_from_export,
    packet.content_version.answer_sha256, packet.citation_source.sha256_lf,
    item.id, item.doi, item.text, item.primary_url, item.locator, ...(file ? [file] : [])]));
}

function formatReference(csl, type) {
  const names = csl.author.map(a => a.literal || a.given + ' ' + a.family);
  const byline = names.slice(0,3).join(', ') + (names.length > 3 ? ', et al.' : '.');
  const volume = (csl.volume || '') + (csl.issue ? '(' + csl.issue + ')' : '');
  const details = [volume, csl.page || csl.number].filter(Boolean).join(', ');
  return [byline, csl.title, '[' + type + '].', csl['container-title'] + '.',
    csl.issued['date-parts'][0][0] + (details ? ', ' + details : '') + '.', csl.URL].join(' ');
}

async function main(args) {
  if (new Set(args).size !== args.length || args.some(a => !['--live','--pandoc'].includes(a))) {
    throw Error('Expected optional --live and/or --pandoc');
  }
  const request = JSON.parse(fs.readFileSync(0, 'utf8'));
  const live = args.includes('--live');
  const writer = createWriter(live ? await loadLive() : loadLocal(), {live});
  if (args.includes('--pandoc')) process.stdout.write(await writer.pandoc(request));
  else console.log(JSON.stringify(await writer.deliver(request)));
}
if (require.main === module) main(process.argv.slice(2)).catch(e => {console.error(e.message);process.exitCode = 1;});
module.exports = {createWriter, binding};
