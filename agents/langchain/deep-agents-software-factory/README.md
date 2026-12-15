[Cookbook](../../../README.md) / [Agents](../../README.md) / [LangChain](../README.md) / Deep Agents software factory

# Software factory with LangChain Deep Agents

A small software factory you can run on your laptop: three Deep Agents fix a backlog in parallel, a gate made of plain code decides what merges, and a person approves the risky changes.

A **software factory** hands a queue of work to many coding agents at once, and lets something that isn't an agent decide which of their changes ship. Coding agents are good at saying a ticket is done. They're less good at noticing the rules a short ticket leaves out. Here the workers are [LangChain Deep Agents](https://docs.langchain.com/oss/python/deepagents/overview) running `deepseek-ai/DeepSeek-V4.1-Flash-1017` on [Nebius Token Factory](https://tokenfactory.nebius.com/), and the gate runs tests they can't see.

Setting this up with a coding agent? Point it at [AGENTS.md](AGENTS.md).

![The factory floor page: three workers, the gate, the lessons and the approvals during a run](assets/factory_floor.png)

## What you will build

A factory that works through six tickets for a small Python bookshop (`demo_app/`), with a live page in the browser and a terminal front end:

- **Parallel workers:** up to three Deep Agents, each in its own git worktree on its own branch, so they never overwrite each other.
- **A gate made of plain code:** app code only, then up to date with main, then the existing tests pass, then the hidden checks pass. A worker can't talk its way past it.
- **Hidden checks:** one test file per ticket in `hidden_tests/`, outside every worker's folder. They hold the shop's rules that tickets don't spell out: money is in cents, codes and searches ignore case and stray spaces, an empty cart costs nothing.
- **Feedback like a bug report:** a rejected change goes back with the symptom, for example "`apply_discount(40.0, 'save10')` should give 36.0, got 40.0", never the test itself.
- **Merge conflicts handled:** when two workers touch the same code, the second change is redone on the latest main without costing the worker an attempt.
- **A person for risky files:** changes to `shop/pricing.py` wait for **Approve** or **Reject**, in the browser or the terminal.
- **Lessons memory:** every rejection becomes a one-line lesson that later attempts read.
- **A baseline:** the same backlog on one plain Deep Agent with no gate, scored the same way.

### How it works

```text
 backlog.py (6 tickets)
        │
        ▼
     queue ──► worker 1..3 (Deep Agent, own worktree) ──► gate (plain code) ──► approval if risky ──► merge into main
                     ▲                                       │
                     └──── symptoms + a new lesson ──────────┘  (3 rejections: a person takes over)
```

1. Each run copies `demo_app/` into a fresh git repo under `runs/` and gives every ticket its own worktree.
2. Up to three workers fix tickets at once. A worker has the Deep Agents file tools and one extra tool, `run_tests`. Filesystem permissions let it write only inside `/shop`, so it can't edit tests or pytest config, and it can't see `hidden_tests/`.
3. When a worker finishes, its change goes to the gate. The gate checks one change at a time, on a throwaway copy of the code.
4. A failed change goes back with the symptoms, and a model call turns them into one general lesson for every later attempt. After 3 rejections, the ticket is handed back to a person.
5. A passing change merges into main, after approval if it touches a risky file. If main moved while a person was reviewing, the gate checks it again first.
6. At the end, every hidden test runs on the final main branch to score the run.

### Model and configuration

| Setting | Value |
| --- | --- |
| Endpoint | `https://api.tokenfactory.nebius.com/v1/`, through [`langchain-nebius`](https://github.com/nebius/langchain-nebius)'s `ChatNebius` |
| Model | `deepseek-ai/DeepSeek-V4.1-Flash-1017`, override with `MODEL_ID` |
| Sampling | `temperature=0`, `max_tokens=8192`, `reasoning_effort=none` (override with `REASONING_EFFORT`) |
| Cost numbers | `PRICE_INPUT`, `PRICE_CACHED`, `PRICE_OUTPUT` in USD per 1M tokens |
| Workers | `WORKERS` (default 3) |
| Limits | `MAX_ATTEMPTS = 3`, `MAX_CONFLICTS = 3`, `MAX_AGENT_STEPS = 80` in `config.py` |
| Tracing (optional) | `LANGSMITH_TRACING`, `LANGSMITH_API_KEY`: each worker attempt is its own trace, like `ISSUE-1 attempt 2` |

### Project layout

```text
deep-agents-software-factory/
├── app.py             # browser front end: live factory page, or replay a recorded run
├── main.py            # terminal front end
├── backlog.py         # the six tickets and the files that need approval
├── config.py          # model, Token Factory endpoint, prices, limits
├── factory/
│   ├── line.py        # queue, workers, gate order, approvals, lessons, scoring
│   ├── worker.py      # create_deep_agent: prompt, run_tests tool, permissions
│   ├── gate.py        # the checks, run on a throwaway copy of the code
│   ├── workspace.py   # git repo and worktrees
│   └── events.py      # event log, token and cost tracking
├── demo_app/          # the bookshop the factory works on, copied fresh each run
├── hidden_tests/      # one file per ticket, never seen by the workers
├── sample_run/        # the recorded run behind the replay button
├── ui/index.html      # the factory page
├── tests/             # offline tests, and a known-good fix for every ticket
├── assets/            # screenshot
├── env.example
├── pyproject.toml
└── uv.lock
```

## Requirements

- Python 3.11 or newer
- [uv](https://docs.astral.sh/uv/)
- git
- A Token Factory API key from [tokenfactory.nebius.com](https://tokenfactory.nebius.com/)

**Paid calls.** Live runs from `main.py` or `app.py` call Token Factory. In the recorded results below, a full factory run averaged $0.027 and a plain-agent run $0.006. The replay button and the offline tests make no calls. The recipe changes nothing outside this folder: every run works on its own copy of the bookshop under `runs/`.

## Set your API key

- **Option A, a `.env` file (recommended):** `cp env.example .env`, then put your key after `NEBIUS_API_KEY=`. The file is git-ignored.
- **Option B, one command only:** put `NEBIUS_API_KEY=your-key` in front of the run command, for example `NEBIUS_API_KEY=your-key uv run main.py`. Use this for quick tests only, because the key lands in your shell history.

Everything else in `env.example` is optional. If you change `MODEL_ID`, set the `PRICE_*` values to that model's prices so the cost numbers stay right.

## Setup

From this directory:

```bash
uv sync
```

Without uv:

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install "deepagents>=0.7.42" "langchain-nebius>=0.1.3" "pytest>=9.2.0" "python-dotenv>=1.2.4" "rich>=15.0.0"
```

Then use `python` where these steps say `uv run`, for example `python main.py`.

## Run

### Watch it in your browser

```bash
uv run app.py
```

This opens `http://127.0.0.1:8810`. Tick the tickets, press **Run factory**, and watch the workers, the gate and the lessons live. When a change touches `shop/pricing.py`, an approval card shows the diff with **Approve** and **Reject**. No key yet? Press **▶ Replay recorded run** to watch a real recorded run at its real speed.

### Run it in your terminal

```bash
uv run main.py                   # all six tickets, three workers
uv run main.py --issues 2,5      # only some tickets
uv run main.py --auto-approve    # don't stop to ask about payments code
uv run main.py --plain           # the baseline: one plain Deep Agent, no gate
```

The terminal prints each worker's tool calls, every gate check, lessons and merges, asks you before merging a payments change, and ends with a table of which tickets the hidden tests say are really fixed.

Every run is saved in `runs/<time>-<mode>/`: the repo the agents worked on, `events.jsonl`, `lessons.md` and `summary.json`.

### Recorded results

`deepseek-ai/DeepSeek-V4.1-Flash-1017` on Token Factory, same tools and six tickets, 3 runs each, scored with every hidden test on the final main branch. Recorded by the author during development in December 2026:

| | Plain Deep Agent | Factory |
| --- | --- | --- |
| Tickets really fixed | 2 / 18 | **17 / 18** |
| Broken changes shipped as done | 16 | **0** |
| Avg time / cost per run | 46s / $0.006 | 151s / $0.027 |

The one ticket the factory didn't fix went back to a person instead of being merged. `sample_run/` holds one factory run: 5 of 6 fixed, 9 changes caught by the gate, ISSUE-5 handed back, $0.027 in 202s. Your numbers will vary with the model's load and your machine.

## Validate

The offline tests make no Token Factory calls and need no credentials:

```bash
uv sync --frozen
uv run pytest
```

The 34 tests cover:

- the hidden checks: each fails on the original bookshop and passes on the known-good fix in `tests/solution/`
- the gate: a good fix merges, a half fix goes back with symptoms and a lesson, editing tests, adding a root `conftest.py` or touching git's own files (`.gitignore`, `.gitattributes`, any case) is refused, a nested git repo is refused, the gate only tests committed files, an empty change is refused, a conflict goes back as a conflict
- approvals: a payments change waits for a person, the browser can unblock it, a stale approval token is refused, the reviewer always sees the payments diff first and as text, and a cut diff says so
- git plumbing: parallel worktrees, an inherited `GIT_DIR` is ignored, test runs leave nothing in the worktree
- the browser page: it refuses other hosts and cross-site requests

What was verified for this cookbook copy:

- The 34 offline tests pass with Python 3.12 on macOS, using the committed `uv.lock`, and `pip-audit` finds no known vulnerabilities in the locked dependencies.
- `app.py` serves the page and replays `sample_run/` with no key.
- The recorded results come from the author's runs against Token Factory in December 2026. Live Token Factory calls were not re-run for this cookbook copy. Run `uv run main.py --issues 1` to confirm your key's model access and cost.

## Limitations and cleanup

- **The hidden checks define "done".** The factory is only as good as they are. A rule nobody wrote a check for can still ship broken.
- **Approval is by file.** Only changes to a file in `RISKY_PATHS` wait for a person. A change elsewhere that alters what pricing does, say a new module that patches `shop.pricing`, merges once the hidden checks pass. List every file that can change risky behaviour, or require approval for every change.
- **It runs generated code.** The gate runs each change's tests on a throwaway copy in a temporary folder, and workers can only write inside `shop/`, but the code still runs as your user. This is a guard, not a sandbox. Only point the factory at code you'd run yourself, and use a container for anything else.
- **Local demo.** `app.py` binds to `127.0.0.1` with no authentication. It answers only requests for `127.0.0.1` or `localhost`, and takes runs and approvals only from same-origin JSON requests, so other websites can't start runs on your key or approve a change. Keep it on localhost.
- **Small backlog.** Six tickets on a tiny codebase. Real repos have slower test suites, so the gate takes longer.

### Customize it

| What to change | Where |
| --- | --- |
| Model, prices, workers | `MODEL_ID`, `PRICE_*`, `WORKERS` in `.env` |
| Tickets | `ISSUES` in `backlog.py` |
| Files that need approval | `RISKY_PATHS` in `backlog.py` |
| Where workers may write | `APP_DIR` in `backlog.py`, `WORKER_PERMISSIONS` in `factory/worker.py` |
| Worker instructions | `WORKER_PROMPT` in `factory/worker.py` |
| Gate checks | `Factory._check` in `factory/line.py`, `factory/gate.py` |
| Attempts and step limits | `MAX_ATTEMPTS`, `MAX_CONFLICTS`, `MAX_AGENT_STEPS` in `config.py` |

To use it on your own code, point `DEMO_APP` in `config.py` at your repo, write your tickets in `backlog.py`, change the test command in `factory/gate.py`, list your risky files, and write a hidden test file per ticket.

The recipe creates no cloud resources. To remove recorded runs and the environment:

```bash
rm -rf runs .venv .env
```

## Source and license

Built by [Shivam Katare](https://github.com/Shivam-Katare) for [Awesome AI Apps](https://github.com/Arindam200/awesome-ai-apps/tree/139c8a8984cc471b137f26525eb0bbdc42978e1c/advance_ai_agents/deep_agents_software_factory) (MIT), imported from revision `139c8a8`. Cookbook changes: the README and `AGENTS.md` follow the cookbook's templates, the environment template is `env.example`, `uv.lock` is committed, the browser page now refuses other hosts and cross-site requests, the approval diff can no longer be hidden or cut silently, and the gate tests only what would merge (all with tests).

Released under this repository's [MIT license](../../../LICENSE).
