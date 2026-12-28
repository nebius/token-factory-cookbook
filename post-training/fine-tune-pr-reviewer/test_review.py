"""No model calls. Exercise the decision rules, resource accounting and local Git path."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stdout
from dataclasses import replace
import io
import os
import unittest
from unittest.mock import patch

import fixture
import frontier
import review
from cases import SUPPLIERS, VARS
from field_checks import aggregate, checks, field_dataset
from story import run_story


class Recipe(unittest.TestCase):
    def setUp(self):
        self.items = review.suite()

    def test_disjoint_examples(self):
        train = dict(field_dataset("train"))
        valid = dict(field_dataset("valid"))
        test = {q for c in self.items.values() for q in checks(c.prompt())}
        self.assertEqual([len(train), len(valid), len(test)], [3456, 480, 90])
        self.assertTrue(train.keys().isdisjoint(valid))
        self.assertTrue(test.isdisjoint(train))
        self.assertTrue(test.isdisjoint(valid))
        for pool in (SUPPLIERS, VARS):
            self.assertTrue(set(pool["reserve"]).isdisjoint(pool["train"] + pool["valid"]))

    def test_three_way_decisions(self):
        self.assertEqual(aggregate("AAA"), "A")
        self.assertEqual(aggregate("BAA"), "B")
        self.assertEqual(aggregate("ABA"), "C")
        self.assertEqual(aggregate("AAB"), "D")
        for ambiguous in ("A", "AAX", "EEE", "ABB", "BEA"):
            self.assertEqual(aggregate(ambiguous), "E")
        self.assertEqual(review.metrics([dict(label="B", stock="C")], "stock")["correct"], 0)

    def test_one_call_per_field_batch(self):
        questions = []

        class Client:
            def predict(self, batch):
                questions.extend(batch)
                return dict(text="BAA", meter=dict(cpu_seconds=3600, peak_kib=1048576, wall_seconds=3600))

        r = review.ask("tuned", self.items["204"].prompt(), {"tuned": Client()}, (0.5, 0.1), 0.2)
        self.assertEqual(r["verdict"], "B")
        self.assertAlmostEqual(r["cost_usd"], 0.4)
        self.assertEqual(len(questions), 3)
        self.assertIn("amount=record.euros", questions[0])
        self.assertIn("amount uses euro cents", questions[0])
        self.assertNotIn("record.cents", questions[0])

    def test_settings_do_not_leak(self):
        import sandbox
        import train
        from unittest.mock import patch

        marker = "bad" + chr(10) + "test-marker"
        with patch.dict(os.environ, {"NEBIUS_API_KEY": marker, "NEBIUS_AI_PROJECT": "demo"}):
            with self.assertRaises(ValueError) as ex:
                sandbox.connect()
            self.assertNotIn("test-marker", str(ex.exception))
            with self.assertRaises(ValueError) as ex:
                train.request("models")
            self.assertNotIn("test-marker", str(ex.exception))

    def test_closed_book_and_verdict(self):
        msg = self.items["202"].prompt()
        with patch.object(
            frontier, "predict", return_value=dict(text="E", elapsed_s=0.3, cost_usd=0.01)
        ) as cli:
            response = review.ask("astra", msg, {}, (), 0)
            self.assertEqual(response["verdict"], "E")
            sent = cli.call_args.args[1]
            self.assertTrue(sent.endswith(msg))
            self.assertIn("Do not use tools", sent)
        import json

        calls = [
            {"type": "thread.started"},
            {"type": "turn.started"},
            {"type": "item.started", "item": {"type": "tool_call"}},
        ]
        with self.assertRaises(frontier.FrontierError):
            frontier._astra("\n".join(map(json.dumps, calls)), "")

    def test_budget(self):
        with patch.object(review, "ask", return_value=review.checked("A", 0.4, 1.25)) as call:
            with ThreadPoolExecutor(4) as pool:
                panel = review.Panel(review.NAMES, {}, (), pool)
                panel.review(self.items["204"].prompt())
                with self.assertRaises(RuntimeError):
                    panel.review(self.items["205"].prompt())
                self.assertEqual(call.call_count, 4)
        for args in [("approve", 0.01, 1), ("B", 0.01, -1), ("A", 0.1, float("nan"))]:
            with self.assertRaises(ValueError):
                review.checked(*args)
        with patch.dict(os.environ, {"CPU_USD_PER_HOUR": "0"}):
            with self.assertRaises(ValueError):
                review.rates()

    def test_connection_notice_requires_complete_turn(self):
        import json

        events = [
            {"type": "thread.started"},
            {"type": "turn.started"},
            {"type": "error", "message": "Reconnecting... 1/5"},
            {"type": "item.completed", "item": {"type": "agent_message", "text": "B"}},
            {"type": "turn.completed", "usage": {"output_tokens": 2}},
        ]

        def run():
            with redirect_stdout(io.StringIO()):
                return frontier._astra("\n".join(json.dumps(e) for e in events), "")

        self.assertEqual(run()[0], "B")
        events[2]["message"] = "provider error"
        with self.assertRaises(frontier.FrontierError):
            run()
        events[2]["message"] = "Reconnecting... 1/5"
        events.pop()
        with self.assertRaises(frontier.FrontierError):
            run()

    def test_tool_outputs(self):
        with self.assertRaises(frontier.FrontierError):
            frontier._fable('{"modelUsage":{"other":{}}}')
        with self.assertRaises(frontier.FrontierError):
            frontier._meter("astra", {})
        usage = dict(
            input_tokens=1000, cached_input_tokens=100, cache_write_input_tokens=100, output_tokens=5
        )
        value = frontier._meter("astra", usage)
        self.assertAlmostEqual(value["cost_usd"], (800 * 8 + 100 * 0.4 + 100 * 10 + 5 * 40) / 1e6)

    def test_two_separate_commits(self):
        prompts = []

        def fake(prompt):
            prompts.append(prompt)
            return {"tuned": "B" if "amount=record.euros" in prompt else "A"}

        case = self.items["204"]
        log = io.StringIO()
        with redirect_stdout(log):
            results = run_story(case, fake, merge=True)
        self.assertEqual(prompts, [case.prompt(), replace(case, actual=case.profile).prompt()])
        self.assertEqual([r["label"] for r in results], ["B", "A"])
        self.assertIn("Temporary main advanced", log.getvalue())

    def test_rejected_correction_cannot_merge(self):
        with redirect_stdout(io.StringIO()), patch.object(fixture, "_fast_forward") as advance:
            run_story(self.items["204"], lambda _: {"tuned": "B"}, merge=True)
            advance.assert_not_called()

    def test_human_referral(self):
        self.assertEqual(self.items["205"].label(), "E")
        self.assertEqual(self.items["206"].label(), "A")
        result = fixture.verify_fixture(self.items["205"], lambda _: "A", merge=True)
        self.assertEqual(result["status"], "HUMAN REVIEW")
        self.assertFalse(result["merged"])


if __name__ == "__main__":
    unittest.main()
