"""Score one model on the phone-assistant test splits.

    uv run eval.py --model <model-id> --label full/<name>

leaderboard.py calls this once per model; use it directly to score a single model.

Every row is written to results/<label>/<split>.jsonl as it finishes, so an
interrupted run resumes where it stopped. A summary table is printed at the end
and saved to results/<label>/summary.json.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import random
import time
from collections import defaultdict

import openai

from common import RAW, ROOT, client, load_env, load_split, load_tools, request_messages
from scoring import Scorer

CATEGORIES = ["single", "multi", "lookalike", "partial", "clarify", "no_tool"]


class Pacer:
    """Spaces request starts so a run stays under a requests-per-minute budget."""

    def __init__(self, per_minute: float):
        self.gap = 60.0 / per_minute
        self.next_start = time.monotonic()
        self.lock = asyncio.Lock()

    async def wait(self) -> None:
        async with self.lock:
            now = time.monotonic()
            start = max(now, self.next_start)
            self.next_start = start + self.gap
        await asyncio.sleep(max(0.0, start - time.monotonic()))


def parse_calls(message) -> tuple[list[dict], bool]:
    """Return (calls, malformed). A call whose arguments are not a JSON object is malformed."""
    calls, malformed = [], False
    for tool_call in message.tool_calls or []:
        try:
            arguments = json.loads(tool_call.function.arguments or "{}")
            if not isinstance(arguments, dict):
                raise ValueError
        except ValueError:
            arguments, malformed = None, True
        calls.append({"name": tool_call.function.name, "arguments": arguments})
    return calls, malformed


async def ask(api, model: str, messages: list[dict], tools: list[dict], pacer: Pacer, max_tokens: int) -> dict:
    last_error = None
    for attempt in range(6):
        await pacer.wait()
        try:
            started = time.monotonic()
            response = await api.chat.completions.create(
                model=model,
                messages=messages,
                tools=tools,
                tool_choice="auto",
                temperature=0,
                max_tokens=max_tokens,
            )
            choice = response.choices[0]
            calls, malformed = parse_calls(choice.message)
            usage = response.usage
            details = getattr(usage, "completion_tokens_details", None) if usage else None
            return {
                "seconds": round(time.monotonic() - started, 2),
                "reasoning_tokens": getattr(details, "reasoning_tokens", None) if details else None,
                "calls": calls,
                "malformed": malformed,
                "content": choice.message.content or "",
                "finish_reason": choice.finish_reason,
                "prompt_tokens": usage.prompt_tokens if usage else None,
                "completion_tokens": usage.completion_tokens if usage else None,
            }
        except (openai.RateLimitError, openai.APIConnectionError, openai.APITimeoutError, openai.InternalServerError) as error:
            last_error = f"{type(error).__name__}: {error}"
            await asyncio.sleep(min(60, 2**attempt * 2) + random.random())
        except openai.APIStatusError as error:
            if error.status_code in (408, 409, 529):
                last_error = f"{error.status_code}: {error}"
                await asyncio.sleep(min(60, 2**attempt * 2) + random.random())
                continue
            return {"error": f"{error.status_code}: {error}"}
    return {"error": last_error or "gave up"}


def is_correct(gold: list[dict], answer: dict, scorer: Scorer) -> bool:
    """An answer cut off at max_tokens is wrong, even when no call was the right move."""
    if answer["malformed"] or answer["finish_reason"] == "length":
        return False
    return scorer.calls_match(gold, answer["calls"])


async def run_split(api, args, split: str, tools: list[dict], scorer: Scorer, pacer: Pacer) -> tuple[list[dict], int]:
    out_path = ROOT / "results" / args.label / f"{split}.jsonl"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    done = {}
    if out_path.exists():
        for line in out_path.read_text().splitlines():
            record = json.loads(line)
            if "error" not in record:
                done[record["id"]] = record
    rows = load_split(split)
    if args.limit:
        rows = random.Random(42).sample(rows, min(args.limit, len(rows)))
    todo = [row for row in rows if row["id"] not in done]
    print(f"{split}: {len(rows)} rows, {len(done)} already scored, {len(todo)} to run")

    semaphore = asyncio.Semaphore(args.concurrency)
    write_lock = asyncio.Lock()
    finished = 0

    async def one(row: dict) -> None:
        nonlocal finished
        async with semaphore:
            answer = await ask(api, args.model, request_messages(row), tools, pacer, args.max_tokens)
        record = {
            "id": row["id"],
            "split": split,
            "category": row["category"],
            "language": row["language"],
            "request": row["request"],
            "gold": row["gold"],
            **answer,
        }
        if "error" not in answer:
            record["correct"] = is_correct(row["gold"], answer, scorer)
            record["name_f1"] = scorer.name_f1(row["gold"], answer["calls"])
            done[row["id"]] = record
        async with write_lock:
            with out_path.open("a") as handle:
                handle.write(json.dumps(record, ensure_ascii=False) + "\n")
            finished += 1
            if finished % 50 == 0 or finished == len(todo):
                print(f"  {split}: {finished}/{len(todo)}")

    await asyncio.gather(*(one(row) for row in todo))
    return [done[row["id"]] for row in rows if row["id"] in done], len(rows)


def summarize(records: list[dict], expected: int) -> dict:
    by_category = defaultdict(list)
    for record in records:
        by_category[record["category"]].append(record)
    summary = {
        "rows": expected,
        "scored": len(records),
        "exact_match": sum(r["correct"] for r in records) / len(records) if records else None,
        "tool_name_f1": sum(r["name_f1"] for r in records) / len(records) if records else None,
        "malformed": sum(r["malformed"] for r in records),
        "truncated": sum(r["finish_reason"] == "length" for r in records),
        "median_seconds": sorted(r.get("seconds") or 0 for r in records)[len(records) // 2] if records else None,
        "prompt_tokens": sum(r["prompt_tokens"] or 0 for r in records),
        "completion_tokens": sum(r["completion_tokens"] or 0 for r in records),
        "by_category": {},
    }
    for category in CATEGORIES:
        group = by_category.get(category, [])
        if group:
            summary["by_category"][category] = {
                "n": len(group),
                "exact_match": sum(r["correct"] for r in group) / len(group),
            }
    return summary


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--label", required=True, help="results folder for this run, e.g. full/<model-name>")
    parser.add_argument("--model", required=True, help="model ID as listed by GET /v1/models")
    parser.add_argument("--base-url", default=None, help="override NEBIUS_BASE_URL, e.g. a regional endpoint URL")
    parser.add_argument("--splits", nargs="+", default=["test", "test_unseen"])
    parser.add_argument("--limit", type=int, default=0, help="score a fixed random sample of this many rows per split")
    parser.add_argument("--concurrency", type=int, default=6)
    parser.add_argument("--rpm", type=float, default=36, help="request starts per minute; each request is 5K to 13K tokens")
    parser.add_argument("--max-tokens", type=int, default=4096, help="room for reasoning models to think before they call a tool")
    args = parser.parse_args()

    load_env()
    if args.base_url:
        os.environ["NEBIUS_BASE_URL"] = args.base_url
    api = client()

    live = {model.id async for model in api.models.list()}
    if args.model not in live:
        raise SystemExit(f"{args.model} is not served at this base URL. Live models: {sorted(live)}")

    tools = load_tools()
    scorer = Scorer.from_dir(RAW)
    pacer = Pacer(args.rpm)
    report = {"model": args.model, "label": args.label, "splits": {}}
    for split in args.splits:
        records, expected = await run_split(api, args, split, tools, scorer, pacer)
        report["splits"][split] = summarize(records, expected)

    (ROOT / "results" / args.label / "summary.json").write_text(json.dumps(report, indent=2))
    print(f"\n{args.model} ({args.label})")
    header = f"{'split':<13}{'scored':>9}{'exact':>8}{'name F1':>9}" + "".join(f"{c:>11}" for c in CATEGORIES)
    print(header)
    for split, s in report["splits"].items():
        if not s["scored"]:
            print(f"{split:<13}{'0/' + str(s['rows']):>9}")
            continue
        cells = "".join(
            f"{s['by_category'][c]['exact_match']:>11.1%}" if c in s["by_category"] else f"{'-':>11}"
            for c in CATEGORIES
        )
        print(f"{split:<13}{str(s['scored']) + '/' + str(s['rows']):>9}{s['exact_match']:>8.1%}{s['tool_name_f1']:>9.3f}{cells}")
        if s["scored"] < s["rows"]:
            print(f"  warning: {s['rows'] - s['scored']} rows failed and are not in the score; run again to retry them")


if __name__ == "__main__":
    asyncio.run(main())
