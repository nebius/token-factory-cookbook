"""Verify the offline comparison without running any model or accessing a repository."""

import json
import tempfile
import unittest
from pathlib import Path

from cases import cases
import report


class TestReport(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = report.read_rows(Path(__file__).with_name("recorded.csv"))
        cls.items = {
            row["id"]: report.example(row, case)
            for row, case in zip(cls.rows, cases("reserve"))
        }

    def test_saved_decisions_match_the_checker(self):
        self.assertEqual(len(self.rows), 30)
        self.assertEqual([sum(r["label"] == label for r in self.rows) for label in "ABCDE"],
                         [12, 4, 4, 4, 6])
        scores = report.summarize(self.rows)
        self.assertEqual([s["hits"] for s in scores], [30, 30, 12, 30])
        self.assertEqual([s["false_approvals"] for s in scores], [0, 0, 18, 0])

    def test_vote_and_correction(self):
        item = self.items["204"]
        self.assertEqual(item["label"], "B")
        self.assertEqual((item["sent"], item["expected"]), ("€1.80", "€180.00"))
        self.assertEqual(item["fix"], "amount=record.cents")
        self.assertEqual(self.items["205"]["label"], "E")
        self.assertEqual(self.items["206"]["label"], "A")
        for item in self.items.values():
            self.assertEqual("fix" in item, item["label"] in "BCD")

    def test_mismatch_requires_the_correct_field(self):
        row = dict(self.rows[3], tuned="C")
        result = report.summarize([row])[-1]
        self.assertEqual(result["hits"], 0)
        self.assertEqual(result["false_approvals"], 0)

    def test_local_report_contains_only_public_decisions_and_examples(self):
        page = report.render(self.rows)
        raw = page.split('<script id="data" type="application/json">')[1].split("</script>")[0]
        data = json.loads(raw)
        self.assertEqual(data["start"], "204")
        self.assertEqual(len(data["prs"]), 30)
        self.assertIn("default-src 'none'", page)
        self.assertNotIn("https://", page)
        self.assertNotIn("api_key", page.lower())
        self.assertNotIn("operation_uuid", page)
        self.assertNotIn("cost_usd", page)

    def test_modified_data_cannot_reuse_recorded_timings(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "recorded.csv"
            path.write_text("id,label,astra,fable,stock,tuned\n204,B,A,A,A,A\n")
            with self.assertRaises(ValueError):
                report.read_rows(path)


if __name__ == "__main__":
    unittest.main()
