import unittest

from yada_yada.web import _item_from_crossref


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


if __name__ == "__main__":
    unittest.main()
