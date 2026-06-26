import importlib.util
import unittest
from pathlib import Path
from unittest.mock import patch


SCRIPT_PATH = Path(__file__).resolve().parents[1] / "skills" / "yada" / "scripts" / "yada_cite.py"
SPEC = importlib.util.spec_from_file_location("yada_cite_script", SCRIPT_PATH)
yada_cite = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(yada_cite)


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


class YadaCiteScriptTest(unittest.TestCase):
    def test_malformed_json_returns_unresolved_json(self):
        with patch.object(yada_cite, "request_text_cached", return_value="{bad-json"):
            result = yada_cite.resolve_source(
                doi="10.0000/bad-json",
                url=None,
                arxiv=None,
                title=None,
                style="apa",
                cache_dir=None,
                use_cache=False,
                translation_server_url=None,
            )

        self.assertEqual(result["status"], "unresolved")
        self.assertIn("malformed JSON", result["message"])

    def test_pdf_url_returns_unresolved_json(self):
        with patch.object(
            yada_cite.urllib.request,
            "urlopen",
            return_value=FakeResponse("application/pdf", b"%PDF-1.7"),
        ):
            result = yada_cite.resolve_source(
                doi=None,
                url="https://memory.psych.upenn.edu/files/pubs/KahaAdle02.pdf",
                arxiv=None,
                title=None,
                style="apa",
                cache_dir=None,
                use_cache=False,
                translation_server_url=None,
            )

        self.assertEqual(result["status"], "unresolved")
        self.assertEqual(
            result["input"],
            {"url": "https://memory.psych.upenn.edu/files/pubs/KahaAdle02.pdf"},
        )


if __name__ == "__main__":
    unittest.main()
