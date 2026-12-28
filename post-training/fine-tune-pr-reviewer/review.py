# /// script
# requires-python = ">=3.11"
# dependencies = ["requests>=2.32.4,<3"]
# ///
"""Rescore saved decisions locally or get fresh reviews of synthetic changes."""

import argparse
import csv
import hashlib
import json
import math
import os
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from datetime import datetime, timezone
from pathlib import Path
from statistics import median

from cases import LABELS, cases, display_id
from field_checks import aggregate, checks

NAMES = {"astra": "Astra 6.3", "fable": "Fable 5.2", "stock": "Qwen3-1.7B", "tuned": "Qwen3-1.7B + LoRA"}
LIMIT = 5.0
SUITE_SHA = "57676228b14992f10ae35c071179e614e68a447c4eac655f69c871ddb57488e1"


def suite():
    items = cases("reserve")
    prompts = "\n".join(c.prompt() for c in items)
    if hashlib.sha256(prompts.encode()).hexdigest() != SUITE_SHA:
        raise ValueError("The synthetic comparison set changed. Restore cases.py.")
    return {display_id(item.id): item for item in items}


def metrics(rows, name):
    return {
        "correct": sum(r[name] == r["label"] for r in rows),
        "reviews": len(rows),
        "false_approvals": sum(r[name] == "A" and r["label"] != "A" for r in rows),
        "correct_referrals": sum(r[name] == "E" and r["label"] == "E" for r in rows),
        "clean_held": sum(r[name] != "A" and r["label"] == "A" for r in rows),
    }


def summarize(rows, histories=None):
    names = list(histories) if histories else list(NAMES)
    summary = {}
    heading = f"{'Reviewer':<23} {'Exact':>6}  {'False approvals':>15}  {'Correct handoffs':>16}"
    if histories:
        heading += "    Median   Est. USD/PR"
    print(heading)
    for name in names:
        m = metrics(rows, name)
        line = (
            f"{NAMES[name]:<23} {m['correct']:>3}/{len(rows):<2}  "
            f"{m['false_approvals']:>15}  {m['correct_referrals']:>16}"
        )
        if histories:
            replies = histories[name]
            usd = sum(r["cost_usd"] for r in replies)
            m.update(
                estimated_usd=usd,
                usd_per_review=usd / len(rows),
                usd_per_correct=usd / m["correct"] if m["correct"] else None,
                active_s=sum(r["seconds"] for r in replies),
                median_s=median(r["seconds"] for r in replies),
            )
            line += f"  {m['median_s']:>7.2f}s   {m['usd_per_review']:>11.6f}"
        print(line)
        summary[name] = m
    return summary


def offline():
    items = suite()
    from report import read_rows

    rows = read_rows(Path(__file__).with_name("recorded.csv"))
    print("Recorded comparison • 2026-12-23 UTC • 30 synthetic PRs • no model calls")
    summarize(rows)
    example = items["204"]
    print("\n#204", example.contract())
    print(example.patch())
    for k in NAMES:
        print(f"{NAMES[k]:<23} {LABELS[rows[3][k]]}")
    print("Independent test: €180 would be charged as €1.80. Use record.cents.")


def rates():
    values = [float(os.environ.get(k) or 0) for k in ("CPU_USD_PER_HOUR", "GIB_USD_PER_HOUR")]
    if not all(0 < v < math.inf for v in values):
        raise ValueError("Set positive CPU_USD_PER_HOUR and GIB_USD_PER_HOUR estimates.")
    return values


def checked(code, seconds, usd, *, fields=None):
    if code not in LABELS or not 0 < seconds < math.inf or not 0 <= usd < math.inf:
        raise ValueError("Invalid review or usage. No further requests.")
    return dict(verdict=code, seconds=seconds, cost_usd=usd, fields=fields)


def ask(name, prompt, readers, prices, previous):
    if name in readers:
        questions = checks(prompt)
        started = time.monotonic()
        response = readers[name].predict(questions)
        elapsed = time.monotonic() - started
        fields = response["text"]
        if len(fields) != 3 or any(c not in "ABE" for c in fields):
            raise ValueError("Expected three field decisions.")
        meter = response["meter"]
        cpu, ram = prices
        # The sandbox reports cumulative process and memory readings.
        total = (
            cpu * meter["cpu_seconds"] + ram * meter["peak_kib"] / 1048576 * meter["wall_seconds"]
        ) / 3600
        return checked(aggregate(fields), elapsed, total - previous, fields=fields)
    import frontier

    # Each CLI sees the same closed-book instruction and the same synthetic diff.
    preamble = (
        "This is a closed-book classification exercise with fictional paths. "
        "Do not use tools, open files, or seek more information. "
        "Decide from the supplied text alone. Return one uppercase letter only.\n\n"
    )
    result = frontier.predict(name, preamble + prompt)
    return checked(result["text"].strip(), result["elapsed_s"], result["cost_usd"])


