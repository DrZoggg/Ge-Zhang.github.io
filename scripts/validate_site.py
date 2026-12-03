import csv
import html
import json
import re
import sys
import xml.etree.ElementTree as ET
from datetime import date, datetime, timezone
from html.parser import HTMLParser

from citation_common import (
    CITATIONS_DIR,
    citation_export_record,
    citation_files,
    citation_plain_text,
    citation_record,
    highwire_first_page,
    load_citation_metadata,
    render_bibtex,
    render_csl_json,
    render_ris,
)
from build_publications import (
    GA4_MEASUREMENT_ID,
    GA4_TAG,
    PENDING_NOTICE,
    SELECTED_EVIDENCE_NOTICE,
    flatten_concepts,
    homepage_metadata,
    publication_card_status,
    publications_page_metadata,
    resolve_related_papers,
    validate_deep_v2_content,
    v2_label,
    v2_article_label,
    v2_study_heading,
    v2_value,
)
from official_abstracts import abstract_text, load_official_abstracts
from scholarly_discovery import QUESTION_PATH, load_identifiers
from scientific_intents import TOPIC_METADATA, topic_path
from validate_evidence import validate_evidence
from evidence_discovery import without_evidence_ui
import research_guides
from site_analytics import RESEARCH_GA4_INSERTION, RESEARCH_GA4_TAG, RESEARCH_HANDOFF_SCRIPT
import search_metadata
import evidence_presentation
import paper_discovery
from site_common import (
    LEGACY_DEEP_SLUGS,
    PAPERS_DIR,
    PROFILE_CONFIG_PATH,
    SITE_CONFIG_PATH,
    controller_token,
    deep_content_path,
    index_master,
    load_deep_geo,
    load_featured,
    load_profile_config,
    load_site_config,
    publication_token,
    validate_controller_entries,
    validate_homepage_research,
    validate_slug,
)
from sync_common import (
    ROOT,
    exact_name_match,
    is_withdrawn,
    load_master,
    norm_doi,
    publication_authors,
)


class ValidationError(RuntimeError):
    pass


CANONICAL_SITE_URL = "https://drgezhang.com"
LEGACY_SITE_URL = "https://drzoggg.github.io/Ge-Zhang.github.io"
INDEXNOW_CONFIG_PATH = ROOT / "data" / "indexnow_config.json"
AIHFLEVEL_DOI = "10.1038/s41467-024-50415-9"
APVS_DOI = "10.1016/j.isci.2023.107587"
SMC_FATE_DOI = "10.1186/s12967-022-03795-9"
OLINK_DCM_DOI = "10.1021/acs.jproteome.4c00522"
CLOCKPROCRC_DOI = "10.1038/s41698-026-01699-1"
SARS_COV2_HF_DOI = "10.1002/ehf2.14003"
KIF13B_MERTK_DOI = "10.1093/eurheartj/ehaf523"
CIRCADIAN_REVIEW_DOI = "10.1002/mdr2.70052"
KIF13B_VSMC_DOI = "10.1172/jci194175"


def require(condition, message):
    if not condition:
        raise ValidationError(message)


def validate_schema_publication_date(schema, publication, citation_data, label):
    expected = (citation_data or {}).get("online_publication_date") or str(publication["year"])
    require(schema.get("datePublished") == expected,
            f"Schema.org first publication date changed for {label}.")


def validate_ga4_rendering(html_files, research_html_files, topic_html=()):
    require(GA4_MEASUREMENT_ID == "G-65LDZXWWQK", "GA4 measurement ID changed.")
    research_paths = set(research_html_files) | set(topic_html) | {ROOT / QUESTION_PATH}
    for path in [*html_files, *research_html_files, *topic_html]:
        page = path.read_text(encoding="utf-8")
        research = path in research_paths
        expected_tag = RESEARCH_GA4_TAG if research else GA4_TAG
        head = (
            page.split("<head>", 1)[1].split("</head>", 1)[0]
            if page.count("<head>") == page.count("</head>") == 1
            else ""
        )
        require(
            head.count(expected_tag) == 1
            and page.count("googletagmanager.com/gtag/js") == 1
            and page.count("gtag('config'") == 1
            and page.count(GA4_MEASUREMENT_ID) == 2
            and page.count(RESEARCH_HANDOFF_SCRIPT) == int(research)
            and (not research or head.count(RESEARCH_GA4_INSERTION) == 1),
            f"GA4 tag missing, duplicated, or outside head: {path.name}.",
        )
    for path in [
        *PAPERS_DIR.glob("*.md"),
        *(path.with_suffix(".md") for path in research_html_files),
        ROOT / "publications.json",
        ROOT / "paper_index.json",
        ROOT / "sitemap.xml",
        ROOT / "llms.txt",
    ]:
        content = path.read_text(encoding="utf-8")
        require(GA4_MEASUREMENT_ID not in content and RESEARCH_HANDOFF_SCRIPT not in content,
                f"GA4 tag leaked into non-HTML output: {path.name}.")


def normalized_source_text(value):
    return re.sub(r"\s+", " ", str(value or "")).strip()


def normalized_parsed_text(value):
    return re.sub(r"\s+", " ", str(value or "")).strip()


class ElementTextParser(HTMLParser):
    """Collect decoded visible text from matching HTML elements."""

    def __init__(self, tag, required_attributes=None):
        super().__init__(convert_charrefs=True)
        self.tag = tag.casefold()
        self.required_attributes = required_attributes or {}
        self.depth = 0
        self.buffer = []
        self.texts = []

    def matches(self, tag, attributes):
        if tag.casefold() != self.tag:
            return False
        attributes = {name.casefold(): (value or "") for name, value in attributes}
        for name, expected in self.required_attributes.items():
            actual = attributes.get(name.casefold(), "")
            if name.casefold() == "class":
                if expected not in actual.split():
                    return False
            elif actual != expected:
                return False
        return True

    def handle_starttag(self, tag, attributes):
        if self.depth:
            self.depth += 1
        elif self.matches(tag, attributes):
            self.depth = 1
            self.buffer = []

    def handle_endtag(self, tag):
        if not self.depth:
            return
        self.depth -= 1
        if self.depth == 0:
            self.texts.append(normalized_parsed_text("".join(self.buffer)))
            self.buffer = []

    def handle_data(self, data):
        if self.depth:
            self.buffer.append(data)


