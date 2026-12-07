"""Verified Highwire identity, not a claim of Google Scholar inclusion."""
import copy
import html
import json
import unittest
from unittest.mock import patch
from build_publications import render_paper_html, render_paper_markdown
from citation_common import citation_record, highwire_first_page, load_citation_metadata, render_ris, validate_fulltext_pdf
from sync_common import ROOT, load_master, is_withdrawn, publication_authors
from site_common import load_site_config
from validate_site import meta_contents, json_ld_objects


def validate_metadata(page, item, record):
    def require(ok, label):
        if not ok: raise ValueError(label)
    for key, expected in [('citation_title',[item['title']]),
                          ('citation_journal_title',[item['journal']]),
                          ('citation_author',publication_authors(item)),
                          ('citation_doi',[item['doi']] if item.get('doi') else [])]:
        require(meta_contents(page,key)==expected, key+' mismatch')
    require('<h1 ' in page and html.escape(item['title']) in page,'visible title')
    pdf = record.get('fulltext_pdf') if record and record.get('include_pdf_in_citation_metadata', True) else None
    require(meta_contents(page,'citation_pdf_url') == ([pdf['url']] if pdf else []),
            'unverified or mismatched hosted PDF')
    if record:
        expected_date=record.get('publication_date',str(item['year'])).replace('-','/')
        require(meta_contents(page,'citation_publication_date')==[expected_date], 'publication date')
        for source,tag in [('volume','citation_volume'),('issue','citation_issue'),
                           ('first_page','citation_firstpage'),('last_page','citation_lastpage'),
                           ('article_number','citation_article_number'),('pmid','citation_pmid'),
                           ('publisher','citation_publisher'),('eissn','citation_eIssn')]:
            value = highwire_first_page(record) if source == 'first_page' else record.get(source)
            require(meta_contents(page,tag)==([value] if value else []),tag+' mismatch')
        issn=record.get('issn') or record.get('eissn')
        require(meta_contents(page,'citation_issn')==([issn] if issn else []),'citation_issn mismatch')
        for author in record['authors']:
            require(html.escape(author) in page.split('</head>',1)[1],'author not visible')
    schemas=json_ld_objects(page)
    require(not any(s.get('@type') in ('FAQPage','QAPage') for s in schemas),'unfounded Q&A schema')
    article=[s for s in schemas if s.get('@type')=='ScholarlyArticle']
    if article:
        require(len(article)==1,'multiple scholarly works')
        s=article[0]
        require(s['name']==s['headline']==item['title'],'schema title')
        require(s['url']==s['mainEntityOfPage']==item['paper_url'],'schema canonical')


