# /// script
# requires-python = ">=3.11"
# dependencies = ["requests>=2.32.4,<3"]
# ///
"""Score the saved comparison for free. Use --live to call the providers."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
import csv
from dataclasses import dataclass, field
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import re
import time

from prepare import DIGESTS
from report import READERS, TAG, read_rows

LIMIT = 5.0


def score(rows, name):
    return sum(row[name] == row["label"] for row in rows)


def replay():
    rows = read_rows(Path(__file__).with_name("recorded.csv"))
    index = {r["id"]: r for r in rows}
    print("Recorded • 2026-12-22 UTC • 4 batches of 40 • no model calls")
    print(f"{'Reader':<24}{'Tag':>4}   {'Correct':>8}   Accuracy")
    for name, title in READERS.items():
        hits = score(rows, name)
        tag = "".join(index[k][name] for k in TAG)
        print(f"{title:<24}{tag:>4}   {hits:>4}/160   {hits / len(rows):>7.2%}")
    print("Tag = three selected letters within the test set. Expected BCN.")
    misses = [r for r in rows if r["tuned"] != r["label"]]
    print("LoRA misses (expected → predicted)")
    print("  ".join(f"{r['id']} {r['label']}→{r['tuned']}" for r in misses))


def load_public(filename):
    raw = (Path("data") / filename).read_bytes()
    if hashlib.sha256(raw).hexdigest() != DIGESTS[filename]:
        raise ValueError(f"Unexpected {filename}. Run prepare.py.")
    return raw.decode("utf-8")


def blind(rows):
    return [{"id": r["id"], "x": r["x"]} for r in rows]


def parse(text, ids):
    predictions = {}
    for line in text.strip().splitlines():
        match = re.fullmatch(r"([A-D][0-9]{3})\s+([A-Z])", line.strip())
        if not match or match[1] in predictions:
            raise ValueError("Malformed or duplicate prediction.")
        predictions[match[1]] = match[2]
    if set(predictions) != set(ids):
        raise ValueError("Missing or extra predictions.")
    return predictions


def prices():
    rates = []
    for key in ("CPU_USD_PER_HOUR", "GIB_USD_PER_HOUR"):
        rate = float(os.environ.get(key) or "0")
        if not 0 < rate < math.inf:
            raise ValueError(f"Set {key} to a positive estimate for your project.")
        rates.append(rate)
    return rates


def compute_usd(meter, rates):
    cpu, ram = rates
    gib = meter["peak_kib"] / 1048576
    return (cpu * meter["cpu_seconds"] + ram * gib * meter["wall_seconds"]) / 3600


@dataclass
class Stats:
    seconds: float = 0
    usd: float = 0
    predictions: dict = field(default_factory=dict)

    def add(self, reply):
        preds, seconds, amount = reply
        if (not 0 <= amount < math.inf or not 0 < seconds < math.inf
                or self.predictions.keys() & preds.keys()):
            raise ValueError("Invalid usage or repeated scans.")
        self.seconds += seconds
        self.usd += amount
        self.predictions.update(preds)


def run_batch(model, rows, prefix, readers, rates, previous):
    if model in readers:
        start = time.monotonic()
        result = readers[model].predict(rows)
        elapsed = time.monotonic() - start
        # Guest meters are cumulative and include model loading and idle time.
        usd = compute_usd(result["meter"], rates)
        return result["predictions"], elapsed, usd - previous
    import frontier
    prompt = prefix + "".join(r["id"] + "," + ",".join(map(str, r["x"])) + "\n" for r in rows)
    answer = frontier.predict(model, prompt)
    return parse(answer["text"], [r["id"] for r in rows]), answer["elapsed_s"], answer["cost_usd"]


def batches(scans, mode):
    if mode == "tag":
        by_id = {r["id"]: r for r in scans}
        return [[by_id[key]] for key in TAG]
    if mode == "ten":
        return [[r] for r in scans[:10]]
    return [scans[i:i+40] for i in range(0, len(scans), 40)]


def at_limit(stats):
    return round(math.fsum(s.usd for s in stats.values()), 12) >= LIMIT


def live(mode, qwen_only):
    import frontier
    from sandbox import Reader, verify_adapter

    rates = prices()
    scans = [json.loads(s) for s in load_public("scans.jsonl").splitlines()]
    prefix = load_public("prompt.txt")
    verify_adapter(Path("adapter"))
    if not qwen_only:
        for model in frontier.MODELS:
            frontier.check(model)
    names = ["stock", "tuned"] if qwen_only else list(READERS)
    stats = {k: Stats() for k in names}
    work = batches(scans, mode)
    print("Live • starting two Token Factory CPU sandboxes", flush=True)
    with ExitStack() as stack, ThreadPoolExecutor(max_workers=len(names)) as pool:
        readers = {k: stack.enter_context(Reader(tuned=k == "tuned")) for k in ("stock", "tuned")}
        destination = Path("runs") / datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        destination.mkdir(parents=True)
        for name, reader in readers.items():
            print(f"{READERS[name]} operation {reader.operation}", flush=True)
        print("Scan   Key  " + "  ".join(f"{READERS[k]:>21}" for k in names), flush=True)
        scored = []
        try:
            for group in work:
                # Barrier between rounds. Never enqueue a new round after $5 total.
                if at_limit(stats):
                    break
                payload = blind(group)
                jobs = {k: pool.submit(run_batch, k, payload, prefix, readers, rates, stats[k].usd)
                        for k in names}
                for k in names:
                    stats[k].add(jobs[k].result())
                for row in group:
                    choices = {k: stats[k].predictions[row["id"]] for k in names}
                    scored.append({"id": row["id"], "label": row["label"], **choices})
                    cells = [f"{choices[k]} {'✓' if choices[k] == row['label'] else '×'}" for k in names]
                    print(f"{row['id']}   {row['label']}    " + "  ".join(f"{v:>21}" for v in cells), flush=True)
        except KeyboardInterrupt:
            frontier.cancel_all()
            raise

    print(f"\n{'Reader':<24}Correct   Active    Est. USD    USD/correct")
    for k, s in stats.items():
        hits = score(scored, k)
        each = f"{s.usd/hits:.6f}" if hits else "—"
        print(f"{READERS[k]:<24}{hits:>3}/{len(scored):<3}  {s.seconds:>6.2f}s   {s.usd:>9.6f}    {each:>10}")
    print("Combined estimated inference $%.6f" % sum(s.usd for s in stats.values()))
    if at_limit(stats):
        print("Stopped at the $5 estimated inference threshold.")
    with (destination / "predictions.csv").open("w", newline="") as out:
        writer = csv.DictWriter(out, fieldnames=["id", "label", *names])
        writer.writeheader()
        writer.writerows(scored)
    summary = {k: {"correct": score(scored, k), "n": len(scored), "active_seconds": s.seconds,
                   "estimated_usd": s.usd} for k, s in stats.items()}
    (destination / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    print("Saved", destination)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true", help="Allow paid inference on the selected inputs")
    parser.add_argument("--qwen-only", action="store_true", help="Skip both external CLIs")
    parser.add_argument("--set", choices=["tag", "ten", "all"], help="Live input set (default tag)")
    args = parser.parse_args()
    if not args.live and (args.qwen_only or args.set):
        parser.error("Use --live for fresh predictions. Omit flags to rescore recorded.csv.")
    try:
        if args.live:
            live(args.set or "tag", args.qwen_only)
        else:
            replay()
    except FileNotFoundError as e:
        parser.error(f"Missing {e.filename}. See README.md for setup.")
    except (KeyError, OSError, ValueError, RuntimeError) as e:
        parser.error(str(e))


if __name__ == "__main__":
    main()
