"""Run the three Vintage Parts Search prompts through Hermes Agent and add up what they cost.

Step 1 asks Hermes to find parts vendors for the Nissan Z31 in a forum thread and write their search
URIs to a markdown file. Step 2 turns that file into a reusable skill, z31_search. Step 3 uses the
skill to look for a fuel pump. Each step is one `hermes -z` one-shot call to a model on Nebius Token
Factory, with web search through Tavily. Hermes keeps its config and the new skill in ./hermes-home,
so your own ~/.hermes is not touched.
"""

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

DEFAULT_BASE_URL = "https://api.tokenfactory.nebius.com/v1/"
DEFAULT_MODEL = "moonshotai/Kimi-K3"
TOOLSETS = "web,file,skills,todo"  # no terminal, code execution or computer use
THREAD = "https://www.zdriver.com/forums/300zx-z31-forums-8/where-buy-parts-300zxs-z31s-20451-printthread/"
VENDOR_FILE = "z31_parts_search_uris.md"

# List price per 1M tokens for moonshotai/Kimi-K3, read from the Token Factory catalog on 2026-12-03.
PRICE_INPUT, PRICE_CACHED_INPUT, PRICE_OUTPUT = 3.00, 0.30, 15.00

STEPS = {
    1: (
        "Use Tavily to extract the list of websites selling parts for the Z31 from the first post in this "
        f"forum thread: {THREAD} Determine which websites are still active and find the search mechanism "
        f"for each. List the search URIs for each site in a markdown file here named {VENDOR_FILE}."
    ),
    2: (
        f"The file {VENDOR_FILE} in this folder lists parts vendors for the Z31 and how to search each one. "
        "Let's create a skill using only the useful parts vendors that we can use to search for z31 parts "
        "in the future. Let's call the skill /z31_search."
    ),
    3: "/z31_search fuel pump",
}


def write_config(home: Path, base_url: str, model: str) -> None:
    home.mkdir(parents=True, exist_ok=True)
    (home / "config.yaml").write_text(
        f"model:\n  provider: custom\n  base_url: {base_url}\n  default: {model}\nweb:\n  backend: tavily\n"
    )


def hermes_command(step: int, usage_file: Path) -> list[str]:
    command = ["hermes", "-z", STEPS[step], "-t", TOOLSETS, "--usage-file", str(usage_file)]
    if step == 3:
        command += ["--skills", "z31_search"]
    return command


def hermes_env(home: Path, base_url: str) -> dict:
    env = dict(os.environ)
    env.update({"HERMES_HOME": str(home), "OPENAI_API_KEY": os.environ["NEBIUS_API_KEY"], "OPENAI_BASE_URL": base_url})
    return env


def run_step(step: int, work: Path, home: Path, base_url: str) -> tuple[str, dict, float]:
    usage_file = work / f"usage-{step}.json"
    started = time.monotonic()
    done = subprocess.run(
        hermes_command(step, usage_file), cwd=work, env=hermes_env(home, base_url), capture_output=True, text=True
    )
    wall = time.monotonic() - started
    usage = json.loads(usage_file.read_text()) if usage_file.exists() else {"failed": True}
    if done.returncode != 0 or usage.get("failed"):
        raise RuntimeError(f"step {step} failed: {(done.stdout + done.stderr).strip()[-400:]}")
    return done.stdout.strip(), usage, wall


def add_usage(totals: dict, usage: dict, wall: float) -> None:
    for key in ("input_tokens", "cache_read_tokens", "output_tokens", "api_calls"):
        totals[key] += usage.get(key) or 0
    totals["wall_seconds"] += wall


def cost_usd(totals: dict) -> float:
    return (
        totals["input_tokens"] * PRICE_INPUT
        + totals["cache_read_tokens"] * PRICE_CACHED_INPUT
        + totals["output_tokens"] * PRICE_OUTPUT
    ) / 1_000_000


def main(argv=None, runner=run_step) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--steps", default="1,2,3", help="comma-separated steps to run, in order")
    parser.add_argument("--work", type=Path, default=Path("work"), help="folder Hermes works in")
    parser.add_argument("--home", type=Path, default=Path("hermes-home"), help="Hermes config and skills folder")
    args = parser.parse_args(argv)

    for name in ("NEBIUS_API_KEY", "TAVILY_API_KEY"):
        if not os.environ.get(name):
            print(f"{name} is not set")
            return 2
    base_url = os.environ.get("NEBIUS_BASE_URL", DEFAULT_BASE_URL)
    home, work = args.home.resolve(), args.work.resolve()
    work.mkdir(parents=True, exist_ok=True)
    write_config(home, base_url, os.environ.get("NEBIUS_MODEL", DEFAULT_MODEL))

    totals = {"input_tokens": 0, "cache_read_tokens": 0, "output_tokens": 0, "api_calls": 0, "wall_seconds": 0.0}
    answer = ""
    for step in [int(s) for s in args.steps.split(",")]:
        answer, usage, wall = runner(step, work, home, base_url)
        add_usage(totals, usage, wall)
        print(f"step {step}: {usage.get('api_calls')} model calls, {wall:.0f} s")

    print(f"Hermes response: {answer}")
    print(
        f"usage: calls={totals['api_calls']} input={totals['input_tokens']} cached={totals['cache_read_tokens']} "
        f"output={totals['output_tokens']}"
    )
    print(f"cost: ${cost_usd(totals):.2f} at list price for the model, wall {totals['wall_seconds']:.0f} s. Tavily usage is billed separately.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
