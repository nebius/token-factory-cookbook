"""The own-tools mode with fakes. No key and no network."""

import argparse
import asyncio
import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import own_tools  # noqa: E402

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "online-store"
TOOLS = [
    {"type": "function", "function": {"name": "cancel", "parameters": {
        "properties": {"id": {"type": "string"}, "reason": {"type": "string"}, "notify": {"type": "boolean", "default": True}},
        "required": ["id"]}}},
    {"type": "function", "function": {"name": "find", "parameters": {
        "properties": {"text": {"type": "string"}, "size": {"type": "string", "enum": ["S", "M"]}, "tags": {"type": "array"}},
        "required": ["text"]}}},
]
SCHEMAS = own_tools.schemas_of(TOOLS)


def call(name: str, **arguments) -> dict:
    return {"name": name, "arguments": arguments}


def answer(*calls, **extra) -> dict:
    return {"calls": list(calls), "malformed": False, "finish_reason": "stop", "content": "", "seconds": 1.0,
            "prompt_tokens": 1000, "completion_tokens": 100, **extra}


def right(expected: list, *got, also_ok=(), **extra) -> bool:
    return own_tools.is_right({"calls": expected, "also_ok": list(also_ok)}, answer(*got, **extra), SCHEMAS)


class ScoringTest(unittest.TestCase):
    def test_exact_calls_in_any_order(self) -> None:
        expected = [call("cancel", id="A1"), call("find", text="socks")]
        self.assertTrue(right(expected, *reversed(expected)))
        self.assertFalse(right(expected, expected[0]))
        self.assertFalse(right(expected, *expected, call("find", text="hats")))

    def test_ids_must_match_but_case_and_spaces_do_not_matter(self) -> None:
        self.assertTrue(right([call("find", text="Blue  Mug")], call("find", text="blue mug")))
        self.assertFalse(right([call("cancel", id="A1042")], call("cancel", id="1042")))
        self.assertFalse(right([call("cancel", id="1042")], call("cancel", id=1042)))

    def test_no_call(self) -> None:
        self.assertTrue(right([]))
        self.assertFalse(right([], call("cancel", id="A1")))
        self.assertFalse(right([], finish_reason="length"))

    def test_star_accepts_any_value_and_may_be_left_out_if_optional(self) -> None:
        optional, needed = [call("cancel", id="A1", reason="*")], [call("cancel", id="*")]
        self.assertTrue(right(optional, call("cancel", id="A1", reason="too big")))
        self.assertTrue(right(optional, call("cancel", id="A1")))
        self.assertTrue(right(needed, call("cancel", id="A9")))
        self.assertFalse(right(needed, call("cancel")))

    def test_an_optional_argument_nobody_asked_for_is_wrong(self) -> None:
        self.assertFalse(right([call("cancel", id="A1")], call("cancel", id="A1", reason="changed mind")))

    def test_schema_default_counts_as_left_out(self) -> None:
        self.assertTrue(right([call("cancel", id="A1")], call("cancel", id="A1", notify=True)))
        self.assertFalse(right([call("cancel", id="A1")], call("cancel", id="A1", notify=False)))

    def test_also_ok(self) -> None:
        case = {"also_ok": [[call("find", text="A1")]]}
        self.assertTrue(right([call("cancel", id="A1")], call("find", text="A1"), **case))
        self.assertFalse(right([call("cancel", id="A1")], call("find", text="A2"), **case))

    def test_values(self) -> None:
        same = own_tools.same
        self.assertTrue(same(20, 20.0) and same("19:00", "19:00:00") and same(["a", "b"], ["b", "a"]))
        self.assertTrue(same({"a": [1]}, {"a": [1]}))
        self.assertFalse(same(True, 1) or same(1, True) or same(20, "20") or same(["a"], ["a", "a"]) or same("C++", "C#"))

    def test_bad_json_and_made_up_tools_are_wrong(self) -> None:
        self.assertFalse(right([call("cancel", id="A1")], {"name": "cancel", "arguments": None}, malformed=True))
        self.assertFalse(right([call("cancel", id="A1")], call("delete", id="A1")))


