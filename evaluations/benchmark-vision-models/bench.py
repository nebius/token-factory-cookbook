"""Replay the 65-page comparison or run fresh PDF extractions on Token Factory."""

import argparse
import csv
import json
import os
import re
import time
from collections import Counter, defaultdict
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from statistics import mean, median

import inputs
import models
from custom.run import STOP_BATCH, call, load_prices, serialize, spending
from inputs import DATA, LIMIT, PAGES, RUNS

# ParseBench 2 weights. Each of the six capabilities contributes 1/6 overall.
WEIGHTS = {
    "text": {"text": 1},
    "formatting": {
        "text_format": 3 / 4,
        "headings": 1 / 8,
        "strikeout": 1 / 16,
        "underline": 1 / 16,
    },
    "tables": {
        "tables": 1 / 2,
        "complex_table_headers": 1 / 8,
        "financial_tables": 1 / 8,
        "insurance_filing_tables": 1 / 8,
        "dense_tables": 1 / 8,
    },
    "charts": {"charts": 1},
    "layout": {"layout": 1},
    "forms": {"forms": 7 / 8, "fillable_forms": 1 / 8},
}


def aggregate(rows):
    groups = defaultdict(list)
    for row in rows:
        subset = PAGES[row["page"]]["subset"]
        groups[subset].append(row["score"] or 0)
        if subset == "text":
            groups["text_format"].append(row["text_format"] or 0)
    parts = {
        name: sum(weight * mean(groups[sub]) for sub, weight in weights.items())
        for name, weights in WEIGHTS.items()
    }
    return {
        k: round(v, 5) for k, v in {"overall": mean(parts.values()), **parts}.items()
    }


def csv_rows(filename):
    with (DATA / filename).open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))


def recorded():
    """Recompute the aggregate from recorded page scores, without any model output."""
    rows = csv_rows("recorded.csv")
    expected = csv_rows("overview.csv")
    pairs = {(r["model"], r["page"]) for r in rows}
    if (
        len(rows) != 715
        or len(pairs) != 715
        or len(expected) != 11
        or len(PAGES) != 65
        or pairs != {(r["model"], p) for r in expected for p in PAGES}
        or set(Counter(p["subset"] for p in PAGES.values()).values()) != {5}
    ):
        raise ValueError("Expected 11 endpoints and 65 unique pages, five per subset")
    for row in rows:
        ok = row["completion"] == "ok"
        if row["completion"] not in {"ok", "truncated", "error", "empty"}:
            raise ValueError("Unknown recorded outcome")
        for key in ("score", "text_format", "estimated_usd", "seconds"):
            row[key] = float(row[key]) if row[key] else None
        for k in ("score", "text_format"):
            required = ok and (k == "score" or PAGES[row["page"]]["subset"] == "text")
            if (row[k] is not None) != required or (
                required and not 0 <= row[k] <= 100
            ):
                raise ValueError(f"Unexpected {k} for {row['page']}")
    for ref in expected:
        sample = [r for r in rows if r["model"] == ref["model"]]
        if any(float(ref[k]) != v for k, v in aggregate(sample).items()) or sum(
            r["completion"] == "ok" for r in sample
        ) != int(ref["scored"]):
            raise ValueError("Recorded scores disagree with the published aggregates")
    return rows


