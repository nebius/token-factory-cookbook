"""Offline tests only, including a simulated Token Factory response."""

import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

import pymupdf

from custom import render_page, run


class Checks(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name).resolve()
        self.use(patch.object(run, "RUNS", self.folder))
        self.http = self.use(patch.object(run.http.client, "HTTPSConnection"))
        self.connection = self.http.return_value
        self.response = self.connection.getresponse.return_value
        self.response.status = 200

    def use(self, manager):
        self.addCleanup(manager.stop)
        return manager.start()

    def cli(self, *args):
        with (
            patch.object(sys, "argv", ["run.py", *args]),
            redirect_stdout(io.StringIO()) as stdout,
            redirect_stderr(io.StringIO()),
        ):
            run.main()
        return stdout.getvalue()

    def test_demo_then_replay(self):
        self.cli("--demo")
        path = next(self.folder.glob("demo-*"))
        scores = (path / "summary.json").read_text()
        result = json.loads(scores)["offline-fixture"]
        self.assertEqual(result["whole_case_pct"], 33.33)
        self.assertEqual(result["field_accuracy_pct"], 55.56)
        self.assertEqual(result["field_pct"]["invoice_id"], 66.67)
        self.assertEqual(result["outcomes"], {"ok": 1, "truncated": 1, "mismatch": 1})
        self.assertEqual(result["median_attempt_seconds"], 0.5)
        self.assertAlmostEqual(result["cost_usd"], 0.00024)
        second = json.loads(scores)["offline-fixture-b"]
        self.assertEqual(second["whole_case_pct"], 66.67)
        self.assertEqual(second["field_accuracy_pct"], 88.89)
        self.assertAlmostEqual(second["cost_usd"], 0.00042)
        self.assertAlmostEqual(second["cost_per_passing_case_usd"], 0.00021)
        self.cli("--rescore", str(path))
        self.assertEqual(next(path.glob("rescore-*/summary.json")).read_text(), scores)
        self.http.assert_not_called()

    def test_dry_by_default_and_key_required(self):
        with patch.dict(os.environ, {"NEBIUS_API_KEY": ""}):
            output = self.cli("--model", "a", "--model", "b", "--limit", "2")
            self.assertIn("4 attempts", output)
            self.assertIn("4,096 completion tokens", output)
            self.assertIn("Dry run", output)
            with self.assertRaises(SystemExit):
                self.cli("--execute", "--model", "test")
            with self.assertRaises(SystemExit):
                self.cli("--exec", "--model", "test")
        self.http.assert_not_called()
        self.assertFalse(list(self.folder.iterdir()))

    def test_field_types_and_missing_keys(self):
        for answer, status in [
            ('{"a":null}', "ok"),
            ("{}", "mismatch"),
            ('{"a":"null"}', "mismatch"),
            ('{"a":null,"b":1}', "mismatch"),
            ('{"a":1,"a":null}', "invalid_output"),
            ('```json\n{"a":null}\n```', "invalid_output"),
        ]:
            result = run.score(
                {
                    "model": "x",
                    "id": "one",
                    "status": "ok",
                    "expected": {"a": None},
                    "content": answer,
                }
            )
            self.assertEqual(result["result"], status)

    def test_simulated_http(self):
        self.response.read.return_value = json.dumps(
            {
                "choices": [{"finish_reason": "stop", "message": {"content": run.DEMO["digits"]}}],
                "usage": {"prompt_tokens": 11, "completion_tokens": 20, "total_tokens": 31},
            }
        )
        with patch.dict(os.environ, {"NEBIUS_API_KEY": "fixture"}):
            self.cli("--execute", "--model", "m", "--limit", "1")
        self.http.assert_called_once_with("api.tokenfactory.nebius.com", timeout=90)
        method, path, body, headers = self.connection.request.call_args.args
        self.assertEqual((method, path), ("POST", "/v1/chat/completions"))
        self.assertEqual(headers["Authorization"], "Bearer fixture")
        self.assertNotIn("expected", body)
        self.assertEqual(json.loads(body)["max_tokens"], 1024)
        result = json.loads(next(self.folder.glob("custom-*/summary.json")).read_text())["m"]
        self.assertEqual(result["whole_case_pct"], 100)
        self.assertEqual(result["reported_total_tokens"], 31)
        self.assertIsNone(result["cost_usd"])

    def test_private_pdf_with_simulated_inference(self):
        pdf = self.folder / "input.pdf"
        with pymupdf.open() as doc:
            doc.new_page(width=144, height=144).insert_text((10, 20), "Due amount")
            doc.save(pdf)
        with patch.object(render_page, "ROOT", self.folder):
            render_page.render(pdf, 1, self.folder / "private/page.png")
        cases = self.folder / "private/cases.jsonl"
        cases.write_text('{"id":"case-id","image":"page.png","expected":{"total":"49.52"}}')
        prices = self.folder / "private/prices.json"
        prices.write_text('{"a":{"input":1,"output":2},"b":{"input":3,"output":4}}')
        args = ["--model", "a", "--model", "b", "--cases", str(cases), "--prices", str(prices)]
        self.cli(*args)
        self.http.assert_not_called()
        self.response.read.return_value = json.dumps(
            {
                "choices": [{"finish_reason": "stop", "message": {"content": '{"total":"49.52"}'}}],
                "usage": {"prompt_tokens": 100, "completion_tokens": 10},
            }
        )
        with patch.dict(os.environ, {"NEBIUS_API_KEY": "dummy-credential"}):
            stdout = self.cli(*args, "--execute")
        self.assertEqual(self.http.call_count, 2)
        body = self.connection.request.call_args.args[2]
        self.assertIn("data:image/png;base64,", body)
        for private in ["dummy-credential", "case-id", "49.52", "page.png", str(self.folder)]:
            self.assertNotIn(private, body)
            self.assertNotIn(private, stdout)
        result = json.loads(next(self.folder.glob("custom-*/summary.json")).read_text())
        self.assertAlmostEqual(result["a"]["cost_usd"], 0.00012)
        self.assertAlmostEqual(result["b"]["cost_usd"], 0.00034)

    def test_unknown_and_partial_usage(self):
        rates = {"input": 2, "output": 3, "cached_input": 1}
        usage = {
            "prompt_tokens": 100,
            "completion_tokens": 15,
            "prompt_tokens_details": {"cached_tokens": 50},
        }
        for incomplete in [
            None,
            {},
            {"total_tokens": 5},
            {"prompt_tokens": 1},
            dict(usage, completion_tokens=-1),
            dict(usage, total_tokens=21),
        ]:
            result = run.spending([{"usage": usage}, {"usage": incomplete}], rates, 1)
            self.assertEqual(result["attempts_with_usage"], 1)
            self.assertIsNone(result["cost_usd"])
            self.assertIsNone(result["cost_per_passing_case_usd"])
        result = run.spending([{"usage": usage}], rates, 0)
        self.assertAlmostEqual(result["cost_usd"], 0.000195)
        self.assertIsNone(result["cost_per_passing_case_usd"])

    def test_invalid_rates_fail_before_inference(self):
        path = self.folder / "prices.json"
        for bad in [{}, {"input": 1}, {"input": True, "output": 3}, {"input": 1, "output": -2}]:
            path.write_text(json.dumps({"a": bad}))
            with self.assertRaises(ValueError):
                self.cli("--execute", "--model", "a", "--prices", str(path))
        self.http.assert_not_called()

    def test_access_denied_stops_without_retry_or_summary(self):
        for status in (400, 401, 402, 403, 404):
            self.http.reset_mock()
            self.response.status = status
            with patch.dict(os.environ, {"NEBIUS_API_KEY": "fixture"}), self.assertRaises(SystemExit):
                self.cli("--execute", "--model", "a", "--model", "b")
            self.http.assert_called_once()
            self.assertFalse(list(self.folder.glob("custom-*/summary.json")))

    def test_failure_handling(self):
        self.response.status = 302
        self.assertEqual(run.call({}, "fixture", 1)["status"], "http_302")
        self.connection.request.side_effect = TimeoutError
        self.assertEqual(run.call({}, "fixture", 1)["status"], "timeout")

    def test_image_input(self):
        path = self.folder / "cases.jsonl"
        (self.folder / "x.png").write_bytes(b"\x89PNG\r\n\x1a\n")
        row = {"id": "p1", "image": "x.png", "expected": {"total": "secret"}}
        path.write_text(json.dumps(row))
        body = run.payload(run.load_cases(path, None)[0], "m", "request", 8)
        self.assertNotIn("secret", json.dumps(body))
        self.assertIn("data:image/png;base64", json.dumps(body))
        path.write_text(json.dumps(dict(row, image="../x.png")))
        with self.assertRaises(ValueError):
            run.load_cases(path, None)


if __name__ == "__main__":
    unittest.main()
