# battle.training + Nebius Token Factory

Build, validate, and locally benchmark a competitive JavaScript bot for [battle.training](https://battle.training/) using open coding models served on [Nebius Token Factory](https://tokenfactory.nebius.com/).

Setting this up with a coding agent? Point it at [AGENTS.md](AGENTS.md).

## What you will build

This recipe connects two open interfaces:

1. **battle.training Streamable HTTP MCP server** (`https://api.battle.training/mcp`) — fetches the current Season 3 (`Combined Arms`) starter controller and controller API specification without requiring an account or API key.
2. **Nebius Token Factory** (`https://api.tokenfactory.nebius.com/v1`) — uses an OpenAI-compatible coding model (`Qwen/Qwen3-Coder-480B-A35B-Instruct` by default) to generate an improved deterministic ES module controller (`hello` / `tick`).
3. **Local simulation harness** (`arena-sim.mjs` + `local-test.mjs`) — validates the generated controller and optionally runs deterministic matches against the `house-starter` baseline using Node.js before uploading to the live ladder.

## Requirements

- Python 3.10+ (`uv` recommended, or `venv` + `pip`)
- Optional: Node.js 20+ (only needed to run the local simulation benchmark; pass `--seeds 0` to skip)
- Optional for live generation: a [Nebius Token Factory](https://tokenfactory.nebius.com/) API key (calling the model incurs standard Token Factory token charges). The `--dry-run` mode and unit tests run with **zero credentials** and make no paid API calls.

## Set your API key

- **Option A, a `.env` file (recommended):** `cp env.example .env`, then replace `your-nebius-token-factory-api-key` with your key. `.env` is git-ignored.
- **Option B, one command only:** prefix a single command with `NEBIUS_API_KEY=your-key` for quick tests (note that the key is recorded in shell history).

## Setup

Using `uv` (no manual install step thanks to PEP 723 inline metadata):

```bash
uv run battle_training_agent.py --dry-run --seeds 0
```

Without `uv` (`venv` + `pip`):

```bash
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
```

## Run

### 1. Verify MCP connectivity without credentials (free)

```bash
uv run battle_training_agent.py --dry-run --seeds 2 --out starter_snapshot.mjs
```

### 2. Generate and benchmark an improved bot with Nebius Token Factory

```bash
uv run --env-file .env battle_training_agent.py \
  --model Qwen/Qwen3-Coder-480B-A35B-Instruct \
  --seeds 4 \
  --vs house-starter,brawler \
  --out my_bot.mjs
```

### 3. Run unit tests

```bash
pytest -q
```

## Expected output

Running `--dry-run --seeds 2` outputs:

```text
[1/4] Connecting to battle.training MCP (https://api.battle.training/mcp)...
      Discovered 21 MCP tools; starter length = 5842 chars.
[2/4] Dry-run mode: skipped Nebius inference. Starter validation issues: none.
[3/4] Wrote starter snapshot to starter_snapshot.mjs.
[4/4] Local benchmark exit=0:
...
```

## Cleanup

Remove generated controller files when finished:

```bash
rm -f generated_controller.mjs starter_snapshot.mjs my_bot.mjs
```

## Limitations

- LLM-generated controllers are non-deterministic across runs; inspect the generated file and run multi-seed local benchmarks (`--seeds 10`) before uploading a version to the public ladder.
- The local benchmark downloads the latest `arena-sim.mjs` and `local-test.mjs` into a temporary directory and removes them on exit.
