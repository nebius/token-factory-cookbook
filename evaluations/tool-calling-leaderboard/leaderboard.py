"""Score every tool-calling model on Token Factory and print a leaderboard.

    uv run leaderboard.py models                 # what would be scored, with an estimated cost
    uv run leaderboard.py run --run smoke --limit 5
    uv run leaderboard.py run --run full
    uv run leaderboard.py table --run full

Models are read from GET /v1/models at run time, so a new model is picked up
without a code change. `run` resumes: rows already scored are not sent again.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from datetime import date

import httpx

from common import DEFAULT_BASE_URL, ROOT, load_env

ROWS = {"test": 499, "test_unseen": 300}
CATEGORIES = ["single", "multi", "lookalike", "partial", "clarify", "no_tool"]
# 108 tool definitions plus the system prompt. Measured per model on 2026-12-22:
# 4,700 to 12,800 tokens, depending on the tokenizer and chat template.
PROMPT_TOKENS_PER_ROW = 9470


def folder_name(model_id: str) -> str:
    return model_id.replace("/", "__")


def live_models() -> list[dict]:
    """Serverless chat models that advertise tool calling, cheapest first."""
    load_env()
    base = (os.environ.get("NEBIUS_BASE_URL") or DEFAULT_BASE_URL).rstrip("/")
    response = httpx.get(
        f"{base}/models",
        params={"verbose": "true"},
        headers={"Authorization": f"Bearer {os.environ['NEBIUS_API_KEY']}"},
        timeout=60,
    )
    response.raise_for_status()
    models = []
    for model in response.json()["data"]:
        modality = (model.get("architecture") or {}).get("modality") or ""
        if model["id"].startswith("dedicated/") or not modality.endswith("->text"):
            continue
        if "tools" not in (model.get("supported_features") or []):
            continue
        pricing = model.get("pricing") or {}
        models.append(
            {
                "id": model["id"],
                "input_per_m": float(pricing.get("prompt") or 0) * 1e6,
                "output_per_m": float(pricing.get("completion") or 0) * 1e6,
                "reasoning": "reasoning" in model["supported_features"],
                "vision": "image" in modality,
            }
        )
    return sorted(models, key=lambda m: (m["input_per_m"], m["id"]))


def pick(models: list[dict], only: list[str] | None, skip: list[str] | None) -> list[dict]:
    if only:
        unknown = set(only) - {m["id"] for m in models}
        if unknown:
            sys.exit(f"Not live or no tool calling: {sorted(unknown)}")
        models = [m for m in models if m["id"] in only]
    return [m for m in models if m["id"] not in (skip or [])]


def cmd_models(args) -> None:
    models = pick(live_models(), args.only, args.skip)
    rows = sum(ROWS.values())
    total = 0.0
    print(f"{'model':<46}{'$/M in':>8}{'$/M out':>9}{'est. input cost':>17}")
    for m in models:
        cost = rows * PROMPT_TOKENS_PER_ROW / 1e6 * m["input_per_m"]
        total += cost
        print(f"{m['id']:<46}{m['input_per_m']:>8.2f}{m['output_per_m']:>9.2f}{cost:>16.2f}")
    print(f"\n{len(models)} models, {rows} rows each. Estimated input cost ${total:.2f} at {PROMPT_TOKENS_PER_ROW} tokens a request; the real count varies by model, and output tokens are extra.")


async def run_one(model: dict, args, gate: asyncio.Semaphore) -> tuple[str, int]:
    label = f"{args.run}/{folder_name(model['id'])}"
    command = [sys.executable, "eval.py", "--model", model["id"], "--label", label,
               "--rpm", str(args.rpm), "--concurrency", str(args.concurrency)]
    if args.limit:
        command += ["--limit", str(args.limit)]
    async with gate:
        log_path = ROOT / "results" / label / "run.log"
        log_path.parent.mkdir(parents=True, exist_ok=True)
        with log_path.open("w") as log:
            process = await asyncio.create_subprocess_exec(*command, cwd=ROOT, stdout=log, stderr=log)
            code = await process.wait()
        print(f"{'done  ' if code == 0 else 'FAILED'} {model['id']}" + ("" if code == 0 else f"  (see {log_path})"), flush=True)
        return model["id"], code


async def cmd_run(args) -> None:
    models = pick(live_models(), args.only, args.skip)
    save_prices(args.run, models)
    print(f"Scoring {len(models)} models, {args.jobs} at a time, into results/{args.run}/")
    gate = asyncio.Semaphore(args.jobs)
    await asyncio.gather(*(run_one(m, args, gate) for m in models))
    cmd_table(args)


def save_prices(run: str, models: list[dict]) -> None:
    """Keep each model's price and date from its first run, so adding a model later changes nothing else."""
    path = ROOT / "results" / run / "prices.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    prices = json.loads(path.read_text()) if path.exists() else {}
    for m in models:
        prices.setdefault(m["id"], {**m, "tested": date.today().isoformat()})
    path.write_text(json.dumps(prices, indent=2))


