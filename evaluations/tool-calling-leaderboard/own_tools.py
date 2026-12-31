"""Compare a few models on your own tools and requests.

    uv run own_tools.py check examples/online-store
    uv run own_tools.py run examples/online-store --only <model-id> <model-id>

The folder holds:

    tools.json    your tools, in the format you already send to Chat Completions
    cases.jsonl   one request per line, with the calls you expect
    prompt.txt    your system prompt (optional)

A case looks like this:

    {"request": "Where is order 1042?", "calls": [{"name": "track_order", "arguments": {"order_id": "1042"}}]}

- "calls": [] means the model should not call anything.
- "also_ok" lists other answers you accept, each one a list of calls.
- An argument set to "*" accepts any value. If the argument is optional, it may also be left out.

Answers are saved in results/own/<folder>/ and scored each time you run. Fix an
expected call and run again: nothing is sent twice.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import itertools
import json
import math
import re
import sys
import unicodedata
from datetime import datetime, time
from pathlib import Path

from common import ROOT, client
from eval import Pacer, ask
from leaderboard import folder_name, live_models, pick

ANY = "*"
SMALL = 50  # below this, a test can rule out weak models but rarely choose between good ones


# Reading and checking the folder


def load_folder(folder: Path) -> tuple[list[dict], str, list[dict]]:
    """Return (tools, prompt, cases), or exit with every problem found."""
    for name in ("tools.json", "cases.jsonl"):
        if not (folder / name).exists():
            sys.exit(f"{folder / name} is missing")
    try:
        tools = json.loads((folder / "tools.json").read_text())
        schemas = schemas_of(tools)
    except (ValueError, KeyError, TypeError, AttributeError) as error:
        sys.exit(f"tools.json: expected a list of {{\"type\": \"function\", \"function\": {{...}}}} ({type(error).__name__}: {error})")
    prompt = (folder / "prompt.txt").read_text().strip() if (folder / "prompt.txt").exists() else ""

    cases, problems = [], []
    for number, line in enumerate((folder / "cases.jsonl").read_text().splitlines(), 1):
        if not line.strip():
            continue
        try:
            case = json.loads(line)
        except ValueError as error:
            problems.append(f"line {number}: not valid JSON ({error})")
            continue
        found = case_problems(case, schemas)
        problems += [f"line {number}: {p}" for p in found]
        if not found:
            cases.append(case)
    requests = [c["request"] for c in cases]
    problems += [f"request appears twice: {r!r}" for r in sorted({r for r in requests if requests.count(r) > 1})]
    if problems:
        sys.exit("cases.jsonl:\n  " + "\n  ".join(problems))
    if not cases:
        sys.exit("cases.jsonl has no cases")
    return tools, prompt, cases


def schemas_of(tools: list[dict]) -> dict[str, dict]:
    schemas = {t["function"]["name"]: t["function"].get("parameters") or {} for t in tools}
    if not schemas or len(schemas) != len(tools):
        raise ValueError("no tools, or two tools with the same name")
    return schemas


def case_problems(case: object, schemas: dict[str, dict]) -> list[str]:
    if not isinstance(case, dict) or not isinstance(case.get("request"), str) or not case["request"].strip():
        return ['needs a "request"']
    if "calls" not in case:
        return ['needs "calls"; use [] when the model should not call anything']
    unknown = set(case) - {"request", "calls", "also_ok"}
    problems = [f"unknown field {name!r}" for name in sorted(unknown)]
    also_ok = case.get("also_ok", [])
    if not isinstance(also_ok, list):
        return problems + ['"also_ok" must be a list of answers']
    for answer in [case["calls"], *also_ok]:
        if not isinstance(answer, list) or not all(isinstance(c, dict) for c in answer):
            problems.append("each answer must be a list of calls")
            continue
        for call in answer:
            problems += call_problems(call, schemas)
    return problems


def call_problems(call: dict, schemas: dict[str, dict]) -> list[str]:
    name, arguments = call.get("name"), call.get("arguments", {})
    if name not in schemas:
        return [f"no tool called {name!r}"]
    if not isinstance(arguments, dict):
        return [f'{name}: "arguments" must be an object']
    properties = schemas[name].get("properties", {})
    problems = [f"{name} has no argument {key!r}" for key in arguments if key not in properties]
    problems += [f"{name} needs {key!r}" for key in schemas[name].get("required", []) if key not in arguments]
    for key, value in arguments.items():
        choices = properties.get(key, {}).get("enum")
        if choices and value != ANY and value not in choices:
            problems.append(f"{name}: {key} must be one of {choices}, not {value!r}")
    return problems


# Scoring


def clean(text: str) -> str:
    """Ignore case, extra spaces, and curly quotes or long dashes."""
    text = unicodedata.normalize("NFKC", text).translate(str.maketrans("‘’“”–—", "''\"\"--"))
    return " ".join(text.casefold().split())


def as_when(text: str) -> datetime | time | None:
    """Read 19:00 or 2026-01-31T19:00, so that seconds may be left out."""
    try:
        if re.fullmatch(r"\d{2}:\d{2}(:\d{2})?", text):
            return time.fromisoformat(text)
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2})?", text):
            return datetime.fromisoformat(text)
    except ValueError:
        pass
    return None


def same(expected: object, actual: object) -> bool:
    if expected == ANY:
        return True
    if isinstance(expected, bool) or isinstance(actual, bool):
        return expected is actual
    if isinstance(expected, (int, float)):
        return isinstance(actual, (int, float)) and math.isclose(expected, actual, rel_tol=1e-9, abs_tol=1e-9)
    if isinstance(expected, str):
        if not isinstance(actual, str):
            return False
        when = as_when(expected)
        return clean(expected) == clean(actual) or (when is not None and when == as_when(actual))
    if isinstance(expected, list):
        if not isinstance(actual, list) or len(expected) != len(actual):
            return False
        left = list(actual)
        for item in sorted(expected, key=lambda x: x == ANY):  # any order, exact items first
            match = next((i for i, other in enumerate(left) if same(item, other)), None)
            if match is None:
                return False
            left.pop(match)
        return True
    if isinstance(expected, dict):
        return isinstance(actual, dict) and set(expected) == set(actual) and all(same(expected[k], actual[k]) for k in expected)
    return expected == actual


def same_call(expected: dict, actual: dict, schemas: dict[str, dict]) -> bool:
    if expected["name"] != actual["name"] or not isinstance(actual["arguments"], dict):
        return False
    schema = schemas[expected["name"]]
    required = set(schema.get("required", []))
    defaults = {k: p["default"] for k, p in schema.get("properties", {}).items() if "default" in p}

    def filled(arguments: dict) -> dict:
        given = {k: v for k, v in arguments.items() if k in required or v not in (None, "", [])}
        return {**defaults, **given}

    want, got = filled(expected.get("arguments", {})), filled(actual["arguments"])
    optional_any = {k for k, v in want.items() if v == ANY and k not in required}
    return set(want) - optional_any <= set(got) <= set(want) and all(same(want[k], got[k]) for k in got)


def is_right(case: dict, answer: dict, schemas: dict[str, dict]) -> bool:
    if answer["malformed"] or answer["finish_reason"] == "length":
        return False
    return any(
        len(accepted) == len(answer["calls"])
        and any(all(same_call(e, a, schemas) for e, a in zip(accepted, order)) for order in itertools.permutations(answer["calls"]))
        for accepted in [case["calls"], *case.get("also_ok", [])]
    )


# Comparing models


def paired_p(best: dict[str, bool], other: dict[str, bool]) -> float:
    """Exact two-sided McNemar test on the requests both models answered."""
    shared = best.keys() & other.keys()
    wins = sum(best[k] and not other[k] for k in shared)
    losses = sum(other[k] and not best[k] for k in shared)
    n = wins + losses
    if not n:
        return 1.0
    return min(1.0, 2 * sum(math.comb(n, i) for i in range(min(wins, losses) + 1)) / 2**n)


def margin(right: int, n: int) -> tuple[float, float]:
    """Wilson 95% interval."""
    z, p = 1.96, right / n
    middle, spread = p + z * z / (2 * n), z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return (middle - spread) / (1 + z * z / n), (middle + spread) / (1 + z * z / n)


def verdict(board: list[dict]) -> str:
    """`board` is sorted best first, and every row has `marks`, `right`, `scored` and `per_1000`."""
    best = board[0]
    close = [b for b in board[1:] if paired_p(best["marks"], b["marks"]) >= 0.05]
    if not close:
        return f"{best['model']} is ahead of the others on these requests."
    group = [best, *close]
    cheapest = min(group, key=lambda b: b["per_1000"])
    return (f"Too close to separate with {best['scored']} requests: {', '.join(b['model'] for b in group)}.\n"
            f"The cheapest of them is {cheapest['model']}. Read its wrong answers before you choose it, and add requests to tell them apart.")


# Running


def key_of(messages: list[dict], tools: list[dict], max_tokens: int) -> str:
    """Identifies what was sent, so a changed prompt, tool or request is sent again."""
    return hashlib.sha256(json.dumps([messages, tools, max_tokens], sort_keys=True).encode()).hexdigest()[:16]


def read_answers(path: Path) -> dict[str, dict]:
    if not path.exists():
        return {}
    records = (json.loads(line) for line in path.read_text().splitlines() if line.strip())
    return {r["key"]: r for r in records if "error" not in r}


async def answer_all(api, model: str, sends: dict[str, list[dict]], tools: list[dict], path: Path, args) -> dict[str, dict]:
    answers, errors = read_answers(path), []
    pacer, gate = Pacer(args.rpm), asyncio.Semaphore(6)

    async def one(key: str, messages: list[dict]) -> None:
        async with gate:
            answer = await ask(api, model, messages, tools, pacer, args.max_tokens)
        if "error" in answer:
            errors.append(answer["error"])
            return
        answers[key] = {"key": key, "request": messages[-1]["content"], **answer}
        with path.open("a") as handle:
            handle.write(json.dumps(answers[key], ensure_ascii=False) + "\n")

    todo = {k: m for k, m in sends.items() if k not in answers}
    await asyncio.gather(*(one(k, m) for k, m in todo.items()))
    print(f"  {model}: {len(todo)} sent, {len(sends) - len(todo)} already saved" + (f", {len(errors)} FAILED ({errors[0][:160]})" if errors else ""), flush=True)
    return answers


def show(calls: list[dict]) -> str:
    text = [f"{c['name']}({', '.join(f'{k}={json.dumps(v, ensure_ascii=False)}' for k, v in (c.get('arguments') or {}).items())})" for c in calls]
    return ", ".join(text) or "no call"


def wrong_answers(board: list[dict], cases: dict[str, dict]) -> str:
    lines = ["# Wrong answers", "", "Read each one. If the expected calls were the mistake, fix `cases.jsonl` and run again. It costs nothing.", ""]
    for b in board:
        misses = [k for k, right in b["marks"].items() if not right]
        lines += [f"## {b['model']}: {len(misses)} of {b['scored']}", ""]
        for key in misses:
            answer = b["answers"][key]
            note = " (cut off at max_tokens)" if answer["finish_reason"] == "length" else " (arguments were not valid JSON)" if answer["malformed"] else ""
            lines += [f"- **{cases[key]['request']}**", f"  - Expected: `{show(cases[key]['calls'])}`", f"  - Got: `{show(answer['calls'])}`{note}"]
            if not answer["calls"] and answer["content"]:
                lines.append(f"  - It said: {' '.join(answer['content'].split())[:200]}")
        lines.append("")
    return "\n".join(lines)


def score(model: dict, cases: dict[str, dict], answers: dict[str, dict], schemas: dict[str, dict]) -> dict | None:
    marks = {k: is_right(case, answers[k], schemas) for k, case in cases.items() if k in answers}
    if not marks:
        return None
    used = [answers[k] for k in marks]
    hold = [k for k in marks if not cases[k]["calls"]]
    act = [k for k in marks if cases[k]["calls"]]
    cost = sum((a["prompt_tokens"] or 0) * model["input_per_m"] + (a["completion_tokens"] or 0) * model["output_per_m"] for a in used) / 1e6
    return {
        "model": model["id"], "marks": marks, "answers": answers, "scored": len(marks), "right": sum(marks.values()),
        "act": (sum(marks[k] for k in act), len(act)), "hold": (sum(marks[k] for k in hold), len(hold)),
        "seconds": sorted(a["seconds"] for a in used)[len(used) // 2], "cost": cost, "per_1000": cost / len(used) * 1000,
    }


def print_board(board: list[dict], total: int) -> None:
    fraction = lambda pair: f"{pair[0]}/{pair[1]}" if pair[1] else "-"  # noqa: E731
    print(f"\n{'model':<46}{'right':>8}{'accuracy':>10}{'95% range':>13}{'acts':>8}{'no call':>9}{'sec':>6}{'$/1k req':>10}")
    for b in board:
        low, high = margin(b["right"], b["scored"])
        print(f"{b['model']:<46}{fraction((b['right'], b['scored'])):>8}{b['right'] / b['scored']:>10.0%}{f'{low:.0%} to {high:.0%}':>13}"
              f"{fraction(b['act']):>8}{fraction(b['hold']):>9}{b['seconds']:>6.1f}{b['per_1000']:>10.2f}")
    print()
    short = [b["model"] for b in board if b["scored"] < total]
    if short:
        print(f"Not every request was answered by {', '.join(short)}. Run again to retry before you compare.")
    elif len(board) > 1:
        print(verdict(board))


def cmd_check(args) -> None:
    tools, prompt, cases = load_folder(args.folder)
    hold = sum(not c["calls"] for c in cases)
    tokens = (len(json.dumps(tools)) + len(prompt)) // 4
    print(f"OK: {len(tools)} tools, {len(cases)} requests, {hold} where no call is right. Roughly {tokens:,} input tokens per request.")
    if not hold:
        print("Add a few requests where the right move is to do nothing. Otherwise a model that always acts looks perfect.")
    if len(cases) < SMALL:
        print(f"With fewer than {SMALL} requests you can rule out weak models, but not choose between good ones.")


async def cmd_run(args) -> None:
    tools, prompt, cases = load_folder(args.folder)
    models = pick(live_models(), args.only, None)
    schemas = schemas_of(tools)
    system = [{"role": "system", "content": prompt}] if prompt else []
    sends = {}
    by_key = {}
    for case in cases:
        messages = [*system, {"role": "user", "content": case["request"]}]
        key = key_of(messages, tools, args.max_tokens)
        sends[key], by_key[key] = messages, case

    out = ROOT / "results" / "own" / args.folder.resolve().name
    out.mkdir(parents=True, exist_ok=True)
    print(f"{len(cases)} requests, {len(models)} models")
    async with client() as api:
        saved = await asyncio.gather(*(answer_all(api, m["id"], sends, tools, out / f"{folder_name(m['id'])}.jsonl", args) for m in models))
    board = [b for m, answers in zip(models, saved) if (b := score(m, by_key, answers, schemas))]
    if not board:
        sys.exit("No answers to score.")
    board.sort(key=lambda b: (-b["right"] / b["scored"], b["per_1000"]))
    print_board(board, len(cases))
    (out / "wrong-answers.md").write_text(wrong_answers(board, by_key))
    print(f"Cost of these answers: ${sum(b['cost'] for b in board):.4f}")
    print(f"Every wrong answer: {(out / 'wrong-answers.md').relative_to(ROOT)}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    for name, text in (("check", "check the files; free, sends nothing"), ("run", "send the requests and compare the models")):
        p = sub.add_parser(name, help=text)
        p.add_argument("folder", type=Path)
        if name == "run":
            p.add_argument("--only", nargs="+", required=True, metavar="MODEL", help="model IDs from `leaderboard.py models`")
            p.add_argument("--rpm", type=float, default=60, help="request starts per minute, per model")
            p.add_argument("--max-tokens", type=int, default=4096, help="room for reasoning models to think before they call a tool")
    args = parser.parse_args()
    if args.command == "check":
        cmd_check(args)
    else:
        asyncio.run(cmd_run(args))


if __name__ == "__main__":
    main()
