"""Identity-bound action links for independently reviewed public author copies."""
import json
import unittest
from pathlib import Path
from html.parser import HTMLParser
from build_publications import reviewed_author_copy, AUTHOR_COPY_LABEL
from sync_common import ROOT

ODI = '10.1111/odi.70054'
JCO = '10.1200/po.24.00089'

class Anchors(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links = []
        self.current = None
    def handle_starttag(self, tag, attrs):
        if tag == 'a':
            self.current = [dict(attrs).get('href'), '']
    def handle_data(self, value):
        if self.current is not None:
            self.current[1] += value
    def handle_endtag(self, tag):
        if tag == 'a' and self.current is not None:
            self.links.append(tuple(self.current))
            self.current = None

class AuthorCopyHandoffTests(unittest.TestCase):
    def content(self, slug):
        return json.loads((ROOT/'data/deep_geo'/f'{slug}.json').read_text(encoding='utf-8'))

    def test_verified_source_identities_remain_distinct(self):
        for doi, slug, publication in [
            (ODI, 'doi-10-1111-odi-70054', '394518646'),
            (JCO, 'doi-10-1200-po-24-00089', '385105654'),
        ]:
            gold = self.content(slug)
            expected = gold['provenance']['researchgate_author_shared_copy_url']
            self.assertTrue(expected.startswith(f'https://www.researchgate.net/publication/{publication}'))
            self.assertEqual(reviewed_author_copy(gold), expected)
            for bad in [
                expected+'?requestFulltext=1',
                expected.replace('www.researchgate.net', 'www.researchgate.net.example.invalid'),
                expected.replace(publication, '1'),
                'https://www.researchgate.net/publication/'+('385105654' if doi == ODI else '394518646'),
            ]:
                candidate = {'doi': doi, 'provenance': {'researchgate_author_shared_copy_url': bad}}
                self.assertEqual(reviewed_author_copy(candidate), '')
        self.assertEqual(reviewed_author_copy(None), '')
        self.assertEqual(reviewed_author_copy({'doi':'10.1111/unknown',
                          'provenance':{'researchgate_author_shared_copy_url':
                                        'https://www.researchgate.net/publication/394518646'}}), '')

    def test_odi_first_actions_and_markdown_link_to_existing_exact_copy(self):
        page = (ROOT/'papers/doi-10-1111-odi-70054.html').read_text(encoding='utf-8')
        action = page.split('<div class="links">',1)[1].split('</div>',1)[0]
        parser = Anchors(); parser.feed(action)
        self.assertEqual(parser.links[0], ('https://doi.org/'+ODI, 'DOI / publisher'))
        self.assertEqual(parser.links[1], ('https://www.researchgate.net/publication/394518646', AUTHOR_COPY_LABEL))
        self.assertEqual(sum(label == AUTHOR_COPY_LABEL for _, label in parser.links), 1)
        self.assertNotIn('Open access', action)
        md = (ROOT/'papers/doi-10-1111-odi-70054.md').read_text(encoding='utf-8')
        entry = '['+AUTHOR_COPY_LABEL+'](https://www.researchgate.net/publication/394518646)'
        self.assertEqual(md.count(entry), 1)
        self.assertLess(md.index(entry), md.index('## Full Authors'))
        self.assertIn('Type: Letter', md)

if __name__ == '__main__':
    unittest.main()
