[Cookbook](../../README.md) / [Agents](../README.md) / Motorsports Director

# Motorsports Director

A LangChain [deepagent](https://docs.langchain.com/oss/python/deepagents/overview) that watches
Formula 1 live timing and keeps an onboard video player open for every driver on a flying lap. It
reads timing and controls players in [MultiViewer](https://multiviewer.app/) through the
[mvf1](https://pypi.org/project/mvf1/) MCP server, and runs on `zai-org/GLM-5.3-Flash` on Nebius
Token Factory.

The walkthrough is on [dev.nebius.com](https://dev.nebius.com/cookbook/motorsports-director).
`director.py` is the script; `f1_director.ipynb` is the same code as a notebook.
Setting this up with a coding agent? Point it at [AGENTS.md](AGENTS.md).

## What you need

- A Token Factory API key in `NEBIUS_API_KEY`.
- MultiViewer installed and an F1 TV subscription to play video. In the United States F1 TV is part
  of Apple TV.
- Python 3.10 or newer.

## Run it

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
export NEBIUS_API_KEY="your-key"
PATH=".venv/bin:$PATH" .venv/bin/python director.py --check
```

`--check` loads the tools from mvf1, sends one short request to the model, and looks for MultiViewer
on `localhost:10101`. Measured on December 3, 2026 on a machine without MultiViewer:

```
tools from mvf1: 23
Token Factory model: ready
MultiViewer: not running on localhost:10101
```

With MultiViewer open, a session selected, Live Timing open and playback started:

```bash
PATH=".venv/bin:$PATH" .venv/bin/python director.py
```

The agent opens a player for each driver on a flying lap, closes the others, tiles the players
inside the screen area, and prints `Director response:` with what it did. Set `SCREEN_TOP_LEFT` and
`SCREEN_BOTTOM_RIGHT` (for example `0,0` and `3840,2160`) to change the area.

**What was and was not run.** The check above, the offline tests and the dependency install were run
on December 3, 2026. The full run against MultiViewer was not: it needs an F1 TV subscription. This
recipe shows no measured output for it.

`requirements.txt` pins `mcp` below 2. On December 3, 2026 the install line without that pin pulled
`mcp` 2, and `langchain-mcp-adapters` 0.3 failed on import.

## Tests

`.venv/bin/python -m pytest -q` runs 9 tests with a fake agent and a fake model. No key, no network
and no MultiViewer are needed. One test checks that the notebook and the script agree.

## Troubleshooting

- `MultiViewer is not running on localhost:10101`: open MultiViewer and start a session. The script
  stops here on purpose: on December 3, 2026, without this check, the agent asked for live timing
  231 times in about seven minutes and did not stop.
- `ImportError: cannot import name 'RequestContext'`: install from `requirements.txt`.
- `GraphRecursionError`: the agent hit the 60-step cap. Run it again; raise `max_steps` in `direct()`
  for a session with many cars on track.

The script changes MultiViewer's open players and nothing else. Delete `.venv` when done.
