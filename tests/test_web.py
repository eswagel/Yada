import unittest

from yada.web import (
    WebMetadataResolver,
    TranslationAmbiguous,
    TranslationServerClient,
    _arxiv_id_from_text,
    _item_from_arxiv,
    _item_from_bibtex,
    _item_from_crossref,
    _item_from_openreview,
    _item_from_zotero_translation,
    _openreview_id_from_url,
    _extract_pmlr_bibtex,
    _split_biorxiv_authors,
    _title_similarity,
)


class WebMetadataTest(unittest.TestCase):
    def test_crossref_work_maps_to_structured_item(self):
        work = {
            "DOI": "10.1364/oe.442532",
            "type": "journal-article",
            "title": ["Analysis of complex multidimensional optical spectra by linear prediction"],
            "author": [
                {"given": "E.", "family": "Swagel"},
                {"given": "J.", "family": "Paul"},
            ],
            "published-print": {"date-parts": [[2021, 11, 8]]},
            "container-title": ["Optics Express"],
            "volume": "29",
            "issue": "23",
            "page": "37525",
            "URL": "https://doi.org/10.1364/oe.442532",
        }

        item = _item_from_crossref(work)

        self.assertIsNone(item.zotero_item_id)
        self.assertEqual(item.doi, "10.1364/oe.442532")
        self.assertEqual(item.year, "2021")
        self.assertIn("Optics Express", item.formatted_bibliography_entry)
        self.assertIn("@article", item.bibtex)

    def test_invalid_year_does_not_crash_csl_json(self):
        work = {
            "DOI": "10.0000/example",
            "type": "journal-article",
            "title": ["Example"],
            "author": [{"given": "A.", "family": "Author"}],
            "issued": {"date-parts": [["not-a-year"]]},
        }

        item = _item_from_crossref(work)

        self.assertIsNone(item.year)
        self.assertIsNone(item.csl_json["issued"])

    def test_title_similarity_rejects_unrelated_candidate(self):
        self.assertLess(_title_similarity("Attention is all you need", "A study of page 12345"), 0.72)
        self.assertGreater(_title_similarity("Attention is all you need", "Attention is all you need"), 0.99)

    def test_arxiv_url_parsing(self):
        self.assertEqual(_arxiv_id_from_text("https://arxiv.org/pdf/2107.10724.pdf"), "2107.10724")
        self.assertEqual(_arxiv_id_from_text("arXiv:2107.10724v2"), "2107.10724v2")

    def test_arxiv_xml_maps_to_item(self):
        xml = """<?xml version="1.0" encoding="UTF-8"?>
        <feed xmlns="http://www.w3.org/2005/Atom">
          <entry>
            <id>http://arxiv.org/abs/2107.10724v1</id>
            <published>2021-07-22T15:02:06Z</published>
            <title>Reproducibility of COVID-19 pre-prints</title>
            <author><name>Annie Collins</name></author>
            <author><name>Rohan Alexander</name></author>
          </entry>
        </feed>
        """

        item = _item_from_arxiv(xml, "2107.10724")

        self.assertEqual(item.year, "2021")
        self.assertEqual(item.raw["metadata_provider"], "arXiv")
        self.assertIn("archivePrefix = {arXiv}", item.bibtex)

    def test_default_cache_dir_is_outside_working_tree(self):
        resolver = WebMetadataResolver()

        self.assertNotEqual(resolver.cache_dir.name, ".yada-cache")

    def test_biorxiv_author_names_are_normalized(self):
        authors = _split_biorxiv_authors("Wheatley, A. K.; Juno, J. A.")

        self.assertEqual(authors, ["A. K. Wheatley", "J. A. Juno"])

    def test_zotero_translation_json_maps_to_item(self):
        item = _item_from_zotero_translation(
            {
                "itemType": "conferencePaper",
                "title": "A PMLR Paper",
                "creators": [{"firstName": "Ada", "lastName": "Lovelace"}],
                "date": "2024",
                "DOI": "10.0000/example",
                "url": "https://proceedings.mlr.press/example.html",
                "publicationTitle": "Proceedings of Machine Learning Research",
            }
        )

        self.assertEqual(item.raw["metadata_provider"], "Zotero translation-server")
        self.assertEqual(item.authors, ["Ada Lovelace"])
        self.assertIn("Proceedings of Machine Learning Research", item.formatted_bibliography_entry)

    def test_translation_server_multiple_results_are_ambiguous(self):
        class FakeClient(TranslationServerClient):
            def __init__(self):
                pass

            def _request_web(self, url):
                return {
                    "items": {
                        "a": {"title": "First"},
                        "b": {"title": "Second"},
                    }
                }

        with self.assertRaises(TranslationAmbiguous) as ctx:
            FakeClient().translate_url("https://example.test")

        self.assertEqual(len(ctx.exception.candidates), 2)

    def test_pmlr_embedded_bibtex_maps_to_item(self):
        html = """<code class="citecode" id="bibtex">@InProceedings{pmlr-v162-mirzadeh22a,
          title = {Wide Neural Networks Forget Less Catastrophically},
          author = {Mirzadeh, Seyed Iman and Chaudhry, Arslan},
          booktitle = {Proceedings of the 39th International Conference on Machine Learning},
          pages = {15699--15717},
          year = {2022},
          volume = {162},
          url = {https://proceedings.mlr.press/v162/mirzadeh22a.html}
        }</code>"""

        bibtex = _extract_pmlr_bibtex(html)
        item = _item_from_bibtex(bibtex, "https://proceedings.mlr.press/v162/mirzadeh22a.html", provider="PMLR")

        self.assertEqual(item.citation_key, "pmlr-v162-mirzadeh22a")
        self.assertEqual(item.authors, ["Seyed Iman Mirzadeh", "Arslan Chaudhry"])
        self.assertIn("Wide Neural Networks", item.title)

    def test_openreview_url_and_note_map_to_item(self):
        url = "https://openreview.net/forum?id=abc123"
        note = {
            "id": "abc123",
            "content": {
                "title": {"value": "Scaling Laws for Transfer"},
                "authors": {"value": ["Vinay Ramasesh", "Aitor Lewkowycz"]},
                "venue": {"value": "ICLR 2022"},
                "year": {"value": "2022"},
            },
        }

        item = _item_from_openreview(note, url)

        self.assertEqual(_openreview_id_from_url(url), "abc123")
        self.assertEqual(item.raw["metadata_provider"], "OpenReview")
        self.assertEqual(item.formatted_citation, "(Ramasesh & Lewkowycz, 2022)")


if __name__ == "__main__":
    unittest.main()
