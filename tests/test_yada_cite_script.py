import contextlib
import importlib.util
import io
import json
import unittest
from pathlib import Path


SCRIPT_PATH = Path(__file__).resolve().parents[1] / "skills" / "yada" / "scripts" / "yada_cite.py"
SPEC = importlib.util.spec_from_file_location("yada_cite_script", SCRIPT_PATH)
yada_cite = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(yada_cite)


class YadaCiteScriptTest(unittest.TestCase):
    def test_launcher_routes_to_package_cli(self):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = yada_cite.main(["--demo", "cite", "--doi", "10.1103/physrevlett.24.156"])

        payload = json.loads(output.getvalue())
        self.assertEqual(code, 0)
        self.assertEqual(payload["status"], "resolved")
        self.assertIn("Ashkin", payload["formatted_bibliography_entry"])

    def test_launcher_batch_output_writes_full_json_and_prints_summary(self):
        batch = Path(__file__).with_name("_script_batch_output_fixture.json")
        output_path = Path(__file__).with_name("_script_batch_output_result.json")
        batch.write_text(json.dumps({"items": ["not an object"]}), encoding="utf-8")
        output = io.StringIO()
        try:
            with contextlib.redirect_stdout(output):
                code = yada_cite.main(["batch", str(batch), "--output", str(output_path)])

            summary = json.loads(output.getvalue())
            full = json.loads(output_path.read_text(encoding="utf-8"))
        finally:
            batch.unlink(missing_ok=True)
            output_path.unlink(missing_ok=True)

        self.assertEqual(code, 0)
        self.assertEqual(summary["output"], str(output_path))
        self.assertNotIn("results", summary)
        self.assertEqual(full["status"], "completed")
        self.assertEqual(full["needs_review"][0]["reasons"], ["invalid"])


if __name__ == "__main__":
    unittest.main()