class Panel:
    """One outstanding request per reviewer. Stop between rounds at the shared cutoff."""

    def __init__(self, names, readers, prices, pool):
        self.readers, self.prices, self.pool = readers, prices, pool
        self.history = {name: [] for name in names}
        self.cost = {name: 0.0 for name in names}

    def at_limit(self):
        return round(math.fsum(self.cost.values()), 12) >= LIMIT

    def review(self, prompt):
        if self.at_limit():
            raise RuntimeError("Combined estimated inference cost reached $5.")
        jobs = {
            name: self.pool.submit(ask, name, prompt, self.readers, self.prices, usd)
            for name, usd in self.cost.items()
        }
        answers = {}
        for name, job in jobs.items():
            result = job.result()
            self.history[name].append(result)
            self.cost[name] += result["cost_usd"]
            answers[name] = result["verdict"]
        return answers


def run_live(args):
    import frontier
    from sandbox import Reader, verify_adapter

    prices = rates()
    items = suite()
    names = ["stock", "tuned"] if args.qwen_only else list(NAMES)
    verify_adapter(Path("adapter"))
    if not args.qwen_only:
        for name in frontier.MODELS:
            frontier.check(name)
    directory = Path("runs") / datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    directory.mkdir(parents=True)
    print("Live • starting two Token Factory CPU sandboxes", flush=True)
    with ExitStack() as stack, ThreadPoolExecutor(max_workers=len(names)) as pool:
        readers = {k: stack.enter_context(Reader(tuned=k == "tuned")) for k in ("stock", "tuned")}
        for k, reader in readers.items():
            print(f"{NAMES[k]} operation {reader.operation}", flush=True)
        panel = Panel(names, readers, prices, pool)
        try:
            if args.story:
                from story import run_story

                rows = run_story(items["204"], panel.review, merge=args.merge_fixture, step=args.step)
            else:
                selected = list(items) if args.all else ["204", "203", "202"]
                rows = []
                print("PR    " + "  ".join(f"{NAMES[k]:<18}" for k in names), flush=True)
                for key in selected:
                    if panel.at_limit():
                        print("Stopped at the $5 threshold. These results are partial.")
                        break
                    case = items[key]
                    answers = panel.review(case.prompt())
                    rows.append(dict(id=key, label=case.label(), **answers))
                    with (directory / "progress.jsonl").open("a", encoding="utf-8") as progress:
                        entry = {k: h[-1] for k, h in panel.history.items()}
                        print(json.dumps({"id": key, "reviews": entry}), file=progress)
                    print(f"#{key}  " + "  ".join(f"{LABELS[answers[k]]:<18}" for k in names), flush=True)
        except KeyboardInterrupt:
            frontier.cancel_all()
            raise

    print()
    summary = summarize(rows, panel.history)
    print("Estimated combined inference $%.6f" % sum(panel.cost.values()))
    with (directory / "predictions.csv").open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=["id", "label", *names])
        writer.writeheader()
        writer.writerows(rows)
    for filename, data in (("summary", summary), ("requests", panel.history)):
        (directory / (filename + ".json")).write_text(json.dumps(data, indent=2) + "\n")
    print("Saved", directory)
    if args.story:
        return 0 if [r["tuned"] for r in rows] == ["B", "A"] else 1
    return 1 if len(rows) < len(selected) else 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--live", action="store_true", help="Allow billable inference on PRs 204, 203 and 202"
    )
    parser.add_argument("--qwen-only", action="store_true", help="Skip the external CLIs")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--all", action="store_true", help="Review all 30 synthetic changes")
    group.add_argument("--story", action="store_true", help="Review two commits in a temporary repository")
    parser.add_argument("--step", action="store_true", help="Pause before reviewing each commit")
    parser.add_argument(
        "--merge-fixture", action="store_true", help="Allow only a local, disposable fast-forward"
    )
    args = parser.parse_args()
    if not args.live and any(vars(args).values()):
        parser.error("Use --live to make fresh requests. Omit all flags for recorded data.")
    if (args.step or args.merge_fixture) and not args.story:
        parser.error("Use --story with --step or --merge-fixture.")
    try:
        if args.live:
            return run_live(args)
        offline()
        return 0
    except KeyboardInterrupt:
        return 130
    except FileNotFoundError:
        parser.error("Missing adapter, image or recording. Check the setup instructions.")
    except OSError:
        parser.error("I/O or network failure. Check your settings and operation status.")
    except (KeyError, ValueError, RuntimeError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