def load_rows(run: str) -> dict[str, list[dict]]:
    """Scored rows per model, read from results/<run>/<model>/<split>.jsonl."""
    out = {}
    for folder in sorted((ROOT / "results" / run).glob("*/")):
        rows = {}
        for path in folder.glob("*.jsonl"):
            for line in path.read_text().splitlines():
                record = json.loads(line)
                if "error" not in record:
                    rows[record["id"]] = record
        if rows:
            out[folder.name.replace("__", "/")] = list(rows.values())
    return out


def summarize(model_id: str, rows: list[dict], price: dict | None, expected: int) -> dict:
    cells: dict[str, dict[str, list[int]]] = {}
    for r in rows:
        cell = cells.setdefault(r["category"], {}).setdefault(r["language"], [0, 0])
        cell[0] += 1
        cell[1] += bool(r["correct"])
    prompt = sum(r["prompt_tokens"] or 0 for r in rows)
    completion = sum(r["completion_tokens"] or 0 for r in rows)
    categories = {}
    for name in CATEGORIES:
        n = sum(c[0] for c in cells.get(name, {}).values())
        if n:
            categories[name] = sum(c[1] for c in cells[name].values()) / n
    return {
        "model": model_id,
        "rows": expected,
        "scored": len(rows),
        "exact": sum(bool(r["correct"]) for r in rows) / len(rows),
        "categories": categories,
        "malformed": sum(bool(r["malformed"]) for r in rows),
        "truncated": sum(r["finish_reason"] == "length" for r in rows),
        "median_seconds": sorted(r.get("seconds") or 0 for r in rows)[len(rows) // 2],
        "prompt_tokens": prompt,
        "completion_tokens": completion,
        "input_per_m": price["input_per_m"] if price else None,
        "output_per_m": price["output_per_m"] if price else None,
        "cost_usd": prompt / 1e6 * price["input_per_m"] + completion / 1e6 * price["output_per_m"] if price else None,
        "reasoning": price["reasoning"] if price else None,
        "vision": price["vision"] if price else None,
        # [requests, correct] per category and language, for filtering
        "cells": cells,
    }


def cmd_table(args) -> None:
    prices_path = ROOT / "results" / args.run / "prices.json"
    prices = json.loads(prices_path.read_text()) if prices_path.exists() else {}
    all_rows = load_rows(args.run)
    if not all_rows:
        sys.exit(f"No scored rows in results/{args.run}/")
    expected = max(len(rows) for rows in all_rows.values())
    board = [summarize(model_id, rows, prices.get(model_id), expected) for model_id, rows in all_rows.items()]
    board.sort(key=lambda b: -b["exact"])

    print(f"\n{'model':<44}{'scored':>9}{'exact':>7}" + "".join(f"{n:>10}" for n in CATEGORIES) + f"{'bad JSON':>9}{'cut off':>8}{'sec':>6}{'$/1k req':>9}")
    for b in board:
        cells = "".join(f"{b['categories'][n]:>10.0%}" if n in b["categories"] else f"{'-':>10}" for n in CATEGORIES)
        cost = f"{b['cost_usd'] / b['scored'] * 1000:>9.2f}" if b["cost_usd"] is not None else f"{'-':>9}"
        print(f"{b['model']:<44}{str(b['scored']) + '/' + str(b['rows']):>9}{b['exact']:>7.1%}{cells}{b['malformed']:>9}{b['truncated']:>8}{b['median_seconds']:>6.1f}{cost}")
    out = ROOT / "results" / args.run / "leaderboard.json"
    out.write_text(json.dumps(board, indent=1, ensure_ascii=False))
    costs = [b["cost_usd"] for b in board if b["cost_usd"] is not None]
    print(f"\nCost of this run at the prices read when it started: ${sum(costs):.{2 if sum(costs) >= 1 else 4}f} for {len(costs)} model(s)")
    print(f"Saved results/{args.run}/leaderboard.json")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("models", "run", "table"):
        p = sub.add_parser(name)
        p.add_argument("--run", default="full", help="results subfolder, e.g. smoke or full")
        p.add_argument("--only", nargs="+", help="score only these model IDs")
        p.add_argument("--skip", nargs="+", help="leave these model IDs out")
        if name == "run":
            p.add_argument("--limit", type=int, default=0, help="rows per split; 0 means all")
            p.add_argument("--jobs", type=int, default=4, help="models scored at the same time")
            p.add_argument("--rpm", type=float, default=36, help="request starts per minute, per model")
            p.add_argument("--concurrency", type=int, default=6)
    args = parser.parse_args()
    if args.command == "models":
        cmd_models(args)
    elif args.command == "run":
        asyncio.run(cmd_run(args))
    else:
        cmd_table(args)


if __name__ == "__main__":
    main()
