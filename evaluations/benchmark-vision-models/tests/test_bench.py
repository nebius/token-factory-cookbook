"""Round-trip a generated PDF through the real scorer without internet or credentials."""

import csv
import io
import json
import os
import unittest
from contextlib import redirect_stdout
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import pymupdf

import bench
import inputs
from custom import render_page, run

PILOT = ["run", "--name", "pilot", "--page", "forms-05", "--model", "demo/v"]


def cli(*args):
    with patch("sys.argv", ["bench.py", *args]), redirect_stdout(io.StringIO()) as out:
        value = bench.main()
    return value, out.getvalue()


class StudyTest(unittest.TestCase):
    def test_replay_denominator_and_failed_pages(self):
        rows = bench.recorded()
        self.assertEqual(len(rows), 715)
        self.assertEqual(sum(r["completion"] == "ok" for r in rows), 637)
        kimi = [r for r in rows if r["model"] == "moonshotai/Kimi-K3.1-Pro"]
        self.assertEqual(bench.aggregate(kimi)["charts"], (99 + 100 + 100) / 5)
        summary, out = cli("replay", "--model", kimi[0]["model"], "--page", "forms-05")
        self.assertIn("73.62", out)
        self.assertNotIn("overall", summary[0])

    def test_tampered_score_fails(self):
        rows = bench.csv_rows("recorded.csv")
        rows[0]["score"] = "1.23"
        summaries = bench.csv_rows("overview.csv")
        with (
            patch.object(bench, "csv_rows", side_effect=[rows, summaries]),
            self.assertRaisesRegex(ValueError, "aggregates"),
        ):
            bench.recorded()

    def test_filtered_replay_shows_every_page(self):
        _, output = cli("replay", "--page", "forms-05", "--page", "layout-01")
        self.assertEqual(output.count(" credit "), 22)

    def test_preview_no_key_or_network(self):
        with (
            patch.object(bench, "RUNS", Path(self.enterContext(TemporaryDirectory()))),
            patch.object(bench, "call") as call,
            patch.object(bench.models, "get") as get,
            patch.object(inputs, "urlopen") as fetch,
            patch.object(os, "getenv") as env,
        ):
            self.assertIn("Dry run", cli(*PILOT)[1])
            for mock in (call, get, fetch, env):
                mock.assert_not_called()

    def test_layout_only_uses_box_prompt(self):
        with patch.object(inputs, "image", return_value=b"image"):
            for i, slug in enumerate(("forms-05", "layout-01")):
                body = inputs.request("demo/v", slug)
                self.assertEqual(
                    body["messages"][0]["content"], inputs.PROMPTS[i]["SYSTEM_PROMPT"]
                )
                self.assertEqual(body["max_tokens"], 12288)


class RoundTripTest(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.runs = root / "runs" / "parsebench"
        self.cache = self.runs / "_reference"
        self.enterContext(patch.object(bench, "RUNS", self.runs))
        self.enterContext(patch.object(inputs, "CACHE", self.cache))
        self.enterContext(patch.object(render_page, "ROOT", root))
        self.enterContext(patch.dict(os.environ, NEBIUS_API_KEY="test-only"))
        self.catalog = self.enterContext(
            patch.object(bench.models, "get", return_value={"data": [{"id": "demo/v"}]})
        )
        self.call = self.enterContext(patch.object(bench, "call"))
        rule = {
            "id": "inv",
            "type": "form_field",
            "page": 1,
            "label": "Invoice ID",
            "value": "00421",
            "value_type": "text",
        }
        with pymupdf.open() as doc:
            doc.new_page(width=200, height=100).insert_text(
                (25, 45), "Invoice ID: 00421"
            )
            pdf = doc.tobytes()
        files = {"pdf": pdf, "test.json": json.dumps({"test_rules": [rule]}).encode()}
        (root / "sample.pdf").write_bytes(pdf)
        image = root / "private" / "sample.png"
        size = render_page.render(root / "sample.pdf", 1, image)
        hashes = {k: sha256(v).hexdigest() for k, v in files.items()}
        hashes.update(image=sha256(image.read_bytes()).hexdigest(), image_px=size)
        page = dict(inputs.PAGES["forms-05"], source_id="fake", hashes=hashes)
        self.enterContext(patch.dict(inputs.PAGES, {"forms-05": page}))
        self.fetch = self.enterContext(
            patch.object(
                inputs,
                "urlopen",
                side_effect=[io.BytesIO(data) for data in files.values()],
            )
        )
        cli("prepare", "--page", "forms-05")

    def test_cache_and_offline_regrade(self):
        cli("prepare", "--page", "forms-05")
        self.assertEqual(self.fetch.call_count, 2)
        self.call.return_value = {"status": "ok", "content": "Invoice ID: 00421"}
        cli(*PILOT, "--execute")
        folder = self.runs / "pilot"
        saved = (folder / "pages.csv").read_bytes()
        with (folder / "pages.csv").open() as f:
            row = next(csv.DictReader(f))
        self.assertEqual(float(row["score"]), 100)
        self.assertNotIn(b"test-only", saved)
        summary, _ = cli("score", "--name", "pilot")
        self.assertIsNone(summary[0]["estimated_usd"])
        self.assertEqual(saved, (folder / "pages.csv").read_bytes())
        with self.assertRaisesRegex(ValueError, "fresh"):
            cli(*PILOT, "--execute")
        self.catalog.assert_called_once()
        self.call.assert_called_once()

    def test_posted_request_and_price_match_receipt(self):
        self.call.side_effect = run.call
        prices = self.runs / "prices.json"
        prices.write_text('{"demo/v":{"input":1,"output":2}}')
        reply = {
            "choices": [
                {"finish_reason": "stop", "message": {"content": "Invoice ID: 00421"}}
            ],
            "usage": {"prompt_tokens": 100, "completion_tokens": 10},
        }
        with patch("http.client.HTTPSConnection") as transport:
            conn = transport.return_value
            response = conn.getresponse.return_value
            response.status = 200
            response.read.return_value = json.dumps(reply)
            cli(*PILOT, "--execute", "--prices", str(prices))
        conn.request.assert_called_once()
        method, route, body, headers = conn.request.call_args.args
        self.assertEqual((method, route), ("POST", "/v1/chat/completions"))
        self.assertEqual(headers["Authorization"], "Bearer test-only")
        self.assertNotIn("00421", body)
        receipt = json.loads((self.runs / "pilot" / "0-forms-05.json").read_bytes())
        self.assertEqual(receipt["request_sha256"], sha256(body.encode()).hexdigest())
        summary, _ = cli("score", "--name", "pilot")
        self.assertAlmostEqual(summary[0]["estimated_usd"], 0.00012)

    def test_incomplete_reply_gets_zero_credit_even_with_correct_text(self):
        self.call.return_value = {"status": "truncated", "content": "Invoice ID: 00421"}
        cli(*PILOT, "--execute")
        with (self.runs / "pilot" / "pages.csv").open() as f:
            row = next(csv.DictReader(f))
        self.assertEqual(
            (row["completion"], row["score"], row["strict_credit"]),
            ("truncated", "", "0"),
        )
        self.call.assert_called_once()

    def test_corrupt_image_stops_before_billing(self):
        (self.cache / "forms-05.png").write_bytes(b"broken")
        with self.assertRaisesRegex(ValueError, "Hash mismatch"):
            cli(*PILOT, "--execute")
        self.call.assert_not_called()

    def test_unknown_endpoint_stops_before_billing(self):
        with self.assertRaisesRegex(ValueError, "unavailable"):
            cli(*PILOT, "--model", "demo/missing", "--execute")
        self.call.assert_not_called()
