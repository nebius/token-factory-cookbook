"""Offline checks only. No external clients, credentials or model calls."""

import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import compare
import frontier
import report


class Comparison(unittest.TestCase):
    def test_recorded_predictions_and_selected_tag(self):
        rows = report.read_rows(Path(__file__).with_name("recorded.csv"))
        self.assertEqual([compare.score(rows, k) for k in report.READERS], [97, 92, 9, 150])
        selection = compare.batches(rows, "tag")
        for name, expected in zip(["label", *report.READERS], ["BCN", "SKW", "BKV", "JJJ", "BCN"]):
            self.assertEqual("".join(group[0][name] for group in selection), expected)
        html = report.render(rows)
        self.assertIn("BCN", html)
        self.assertNotIn("https://", html)
        self.assertEqual([len(b) for b in compare.batches(rows, "all")], [40]*4)
        self.assertEqual([len(b) for b in compare.batches(rows, "ten")], [1]*10)

    def test_tampered_inputs_and_tampered_recording(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "recorded.csv"
            path.write_text("broken")
            with self.assertRaises(ValueError):
                report.read_rows(path)
        with patch.object(Path, "read_bytes", return_value=b"other content"):
            with self.assertRaises(ValueError):
                compare.load_public("prompt.txt")

    def test_no_answer_or_route_sent_to_cli(self):
        scans = [{"id":"B019", "x":[2]*16, "label":"Z", "airport":"BCN"}]
        rows = compare.blind(scans)
        self.assertEqual(set(rows[0]), {"id","x"})
        with patch.object(frontier, "predict", return_value={
            "text":"B019 K", "elapsed_s":1, "cost_usd":.01
        }) as call:
            result = compare.run_batch("astra", rows, "header\n", {}, [], 0)
            self.assertEqual(result[0], {"B019":"K"})
            call.assert_called_once_with("astra", "header\nB019" + ",2"*16 + "\n")

    def test_missing_duplicate_or_extra_answers(self):
        for text in ("A001 A\nA001 A", "", "A001 A\nB002 B", "A001 No", "wrong"):
            with self.assertRaises(ValueError):
                compare.parse(text, ["A001"])

    def test_budget_and_meter(self):
        stats = {k: compare.Stats() for k in report.READERS}
        for k in stats:
            self.assertFalse(compare.at_limit(stats))
            stats[k].add(({"A001":"B"}, .2, 1.25))
        self.assertTrue(compare.at_limit(stats))
        with self.assertRaises(ValueError):
            stats["astra"].add(({"A001":"B"}, .3, .05))
        meter = dict(cpu_seconds=3600, wall_seconds=1800, peak_kib=2 * 1048576)
        self.assertAlmostEqual(compare.compute_usd(meter, (.8, .2)), 1)
        with patch.dict("os.environ", {"CPU_USD_PER_HOUR":"nan"}):
            with self.assertRaises(ValueError):
                compare.prices()

    def test_usage_and_wrong_model(self):
        v = frontier._meter("astra", dict(input_tokens=1000, cached_input_tokens=100,
                                           cache_write_input_tokens=100, output_tokens=5))
        self.assertAlmostEqual(v["cost_usd"], (800*8 + 100*.4 + 100*10 + 5*40)/1e6)
        with self.assertRaises(frontier.FrontierError):
            frontier._meter("astra", {})
        with self.assertRaises(frontier.FrontierError):
            frontier._fable(json.dumps({"modelUsage":{"other":{}}}))


if __name__ == "__main__":
    unittest.main()
