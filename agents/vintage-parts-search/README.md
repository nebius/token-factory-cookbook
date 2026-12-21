[Cookbook](../../README.md) / [Agents](../README.md) / Vintage Parts Search

# Vintage Parts Search

Have [Hermes Agent](https://github.com/NousResearch/hermes-agent) build its own skill for finding
parts for a vintage car, with Kimi K3 on Nebius Token Factory for inference and
[Tavily](https://app.tavily.com/) for web search. The example car is the Nissan Z31 (the 1984-1989
300ZX).

`run_hermes.py` sends three prompts through Hermes's one-shot mode:

1. Read a forum thread that lists Z31 parts vendors, work out which are still active and how each
   one's search works, and write that to `work/z31_parts_search_uris.md`.
2. Turn that file into a reusable skill called `z31_search`.
3. Use the skill: `/z31_search fuel pump`.

The walkthrough, with the interactive setup, is on
[dev.nebius.com](https://dev.nebius.com/cookbook/vintage-parts-search).
Setting this up with a coding agent? Point it at [AGENTS.md](AGENTS.md).

## Run it

Python 3.11 to 3.13 is required by Hermes Agent.

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
export NEBIUS_API_KEY="your-key"
export TAVILY_API_KEY="your-key"
PATH=".venv/bin:$PATH" .venv/bin/python run_hermes.py
```

Hermes's config and the skill it writes go in `./hermes-home`, so your own `~/.hermes` is not
touched. The script gives Hermes only its web, file, skills and to-do tools. It cannot run shell
commands, execute code or control your computer.

`NEBIUS_MODEL` overrides the model (default `moonshotai/Kimi-K3`). `--steps 3` reruns only the
search once the skill exists.

## What a working run prints

Measured on December 3, 2026 with Hermes Agent 0.19.0 and `moonshotai/Kimi-K3` (answer shortened):

```
step 1: 28 model calls, 132 s
step 2: 4 model calls, 13 s
step 3: 10 model calls, 39 s
Hermes response: Z31 fuel pump results (1984-1989 300ZX, VG30E / VG30ET):
...
3) NissanPartsDeal — genuine Nissan OEM
   - 10 fuel pump listings for the 300ZX; key Z31 numbers:
     * 17050-02P05 fuel pump assembly — $325.39 (MSRP $444.76), fits 1984-1989 VG30/VG30T, superseded by A7050-02P00
...
usage: calls=42 input=114455 cached=1235008 output=9096
cost: $0.85 at list price for the model, wall 185 s. Tavily usage is billed separately.
```

An earlier run the same day, with the same three prompts typed by hand, made 64 model calls in
268 s and cost $1.56. The cost is for the model only, at the list price read on December 3, 2026
($3.00 per 1M input tokens, $0.30 cached, $15.00 output).

**Expect different vendors each time.** The two runs disagreed about which vendors are still
active and gave different search URIs for some of them. The vendor list, the search URIs and the
part prices are what the model reported; nobody checked them by hand. Treat the skill as a starting
point and open the links before you buy anything.

[`z31_search/SKILL.md`](z31_search/SKILL.md) is the skill exactly as Hermes wrote it in the run
above. To use it without running steps 1 and 2, copy the `z31_search` folder into
`hermes-home/skills/` and run `run_hermes.py --steps 3`.

## Tests

`.venv/bin/python -m pytest -q` runs 7 tests on the config, the commands, the cost sum and the
committed skill. No key, no network and no Hermes run are needed.

## Troubleshooting

- `NEBIUS_API_KEY is not set` or `TAVILY_API_KEY is not set`: export both in the shell you run from.
- `No inference provider configured`: the Token Factory key did not reach Hermes; check the export.
- `step 1 failed`: read the message after it. A forum or vendor site that blocks automated readers
  can make the first step come back thin; run it again.
- A vendor is missing or marked inactive that you know is live: edit `work/z31_parts_search_uris.md`
  and rerun with `--steps 2,3`.

Delete `.venv`, `work` and `hermes-home` when done.