def report(rows, folder=None):
    grouped = defaultdict(list)
    for row in rows:
        row["strict_credit"] = row["score"] or 0
        row["subset"] = PAGES[row["page"]]["subset"]
        grouped[row["model"]].append(row)
    summaries = []
    for model, sample in grouped.items():
        costs = [r["estimated_usd"] for r in sample if r["estimated_usd"] is not None]
        summary = {
            "model": model,
            "completed": sum(r["completion"] == "ok" for r in sample),
            "planned": len(sample),
            "median_seconds": round(median(r["seconds"] for r in sample), 3),
            "priced": len(costs),
            "estimated_usd": round(sum(costs), 9)
            if len(costs) == len(sample)
            else None,
        }
        if len(sample) == len(PAGES) and {r["page"] for r in sample} == set(PAGES):
            summary.update(aggregate(sample))
        summaries.append(summary)
    summaries.sort(key=lambda r: -r.get("overall", 0))
    print(
        "Endpoint                                  Finished    Overall   Median s   Est. USD"
    )
    for s in summaries:
        n = f"{s['completed']}/{s['planned']}"
        overall = f"{s['overall']:.2f}" if "overall" in s else "—"
        usd = (
            f"{s['estimated_usd']:.5f}" if s["estimated_usd"] is not None else "unknown"
        )
        print(
            f"{s['model']:<42}{n:>8}{overall:>11}{s['median_seconds']:>11.2f}{usd:>11}"
        )
    if summaries and all("overall" in s for s in summaries):
        print()
        print(f"{'Endpoint':<42}" + "".join(f"{k.title():>11}" for k in WEIGHTS))
        for summary in summaries:
            print(
                f"{summary['model']:<42}"
                + "".join(f"{summary[k]:>11.2f}" for k in WEIGHTS)
            )
    elif folder is None or len(rows) <= 12:
        for r in rows:
            print(r["model"], r["page"], r["completion"], "credit", r["strict_credit"])
    if folder:
        for name, records in (("pages", rows), ("summary", summaries)):
            with (folder / f"{name}.csv").open("w", encoding="utf-8", newline="") as f:
                writer = csv.DictWriter(f, fieldnames=list(records[0]))
                writer.writeheader()
                writer.writerows(records)
        print(f"Saved pages.csv and summary.csv in {folder}")
    return summaries


def score(folder):
    from metric import grade

    plan = json.loads((folder / "plan.json").read_bytes())
    if plan["study"] != inputs.REV or plan["prompts"] != inputs.PROMPTS:
        raise ValueError("This run used a different dataset or prompt version")
    rows = []
    for i, model in enumerate(plan["models"]):
        for slug in plan["pages"]:
            page = PAGES[slug]
            result = json.loads((folder / f"{i}-{slug}.json").read_bytes())
            if (result["model"], result["page"]) != (model, slug):
                raise ValueError("Wrong model or page in local receipt")
            state = result["status"]
            value = secondary = None
            if state == "ok":
                inputs.references(slug)
                value, secondary = grade(
                    inputs.CACHE,
                    page,
                    page["hashes"]["image_px"],
                    model,
                    result["content"],
                )
            cost = spending([result], plan["prices"].get(model), 0)["cost_usd"]
            rows.append(
                {
                    "model": model,
                    "page": slug,
                    "completion": state,
                    "score": value,
                    "text_format": secondary,
                    "estimated_usd": cost,
                    "seconds": result["seconds"],
                }
            )
    return report(rows, folder)


