import contextlib
import io
import json
import os
import unittest
from pathlib import Path
from unittest.mock import patch

from yada.cli import check_draft, main


class CliTest(unittest.TestCase):
    def test_cli_demo_resolve(self):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = main(["--demo", "resolve", "--doi", "10.1103/physrevlett.24.156"])

        self.assertEqual(code, 0)
        self.assertIn('"status": "resolved"', output.getvalue())
        self.assertIn("Ashkin", output.getvalue())

    def test_cli_cite_keeps_provenance_keys(self):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = main(["--demo", "cite", "--doi", "10.1103/physrevlett.24.156"])

        self.assertEqual(code, 0)
        self.assertIn('"resolved_by": null', output.getvalue())
        self.assertIn('"message": null', output.getvalue())

    def test_check_draft(self):
        draft = Path(__file__).with_name("_draft_fixture.md")
        draft.write_text("Claim text [[cite:doi=10.1103/physrevlett.24.156]].\n", encoding="utf-8")
        try:
            result = check_draft(draft)
        finally:
            os.remove(draft)

        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["placeholder_count"], 1)

    def test_batch_json_reports_per_entry_status(self):
        batch = Path(__file__).with_name("_batch_fixture.json")
        batch.write_text(
            json.dumps(
                {
                    "items": [
                        {
                            "key": "ashkin1970",
                            "doi": "10.1103/physrevlett.24.156",
                            "title": "Acceleration and Trapping of Particles by Radiation Pressure",
                            "authors": ["Arthur Ashkin"],
                            "year": "1970",
                            "container": "Physical Review Letters",
                        },
                        {"doi": "10.0000/not-real"},
                        "not an object",
                    ]
                }
            ),
            encoding="utf-8",
        )
        output = io.StringIO()
        try:
            with contextlib.redirect_stdout(output):
                code = main(["--demo", "batch", str(batch)])
        finally:
            os.remove(batch)

        payload = json.loads(output.getvalue())
        self.assertEqual(code, 0)
        self.assertEqual(payload["status"], "completed")
        self.assertEqual(payload["status_counts"], {"resolved": 1, "unresolved": 1, "invalid": 1})
        self.assertEqual(payload["results"][0]["key"], "ashkin1970")
        self.assertEqual(payload["results"][0]["citation_key"], "ashkin1970")
        self.assertEqual(payload["results"][1]["status"], "unresolved")
        self.assertEqual(payload["results"][2]["status"], "invalid")

    def test_batch_jsonl_is_supported(self):
        batch = Path(__file__).with_name("_batch_fixture.jsonl")
        batch.write_text(
            "\n".join(
                [
                    json.dumps({"url": "https://www.zotero.org/support/quick_start_guide"}),
                    json.dumps({"title": "missing title"}),
                ]
            ),
            encoding="utf-8",
        )
        output = io.StringIO()
        try:
            with contextlib.redirect_stdout(output):
                code = main(["--demo", "batch", str(batch)])
        finally:
            os.remove(batch)

        payload = json.loads(output.getvalue())
        self.assertEqual(code, 0)
        self.assertEqual(payload["count"], 2)
        self.assertEqual(payload["status_counts"], {"resolved": 1, "unresolved": 1})

    def test_batch_json_accepts_utf8_bom(self):
        batch = Path(__file__).with_name("_batch_bom_fixture.json")
        batch.write_text(
            "\ufeff" + json.dumps({"items": [{"doi": "10.1103/physrevlett.24.156"}]}),
            encoding="utf-8",
        )
        output = io.StringIO()
        try:
            with contextlib.redirect_stdout(output):
                code = main(["--demo", "batch", str(batch)])
        finally:
            os.remove(batch)

        payload = json.loads(output.getvalue())
        self.assertEqual(code, 0)
        self.assertEqual(payload["status_counts"], {"resolved": 1})

    def test_batch_output_writes_full_json_and_prints_summary(self):
        batch = Path(__file__).with_name("_batch_output_fixture.json")
        output_path = Path(__file__).with_name("_batch_output_result.json")
        batch.write_text(
            json.dumps({"items": [{"key": "missing", "title": "missing title"}]}),
            encoding="utf-8",
        )
        output = io.StringIO()
        try:
            with contextlib.redirect_stdout(output):
                code = main(["--demo", "batch", str(batch), "--output", str(output_path)])

            summary = json.loads(output.getvalue())
            full = json.loads(output_path.read_text(encoding="utf-8"))
        finally:
            os.remove(batch)
            if output_path.exists():
                os.remove(output_path)

        self.assertEqual(code, 0)
        self.assertEqual(summary["output"], str(output_path))
        self.assertNotIn("results", summary)
        self.assertEqual(full["status"], "completed")
        self.assertIn("needs_review", full)
        self.assertEqual(full["needs_review"][0]["reasons"], ["unresolved"])

    def test_bibliography_writes_markdown_and_bibtex_from_json_sources(self):
        source = Path(__file__).with_name("_bibliography_sources.json")
        markdown = Path(__file__).with_name("_bibliography_cleaned.md")
        bibtex = Path(__file__).with_name("_bibliography.bib")
        source.write_text(
            json.dumps(
                {
                    "items": [
                        {
                            "key": "ashkin1970",
                            "section": "Optical trapping",
                            "summary": "Canonical radiation-pressure trapping paper.",
                            "doi": "10.1103/physrevlett.24.156",
                        }
                    ]
                }
            ),
            encoding="utf-8",
        )
        output = io.StringIO()
        try:
            with contextlib.redirect_stdout(output):
                code = main(
                    [
                        "--demo",
                        "bibliography",
                        str(source),
                        "--markdown-output",
                        str(markdown),
                        "--bibtex-output",
                        str(bibtex),
                    ]
                )
            payload = json.loads(output.getvalue())
            self.assertEqual(code, 0)
            self.assertEqual(payload["status_counts"], {"resolved": 1})
            self.assertIn("ashkin1970", markdown.read_text(encoding="utf-8"))
            self.assertIn("Optical trapping", markdown.read_text(encoding="utf-8"))
            self.assertIn("@article{ashkin1970", bibtex.read_text(encoding="utf-8"))
        finally:
            for path in (source, markdown, bibtex):
                if path.exists():
                    os.remove(path)

    def test_bibliography_parses_references_markdown(self):
        source = Path(__file__).with_name("_references_fixture.md")
        markdown = Path(__file__).with_name("_references_cleaned.md")
        bibtex = Path(__file__).with_name("_references.bib")
        source.write_text(
            "\n".join(
                [
                    "# Literature",
                    "",
                    "## Tools",
                    "",
                    '### Zotero -- "Zotero Quick Start Guide" (2026)',
                    "",
                    "**Citation:** Corporation for Digital Scholarship, 2026.",
                    "**Link:** https://www.zotero.org/support/quick_start_guide",
                    "",
                    "A short summary for the cleaned bibliography.",
                ]
            ),
            encoding="utf-8",
        )
        output = io.StringIO()
        try:
            with contextlib.redirect_stdout(output):
                code = main(
                    [
                        "--demo",
                        "bibliography",
                        str(source),
                        "--markdown-output",
                        str(markdown),
                        "--bibtex-output",
                        str(bibtex),
                    ]
                )
            payload = json.loads(output.getvalue())
            self.assertEqual(code, 0)
            self.assertEqual(payload["count"], 1)
            self.assertIn("Tools", markdown.read_text(encoding="utf-8"))
            self.assertIn("A short summary", markdown.read_text(encoding="utf-8"))
            self.assertIn("@misc{scholarshipZoteroQuick2026", bibtex.read_text(encoding="utf-8"))
        finally:
            for path in (source, markdown, bibtex):
                if path.exists():
                    os.remove(path)

    def test_doctor_reports_zotero_setup_status(self):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = main(["doctor"])

        payload = json.loads(output.getvalue())
        self.assertIn(code, {0, 2})
        self.assertIn(payload["status"], {"ok", "needs_setup"})
        self.assertIn("zotero_translation_server", payload)
        self.assertIn("Strongly recommend", payload["recommendation"])
        self.assertIn("stop before resolving the full bibliography", payload["agent_action"])
        self.assertIn("setup", payload)

    def test_doctor_uses_translation_server_web_probe(self):
        output = io.StringIO()
        with patch("yada.cli.translation_server_reachable", return_value=True) as probe:
            with contextlib.redirect_stdout(output):
                code = main(["doctor"])

        payload = json.loads(output.getvalue())
        self.assertEqual(code, 0)
        probe.assert_called_once_with("http://127.0.0.1:1969")
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["zotero_translation_server"]["checked_url"], "http://127.0.0.1:1969/web")

    def test_setup_is_detect_only_and_requires_confirmation(self):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = main(["setup"])

        payload = json.loads(output.getvalue())
        self.assertEqual(code, 0)
        self.assertEqual(payload["status"], "instructions")
        self.assertEqual(payload["mode"], "detect_only")
        self.assertTrue(payload["requires_confirmation"])
        self.assertIn("docker run", payload["recommended"]["command"])
        self.assertIn("127.0.0.1:1969:1969", payload["recommended"]["command"])
        self.assertIn("docker stop", payload["recommended"]["stop"])
        self.assertIn("explicit confirmation", payload["agent_action"])
        self.assertIn("temporary helper", payload["security"]["lifetime"])
        self.assertIn("untrusted", payload["security"]["output_handling"])


if __name__ == "__main__":
    unittest.main()