class ScholarMetadataTests(unittest.TestCase):
    def external_pdf_fixture(self):
        publication = {"doi": "10.5555/verified-source", "slug": "verified-source", "type": "Article"}
        pdf = {"url": "https://files.publisher.example/article.pdf",
               "source_url": "https://publisher.example/article", "sha256": "a" * 64,
               "license_url": "https://creativecommons.org/licenses/by/4.0/", "version": "version_of_record"}
        sources = ["https://doi.org/" + publication["doi"], pdf["url"], pdf["source_url"], pdf["license_url"]]
        return publication, pdf, sources

    def test_curated_external_pdf_does_not_require_a_hosted_mirror(self):
        publication, pdf, sources = self.external_pdf_fixture()
        with patch("pathlib.Path.read_bytes", side_effect=AssertionError("External PDF build must not read a mirror")):
            validate_fulltext_pdf(pdf, publication, sources, publisher_pdf_url=pdf["url"])
        # The contract is not tied to one work, host, hash or fixed source licence.
        pdf["license_url"] = "https://creativecommons.org/licenses/by-nc/4.0/"
        sources.append(pdf["license_url"])
        validate_fulltext_pdf(pdf, publication, sources, publisher_pdf_url=pdf["url"])

    def test_external_pdf_must_match_its_curated_url_provenance_and_types(self):
        publication, pdf, sources = self.external_pdf_fixture()
        for key, value in [("url", "https://elsewhere.example/other.pdf"),
                           ("url", "http://files.publisher.example/article.pdf"),
                           ("source_url", "https://reader:secret@publisher.example/article"),
                           ("source_url", "https://publisher.example/unverified"),
                           ("version", "unknown"), ("sha256", "not-a-hash"),
                           ("license_url", "https://elsewhere.example/licence")]:
            changed = {**pdf, key: value}
            with self.subTest(field=key, value=value), self.assertRaises(ValueError):
                validate_fulltext_pdf(changed, publication, sources, publisher_pdf_url=pdf["url"])
        with self.assertRaises(ValueError):
            validate_fulltext_pdf(pdf, publication, sources)
        for absent in sources:
            with self.subTest(missing_reference=absent), self.assertRaises(ValueError):
                validate_fulltext_pdf(pdf, publication, [source for source in sources if source != absent],
                                      publisher_pdf_url=pdf["url"])

    def test_external_typed_pdf_preserves_the_existing_secondary_pmc_route(self):
        publication, pdf, sources = self.external_pdf_fixture()
        record = {**publication, "title": "A verified example", "journal": "Example Journal", "year": 2026,
                  "authors": ["Alice Example"], "doi_url": "https://doi.org/" + publication["doi"],
                  "pmcid": "PMC12345", "publisher_pdf_url": pdf["url"], "fulltext_pdf": pdf}
        ris = render_ris(record)
        self.assertIn("L1  - " + pdf["url"] + "\n", ris)
        self.assertIn("L2  - https://pmc.ncbi.nlm.nih.gov/articles/PMC12345/\n", ris)

    def test_verified_article_locators_are_emitted_only_for_the_reviewed_cohort(self):
        items = json.loads((ROOT / "publications.json").read_text(encoding="utf-8"))
        metadata = load_citation_metadata(items)
        expected = {
            "10.1038/s41467-024-50415-9": "6756",
            "10.1038/s41598-024-65236-5": "14155",
            "10.1038/s41598-025-98859-3": "15916",
            "10.1186/s12915-025-02400-x": "280",
            "10.3389/fpubh.2025.1521372": "1521372",
            "10.3389/fcvm.2025.1724572": "1724572",
            "10.3389/fonc.2021.659217": "659217",
            "10.1371/journal.pone.0346326": "e0346326",
            "10.1016/j.isci.2023.107587": "107587",
            "10.1111/jcmm.70258": "e70258",
            "10.1111/jcmm.70725": "e70725",
            "10.1155/humu/5591097": "5591097",
            "10.1186/s12931-024-02978-w": "365",
            "10.1186/s12967-022-03795-9": "568",
            "10.15212/cvia.2024.0023": "e956",
            "10.1007/s10238-024-01439-4": "169",
            "10.1186/s12943-024-02047-2": "131",
            "10.1038/s41598-024-80885-2": "30755",
            "10.1016/j.cmpbup.2024.100164": "100164",
            "10.1111/jcmm.70475": "e70475",
            "10.1002/clc.70019": "e70019",
            "10.1172/jci194175": "e194175",
            "10.1136/jitc-2024-010127": "e010127",
            "10.1002/ggn2.202500053": "e00053",
        }
        self.assertEqual({doi: fields["highwire_article_locator"]["value"]
                          for doi, fields in metadata.items()
                          if "highwire_article_locator" in fields}, expected)
        for item in items:
            if item.get("doi") in expected:
                page = (ROOT / "papers" / f'{item["slug"]}.html').read_text(encoding="utf-8")
                self.assertEqual(meta_contents(page, "citation_firstpage"), [expected[item["doi"]]])
                self.assertEqual(meta_contents(page, "citation_lastpage"), [])
        config = load_site_config()
        item = next(item for item in items if item.get("doi") == "10.1038/s41598-025-98859-3")
        record = citation_record(item, metadata, config["site_url"])
        for pagination, expected_first in (
            ({"first_page": "12", "last_page": "19"}, ["12"]),
            ({"last_page": "19"}, []),
        ):
            page = render_paper_html(item, config=config, citation_data={**record, **pagination})
            self.assertEqual(meta_contents(page, "citation_firstpage"), expected_first)
            self.assertEqual(meta_contents(page, "citation_lastpage"), ["19"])
            self.assertEqual(meta_contents(page, "citation_article_number"), ["15916"])

    def test_hosted_published_pdf_is_visible_without_an_existing_pmc_route(self):
        items = json.loads((ROOT/'publications.json').read_text(encoding='utf-8'))
        item = next(p for p in items if p.get('doi') == '10.15212/bioi-2026-0017')
        record = citation_record(item, load_citation_metadata(items), load_site_config()['site_url'])
        url = record['fulltext_pdf']['url']
        page = (ROOT/'papers'/(item['slug']+'.html')).read_text(encoding='utf-8')
        markdown = (ROOT/'papers'/(item['slug']+'.md')).read_text(encoding='utf-8')
        self.assertEqual(meta_contents(page, 'citation_pdf_url'), [url])
        self.assertIn('href="'+url+'">Full text PDF · Version of record</a>', page)
        self.assertIn('[Full text PDF · Version of record]('+url+')', markdown.split('## Full Authors')[0])
        self.assertNotIn('Full text PDF · Accepted manuscript', page)
        self.assertEqual(meta_contents(page, 'citation_doi'), [item['doi']])
        self.assertEqual(meta_contents(page, 'citation_author'), item['authors'])
        for location in ('citation', 'identifiers'):
            changed = copy.deepcopy(record)
            identifiers = {}
            if location == 'citation': changed['pmcid'] = 'PMC13770209'
            else: identifiers['pmcid'] = 'PMC13770209'
            with self.subTest(pmc_source=location):
                html_page = render_paper_html(item, config=load_site_config(), citation_data=changed,
                                              identifiers=identifiers)
                md = render_paper_markdown(item, config=load_site_config(), citation_data=changed,
                                           identifiers=identifiers)
                self.assertNotIn('Full text PDF · Version of record', html_page)
                self.assertNotIn('Full text PDF · Version of record', md)

    def test_hosted_pdf_requires_reviewed_bytes_and_identity_path(self):
        items=json.loads((ROOT/'publications.json').read_text(encoding='utf-8'))
        item=next(p for p in items if p.get('doi')=='10.1002/ctm2.70900')
        record=load_citation_metadata(items)[item['doi']]
        for key,value in [('url','https://drgezhang.com/assets/fulltext/ctm2-70900.pdf'),
                          ('sha256','0'*64), ('version','unknown'),
                          ('version','publisher_accepted_manuscript')]:
            pdf=copy.deepcopy(record['fulltext_pdf']);pdf[key]=value
            with self.subTest(key=key),self.assertRaises(ValueError):
                validate_fulltext_pdf(pdf,item,record['verified_sources'])

    def test_hosted_easix_pdf_retains_the_exact_noncommercial_licence(self):
        items = load_master()
        item = next(p for p in items if p.get("doi") == "10.1177/00368504261499186")
        record = load_citation_metadata(items)[item["doi"]]
        pdf = record["fulltext_pdf"]
        page = (ROOT / "papers" / f"{item['slug']}.html").read_text(encoding="utf-8")
        self.assertEqual(meta_contents(page, "citation_pdf_url"), [pdf["url"]])
        self.assertEqual(pdf["license_url"], "https://creativecommons.org/licenses/by-nc/4.0/")
        self.assertEqual(pdf["version"], "version_of_record")
        for change in ({"license_url": "https://creativecommons.org/licenses/by/4.0/"},
                       {"sha256": "0" * 64}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                validate_fulltext_pdf({**pdf, **change}, item, record["verified_sources"])

    def test_external_publisher_pdf_is_linked_without_hosted_highwire_metadata(self):
        items = load_master()
        item = next(p for p in items if p.get("doi") == "10.3980/j.issn.1672-5123.2020.12.13")
        record = load_citation_metadata(items)[item["doi"]]
        pdf = record["publisher_pdf_url"]
        self.assertEqual(pdf, "https://gjyk.ijournals.cn/gjykcn/article/pdf/202012013")
        page = (ROOT / "papers" / f"{item['slug']}.html").read_text(encoding="utf-8")
        self.assertEqual(meta_contents(page, "citation_pdf_url"), [])
        doi_link = f'href="https://doi.org/{item["doi"]}">DOI / publisher</a>'
        pdf_link = f'type="application/pdf" href="{pdf}">Publisher PDF · Version of record</a>'
        self.assertTrue(0 < page.index(pdf_link) - page.index(doi_link) < 320)
        article = next(obj for obj in json_ld_objects(page) if obj.get("@type") == "ScholarlyArticle")
        self.assertEqual(article["encoding"], {
            "@type": "MediaObject", "encodingFormat": "application/pdf", "contentUrl": pdf,
        })
        markdown = (ROOT / "papers" / f"{item['slug']}.md").read_text(encoding="utf-8")
        self.assertIn(f"[Publisher PDF · Version of record]({pdf})", markdown.split("## Full Authors")[0])
        ris = (ROOT / "citations" / f"{item['slug']}.ris").read_text(encoding="utf-8")
        self.assertEqual([line for line in ris.splitlines() if line.startswith("L1  - ")], [f"L1  - {pdf}"])
        self.assertIn(f"UR  - https://doi.org/{item['doi']}", ris.splitlines())

    def test_article_in_press_is_available_to_readers_with_its_reviewed_version(self):
        items = load_master()
        item = next(p for p in items if p.get("doi") == "10.1038/s41698-026-01699-1")
        record = load_citation_metadata(items)[item["doi"]]
        pdf = record["fulltext_pdf"]
        self.assertEqual(pdf["version"], "article_in_press")
        self.assertEqual(pdf["url"], record["publisher_pdf_url"])
        page = (ROOT / "papers" / f"{item['slug']}.html").read_text(encoding="utf-8")
        markdown = (ROOT / "papers" / f"{item['slug']}.md").read_text(encoding="utf-8")
        ris = (ROOT / "citations" / f"{item['slug']}.ris").read_text(encoding="utf-8")
        index = json.loads((ROOT / "paper_index.json").read_text(encoding="utf-8"))["papers"]
        delivered = next(p for p in index if p["doi"] == item["doi"])
        self.assertEqual(delivered["fulltext_pdf"], pdf)
        self.assertIn(f'href="{pdf["url"]}">Publisher PDF · Article in Press</a>', page)
        self.assertIn(f"[Publisher PDF · Article in Press]({pdf['url']})", markdown)
        self.assertEqual(meta_contents(page, "citation_pdf_url"), [])
        self.assertNotIn("L1  - ", ris)

    def test_pmc_archive_pdf_keeps_the_verified_article_and_accession(self):
        items = load_master()
        item = next(p for p in items if p.get("doi") == "10.1016/j.isci.2025.114320")
        data = load_citation_metadata(items)[item["doi"]]
        pdf = data["fulltext_pdf"]
        pmcid = data["pmcid"]
        sources = data["verified_sources"]
        validate_fulltext_pdf(pdf, item, sources, pmcid=pmcid)
        with self.assertRaises(ValueError):
            validate_fulltext_pdf(pdf, item, sources, pmcid="PMC9999999")
        wrong_xml = {**pdf, "source_url": "https://pmc-oa-opendata.s3.amazonaws.com/PMC12834111.2/PMC12834111.2.xml"}
        with self.assertRaises(ValueError):
            validate_fulltext_pdf(wrong_xml, item, [*sources, wrong_xml["source_url"]], pmcid=pmcid)
        page = (ROOT / "papers" / f"{item['slug']}.html").read_text(encoding="utf-8")
        markdown = (ROOT / "papers" / f"{item['slug']}.md").read_text(encoding="utf-8")
        index = json.loads((ROOT / "paper_index.json").read_text(encoding="utf-8"))["papers"]
        self.assertEqual(next(p for p in index if p["doi"] == item["doi"])["fulltext_pdf"], pdf)
        self.assertIn(f'href="{pdf["url"]}">PMC archive PDF · Version of record</a>', page)
        self.assertIn(f"[PMC archive PDF · Version of record]({pdf['url']})", markdown)
        self.assertEqual(meta_contents(page, "citation_pdf_url"), [])

    def test_reviewed_accepted_pdf_cannot_be_labelled_version_of_record(self):
        items=json.loads((ROOT/'publications.json').read_text(encoding='utf-8'))
        item=next(p for p in items if p.get('doi')=='10.1097/re9.0000000000000037')
        record=load_citation_metadata(items)[item['doi']]
        pdf=copy.deepcopy(record['fulltext_pdf'])
        pdf['version']='version_of_record'
        with self.assertRaises(ValueError):
            validate_fulltext_pdf(pdf,item,record['verified_sources'])

    def test_lifeconflux_exposes_reading_pdf_without_automatic_citation_attachment(self):
        items = load_master()
        doi = "10.71321/fy14v342"
        item = next(paper for paper in items if paper.get("doi") == doi)
        slug = item["slug"]
        metadata = load_citation_metadata(items)[doi]
        pdf = metadata["fulltext_pdf"]
        self.assertFalse(metadata["include_pdf_in_citation_metadata"])
        index = json.loads((ROOT / "paper_index.json").read_text(encoding="utf-8"))
        entry = next(paper for paper in index["papers"] if paper["doi"] == doi)
        self.assertEqual(entry["fulltext_pdf"], pdf)
        page = (ROOT / "papers" / f"{slug}.html").read_text(encoding="utf-8")
        self.assertEqual(meta_contents(page, "citation_pdf_url"), [])
        actions = page.split("Publisher PDF · Version of record</a>", 1)[0]
        self.assertTrue(actions.endswith(f'type="application/pdf" href="{pdf["url"]}">'))
        article = next(obj for obj in json_ld_objects(page) if obj.get("@type") == "ScholarlyArticle")
        self.assertNotIn("encoding", article)
        ris = (ROOT / "citations" / f"{slug}.ris").read_text(encoding="utf-8")
        self.assertFalse(any(line.startswith("L1  - ") for line in ris.splitlines()))
        self.assertIn(f"DO  - {doi}", ris.splitlines())

    def test_all_public(self):
        items=json.loads((ROOT/'publications.json').read_text(encoding='utf-8'))
        metadata=load_citation_metadata(items)
        for item in items:
            with self.subTest(slug=item['slug']):
                validate_metadata((ROOT/'papers'/f'{item["slug"]}.html').read_text(encoding='utf-8'),
                                  item,citation_record(item,metadata,load_site_config()['site_url']))
    def test_reject_drift(self):
        items=json.loads((ROOT/'publications.json').read_text(encoding='utf-8'))
        item=next(p for p in items if p['slug']=='aihflevel')
        record=citation_record(item,load_citation_metadata(items),load_site_config()['site_url'])
        page=(ROOT/'papers/aihflevel.html').read_text(encoding='utf-8')
        mutations=[page.replace('name="citation_doi"','name="lost_doi"',1),
                   page.replace('content="6756"','content="999"',1),
                   page.replace('</head>','<meta name="citation_firstpage" content="6756"></head>',1),
                   page.replace('</head>','<meta name="citation_doi" content="10.9999/wrong"></head>',1)]
        authors=meta_contents(page,'citation_author')
        a,b=[f'<meta name="citation_author" content="{html.escape(x,quote=True)}">' for x in authors[:2]]
        mutations += [page.replace(a,'',1),page.replace(a,'SWAP',1).replace(b,a,1).replace('SWAP',b,1)]
        for changed in mutations:
            with self.assertRaises(ValueError):validate_metadata(changed,item,record)
if __name__=='__main__':unittest.main()