def run(args, pages):
    requested = args.model
    if len(set(requested)) != len(requested) or not all(
        re.fullmatch(r"[a-zA-Z0-9][\w./:-]*", m) for m in requested
    ):
        raise ValueError("Choose distinct model IDs from the live catalog")
    folder = RUNS / args.name
    if folder.exists():
        raise ValueError(
            "Choose a fresh --name or score the saved run. Existing replies are never overwritten."
        )
    prices = load_prices(args.prices, requested)
    count = len(requested) * len(pages)
    print(
        f"Endpoints: {len(requested)}. Pages: {len(pages)}. Requests: {count}. "
        f"Up to {count * LIMIT:,} output tokens plus input. No automatic retries."
    )
    if not args.execute:
        print("Dry run. No requests. Add --execute to send pages and incur charges.")
        return
    # Fail before submitting any billable requests on an incomplete setup.
    import metric  # noqa: F401

    for slug in pages:
        inputs.references(slug)
        inputs.image(slug)
    key = os.getenv("NEBIUS_API_KEY", "").strip()
    if not re.fullmatch(r"[!-~]+", key):
        raise ValueError("Set NEBIUS_API_KEY locally before a live run")
    accessible = {
        row["id"] for row in models.get(models.API, "/v1/models", key)["data"]
    }
    unavailable = set(requested) - accessible
    if unavailable:
        raise ValueError(f"Models unavailable to this account: {sorted(unavailable)}")
    folder.mkdir(parents=True, mode=0o700)
    plan = {
        "study": inputs.REV,
        "prompts": inputs.PROMPTS,
        "models": requested,
        "pages": pages,
        "max_tokens": LIMIT,
        "temperature": 0,
        "timeout": 290,
        "prices": prices,
        "started": datetime.now(UTC).isoformat(),
    }
    (folder / "plan.json").write_text(
        json.dumps(plan, indent=2) + "\n", encoding="utf-8"
    )
    for i, model in enumerate(requested):
        for slug in pages:
            body = inputs.request(model, slug)
            start = time.monotonic()
            result = call(body, key, 290)
            result.update(
                seconds=round(time.monotonic() - start, 3),
                model=model,
                page=slug,
                request_sha256=sha256(serialize(body).encode()).hexdigest(),
            )
            text = result.get("content")
            if isinstance(text, list):
                text = "".join(
                    c["text"]
                    for c in text
                    if isinstance(c, dict) and isinstance(c.get("text"), str)
                )
                result["content"] = text
            if result["status"] == "ok" and (
                not isinstance(text, str) or not text.strip()
            ):
                result["status"] = "empty"
            (folder / f"{i}-{slug}.json").write_text(
                json.dumps(result, indent=2) + "\n", encoding="utf-8"
            )
            print(model, slug, result["status"], flush=True)
            if result["status"] in STOP_BATCH:
                raise ValueError(
                    "Check credentials, billing, image support and model ID. Batch stopped."
                )
    score(folder)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    commands = parser.add_subparsers(dest="command", required=True)
    replay = commands.add_parser("replay", help="Aggregate recorded scores offline")
    replay.add_argument("--model", action="append", help="Historical endpoint ID")
    replay.add_argument("--page", action="append", choices=PAGES, metavar="ID")
    prepare = commands.add_parser("prepare", help="Fetch and render the sample locally")
    live = commands.add_parser(
        "run", allow_abbrev=False, help="Plan or run a new comparison"
    )
    rescore = commands.add_parser("score", help="Regrade an existing live run locally")
    for sub in (prepare, live):
        which = sub.add_mutually_exclusive_group(required=True)
        which.add_argument("--page", action="append", choices=PAGES, metavar="ID")
        which.add_argument(
            "--all-pages", action="store_true", help="Select all 65 pages"
        )
    for sub in (live, rescore):
        sub.add_argument("--name", required=True, help="Local run ID")
    live.add_argument(
        "--model", action="append", required=True, help="Repeat for each endpoint"
    )
    live.add_argument("--prices", type=Path, help="List prices exported by models.py")
    live.add_argument(
        "--execute", action="store_true", help="Send paid requests to Token Factory"
    )
    args = parser.parse_args()
    if args.command in {"run", "score"} and not re.fullmatch(
        r"[a-zA-Z0-9][\w-]{0,79}", args.name
    ):
        parser.error(
            "Use a short run name with letters, digits, underscores or hyphens"
        )
    if args.command == "score":
        return score(RUNS / args.name)
    pages = args.page or list(PAGES)
    if len(set(pages)) != len(pages):
        parser.error("Duplicate page")
    if args.command == "prepare":
        return inputs.prepare(pages)
    if args.command == "replay":
        rows = recorded()
        print(
            "Verified 715 recorded outcomes, 65 pages, 13 subsets. No inference or regrading."
        )
        if set(args.model or []) - {r["model"] for r in rows}:
            parser.error("Unknown recorded endpoint")
        return report(
            [
                r
                for r in rows
                if r["page"] in pages and (not args.model or r["model"] in args.model)
            ]
        )
    return run(args, pages)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, KeyError) as e:
        raise SystemExit(str(e)) from None
