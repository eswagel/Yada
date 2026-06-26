import json
import unittest
from unittest.mock import patch

import yada.web as web
from yada.models import SourceInput
from yada.web import (
    WebMetadataResolver,
    WebMetadataError,
    TranslationAmbiguous,
    TranslationServerClient,
    _arxiv_id_from_text,
    _item_from_arxiv,
    _item_from_bibtex,
    _item_from_crossref,
    _item_from_openreview,
    _item_from_supplied_source,
    _item_from_webpage,
    _item_from_zotero_translation,
    _non_record_platform_page_reason,
    _openreview_id_from_url,
    _extract_pmlr_bibtex,
    _split_biorxiv_authors,
    _title_similarity,
)


class FakeHeaders:
    def __init__(self, content_type):
        self.content_type = content_type

    def get_content_type(self):
        return self.content_type

    def get_content_charset(self):
        return None


class FakeResponse:
    def __init__(self, content_type, body=b""):
        self.headers = FakeHeaders(content_type)
        self.body = body

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return None

    def read(self):
        return self.body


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

    def test_crossref_book_chapter_maps_to_incollection_fields(self):
        work = {
            "DOI": "10.0000/chapter",
            "type": "book-chapter",
            "title": ["Notes on the Analytical Engine"],
            "author": [{"given": "Ada", "family": "Lovelace"}],
            "published-print": {"date-parts": [[1843]]},
            "container-title": ["Scientific Memoirs"],
            "page": "666-731",
            "URL": "https://doi.org/10.0000/chapter",
        }

        item = _item_from_crossref(work)

        self.assertIn("@incollection{", item.bibtex)
        self.assertIn("booktitle = {Scientific Memoirs}", item.bibtex)
        self.assertIn("pages = {666-731}", item.bibtex)

    def test_title_similarity_rejects_unrelated_candidate(self):
        self.assertLess(_title_similarity("Attention is all you need", "A study of page 12345"), 0.72)
        self.assertGreater(_title_similarity("Attention is all you need", "Attention is all you need"), 0.99)

    def test_arxiv_url_parsing(self):
        self.assertEqual(_arxiv_id_from_text("https://arxiv.org/pdf/2107.10724.pdf"), "2107.10724")
        self.assertEqual(_arxiv_id_from_text("arXiv:2107.10724v2"), "2107.10724v2")

    def test_doi_from_url_accepts_whole_match_doi_pattern(self):
        resolver = WebMetadataResolver(use_cache=False)

        with patch("yada.web._request_text", return_value="<html><body>https://doi.org/10.1145/3287560.3287596</body></html>"):
            self.assertEqual(
                resolver._doi_from_url("https://example.test/paper"),
                "10.1145/3287560.3287596",
            )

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
        self.assertIn("@article{", item.bibtex)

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
                "pages": "10-20",
            }
        )

        self.assertEqual(item.raw["metadata_provider"], "Zotero translation-server")
        self.assertEqual(item.authors, ["Ada Lovelace"])
        self.assertIn("Proceedings of Machine Learning Research", item.formatted_bibliography_entry)
        self.assertIn("@inproceedings{", item.bibtex)
        self.assertIn("booktitle = {Proceedings of Machine Learning Research}", item.bibtex)
        self.assertIn("pages = {10-20}", item.bibtex)

    def test_zotero_translation_software_uses_misc_bibtex_entry(self):
        item = _item_from_zotero_translation(
            {
                "itemType": "computerProgram",
                "title": "Avalanche: an End-to-End Library for Continual Learning",
                "url": "https://avalanche.continualai.org/",
            }
        )

        self.assertIn("@misc{", item.bibtex)
        self.assertNotIn("@article{", item.bibtex)
        self.assertIn("url = {https://avalanche.continualai.org/}", item.bibtex)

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

    def test_url_without_zotero_reports_reliability_warning(self):
        resolver = WebMetadataResolver(use_cache=False)
        resolver._request_text_cached = lambda url: "<html><title>Example Page</title></html>"

        result = resolver.resolve(SourceInput(url="https://example.test/page"))

        self.assertEqual(result["status"], "resolved")
        self.assertIn("warnings", result)
        self.assertIn("Zotero translation-server is not configured", result["warnings"][0])
        self.assertEqual(result["warning_details"][0]["code"], "zotero_translation_server_not_configured")
        self.assertIn("suggested_actions", result["warning_details"][0])

    def test_translation_failure_is_fallback_warning_when_crossref_resolves(self):
        class FailingTranslationClient:
            def translate_url(self, url):
                raise WebMetadataError("Translation server returned no translated items.")

        resolver = WebMetadataResolver(use_cache=False, translation_server_url="http://127.0.0.1:1969")
        resolver.translation_server = FailingTranslationClient()
        resolver._request_text_cached = lambda url: "<html><title>Example Page</title></html>"
        resolver._request_json_cached = lambda url: {
            "message": {
                "items": [
                    {
                        "DOI": "10.0000/example",
                        "title": ["Reliable Crossref Result"],
                        "author": [{"given": "Ada", "family": "Lovelace"}],
                        "issued": {"date-parts": [[2024]]},
                    }
                ]
            }
        }

        result = resolver.resolve(
            SourceInput(url="https://example.test/page", title="Reliable Crossref Result")
        )

        self.assertEqual(result["status"], "resolved")
        self.assertEqual(result["metadata_provider"], "Crossref")
        self.assertNotIn("warnings", result)
        self.assertEqual(result["fallback_warnings"], ["Translation server returned no translated items."])
        self.assertEqual(result["fallback_warning_details"][0]["code"], "translation_server_failed")
        self.assertEqual(result["resolution_quality"], "resolved_public")

    def test_translation_failure_remains_warning_for_webpage_metadata(self):
        class FailingTranslationClient:
            def translate_url(self, url):
                raise WebMetadataError("Translation server returned no translated items.")

        resolver = WebMetadataResolver(use_cache=False, translation_server_url="http://127.0.0.1:1969")
        resolver.translation_server = FailingTranslationClient()
        resolver._request_text_cached = lambda url: "<html><title>Example Page</title></html>"

        result = resolver.resolve(SourceInput(url="https://example.test/page"))

        self.assertEqual(result["status"], "resolved")
        self.assertEqual(result["metadata_provider"], "Web page metadata")
        self.assertIn("warnings", result)
        self.assertNotIn("fallback_warnings", result)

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

    def test_platform_recognizers_distinguish_openreview_records(self):
        self.assertEqual(_openreview_id_from_url("https://openreview.net/forum?id=abc123"), "abc123")
        self.assertIsNone(_non_record_platform_page_reason("https://openreview.net/forum?id=abc123"))
        self.assertIsNone(_non_record_platform_page_reason("https://openreview.net/pdf?id=abc123"))

        reason = _non_record_platform_page_reason("https://openreview.net/forum")

        self.assertIsNotNone(reason)
        self.assertIn("OpenReview URL", reason)

    def test_platform_recognizers_distinguish_github_root_from_repository(self):
        reason = _non_record_platform_page_reason("https://github.com/")

        self.assertIsNotNone(reason)
        self.assertIn("GitHub platform URL", reason)
        self.assertIsNone(_non_record_platform_page_reason("https://github.com/openai/openai-python"))
        self.assertIsNone(_non_record_platform_page_reason("https://github.com/openai/openai-python/releases/tag/v1.0.0"))

    def test_platform_recognizers_cover_common_scholarly_platforms(self):
        self.assertIn(
            "Semantic Scholar URL",
            _non_record_platform_page_reason("https://www.semanticscholar.org/search?q=attention") or "",
        )
        self.assertIsNone(
            _non_record_platform_page_reason(
                "https://www.semanticscholar.org/paper/Attention-Is-All-You-Need/Vaswani-Shazeer/204e3073870fae3d05bcbc2f6a8e263d9b72e776"
            )
        )
        self.assertIn("Zenodo URL", _non_record_platform_page_reason("https://zenodo.org/") or "")
        self.assertIsNone(_non_record_platform_page_reason("https://zenodo.org/records/12345"))

    def test_malformed_crossref_json_returns_unresolved(self):
        resolver = WebMetadataResolver(use_cache=False)
        resolver._request_text_cached = lambda url: "{not-json"

        result = resolver.resolve(SourceInput(doi="10.0000/bad-json"))

        self.assertEqual(result["status"], "unresolved")
        self.assertIn("malformed JSON", result["message"])

    def test_malformed_provider_payload_returns_unresolved(self):
        resolver = WebMetadataResolver(use_cache=False)
        resolver._request_json_cached = lambda url: {"message": {"items": [{"author": [None]}]}}

        result = resolver.resolve(SourceInput(title="Broken provider payload"))

        self.assertEqual(result["status"], "unresolved")

    def test_public_metadata_fills_missing_fields_from_supplied_input_with_provenance(self):
        resolver = WebMetadataResolver(use_cache=False)
        resolver._request_json_cached = lambda url: {
            "message": {
                "DOI": "10.0000/example",
                "type": "journal-article",
                "title": ["Sparse Public Record"],
                "URL": "https://doi.org/10.0000/example",
            }
        }

        result = resolver.resolve(
            SourceInput(
                doi="10.0000/example",
                title="Sparse Public Record",
                authors=("Ada Lovelace", "Grace Hopper"),
                year="2024",
                container="Journal of Careful Metadata",
            )
        )

        self.assertEqual(result["status"], "resolved")
        self.assertEqual(result["metadata_provider"], "Crossref")
        self.assertEqual(result["authors"], ["Ada Lovelace", "Grace Hopper"])
        self.assertEqual(result["year"], "2024")
        self.assertIn("Journal of Careful Metadata", result["bibtex"])
        self.assertEqual(result["supplied_fields_used"], ["authors", "year", "container"])
        self.assertIn("title", result["supplied_fields_unused"])
        self.assertIn("doi", result["supplied_fields_unused"])
        self.assertEqual(result["metadata_merge"]["fields"]["authors"], "supplied_fill")
        self.assertEqual(result["metadata_merge"]["fields"]["doi"], "unused_supplied")
        field_records = {record["field"]: record for record in result["metadata_merge"]["field_records"]}
        self.assertEqual(field_records["title"]["decision"], "kept_public")
        self.assertEqual(field_records["title"]["public_value"], "Sparse Public Record")
        self.assertEqual(field_records["title"]["supplied_value"], "Sparse Public Record")
        self.assertEqual(field_records["authors"]["decision"], "used_supplied_fill")
        self.assertEqual(field_records["authors"]["supplied_value"], ["Ada Lovelace", "Grace Hopper"])
        self.assertNotIn("public_value", field_records["authors"])
        self.assertEqual(field_records["container"]["decision"], "used_supplied_fill")
        self.assertEqual(field_records["url"]["decision"], "public_only")
        self.assertNotIn("mismatches", result["metadata_merge"])
        self.assertEqual(result["warning_details"][0]["code"], "supplied_metadata_field_fill")

    def test_complete_public_metadata_conflict_warns(self):
        resolver = WebMetadataResolver(use_cache=False)
        resolver._request_json_cached = lambda url: {
            "message": {
                "DOI": "10.0000/example",
                "type": "journal-article",
                "title": ["Public Title"],
                "author": [{"given": "Public", "family": "Author"}],
                "issued": {"date-parts": [[2023]]},
                "container-title": ["Public Journal"],
                "URL": "https://doi.org/10.0000/example",
            }
        }

        result = resolver.resolve(
            SourceInput(
                doi="10.0000/example",
                title="Supplied Title",
                authors=("Supplied Author",),
                year="2024",
                container="Supplied Journal",
                url="https://example.test/supplied",
            )
        )

        self.assertEqual(result["status"], "resolved")
        self.assertEqual(result["title"], "Public Title")
        self.assertEqual(result["authors"], ["Public Author"])
        self.assertEqual(result["year"], "2023")
        self.assertEqual(result["supplied_fields_used"], [])
        self.assertEqual(
            set(result["supplied_fields_unused"]),
            {"authors", "year", "title", "container", "url", "doi"},
        )
        self.assertEqual(result["metadata_merge"]["fields"]["authors"], "unused_supplied")
        field_records = {record["field"]: record for record in result["metadata_merge"]["field_records"]}
        self.assertEqual(field_records["title"]["decision"], "kept_public")
        self.assertEqual(field_records["title"]["public_value"], "Public Title")
        self.assertEqual(field_records["title"]["supplied_value"], "Supplied Title")
        self.assertEqual(field_records["authors"]["public_value"], ["Public Author"])
        self.assertEqual(field_records["authors"]["supplied_value"], ["Supplied Author"])
        self.assertEqual(field_records["doi"]["decision"], "kept_public")
        self.assertNotIn("mismatch", field_records["doi"])
        self.assertEqual(
            result["mismatched_supplied_fields"],
            ["title", "authors", "year", "container"],
        )
        self.assertEqual(
            [record["field"] for record in result["metadata_merge"]["mismatches"]],
            ["title", "authors", "year", "container"],
        )
        self.assertEqual(result["warning_details"][0]["code"], "metadata_conflict")
        self.assertEqual(result["warning_details"][0]["severity"], "high")
        self.assertEqual(result["warning_details"][0]["priority"], 100)
        self.assertIn("title, authors, year, container", result["warning_details"][0]["message"])
        self.assertEqual(result["resolution_quality"], "resolved_partial")

    def test_doi_metadata_conflict_warns_for_wrong_identifier(self):
        resolver = WebMetadataResolver(use_cache=False)
        resolver._request_json_cached = lambda url: {
            "message": {
                "DOI": "10.0000/wrong",
                "type": "journal-article",
                "title": ["Completely Different Public Record"],
                "author": [{"given": "Public", "family": "Author"}],
                "issued": {"date-parts": [[2024]]},
                "container-title": ["Public Journal"],
            }
        }

        result = resolver.resolve(
            SourceInput(
                doi="10.0000/wrong",
                title="Attention Is All You Need",
                authors=("Ashish Vaswani",),
                year="2017",
                container="NeurIPS",
            )
        )

        self.assertEqual(result["status"], "resolved")
        self.assertEqual(result["metadata_provider"], "Crossref")
        self.assertEqual(result["warning_details"][0]["code"], "metadata_conflict")
        self.assertEqual(result["mismatched_supplied_fields"], ["title", "authors", "year", "container"])

    def test_title_punctuation_and_subtitle_variation_does_not_conflict(self):
        resolver = WebMetadataResolver(use_cache=False)
        resolver._request_json_cached = lambda url: {
            "message": {
                "DOI": "10.0000/title-variant",
                "type": "journal-article",
                "title": ["Attention Is All You Need: Transformer Models in Practice"],
                "author": [{"given": "Ashish", "family": "Vaswani"}],
                "issued": {"date-parts": [[2017]]},
                "container-title": ["Proceedings of Neural Information Processing Systems"],
            }
        }

        result = resolver.resolve(
            SourceInput(
                doi="10.0000/title-variant",
                title="attention is all you need",
                authors=("Ashish Vaswani",),
                year="2017",
                container="Proceedings of Neural Information Processing Systems",
            )
        )

        self.assertEqual(result["status"], "resolved")
        self.assertNotIn("mismatched_supplied_fields", result)
        self.assertNotIn("warning_details", result)
        title_record = {
            record["field"]: record for record in result["metadata_merge"]["field_records"]
        }["title"]
        self.assertTrue(title_record["match"])
        self.assertGreaterEqual(title_record["match_confidence"], 0.72)
        self.assertEqual(title_record["match_details"]["comparison"], "title_similarity")

    def test_author_initial_and_full_name_variation_does_not_conflict(self):
        resolver = WebMetadataResolver(use_cache=False)
        resolver._request_json_cached = lambda url: {
            "message": {
                "DOI": "10.0000/authors",
                "type": "journal-article",
                "title": ["Known Paper"],
                "author": [
                    {"given": "A.", "family": "Vaswani"},
                    {"given": "Niki", "family": "Parmar"},
                ],
                "issued": {"date-parts": [[2017]]},
                "container-title": ["Known Journal"],
            }
        }

        result = resolver.resolve(
            SourceInput(
                doi="10.0000/authors",
                title="Known Paper",
                authors=("N. Parmar", "Ashish Vaswani"),
                year="2017",
                container="Known Journal",
            )
        )

        self.assertEqual(result["status"], "resolved")
        self.assertNotIn("mismatched_supplied_fields", result)
        self.assertNotIn("warning_details", result)
        authors_record = {
            record["field"]: record for record in result["metadata_merge"]["field_records"]
        }["authors"]
        self.assertTrue(authors_record["match"])
        self.assertGreaterEqual(authors_record["match_confidence"], 0.85)
        self.assertFalse(authors_record["match_details"]["order_sensitive"])

    def test_year_mismatch_still_conflicts(self):
        resolver = WebMetadataResolver(use_cache=False)
        resolver._request_json_cached = lambda url: {
            "message": {
                "DOI": "10.0000/year",
                "type": "journal-article",
                "title": ["Known Paper"],
                "author": [{"given": "Ada", "family": "Lovelace"}],
                "issued": {"date-parts": [[1843]]},
                "container-title": ["Scientific Memoirs"],
            }
        }

        result = resolver.resolve(
            SourceInput(
                doi="10.0000/year",
                title="Known Paper",
                authors=("Ada Lovelace",),
                year="1844",
                container="Scientific Memoirs",
            )
        )

        self.assertEqual(result["status"], "resolved")
        self.assertEqual(result["mismatched_supplied_fields"], ["year"])
        self.assertEqual(result["warning_details"][0]["code"], "metadata_conflict")
        year_record = {
            record["field"]: record for record in result["metadata_merge"]["field_records"]
        }["year"]
        self.assertTrue(year_record["mismatch"])
        self.assertFalse(year_record["match"])
        self.assertEqual(year_record["match_confidence"], 0.0)

    def test_pdf_response_is_structured_unresolved(self):
        with patch.object(
            web.urllib.request,
            "urlopen",
            return_value=FakeResponse("application/pdf", b"%PDF-1.7"),
        ):
            result = WebMetadataResolver(use_cache=False).resolve(
                SourceInput(url="https://memory.psych.upenn.edu/files/pubs/KahaAdle02.pdf")
            )

        self.assertEqual(result["status"], "unresolved")
        self.assertEqual(
            result["input"],
            {"url": "https://memory.psych.upenn.edu/files/pubs/KahaAdle02.pdf"},
        )
        self.assertEqual(result["warning_details"][0]["code"], "file_download_url_not_canonical")
        self.assertIn("DOI", " ".join(result["warning_details"][0]["suggested_actions"]))

    def test_openreview_year_falls_back_to_venue_text(self):
        item = _item_from_openreview(
            {
                "id": "abc123",
                "content": {
                    "title": {"value": "Effect of Scale on Catastrophic Forgetting"},
                    "authors": {"value": ["Vinay Ramasesh"]},
                    "venue": {"value": "ICLR 2022 Poster"},
                },
            },
            "https://openreview.net/forum?id=abc123",
        )

        self.assertEqual(item.year, "2022")

    def test_webpage_metadata_maps_to_url_citation(self):
        html = """<html><head>
          <meta property="og:title" content="Toy Models of Superposition">
          <meta property="og:site_name" content="Transformer Circuits Thread">
          <meta name="author" content="Nelson Elhage and Chris Olah">
          <meta property="article:published_time" content="2022-09-14">
        </head></html>"""

        item = _item_from_webpage(html, "https://transformer-circuits.pub/2022/toy_model/index.html")

        self.assertEqual(item.raw["metadata_provider"], "Web page metadata")
        self.assertEqual(item.year, "2022")
        self.assertIn("https://transformer-circuits.pub/2022/toy_model/index.html", item.formatted_bibliography_entry)
        self.assertIn("@misc{", item.bibtex)
        self.assertNotIn("@article{", item.bibtex)

    def test_partial_webpage_metadata_uses_misc_bibtex_entry(self):
        item = _item_from_webpage(
            "<html><head><title>Avalanche Documentation</title></head></html>",
            "https://avalanche.continualai.org/",
        )

        self.assertIsNotNone(item)
        self.assertIn("@misc{", item.bibtex)
        self.assertNotIn("@article{", item.bibtex)
        self.assertIn("url = {https://avalanche.continualai.org/}", item.bibtex)

    def test_supplied_title_url_metadata_uses_misc_bibtex_entry(self):
        item = _item_from_supplied_source(
            SourceInput(title="Synthetic Library Documentation", url="https://example.test/docs")
        )

        self.assertIsNotNone(item)
        self.assertIn("@misc{", item.bibtex)
        self.assertNotIn("@article{", item.bibtex)
        self.assertIn("url = {https://example.test/docs}", item.bibtex)

    def test_source_type_hint_controls_supplied_csl_type(self):
        resolver = WebMetadataResolver(use_cache=False)
        resolver._request_text_cached = lambda url: (_ for _ in ()).throw(WebMetadataError("not fetchable"))
        resolver._request_json_cached = lambda url: (_ for _ in ()).throw(WebMetadataError("provider unavailable"))

        result = resolver.resolve(
            SourceInput(
                title="Synthetic Library Documentation",
                url="https://example.test/docs",
                source_type="documentation",
            )
        )

        self.assertEqual(result["status"], "resolved")
        self.assertEqual(result["input"]["source_type"], "documentation")
        self.assertEqual(result["csl_json"]["type"], "document")
        self.assertIn("@misc{", result["bibtex"])

    def test_common_source_type_hints_map_to_csl_and_bibtex_types(self):
        cases = [
            ("dataset", "dataset", "@misc{"),
            ("conference paper", "paper-conference", "@inproceedings{"),
            ("preprint", "posted-content", "@misc{"),
            ("technical report", "report", "@techreport{"),
            ("book", "book", "@book{"),
            ("book chapter", "chapter", "@incollection{"),
            ("journal article", "article-journal", "@article{"),
            ("white paper", "report", "@techreport{"),
            ("manual", "document", "@misc{"),
            ("standard", "standard", "@techreport{"),
            ("patent", "patent", "@misc{"),
            ("presentation", "speech", "@misc{"),
            ("podcast", "broadcast", "@misc{"),
            ("newspaper article", "article-newspaper", "@article{"),
            ("encyclopedia entry", "entry-encyclopedia", "@incollection{"),
            ("working paper", "report", "@techreport{"),
        ]

        for source_type, csl_type, bibtex_prefix in cases:
            with self.subTest(source_type=source_type):
                item = _item_from_supplied_source(
                    SourceInput(
                        title="Common Source",
                        authors=("Ada Lovelace",),
                        year="1843",
                        container="Example Container",
                        source_type=source_type,
                    )
                )
                self.assertIsNotNone(item)
                self.assertTrue(web._apply_source_type_hint(item, web._normalize_source_type(source_type)))
                self.assertEqual(item.csl_json["type"], csl_type)
                self.assertIn(bibtex_prefix, item.bibtex)

    def test_thesis_alias_maps_to_phdthesis_bibtex(self):
        item = _item_from_supplied_source(
            SourceInput(
                title="Analytical Engine Notes",
                authors=("Ada Lovelace",),
                year="1843",
                container="Example University",
            )
        )

        self.assertTrue(web._apply_source_type_hint(item, web._normalize_source_type("dissertation")))
        self.assertEqual(item.csl_json["type"], "thesis")
        self.assertIn("@phdthesis{", item.bibtex)

    def test_master_thesis_hint_maps_to_mastersthesis_bibtex(self):
        item = _item_from_supplied_source(
            SourceInput(
                title="Analytical Engine Notes",
                authors=("Ada Lovelace",),
                year="1843",
                container="Example University",
            )
        )

        self.assertTrue(web._apply_source_type_hint(item, web._normalize_source_type("masters thesis")))
        self.assertEqual(item.csl_json["type"], "thesis")
        self.assertIn("@mastersthesis{", item.bibtex)
        self.assertIn("school = {Example University}", item.bibtex)

    def test_report_standard_and_documentation_hints_map_expected_bibtex_fields(self):
        report = _item_from_supplied_source(
            SourceInput(
                title="Interoperability Profile",
                authors=("Ada Lovelace",),
                year="1843",
                container="Example Standards Body",
            )
        )
        docs = _item_from_supplied_source(
            SourceInput(
                title="Example SDK Guide",
                authors=("Ada Lovelace",),
                year="1843",
                container="Example Project",
                url="https://example.test/docs",
            )
        )

        self.assertTrue(web._apply_source_type_hint(report, web._normalize_source_type("standard")))
        self.assertIn("@techreport{", report.bibtex)
        self.assertIn("institution = {Example Standards Body}", report.bibtex)
        self.assertIn("type = {Standard}", report.bibtex)

        self.assertTrue(web._apply_source_type_hint(docs, web._normalize_source_type("documentation")))
        self.assertIn("@misc{", docs.bibtex)
        self.assertIn("howpublished = {Example Project}", docs.bibtex)

    def test_source_type_hint_can_make_webpage_conference_paper(self):
        resolver = WebMetadataResolver(use_cache=False)
        resolver._request_text_cached = lambda url: "<html><title>Workshop Paper</title></html>"

        result = resolver.resolve(SourceInput(url="https://example.test/paper", source_type="conference"))

        self.assertEqual(result["status"], "resolved")
        self.assertEqual(result["csl_json"]["type"], "paper-conference")
        self.assertIn("@inproceedings{", result["bibtex"])

    def test_source_type_hint_does_not_override_doi_metadata(self):
        resolver = WebMetadataResolver(use_cache=False)
        resolver._request_json_cached = lambda url: {
            "message": {
                "DOI": "10.0000/example",
                "type": "journal-article",
                "title": ["Public Article"],
                "author": [{"given": "Ada", "family": "Lovelace"}],
                "issued": {"date-parts": [[2024]]},
            }
        }

        result = resolver.resolve(SourceInput(doi="10.0000/example", source_type="website"))

        self.assertEqual(result["status"], "resolved")
        self.assertEqual(result["csl_json"]["type"], "article-journal")
        self.assertIn("@article{", result["bibtex"])
        self.assertNotIn("unsupported_source_type", json.dumps(result.get("warning_details", [])))

    def test_unknown_source_type_hint_warns_without_crashing(self):
        resolver = WebMetadataResolver(use_cache=False)
        resolver._request_text_cached = lambda url: "<html><title>Example Page</title></html>"

        result = resolver.resolve(SourceInput(url="https://example.test/page", source_type="pamphlet"))

        self.assertEqual(result["status"], "resolved")
        self.assertEqual(result["warning_details"][-1]["code"], "unsupported_source_type")
        self.assertEqual(result["csl_json"]["type"], "webpage")

    def test_supplied_metadata_fallback_resolves_known_pdf(self):
        resolver = WebMetadataResolver(use_cache=False)
        resolver._request_text_cached = lambda url: (_ for _ in ()).throw(WebMetadataError("binary PDF"))
        resolver._request_json_cached = lambda url: (_ for _ in ()).throw(WebMetadataError("provider unavailable"))

        result = resolver.resolve(
            SourceInput(
                url="https://memory.psych.upenn.edu/files/pubs/KahaAdle02.pdf",
                title="Note on the power law of forgetting",
                authors=("Michael J. Kahana", "M. Adler"),
                year="2002",
            )
        )

        self.assertEqual(result["status"], "resolved")
        self.assertEqual(result["metadata_provider"], "Supplied metadata")
        self.assertEqual(result["formatted_citation"], "(Kahana & Adler, 2002)")
        self.assertEqual(result["warning_details"][0]["code"], "file_download_url_not_canonical")

    def test_bad_doi_supplied_fallback_carries_identifier_warning(self):
        resolver = WebMetadataResolver(use_cache=False)
        resolver._request_json_cached = lambda url: (_ for _ in ()).throw(WebMetadataError("Crossref 404"))

        result = resolver.resolve(
            SourceInput(
                doi="10.0000/bad",
                title="Known Supplied Paper",
                authors=("Ada Lovelace",),
                year="1843",
            )
        )

        self.assertEqual(result["status"], "resolved")
        self.assertEqual(result["metadata_provider"], "Supplied metadata")
        self.assertEqual(result["warning_details"][0]["code"], "identifier_lookup_failed")
        self.assertEqual(result["warning_details"][0]["severity"], "high")
        self.assertIn("DOI metadata lookup failed", result["warning_details"][0]["message"])

    def test_bad_arxiv_supplied_fallback_carries_identifier_warning(self):
        resolver = WebMetadataResolver(use_cache=False)
        resolver._request_text_cached = lambda url: "<feed><entry /></feed>"

        result = resolver.resolve(
            SourceInput(
                arxiv="not-an-arxiv-id",
                title="Known Supplied Preprint",
                authors=("Grace Hopper",),
                year="1952",
            )
        )

        self.assertEqual(result["status"], "resolved")
        self.assertEqual(result["metadata_provider"], "Supplied metadata")
        self.assertEqual(result["warning_details"][0]["code"], "identifier_lookup_failed")
        self.assertIn("arXiv metadata lookup failed", result["warning_details"][0]["message"])

    def test_generic_openreview_page_is_unresolved_with_warning(self):
        resolver = WebMetadataResolver(use_cache=False)
        resolver._request_text_cached = lambda url: "<html><title>OpenReview</title></html>"

        result = resolver.resolve(SourceInput(url="https://openreview.net/group?id=ICLR.cc/2026/Conference"))

        self.assertEqual(result["status"], "unresolved")
        self.assertEqual(result["warning_details"][0]["code"], "non_record_platform_page")
        self.assertIn("does not identify a concrete", result["warning_details"][0]["message"])

    def test_generic_platform_page_with_supplied_metadata_is_high_risk(self):
        resolver = WebMetadataResolver(use_cache=False)
        resolver._request_text_cached = lambda url: "<html><title>GitHub</title></html>"

        result = resolver.resolve(
            SourceInput(
                url="https://github.com/",
                title="Supplied Software Record",
                authors=("Ada Lovelace",),
                year="1843",
            )
        )

        self.assertEqual(result["status"], "resolved")
        self.assertEqual(result["metadata_provider"], "Supplied metadata")
        self.assertEqual(result["warning_details"][0]["code"], "non_record_platform_page")
        self.assertEqual(result["warning_details"][0]["severity"], "high")

    def test_file_download_warning_is_fallback_when_crossref_metadata_is_complete(self):
        class FailingTranslationClient:
            def translate_url(self, url):
                raise WebMetadataError("Translation server returned no translated items.")

        resolver = WebMetadataResolver(use_cache=False, translation_server_url="http://127.0.0.1:1969")
        resolver.translation_server = FailingTranslationClient()
        resolver._request_text_cached = lambda url: (_ for _ in ()).throw(WebMetadataError("binary PDF"))
        resolver._request_json_cached = lambda url: {
            "message": {
                "items": [
                    {
                        "DOI": "10.0000/example",
                        "title": ["Reliable Crossref Result"],
                        "author": [{"given": "Ada", "family": "Lovelace"}],
                        "issued": {"date-parts": [[2024]]},
                    }
                ]
            }
        }

        result = resolver.resolve(
            SourceInput(url="https://example.test/files/paper.pdf", title="Reliable Crossref Result")
        )

        self.assertEqual(result["status"], "resolved")
        self.assertEqual(result["metadata_provider"], "Crossref")
        self.assertNotIn("warnings", result)
        self.assertNotIn("warning_details", result)
        self.assertEqual(
            [detail["code"] for detail in result["fallback_warning_details"]],
            ["file_download_url_not_canonical", "translation_server_failed"],
        )
        self.assertIn("file, download endpoint", result["fallback_warnings"][0])
        self.assertEqual(result["resolution_quality"], "resolved_public")

    def test_file_download_warning_remains_active_when_crossref_metadata_is_partial(self):
        class FailingTranslationClient:
            def translate_url(self, url):
                raise WebMetadataError("Translation server returned no translated items.")

        resolver = WebMetadataResolver(use_cache=False, translation_server_url="http://127.0.0.1:1969")
        resolver.translation_server = FailingTranslationClient()
        resolver._request_text_cached = lambda url: (_ for _ in ()).throw(WebMetadataError("binary PDF"))
        resolver._request_json_cached = lambda url: {
            "message": {
                "items": [
                    {
                        "DOI": "10.0000/example",
                        "title": ["Reliable Crossref Result"],
                    }
                ]
            }
        }

        result = resolver.resolve(
            SourceInput(url="https://example.test/files/paper.pdf", title="Reliable Crossref Result")
        )

        self.assertEqual(result["status"], "resolved")
        self.assertEqual(result["metadata_provider"], "Crossref")
        self.assertEqual(result["warning_details"][0]["code"], "file_download_url_not_canonical")
        self.assertEqual(result["fallback_warning_details"][0]["code"], "translation_server_failed")
        self.assertEqual(result["resolution_quality"], "resolved_partial")

    def test_supplied_year_rejects_same_title_wrong_year_candidate(self):
        resolver = WebMetadataResolver(use_cache=False)
        resolver._request_text_cached = lambda url: (_ for _ in ()).throw(WebMetadataError("binary PDF"))
        resolver._request_json_cached = lambda url: {
            "message": {
                "items": [
                    {
                        "DOI": "10.1101/173765",
                        "title": ["Note on the power law of forgetting"],
                        "author": [
                            {"given": "Michael J.", "family": "Kahana"},
                            {"given": "M.", "family": "Adler"},
                        ],
                        "issued": {"date-parts": [[2017]]},
                    }
                ]
            }
        }

        result = resolver.resolve(
            SourceInput(
                url="https://memory.psych.upenn.edu/files/pubs/KahaAdle02.pdf",
                title="Note on the power law of forgetting",
                authors=("Michael J. Kahana", "M. Adler"),
                year="2002",
            )
        )

        self.assertEqual(result["status"], "resolved")
        self.assertEqual(result["metadata_provider"], "Supplied metadata")
        self.assertEqual(result["year"], "2002")


if __name__ == "__main__":
    unittest.main()
