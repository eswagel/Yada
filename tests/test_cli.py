import contextlib
import io
import json
import os
import shlex
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from yada.bibliography import build_bibliography, compact_bibliography_summary
from yada.cli import add_batch_review_summary, check_draft, compact_batch_summary, main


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

    def test_cli_cite_keeps_mismatched_supplied_fields(self):
        resolver = Mock()
        resolver.resolve.return_value = {
            "status": "resolved",
            "mode": "web-metadata",
            "style": "apa",
            "resolved_by": "web-metadata",
            "metadata_provider": "Crossref",
            "resolution_quality": "resolved_public",
            "input": {"doi": "10.0000/example", "title": "Supplied Title"},
            "formatted_citation": "(Public, 2023)",
            "formatted_bibliography_entry": "Public Author. (2023). Public Title.",
            "message": "Resolved from public metadata.",
            "metadata_merge": {
                "fields": {"title": "unused_supplied"},
                "field_records": [
                    {
                        "field": "title",
                        "decision": "kept_public",
                        "public_value": "Public Title",
                        "supplied_value": "Supplied Title",
                        "reason": "Public metadata already included title; Yada kept the public value and ignored the supplied value.",
                        "mismatch": True,
                    }
                ],
                "mismatches": [
                    {
                        "field": "title",
                        "decision": "kept_public",
                        "public_value": "Public Title",
                        "supplied_value": "Supplied Title",
                        "reason": "Public metadata already included title; Yada kept the public value and ignored the supplied value.",
                        "mismatch": True,
                    }
                ],
            },
            "supplied_fields_used": [],
            "supplied_fields_unused": ["title"],
            "mismatched_supplied_fields": ["title"],
        }
        output = io.StringIO()
        with patch("yada.cli.WebMetadataResolver", return_value=resolver):
            with contextlib.redirect_stdout(output):
                code = main(["--no-cache", "cite", "--doi", "10.0000/example", "--title", "Supplied Title"])

        payload = json.loads(output.getvalue())
        self.assertEqual(code, 0)
        self.assertEqual(payload["mismatched_supplied_fields"], ["title"])
        self.assertEqual(payload["metadata_merge"]["mismatches"][0]["public_value"], "Public Title")

    def test_cli_resolve_key_overrides_provider_keys(self):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = main(["--demo", "resolve", "--doi", "10.1103/physrevlett.24.156", "--key", "callerKey"])

        payload = json.loads(output.getvalue())
        self.assertEqual(code, 0)
        self.assertEqual(payload["citation_key"], "callerKey")
        self.assertEqual(payload["csl_json"]["id"], "callerKey")
        self.assertIn("@article{callerKey", payload["bibtex"])

    def test_cli_resolve_accepts_source_type_flag(self):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = main(
                [
                    "--demo",
                    "resolve",
                    "--url",
                    "https://www.zotero.org/support/quick_start_guide",
                    "--source-type",
                    "documentation",
                ]
            )

        payload = json.loads(output.getvalue())
        self.assertEqual(code, 0)
        self.assertEqual(payload["input"]["source_type"], "documentation")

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
        self.assertEqual(payload["results"][0]["csl_json"]["id"], "ashkin1970")
        self.assertIn("@article{ashkin1970", payload["results"][0]["bibtex"])
        self.assertEqual(payload["results"][1]["status"], "unresolved")
        self.assertEqual(payload["results"][2]["status"], "invalid")

    def test_batch_json_accepts_source_type_and_type_alias(self):
        batch = Path(__file__).with_name("_batch_source_type_fixture.json")
        batch.write_text(
            json.dumps(
                {
                    "items": [
                        {
                            "url": "https://www.zotero.org/support/quick_start_guide",
                            "source_type": "documentation",
                        },
                        {
                            "url": "https://www.zotero.org/support/quick_start_guide",
                            "type": "website",
                        },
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
        self.assertEqual(payload["results"][0]["input"]["source_type"], "documentation")
        self.assertEqual(payload["results"][1]["input"]["source_type"], "website")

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

    def test_batch_progress_writes_stderr_and_preserves_json_stdout_with_output(self):
        batch = Path(__file__).with_name("_batch_progress_fixture.json")
        output_path = Path(__file__).with_name("_batch_progress_result.json")
        batch.write_text(
            json.dumps(
                {
                    "items": [
                        {"key": "ashkin1970", "doi": "10.1103/physrevlett.24.156"},
                        {"key": "missing", "title": "missing title"},
                    ]
                }
            ),
            encoding="utf-8",
        )
        output = io.StringIO()
        error = io.StringIO()
        try:
            with contextlib.redirect_stdout(output), contextlib.redirect_stderr(error):
                code = main(["--demo", "batch", str(batch), "--output", str(output_path), "--progress"])

            summary = json.loads(output.getvalue())
            full = json.loads(output_path.read_text(encoding="utf-8"))
        finally:
            for path in (batch, output_path):
                if path.exists():
                    os.remove(path)

        progress = error.getvalue()
        self.assertEqual(code, 0)
        self.assertEqual(summary["output"], str(output_path))
        self.assertNotIn("results", summary)
        self.assertEqual(full["status_counts"], {"resolved": 1, "unresolved": 1})
        self.assertIn("yada batch [1/2] ashkin1970", progress)
        self.assertIn("yada batch [2/2] missing - missing title: unresolved", progress)
        self.assertIn("yada batch done: 2 items", progress)
        self.assertIn("resolved=1", progress)
        self.assertIn("unresolved=1", progress)

    def test_batch_summary_separates_fallback_warnings_by_key(self):
        payload = {
            "results": [
                {
                    "index": 0,
                    "key": "clean",
                    "status": "resolved",
                    "metadata_provider": "Crossref",
                    "authors": ["Ada Lovelace"],
                    "year": "2024",
                    "fallback_warnings": ["Translation server returned no translated items."],
                    "fallback_warning_details": [
                        {
                            "code": "translation_server_failed",
                            "message": "Translation server returned no translated items.",
                            "suggested_actions": ["Retry with a DOI."],
                        }
                    ],
                },
                {
                    "index": 1,
                    "key": "warning",
                    "status": "resolved",
                    "metadata_provider": "Web page metadata",
                    "authors": ["Grace Hopper"],
                    "year": "2023",
                    "warnings": ["Translation server returned no translated items."],
                    "warning_details": [
                        {
                            "code": "translation_server_failed",
                            "message": "Translation server returned no translated items.",
                            "suggested_actions": ["Retry with a DOI."],
                        }
                    ],
                },
            ]
        }

        add_batch_review_summary(payload)
        compact = compact_batch_summary(
            {
                **payload,
                "status": "completed",
                "count": 2,
                "status_counts": {"resolved": 2},
            },
            "out.json",
        )

        self.assertEqual(
            payload["warnings_by_key"],
            {"warning": ["Translation server returned no translated items."]},
        )
        self.assertEqual(payload["warning_details_by_key"]["warning"][0]["code"], "translation_server_failed")
        self.assertEqual(
            payload["fallback_warnings_by_key"],
            {"clean": ["Translation server returned no translated items."]},
        )
        self.assertEqual(payload["fallback_warning_details_by_key"]["clean"][0]["code"], "translation_server_failed")
        self.assertEqual(
            payload["needs_review"],
            [
                {
                    "key": "warning",
                    "index": 1,
                    "status": "resolved",
                    "resolution_quality": "resolved_partial",
                    "reasons": ["warnings"],
                }
            ],
        )
        self.assertEqual(compact["fallback_warnings_by_key"], payload["fallback_warnings_by_key"])
        self.assertEqual(compact["warning_details_by_key"], payload["warning_details_by_key"])
        self.assertEqual(compact["fallback_warning_details_by_key"], payload["fallback_warning_details_by_key"])

    def test_batch_summary_splits_resolved_quality_from_top_level_status_counts(self):
        payload = {
            "results": [
                {
                    "index": 0,
                    "key": "public",
                    "status": "resolved",
                    "metadata_provider": "Crossref",
                    "authors": ["Ada Lovelace"],
                    "year": "2024",
                },
                {
                    "index": 1,
                    "key": "partial",
                    "status": "resolved",
                    "metadata_provider": "Direct metadata",
                    "authors": [],
                    "year": None,
                    "warnings": ["Public metadata was incomplete."],
                },
                {
                    "index": 2,
                    "key": "supplied",
                    "status": "resolved",
                    "metadata_provider": "Supplied metadata",
                    "authors": ["Grace Hopper"],
                    "year": "2023",
                },
                {"index": 3, "key": "missing", "status": "unresolved"},
                {"index": 4, "key": "bad", "status": "invalid"},
                {"index": 5, "key": "choice", "status": "ambiguous"},
            ]
        }

        add_batch_review_summary(payload)
        compact = compact_batch_summary(
            {
                **payload,
                "status": "completed",
                "count": 6,
                "status_counts": {"resolved": 3, "unresolved": 1, "invalid": 1, "ambiguous": 1},
            },
            "out.json",
        )

        expected_counts = {
            "resolved_public": 1,
            "resolved_partial": 1,
            "resolved_supplied": 1,
            "unresolved": 1,
            "invalid": 1,
            "ambiguous": 1,
        }
        self.assertEqual(payload["resolution_status_counts"], expected_counts)
        self.assertEqual(compact["resolution_status_counts"], expected_counts)
        self.assertEqual(compact["status_counts"]["resolved"], 3)

    def test_batch_summary_does_not_review_fallback_only_file_download_warning(self):
        payload = {
            "results": [
                {
                    "index": 0,
                    "key": "clean",
                    "status": "resolved",
                    "metadata_provider": "Crossref",
                    "title": "Reliable Crossref Result",
                    "authors": ["Ada Lovelace"],
                    "year": "2024",
                    "doi": "10.0000/example",
                    "fallback_warnings": [
                        "URL appears to point to a file, download endpoint, or binary document rather than a canonical scholarly landing page; citation metadata may be limited."
                    ],
                    "fallback_warning_details": [
                        {
                            "code": "file_download_url_not_canonical",
                            "message": "URL appears to point to a file, download endpoint, or binary document rather than a canonical scholarly landing page; citation metadata may be limited.",
                            "suggested_actions": ["Find and retry with a DOI or arXiv ID."],
                            "url": "https://example.test/files/paper.pdf",
                        }
                    ],
                }
            ]
        }

        add_batch_review_summary(payload)

        self.assertEqual(payload["needs_review"], [])
        self.assertEqual(payload["resolution_quality_counts"], {"resolved_public": 1})
        self.assertEqual(
            payload["fallback_warning_details_by_key"]["clean"][0]["code"],
            "file_download_url_not_canonical",
        )
        self.assertEqual(payload["warnings_by_key"], {})
        self.assertEqual(payload["warning_details_by_key"], {})

    def test_batch_summary_prioritizes_high_risk_metadata_conflict(self):
        payload = {
            "results": [
                {
                    "index": 0,
                    "key": "routine",
                    "status": "resolved",
                    "metadata_provider": "Crossref",
                    "authors": ["Ada Lovelace"],
                    "year": "2024",
                    "warnings": ["Filled missing public metadata fields from caller-supplied input: container."],
                    "warning_details": [
                        {
                            "code": "supplied_metadata_field_fill",
                            "message": "Filled missing public metadata fields from caller-supplied input: container.",
                            "suggested_actions": ["Verify supplied fields."],
                        }
                    ],
                },
                {
                    "index": 1,
                    "key": "wrong-doi",
                    "status": "resolved",
                    "metadata_provider": "Crossref",
                    "authors": ["Public Author"],
                    "year": "2024",
                    "warnings": ["Public metadata conflicts with caller-supplied metadata for: title."],
                    "warning_details": [
                        {
                            "code": "supplied_metadata_field_fill",
                            "message": "Filled missing public metadata fields from caller-supplied input: container.",
                            "suggested_actions": ["Verify supplied fields."],
                        },
                        {
                            "code": "metadata_conflict",
                            "message": "Public metadata conflicts with caller-supplied metadata for: title.",
                            "suggested_actions": ["Verify that the DOI and title describe the same work."],
                        },
                    ],
                },
            ]
        }

        add_batch_review_summary(payload)
        compact = compact_batch_summary(
            {
                **payload,
                "status": "completed",
                "count": 2,
                "status_counts": {"resolved": 2},
            },
            "out.json",
        )

        self.assertEqual(payload["high_risk_review_keys"], ["wrong-doi"])
        self.assertEqual(payload["needs_review"][0]["key"], "wrong-doi")
        self.assertEqual(payload["needs_review"][0]["priority_review"], "high")
        self.assertEqual(payload["warning_details_by_key"]["wrong-doi"][0]["code"], "metadata_conflict")
        self.assertEqual(payload["warning_details_by_key"]["wrong-doi"][0]["severity"], "high")
        self.assertEqual(payload["warning_details_by_key"]["routine"][0]["severity"], "low")
        self.assertEqual(compact["high_risk_warning_keys"], ["wrong-doi"])
        self.assertEqual(compact["high_risk_review_keys"], ["wrong-doi"])

    def test_batch_summary_respects_explicit_severity_for_unknown_warning_code(self):
        payload = {
            "results": [
                {
                    "index": 0,
                    "key": "unknown-risk",
                    "status": "resolved",
                    "metadata_provider": "Crossref",
                    "authors": ["Ada Lovelace"],
                    "year": "2024",
                    "warnings": ["Unknown high-risk warning.", "Routine unknown warning."],
                    "warning_details": [
                        {
                            "code": "unknown_low_signal_warning",
                            "severity": "low",
                            "message": "Routine unknown warning.",
                            "suggested_actions": ["Verify later."],
                        },
                        {
                            "code": "unknown_high_signal_warning",
                            "severity": "high",
                            "message": "Unknown high-risk warning.",
                            "suggested_actions": ["Verify now."],
                        },
                    ],
                }
            ]
        }

        add_batch_review_summary(payload)

        self.assertEqual(payload["high_risk_review_keys"], ["unknown-risk"])
        self.assertEqual(payload["needs_review"][0]["priority_review"], "high")
        details = payload["warning_details_by_key"]["unknown-risk"]
        self.assertEqual(details[0]["code"], "unknown_high_signal_warning")
        self.assertEqual(details[0]["priority"], 100)
        self.assertEqual(details[1]["code"], "unknown_low_signal_warning")
        self.assertEqual(details[1]["priority"], 10)

    def test_bibliography_writes_markdown_and_bibtex_from_json_sources(self):
        source = Path(__file__).with_name("_bibliography_sources.json")
        markdown = Path(__file__).with_name("_bibliography_cleaned.md")
        bibtex = Path(__file__).with_name("_bibliography.bib")
        report = Path(__file__).with_name("_bibliography_sources_REPORT.json")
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
            self.assertIsNone(payload["report_output"])
            self.assertNotIn("results", payload)
            self.assertFalse(report.exists())
            expected_rerun = shlex.join(
                [
                    "yada",
                    "bibliography",
                    str(source),
                    "--style",
                    "apa",
                    "--markdown-output",
                    str(markdown),
                    "--bibtex-output",
                    str(bibtex),
                ]
            )
            self.assertEqual(payload["rerun_command"], expected_rerun)
            self.assertIn("ashkin1970", markdown.read_text(encoding="utf-8"))
            self.assertIn("Optical trapping", markdown.read_text(encoding="utf-8"))
            self.assertIn("@article{ashkin1970", bibtex.read_text(encoding="utf-8"))
        finally:
            for path in (source, markdown, bibtex, report):
                if path.exists():
                    os.remove(path)

    def test_bibliography_default_outputs_when_no_output_flags(self):
        source = Path(__file__).with_name("_bibliography_default_sources.json")
        markdown = Path(__file__).with_name("_bibliography_default_sources_CLEANED.md")
        bibtex = Path(__file__).with_name("_bibliography_default_sources.bib")
        report = Path(__file__).with_name("_bibliography_default_sources_REPORT.json")
        source.write_text(json.dumps({"items": [{"key": "ashkin1970", "doi": "10.1103/physrevlett.24.156"}]}), encoding="utf-8")
        output = io.StringIO()
        try:
            with contextlib.redirect_stdout(output):
                code = main(["--demo", "bibliography", str(source)])
            payload = json.loads(output.getvalue())
            full_report = json.loads(report.read_text(encoding="utf-8"))

            self.assertEqual(code, 0)
            self.assertEqual(payload["markdown_output"], str(markdown))
            self.assertEqual(payload["bibtex_output"], str(bibtex))
            self.assertEqual(payload["report_output"], str(report))
            self.assertTrue(markdown.exists())
            self.assertTrue(bibtex.exists())
            self.assertIn("results", full_report)
            expected_rerun = shlex.join(
                [
                    "yada",
                    "bibliography",
                    str(source),
                    "--style",
                    "apa",
                    "--markdown-output",
                    str(markdown),
                    "--bibtex-output",
                    str(bibtex),
                    "--report-output",
                    str(report),
                ]
            )
            self.assertEqual(payload["rerun_command"], expected_rerun)
            self.assertEqual(full_report["rerun_command"], expected_rerun)
        finally:
            for path in (source, markdown, bibtex, report):
                if path.exists():
                    os.remove(path)

    def test_bibliography_bibtex_output_only_writes_only_bibtex(self):
        source = Path(__file__).with_name("_bibliography_bib_only_sources.json")
        markdown = Path(__file__).with_name("_bibliography_bib_only_sources_CLEANED.md")
        bibtex = Path(__file__).with_name("_bibliography_only.bib")
        report = Path(__file__).with_name("_bibliography_bib_only_sources_REPORT.json")
        source.write_text(json.dumps({"items": [{"key": "ashkin1970", "doi": "10.1103/physrevlett.24.156"}]}), encoding="utf-8")
        output = io.StringIO()
        try:
            with contextlib.redirect_stdout(output):
                code = main(["--demo", "bibliography", str(source), "--bibtex-output", str(bibtex)])
            payload = json.loads(output.getvalue())

            self.assertEqual(code, 0)
            self.assertIsNone(payload["markdown_output"])
            self.assertEqual(payload["bibtex_output"], str(bibtex))
            self.assertIsNone(payload["report_output"])
            self.assertFalse(markdown.exists())
            self.assertTrue(bibtex.exists())
            self.assertFalse(report.exists())
            self.assertNotIn("results", payload)
            self.assertIn("@article{ashkin1970", bibtex.read_text(encoding="utf-8"))
            self.assertEqual(payload["source_count"], 1)
            self.assertEqual(payload["entries_written"], 1)
            self.assertEqual(payload["unresolved_count"], 0)
            self.assertEqual(
                payload["agent_summary"],
                {
                    "source_count": 1,
                    "entries_written": 1,
                    "unresolved_count": 0,
                    "unresolved_keys": [],
                    "review_needed_keys": [],
                    "review_reasons_by_key": {},
                    "high_risk_warning_keys": [],
                    "bibtex_quality_keys": [],
                    "attention_keys": [],
                    "lower_risk_review_count": 0,
                    "artifacts": {
                        "markdown_output": None,
                        "bibtex_output": str(bibtex),
                        "report_output": None,
                        "agent_report_output": None,
                    },
                    "bibtex_quality_status": "ok",
                    "bibtex_quality_finding_count": 0,
                },
            )
            self.assertEqual(
                payload["rerun_command"],
                shlex.join(["yada", "bibliography", str(source), "--style", "apa", "--bibtex-output", str(bibtex)]),
            )
        finally:
            for path in (source, markdown, bibtex, report):
                if path.exists():
                    os.remove(path)

    def test_bibliography_bibtex_only_preserves_unresolved_context(self):
        source = Path(__file__).with_name("_bibliography_bib_only_unresolved_sources.json")
        markdown = Path(__file__).with_name("_bibliography_bib_only_unresolved_sources_CLEANED.md")
        bibtex = Path(__file__).with_name("_bibliography_only_unresolved.bib")
        report = Path(__file__).with_name("_bibliography_bib_only_unresolved_sources_REPORT.json")
        source.write_text(
            json.dumps(
                {
                    "items": [
                        {"key": "ashkin1970", "doi": "10.1103/physrevlett.24.156"},
                        {"key": "missing", "title": "missing title"},
                    ]
                }
            ),
            encoding="utf-8",
        )
        output = io.StringIO()
        try:
            with contextlib.redirect_stdout(output):
                code = main(["--demo", "bibliography", str(source), "--bibtex-output", str(bibtex)])
            payload = json.loads(output.getvalue())
            references_bib = bibtex.read_text(encoding="utf-8")

            self.assertEqual(code, 0)
            self.assertIsNone(payload["markdown_output"])
            self.assertIsNone(payload["report_output"])
            self.assertFalse(markdown.exists())
            self.assertFalse(report.exists())
            self.assertIn("@article{ashkin1970", references_bib)
            self.assertIn("% Yada unresolved/review summary:", references_bib)
            self.assertIn("% - missing: status=unresolved; quality=unresolved; reasons=unresolved", references_bib)
            self.assertEqual(payload["source_count"], 2)
            self.assertEqual(payload["entries_written"], 1)
            self.assertEqual(payload["unresolved_count"], 1)
            self.assertEqual(payload["agent_summary"]["source_count"], 2)
            self.assertEqual(payload["agent_summary"]["entries_written"], 1)
            self.assertEqual(payload["agent_summary"]["unresolved_count"], 1)
            self.assertEqual(payload["agent_summary"]["unresolved_keys"], ["missing"])
            self.assertEqual(payload["agent_summary"]["review_needed_keys"], ["missing"])
            self.assertEqual(payload["agent_summary"]["review_reasons_by_key"], {"missing": ["unresolved"]})
            self.assertEqual(payload["agent_summary"]["high_risk_warning_keys"], [])
            self.assertEqual(payload["agent_summary"]["bibtex_quality_keys"], [])
            self.assertEqual(payload["agent_summary"]["attention_keys"], ["missing"])
            self.assertEqual(payload["agent_summary"]["lower_risk_review_count"], 0)
            self.assertEqual(payload["agent_summary"]["artifacts"]["bibtex_output"], str(bibtex))
            self.assertEqual(payload["agent_summary"]["bibtex_quality_status"], "ok")
        finally:
            for path in (source, markdown, bibtex, report):
                if path.exists():
                    os.remove(path)

    def test_bibliography_agent_report_output_writes_concise_report(self):
        source = Path(__file__).with_name("_bibliography_agent_report_sources.json")
        bibtex = Path(__file__).with_name("_bibliography_agent_report.bib")
        agent_report = Path(__file__).with_name("_bibliography_agent_report.json")
        source.write_text(
            json.dumps(
                {
                    "items": [
                        {"key": "ashkin1970", "doi": "10.1103/physrevlett.24.156"},
                        {"key": "missing", "title": "missing title"},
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
                        "--bibtex-output",
                        str(bibtex),
                        "--agent-report-output",
                        str(agent_report),
                    ]
                )
            summary = json.loads(output.getvalue())
            report_payload = json.loads(agent_report.read_text(encoding="utf-8"))

            self.assertEqual(code, 0)
            self.assertEqual(summary["agent_report_output"], str(agent_report))
            self.assertNotIn("results", summary)
            self.assertNotIn("results", report_payload)
            self.assertEqual(report_payload["artifacts"]["bibtex_output"], str(bibtex))
            self.assertEqual(report_payload["artifacts"]["agent_report_output"], str(agent_report))
            self.assertEqual(report_payload["count"], 2)
            self.assertEqual(report_payload["source_count"], 2)
            self.assertEqual(report_payload["entries_written"], 1)
            self.assertEqual(report_payload["unresolved_count"], 1)
            self.assertEqual(report_payload["status_counts"], {"resolved": 1, "unresolved": 1})
            self.assertEqual(
                report_payload["resolution_status_counts"],
                {
                    "resolved_public": 1,
                    "resolved_partial": 0,
                    "resolved_supplied": 0,
                    "unresolved": 1,
                    "invalid": 0,
                    "ambiguous": 0,
                },
            )
            self.assertEqual(report_payload["resolution_quality_counts"], {"resolved_public": 1, "unresolved": 1})
            self.assertEqual(report_payload["unresolved_keys"], ["missing"])
            self.assertEqual(report_payload["review_needed_keys"], ["missing"])
            self.assertEqual(report_payload["review_reasons_by_key"], {"missing": ["unresolved"]})
            self.assertEqual(report_payload["warnings_by_key"], {})
        finally:
            for path in (source, bibtex, agent_report):
                if path.exists():
                    os.remove(path)

    def test_bibliography_selected_outputs_can_include_report_without_markdown(self):
        source = Path(__file__).with_name("_bibliography_selected_sources.json")
        markdown = Path(__file__).with_name("_bibliography_selected_sources_CLEANED.md")
        bibtex = Path(__file__).with_name("_bibliography_selected.bib")
        report = Path(__file__).with_name("_bibliography_selected_report.json")
        source.write_text(json.dumps({"items": [{"key": "ashkin1970", "doi": "10.1103/physrevlett.24.156"}]}), encoding="utf-8")
        output = io.StringIO()
        try:
            with contextlib.redirect_stdout(output):
                code = main(
                    [
                        "--demo",
                        "bibliography",
                        str(source),
                        "--bibtex-output",
                        str(bibtex),
                        "--report-output",
                        str(report),
                    ]
                )
            payload = json.loads(output.getvalue())
            full_report = json.loads(report.read_text(encoding="utf-8"))

            self.assertEqual(code, 0)
            self.assertIsNone(payload["markdown_output"])
            self.assertEqual(payload["bibtex_output"], str(bibtex))
            self.assertEqual(payload["report_output"], str(report))
            self.assertFalse(markdown.exists())
            self.assertTrue(bibtex.exists())
            self.assertIn("results", full_report)
        finally:
            for path in (source, markdown, bibtex, report):
                if path.exists():
                    os.remove(path)

    def test_bibliography_disable_flags_remove_default_outputs(self):
        source = Path(__file__).with_name("_bibliography_no_report_sources.json")
        markdown = Path(__file__).with_name("_bibliography_no_report_sources_CLEANED.md")
        bibtex = Path(__file__).with_name("_bibliography_no_report_sources.bib")
        report = Path(__file__).with_name("_bibliography_no_report_sources_REPORT.json")
        source.write_text(json.dumps({"items": [{"key": "ashkin1970", "doi": "10.1103/physrevlett.24.156"}]}), encoding="utf-8")
        output = io.StringIO()
        try:
            with contextlib.redirect_stdout(output):
                code = main(["--demo", "bibliography", str(source), "--no-report"])
            payload = json.loads(output.getvalue())

            self.assertEqual(code, 0)
            self.assertEqual(payload["markdown_output"], str(markdown))
            self.assertEqual(payload["bibtex_output"], str(bibtex))
            self.assertIsNone(payload["report_output"])
            self.assertTrue(markdown.exists())
            self.assertTrue(bibtex.exists())
            self.assertFalse(report.exists())
        finally:
            for path in (source, markdown, bibtex, report):
                if path.exists():
                    os.remove(path)

    def test_bibliography_rejects_conflicting_output_flags(self):
        source = Path(__file__).with_name("_bibliography_conflict_sources.json")
        bibtex = Path(__file__).with_name("_bibliography_conflict.bib")
        source.write_text("[]", encoding="utf-8")
        error = io.StringIO()
        try:
            with self.assertRaises(SystemExit) as exc:
                with contextlib.redirect_stderr(error):
                    main(["--demo", "bibliography", str(source), "--bibtex-output", str(bibtex), "--no-bibtex"])

            self.assertEqual(exc.exception.code, 2)
            self.assertIn("cannot be combined", error.getvalue())
        finally:
            for path in (source, bibtex):
                if path.exists():
                    os.remove(path)

    def test_bibliography_rerun_command_includes_translation_server_url(self):
        source = Path(__file__).with_name("_bibliography rerun sources.json")
        markdown = Path(__file__).with_name("_bibliography rerun cleaned.md")
        bibtex = Path(__file__).with_name("_bibliography rerun.bib")
        report = Path(__file__).with_name("_bibliography rerun report.json")
        translation_server_url = "http://127.0.0.1:1969/?token=a;b"
        source.write_text("[]", encoding="utf-8")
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
                        "--report-output",
                        str(report),
                        "--translation-server-url",
                        translation_server_url,
                    ]
                )
            payload = json.loads(output.getvalue())
            full_report = json.loads(report.read_text(encoding="utf-8"))
            expected_rerun = shlex.join(
                [
                    "yada",
                    "bibliography",
                    str(source),
                    "--style",
                    "apa",
                    "--markdown-output",
                    str(markdown),
                    "--bibtex-output",
                    str(bibtex),
                    "--report-output",
                    str(report),
                    "--translation-server-url",
                    translation_server_url,
                ]
            )
            self.assertEqual(code, 0)
            self.assertEqual(payload["rerun_command"], expected_rerun)
            self.assertEqual(full_report["rerun_command"], expected_rerun)
        finally:
            for path in (source, markdown, bibtex, report):
                if path.exists():
                    os.remove(path)

    def test_bibliography_explicit_report_output_and_markdown_needs_review(self):
        cli_source = Path(__file__).with_name("_bibliography_explicit_sources.json")
        cli_markdown = Path(__file__).with_name("_bibliography_explicit_cleaned.md")
        cli_bibtex = Path(__file__).with_name("_bibliography_explicit.bib")
        cli_report = Path(__file__).with_name("_bibliography_explicit_report.json")
        cli_source.write_text(json.dumps({"items": [{"key": "ashkin1970", "doi": "10.1103/physrevlett.24.156"}]}), encoding="utf-8")
        output = io.StringIO()
        try:
            with contextlib.redirect_stdout(output):
                code = main(
                    [
                        "--demo",
                        "bibliography",
                        str(cli_source),
                        "--markdown-output",
                        str(cli_markdown),
                        "--bibtex-output",
                        str(cli_bibtex),
                        "--report-output",
                        str(cli_report),
                    ]
                )
            summary = json.loads(output.getvalue())
            self.assertEqual(code, 0)
            self.assertEqual(summary["report_output"], str(cli_report))
            self.assertTrue(cli_report.exists())
            self.assertIn("results", json.loads(cli_report.read_text(encoding="utf-8")))
        finally:
            for path in (cli_source, cli_markdown, cli_bibtex, cli_report):
                if path.exists():
                    os.remove(path)

    def test_bibliography_progress_writes_stderr_and_preserves_json_stdout_with_report_output(self):
        source = Path(__file__).with_name("_bibliography_progress_sources.json")
        markdown = Path(__file__).with_name("_bibliography_progress_cleaned.md")
        bibtex = Path(__file__).with_name("_bibliography_progress.bib")
        report = Path(__file__).with_name("_bibliography_progress_report.json")
        source.write_text(
            json.dumps({"items": [{"key": "ashkin1970", "title": "Trapping Paper", "doi": "10.1103/physrevlett.24.156"}]}),
            encoding="utf-8",
        )
        output = io.StringIO()
        error = io.StringIO()
        try:
            with contextlib.redirect_stdout(output), contextlib.redirect_stderr(error):
                code = main(
                    [
                        "--demo",
                        "bibliography",
                        str(source),
                        "--markdown-output",
                        str(markdown),
                        "--bibtex-output",
                        str(bibtex),
                        "--report-output",
                        str(report),
                        "--progress",
                    ]
                )
            summary = json.loads(output.getvalue())
            full_report = json.loads(report.read_text(encoding="utf-8"))
        finally:
            for path in (source, markdown, bibtex, report):
                if path.exists():
                    os.remove(path)

        progress = error.getvalue()
        self.assertEqual(code, 0)
        self.assertEqual(summary["report_output"], str(report))
        self.assertNotIn("results", summary)
        self.assertEqual(full_report["status_counts"], {"resolved": 1})
        self.assertEqual(full_report["resolution_status_counts"]["resolved_public"], 1)
        self.assertIn("yada bibliography [1/1] ashkin1970", progress)
        self.assertIn("Acceleration and Trapping of Particles by Radiation Pressure", progress)
        self.assertIn("yada bibliography done: 1 item; resolved=1; needs_review=0; resolved_public=1", progress)

    def test_bibliography_markdown_needs_review(self):
        source = Path(__file__).with_name("_bibliography_review_sources.json")
        markdown = Path(__file__).with_name("_bibliography_review_cleaned.md")
        bibtex = Path(__file__).with_name("_bibliography_review.bib")
        report = Path(__file__).with_name("_bibliography_review_report.json")
        source.write_text("[]", encoding="utf-8")
        entries = [
            {"key": "supplied", "title": "Supplied Source"},
            {"key": "partial", "title": "Partial Source"},
            {"key": "strong", "title": "Strong Source"},
            {"key": "unresolved", "title": "Unresolved Source"},
        ]
        try:
            result = build_bibliography(
                entries,
                resolver=ReviewResolver(),
                style="apa",
                source_path=source,
                markdown_output=markdown,
                bibtex_output=bibtex,
            )
            report.write_text(json.dumps(result, indent=2), encoding="utf-8")
            cleaned = markdown.read_text(encoding="utf-8")
            self.assertLess(cleaned.index("## Needs Review"), cleaned.index("### Supplied Source"))
            self.assertIn("**supplied:** resolved from supplied metadata", cleaned)
            self.assertIn("**partial:** missing author, missing year, warnings", cleaned)
            self.assertIn("Warning `zotero_translation_server_not_configured`", cleaned)
            self.assertIn("Suggested actions:", cleaned)
            self.assertIn("Run Yada doctor.", cleaned)
            self.assertIn("**unresolved:** unresolved", cleaned)
            self.assertEqual(result["status_counts"], {"resolved": 3, "unresolved": 1})
            self.assertEqual(
                result["resolution_status_counts"],
                {
                    "resolved_public": 1,
                    "resolved_partial": 1,
                    "resolved_supplied": 1,
                    "unresolved": 1,
                    "invalid": 0,
                    "ambiguous": 0,
                },
            )
            self.assertEqual(result["resolution_quality_counts"]["resolved_supplied"], 1)
            self.assertEqual(result["resolution_quality_counts"]["resolved_partial"], 1)
            self.assertEqual(result["resolution_quality_counts"]["resolved_public"], 1)
            compact = compact_bibliography_summary(result, report)
            self.assertEqual(compact["status_counts"]["resolved"], 3)
            self.assertEqual(compact["resolution_status_counts"]["resolved_public"], 1)
            self.assertEqual(compact["resolution_status_counts"]["resolved_partial"], 1)
            self.assertEqual(compact["resolution_status_counts"]["resolved_supplied"], 1)
            self.assertNotIn("needs_review", compact)
            self.assertNotIn("warnings_by_key", compact)
            self.assertNotIn("warning_details_by_key", compact)
            self.assertEqual(compact["agent_summary"]["unresolved_keys"], ["unresolved"])
            self.assertEqual(compact["agent_summary"]["high_risk_warning_keys"], [])
            self.assertEqual(compact["agent_summary"]["attention_keys"], ["unresolved", "supplied", "partial"])
            self.assertEqual(
                result["warning_details_by_key"]["partial"][0]["code"],
                "zotero_translation_server_not_configured",
            )
            references_bib = bibtex.read_text(encoding="utf-8")
            self.assertIn("% Yada review: resolved_supplied; resolved from supplied metadata", references_bib)
            self.assertIn("% Yada action: verify supplied fields against the source", references_bib)
            self.assertIn(
                "% Yada review: resolved_partial; missing author; missing year; warning zotero_translation_server_not_configured",
                references_bib,
            )
            self.assertIn("% Yada action: Run Yada doctor.", references_bib)
            self.assertNotIn("@misc{unresolved", references_bib)
            strong_block = next(block for block in references_bib.strip().split("\n\n") if "@article{strong" in block)
            self.assertTrue(strong_block.startswith("@article{strong"))
        finally:
            for path in (source, markdown, bibtex, report):
                if path.exists():
                    os.remove(path)

    def test_bibliography_prioritizes_wrong_doi_title_mismatch(self):
        source = Path(__file__).with_name("_bibliography_priority_sources.json")
        markdown = Path(__file__).with_name("_bibliography_priority_cleaned.md")
        bibtex = Path(__file__).with_name("_bibliography_priority.bib")
        source.write_text("[]", encoding="utf-8")
        entries = [
            {"key": "routine", "title": "Routine Source"},
            {"key": "wrong-doi", "title": "Wrong DOI Source"},
        ]
        try:
            result = build_bibliography(
                entries,
                resolver=PriorityReviewResolver(),
                style="apa",
                source_path=source,
                markdown_output=markdown,
                bibtex_output=bibtex,
            )
            compact = compact_bibliography_summary(result, None)
            cleaned = markdown.read_text(encoding="utf-8")
            references_bib = bibtex.read_text(encoding="utf-8")

            self.assertEqual(result["high_risk_review_keys"], ["wrong-doi"])
            self.assertEqual(result["high_risk_warning_keys"], ["wrong-doi"])
            self.assertEqual(compact["source_count"], 2)
            self.assertEqual(compact["entries_written"], 2)
            self.assertEqual(compact["unresolved_count"], 0)
            self.assertEqual(compact["agent_summary"]["high_risk_warning_keys"], ["wrong-doi"])
            self.assertEqual(compact["agent_summary"]["attention_keys"], ["wrong-doi", "routine"])
            self.assertEqual(
                compact["agent_summary"]["review_reasons_by_key"],
                {
                    "wrong-doi": ["partial metadata", "metadata conflict", "supplied metadata fill"],
                    "routine": ["partial metadata", "supplied metadata fill"],
                },
            )
            self.assertNotIn("high_risk_review_keys", compact["agent_summary"])
            self.assertLess(cleaned.index("**wrong-doi:**"), cleaned.index("**routine:**"))
            self.assertIn("High-risk review: warnings", cleaned)
            self.assertIn("High-risk warning `metadata_conflict`", cleaned)
            self.assertLess(references_bib.index("HIGH-RISK warning metadata_conflict"), references_bib.index("warning supplied_metadata_field_fill"))
            wrong_block = next(block for block in references_bib.strip().split("\n\n") if "@article{wrong-doi" in block)
            self.assertTrue(wrong_block.startswith("% Yada review: HIGH-RISK warning metadata_conflict"))
        finally:
            for path in (source, markdown, bibtex):
                if path.exists():
                    os.remove(path)

    def test_bibliography_bibtex_only_dedupes_high_risk_warning_text(self):
        source = Path(__file__).with_name("_bibliography_priority_bib_only_sources.json")
        bibtex = Path(__file__).with_name("_bibliography_priority_only.bib")
        source.write_text("[]", encoding="utf-8")
        entries = [
            {"key": "wrong-doi", "title": "Wrong DOI Source"},
            {"key": "missing", "title": "Missing Source"},
        ]
        try:
            build_bibliography(
                entries,
                resolver=PriorityReviewResolver(),
                style="apa",
                source_path=source,
                markdown_output=None,
                bibtex_output=bibtex,
            )
            references_bib = bibtex.read_text(encoding="utf-8")

            self.assertIn("% Yada high-risk review summary:", references_bib)
            self.assertIn("% - wrong-doi HIGH-RISK warning metadata_conflict", references_bib)
            wrong_block = next(block for block in references_bib.strip().split("\n\n") if "@article{wrong-doi" in block)
            self.assertTrue(wrong_block.startswith("% Yada review: HIGH-RISK warning metadata_conflict"))
            self.assertIn("warning supplied_metadata_field_fill", wrong_block)
            self.assertIn("% Yada unresolved/review summary:", references_bib)
            self.assertIn("% - missing: status=unresolved; quality=unresolved; reasons=unresolved", references_bib)
            self.assertEqual(references_bib.count("metadata_conflict"), 2)
            self.assertEqual(
                references_bib.count("Public metadata conflicts with caller-supplied metadata for: title."),
                0,
            )
            unresolved_summary = references_bib.split("% Yada unresolved/review summary:", maxsplit=1)[1]
            self.assertNotIn("wrong-doi", unresolved_summary)
        finally:
            for path in (source, bibtex):
                if path.exists():
                    os.remove(path)

    def test_bibliography_bibtex_quality_findings_are_reported_and_commented(self):
        source = Path(__file__).with_name("_bibliography_quality_sources.json")
        markdown = Path(__file__).with_name("_bibliography_quality_cleaned.md")
        bibtex = Path(__file__).with_name("_bibliography_quality.bib")
        source.write_text("[]", encoding="utf-8")
        entries = [
            {"title": "First Source"},
            {"title": "Second Source"},
            {"title": "Mojibake Source"},
            {"title": "Broken Source"},
        ]
        try:
            result = build_bibliography(
                entries,
                resolver=QualityResolver(),
                style="apa",
                source_path=source,
                markdown_output=markdown,
                bibtex_output=bibtex,
            )
            summary = result["bibtex_quality"]
            self.assertEqual(summary["status"], "needs_review")
            compact = compact_bibliography_summary(result, None)
            self.assertEqual(compact["bibtex_quality"]["status"], "needs_review")
            self.assertEqual(compact["bibtex_quality"]["finding_count"], 6)
            self.assertEqual(compact["bibtex_quality"]["affected_key_count"], 4)
            self.assertNotIn("findings", compact["bibtex_quality"])
            self.assertNotIn("findings_by_key", compact["bibtex_quality"])
            self.assertNotIn("affected_keys", compact["bibtex_quality"])
            self.assertEqual(compact["agent_summary"]["bibtex_quality_keys"], ["broken", "first", "mojibake", "second"])
            self.assertEqual(compact["agent_summary"]["attention_keys"], ["broken", "first", "mojibake", "second"])
            self.assertEqual(
                compact["agent_summary"]["review_reasons_by_key"],
                {
                    "broken": ["invalid BibTeX"],
                    "first": ["missing BibTeX field", "duplicate BibTeX key"],
                    "mojibake": ["encoding artifact"],
                    "second": ["duplicate BibTeX key"],
                },
            )
            self.assertNotIn("results", compact)
            self.assertIn("first", summary["findings_by_key"])
            self.assertIn("second", summary["findings_by_key"])
            self.assertIn("mojibake", summary["findings_by_key"])
            self.assertIn("broken", summary["findings_by_key"])
            codes = [finding["code"] for finding in summary["findings"]]
            self.assertIn("bibtex_duplicate_key", codes)
            self.assertIn("bibtex_missing_important_field", codes)
            self.assertIn("bibtex_mojibake_suspected", codes)
            self.assertIn("bibtex_structure_invalid", codes)
            mojibake_finding = next(finding for finding in summary["findings"] if finding["code"] == "bibtex_mojibake_suspected")
            self.assertEqual(mojibake_finding["field"], "title")
            self.assertTrue(mojibake_finding["details"]["marker"])
            missing_finding = next(
                finding
                for finding in summary["findings"]
                if finding["code"] == "bibtex_missing_important_field" and finding["key"] == "first"
            )
            self.assertEqual(missing_finding["entry_type"], "article")
            self.assertEqual(missing_finding["field"], "journal")

            references_bib = bibtex.read_text(encoding="utf-8")
            self.assertIn("% Yada review: BibTeX quality bibtex_duplicate_key", references_bib)
            self.assertIn("BibTeX quality bibtex_mojibake_suspected", references_bib)
            self.assertIn("BibTeX quality bibtex_structure_invalid", references_bib)
            self.assertIn("% Yada review: BibTeX quality summary:", references_bib)
        finally:
            for path in (source, markdown, bibtex):
                if path.exists():
                    os.remove(path)

    def test_bibliography_rejects_markdown_input(self):
        source = Path(__file__).with_name("_references_fixture.md")
        source.write_text(
            "# Literature\n\n### Zotero -- \"Zotero Quick Start Guide\" (2026)\n",
            encoding="utf-8",
        )
        error = io.StringIO()
        try:
            with self.assertRaises(SystemExit) as exc:
                with contextlib.redirect_stderr(error):
                    main(["--demo", "bibliography", str(source)])

            self.assertEqual(exc.exception.code, 2)
            self.assertIn("structured JSON or JSONL", error.getvalue())
        finally:
            if source.exists():
                os.remove(source)

    def test_doctor_reports_zotero_setup_status(self):
        output = io.StringIO()
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("YADA_TRANSLATION_SERVER_URL", None)
            with patch("yada.cli.translation_server_reachable", return_value=False) as probe:
                with contextlib.redirect_stdout(output):
                    code = main(["doctor"])

        payload = json.loads(output.getvalue())
        self.assertEqual(code, 2)
        probe.assert_called_once_with("http://127.0.0.1:1969")
        self.assertEqual(payload["status"], "needs_setup")
        self.assertIn("zotero_translation_server", payload)
        self.assertFalse(payload["zotero_translation_server"]["configured_default"])
        self.assertEqual(payload["zotero_translation_server"]["url_source"], "probe_default")
        self.assertIn("Strongly recommend", payload["recommendation"])
        self.assertIn("stop before resolving the full bibliography", payload["agent_action"])
        self.assertIn("setup", payload)

    def test_doctor_uses_translation_server_web_probe(self):
        output = io.StringIO()
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("YADA_TRANSLATION_SERVER_URL", None)
            with patch("yada.cli.translation_server_reachable", return_value=True) as probe:
                with contextlib.redirect_stdout(output):
                    code = main(["doctor"])

        payload = json.loads(output.getvalue())
        self.assertEqual(code, 0)
        probe.assert_called_once_with("http://127.0.0.1:1969")
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["zotero_translation_server"]["checked_url"], "http://127.0.0.1:1969/web")
        self.assertFalse(payload["zotero_translation_server"]["configured_default"])
        self.assertEqual(payload["zotero_translation_server"]["url_source"], "probe_default")
        self.assertIn("reachable at http://127.0.0.1:1969", payload["recommendation"])
        self.assertIn("not configured as the default", payload["recommendation"])
        self.assertIn("Pass --translation-server-url http://127.0.0.1:1969", payload["recommendation"])
        self.assertIn("YADA_TRANSLATION_SERVER_URL=http://127.0.0.1:1969", payload["recommendation"])
        self.assertNotIn("Strongly recommend configuring", payload["recommendation"])

    def test_doctor_reports_env_configured_translation_server_as_ready(self):
        output = io.StringIO()
        with patch.dict(os.environ, {"YADA_TRANSLATION_SERVER_URL": "http://127.0.0.1:1969"}, clear=False):
            with patch("yada.cli.translation_server_reachable", return_value=True) as probe:
                with contextlib.redirect_stdout(output):
                    code = main(["doctor"])

        payload = json.loads(output.getvalue())
        self.assertEqual(code, 0)
        probe.assert_called_once_with("http://127.0.0.1:1969")
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["zotero_translation_server"]["configured_url"], "http://127.0.0.1:1969")
        self.assertTrue(payload["zotero_translation_server"]["configured_default"])
        self.assertEqual(payload["zotero_translation_server"]["url_source"], "env")
        self.assertIn("reachable and configured via YADA_TRANSLATION_SERVER_URL", payload["recommendation"])
        self.assertIn("Yada is ready", payload["recommendation"])
        self.assertNotIn("Strongly recommend configuring", payload["recommendation"])

    def test_doctor_reports_explicit_url_as_reachable_but_not_default(self):
        output = io.StringIO()
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("YADA_TRANSLATION_SERVER_URL", None)
            with patch("yada.cli.translation_server_reachable", return_value=True) as probe:
                with contextlib.redirect_stdout(output):
                    code = main(["doctor", "--translation-server-url", "http://127.0.0.1:1969"])

        payload = json.loads(output.getvalue())
        self.assertEqual(code, 0)
        probe.assert_called_once_with("http://127.0.0.1:1969")
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["zotero_translation_server"]["configured_url"], "http://127.0.0.1:1969")
        self.assertFalse(payload["zotero_translation_server"]["configured_default"])
        self.assertEqual(payload["zotero_translation_server"]["url_source"], "explicit")
        self.assertIn("through an explicit URL", payload["recommendation"])
        self.assertIn("not configured as the default", payload["recommendation"])
        self.assertIn("Pass --translation-server-url http://127.0.0.1:1969", payload["recommendation"])
        self.assertIn("YADA_TRANSLATION_SERVER_URL=http://127.0.0.1:1969", payload["recommendation"])
        self.assertNotIn("Strongly recommend configuring", payload["recommendation"])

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


class ReviewResolver:
    mode = "review-test"

    def resolve(self, source, *, style):
        if source.title == "Supplied Source":
            return {
                "status": "resolved",
                "mode": self.mode,
                "style": style,
                "metadata_provider": "Supplied metadata",
                "input": {"title": source.title},
                "citation_key": "supplied",
                "title": source.title,
                "authors": ["A. Author"],
                "year": "2024",
                "bibtex": "@misc{supplied,\n  title={Supplied Source}\n}",
                "formatted_bibliography_entry": "Author, A. (2024). Supplied Source.",
            }
        if source.title == "Partial Source":
            return {
                "status": "resolved",
                "mode": self.mode,
                "style": style,
                "metadata_provider": "Direct metadata",
                "input": {"title": source.title},
                "citation_key": "partial",
                "title": source.title,
                "authors": [],
                "year": None,
                "warnings": ["Zotero translation-server is not configured."],
                "warning_details": [
                    {
                        "code": "zotero_translation_server_not_configured",
                        "message": "Zotero translation-server is not configured.",
                        "suggested_actions": ["Run Yada doctor."],
                    }
                ],
                "bibtex": "@misc{partial,\n  title={Partial Source}\n}",
                "formatted_bibliography_entry": "Partial Source.",
            }
        if source.title == "Strong Source":
            return {
                "status": "resolved",
                "mode": self.mode,
                "style": style,
                "metadata_provider": "Crossref",
                "input": {"title": source.title},
                "citation_key": "strong",
                "title": source.title,
                "authors": ["S. Scholar"],
                "year": "2025",
                "bibtex": "@article{strong,\n  author={Scholar, S.},\n  title={Strong Source},\n  journal={Journal of Strong Tests},\n  year={2025}\n}",
                "formatted_bibliography_entry": "Scholar, S. (2025). Strong Source.",
            }
        return {
            "status": "unresolved",
            "mode": self.mode,
            "style": style,
            "input": {"title": source.title},
            "message": "No reliable metadata found.",
        }


class PriorityReviewResolver:
    mode = "priority-review-test"

    def resolve(self, source, *, style):
        base = {
            "status": "resolved",
            "mode": self.mode,
            "style": style,
            "metadata_provider": "Crossref",
            "input": {"title": source.title},
            "title": source.title,
            "authors": ["P. Author"],
            "year": "2026",
            "formatted_bibliography_entry": f"Author, P. (2026). {source.title}.",
        }
        if source.title == "Missing Source":
            return {
                "status": "unresolved",
                "mode": self.mode,
                "style": style,
                "input": {"title": source.title},
                "message": "No reliable metadata found.",
            }
        if source.title == "Wrong DOI Source":
            return {
                **base,
                "citation_key": "wrong-doi",
                "warnings": [
                    "Public metadata conflicts with caller-supplied metadata for: title.",
                    "Filled missing public metadata fields from caller-supplied input: container.",
                ],
                "warning_details": [
                    {
                        "code": "supplied_metadata_field_fill",
                        "message": "Filled missing public metadata fields from caller-supplied input: container.",
                        "suggested_actions": ["Verify supplied fields."],
                    },
                    {
                        "code": "metadata_conflict",
                        "message": "Public metadata conflicts with caller-supplied metadata for: title.",
                        "suggested_actions": ["Verify that the DOI and title describe the same work."],
                    },
                ],
                "bibtex": "@article{wrong-doi,\n  author={Author, P.},\n  title={Wrong DOI Source},\n  journal={Journal of Priority Tests},\n  year={2026}\n}",
            }
        return {
            **base,
            "citation_key": "routine",
            "warnings": ["Filled missing public metadata fields from caller-supplied input: container."],
            "warning_details": [
                {
                    "code": "supplied_metadata_field_fill",
                    "message": "Filled missing public metadata fields from caller-supplied input: container.",
                    "suggested_actions": ["Verify supplied fields."],
                }
            ],
            "bibtex": "@article{routine,\n  author={Author, P.},\n  title={Routine Source},\n  journal={Journal of Priority Tests},\n  year={2026}\n}",
        }


class QualityResolver:
    mode = "quality-test"

    def resolve(self, source, *, style):
        base = {
            "status": "resolved",
            "mode": self.mode,
            "style": style,
            "metadata_provider": "Crossref",
            "input": {"title": source.title},
            "title": source.title,
            "authors": ["Q. Author"],
            "year": "2026",
            "formatted_bibliography_entry": f"Author, Q. (2026). {source.title}.",
        }
        if source.title == "First Source":
            return {
                **base,
                "citation_key": "first",
                "bibtex": "@article{duplicateKey,\n  author={Author, Q.},\n  title={First Source},\n  year={2026}\n}",
            }
        if source.title == "Second Source":
            return {
                **base,
                "citation_key": "second",
                "bibtex": "@article{duplicateKey,\n  author={Author, Q.},\n  title={Second Source},\n  journal={Journal of Tests},\n  year={2026}\n}",
            }
        if source.title == "Mojibake Source":
            return {
                **base,
                "citation_key": "mojibake",
                "bibtex": "@misc{mojibake,\n  title={Fran\u00c3\u00a7ois and metadata},\n  year={2026}\n}",
            }
        return {
            **base,
            "citation_key": "broken",
            "bibtex": "@misc{broken,\n  title={Broken Source,\n  year={2026}\n}",
        }


if __name__ == "__main__":
    unittest.main()
