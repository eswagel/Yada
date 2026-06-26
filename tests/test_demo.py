import unittest

from yada_yada.demo import DemoResolver
from yada_yada.models import SourceInput


class DemoResolverTest(unittest.TestCase):
    def test_demo_resolves_known_doi(self):
        result = DemoResolver().resolve(SourceInput(doi="10.1103/physrevlett.24.156"))

        self.assertEqual(result["status"], "resolved")
        self.assertEqual(result["zotero_item_id"], "DEMO-DOI-ASHKIN-1970")
        self.assertEqual(result["doi"], "10.1103/physrevlett.24.156")
        self.assertTrue(result["formatted_bibliography_entry"])

    def test_demo_returns_unresolved_for_unknown_source(self):
        result = DemoResolver().resolve(SourceInput(doi="10.0000/not-real"))

        self.assertEqual(result["status"], "unresolved")
        self.assertIn("demo fixture", result["message"])


if __name__ == "__main__":
    unittest.main()
