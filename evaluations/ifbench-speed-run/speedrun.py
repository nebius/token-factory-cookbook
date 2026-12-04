"""Time an IFBench run per provider and print a side-by-side summary.

For every model given on the command line this runs `bench eval ifbench` (OpenBench), measures the
wall-clock time, reads the result from the eval log, and prints accuracy, token counts and output
tokens per second. Give it the same model on two providers to compare how fast each one serves it.
"""

import argparse
import json
import re
import subprocess
import sys
import time
from pathlib import Path

DEFAULT_MODELS = ["nebius/nvidia/Nemotron-3-Ultra-550b-a55b"]
METRICS = ["strict_prompt_accuracy", "strict_instruction_accuracy", "loose_prompt_accuracy", "loose_instruction_accuracy"]


def slug(model: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "-", model).strip("-").lower()


def bench_command(model: str, log_dir: Path, limit: int | None) -> list[str]:
    command = ["bench", "eval", "ifbench", "--model", model, "--log-dir", str(log_dir), "--display", "plain"]
    if limit:
        command += ["--limit", str(limit)]
    return command


def run_bench(model: str, log_dir: Path, limit: int | None) -> float:
    """Run one eval and return the wall-clock seconds it took."""
    started = time.monotonic()
    done = subprocess.run(bench_command(model, log_dir, limit))
    if done.returncode != 0:
        raise RuntimeError(f"bench exited with code {done.returncode} for {model}")
    return time.monotonic() - started


def read_header(log_dir: Path):
    """Return the header of the newest eval log in a folder."""
    from inspect_ai.log import read_eval_log

    logs = sorted(log_dir.glob("*.eval"), key=lambda p: p.stat().st_mtime)
    if not logs:
        raise FileNotFoundError(f"no .eval log in {log_dir}")
    return read_eval_log(str(logs[-1]), header_only=True)


def summarize(model: str, header, wall_seconds: float | None) -> dict:
    """Reduce an eval log header to the numbers the comparison needs."""
    if header.status != "success":
        raise RuntimeError(f"the eval for {model} ended with status {header.status}")
    usage = next(iter(header.stats.model_usage.values()))
    metrics = {}
    for score in header.results.scores:
        for name in METRICS:
            if name in score.metrics:
                metrics[name] = round(score.metrics[name].value, 4)
    output_tokens = usage.output_tokens or 0
    row = {
        "model": model,
        "samples": header.results.completed_samples,
        **metrics,
        "input_tokens": usage.input_tokens or 0,
        "output_tokens": output_tokens,
        "reasoning_tokens": getattr(usage, "reasoning_tokens", None) or 0,
        "wall_seconds": round(wall_seconds, 1) if wall_seconds is not None else None,
        "output_tokens_per_second": round(output_tokens / wall_seconds, 1) if wall_seconds else None,
    }
    return row


def table(rows: list[dict]) -> str:
    columns = [
        ("model", "Model"),
        ("samples", "Samples"),
        ("strict_prompt_accuracy", "Strict prompt acc."),
        ("loose_prompt_accuracy", "Loose prompt acc."),
        ("output_tokens", "Output tokens"),
        ("wall_seconds", "Wall time (s)"),
        ("output_tokens_per_second", "Output tokens/s"),
    ]
    lines = ["| " + " | ".join(title for _, title in columns) + " |", "|" + "---|" * len(columns)]
    for row in rows:
        lines.append("| " + " | ".join("n/a" if row.get(key) is None else str(row[key]) for key, _ in columns) + " |")
    return "\n".join(lines)


def main(argv=None, runner=run_bench, reader=read_header) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("models", nargs="*", default=DEFAULT_MODELS, help="OpenBench model IDs, provider prefix included")
    parser.add_argument("--limit", type=int, default=None, help="run only the first N of the 300 samples")
    parser.add_argument("--out", type=Path, default=Path("runs"), help="folder for logs and the summary")
    parser.add_argument("--summarize-only", action="store_true", help="read existing logs; make no requests")
    args = parser.parse_args(argv)

    rows = []
    for model in args.models:
        log_dir = args.out / slug(model)
        wall = None if args.summarize_only else runner(model, log_dir, args.limit)
        rows.append(summarize(model, reader(log_dir), wall))

    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "summary.json").write_text(json.dumps(rows, indent=2) + "\n")
    (args.out / "summary.md").write_text(table(rows) + "\n")
    print("IFBench speed run:")
    print(table(rows))
    return 0


if __name__ == "__main__":
    sys.exit(main())