class CompareTest(unittest.TestCase):
    def row(self, model: str, wrong: int, price: float, n: int = 50) -> dict:
        return {"model": model, "marks": {str(i): i >= wrong for i in range(n)}, "right": n - wrong, "scored": n, "per_1000": price}

    def test_paired_p(self) -> None:
        # Five requests only one model got right: 2 * 0.5**5
        self.assertAlmostEqual(own_tools.paired_p(self.row("a", 0, 1)["marks"], self.row("b", 5, 1)["marks"]), 0.0625)
        self.assertEqual(own_tools.paired_p({"x": True}, {"x": True}), 1.0)

    def test_verdict_names_the_cheapest_of_a_close_group(self) -> None:
        text = own_tools.verdict([self.row("top", 0, 9), self.row("close", 3, 1), self.row("weak", 20, 0.1)])
        self.assertIn("Too close to separate", text)
        self.assertIn("cheapest of them is close", text)
        self.assertNotIn("weak", text)

    def test_verdict_names_a_clear_winner(self) -> None:
        self.assertIn("top is ahead", own_tools.verdict([self.row("top", 0, 9), self.row("weak", 20, 1)]))

    def test_margin(self) -> None:
        low, high = own_tools.margin(45, 50)
        self.assertAlmostEqual(low, 0.786, places=3)
        self.assertAlmostEqual(high, 0.957, places=3)


class FolderTest(unittest.TestCase):
    def test_example_is_valid(self) -> None:
        tools, prompt, cases = own_tools.load_folder(EXAMPLE)
        self.assertTrue(tools and prompt)
        self.assertTrue(any(not c["calls"] for c in cases))

    def test_problems_are_reported_with_line_numbers(self) -> None:
        lines = [
            json.dumps({"request": "a", "calls": [call("canel", id="1")]}),
            json.dumps({"request": "b", "calls": [call("cancel", reson="x")]}),
            json.dumps({"request": "c", "calls": [call("find", text="x", size="XL")]}),
            json.dumps({"request": "d"}),
            "{oops",
        ]
        with tempfile.TemporaryDirectory() as name:
            folder = Path(name)
            (folder / "tools.json").write_text(json.dumps(TOOLS))
            (folder / "cases.jsonl").write_text("\n".join(lines))
            with self.assertRaises(SystemExit) as stop:
                own_tools.load_folder(folder)
        text = str(stop.exception)
        for expected in ("line 1: no tool called 'canel'", "line 2: cancel has no argument 'reson'", "line 2: cancel needs 'id'",
                         "line 3: find: size must be one of", 'line 4: needs "calls"', "line 5: not valid JSON"):
            self.assertIn(expected, text)


class RunTest(unittest.TestCase):
    def test_answers_are_kept_and_rescored_without_sending_again(self) -> None:
        sent = []

        async def fake_ask(api, model, messages, tools, pacer, max_tokens):
            sent.append(messages)
            return answer(call("find", text="socks"))

        class FakeClient:
            async def __aenter__(self): return self
            async def __aexit__(self, *_): return None

        model = {"id": "lab/model", "input_per_m": 1.0, "output_per_m": 10.0}
        with tempfile.TemporaryDirectory() as name, \
                mock.patch.object(own_tools, "ROOT", Path(name)), \
                mock.patch.object(own_tools, "live_models", return_value=[model]), \
                mock.patch.object(own_tools, "client", FakeClient), \
                mock.patch.object(own_tools, "ask", fake_ask):
            folder = Path(name) / "shop"
            folder.mkdir()
            (folder / "tools.json").write_text(json.dumps(TOOLS))
            (folder / "prompt.txt").write_text("Be brief.")
            args = argparse.Namespace(folder=folder, only=["lab/model"], rpm=60000, max_tokens=100)

            def run(expected: list) -> str:
                (folder / "cases.jsonl").write_text(json.dumps({"request": "socks?", "calls": expected}))
                out = io.StringIO()
                with contextlib.redirect_stdout(out):
                    asyncio.run(own_tools.cmd_run(args))
                return out.getvalue()

            first = run([])
            wrong = (Path(name) / "results/own/shop/wrong-answers.md").read_text()
            second = run([call("find", text="socks")])
            (folder / "prompt.txt").write_text("Be kind.")
            run([])
        self.assertIn("0/1", first)
        self.assertIn('Got: `find(text="socks")`', wrong)
        self.assertIn("1/1", second)
        self.assertIn("2.00", second)  # 1000 tokens in and 100 out, times 1,000 requests
        self.assertEqual([m[0]["content"] for m in sent], ["Be brief.", "Be kind."])


if __name__ == "__main__":
    unittest.main()
