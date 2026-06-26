import unittest

from yada_yada.auto import AutoResolver
from yada_yada.models import SourceInput, ResolvedItem, resolved_response, unresolved_response


class StubWebResolver:
    def __init__(self):
        self.calls = 0

    def resolve(self, source, *, style="apa", create_minimal=False):
        self.calls += 1
        item = ResolvedItem(
            zotero_item_id=None,
            citation_key="demoKey",
            title="Demo title",
            authors=["Demo Author"],
            year="2026",
            formatted_citation="(Author, 2026)",
            formatted_bibliography_entry="Author, D. (2026). Demo title.",
        )
        return resolved_response(source, item, mode="web-metadata", style=style)


class StubZoteroResolver:
    def __init__(self):
        self.calls = 0

    def resolve(self, source, *, style="apa", create_minimal=False):
        self.calls += 1
        return unresolved_response(source, mode="local-zotero", message="should not be called")

    def bibliography(self, item_keys, *, style="apa"):
        return {}


class AutoResolverTest(unittest.TestCase):
    def test_default_resolves_web_before_zotero(self):
        resolver = AutoResolver()
        resolver.web = StubWebResolver()
        resolver.zotero = StubZoteroResolver()

        result = resolver.resolve(SourceInput(doi="10.0000/demo"))

        self.assertEqual(result["status"], "resolved")
        self.assertEqual(result["resolved_by"], "web-metadata")
        self.assertEqual(resolver.web.calls, 1)
        self.assertEqual(resolver.zotero.calls, 0)


if __name__ == "__main__":
    unittest.main()

