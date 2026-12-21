[Cookbook](../../README.md) / IFBench speed run

# IFBench speed run

Time a full [IFBench](https://github.com/allenai/IFBench) run for a model on Nebius Token Factory, and
compare it with the same model on another provider. `speedrun.py` runs
[OpenBench](https://openbench.dev/)'s `bench eval ifbench` once per model you name, measures the
wall-clock time, reads the score and token counts from the eval log, and prints one row per model.

The walkthrough is on [dev.nebius.com](https://dev.nebius.com/cookbook/ifbench-speed-run).
Setting this up with a coding agent? Point it at [AGENTS.md](AGENTS.md).

## Run it

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python -c "import nltk; nltk.download('punkt'); nltk.download('punkt_tab')"
export NEBIUS_API_KEY="your-key"
PATH=".venv/bin:$PATH" .venv/bin/python speedrun.py --limit 5
PATH=".venv/bin:$PATH" .venv/bin/python speedrun.py
```

The first run does 5 of the 300 samples and costs a few cents. The second does all 300. With no
model named, it runs `nebius/nvidia/Nemotron-3.5-Super-VL`.

To compare against a model on another provider, name both. This needs `OPENROUTER_API_KEY` as well:

```bash
PATH=".venv/bin:$PATH" .venv/bin/python speedrun.py \
  nebius/nvidia/Nemotron-3.5-Super-VL \
  openrouter/nvidia/nemotron-3-ultra-550b-a55b:free
```

`requirements.txt` pins three packages below their current major versions and adds four that the
IFBench scorer imports. On December 3, 2026 a bare `pip install openbench` installed a combination
that failed on import (`mcp` 2), then on the first request (`httpx` 0.29 with `openai` 3), then in
the scorer (`nltk` missing).

## What a working run prints

Measured on December 3, 2026, all 300 samples, default OpenBench settings (10 connections):

```
IFBench speed run:
| Model | Samples | Strict prompt acc. | Loose prompt acc. | Output tokens | Wall time (s) | Output tokens/s |
|---|---|---|---|---|---|---|
| nebius/nvidia/Nemotron-3-Ultra-550b-a55b | 300 | 0.7233 | 0.7333 | 1103463 | 493.1 | 2237.7 |
```

That run used 27,136 input tokens and 1,103,463 output tokens, 1,040,884 of them reasoning. At the
list price read on December 3, 2026 ($1.00 per 1M input, $3.00 per 1M output) it cost $3.34.
"Output tokens/s" is all output tokens divided by wall time, across the 10 parallel connections; it
is a throughput figure for the whole run, not the speed of one stream.

The OpenRouter half of the comparison was not run for this recipe. Scores and times vary from run
to run. `runs/summary.json` and `runs/summary.md` hold the same rows.

## Tests

`.venv/bin/python -m pytest -q` checks the summary maths and the command line with fakes. No key and
no network are needed.

## Troubleshooting

- `the eval for ... ended with status error`: `bench` exits 0 even when the eval fails, so the script
  checks the log. Scroll up for the real error; a missing scorer package or missing `nltk` data is the
  usual cause.
- `ModuleNotFoundError: mcp.server.fastmcp` or `unsupported operand type(s) for +: 'float' and 'Timeout'`:
  install from `requirements.txt`, not `pip install openbench` alone.
- `429`: lower the load with `bench`'s `--max-connections`, or request more quota for the model.

`runs/` holds the eval logs, which include every prompt and answer. Delete it and `.venv` when done.