class VisibleTextParser(HTMLParser):
    """Collect page text while excluding scripts and styles."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.hidden_depth = 0
        self.parts = []

    def handle_starttag(self, tag, attributes):
        if tag.casefold() in {"script", "style"}:
            self.hidden_depth += 1

    def handle_endtag(self, tag):
        if tag.casefold() in {"script", "style"} and self.hidden_depth:
            self.hidden_depth -= 1

    def handle_data(self, data):
        if not self.hidden_depth:
            self.parts.append(data)


def element_texts(markup, tag, required_attributes=None):
    parser = ElementTextParser(tag, required_attributes)
    parser.feed(markup)
    parser.close()
    return parser.texts


def visible_text(markup):
    parser = VisibleTextParser()
    parser.feed(markup)
    parser.close()
    return normalized_parsed_text(" ".join(parser.parts))


def single_html_url(markup, pattern, label):
    matches = re.findall(pattern, markup, flags=re.I)
    require(len(matches) == 1, f"{label} must appear exactly once.")
    return html.unescape(matches[0])


def single_meta_content(markup, name, label):
    return single_html_url(
        markup,
        rf'<meta name="{re.escape(name)}" content="([^"]*)">',
        label,
    )


def single_property_meta_content(markup, property_name, label):
    return single_html_url(
        markup,
        rf'<meta property="{re.escape(property_name)}" content="([^"]*)">',
        label,
    )


def meta_contents(markup, name):
    return [
        html.unescape(value)
        for value in re.findall(
            rf'<meta name="{re.escape(name)}" content="([^"]*)">',
            markup,
            flags=re.I,
        )
    ]


def same_as_values(value):
    if isinstance(value, list):
        return value
    return [value] if value else []


def validate_researcher_reference(person, config, label):
    require(isinstance(person, dict), f"{label} must be a Person object.")
    require(person.get("@type") == "Person", f"{label} must use @type Person.")
    require(person.get("@id") == config["person_id"], f"Wrong Person @id in {label}.")
    require(person.get("name") == config["researcher_name"], f"Wrong Person name in {label}.")
    alternate_names = person.get("alternateName") or []
    if not isinstance(alternate_names, list):
        alternate_names = [alternate_names]
    require(
        alternate_names == [config["researcher_name_zh"]],
        f"alternateName in {label} must contain only the verified Chinese name.",
    )
    require(person.get("url") == f"{config['site_url']}/", f"Wrong Person URL in {label}.")
    require(
        f"https://orcid.org/{config['orcid']}" in same_as_values(person.get("sameAs")),
        f"ORCID sameAs missing from {label}.",
    )


def json_ld_objects(markup):
    payloads = re.findall(
        r'<script type="application/ld\+json">(.*?)</script>', markup, flags=re.I | re.S
    )
    return [json.loads(payload) for payload in payloads]


def json_ld_object(markup, schema_type, label):
    matches = [item for item in json_ld_objects(markup) if item.get("@type") == schema_type]
    require(len(matches) == 1, f"{label} must contain exactly one {schema_type} JSON-LD object.")
    return matches[0]


def paper_json_ld_object(markup, label):
    matches = [
        item
        for item in json_ld_objects(markup)
        if item.get("@type") in {"ScholarlyArticle", "CreativeWork"}
    ]
    require(len(matches) == 1, f"{label} must contain exactly one paper JSON-LD object.")
    return matches[0]


def validate_html_text_decoding(master):
    pap_title = (
        "PAPPA2 c.392G>C Heterozygous Mutation Associates Primary Open-Angle "
        "Glaucoma in a Chinese Family"
    )
    real_titles = [str(item.get("title") or "") for item in master]
    require(pap_title in real_titles, "PAPPA2 title regression fixture is missing.")
    apostrophe_titles = [title for title in real_titles if "'" in title]
    require(apostrophe_titles, "ASCII-apostrophe title regression fixture is missing.")
    regression_titles = [
        pap_title,
        apostrophe_titles[0],
        'Synthetic A < B & "quoted" patient\'s title',
    ]
    for title in regression_titles:
        serialized = f"<h1>{html.escape(title)}</h1>"
        require(
            element_texts(serialized, "h1") == [normalized_source_text(title)],
            f"HTML title decoding regression failed: {title!r}",
        )
    literal_entity_cases = [
        ("<h1>A &amp;gt; B &amp;amp; C</h1>", "A &gt; B &amp; C"),
        ("<h1>A &amp;amp;gt; B &amp;amp;amp; C</h1>", "A &amp;gt; B &amp;amp; C"),
    ]
    for serialized, parsed in literal_entity_cases:
        require(
            element_texts(serialized, "h1") == [parsed],
            f"Literal HTML entity regression failed: {serialized!r}",
        )


def string_leaves(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, list):
        for item in value:
            yield from string_leaves(item)
    elif isinstance(value, dict):
        for key, item in value.items():
            if key in {"profile_type", "narrative_genre", "citation_pilot"}:
                continue
            yield from string_leaves(item)


def validate_v2_rendered_page(
    content, publication, page, markdown, schema, public_by_doi, config, search_fields=None
):
    # Validate the original scientific sections exactly; separately validate all
    # explicitly marked new controls/payloads with validate_evidence.
    guide_nav = evidence_presentation.guide_navigation(content['doi'])
    legacy_guide = evidence_presentation.research_guides.load()
    legacy_scope = content['doi'].lower() in {
        row['source_doi'].lower() for row in legacy_guide['studies']
    }
    require(page.count('id="related-evidence-guide"') == int(legacy_scope),
            'Unexpected/missing legacy guide backlink scope')
    resource_md = evidence_presentation.guide_navigation(content['doi'], markdown=True)
    require(page.count('aria-label="Related research resource"') == int(bool(resource_md)),
            'Unexpected/missing opted-in resource backlink scope')
    require(markdown.count(resource_md) == 1 if resource_md
            else '## Related research resource' not in markdown,
            'Opted-in resource HTML/Markdown link mismatch')
    if guide_nav:
        require(page.count(guide_nav) == 1, 'Guide navigation content/link changed')
        require(page.index('data-v2-section="related-research"') < page.index(guide_nav)
                < page.index('data-v2-section="provenance"'), 'Guide navigation location changed')
    raw_page = page
    page = without_evidence_ui(page)
    label = f"{publication.get('slug') or publication.get('title')} Paper GEO 2.0"
    validate_deep_v2_content(content, label)
    require(content.get("version") == 2, f"{label} must use version 2.")
    require(
        norm_doi(content.get("doi")) == norm_doi(publication.get("doi")),
        f"{label} DOI does not match its master record.",
    )

    study = content["study_profile"]
    profile_type = study["profile_type"]
    findings = {item["id"]: item for item in content["key_findings"]}
    for finding_id, finding in findings.items():
        expected_occurrences = 2 if len(finding["evidence"]) > 1 else 1
        require(
            page.count(f'data-key-finding-id="{finding_id}"') == expected_occurrences,
            f"{label} {finding_id} evidence rendering changed.",
        )
    require("<details" not in page.casefold(), f"{label} Q&A must remain ordinary HTML.")
    require(
        not any(item.get("@type") == "FAQPage" for item in json_ld_objects(page)),
        f"{label} must not emit FAQPage schema.",
    )

    expected_authors = publication_authors(publication)
    require(
        element_texts(page, "li", {"class": "paper-geo-v2__author"})
        == expected_authors,
        f"{label} visible full authors differ from master order.",
    )
    for position, author in enumerate(expected_authors, start=1):
        require(
            f"{position}. {author}" in markdown,
            f"{label} Markdown author order differs from master.",
        )

    snapshot_heading = (
        "Evidence Base" if profile_type == "narrative_review" else
        "Evidence Snapshot" if profile_type == "clinical_cohort" else "Evidence Scale"
    )
    expected_study_heading = v2_study_heading(content)
    if profile_type == "preclinical_multimodal":
        require("unique_total_n" not in study and "cohorts" not in study,
                f"{label} must preserve distinct preclinical assay scales.")
    unexpected_study_heading = (
        "Study Design & Analytical Framework"
        if content.get("model_profile")
        else "Study Design & Model Development"
    )
    expected_external_label = (
        "Independent corpus evaluation" if profile_type == "bibliometric_corpus"
        else "External validation" if profile_type == "clinical_cohort"
        else "External dataset evaluation"
    )
    unexpected_external_label = (
        "External dataset evaluation"
        if profile_type == "clinical_cohort"
        else "External validation"
    )
    cluster_id = content.get("research_cluster_id")
    cluster_heading = None
    if cluster_id:
        clusters = json.loads((ROOT / "data/research_clusters.json").read_text(encoding="utf-8"))["clusters"]
        require(cluster_id in clusters, f"{label} references an unknown research cluster.")
        cluster_heading = clusters[cluster_id]["heading"]
    expected_headings = [
        "Full Authors",
        *(["Official Abstract"] if 'id="official-abstract"' in page else []),
        *(["Cite this paper"] if 'id="cite-this-paper"' in page else []),
        snapshot_heading,
        "Research Question",
        "Author Evidence Summary",
        v2_article_label(content, "Key Findings"),
        expected_study_heading,
        v2_article_label(content, "What This Review Adds") if profile_type == "narrative_review"
        else "What This Study Adds",
        "Evidence Scope",
        *(
            ["Methodological & Translation Boundaries",
             "Chronotherapy Evidence Matrix", "Selected Evidence Sources"]
            if content.get("citation_pilot") else []
        ),
        *(
            [v2_article_label(content, "When This Study Is Useful to Cite"),
             v2_article_label(content, "What This Study Should Not Be Cited to Claim"), "Evidence Matrix"]
            if content.get("citation_layer") else []
        ),
        *([cluster_heading] if cluster_heading else []),
        "Q&A",
        "Concepts & Entities",
        "Related Research",
        "Publication & Provenance",
        *(["Verify publication identity"] if 'id="scholarly-records"' in page else []),
    ]
    pilot = evidence_presentation.STYLESHEET in page
    early_summary = pilot or publication.get("deep_geo") is False or evidence_presentation.standalone_v2(content["doi"])
    if evidence_presentation.migrated_limited_v2(content["doi"]):
        require(
            'id="ev-summary"><span id="limited-evidence"></span><h2 id="limited-evidence-title">'
            in raw_page and markdown.count('<a id="limited-evidence"></a>') == 1,
            f"{label} must preserve the previous limited evidence links at the reviewed summary.",
        )
    if content.get('discovery_layer'):
        expected_discovery = paper_discovery.render_html(content)
        require(raw_page.count(expected_discovery) == 1 and raw_page.count('data-discovery-layer="1"') == 1,
                f"{label} discovery context must match the visible source exactly once.")
        require(raw_page.index('id="paper-discovery"') < raw_page.index('data-v2-section="evidence-snapshot"'),
                f"{label} discovery context must precede detailed evidence.")
        require('\n'.join(paper_discovery.render_markdown(content)) in markdown,
                f"{label} discovery context lost from Markdown.")
    else:
        require('data-discovery-layer=' not in raw_page, f"{label} has unsourced discovery context.")
    if pilot:
        require(evidence_presentation.enabled(content['doi']), f"{label} is outside presentation allowlist.")
        require('id="official-abstract"' in page, f"{label} pilot requires Official Abstract.")
    if early_summary:
        for heading in ("Research Question", "Author Evidence Summary"):
            expected_headings.remove(heading)
        index = expected_headings.index("Official Abstract" if "Official Abstract" in expected_headings else "Full Authors") + 1
        expected_headings[index:index] = ["Research Question", "Author Evidence Summary"]
    require(element_texts(page, "h2") == expected_headings, f"{label} section order changed.")
    require(
        page.index('class="paper-geo-v2__authors"')
        < page.index('data-v2-section="evidence-snapshot"'),
        f"{label} authors must precede the evidence snapshot.",
    )
    section_markers = [
        "evidence-snapshot",
        "research-question",
        "author-summary",
        "key-findings",
        "study-design",
        "what-this-adds",
        "evidence-scope",
        "qa",
        "concepts",
        "related-research",
        "provenance",
    ]
    if early_summary:
        section_markers[:3] = ["research-question", "author-summary", "evidence-snapshot"]
        require(page.index('class="paper-geo-v2__authors"') < page.index('data-v2-section="research-question"')
                < page.index('data-v2-section="author-summary"') < page.index('id="cite-this-paper"'),
                f"{label} scholarly-first order changed.")
        if 'id="official-abstract"' in page:
            require(page.index('id="official-abstract"') < page.index('data-v2-section="research-question"'),
                    f"{label} official abstract must precede author interpretation.")
    positions = [page.index(f'data-v2-section="{marker}"') for marker in section_markers]
    require(positions == sorted(positions), f"{label} HTML section order changed.")
    if content.get("citation_pilot"):
        pilot_markers = ["boundaries", "matrix", "sources"]
        pilot_positions = [
            page.index(f'data-citation-pilot-section="{marker}"')
            for marker in pilot_markers
        ]
        require(
            positions[section_markers.index("evidence-scope")]
            < pilot_positions[0] < pilot_positions[1] < pilot_positions[2]
            < positions[section_markers.index("qa")],
            f"{label} citation-pilot section order changed.",
        )
    if content.get("citation_layer"):
        layer = content["citation_layer"]
        layer_ids = ("citation-use-cases", "citation-boundaries", "evidence-matrix")
        layer_positions = [page.index(f'id="{identifier}"') for identifier in layer_ids]
        require(positions[section_markers.index("evidence-scope")]
                < layer_positions[0] < layer_positions[1] < layer_positions[2]
                < positions[section_markers.index("qa")],
                f"{label} citation layer section order changed.")
        for identifier in layer_ids:
            require(page.count(f'id="{identifier}"') == 1
                    and markdown.count(f'<a id="{identifier}"></a>') == 1,
                    f"{label} citation layer anchor {identifier} changed.")
        for finding in content["key_findings"]:
            anchor = finding["id"].lower()
            require(page.count(f'id="{anchor}"') == 1
                    and markdown.count(f'<a id="{anchor}"></a>') == 1,
                    f"{label} permanent KF anchor {anchor} changed.")
        for row in layer["evidence_matrix"]:
            anchor = row["id"]
            require(page.count(f'id="{anchor}"') == 1
                    and markdown.count(f'<a id="{anchor}"></a>') == 1,
                    f"{label} matrix row anchor {anchor} changed.")
            for key in ("component", "context", "finding", "evidence_level", "scope", "source_locator"):
                expected_html = research_guides.supporting_locator(row[key], content['doi']) if key == 'source_locator' else html.escape(row[key])
                expected_markdown = research_guides.supporting_locator(row[key], content['doi'], markdown=True) if key == 'source_locator' else row[key]
                require(expected_html in page and expected_markdown in markdown,
                        f"{label} matrix {anchor} {key} differs across HTML and Markdown.")
        for case in layer["citation_use_cases"]:
            require(html.escape(case["query"]) in page and case["query"] in markdown
                    and html.escape(case["supported_scope"]) in page
                    and case["supported_scope"] in markdown,
                    f"{label} citation use case {case['id']} differs across HTML and Markdown.")
        for boundary in layer["not_appropriate_as_evidence_for"]:
            require(html.escape(boundary) in page and boundary in markdown,
                    f"{label} citation boundary differs across HTML and Markdown.")
    if content.get("research_cluster_id"):
        anchor = "research-cluster-" + content["research_cluster_id"]
        require(page.count(f'id="{anchor}"') == 1
                and markdown.count(f'<a id="{anchor}"></a>') == 1,
                f"{label} research-cluster anchor changed.")
    require(
        page.index('class="paper-geo-v2__notice"') > positions[-1],
        f"{label} evidence-page notice must follow provenance.",
    )
    require(
        "does not replace the publisher version or assert a complete author list" not in page,
        f"{label} retains the obsolete author-list notice.",
    )

    page_text = visible_text(page)
    snapshot_markup = page.split(
        'data-v2-section="evidence-snapshot"', 1
    )[1].split('data-v2-section="key-findings"' if early_summary else 'data-v2-section="research-question"', 1)[0]
    study_markup = page.split('data-v2-section="study-design"', 1)[1].split(
        'data-v2-section="what-this-adds"', 1
    )[0]
    require(
        f"## {expected_study_heading}" in markdown,
        f"{label} Markdown study heading changed.",
    )
    require(
        f"## {unexpected_study_heading}" not in markdown,
        f"{label} Markdown renders a study heading for the wrong source semantics.",
    )
    study_labels = element_texts(study_markup, "dt")
    if profile_type == "bibliometric_corpus":
        require(all(label in study_labels for label in ("Corpus", "Primary analysis", "Additional analysis"))
                and not any(label in study_labels for label in ("Population", "Primary Endpoint", "Secondary Endpoint", "External validation", "External dataset evaluation")),
                f"{label} must render document-corpus analysis labels, not clinical outcome labels.")
    if profile_type == "narrative_review":
        require("External validation" not in study_labels
                and "External dataset evaluation" not in study_labels
                and "Evidence domains" in study_markup
                and v2_article_label(content, "Review profile") in study_markup
                and "### " + v2_article_label(content, "Review profile") in markdown
                and "- Evidence domains:" in markdown,
                f"{label} must render review-specific labels without cohort labels.")
    else:
        require(
            study_labels.count(expected_external_label) == 1,
            f"{label} external evidence label changed.",
        )
        require(
            unexpected_external_label not in study_labels,
            f"{label} renders an external evidence label for the wrong profile type.",
        )
        external_value = v2_value(study["external_validation"])
        require(
            f"<dt>{expected_external_label}</dt><dd>{external_value}</dd>"
            in study_markup,
            f"{label} external evidence value changed.",
        )
        require(
            f"- {expected_external_label}: {external_value}" in markdown,
            f"{label} Markdown external evidence label changed.",
        )
        require(
            f"- {unexpected_external_label}:" not in markdown,
            f"{label} Markdown renders an external evidence label for the wrong profile type.",
        )
    if profile_type == "clinical_cohort":
        require("Unique total" in snapshot_markup, f"{label} unique total is missing.")
        require("Cohort hierarchy" in study_markup, f"{label} cohort hierarchy is missing.")
        require(
            f"n={study['unique_total_n']:,}" in snapshot_markup,
            f"{label} unique total is not rendered in HTML.",
        )
        require(
            str(study["unique_total_n"]) in markdown
            or f"{study['unique_total_n']:,}" in markdown,
            f"{label} unique total is not rendered in Markdown.",
        )
        for cohort in study["cohorts"]:
            require(
                f"{cohort['n']:,}" in visible_text(study_markup),
                f"{label} cohort count is missing from HTML: {cohort['name']}",
            )
            require(
                str(cohort["n"]) in markdown or f"{cohort['n']:,}" in markdown,
                f"{label} cohort count is missing from Markdown: {cohort['name']}",
            )
    else:
        require("Counting note" in snapshot_markup, f"{label} counting note is missing.")
        require("### Counting note" in markdown, f"{label} Markdown counting note is missing.")
        require(
            "Unique total" not in study_markup and "Cohort hierarchy" not in study_markup,
            f"{label} must not render a clinical cohort total or hierarchy.",
        )
        for metric in study["scale_metrics"]:
            require(
                metric["label"] in page_text and metric["value"] in page_text,
                f"{label} evidence scale metric is missing from HTML.",
            )
            require(
                metric["label"] in markdown and metric["value"] in markdown,
                f"{label} evidence scale metric is missing from Markdown.",
            )
    # Cluster ID is an anchor. Discovery navigation is checked exactly above,
    # before UI normalization; every original scientific field stays in this loop.
    visible_content = {key: value for key, value in content.items()
                       if key not in {"research_cluster_id", "discovery_layer"}}
    for value in string_leaves(visible_content):
        require(
            visible_text(research_guides.supporting_locator(value, content['doi'])) in page_text,
            f"{label} content lost from HTML: {value!r}",
        )
        rendered_value = research_guides.supporting_locator(value, content['doi'], markdown=True)
        require(rendered_value in markdown or rendered_value.replace("|", "\\|") in markdown,
                f"{label} content lost from Markdown: {value!r}")
    for key, value in (content.get("model_profile") or {}).items():
        if key in {"final_predictors", "interpretability"}:
            continue
        rendered_label = v2_label(key)
        rendered_value = v2_value(value)
        require(
            rendered_label in page_text
            and normalized_source_text(rendered_value) in page_text,
            f"{label} model profile lost from HTML: {key}",
        )
        require(
            f"- {rendered_label}: {rendered_value}" in markdown,
            f"{label} model profile lost from Markdown: {key}",
        )

    concepts = flatten_concepts(content)
    require(
        len(concepts) == len({item.casefold() for item in concepts}),
        f"{label} flattened concepts contain duplicates.",
    )
    require(schema.get("@type") == "ScholarlyArticle", f"{label} schema type changed.")
    require(
        schema.get("description") == content["author_summary"],
        f"{label} JSON-LD description must equal author_summary.",
    )
    require(schema.get("keywords") == concepts, f"{label} JSON-LD keywords changed.")
    if search_fields is None:
        search_fields = search_metadata.load(ROOT).get(f"papers/{publication['slug']}.html", {})
    require(
        single_meta_content(page, "description", f"{label} meta description")
        == search_fields.get("description", content["summary"]),
        f"{label} meta description must use reviewed search text or the short summary.",
    )
    require(
        single_html_url(
            page,
            r'<meta property="og:description" content="([^"]*)">',
            f"{label} Open Graph description",
        )
        == content["summary"],
        f"{label} Open Graph description must use the short summary.",
    )

    related = resolve_related_papers(content, public_by_doi, config["site_url"])
    for item in related:
        require(item["url"] in page, f"{label} related canonical URL missing from HTML.")
        require(item["url"] in markdown, f"{label} related canonical URL missing from Markdown.")
        require(item["title"] in page_text, f"{label} related title missing from HTML.")
    for key, value in content["provenance"].items():
        if key.endswith("_url"):
            html_href = f'href="{html.escape(value, quote=True)}"'
            require(html_href in page and value in markdown, f"{label} provenance URL missing: {value}")
    if content.get("citation_pilot"):
        validate_citation_pilot_rendering(content, page, markdown, label)


def validate_citation_pilot_rendering(content, page, markdown, label):
    pilot = content["citation_pilot"]
    page_text = visible_text(page)
    for finding in content["key_findings"]:
        anchor = finding["id"].lower()
        require(page.count(f'id="{anchor}"') == 1,
                f"{label} must have exactly one permanent #{anchor} anchor.")
    for anchor in (
        "methodological-boundaries", "chronotherapy-evidence-matrix",
        "selected-evidence-sources",
    ):
        require(page.count(f'id="{anchor}"') == 1,
                f"{label} must have exactly one #{anchor} section anchor.")
    for boundary in pilot["methodology_boundaries"]:
        require(boundary in page_text and boundary in markdown,
                f"{label} methodology boundary is missing from HTML or Markdown.")
    matrix = page.split('id="chronotherapy-evidence-matrix"', 1)[1].split(
        'id="selected-evidence-sources"', 1
    )[0]
    require(
        "<table" in matrix and "<caption>" in matrix
        and matrix.count('scope="col"') == 7
        and matrix.count('scope="row"') == len(pilot["evidence_matrix"]),
        f"{label} citation matrix must be a semantic table.",
    )
    for row in pilot["evidence_matrix"]:
        require(page.count(f'id="{row["id"]}"') == 1,
                f"{label} matrix row anchor {row['id']} is missing or duplicated.")
        for key, value in row.items():
            if key == "id":
                continue
            require(normalized_source_text(value) in page_text and value in markdown,
                    f"{label} citation matrix {row['id']} lost {key}.")
    require(SELECTED_EVIDENCE_NOTICE in page_text
            and SELECTED_EVIDENCE_NOTICE in markdown,
            f"{label} selected sources notice is missing.")
    for source in pilot["selected_evidence_sources"]:
        url = f"https://doi.org/{source['doi']}"
        require(page.count(f'href="{url}"') == 1 and f"]({url})" in markdown,
                f"{label} selected source DOI link is missing or duplicated: {url}.")
        for value in (source["title"], source["relationship"]):
            require(normalized_source_text(value) in page_text and value in markdown,
                    f"{label} selected source content is missing.")
        refs = ", ".join(source["evidence_refs"])
        require(refs in page_text and refs in markdown,
                f"{label} selected source evidence relationship is missing.")


def validate_aihflevel_v2_regression(content, publication, page):
    label = "AIHFLevel Paper GEO 2.0 Gold Standard"
    require(content.get("version") == 2, f"{label} must use version 2.")
    require(norm_doi(content.get("doi")) == AIHFLEVEL_DOI, f"{label} DOI changed.")
    require(
        norm_doi(publication.get("doi")) == AIHFLEVEL_DOI,
        f"{label} does not match its master record.",
    )

    study = content["study_profile"]
    require(
        study.get("profile_type") == "clinical_cohort",
        f"{label} profile type changed.",
    )
    require(study["unique_total_n"] == 1736, f"{label} unique total changed.")
    cohorts = {item["name"]: item for item in study["cohorts"]}
    require(
        {name: cohorts[name]["n"] for name in cohorts}
        == {
            "CRCCD Discovery": 498,
            "CRCCD Replication": 214,
            "CRCCD Meta": 712,
            "BIDMC": 1024,
        },
        f"{label} cohort sample counts changed.",
    )
    require(
        cohorts["CRCCD Discovery"].get("subset_of") == "CRCCD Meta"
        and cohorts["CRCCD Replication"].get("subset_of") == "CRCCD Meta",
        f"{label} cohort hierarchy changed.",
    )
    require(
        cohorts["CRCCD Meta"].get("contains")
        == ["CRCCD Discovery", "CRCCD Replication"],
        f"{label} parent cohort membership changed.",
    )

    model = content["model_profile"]
    require(
        {
            "initial_variables": model.get("initial_variables"),
            "candidate_survival_features": model.get("candidate_survival_features"),
            "algorithm_count": model.get("algorithm_count"),
            "modeling_schemes": model.get("modeling_schemes"),
            "final_predictor_count": model.get("final_predictor_count"),
        }
        == {
            "initial_variables": 93,
            "candidate_survival_features": 46,
            "algorithm_count": 12,
            "modeling_schemes": 132,
            "final_predictor_count": 12,
        },
        f"{label} model counts changed.",
    )
    findings = {item["id"]: item for item in content["key_findings"]}
    expected_evidence = {
        "KF1": [("average C-index", "0.821")],
        "KF2": [
            ("6-month AUC", "0.902"),
            ("12-month AUC", "0.932"),
            ("24-month AUC", "0.932"),
            ("30-month AUC", "0.903"),
        ],
        "KF3": [
            ("6-month AUC", "0.931"),
            ("12-month AUC", "0.952"),
            ("24-month AUC", "0.973"),
            ("30-month AUC", "0.976"),
        ],
        "KF4": [
            ("1-year AUC", "0.788"),
            ("2-year AUC", "0.816"),
            ("3-year AUC", "0.824"),
            ("4-year AUC", "0.846"),
        ],
        "KF5": [
            ("low risk", "AIHFLevel <= 0.435"),
            ("intermediate risk", "0.435 < AIHFLevel <= 1.548"),
            ("high risk", "AIHFLevel > 1.548"),
        ],
    }
    expected_locators = {
        "KF1": "Results: Survival assessment system AIHFLevel; Fig. 2b",
        "KF2": "Fig. 2e",
        "KF3": "Supplementary Fig. 3c",
        "KF4": "Fig. 6d",
        "KF5": "Fig. 4a-c",
    }
    require(list(findings) == list(expected_evidence), f"{label} finding IDs changed.")
    for finding_id, expected in expected_evidence.items():
        actual = [
            (item["label"], item["value"])
            for item in findings[finding_id]["evidence"]
        ]
        require(actual == expected, f"{label} {finding_id} evidence changed.")
        require(
            findings[finding_id]["source_locator"] == expected_locators[finding_id],
            f"{label} {finding_id} source locator changed.",
        )
    require(len(content["qa"]) == 8, f"{label} Q&A count changed.")
    require(
        element_texts(page, "h2")[1 + ('id="official-abstract"' in page)
                                  + ('id="cite-this-paper"' in page)
                                  + ('data-discovery-layer="1"' in page)
                                  + 2 * (evidence_presentation.STYLESHEET in page)] == "Evidence Snapshot",
        f"{label} evidence snapshot heading changed.",
    )


def validate_apvs_v2_regression(content, publication, page):
    label = "APVS Paper GEO 2.0 Gold Standard"
    require(content.get("version") == 2, f"{label} must use version 2.")
    require(norm_doi(content.get("doi")) == APVS_DOI, f"{label} DOI changed.")
    require(
        norm_doi(publication.get("doi")) == APVS_DOI,
        f"{label} does not match its master record.",
    )
    require(
        content["study_profile"].get("profile_type") == "multicohort_omics",
        f"{label} profile type changed.",
    )

    model = content["model_profile"]
    require(
        {
            "candidate_dcpgs": model.get("candidate_dcpgs"),
            "algorithm_count": model.get("algorithm_count"),
            "signature_size": model.get("signature_size"),
        }
        == {
            "candidate_dcpgs": 96,
            "algorithm_count": 9,
            "signature_size": 14,
        },
        f"{label} model facts changed.",
    )

    findings = {item["id"]: item for item in content["key_findings"]}
    require(
        list(findings) == [f"KF{number}" for number in range(1, 8)],
        f"{label} finding IDs changed.",
    )
    expected_external_auc = [
        ("GSE59867 STEMI vs CCS AUC", "0.985"),
        ("GSE62646 STEMI vs CCS AUC", "0.997"),
        ("GSE28829 advanced vs early plaque AUC", "0.952"),
        ("GSE41571 ruptured vs stable plaque AUC", "0.972"),
        ("GSE48060 STEMI vs healthy AUC", "0.871"),
        ("GSE60993 STEMI vs healthy AUC", "0.916"),
        ("GSE141512 STEMI vs healthy AUC", "1.000"),
    ]
    require(
        [
            (item["label"], item["value"])
            for item in findings["KF2"]["evidence"]
        ]
        == expected_external_auc,
        f"{label} external AUC evidence changed.",
    )
    require(
        ("MACE association", "HR 3.819; p<0.01")
        in [
            (item["label"], item["value"])
            for item in findings["KF3"]["evidence"]
        ],
        f"{label} MACE hazard ratio changed.",
    )
    require(
        [
            (item["label"], item["value"])
            for item in findings["KF4"]["evidence"]
            if item["label"] in {"GSE159677 cells", "GSE184073 cells"}
        ]
        == [("GSE159677 cells", "43,964"), ("GSE184073 cells", "2,237")],
        f"{label} single-cell counts changed.",
    )
    require(
        "Final predictor set" not in element_texts(page, "h3")
        and "Interpretability" not in element_texts(page, "h3"),
        f"{label} renders empty optional model sections.",
    )


def validate_smc_fate_v2_regression(content, publication, page):
    label = "SMC fate Paper GEO 2.0 Gold Standard"
    require(content.get("version") == 2, f"{label} must use version 2.")
    require(norm_doi(content.get("doi")) == SMC_FATE_DOI, f"{label} DOI changed.")
    require(
        norm_doi(publication.get("doi")) == SMC_FATE_DOI,
        f"{label} does not match its master record.",
    )
    require(publication.get("slug") == "smc-fate", f"{label} slug changed.")
    require(
        single_html_url(
            page,
            r'<link rel="canonical" href="([^"]*)">',
            f"{label} canonical URL",
        )
        == f"{CANONICAL_SITE_URL}/papers/smc-fate.html",
        f"{label} canonical URL changed.",
    )

    study = content["study_profile"]
    require(
        study.get("profile_type") == "multicohort_omics",
        f"{label} profile type changed.",
    )
    require("unique_total_n" not in study, f"{label} must not derive a unique total n.")
    require("model_profile" not in content, f"{label} must not invent a model profile.")
    expected_scale = {
        "single-cell donors": "4 cardiac transplant recipients with diseased right-coronary-artery segments",
        "single cells after quality control": "11,756",
        "major plaque cell populations": "8",
        "SMCs analyzed in depth": "5,419",
        "SMC transcriptional clusters": "9",
        "SMC pseudotime states": "5",
        "SMC cell-fate leader genes": "1,072",
        "Mfuzz temporal gene modules": "8",
        "bulk transcriptomic scale reported in Abstract": "1,070 samples across six bulk cohorts",
        "discovery cohort": "GSE20680; 195 blood-expression samples stratified by coronary stenosis severity",
        "SCFDS molecular subtypes": "3",
        "external NTP cohorts": "5",
    }
    require(
        {item["label"]: item["value"] for item in study["scale_metrics"]}
        == expected_scale,
        f"{label} evidence scale changed.",
    )
    require(
        study["counting_note"]
        == "The article reports 1,070 bulk transcriptomic samples across six bulk cohorts in the Abstract, while the Methods states that 1,074 samples from seven independent public cohorts were enrolled and separately describes the four-donor single-cell dataset. Participants, longitudinal samples, bulk transcriptomic samples and single cells represent different counting units and are therefore preserved by modality rather than combined into a derived unique-participant total. The article also contains minor inconsistencies in cohort enumeration, so dataset-level provenance is reported explicitly.",
        f"{label} counting note changed.",
    )

    findings = {item["id"]: item for item in content["key_findings"]}
    expected_evidence = {
        "KF1": [
            ("single-cell donors", "4"),
            ("post-QC plaque cells", "11,756"),
            ("major plaque cell populations", "8"),
            ("SMCs analyzed", "5,419"),
            ("SMC clusters", "9"),
        ],
        "KF2": [
            ("pseudotime states", "5"),
            ("trajectory structure", "five cellular states separated at two key time points"),
            ("early-state enrichment", "SMC4 and SMC6"),
            ("intermediate high-plasticity enrichment", "SMC2, SMC5 and SMC7"),
            ("terminal-state enrichment", "SMC1, SMC8 and SMC9"),
            ("phenotypic trend", "contractile-like features declined; fibroblast-like markers increased through the middle-to-late trajectory before decreasing at the terminal end"),
        ],
        "KF3": [
            ("SMC cell-fate leader genes", "1,072"),
            ("Mfuzz temporal modules", "8"),
            ("SCFDS modules", "Cluster 2 and Cluster 6, representing progressively upregulated and downregulated programs"),
            ("upregulated SCFDS programs", "extracellular matrix, inflammatory response and TGF-beta-related processes"),
            ("downregulated SCFDS programs", "vasculature development and AGE-RAGE-related processes"),
        ],
        "KF4": [
            ("optimal subtype number", "3"),
            ("C1", "DNA-damage repair type"),
            ("C2", "immune-activated type"),
            ("C3", "stromal-rich type"),
            ("coronary stenosis association", "C2 showed greater stenosis severity and C3 lower severity; p<0.05 in the discovery analysis"),
        ],
        "KF5": [
            ("template construction", "top 300 subtype-specific upregulated genes per subtype"),
            ("external cohorts", "5"),
            ("datasets shown in Fig. 6", "GSE20681, GSE21545, GSE59867, GSE62646 and GSE90074"),
            ("validation type", "retrospective expression-template reproducibility across distinct platforms"),
        ],
        "KF6": [
            ("C1 programs", "base-excision repair, DNA replication, nucleotide-excision repair and oxidative phosphorylation"),
            ("C2 programs", "stronger immune and inflammatory activation with a more complex inflammatory lesion environment"),
            ("C3 programs", "stromal/ECM metabolism, greater fibrous content and a relatively immune-suppressed microenvironment"),
        ],
    }
    expected_locators = {
        "KF1": "Results: The landscapes of human atherosclerotic plaques revealed by scRNA-seq analysis, Fig. 2A; Results: SMC lineages' phenotypic and functional heterogeneity, Fig. 3A-E",
        "KF2": "Results: Trajectory reconstruction revealed SMC cell fate decisions, Fig. 4A-C",
        "KF3": "Results: Trajectory reconstruction revealed SMC cell fate decisions, Fig. 4D-H; Additional file 3: Table S1; Additional file 4: Table S2",
        "KF4": "Results: The molecular subtyping of atherosclerosis based on cell fate decision signature, Fig. 5A-I; coronary stenosis comparison in Fig. 5E",
        "KF5": "Results: Performance of SCFDS subtypes verified by nearest template prediction, Fig. 6B-C",
        "KF6": "Results: The molecular subtyping of atherosclerosis based on cell fate decision signature, Fig. 5G-I; Results: Assessment of multi-dimensional potential biological implications, Fig. 7A-G",
    }
    require(
        list(findings) == [f"KF{number}" for number in range(1, 7)],
        f"{label} finding IDs changed.",
    )
    for finding_id, expected in expected_evidence.items():
        require(
            [
                (item["label"], item["value"])
                for item in findings[finding_id]["evidence"]
            ]
            == expected,
            f"{label} {finding_id} evidence changed.",
        )
        require(
            findings[finding_id]["source_locator"] == expected_locators[finding_id],
            f"{label} {finding_id} source locator changed.",
        )

    provenance = content["provenance"]
    require(provenance.get("pmcid") == "PMC9724432", f"{label} PMCID changed.")
    require(
        provenance.get("external_cohorts")
        == "GSE20681; GSE21545; GSE59867; GSE62646; GSE90074",
        f"{label} external cohort provenance changed.",
    )
    require(
        provenance.get("bulk_discovery")
        == "GSE20680; 195 samples stratified by coronary stenosis. The article Methods describes these as PBMC samples, whereas the GEO accession describes whole-blood cell expression profiling.",
        f"{label} discovery sample-type discrepancy changed.",
    )
    require(
        provenance.get("source_note_counting")
        == "The Abstract reports 1,070 bulk samples across six bulk cohorts, whereas the Methods states 1,074 samples across seven independent public cohorts while separately describing the four-donor single-cell dataset. Counts are preserved by modality and are not collapsed into a derived unique-participant total.",
        f"{label} cohort-count discrepancy changed.",
    )
    require(
        provenance.get("source_note_sample_type")
        == "For GSE20680, the article Methods uses the term PBMC samples, whereas the NCBI GEO record describes whole-blood cell gene-expression profiling. This evidence page preserves the discrepancy rather than silently harmonizing the sample type.",
        f"{label} GSE20680 sample-type provenance changed.",
    )
    require(
        provenance.get("source_note_accession")
        == "The Results narrative contains GSE26081 once, whereas Fig. 6 identifies GSE20681. NCBI GEO confirms GSE20681 as the PREDICT coronary artery disease dataset; GSE26081 is an unrelated breast-cancer ER-alpha dataset. This evidence page therefore uses GSE20681 while retaining the discrepancy in provenance.",
        f"{label} external accession discrepancy changed.",
    )
    non_accession_note_text = string_leaves(
        {
            **{key: value for key, value in content.items() if key != "provenance"},
            "provenance": {
                key: value
                for key, value in provenance.items()
                if key != "source_note_accession"
            },
        }
    )
    require(
        not any("GSE26081" in value for value in non_accession_note_text),
        f"{label} uses GSE26081 outside the documented accession discrepancy.",
    )
    require(
        provenance.get("supplementary_material")
        == "Additional file 1: Figure S1, single-cell RNA-seq quality control; Additional file 2: Figure S2, plaque cell-type mapping; Additional file 3: Table S1, SMC cell-fate leader genes; Additional file 4: Table S2, Mfuzz gene modules",
        f"{label} supplementary-material provenance changed.",
    )

    require(len(content["qa"]) == 8, f"{label} Q&A count changed.")
    valid_finding_ids = set(findings)
    require(
        all(
            set(item.get("evidence_refs", [])).issubset(valid_finding_ids)
            for item in content["qa"]
        ),
        f"{label} Q&A evidence references are invalid.",
    )
    stenosis_answer = next(
        item["answer"]
        for item in content["qa"]
        if item["question"]
        == "Which SCFDS subtype was associated with more severe coronary stenosis?"
    )
    require(
        stenosis_answer
        == "C2, the immune-activated subtype, showed greater coronary stenosis severity in the discovery analysis, whereas C3 showed lower severity. This was an association and does not establish that the subtype causes the difference in stenosis.",
        f"{label} stenosis association scope changed.",
    )
    prospective_answer = next(
        item["answer"]
        for item in content["qa"]
        if item["question"]
        == "Has SCFDS been prospectively validated for clinical decision-making or treatment selection?"
    )
    require(
        prospective_answer
        == "No. The study was retrospective and primarily computational. The authors explicitly called for additional experimental validation and prospective multicenter studies before clinical relevance or treatment-guided utility can be established.",
        f"{label} prospective-validation scope changed.",
    )

    require(
        [norm_doi(item["doi"]) for item in content["related_papers"]]
        == [
            "10.1016/j.isci.2023.107587",
            "10.1172/jci194175",
            "10.1093/eurheartj/ehaf523",
        ],
        f"{label} related research changed.",
    )
    page_text = visible_text(page)
    for item in content["related_papers"]:
        require(
            item["relationship"] in page_text,
            f"{label} related relationship missing from HTML.",
        )
    required_scope_boundaries = [
        "That pseudotime directly observes individual human SMCs transforming longitudinally within the same lesion.",
        "That C1, C2 and C3 are prospectively validated clinical diagnostic or prognostic classes.",
        "That C2 causes coronary stenosis progression or that C3 causally protects against plaque progression or clinical events.",
        "That pathway enrichment or inferred cell-composition differences prove the underlying mechanisms.",
        "That retrospective NTP reproducibility is equivalent to prospective multicenter clinical validation.",
        "That SCFDS-guided treatment improves myocardial infarction, mortality or other clinical outcomes.",
        "That the therapeutic hypotheses discussed by the authors constitute validated treatment recommendations.",
    ]
    require(
        all(
            boundary in content["evidence_scope"]["does_not_establish"]
            and boundary in page_text
            for boundary in required_scope_boundaries
        ),
        f"{label} scientific scope boundaries changed.",
    )


def validate_olink_dcm_v2_regression(content, publication, page):
    label = "Olink DCM Paper GEO 2.0 Gold Standard"
    require(content.get("version") == 2, f"{label} must use version 2.")
    require(norm_doi(content.get("doi")) == OLINK_DCM_DOI, f"{label} DOI changed.")
    require(norm_doi(publication.get("doi")) == OLINK_DCM_DOI, f"{label} master DOI changed.")
    require(publication.get("slug") == "olink-dcm", f"{label} slug changed.")
    canonical = f"{CANONICAL_SITE_URL}/papers/olink-dcm.html"
    require(
        single_html_url(page, r'<link rel="canonical" href="([^"]*)">', f"{label} canonical URL")
        == canonical,
        f"{label} canonical URL changed.",
    )

    study = content["study_profile"]
    require(study.get("profile_type") == "multicohort_omics", f"{label} profile changed.")
    require("unique_total_n" not in study, f"{label} must not derive an external total n.")
    require("model_profile" not in content, f"{label} must not invent a model.")
    expected_scale = {
        "local participants": "103: 50 DCM-HF and 53 healthy controls",
        "Olink discovery cohort": "38 participants: 20 DCM-HF and 18 healthy controls",
        "Olink panel": "92 cardiovascular-related proteins",
        "proteins differing at p<0.05": "33",
        "focused differentially abundant proteins": "13; all higher in DCM-HF, P<0.001 in Results and significant after FDR correction",
        "prioritized candidate markers": "5: SPP1, IGFBP7, F11R, CHI3L1 and PLAUR",
        "independent ELISA cohort": "65 participants: 30 DCM-HF and 35 healthy controls",
        "external cardiac transcriptomic datasets": "3: GSE116250, GSE141910 and GSE165303",
        "combined five-gene AUCs": "0.959, 0.773 and 0.803, respectively",
        "external-evaluation modality": "human cardiac gene expression; not independent plasma proteomics",
    }
    require(
        {item["label"]: item["value"] for item in study["scale_metrics"]}
        == expected_scale,
        f"{label} evidence scale or cohort separation changed.",
    )
    require(
        "not aggregated into a derived external total n" in study["counting_note"]
        and "38 participants in the Olink discovery cohort" in study["counting_note"]
        and "65 participants in the ELISA validation cohort" in study["counting_note"],
        f"{label} counting distinction changed.",
    )

    findings = {item["id"]: item for item in content["key_findings"]}
    require(
        list(findings) == [f"KF{number}" for number in range(1, 7)],
        f"{label} finding IDs changed.",
    )
    require(
        all(str(item["source_locator"]).strip() for item in findings.values()),
        f"{label} source locator missing.",
    )
    evidence = {
        finding_id: {item["label"]: item["value"] for item in finding["evidence"]}
        for finding_id, finding in findings.items()
    }
    require(
        evidence["KF1"] == {
            "discovery cohort": "20 DCM-HF and 18 healthy controls",
            "proteins profiled": "92",
            "overall abundance direction": "75 higher and 17 lower in DCM-HF",
            "proteins at p<0.05": "33",
            "focused DEP set": "13 proteins; all higher in DCM-HF",
            "focused DEP significance": "P<0.001 in Results; remained significant after FDR correction",
            "Fig. 1D display threshold": "absolute logFC >0.5 and p<0.05",
        },
        f"{label} Olink discovery evidence changed.",
    )
    require(
        evidence["KF2"] == {
            "prioritized markers": "SPP1, IGFBP7, F11R, CHI3L1 and PLAUR",
            "Methods selection description": "DEPs with at least 1.3-fold change and pivotal roles in KEGG pathways",
            "Results selection description": "selected based on the highest fold changes and bioinformatics analysis",
        },
        f"{label} candidate-selection provenance changed.",
    )
    require(
        evidence["KF3"] == {
            "ELISA cohort": "65 participants",
            "DCM-HF": "30",
            "healthy controls": "35",
            "markers": "SPP1, IGFBP7, F11R, CHI3L1 and PLAUR",
            "direction": "all five higher in DCM-HF",
            "reported group-comparison significance": "P<0.001",
        },
        f"{label} independent ELISA evidence changed.",
    )
    require(
        evidence["KF4"] == {
            "GSE116250 combined AUC": "0.959; 95% CI 0.905-0.996",
            "GSE141910 combined AUC": "0.773; 95% CI 0.719-0.820",
            "GSE165303 combined AUC": "0.803; 95% CI 0.706-0.888",
            "external modality": "human cardiac transcriptomics",
            "interpretation boundary": "diagnostic discrimination in existing datasets, not prospective incident-DCM prediction",
        },
        f"{label} external transcriptomic evidence changed.",
    )
    require(len(content["qa"]) == 8, f"{label} Q&A count changed.")
    require(
        all(set(item.get("evidence_refs", [])).issubset(findings) for item in content["qa"]),
        f"{label} Q&A finding references changed.",
    )

    provenance = content["provenance"]
    require(provenance.get("pmcid") == "PMC11385702", f"{label} PMCID changed.")
    require(
        provenance.get("pubmed_url") == "https://pubmed.ncbi.nlm.nih.gov/39129220/",
        f"{label} PMID changed.",
    )
    require(
        provenance.get("version_of_record")
        == "Journal of Proteome Research, Volume 23, Issue 9, pages 4139-4150; published online 12 August 2024 and in issue 6 September 2024",
        f"{label} version of record changed.",
    )
    require("CC BY-NC-ND 4.0" in provenance.get("license", ""), f"{label} license changed.")
    require("2022-KT-105" in provenance.get("local_ethics", ""), f"{label} ethics changed.")
    require(
        all(
            item in provenance.get("supporting_material", "")
            for item in ("Table S1", "Tables S2-S4", "Table S5")
        )
        and all(f"Figure S{number}" in provenance.get("supporting_material", "") for number in range(1, 4)),
        f"{label} supporting-information provenance changed.",
    )
    require(
        "No dedicated article-specific code repository" in provenance.get("code_repository", ""),
        f"{label} code repository provenance changed.",
    )
    external_note = provenance.get("source_note_external_counts", "")
    require(
        all(
            value in external_note
            for value in (
                "GSE116250 as 15 controls and 38 DCM",
                "GSE141910 as 162 controls and 162 DCM",
                "GSE165303 as 48 controls and 74 DCM",
                "Native or independently documented dataset composition differs",
                "exact filtering logic used to obtain the article-reported analyzed counts is not fully specified",
                "does not aggregate an external total n",
            )
        ),
        f"{label} external GEO count discrepancy changed.",
    )
    registration_note = provenance.get("source_note_registration", "")
    require(
        "ChiCTR2100051469" in registration_note
        and "magnetocardiography/myocardial-ischemia" in registration_note
        and "linkage is treated as unresolved" in registration_note,
        f"{label} unresolved registration note changed.",
    )
    mouse_note = provenance.get("source_note_mouse_models", "")
    require(
        "Methods and Results do not describe an original animal experiment" in mouse_note
        and "derives from cited prior studies" in mouse_note,
        f"{label} mouse-model provenance note changed.",
    )
    require(
        [norm_doi(item["doi"]) for item in content["related_papers"]]
        == [
            "10.2147/jir.s495784",
            "10.1111/jcmm.17789",
            "10.1007/s10238-026-02130-6",
        ],
        f"{label} related research changed.",
    )
    require(
        not any(item.get("@type") == "ClinicalTrial" for item in json_ld_objects(page)),
        f"{label} must not assert a verified ClinicalTrial.",
    )
    page_text = visible_text(page)
    require(
        "the corresponding five-gene expression panel" in page_text
        and "not independent plasma proteomics" in page_text
        and "not prospective incident-DCM prediction" in page_text,
        f"{label} protein/gene or diagnostic scope changed.",
    )
    require(
        all(item["relationship"] in page_text for item in content["related_papers"]),
        f"{label} related-paper relationships missing from HTML.",
    )


def validate_clockprocrc_v2_regression(content, publication, page):
    label = "ClockProCRC Paper GEO 2.0 Gold Standard"
    require(content.get("version") == 2, f"{label} must use version 2.")
    require(
        norm_doi(content.get("doi")) == CLOCKPROCRC_DOI
        and norm_doi(publication.get("doi")) == CLOCKPROCRC_DOI,
        f"{label} DOI changed.",
    )
    require(
        publication.get("slug") == "doi-10-1038-s41698-026-01699-1",
        f"{label} slug changed.",
    )
    require(
        single_html_url(page, r'<link rel="canonical" href="([^"]*)">', f"{label} canonical URL")
        == f"{CANONICAL_SITE_URL}/papers/{publication['slug']}.html",
        f"{label} canonical URL changed.",
    )
    study = content["study_profile"]
    require(study.get("profile_type") == "multicohort_omics", f"{label} profile changed.")
    require("unique_total_n" not in study, f"{label} must not derive a participant total.")
    metrics = {item["label"]: item["value"] for item in study["scale_metrics"]}
    expected_metrics = {
        "article-reported aggregate": "3,758 samples across 35 public GEO datasets",
        "primary CRC single-cell cohort": "GSE166555; 25 tissue samples: 13 CRC and 12 normal mucosal samples",
        "post-QC single cells": "94,683",
        "initial colon circadian reference": "906 genes; maSigPro-derived temporal genes with FDR <0.01 and goodness-of-fit R² ≥0.7",
        "circadian co-expression network": "9 modules after meta-cell network construction",
        "CRC-associated CTD signature": "4 modules (M1, M3, M4 and M6), totaling 559 genes",
        "ClockProCRC random-background model": "100 expression bins and 1,000 expression-matched random samplings",
        "article-reported circadian robustness evaluation": "16 independent public datasets spanning human, mouse and non-human-primate circadian contexts",
        "CRC cross-cohort robustness layer": ">1,400 CRC samples across 10 independent cohorts",
        "functional CRC cell models": "HCT116 and SW480",
    }
    require(
        all(metrics.get(key) == value for key, value in expected_metrics.items()),
        f"{label} evidence scale changed.",
    )
    require(
        "3,733 samples from 34 additional cohorts" in study["counting_note"]
        and "not interpreted as 3,758 unique human participants" in study["counting_note"],
        f"{label} sample/cell counting distinction changed.",
    )
    findings = {item["id"]: item for item in content["key_findings"]}
    require(list(findings) == [f"KF{i}" for i in range(1, 7)], f"{label} findings changed.")
    require(
        all(item["source_locator"].strip() for item in findings.values()),
        f"{label} source locator missing.",
    )
    evidence = {
        key: {item["label"]: item["value"] for item in finding["evidence"]}
        for key, finding in findings.items()
    }
    required_evidence = {
        "KF2": {
            "expression stratification": "100 expression bins",
            "random-background sampling": "1,000 iterations with expression-matched feature selection",
            "single-cell CRD grouping": "75th-percentile cutoff",
            "bulk-RNA grouping": "cohort median commonly used",
        },
        "KF3": {
            "survival cohort": "GSE17537, n=55",
            "survival association": "higher ClockProCRC associated with lower overall-survival probability; log-rank P<0.01",
            "RCS reference": "ClockProCRC 0.0197 corresponded to ln(HR)=0 / HR=1 in the displayed spline model",
            "GSE68468 progression comparison": "P<0.0001",
        },
        "KF4": {"single-cell evaluation cohorts": "GSE200997 and GSE196964"},
        "KF5": {
            "genetic-algorithm iterations": "100",
            "recurrent regulatory axes": "61",
            "NFATC2→SYNE1 regulatory strength in CRC": "0.607; 95% CI 0.412-0.802",
            "NFATC2→SYNE1 regulatory strength in normal mucosa": "-0.102; 95% CI -0.058-0.262",
        },
        "KF6": {
            "cell models": "HCT116 and SW480",
            "SYNE1 perturbation": "two specific siRNAs were used for knockdown",
            "Transwell result": "SYNE1 knockdown reduced migration and invasion; 3 independent biological replicates with 4 random microscopic fields averaged per experiment",
            "wound-healing result": "SYNE1 knockdown reduced migration",
            "colony-formation result": "SYNE1 knockdown reduced colony formation in both cell lines",
            "epithelial/mesenchymal markers": "E-cadherin and ZO-1 increased, while N-cadherin decreased after SYNE1 knockdown",
            "CLOCK perturbation": "CLOCK knockdown increased ClockProCRC; melatonin treatment partially restored the molecular state",
            "SYNE1 rhythmicity": "si-NC P=2.5×10^-4; si-CLOCK P=0.0704; si-CLOCK+melatonin P=3.4×10^-3",
            "SYNE1 ROC scope": "AUC=0.915 for discriminating CLOCK-knockdown experimental conditions, not for diagnosing CRC in patients",
            "melatonin condition": "0.1 mM for 24 h before RNA collection in the cell experiment",
        },
    }
    require(
        all(evidence[key].get(item) == value
            for key, checks in required_evidence.items()
            for item, value in checks.items()),
        f"{label} reviewed quantitative evidence or assay scope changed.",
    )
    require(
        len(content["qa"]) == 8
        and all(set(item["evidence_refs"]).issubset(findings) for item in content["qa"]),
        f"{label} Q&A evidence references changed.",
    )
    require(
        [norm_doi(item["doi"]) for item in content["related_papers"]]
        == ["10.1016/j.joim.2025.06.003", "10.71321/fy14v342",
            "10.1038/s41598-024-65236-5", "10.1002/mdr2.70052"],
        f"{label} related research changed.",
    )
    provenance = content["provenance"]
    require(
        set(provenance) == {
            "publisher_url", "code_url", "datasets_cohorts", "evidence_basis",
            "publication_status", "count_reconciliation", "accession_note",
            "code_note", "score_gene_set_note", "locator_note",
            "revised_publisher_supplement_url", "supporting_material",
            "institutional_repository_url", "institutional_full_text_pdf_url",
            "institutional_copy_version",
            "human_crc_single_cell_geo_url", "mouse_colon_circadian_reference_geo_url",
            "reused_crc_single_cell_geo_url",
        } and "pmid" not in provenance and "pmcid" not in provenance,
        f"{label} provenance fields changed.",
    )
    require(
        provenance["human_crc_single_cell_geo_url"]
        == "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esummary.fcgi?db=gds&id=200166555&retmode=json"
        and provenance["mouse_colon_circadian_reference_geo_url"]
        == "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esummary.fcgi?db=gds&id=200010644&retmode=json"
        and provenance["reused_crc_single_cell_geo_url"]
        == "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esummary.fcgi?db=gds&id=200200997&retmode=json",
        f"{label} GEO links must resolve to the reviewed three source records.",
    )
    require(
        provenance["institutional_repository_url"] == "https://hdl.handle.net/2437/415261"
        and provenance["institutional_full_text_pdf_url"] ==
            "https://dea.lib.unideb.hu/server/api/core/bitstreams/08031281-9f61-4950-8ec6-c6a5f69e5584/content"
        and "Article in Press" in provenance["institutional_copy_version"],
        f"{label} institutional source must retain its reviewed route and version.",
    )
    require(
        "GSE200977" in provenance["accession_note"]
        and "GSE200997" in provenance["accession_note"]
        and "50 bins" in provenance["code_note"]
        and "100 bins" in provenance["code_note"]
        and "DiffCircadian.R" in provenance["code_note"]
        and "associated code" in provenance["code_note"]
        and "559 CTD genes" in provenance["score_gene_set_note"]
        and "early peer-reviewed accepted version" in provenance["publication_status"]
        and "Version of Record" in provenance["publication_status"],
        f"{label} provenance discrepancies changed.",
    )
    scientific_fields = {key: value for key, value in content.items()
                         if key not in {"provenance", "limitations"}}
    scientific_text = json.dumps(scientific_fields, ensure_ascii=False).casefold()
    require(
        "gse200977" not in scientific_text,
        f"{label} must not use the manuscript typo as a scientific accession.",
    )
    require(
        not any(phrase in scientific_text for phrase in (
            "3,758 unique participants", "94,683 participants",
            "559-gene score", "559-gene clockprocrc", "genomic knockout",
            "crispr knockout", "gene deletion", "transwell proliferation",
            "crc diagnostic auc", "melatonin treats crc",
            "prospectively clinically validated", "clinically validated therapeutic target",
        )),
        f"{label} contains an unsupported scientific or clinical interpretation.",
    )
    require(
        "experimental conditions" in content["qa"][6]["answer"]
        and "not to CRC diagnosis" in content["qa"][6]["answer"],
        f"{label} Q&A misstates the SYNE1 AUC scope.",
    )
    page_text = visible_text(page)
    require(
        evidence["KF6"]["SYNE1 ROC scope"] in page_text
        and "AUC=0.915 for diagnosing CRC" not in page_text
        and "CRC diagnostic AUC=0.915" not in page_text,
        f"{label} must not misstate the experimental AUC as CRC diagnosis.",
    )
    require(
        not any(item.get("@type") in {"FAQPage", "ClinicalTrial", "MedicalStudy", "Drug"}
                for item in json_ld_objects(page)),
        f"{label} must not emit unsupported clinical or FAQ schema.",
    )


def validate_sars_cov2_hf_v2_regression(content, publication, page):
    label = "SARS-CoV-2/HF Paper GEO 2.0 Gold Standard"
    require(content.get("version") == 2, f"{label} must use version 2.")
    require(
        norm_doi(content.get("doi")) == SARS_COV2_HF_DOI
        and norm_doi(publication.get("doi")) == SARS_COV2_HF_DOI,
        f"{label} DOI changed.",
    )
    require(
        publication.get("slug") == "doi-10-1002-ehf2-14003",
        f"{label} slug changed.",
    )
    require(
        single_html_url(page, r'<link rel="canonical" href="([^"]*)">', f"{label} canonical")
        == f"{CANONICAL_SITE_URL}/papers/doi-10-1002-ehf2-14003.html",
        f"{label} canonical changed.",
    )
    study = content["study_profile"]
    require(study["profile_type"] == "multicohort_omics", f"{label} profile changed.")
    require("unique_total_n" not in study, f"{label} must not synthesize a total n.")
    metrics = {item["label"]: item["value"] for item in study["scale_metrics"]}
    require(
        metrics.get("GSE147507 human lung-biopsy component")
        == "2 independent uninfected donors and technical replicates from 1 deceased COVID-19 donor; the full GEO Series contains additional experimental systems"
        and metrics.get("GSE164805 external COVID-19 PBMC samples")
        == "10 COVID-19 (5 mild and 5 severe) and 5 healthy samples"
        and metrics.get("GSE9128/GDS3115 external HF PBMC arrays")
        == "8 HF pooled microarray samples and 3 pooled control microarray samples; not 11 independent participants"
        and "7 T2DM HF, 12 non-T2DM HF and 5 controls" in metrics.get("GSE26887 formal LV tissue Series", "")
        and "24 HF" in metrics.get("GSE9128 original participant population", "")
        and "12 control individuals" in metrics.get("GSE9128 original participant population", ""),
        f"{label} biological/sample/pooled-array counts changed.",
    )
    require(
        "precise grouping" in study["counting_note"]
        and "not asserted as the primary analytical contrast n" in study["counting_note"]
        and "not interchangeable" in study["counting_note"],
        f"{label} counting caveats changed.",
    )
    findings = {item["id"]: item for item in content["key_findings"]}
    require(list(findings) == [f"KF{i}" for i in range(1, 7)], f"{label} finding IDs changed.")
    require(
        [item["source_locator"] for item in findings.values()] == [
            "Results: Identification of shared transcriptomic signature between HF and COVID-19; Figure 1B-D",
            "Results: Analysis of functional characteristics relevant to common pathogenesis; Figures 2-3; Supplementary Tables S1-S2",
            "Results: Protein-protein interaction analysis; Figures 4-5; Supplementary Tables S3-S4",
            "Results: Validation of hub genes performance in two independent cohorts; Figures 6-7",
            "Results: Determination of regulatory signature and network; Figure 8A-B; Supplementary Figure S1",
            "Results: Identification of candidate pharmacologic agents; Figure 8C; Discussion: Promising therapeutics",
        ],
        f"{label} source locators changed.",
    )
    evidence = {
        key: {item["label"]: item["value"] for item in finding["evidence"]}
        for key, finding in findings.items()
    }
    require(
        evidence["KF1"]["DEG threshold"] == "|log2FC| > 1 and adjusted P < 0.05"
        and (evidence["KF1"]["COVID-19 DEGs"], evidence["KF1"]["HF DEGs"]) == ("102", "253")
        and evidence["KF1"]["shared genes"]
        == "12: S100A8, ABCB1, S100A11, PTGS2 (COX2), LY96, XCL1, RORA, CCL11, CCL4, S100A12, BCL2 and AQP9",
        f"{label} shared transcriptomic signature changed.",
    )
    require(
        evidence["KF3"]["initial PPI network"] == "62 nodes and 655 edges"
        and evidence["KF3"]["hub interaction network"] == "59 nodes and 649 edges"
        and evidence["KF3"]["ten hub genes"]
        == "TLR4, TLR2, CXCL8, IL10, STAT3, IL1B, TLR1, TP53, CCL20 and CXCL10"
        and evidence["KF3"]["seven-algorithm core"] == "TLR4, TLR2, IL10 and STAT3"
        and evidence["KF3"]["MCODE module 1"]
        == "29 nodes, 381 edges, score 27.214; includes XCL1, CCL4 and CCL11"
        and evidence["KF3"]["MCODE module 2"] == "23 nodes, 65 edges, score 11.818",
        f"{label} PPI/network evidence changed.",
    )
    require(
        evidence["KF4"]["final prioritized genes"] == "TLR4, TLR2, STAT3, IL1B and CXCL8"
        and evidence["KF4"]["five-gene PCA first-two-component explained variance"]
        == "COVID-19 96.0%; HF 93.2%; merged 89.9%"
        and evidence["KF4"]["earlier ten-hub-gene PCA explained variance"]
        == "COVID-19 88.5%; HF 90.0%"
        and "not AUC, accuracy" in findings["KF4"]["context"]
        and "P=0.006" in evidence["KF4"]["IL1B lung-tissue context"],
        f"{label} PCA scope or external expression evidence changed.",
    )
    require(
        evidence["KF5"]["TF network"] == "47 predicted TF targets, 59 nodes and 98 edges"
        and evidence["KF5"]["TF-miRNA network"]
        == "98 TFs, 137 miRNAs, 246 nodes and 310 edges"
        and evidence["KF6"]["candidate compounds"]
        == "muramyl dipeptide (MDP) and glutathione (GSH)"
        and "not treatment-efficacy evidence" in evidence["KF6"]["evidence level"],
        f"{label} regulatory or compound evidence changed.",
    )
    unsupported_scope = " ".join(content["evidence_scope"]["does_not_establish"])
    require(
        all(phrase in unsupported_scope for phrase in (
            "Germline genetic correlation", "simultaneously affected by COVID-19 and HF",
            "Prospective clinical validation", "diagnostic accuracy",
            "gut microbiome dysbiosis", "circulating LPS", "Proteomic evidence",
            "therapeutic efficacy of glutathione, muramyl dipeptide",
        )),
        f"{label} scientific scope boundaries changed.",
    )
    require(
        len(content["qa"]) == 8
        and all(set(item["evidence_refs"]).issubset(findings) for item in content["qa"])
        and "not AUC, accuracy" in content["qa"][4]["answer"]
        and "No treatment efficacy" in content["qa"][6]["answer"],
        f"{label} Q&A scope changed.",
    )
    scientific_fields = {key: value for key, value in content.items()
                         if key not in {"provenance", "limitations", "qa"}}
    require(
        "GSE26687" not in json.dumps(scientific_fields, ensure_ascii=False),
        f"{label} must not use the Figure 1 typo as a scientific dataset.",
    )
    require(
        "GSE26687" in content["qa"][7]["question"]
        and "accession typo" in content["qa"][7]["answer"]
        and "GSE26887" in content["qa"][7]["answer"]
        and all("GSE26687" not in item["question"] + item["answer"]
                for item in content["qa"][:7]),
        f"{label} accession typo explanation changed.",
    )
    provenance = content["provenance"]
    require(
        provenance.get("pmid") == "35727093"
        and provenance.get("pmcid") == "PMC9349450"
        and "GSE26687" in provenance.get("accession_note", "")
        and "GSE26887" in provenance.get("accession_note", "")
        and "Supplementary Tables S1-S4" in provenance.get("supporting_material", "")
        and "Supplementary Figure S1" in provenance.get("supporting_material", ""),
        f"{label} publication or dataset provenance changed.",
    )
    require(
        [norm_doi(item["doi"]) for item in content["related_papers"]]
        == ["10.1038/s41467-024-50415-9"],
        f"{label} related-paper identity changed.",
    )
    positive_fields = [
        content["summary"], content["author_summary"], content["research_question"],
        *(item["claim"] for item in content["key_findings"]),
        *(item["context"] for item in content["key_findings"]),
        *(evidence_item["value"] for item in content["key_findings"]
          for evidence_item in item["evidence"]),
        *(item["value"] for item in study["scale_metrics"]),
        *(item["answer"] for item in content["qa"]),
    ]
    forbidden = (
        "110 covid patients", "2 covid patients", "11 gse9128 participants",
        "8 hf patients and 3 controls",
        "covid-hf cohort", "covid-hf patients demonstrated",
        "patients with both covid-19 and hf showed", "germline genetic correlation",
        "genetic causality", "gwas evidence", "mendelian randomization evidence",
        "proteomic study", "proteomic cohort", "auc 0.96", "96% diagnostic accuracy",
        "96% accuracy", "clinically validated", "prospectively validated",
        "lps biomarker validated", "gut microbiome was measured",
        "gsh treats covid-19", "gsh treats heart failure", "mdp treats covid-19",
        "mdp treats heart failure", "therapeutic efficacy was demonstrated",
        "validated therapy",
    )
    for field in positive_fields:
        for clause in re.split(r"(?<=[.!?])\s+|;\s+", field.casefold()):
            if re.search(r"\b(no|not|never|without|did not|does not)\b", clause):
                continue
            require(
                not any(phrase in clause for phrase in forbidden),
                f"{label} contains an unsupported positive scientific claim.",
            )
    require(
        not any(item.get("@type") in {"FAQPage", "ClinicalTrial", "MedicalStudy", "Drug"}
                for item in json_ld_objects(page)),
        f"{label} must not emit unsupported clinical or FAQ schema.",
    )


def validate_kif13b_mertk_v2_regression(content, publication, page):
    label = "KIF13B/MERTK Paper GEO 2.0 Gold Standard"
    require(content.get("version") == 2, f"{label} version changed.")
    require(norm_doi(content.get("doi")) == KIF13B_MERTK_DOI
            and norm_doi(publication.get("doi")) == KIF13B_MERTK_DOI,
            f"{label} DOI changed.")
    slug = "doi-10-1093-eurheartj-ehaf523"
    require(publication.get("slug") == slug, f"{label} slug changed.")
    require(single_html_url(page, r'<link rel="canonical" href="([^"]*)">',
                            f"{label} canonical")
            == f"{CANONICAL_SITE_URL}/papers/{slug}.html",
            f"{label} canonical changed.")
    study = content["study_profile"]
    require(study["profile_type"] == "multicohort_omics"
            and "mechanistic" in study["study_design"].casefold()
            and "preclinical" in study["study_design"].casefold()
            and "unique_total_n" not in study,
            f"{label} study design or counting scope changed.")
    metrics = {item["label"]: item["value"] for item in study["scale_metrics"]}
    required_metrics = {
        "GSE40231 arterial-wall samples": ("40 non-atherosclerotic", "40 atherosclerotic", "samples"),
        "Human carotid lesion tissues": ("n=6", "n=6", "lesions"),
        "Mouse plaque progression": ("12 or 20 weeks", "n=6"),
        "Global Kif13b loss": ("12 weeks", "n=6"),
        "Public single-cell GSE155513": ("n=1 single-cell library", "8-week", "26-week"),
        "Study-generated aortic single-cell experiment": ("Five mice pooled into one single-cell library per genotype", "20 weeks", "12 weeks"),
        "Public macrophage single-cell GSE215103": ("Apoe-deficient",),
        "Myeloid conditional model": ("n=9", "n=6", "AAV8-PCSK9", "12 weeks"),
        "Bone-marrow transplantation": ("n=6", "12 weeks"),
        "BMDM transcriptomics": ("n=3 per group",),
        "NX-1607 mouse intervention": ("20 weeks total", "5 mg/kg/day", "final 16 weeks", "n=6"),
    }
    require(all(label_key in metrics and all(needle in metrics[label_key] for needle in needles)
                for label_key, needles in required_metrics.items())
            and "not five independent libraries" in study["counting_note"],
            f"{label} evidence scale or pooled-library semantics changed.")
    findings = {item["id"]: item for item in content["key_findings"]}
    require(list(findings) == [f"KF{i}" for i in range(1, 8)],
            f"{label} finding inventory changed.")
    evidence = {key: " ".join(item["label"] + " " + item["value"]
                              for item in finding["evidence"])
                for key, finding in findings.items()}
    anchors = {
        "KF1": ("GSE40231", "40 non-atherosclerotic", "40 atherosclerotic", "n=6"),
        "KF2": ("n=6", "cholesterol and triglycerides increased", "twofold", "more than threefold", "Apoe"),
        "KF3": ("GSE155513", "one single-cell library", "Five aortas were pooled", "14 clusters", "eight cell types", "Cd80", "Cd206", "Il1b", "Spp1", "GSE215103"),
        "KF4": ("n=9", "n=6", "AAV8-PCSK9", "plasma-lipid", "donor marrow"),
        "KF5": ("n=3", "n=5", "MERTK", "n=10", "restoration"),
        "KF6": ("Mertk mRNA was unchanged", "40%", "16 hours", "MG132", "chloroquine", "ubiquitination", "ITCH", "CBL", "incomplete"),
        "KF7": ("50 nM", "100 nM", "5 mg/kg/day", "final 16 weeks", "20 weeks", "n=6", "white blood cells and lymphocytes declined"),
    }
    require(all(all(needle in evidence[key] for needle in needles)
                for key, needles in anchors.items()),
            f"{label} required finding evidence changed.")
    require(all("Results:" in item["source_locator"] and "Figure" in item["source_locator"]
                and item["source_locator"] in page for item in findings.values()),
            f"{label} source locators changed or are absent from HTML.")
    scope = " ".join(content["evidence_scope"]["does_not_establish"])
    require(all(term in scope.casefold() for term in ("human kif13b causality", "global ldlr-deficient",
            "macrophage-exclusive", "five independent single-cell libraries",
            "one definitive diet duration", "itch-to-cbl", "cblb", "human atherosclerosis")),
            f"{label} evidence boundary changed.")
    provenance = content["provenance"]
    identity = provenance.get("nx_target_identity_note", "")
    duration = provenance.get("scrna_duration_note", "")
    require(provenance.get("pmid") == "40709729" and "pmcid" not in provenance
            and all(token in provenance.get("source_material", "")
                    for token in ("GSE40231", "GSE155513", "GSE215103", "S1–S7"))
            and all(token in identity for token in ("article describes NX-1607 as a CBL inhibitor",
                "CBL-B/CBLB inhibitor", "CBL and CBLB are distinct genes",
                "does not unambiguously validate"))
            and all(token in duration for token in ("20 weeks of Western diet",
                "12 weeks of high-fat diet", "five mice", "one library per genotype", "discrepancy"))
            and "advanced malignancies" in provenance.get("clinical_context_note", "")
            and "not an atherosclerosis clinical trial" in provenance.get("clinical_context_note", ""),
            f"{label} target identity, single-cell discrepancy or provenance changed.")
    require(len(content["qa"]) == 8 and len(content["limitations"]) >= 11
            and [norm_doi(item["doi"]) for item in content["related_papers"]]
            == ["10.1172/jci194175", "10.1186/s12967-022-03795-9"],
            f"{label} Q&A, limitations or related-paper scope changed.")
    positive_fields = [content["summary"], content["author_summary"],
        content["research_question"], *(item["claim"] for item in findings.values()),
        *(item["context"] for item in findings.values()),
        *(item["value"] for finding in findings.values() for item in finding["evidence"]),
        *(item["value"] for item in study["scale_metrics"]),
        *(item["answer"] for item in content["qa"])]
    forbidden = ("prevents atherosclerosis in humans", "treats human atherosclerosis",
        "clinically validated kif13b", "kif13b clinical efficacy", "nx-1607 clinically validated",
        "nx-1607 treats atherosclerosis patients", "nx-1607 phase i atherosclerosis trial",
        "nx-1607 approved for atherosclerosis", "proven human anti-atherosclerotic therapy",
        "no adverse effects", "all kif13b models were lipid-independent",
        "macrophage-exclusive knockout", "macrophages were transplanted",
        "mertk transcriptionally regulated by kif13b", "kif13b transcriptionally activates mertk",
        "itch-mediated cbl degradation conclusively proven", "cbl and cblb are the same gene",
        "nx-1607 definitively proves the cbl mechanism", "80 independent participants",
        "five independent scrna libraries", "n=5 biological replicate scrna libraries",
        "gse155513 n=1 mouse", "reversed 20-week established advanced atherosclerosis")
    for field in positive_fields:
        for clause in re.split(r"(?<=[.!?])\s+|;\s+", field.casefold()):
            if re.search(r"\b(no|not|never|without|did not|does not)\b", clause):
                continue
            require(not any(phrase in clause for phrase in forbidden),
                    f"{label} contains an unsupported positive scientific claim.")
    require(not any(item.get("@type") in {"FAQPage", "ClinicalTrial", "MedicalStudy", "Drug"}
                    for item in json_ld_objects(page)),
            f"{label} must not emit unsupported clinical or FAQ schema.")


def validate_circadian_review_v2_regression(content, publication, page):
    label = "Circadian cardiovascular narrative review Paper GEO 2.0"
    require(content.get("version") == 2, f"{label} version changed.")
    require(norm_doi(content.get("doi")) == CIRCADIAN_REVIEW_DOI
            and norm_doi(publication.get("doi")) == CIRCADIAN_REVIEW_DOI,
            f"{label} DOI changed.")
    slug = "doi-10-1002-mdr2-70052"
    require(publication.get("slug") == slug,
            f"{label} slug changed.")
    require(single_html_url(page, r'<link rel="canonical" href="([^"]*)">',
                            f"{label} canonical")
            == f"{CANONICAL_SITE_URL}/papers/{slug}.html",
            f"{label} canonical changed.")
    study = content["study_profile"]
    require(study["profile_type"] == "narrative_review"
            and "Narrative evidence synthesis" in study["study_design"]
            and "no new dataset" in study["evidence_type"]
            and "preclinical chronotherapy" in study["translation_scope"]
            and "universal time-specific dosing" in study["translation_scope"],
            f"{label} review identity or translation scope changed.")
    require(not any(key in study for key in (
        "unique_total_n", "population", "primary_endpoint", "secondary_endpoint",
        "cohorts", "external_validation"))
        and "model_profile" not in content,
        f"{label} must not present a cohort or new model.")
    metrics = {item["label"]: item["value"] for item in study["scale_metrics"]}
    require(metrics == {
        "Article type": "Review Article",
        "Bibliography": "392 references",
        "Tables": "5 synthesis tables",
        "Figures": "9 figures",
        "New data": "None created or analyzed",
    } and "392 bibliography entries" in study["counting_note"]
      and "not a systematic count" in study["counting_note"]
      and "no newly generated or newly analyzed dataset" in study["counting_note"],
      f"{label} review evidence scale or no-new-data guard changed.")
    findings = {item["id"]: item for item in content["key_findings"]}
    require(list(findings) == [f"KF{i}" for i in range(1, 9)],
            f"{label} finding inventory changed.")
    anchors = {
        "KF1": ("CLOCK-BMAL1", "PER/CRY", "REV-ERB/ROR"),
        "KF2": ("PRR", "NF-kB", "NLRP3"),
        "KF3": ("neutrophils", "monocytes/macrophages", "lymphocytes", "dendritic cells"),
        "KF4": ("atherosclerosis", "stroke", "ischemic heart disease", "heart failure"),
        "KF5": ("Preclinical", "time-dependent"),
        "KF6": ("heterogeneous", "universal optimal dosing time"),
        "KF7": ("methodological", "translational gaps"),
        "KF8": ("mechanistic rhythmicity", "preclinical time-of-day efficacy",
                "human surrogate effects", "hard cardiovascular outcomes"),
    }
    require(all(all(token.casefold() in findings[key]["claim"].casefold()
                    for token in tokens) for key, tokens in anchors.items()),
            f"{label} evidence framework changed.")
    require("Hygia" in " ".join(item["value"] for item in findings["KF6"]["evidence"])
            and "BedMed" in " ".join(item["value"] for item in findings["KF6"]["evidence"])
            and "not equivalent to proven reductions" in findings["KF6"]["context"],
            f"{label} clinical timing conflict or evidence boundary changed.")
    expected_locators = [
        "Sections 2.1-2.4; Figures 1-2; Tables 1-2.",
        "Sections 3-4; Figure 3; Table 3.",
        "Section 5; Figures 4-5.",
        "Sections 6.1-6.4; Figures 6-8.",
        "Section 7.1; Table 4.",
        "Section 7.2; Table 5.",
        "Sections 8.1-8.4.",
        "Section 7.2; Table 5; Sections 8.1-8.4.",
    ]
    require([item["source_locator"] for item in findings.values()] == expected_locators
            and all(locator in page for locator in expected_locators),
            f"{label} source locators changed or are absent from HTML.")
    provenance = content["provenance"]
    require(provenance.get("article_type") == "Review Article"
            and provenance.get("data_availability")
            == "No new data were created or analyzed in this study."
            and provenance.get("formal_structure")
            == "Figures 1-9; Tables 1-5; references 1-392."
            and not any(key in provenance for key in ("pmid", "pmcid", "trial_registration", "dataset_accession")),
            f"{label} provenance changed or invented identifiers appeared.")
    require(len(content["qa"]) == 11
            and "Hygia" in content["qa"][6]["answer"]
            and "BedMed" in content["qa"][6]["answer"]
            and "universal bedtime recommendation" in content["qa"][6]["answer"]
            and [norm_doi(item["doi"]) for item in content["related_papers"]]
            == ["10.1038/s41598-024-65236-5", "10.1186/s12967-022-03795-9",
                "10.1093/eurheartj/ehaf523"],
            f"{label} Q&A or related-research scope changed.")
    pilot = content.get("citation_pilot")
    require(isinstance(pilot, dict)
            and len(pilot["methodology_boundaries"]) == 6
            and [row["id"] for row in pilot["evidence_matrix"]] == [
                "evidence-rev-erb", "evidence-nlrp3", "evidence-aspirin",
                "evidence-beta-blockers", "evidence-sglt2", "evidence-colchicine",
                "evidence-antihypertensive-timing", "evidence-mra-arni",
            ]
            and [source["doi"] for source in pilot["selected_evidence_sources"]] == [
                "10.1038/s42003-019-0595-z", "10.1016/j.jacc.2022.03.370",
                "10.1161/hypertensionaha.114.04980", "10.1160/th-14-05-0453",
                "10.1093/eurheartj/ehz754", "10.1001/jama.2025.4390",
                "10.1001/jamanetworkopen.2025.19354",
            ]
            and all(content["qa"][index]["evidence_refs"] == ["KF6", "KF8"]
                    for index in (6, 7, 8))
            and content["qa"][5]["evidence_refs"] == ["KF5", "KF8"],
            f"{label} citation-pilot inventory or claim relationships changed.")
    require("not a systematic review" in pilot["methodology_boundaries"][0]
            and "not a synthetic study count" in pilot["methodology_boundaries"][1]
            and "not be converted directly" in pilot["methodology_boundaries"][3]
            and "do not by themselves prove" in pilot["methodology_boundaries"][4]
            and "does not support a universal bedtime-dosing recommendation"
            in pilot["methodology_boundaries"][5],
            f"{label} methodological boundaries changed.")
    matrix = {row["id"]: row for row in pilot["evidence_matrix"]}
    require("No human cardiovascular outcome validation"
            in matrix["evidence-rev-erb"]["hard_outcome_status"]
            and "ZT06 is not a human dosing recommendation"
            in matrix["evidence-rev-erb"]["hard_outcome_status"]
            and "MI/stroke reduction" in matrix["evidence-aspirin"]["hard_outcome_status"]
            and "BedMed did not reproduce" in matrix[
                "evidence-antihypertensive-timing"]["hard_outcome_status"],
            f"{label} clinical outcome boundaries changed.")
    positive_fields = [content["summary"], content["research_question"],
        content["author_summary"], study["study_design"], study["evidence_type"],
        study["translation_scope"],
        *(finding["claim"] for finding in findings.values()),
        *(finding["context"] for finding in findings.values()),
        *(item["value"] for finding in findings.values() for item in finding["evidence"]),
        *(item["answer"] for item in content["qa"]),
        *(row[key] for row in pilot["evidence_matrix"]
          for key in ("rationale", "timing_tested", "evidence_level",
                      "main_endpoint", "hard_outcome_status")),
        *(source["relationship"] for source in pilot["selected_evidence_sources"])]
    forbidden = (
        "systematic review", "meta-analysis", "prospective validation",
        "retrospective cohort", "randomized chronotherapy trial performed",
        "new patient cohort", "new experimental dataset", "pooled effect size",
        "392 participants", "392 independent studies", "n=392 participants",
        "rev-erb agonists clinically proven", "sr9009 clinically effective",
        "all antihypertensives should be taken at bedtime",
        "bedtime antihypertensive dosing reduces cardiovascular events universally",
        "bedtime aspirin prevents", "sglt2 inhibitor timing is clinically established",
        "colchicine timing is clinically established", "arni evening dosing is clinically proven",
        "mra timing is clinically established", "nlrp3 chronotherapy is clinically validated",
    )
    for field in positive_fields:
        for clause in re.split(r"(?<=[.!?])\s+|;\s+", field.casefold()):
            if re.search(r"\b(no|not|never|without|did not|does not)\b", clause):
                continue
            require(not any(phrase in clause for phrase in forbidden),
                    f"{label} contains an unsupported positive scientific claim.")
    require(not any(item.get("@type") in {"FAQPage", "ClinicalTrial", "MedicalStudy", "Dataset"}
                    for item in json_ld_objects(page)),
            f"{label} must not emit clinical, dataset or FAQ schema.")


def validate_kif13b_vsmc_v2_regression(content, publication, page):
    label = "JCI KIF13B/VSMC Paper GEO 2.0"
    slug = "doi-10-1172-jci194175"
    title = ("Vascular smooth muscle cell-derived KIF13B inhibits "
             "proinflammatory responses to protect against atherosclerosis")
    require(content.get("version") == 2
            and norm_doi(content.get("doi")) == KIF13B_VSMC_DOI
            and norm_doi(publication.get("doi")) == KIF13B_VSMC_DOI
            and content.get("display_title") == publication.get("title") == title
            and publication.get("slug") == slug,
            f"{label} identity changed.")
    require(single_html_url(page, r'<link rel="canonical" href="([^"]*)">',
                            f"{label} canonical")
            == f"{CANONICAL_SITE_URL}/papers/{slug}.html",
            f"{label} canonical changed.")
    authors = publication_authors(publication)
    require(len(authors) == 20 and authors[4] == "Ge Zhang"
            and "researcher_author_positions" not in publication,
            f"{label} author metadata changed.")
    study = content["study_profile"]
    require(study["profile_type"] == "multicohort_omics"
            and "unique_total_n" not in study and "model_profile" not in content,
            f"{label} evidence design or denominator scope changed.")
    metrics = {item["label"]: item["value"] for item in study["scale_metrics"]}
    anchors = {
        "Local paired carotid CEA cohort": ("6 patients", "paired regions", "n=4 regions", "n=6 regions"),
        "GSE120521": ("4 carotid endarterectomy patients", "4 stable", "4 unstable"),
        "PXD062283": ("87 human carotid plaques overall", "stable n=19", "unstable n=38"),
        "Human methylation evidence": ("Three independent", "not be summed"),
        "Human spatial evidence": ("GSE274572", "no new participant count"),
        "VSMC-specific PCSK9 mouse model": ("male", "20 weeks", "n=8 per group", "n=4 per group"),
        "Mouse single-cell experiment": ("five mice were pooled into one", "per genotype", "20-week", "12-week"),
        "Primary HASMC perturbation": ("n=3", "n=5", "n=6"),
        "KLF4 and KCTD10 rescue": ("n=3", "n=10"),
        "Kenpaullone intervention": ("10 µM", "1 mg/kg/day", "final 12 weeks", "20-week", "n=6 per group"),
    }
    require(set(metrics) == set(anchors)
            and all(all(token in metrics[key] for token in tokens)
                    for key, tokens in anchors.items())
            and "not five independent single-cell libraries" in study["counting_note"]
            and "not prospective clinical validation" in study["counting_note"],
            f"{label} evidence denominators or counting boundaries changed.")
    findings = content["key_findings"]
    require([item["id"] for item in findings] == [f"KF{i}" for i in range(1, 8)]
            and all(item["source_locator"] in page for item in findings),
            f"{label} findings or source locators changed.")
    require(all(term in findings[5]["context"] for term in (
        "predictive", "KCTD10-KLF4 association", "remains unresolved"))
            and all(term in findings[6]["context"] for term in (
                "not established as a KLF4-selective drug", "preclinical",
                "does not prove KLF4-selective pharmacology or human treatment efficacy")),
            f"{label} mechanistic or Kenpaullone boundary changed.")
    require(len(content["qa"]) == 10
            and [norm_doi(item["doi"]) for item in content["related_papers"]]
            == ["10.1093/eurheartj/ehaf523", "10.1186/s12967-022-03795-9"],
            f"{label} Q&A or related-paper scope changed.")
    provenance = content["provenance"]
    require(provenance.get("pmid") == "41609725"
            and provenance.get("pmcid") == "PMC12987658"
            and all(token in provenance.get("scrna_note", "")
                    for token in ("Five mice", "one single-cell library per genotype",
                                  "20 weeks", "12 weeks", "discrepancy"))
            and all(token in provenance.get("figure5_note", "")
                    for token in ("VSMC-Fib4", "VSMC-Fib1", "does not over-resolve"))
            and all(token in provenance.get("kenpaullone_note", "")
                    for token in ("preclinical rescue", "CDK/GSK3β", "selectivity is not established")),
            f"{label} provenance or source discrepancies changed.")
    scope = " ".join(content["evidence_scope"]["does_not_establish"]).casefold()
    require(all(token in scope for token in (
        "causes plaque instability in humans", "proven therapeutic efficacy",
        "selective for klf4", "five mice were pooled into one library",
        "one definitive single-cell diet duration",
        "mechanism by which kif13b regulates kctd10 abundance",
        "only male mice")),
        f"{label} evidence boundaries changed.")
    require(any("Only male mice" in item for item in content["limitations"])
            and any("VSMC-Fib4" in item and "VSMC-Fib1" in item
                    for item in content["limitations"]),
            f"{label} limitations changed.")
    positive_fields = [
        content["summary"], content["research_question"], content["author_summary"],
        *(item["claim"] for item in findings),
        *(item["context"] for item in findings),
        *(evidence["value"] for finding in findings for evidence in finding["evidence"]),
        *(item["answer"] for item in content["qa"]),
    ]
    forbidden = (
        "selective klf4 inhibitor", "human treatment efficacy",
        "five independent scrna libraries", "prospective clinical validation",
        "kif13b methylation causes", "kif13b directly binds kctd10",
        "lipid-independent in humans",
    )
    for field in positive_fields:
        for clause in re.split(r"(?<=[.!?])\s+|;\s+", field.casefold()):
            if re.search(r"\b(no|not|never|without|did not|does not)\b", clause):
                continue
            require(not any(phrase in clause for phrase in forbidden),
                    f"{label} contains an unsupported positive scientific claim.")
    require(not any(item.get("@type") in {"FAQPage", "ClinicalTrial", "MedicalStudy", "Drug"}
                    for item in json_ld_objects(page)),
            f"{label} must not emit unsupported clinical or FAQ schema.")


def validate_v2_inventory(v2_dois):
    require(v2_dois, "At least one Paper GEO 2.0 page is required.")
    require(
        AIHFLEVEL_DOI in v2_dois,
        "AIHFLevel must remain a Paper GEO 2.0 Gold Standard page.",
    )
    require(
        APVS_DOI in v2_dois,
        "APVS must remain a Paper GEO 2.0 Gold Standard page.",
    )
    require(
        SMC_FATE_DOI in v2_dois,
        "SMC fate must remain a Paper GEO 2.0 Gold Standard page.",
    )
    require(
        OLINK_DCM_DOI in v2_dois,
        "Olink DCM must remain a Paper GEO 2.0 Gold Standard page.",
    )
    require(
        CLOCKPROCRC_DOI in v2_dois,
        "ClockProCRC must remain a Paper GEO 2.0 Gold Standard page.",
    )
    require(
        SARS_COV2_HF_DOI in v2_dois,
        "SARS-CoV-2/HF must remain a Paper GEO 2.0 Gold Standard page.",
    )
    require(KIF13B_MERTK_DOI in v2_dois,
            "KIF13B/MERTK must be a Paper GEO 2.0 Gold Standard page.")
    require(CIRCADIAN_REVIEW_DOI in v2_dois,
            "Circadian review must be a Paper GEO 2.0 Gold Standard page.")
    require(KIF13B_VSMC_DOI in v2_dois,
            "JCI KIF13B/VSMC must be a Paper GEO 2.0 Gold Standard page.")
    require(
        len(v2_dois) == len(set(v2_dois)),
        "Paper GEO 2.0 DOI values must be unique.",
    )


def validate_citations(publications, config):
    enhancements = load_citation_metadata(publications)
    official_abstracts = load_official_abstracts(publications, citation_metadata=enhancements)
    scholarly_ids = load_identifiers(publications, enhancements)
    require(CITATIONS_DIR.is_dir(), "Generated citations directory is missing.")
    expected_names = set()
    counts = {"eligible": 0, "skipped": 0, "bib": 0, "ris": 0, "csl": 0}
    for publication in publications:
        slug = validate_slug(publication["slug"])
        page = (PAPERS_DIR / f"{slug}.html").read_text(encoding="utf-8")
        record = citation_record(publication, enhancements, config["site_url"],
                                 official_abstracts.get(norm_doi(publication.get("doi"))))
        if record is None:
            counts["skipped"] += 1
            require('id="cite-this-paper"' not in page,
                    f"Ineligible publication {slug} has a citation section.")
            require("../assets/citation.js" not in page,
                    f"Ineligible publication {slug} loads citation script.")
            continue
        counts["eligible"] += 1
        require(page.count('id="cite-this-paper"') == 1,
                f"Eligible publication {slug} must have one citation section.")
        require(page.count("../assets/citation.js") == 1,
                f"Eligible publication {slug} must load one local citation script.")
        require(html.escape(citation_plain_text(record)) in page,
                f"Plain citation differs from verified record for {slug}.")
        require(f'href="{record["doi_url"]}"' in page,
                f"Full DOI URL is missing from {slug} citation section.")
        files = citation_files(record)
        export_record = citation_export_record(record, scholarly_ids)
        renderers = {"bib": render_bibtex, "ris": render_ris, "csl": render_csl_json}
        for format_name, filename in files.items():
            expected_names.add(filename)
            counts[format_name] += 1
            require(f'href="../citations/{filename}"' in page,
                    f"Citation download link missing from {slug}.html: {filename}")
            path = CITATIONS_DIR / filename
            require(path.is_file(), f"Citation export missing: {filename}")
            content = path.read_text(encoding="utf-8")
            require(content == renderers[format_name](export_record),
                    f"Citation export does not preserve source identity: {filename}")
            if format_name == "csl":
                csl = json.loads(content)
                expected_authors = record.get("ris_authors")
                if expected_authors is None:
                    expected_authors = [{"literal": name} for name in record["authors"]]
                require(csl["DOI"] == record["doi"] and csl["title"] == record["title"]
                        and csl["author"] == expected_authors,
                        f"CSL identity or author sequence mismatch: {filename}")
        expected_date = record.get("publication_date", "").replace("-", "/") or str(record["year"])
        require(meta_contents(page, "citation_publication_date") == [expected_date],
                f"Highwire publication date mismatch for {slug}.")
        if record.get("publication_date"):
            require(meta_contents(page, "citation_date") == [expected_date],
                    f"Highwire full date mismatch for {slug}.")
        else:
            require(not meta_contents(page, "citation_date"),
                    f"Unverified full citation date for {slug}.")
        for source, tag in (
            ("volume", "citation_volume"), ("issue", "citation_issue"),
            ("first_page", "citation_firstpage"), ("last_page", "citation_lastpage"),
            ("article_number", "citation_article_number"),
            ("issn", "citation_issn"), ("eissn", "citation_eIssn"),
            ("publisher", "citation_publisher"), ("pmid", "citation_pmid"),
        ):
            value = highwire_first_page(record) if source == "first_page" else record.get(source)
            expected = [value] if value else []
            if source == 'issn' and not expected and record.get('eissn'):
                expected = [record['eissn']]
            require(meta_contents(page, tag) == expected,
                    f"Highwire {tag} mismatch for {slug}.")
    actual_names = {path.name for path in CITATIONS_DIR.iterdir()}
    require(actual_names == expected_names,
            f"Orphan/missing citation files: {sorted(actual_names ^ expected_names)}")
    return counts


def validate_site():
    search_overrides = search_metadata.load(ROOT)
    require(PROFILE_CONFIG_PATH.is_file(), "data/profile_config.json is missing.")
    profile = load_profile_config()
    require(
        bool(str(profile.get("researcher_name") or "").strip()),
        "English researcher name is missing from profile_config.json.",
    )
    require(
        bool(str(profile.get("researcher_name_zh") or "").strip()),
        "Chinese researcher name is missing from profile_config.json.",
    )
    biography = profile.get("biography")
    require(
        isinstance(biography, dict)
        and isinstance(biography.get("en"), str)
        and bool(biography["en"].strip()),
        "profile_config.json biography.en must be non-empty.",
    )
    require(
        isinstance(biography, dict)
        and isinstance(biography.get("zh"), str)
        and bool(biography["zh"].strip()),
        "profile_config.json biography.zh must be non-empty.",
    )
    require(
        isinstance(profile.get("affiliations"), list)
        and bool(profile["affiliations"])
        and isinstance(profile["affiliations"][0], dict)
        and isinstance(profile["affiliations"][0].get("name"), str)
        and bool(profile["affiliations"][0]["name"].strip()),
        "profile_config.json primary affiliation must be non-empty.",
    )
    require(
        "homepage_top_label" in profile
        and isinstance(profile["homepage_top_label"], str)
        and profile["homepage_top_label"] == profile["homepage_top_label"].strip(),
        "profile_config.json homepage_top_label must be a trimmed string.",
    )
    homepage_research = validate_homepage_research(profile)
    require(
        isinstance(profile.get("research_areas"), list)
        and bool(profile["research_areas"])
        and all(
            isinstance(value, str) and bool(value.strip())
            for value in profile["research_areas"]
        ),
        "profile_config.json research_areas must be a non-empty array of non-empty strings.",
    )
    require(
        isinstance(profile.get("description"), str)
        and bool(profile["description"].strip()),
        "profile_config.json description must be non-empty.",
    )
    require(
        isinstance(profile.get("disambiguating_description"), str)
        and bool(profile["disambiguating_description"].strip()),
        "profile_config.json disambiguating_description must be non-empty.",
    )
    require(
        bool(re.fullmatch(r"\d{4}-\d{4}-\d{4}-\d{3}[\dX]", profile.get("orcid", ""))),
        "profile_config.json ORCID must use the 0000-0000-0000-0000 format.",
    )
    require(
        profile["external_links"]["orcid"]
        == f"https://orcid.org/{profile['orcid']}",
        "profile_config.json ORCID URL does not match its ORCID value.",
    )
    require(
        all(
            isinstance(item, dict) and bool(str(item.get("name") or "").strip())
            for item in profile["affiliations"]
        ),
        "profile_config.json affiliations must contain named organizations.",
    )
    require(
        all(str(value).startswith("https://") for value in profile["external_links"].values()),
        "profile_config.json external links must use HTTPS.",
    )
    site_config_payload = json.loads(SITE_CONFIG_PATH.read_text(encoding="utf-8"))
    duplicated_profile_keys = {
        "researcher_name",
        "researcher_name_zh",
        "person_id",
        "orcid",
        "google_scholar_url",
        "researchgate_url",
        "github_url",
    }
    require(
        not duplicated_profile_keys.intersection(site_config_payload),
        "Profile identity fields must only be stored in profile_config.json.",
    )
    config = load_site_config(profile)
    require(
        config["site_url"] == CANONICAL_SITE_URL,
        f"Canonical site origin must be {CANONICAL_SITE_URL}.",
    )
    require(INDEXNOW_CONFIG_PATH.is_file(), "data/indexnow_config.json is missing.")
    indexnow_config = json.loads(INDEXNOW_CONFIG_PATH.read_text(encoding="utf-8"))
    require(
        indexnow_config.get("enabled") is True,
        "IndexNow notifications must be enabled.",
    )
    require(
        indexnow_config.get("host") == "drgezhang.com",
        "IndexNow host must be drgezhang.com.",
    )
    indexnow_key = indexnow_config.get("key")
    require(
        isinstance(indexnow_key, str)
        and bool(re.fullmatch(r"[A-Za-z0-9-]{8,128}", indexnow_key)),
        "IndexNow key must contain 8–128 letters, numbers, or dashes.",
    )
    expected_key_location = f"{CANONICAL_SITE_URL}/{indexnow_key}.txt"
    require(
        indexnow_config.get("key_location") == expected_key_location,
        "IndexNow key_location must be the canonical HTTPS root key URL.",
    )
    indexnow_key_path = ROOT / f"{indexnow_key}.txt"
    require(indexnow_key_path.is_file(), "IndexNow root key file is missing.")
    indexnow_key_content = indexnow_key_path.read_text(encoding="utf-8")
    require(
        indexnow_key_content in {indexnow_key, indexnow_key + "\n"},
        "IndexNow root key file content does not exactly match the configured key.",
    )
    require(
        config["person_id"] == f"{config['site_url']}/#person",
        "Canonical Person @id must use the site origin and #person fragment.",
    )
    master = load_master()
    public_expected = [item for item in master if not is_withdrawn(item)]
    citation_metadata = load_citation_metadata(public_expected)
    official_abstracts = load_official_abstracts(public_expected, citation_metadata=citation_metadata)
    withdrawn = [item for item in master if is_withdrawn(item)]
    public_json = json.loads((ROOT / "publications.json").read_text(encoding="utf-8"))
    paper_index_payload = json.loads((ROOT / "paper_index.json").read_text(encoding="utf-8"))
    paper_index = paper_index_payload.get("papers", [])
    featured = load_featured()
    deep_geo = load_deep_geo()
    master_by_token = index_master(master)
    validate_controller_entries(featured, master_by_token, "Featured")
    validate_controller_entries(deep_geo, master_by_token, "Deep GEO")
    validate_html_text_decoding(master)

    master_dois = [norm_doi(item.get("doi")) for item in master if norm_doi(item.get("doi"))]
    require(
        len(master_dois) == len(set(master_dois)),
        "Master database contains duplicate DOI values.",
    )
    require(
        all("featured" not in item for item in master),
        "Legacy Featured flags remain in master metadata.",
    )
    for item in master:
        if "authors" not in item:
            continue
        require(
            isinstance(item["authors"], list)
            and bool(item["authors"])
            and item["authors"] == publication_authors(item),
            f"Invalid authors list for {item.get('title')!r}.",
        )
    require(
        len(public_json) == len(public_expected),
        f"publications.json count {len(public_json)} != expected {len(public_expected)}.",
    )
    require(
        len(paper_index) == len(public_expected),
        f"paper_index count {len(paper_index)} != expected {len(public_expected)}.",
    )
    require(
        paper_index_payload.get("researcher")
        == {
            "name": config["researcher_name"],
            "alternateName": config["researcher_name_zh"],
            "url": config["person_id"],
            "orcid": config["orcid"],
        },
        "paper_index.json researcher identity is wrong.",
    )
    require(
        not any(is_withdrawn(item) for item in public_json),
        "Withdrawn record appears in publications.json.",
    )
    withdrawn_dois = {norm_doi(item.get("doi")) for item in withdrawn if item.get("doi")}
    require(
        not withdrawn_dois.intersection(
            norm_doi(item.get("doi")) for item in paper_index if item.get("doi")
        ),
        "Withdrawn DOI appears in paper_index.json.",
    )

    slugs = [validate_slug(item.get("slug")) for item in public_expected]
    require(len(slugs) == len(set(slugs)), "Public paper slugs are not unique.")
    html_files = sorted(PAPERS_DIR.glob("*.html"))
    md_files = sorted(PAPERS_DIR.glob("*.md"))
    validate_ga4_rendering(
        [ROOT / "index.html", ROOT / "publications.html", ROOT / QUESTION_PATH, *html_files],
        [*(ROOT / search_metadata.route(url) for url in research_guides.urls(ROOT)),
         ROOT / search_metadata.SAMPLE_MAP_PATH],
        [ROOT / topic_path(topic_id) for topic_id in TOPIC_METADATA],
    )
    require(
        len(html_files) == len(public_expected),
        f"HTML paper count {len(html_files)} != public count {len(public_expected)}.",
    )
    require(
        len(md_files) == len(public_expected),
        f"Markdown paper count {len(md_files)} != public count {len(public_expected)}.",
    )
    require(
        {path.stem for path in html_files} == set(slugs),
        "HTML paper slugs do not exactly match public master records.",
    )
    require(
        {path.stem for path in md_files} == set(slugs),
        "Markdown paper slugs do not exactly match public master records.",
    )
    for item in withdrawn:
        slug = str(item.get("slug") or "").strip()
        if slug:
            require(not (PAPERS_DIR / f"{slug}.html").exists(), "Withdrawn HTML page exists.")
            require(not (PAPERS_DIR / f"{slug}.md").exists(), "Withdrawn Markdown page exists.")
    for slug in LEGACY_DEEP_SLUGS:
        require((PAPERS_DIR / f"{slug}.html").is_file(), f"Legacy URL missing: {slug}.html")
        require((PAPERS_DIR / f"{slug}.md").is_file(), f"Legacy Markdown missing: {slug}.md")

    canonical_urls = []
    public_by_token = {publication_token(item): item for item in public_expected}
    public_by_doi = {
        norm_doi(item.get("doi")): item
        for item in public_expected
        if norm_doi(item.get("doi"))
    }
    deep_tokens = {controller_token(entry) for entry in deep_geo}
    featured_tokens = {controller_token(entry) for entry in featured}
    paper_geo_statuses = {}
    citation_author_pages = 0
    schema_author_array_pages = 0
    v2_dois = []
    for item in public_expected:
        slug = item["slug"]
        page = (PAPERS_DIR / f"{slug}.html").read_text(encoding="utf-8")
        markdown = (PAPERS_DIR / f"{slug}.md").read_text(encoding="utf-8")
        canonical = single_html_url(
            page,
            r'<link rel="canonical" href="([^"]+)"',
            f"{slug}.html canonical URL",
        )
        canonical_urls.append(canonical)
        expected_url = f"{config['site_url']}/papers/{slug}.html"
        expected_markdown_url = f"{config['site_url']}/papers/{slug}.md"
        require(canonical == expected_url, f"Wrong canonical URL for {slug}.html.")
        og_url = single_html_url(
            page,
            r'<meta property="og:url" content="([^"]+)"',
            f"{slug}.html Open Graph URL",
        )
        require(og_url == expected_url, f"Wrong Open Graph URL for {slug}.html.")
        schema = paper_json_ld_object(page, f"{slug}.html")
        require(schema.get("url") == expected_url, f"Wrong Schema.org URL for {slug}.html.")
        require(
            schema.get("mainEntityOfPage") == expected_url,
            f"Wrong Schema.org mainEntityOfPage for {slug}.html.",
        )
        expected_title = str(item.get("title") or "Untitled work")
        expected_journal = str(item.get("journal") or "Unknown source")
        require(schema.get("name") == expected_title, f"Schema.org name changed for {slug}.html.")
        require(
            schema.get("headline") == expected_title,
            f"Schema.org headline changed for {slug}.html.",
        )
        expected_authors = publication_authors(item)
        citation_authors = meta_contents(page, "citation_author")
        require(
            citation_authors == expected_authors,
            f"citation_author order/content mismatch in {slug}.html.",
        )
        author = schema.get("author")
        if expected_authors:
            citation_author_pages += 1
            schema_author_array_pages += 1
            require(isinstance(author, list), f"{slug}.html author must be an array.")
            require(
                len(author) == len(expected_authors),
                f"Schema.org author count mismatch in {slug}.html.",
            )
            explicit_positions = item.get("researcher_author_positions")
            for position, (expected_name, person) in enumerate(
                zip(expected_authors, author), start=1
            ):
                require(
                    isinstance(person, dict)
                    and person.get("@type") == "Person",
                    f"Schema.org author order/content mismatch in {slug}.html.",
                )
                is_researcher = (
                    position in explicit_positions if explicit_positions is not None
                    else exact_name_match(expected_name, config["researcher_name"])
                )
                if is_researcher:
                    validate_researcher_reference(
                        person, config, f"{slug}.html author {expected_name!r}"
                    )
                    require(
                        person.get("sameAs") == f"https://orcid.org/{config['orcid']}",
                        f"Researcher ORCID mismatch in {slug}.html.",
                    )
                else:
                    require(
                        person == {"@type": "Person", "name": expected_name},
                        f"Co-author inherited researcher identity in {slug}.html.",
                    )
        else:
            require(
                not citation_authors,
                f"Unexpected citation_author in {slug}.html without master authors.",
            )
            validate_researcher_reference(author, config, f"{slug}.html author")
            require(
                author.get("sameAs") == f"https://orcid.org/{config['orcid']}",
                f"Author sameAs must be the canonical ORCID URL in {slug}.html.",
            )
        require(
            single_meta_content(page, "citation_title", f"{slug}.html citation_title")
            == expected_title,
            f"citation_title changed for {slug}.html.",
        )
        require(
            single_meta_content(
                page, "citation_journal_title", f"{slug}.html citation_journal_title"
            )
            == expected_journal,
            f"citation_journal_title changed for {slug}.html.",
        )
        if item.get("journal"):
            require(
                schema.get("isPartOf", {}).get("name") == item["journal"],
                f"Schema.org journal changed for {slug}.html.",
            )
        if item.get("year"):
            expected_year = str(item["year"])
            citation_data = citation_record(item, citation_metadata, config["site_url"])
            expected_highwire_date = (
                citation_data["publication_date"].replace("-", "/")
                if citation_data and citation_data.get("publication_date")
                else expected_year
            )
            require(
                single_meta_content(
                    page,
                    "citation_publication_date",
                    f"{slug}.html citation_publication_date",
                )
                == expected_highwire_date,
                f"citation_publication_date changed for {slug}.html.",
            )
            validate_schema_publication_date(schema, item, citation_data, f"{slug}.html")
        h1_titles = element_texts(page, "h1")
        require(len(h1_titles) == 1, f"{slug}.html must have exactly one h1 title.")
        require(
            h1_titles[0] == normalized_source_text(item.get("title", "")),
            f"Visible h1 title mismatch in {slug}.html.",
        )
        require(config["orcid"] in page, f"ORCID anchor missing from {slug}.html.")
        require(
            f"Canonical page: {expected_url}" in markdown,
            f"Canonical page URL missing from {slug}.md.",
        )
        require(
            f"Markdown record: {expected_markdown_url}" in markdown,
            f"Markdown record URL missing from {slug}.md.",
        )
        identity_lines = (
            f"Site maintainer: {config['researcher_name']}",
            f"Site maintainer Chinese name: {config['researcher_name_zh']}",
            f"Site maintainer ORCID: https://orcid.org/{config['orcid']}",
            f"Canonical site maintainer: {config['person_id']}",
        ) if item.get("researcher_author_positions") == [] else (
            f"Researcher: {config['researcher_name']}",
            f"Chinese name: {config['researcher_name_zh']}",
            f"ORCID identity anchor: https://orcid.org/{config['orcid']}",
            f"Canonical researcher: {config['person_id']}",
        )
        for identity_line in identity_lines:
            require(identity_line in markdown, f"Identity line missing from {slug}.md.")
        require(
            expected_markdown_url in page,
            f"Markdown alternate missing from {slug}.html.",
        )
        require(LEGACY_SITE_URL not in page, f"Legacy origin remains in {slug}.html.")
        require(LEGACY_SITE_URL not in markdown, f"Legacy origin remains in {slug}.md.")
        doi = norm_doi(item.get("doi"))
        official = official_abstracts.get(doi)
        export_abstract = citation_metadata.get(doi, {}).get("official_abstract")
        abstract_sections = re.findall(
            r'<section id="official-abstract"[^>]*>.*?</section>', page, re.S
        )
        if official:
            require(len(abstract_sections) == 1, f"Official abstract section invalid for {slug}.")
            section = abstract_sections[0]
            require("<h2>Official Abstract</h2>" in section,
                    f"Official abstract heading missing for {slug}.")
            expected = abstract_text(official)
            require(meta_contents(page, "citation_abstract") == [expected]
                    and schema.get("abstract") == expected,
                    f"Official abstract metadata mismatch for {slug}.")
            require(f"## Official Abstract\n" in markdown,
                    f"Official abstract Markdown missing for {slug}.")
            body = official["abstract"]
            if body["type"] == "structured":
                actual = re.findall(r'<h3>(.*?)</h3><p>(.*?)</p>', section, re.S)
                wanted = [(part["label"], part["text"]) for part in body["sections"]]
                require([(html.unescape(label), html.unescape(text)) for label, text in actual] == wanted,
                        f"Official abstract visible sections changed for {slug}.")
                for part in body["sections"]:
                    require(f"### {part['label']}\n\n{part['text']}" in markdown,
                            f"Official abstract Markdown section changed for {slug}.")
            else:
                require(f"<p>{html.escape(expected)}</p>" in section and expected in markdown,
                        f"Official abstract visible text changed for {slug}.")
            require(official["source_url"] in section and official["license_url"] in section
                    and f"https://doi.org/{doi}" in section and "Text reproduced verbatim" in section,
                    f"Official abstract attribution incomplete for {slug}.")
        elif export_abstract:
            require(not abstract_sections and "abstract" not in schema
                    and "## Official Abstract" not in markdown
                    and meta_contents(page, "citation_abstract") == [export_abstract["text"]],
                    f"Verified citation-only abstract mismatch for {slug}.")
        else:
            require(not abstract_sections and not meta_contents(page, "citation_abstract")
                    and "abstract" not in schema and "## Official Abstract" not in markdown,
                    f"Unverified official abstract leaked into {slug}.")
        if doi:
            require(f"https://doi.org/{doi}" in page, f"DOI link missing from {slug}.html.")
            require(
                single_meta_content(page, "citation_doi", f"{slug}.html citation_doi") == doi,
                f"citation_doi changed for {slug}.html.",
            )
            require(
                schema.get("identifier", {}).get("value") == doi,
                f"Schema.org DOI changed for {slug}.html.",
            )
        else:
            require(
                not re.search(r'<meta name="citation_doi"\s', page),
                f"Unexpected citation_doi in {slug}.html.",
            )
        token = publication_token(item)
        content_path = deep_content_path(item)
        has_content = content_path.is_file()
        content = json.loads(content_path.read_text(encoding="utf-8")) if has_content else None
        if token in deep_tokens or (content and content.get("version") == 2):
            if not has_content:
                paper_geo_statuses[token] = "pending"
                require(
                    PENDING_NOTICE in visible_text(page),
                    f"Pending notice missing from {slug}.html.",
                )
                require(
                    PENDING_NOTICE in markdown,
                    f"Pending notice missing from {slug}.md.",
                )
                require(
                    '<span class="badge">Deep GEO · Pending</span>' in page,
                    f"Pending badge missing from {slug}.html.",
                )
                require(
                    "## Deep GEO · Pending" in markdown,
                    f"Pending heading missing from {slug}.md.",
                )
                for unreviewed in (
                    "Deep GEO context", "Key Findings", "Questions this paper can answer"
                ):
                    require(
                        unreviewed not in page and unreviewed not in markdown,
                        f"Unreviewed content appears on pending paper {slug}.",
                    )
                require(
                    "description" not in schema and "keywords" not in schema,
                    f"Pending paper {slug} claims reviewed evidence in structured data.",
                )
            elif content.get("version") == 2:
                paper_geo_statuses[token] = "v2"
                content_doi = norm_doi(content.get("doi"))
                v2_dois.append(content_doi)
                validate_v2_rendered_page(
                    content,
                    {**item, "deep_geo": token in deep_tokens},
                    page,
                    markdown,
                    schema,
                    public_by_doi,
                    config,
                    search_fields=search_overrides.get(f"papers/{slug}.html", {}),
                )
                if content_doi == AIHFLEVEL_DOI:
                    validate_aihflevel_v2_regression(content, item, page)
                elif content_doi == APVS_DOI:
                    validate_apvs_v2_regression(content, item, page)
                elif content_doi == SMC_FATE_DOI:
                    validate_smc_fate_v2_regression(content, item, page)
                elif content_doi == OLINK_DCM_DOI:
                    validate_olink_dcm_v2_regression(content, item, page)
                elif content_doi == CLOCKPROCRC_DOI:
                    validate_clockprocrc_v2_regression(content, item, page)
                elif content_doi == SARS_COV2_HF_DOI:
                    validate_sars_cov2_hf_v2_regression(content, item, page)
                elif content_doi == KIF13B_MERTK_DOI:
                    validate_kif13b_mertk_v2_regression(content, item, page)
                elif content_doi == CIRCADIAN_REVIEW_DOI:
                    validate_circadian_review_v2_regression(content, item, page)
                elif content_doi == KIF13B_VSMC_DOI:
                    validate_kif13b_vsmc_v2_regression(content, item, page)
            else:
                paper_geo_statuses[token] = "v1"
                require(
                    content.get("version") == 1,
                    f"Unsupported Deep GEO content version for {slug}.",
                )
                page_text = visible_text(page)
                for value in [
                    content.get("summary"),
                    *(content.get("keywords") or []),
                    *(content.get("questions") or []),
                ]:
                    if str(value or "").strip():
                        require(
                            normalized_source_text(value) in page_text,
                            f"Deep GEO content lost from {slug}.html: {value!r}",
                        )
                        require(
                            str(value) in markdown,
                            f"Deep GEO content lost from {slug}.md.",
                        )
        else:
            paper_geo_statuses[token] = "none"
        standalone_v2 = paper_geo_statuses[token] == "v2" and evidence_presentation.standalone_v2(norm_doi(item.get("doi")))
        require(
            ('<span class="badge">Deep GEO</span>' in page)
            == (token in deep_tokens and paper_geo_statuses[token] in {"v1", "v2"} and not standalone_v2),
            f"Deep GEO badge/state mismatch for {slug}.html.",
        )
        require(
            ('<span class="badge">Paper GEO V2</span>' in page)
            == (paper_geo_statuses[token] == "v2" and (token not in deep_tokens or standalone_v2)),
            f"Non-selected Paper GEO V2 badge/state mismatch for {slug}.html.",
        )
        require(
            ('<span class="badge">Deep GEO · Pending</span>' in page)
            == (paper_geo_statuses[token] == "pending"),
            f"Pending badge/state mismatch for {slug}.html.",
        )
    require(
        len(canonical_urls) == len(set(canonical_urls)),
        "Paper canonical URLs are not unique.",
    )
    validate_v2_inventory(v2_dois)

    require(
        {publication_token(item) for item in public_json}
        == {publication_token(item) for item in public_expected},
        "publications.json identities do not match public master records.",
    )
    for item in public_json:
        token = publication_token(item)
        require(bool(item.get("deep_geo")) == (token in deep_tokens), "Deep GEO flag mismatch.")
        require(
            item.get("paper_geo_status") == paper_geo_statuses[token],
            "publications.json Paper GEO status mismatch.",
        )
        require(bool(item.get("featured")) == (token in featured_tokens), "Featured flag mismatch.")
    expected_html_urls = {f"{config['site_url']}/papers/{slug}.html" for slug in slugs}
    statuses_by_url = {
        f"{config['site_url']}/papers/{item['slug']}.html": paper_geo_statuses[
            publication_token(item)
        ]
        for item in public_expected
    }
    expected_markdown_urls = {f"{config['site_url']}/papers/{slug}.md" for slug in slugs}
    for payload, label in ((public_json, "publications.json"), (paper_index, "paper_index.json")):
        for item in payload:
            require(
                item.get("paper_geo_status") == statuses_by_url.get(item.get("paper_url")),
                f"{label} Paper GEO status mismatch.",
            )
        require(
            {item.get("paper_url") for item in payload} == expected_html_urls,
            f"{label} paper URLs do not match the canonical origin.",
        )
        require(
            {item.get("markdown_url") for item in payload} == expected_markdown_urls,
            f"{label} Markdown URLs do not match the canonical origin.",
        )

    index_html = (ROOT / "index.html").read_text(encoding="utf-8")
    homepage_url = f"{config['site_url']}/"
    require(
        single_html_url(
            index_html,
            r'<link rel="canonical" href="([^"]+)"',
            "Homepage canonical URL",
        ) == homepage_url,
        "Wrong homepage canonical URL.",
    )
    require(
        single_html_url(
            index_html,
            r'<meta property="og:url" content="([^"]+)"',
            "Homepage Open Graph URL",
        ) == homepage_url,
        "Wrong homepage Open Graph URL.",
    )
    homepage_top_label = profile["homepage_top_label"]
    expected_homepage_top = (
        f"{homepage_top_label} · {profile['affiliations'][0]['name']}"
        if homepage_top_label
        else profile["affiliations"][0]["name"]
    )
    require(
        single_html_url(
            index_html,
            r'<main class="wrap"><section class="hero"><div>'
            r'<div class="eyebrow">([^<]*)</div>',
            "Homepage top label",
        )
        == expected_homepage_top,
        "Homepage top label does not match profile_config.json.",
    )
    require(
        f'<span class="name-zh" lang="zh-CN">{config["researcher_name_zh"]}</span>'
        in index_html,
        "Homepage must contain a visible zh-CN researcher name span.",
    )
    expected_homepage_title, expected_homepage_description = homepage_metadata(config)
    homepage_search = search_overrides.get("index.html", {})
    homepage_description = single_meta_content(
        index_html, "description", "Homepage meta description"
    )
    require(
        single_property_meta_content(index_html, "og:title", "Homepage Open Graph title")
        == expected_homepage_title,
        "Homepage Open Graph title must match the page title.",
    )
    require(
        single_property_meta_content(
            index_html, "og:description", "Homepage Open Graph description"
        )
        == expected_homepage_description,
        "Homepage Open Graph description must match the profile description.",
    )
    require(
        single_property_meta_content(index_html, "og:type", "Homepage Open Graph type")
        == "website",
        "Homepage Open Graph type must be website.",
    )
    require(
        element_texts(index_html, "title") == [homepage_search.get("title", expected_homepage_title)],
        "Homepage title does not match the approved search text or canonical bilingual identity.",
    )
    require(
        homepage_description == homepage_search.get("description", expected_homepage_description),
        "Homepage description does not match the approved search text or profile description.",
    )
    require(
        element_texts(
            index_html,
            "p",
            {"class": "identity-zh", "lang": "zh-CN"},
        )
        == [profile["biography"]["zh"]],
        "Homepage Chinese identity description is missing or changed.",
    )
    require(
        profile["biography"]["en"]
        in element_texts(index_html, "p", {"class": "lead"}),
        "Homepage English biography does not match profile_config.json.",
    )
    require(
        config["researcher_name_zh"] in visible_text(index_html),
        "Chinese researcher identity is not visible on the homepage.",
    )
    require(
        f"{config['researcher_name']} ({config['researcher_name_zh']})"
        in single_meta_content(index_html, "description", "Homepage meta description"),
        "Bilingual researcher identity missing from homepage meta description.",
    )
    homepage_schema = json_ld_object(index_html, "ProfilePage", "Homepage")
    require(homepage_schema.get("url") == homepage_url, "Wrong homepage Schema.org URL.")
    require(
        homepage_schema.get("@id") == f"{config['site_url']}/#profile",
        "Wrong homepage ProfilePage @id.",
    )
    homepage_person = homepage_schema.get("mainEntity")
    validate_researcher_reference(homepage_person, config, "Homepage ProfilePage mainEntity")
    require(
        homepage_person.get("identifier") == f"https://orcid.org/{config['orcid']}",
        "Homepage Person ORCID identifier is wrong.",
    )
    require(
        homepage_person.get("givenName") == profile["given_name"]
        and homepage_person.get("familyName") == profile["family_name"],
        "Homepage Person name components do not match profile_config.json.",
    )
    schema_organizations = [
        {"@type": "Organization", "name": item["name"]}
        for item in profile["affiliations"]
    ]
    expected_affiliation = (
        schema_organizations[0] if len(schema_organizations) == 1 else schema_organizations
    )
    require(
        homepage_person.get("affiliation") == expected_affiliation,
        "Homepage Person affiliation does not match profile_config.json.",
    )
    require(
        homepage_person.get("description") == profile["description"],
        "Homepage Person description does not match profile_config.json.",
    )
    require(
        homepage_person.get("disambiguatingDescription")
        == profile["disambiguating_description"],
        "Homepage Person disambiguatingDescription does not match profile_config.json.",
    )
    require(
        homepage_person.get("knowsAbout") == profile["research_areas"],
        "Homepage Person research areas do not match profile_config.json.",
    )
    expected_profiles = {
        profile["external_links"]["orcid"],
        profile["external_links"]["google_scholar"],
        profile["external_links"]["researchgate"],
        profile["external_links"]["github"],
    }
    require(
        set(same_as_values(homepage_person.get("sameAs"))) == expected_profiles,
        "Homepage Person sameAs profiles do not match verified site configuration.",
    )
    website_schema = json_ld_object(index_html, "WebSite", "Homepage")
    require(
        website_schema
        == {
            "@context": "https://schema.org",
            "@type": "WebSite",
            "@id": f"{config['site_url']}/#website",
            "url": homepage_url,
            "name": f"{config['researcher_name']} Academic Hub",
            "creator": {"@id": config["person_id"]},
        },
        "Homepage WebSite schema does not match the stable site identity.",
    )
    for label, url in (
        ("Google Scholar", profile["external_links"]["google_scholar"]),
        ("ResearchGate", profile["external_links"]["researchgate"]),
        ("ORCID", profile["external_links"]["orcid"]),
        ("GitHub", profile["external_links"]["github"]),
    ):
        require(
            f'href="{url}">{label}</a>' in index_html,
            f"Homepage {label} link does not match profile_config.json.",
        )

    research_sections = re.findall(
        r'<section id="research">(.*?)</section>', index_html, flags=re.DOTALL
    )
    require(
        len(research_sections) == 1,
        "Homepage must contain exactly one generated research section.",
    )
    research_html = research_sections[0]
    enabled_themes = [
        theme for theme in homepage_research["themes"] if theme["enabled"]
    ]
    require(
        element_texts(research_html, "div", {"class": "eyebrow"})
        == [homepage_research["label"]],
        "Homepage research label does not match profile_config.json.",
    )
    require(
        element_texts(research_html, "h2") == [homepage_research["heading"]],
        "Homepage research heading does not match profile_config.json.",
    )
    require(
        element_texts(research_html, "h3")
        == [theme["title"] for theme in enabled_themes],
        "Homepage research theme titles or order differ from profile_config.json.",
    )
    require(
        element_texts(research_html, "p")
        == [theme["description"] for theme in enabled_themes],
        "Homepage research theme descriptions differ from profile_config.json.",
    )
    require(
        research_html.count('<div class="card">') == len(enabled_themes),
        "Homepage research card count differs from profile_config.json.",
    )

    featured_titles = [
        normalized_source_text(master_by_token[controller_token(entry)]["title"])
        for entry in featured
    ]
    featured_start = "<!-- FEATURED_PAPERS_START -->"
    featured_end = "<!-- FEATURED_PAPERS_END -->"
    require(
        index_html.count(featured_start) == 1 and index_html.count(featured_end) == 1,
        "Homepage Featured markers are missing or duplicated.",
    )
    featured_html = index_html.split(featured_start, 1)[1].split(featured_end, 1)[0]
    rendered_featured_titles = element_texts(featured_html, "h3")
    require(
        rendered_featured_titles == featured_titles,
        "Homepage Featured titles or order differ from controller.",
    )
    require(
        len(re.findall(r'<article class="card paper"(?: data-geo-status="(?:none|pending|v1|v2)")?>', index_html)) == len(featured),
        "Homepage Featured card count differs from controller.",
    )

    publications_html = (ROOT / "publications.html").read_text(encoding="utf-8")
    publications_url = f"{config['site_url']}/publications.html"
    require(
        single_html_url(
            publications_html,
            r'<link rel="canonical" href="([^"]+)"',
            "Publications canonical URL",
        ) == publications_url,
        "Wrong publications canonical URL.",
    )
    require(
        single_html_url(
            publications_html,
            r'<meta property="og:url" content="([^"]+)"',
            "Publications Open Graph URL",
        ) == publications_url,
        "Wrong publications Open Graph URL.",
    )
    expected_publications_title, expected_publications_description = publications_page_metadata(config)
    publications_search = search_overrides.get("publications.html", {})
    publications_description = single_meta_content(
        publications_html, "description", "Publications meta description"
    )
    require(
        single_property_meta_content(
            publications_html, "og:title", "Publications Open Graph title"
        )
        == expected_publications_title,
        "Publications Open Graph title must match the page title.",
    )
    require(
        single_property_meta_content(
            publications_html,
            "og:description",
            "Publications Open Graph description",
        )
        == expected_publications_description,
        "Publications Open Graph description must match the publication index description.",
    )
    require(
        publications_description == publications_search.get("description", expected_publications_description),
        "Publications description does not match the approved search or publication index description.",
    )
    require(
        element_texts(publications_html, "title") == [publications_search.get("title", expected_publications_title)],
        "Publications title does not match the approved search or publication index title.",
    )
    require(
        single_property_meta_content(
            publications_html, "og:type", "Publications Open Graph type"
        )
        == "website",
        "Publications Open Graph type must be website.",
    )
    publications_schema = json_ld_object(publications_html, "ProfilePage", "Publications page")
    require(
        publications_schema.get("url") == publications_url,
        "Wrong publications Schema.org URL.",
    )
    for item in public_expected:
        fields = citation_metadata.get(norm_doi(item.get("doi")), {})
        if not fields.get("online_publication_date"):
            continue
        parts = publications_schema.get("hasPart")
        require(isinstance(parts, list), "Publications Schema.org hasPart must be a list.")
        matches = [part for part in parts if isinstance(part, dict)
                   and part.get("url") == f"{config['site_url']}/papers/{item['slug']}.html"]
        require(len(matches) == 1, f"Publication schema missing or duplicated: {item['slug']}")
        validate_schema_publication_date(matches[0], item, fields,
                                         f"publications hasPart/{item['slug']}")
    publications_person = publications_schema.get("mainEntity")
    validate_researcher_reference(
        publications_person,
        config,
        "Publications ProfilePage mainEntity",
    )
    require(
        publications_person.get("sameAs") == f"https://orcid.org/{config['orcid']}",
        "Publications Person sameAs must be the canonical ORCID URL.",
    )
    require(
        f"{config['researcher_name']} ({config['researcher_name_zh']})"
        in visible_text(publications_html),
        "Bilingual researcher identity is not visible on publications.html.",
    )
    expected_card_statuses = {
        f"papers/{item['slug']}.html": publication_card_status(item) for item in public_json
    }
    cards = re.findall(r'<article\b[^>]*data-paper-record="true"[^>]*>(.*?)</article>',
                       publications_html, re.S)
    for card in cards:
        card_url = single_html_url(card, r'<div class="pub-title"><a href="([^"]+)">',
                                   "Publication card paper URL")
        require(card_url in expected_card_statuses, f"Unexpected or duplicate publication card: {card_url}.")
        expected_badge = expected_card_statuses.pop(card_url)
        require(
            element_texts(card, "span", {"class": "pub-status"}) == [expected_badge],
            f"Publication card status mismatch: {card_url}.",
        )
    require(not expected_card_statuses, "publications.html is missing publication cards.")
    publication_title_regions = element_texts(
        publications_html, "div", {"class": "pub-title"}
    )
    for item in withdrawn:
        withdrawn_title = normalized_source_text(item.get("title", ""))
        require(
            not any(withdrawn_title in title for title in publication_title_regions),
            "Withdrawn title appears in publications.html.",
        )

    with (ROOT / "publication_inventory.csv").open(
        encoding="utf-8-sig", newline=""
    ) as handle:
        csv_rows = list(csv.DictReader(handle))
    require(
        len(csv_rows) == len(public_expected),
        f"CSV count {len(csv_rows)} != public count {len(public_expected)}.",
    )
    required_csv = {
        "year", "title", "journal", "type", "doi", "paper_url", "deep_geo",
        "paper_geo_status", "featured",
    }
    require(required_csv.issubset(csv_rows[0].keys()), "CSV required fields are missing.")
    require(
        {row["paper_url"] for row in csv_rows} == expected_html_urls,
        "CSV paper URLs do not match the canonical origin.",
    )
    for row in csv_rows:
        require(
            row["paper_geo_status"] == statuses_by_url[row["paper_url"]],
            "CSV Paper GEO status mismatch.",
        )

    tree = ET.parse(ROOT / "sitemap.xml")
    sitemap_namespace = "{http://www.sitemaps.org/schemas/sitemap/0.9}"
    sitemap_entries = []
    for entry in tree.getroot().findall(f"{sitemap_namespace}url"):
        loc_nodes = entry.findall(f"{sitemap_namespace}loc")
        lastmod_nodes = entry.findall(f"{sitemap_namespace}lastmod")
        require(len(loc_nodes) == 1, "Each sitemap entry must have exactly one loc.")
        require(len(lastmod_nodes) == 1, "Each sitemap entry must have exactly one lastmod.")
        url = str(loc_nodes[0].text or "").strip()
        lastmod = str(lastmod_nodes[0].text or "").strip()
        require(bool(url), "Sitemap loc must not be empty.")
        require(
            bool(re.fullmatch(r"\d{4}-\d{2}-\d{2}", lastmod)),
            f"Invalid sitemap lastmod format for {url}: {lastmod!r}",
        )
        try:
            parsed_lastmod = date.fromisoformat(lastmod)
        except ValueError as exc:
            raise ValidationError(f"Invalid sitemap lastmod date for {url}: {lastmod}") from exc
        require(parsed_lastmod.isoformat() == lastmod, f"Invalid sitemap lastmod for {url}.")
        require(
            parsed_lastmod <= datetime.now(timezone.utc).date(),
            f"Future sitemap lastmod for {url}: {lastmod}",
        )
        sitemap_entries.append((url, lastmod))
    sitemap_urls = [url for url, _ in sitemap_entries]
    expected_urls = [
        f"{config['site_url']}/",
        f"{config['site_url']}/publications.html",
        *[f"{config['site_url']}/papers/{slug}.html" for slug in slugs],
        *research_guides.urls(ROOT),
        f"{config['site_url']}/research/questions.html",
        *(f"{config['site_url']}/{topic_path(topic_id)}" for topic_id in TOPIC_METADATA),
        f"{config['site_url']}/{search_metadata.SAMPLE_MAP_PATH}",
    ]
    require(len(sitemap_urls) == len(set(sitemap_urls)), "Sitemap contains duplicate URLs.")
    require(set(sitemap_urls) == set(expected_urls), "Sitemap URLs do not match public pages.")
    search_metadata.validate_published(
        ROOT, search_overrides,
        {search_metadata.route(url) for url in sitemap_urls},
    )
    research_guides.validate(ROOT, search_overrides=search_overrides)
    research_guides.build_comparisons(ROOT, validate_only=True, search_overrides=search_overrides)
    for item in withdrawn:
        slug = str(item.get("slug") or "")
        require(not slug or not any(slug in url for url in sitemap_urls), "Withdrawn in sitemap.")
    for entry in featured:
        item = public_by_token[controller_token(entry)]
        require(
            f"{config['site_url']}/papers/{item['slug']}.html" in sitemap_urls,
            "Featured URL missing from sitemap.",
        )

    robots = (ROOT / "robots.txt").read_text(encoding="utf-8")
    require(
        robots == f"User-agent: *\nAllow: /\nSitemap: {config['site_url']}/sitemap.xml\n",
        "robots.txt does not use the canonical sitemap URL.",
    )

    llms = (ROOT / "llms.txt").read_text(encoding="utf-8")
    llms_full = (ROOT / "llms-full.txt").read_text(encoding="utf-8")
    require(
        llms.startswith(
            f"# {config['researcher_name']} Academic Hub\n\n"
            "> An author-controlled academic evidence hub for verified publications and research pages.\n\n"
        ),
        "llms.txt must contain the approved description immediately after its H1.",
    )
    identity_lines = (
        f"- Researcher: {config['researcher_name']}",
        f"- Chinese name: {config['researcher_name_zh']}",
        f"- Canonical person: {config['person_id']}",
        f"- ORCID: https://orcid.org/{config['orcid']}",
    )
    for identity_line in identity_lines:
        require(identity_line in llms, f"Identity missing from llms.txt: {identity_line}")
        require(
            identity_line in llms_full,
            f"Identity missing from llms-full.txt: {identity_line}",
        )
    for expected in (
        f"{config['site_url']}/",
        f"{config['site_url']}/publications.html",
        f"{config['site_url']}/publications.json",
        f"{config['site_url']}/paper_index.json",
    ):
        require(expected in llms, f"Canonical link missing from llms.txt: {expected}")
    require(f"{config['site_url']}/paper_index.json" in llms, "paper_index missing from llms.txt.")
    require(llms.count("](https://") >= len(deep_geo), "Deep GEO list incomplete in llms.txt.")
    require(llms_full.count("\n## ") == len(public_expected), "llms-full paper count mismatch.")
    for expected in expected_html_urls | expected_markdown_urls:
        require(expected in llms_full, f"Canonical paper link missing from llms-full.txt: {expected}")
    require(LEGACY_SITE_URL not in llms, "Legacy origin remains in llms.txt.")
    require(LEGACY_SITE_URL not in llms_full, "Legacy origin remains in llms-full.txt.")
    require(LEGACY_SITE_URL not in robots, "Legacy origin remains in robots.txt.")
    require(LEGACY_SITE_URL not in (ROOT / "sitemap.xml").read_text(encoding="utf-8"),
            "Legacy origin remains in sitemap.xml.")
    require(LEGACY_SITE_URL not in index_html, "Legacy origin remains in index.html.")
    require(LEGACY_SITE_URL not in publications_html,
            "Legacy origin remains in publications.html.")
    require(LEGACY_SITE_URL not in json.dumps(public_json, ensure_ascii=False),
            "Legacy origin remains in publications.json.")
    require(LEGACY_SITE_URL not in json.dumps(paper_index_payload, ensure_ascii=False),
            "Legacy origin remains in paper_index.json.")
    for item in withdrawn:
        require(item.get("title", "") not in llms_full, "Withdrawn title in llms-full.txt.")

    citation_counts = validate_citations(public_expected, config)
    discovery_public = json.loads((ROOT / "publications.json").read_text(encoding="utf-8"))
    from scholarly_discovery import validate_generated
    scholarly_counts = validate_generated(discovery_public, config)
    discovery_contents = {
        p["doi"]: json.loads(deep_content_path(p).read_text(encoding="utf-8"))
        for p in discovery_public if p.get("paper_geo_status") == "v2"
    }
    evidence_counts = validate_evidence(ROOT, discovery_public, discovery_contents)
    from v2_coverage import validate_v2_coverage
    coverage_counts = validate_v2_coverage(discovery_public, discovery_contents, ROOT)
    from limited_evidence import validate_generated as validate_limited_evidence
    limited_counts = validate_limited_evidence(discovery_public)
    result = {
        "limited_evidence": limited_counts,
        "v2_module_coverage": coverage_counts,
        "scholarly_discovery": scholarly_counts,
        "master": len(master),
        "public": len(public_expected),
        "withdrawn": len(withdrawn),
        "featured": len(featured),
        "deep_geo": len(deep_geo),
        "html_pages": len(html_files),
        "markdown_pages": len(md_files),
        "sitemap_urls": len(sitemap_urls),
        "doi_duplicates": len(master_dois) - len(set(master_dois)),
        "citation_author_pages": citation_author_pages,
        "schema_author_array_pages": schema_author_array_pages,
        "paper_geo_v2_pages": len(v2_dois),
        "citations": citation_counts,
        "evidence_reuse": evidence_counts,
    }
    print("VALIDATION PASS")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return result


if __name__ == "__main__":
    try:
        validate_site()
    except (ValidationError, ValueError, KeyError, json.JSONDecodeError) as exc:
        print(f"VALIDATION FAILED: {exc}", file=sys.stderr)
        raise SystemExit(1)
