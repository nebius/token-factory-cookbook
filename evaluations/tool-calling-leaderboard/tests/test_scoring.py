"""Scorer checks on a three-tool catalogue. No key, no network, no dataset."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from eval import is_correct  # noqa: E402
from scoring import Scorer, values_match  # noqa: E402


def tool(name: str, properties: dict, required: list[str]) -> dict:
    return {
        "type": "function",
        "function": {
            "name": name,
            "parameters": {"type": "object", "properties": properties, "required": required},
        },
    }


TOOLS = [
    tool("set_alarm", {"time": {"type": "string"}, "label": {"type": "string"}}, ["time"]),
    tool("set_volume", {"level": {"type": "integer"}, "stream": {"type": "string", "default": "media"}}, ["level"]),
    tool("start_stopwatch", {}, []),
]
KINDS = {
    "set_alarm": {"time": "time", "label": "text"},
    "set_volume": {"level": "int", "stream": "enum"},
    "start_stopwatch": {},
}


def call(name: str, **arguments) -> dict:
    return {"name": name, "arguments": arguments}


class ScorerTest(unittest.TestCase):
    def setUp(self) -> None:
        self.scorer = Scorer(TOOLS, KINDS)

    def test_gold_matches_itself(self) -> None:
        gold = [call("start_stopwatch"), call("set_volume", level=35)]
        self.assertTrue(self.scorer.calls_match(gold, gold))

    def test_order_does_not_matter(self) -> None:
        gold = [call("start_stopwatch"), call("set_volume", level=35)]
        self.assertTrue(self.scorer.calls_match(gold, list(reversed(gold))))

    def test_one_call_of_two_is_wrong(self) -> None:
        gold = [call("start_stopwatch"), call("set_volume", level=35)]
        self.assertFalse(self.scorer.calls_match(gold, gold[:1]))

    def test_no_call_matches_only_no_call(self) -> None:
        self.assertTrue(self.scorer.calls_match([], []))
        self.assertFalse(self.scorer.calls_match([], [call("start_stopwatch")]))
        self.assertFalse(self.scorer.calls_match([call("start_stopwatch")], []))

    def test_answer_cut_off_is_wrong_even_when_no_call_was_right(self) -> None:
        answer = {"calls": [], "malformed": False, "finish_reason": "stop"}
        self.assertTrue(is_correct([], answer, self.scorer))
        self.assertFalse(is_correct([], {**answer, "finish_reason": "length"}, self.scorer))

    def test_unknown_tool_is_wrong(self) -> None:
        self.assertFalse(self.scorer.calls_match([call("start_stopwatch")], [call("start_timer")]))

    def test_wrong_value_is_wrong(self) -> None:
        self.assertFalse(self.scorer.calls_match([call("set_volume", level=35)], [call("set_volume", level=40)]))

    def test_time_with_and_without_seconds(self) -> None:
        self.assertTrue(self.scorer.calls_match([call("set_alarm", time="19:00")], [call("set_alarm", time="19:00:00")]))

    def test_schema_default_counts_as_absent(self) -> None:
        self.assertTrue(
            self.scorer.calls_match([call("set_volume", level=35)], [call("set_volume", level=35, stream="media")])
        )

    def test_extra_optional_argument_is_wrong(self) -> None:
        self.assertFalse(
            self.scorer.calls_match([call("set_alarm", time="07:00")], [call("set_alarm", time="07:00", label="gym")])
        )

    def test_text_ignores_case_and_accents(self) -> None:
        self.assertTrue(values_match("text", "Café con Ana", "cafe con ana"))

    def test_name_f1(self) -> None:
        gold = [call("start_stopwatch"), call("set_volume", level=35)]
        self.assertAlmostEqual(Scorer.name_f1(gold, gold[:1]), 2 / 3)
        self.assertEqual(Scorer.name_f1([], []), 1.0)


if __name__ == "__main__":
    unittest.main()
