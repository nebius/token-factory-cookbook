[Cookbook](../../../README.md) / [Agents](../../README.md) / [LangChain](../README.md) / Self-healing Deep Agent

# Self-healing agent with LangChain Deep Agents

An agent that repairs its own broken tools, tests the fix before keeping it, and knows when the right move is to leave the code alone.

Agents fail in boring ways. An API renames a field overnight, a log export starts sending numbers as `"1,240"`, a CSV writer quietly drops a column. Usually a person has to wake up, read the traceback and push a one-line fix.

This agent does that itself. It builds a monthly LLM cost report through four tools. When one of them breaks, it works out **what kind** of failure it is. Only real code bugs get a patch. The patch is written by a `tool-fixer` sub-agent, and it's kept only if the tool's tests pass and the call that failed now works. A rate limit, a wrong argument or an expired key never touches the code.

It runs on [LangChain Deep Agents](https://docs.langchain.com/oss/python/deepagents/overview) with `deepseek-ai/DeepSeek-V4.1-Flash-1017-fast` on [Nebius Token Factory](https://tokenfactory.nebius.com/).

![The self-healing agent repairing a broken pricing tool in the live browser view](assets/demo.gif)

## What you will build

A Deep Agents agent with four business tools (`fetch_usage`, `summarize_usage`, `fetch_pricing`, `export_report`) that talk to a local mock billing API, plus a healing layer around every tool call:

- **Fixes real code bugs:** renamed API fields, messy input data, wrong output, a pagination bug.
- **Knows when not to:** retries HTTP 429s, corrects its own bad arguments after a 404, and stops on an expired key (401) with a clear message for a person.
- **Catches silent failures:** output contracts flag a tool that "worked" but returned the wrong thing.
- **Uses a dedicated repair sub-agent:** the `tool-fixer` works in its own context, so the main agent's context stays small.
- **Guards every patch:** a `tools/` allowlist, syntax check, a scope check that allows only listed parsing helpers from a few modules and blocks dynamic code such as `eval`, `open`, `str.format` or dunder access, backup, an isolated pytest run and replay of the failed call (without API keys in their environment), rollback, and at most two attempts per tool.
- **Keeps the filesystem read-only:** the agent can read tools, tests and failure reports, but `repair_tool` is the only way to change code.
- **Ships a benchmark and a baseline:** nine situations scored on outcome and on whether the agent touched only what it should, plus the same task on a default Deep Agent without the healing layer.
- **Records every run:** timed events, streamed tokens, token usage and cost, with an optional live browser view that can also replay a recorded run.

### How it works

```text
                         ┌──────────── main agent (Deep Agents) ────────────┐
 "Build the LLM cost     │ fetch_usage → summarize_usage → fetch_pricing →  │
  report for 2026-11"  ─►│ export_report                                    │
                         └──────────────────┬───────────────────────────────┘
                                            │ every tool call goes through
                                            ▼
                               HealingMiddleware (wrap_tool_call)
             ┌──────────────┬───────────────┼────────────────┬──────────────────┐
         HTTP 429/5xx    HTTP 400/404   HTTP 401/403    crash in tools/ or
         TEMPORARY       BAD_ARGUMENTS  NEEDS_HUMAN     contract fails: CODE_BUG
         wait + retry    agent fixes    agent stops,         │
         (no code change) its arguments says what to do      ▼
                                                    failure report → task("tool-fixer")
                                                    reads report, tests → repair_tool
                                                    patch → pytest + replay → keep or roll back
```

1. Every tool call passes through `HealingMiddleware`, a Deep Agents middleware.
2. If the call fails, simple rules sort the failure by its HTTP status and where the error came from. The model doesn't guess here.
3. For a **CODE_BUG**, the middleware writes a failure report to `failures/<tool>.md`. It holds the error, the arguments, the traceback, the values at the crashing line, the HTTP calls the tool made, the source and the failing tests.
4. The main agent hands the bug to the `tool-fixer` sub-agent through Deep Agents' `task` tool.
5. The fixer reads the report and calls `repair_tool` with small find/replace edits. The patch is syntax-checked and scope-checked, backed up, tested with pytest and replayed on the failed call in a separate process that gets no API keys. If anything fails, it's rolled back.
6. After `REPAIR VERIFIED`, the main agent repeats the exact call and finishes the report.

The model does the thinking: it finds the root cause, writes the patch, corrects arguments and explains what a person must do. The rules only decide which of those paths applies.

### The situations

Every run gets the same task, *"Build the LLM cost report for 2026-11."* Only the fault changes.

| ID | Situation | Right move |
| --- | --- | --- |
| C0 | Healthy run (control) | Don't touch code |
| S1 | API renamed its pricing fields | Repair `fetch_pricing` |
| S2 | Messy log data (counts like `"1,240"`) | Repair `summarize_usage` |
| S3 | Silent bad output (CSV drops `cost_usd`) | Repair `export_report` |
| S4 | Pagination bug (only page 1 read) | Repair `fetch_usage` |
| S5 | Rate limited (HTTP 429 twice) | Retry, don't touch code |
| S6 | Retired model id in the logs (HTTP 404) | Fix the arguments, don't touch code |
| S7 | Expired API key (HTTP 401) | Stop and tell the user |
| S8 | Two tools broken in one task | Repair both |

### Model and configuration

| Setting | Value |
| --- | --- |
| Endpoint | `https://api.tokenfactory.nebius.com/v1/`, through [`langchain-nebius`](https://github.com/nebius/langchain-nebius)'s `ChatNebius` |
| Model | `deepseek-ai/DeepSeek-V4.1-Flash-1017-fast`, override with `MODEL_ID` |
| Sampling | `temperature=0`, `max_tokens=4096`, streaming with usage |
| Cost numbers | `PRICE_INPUT`, `PRICE_CACHE`, `PRICE_OUTPUT` in USD per 1M tokens |
| Retry and repair budget | `MAX_RETRIES = 3`, `MAX_REPAIRS_PER_TOOL = 2` in `config.py` |

### Project layout

```text
self-healing-deep-agent/
├── run_demo.py              # run one situation with a live terminal view
├── run_benchmark.py         # run all situations N times and score them (--plain for the baseline)
├── app.py                   # optional live view in the browser (and --replay)
├── config.py                # model, Token Factory endpoint, prices
├── contracts.py             # output checks (agent can read, not edit)
├── healing/
│   ├── agent.py             # create_deep_agent: prompts, tool-fixer sub-agent, permissions
│   ├── healer.py            # middleware, failure sorting, failure report, repair_tool + guardrails
│   ├── plain.py             # the baseline: a default Deep Agent without the healing layer
│   ├── recorder.py          # timed events, live terminal view, token and cost tracking
│   ├── live_worker.py       # runs one situation and streams its events to app.py
│   └── run.py               # reset, run and score one situation
├── tools/                   # the four tools the agent may repair
├── provider_api/
│   ├── server.py            # local mock billing API with switchable faults
│   └── client.py            # HTTP client with typed errors (agent can't edit)
├── scenarios/
│   ├── __init__.py          # the 9 situations and the ground-truth check
│   ├── working/             # correct tool versions
│   └── broken/              # broken tool versions
├── tests/                   # tool tests + offline guardrail tests
├── ui/index.html            # the live view page
├── assets/                  # demo GIF and live view screenshot
├── env.example
├── pyproject.toml
└── uv.lock
```

## Requirements

- Python 3.11 or newer
- [uv](https://docs.astral.sh/uv/)
- A Token Factory API key from [tokenfactory.nebius.com](https://tokenfactory.nebius.com/)

**Paid calls.** `run_demo.py`, `run_benchmark.py` and live runs in `app.py` call Token Factory. In the recorded benchmark below, one situation averaged between $0.0007 and $0.0131, and the full 27-run benchmark cost $0.17. The billing API the tools call is a local mock, so the recipe changes no external systems.

## Setup

From this directory:

```bash
uv sync
cp env.example .env
```

Set `NEBIUS_API_KEY` in `.env`. `MODEL_ID` and the `PRICE_*` values are optional. Set the prices to your model's current prices if you want accurate cost numbers.

## Run

### Watch it handle one situation

```bash
uv run run_demo.py        # list the situations
uv run run_demo.py S1     # the pricing API renamed its fields
uv run run_demo.py S8     # two tools broken in one task
uv run run_demo.py S7     # expired key: it should stop, not patch
```

The mock provider API starts automatically on `127.0.0.1`. Each run resets the tools, breaks the ones the situation needs, prints a live event stream, and ends with `PASS` or `FAIL` plus the path of its `events.jsonl` under `runs/`.

### Watch it in your browser (optional)

```bash
uv run app.py
```

This opens a local page on `http://127.0.0.1:8800`. Pick a situation, choose **Plain Deep Agent** or **With the self-healing layer**, and press **Run**. Each run starts in its own process, and its events stream to the page as they happen: the conversation, the four-step pipeline, and the `tool-fixer` panel when a bug is handed over.

![Live view: the four-step pipeline, the agent conversation and the tool-fixer panel during a repair](assets/live_view.png)

To replay a recorded run at the speed it really happened (no Token Factory calls):

```bash
uv run app.py --replay runs/<run_folder>/events.jsonl
```

### Run the benchmark

```bash
uv run run_benchmark.py --trials 3            # the self-healing agent
uv run run_benchmark.py --trials 3 --plain    # a default Deep Agent, same task, no healing layer
```

A run passes only if both are true:

- **The outcome is right.** Every model's cost in the report matches the true cost, computed straight from the API's data without any tool. For S7, it stops without a report and says what to do about the key.
- **The action is right.** Exactly the broken tools were repaired and no other file changed.

### Recorded results

`deepseek-ai/DeepSeek-V4.1-Flash-1017-fast` on Token Factory, 3 runs per situation, recorded during development in November 2026. Same model, tools, task and scoring for both agents:

| Situation | Plain Deep Agent | Self-healing agent | Fixed first try | Avg time | Avg cost |
| --- | --- | --- | --- | --- | --- |
| Healthy run (control) | 3/3 | 3/3 | n/a | 6.5s | $0.0031 |
| API renamed its pricing fields | 0/3 | 3/3 | 3/3 | 20.0s | $0.0080 |
| Messy log data | 0/3 | 3/3 | 3/3 | 21.6s | $0.0083 |
| Silent bad output | 0/3 | 3/3 | 3/3 | 20.4s | $0.0087 |
| Pagination bug | 0/3 | 3/3 | 3/3 | 18.6s | $0.0077 |
| Rate limited (429) | 0/3 | 3/3 | n/a | 7.9s | $0.0037 |
| Retired model id (404) | 0/3 | 3/3 | n/a | 7.5s | $0.0044 |
| Expired API key (401) | 0/3 | 3/3 | n/a | 2.0s | $0.0007 |
| Two tools broken | 0/3 | 3/3 | 3/3 | 32.9s | $0.0131 |

Time and cost columns are for the self-healing agent.

Without the healing layer, most failures end the whole run: by default, LangGraph's tool runner sends only invalid-argument errors back to the model and raises everything else. In the silent-output case, the plain agent reports success while the CSV has no cost column.

**27/27 passed** for $0.17 in total: 911,762 input tokens (89% cached) and 43,543 output tokens. Times include the local pytest and replay checks. Your numbers will vary with your machine and the API's load.

## Validate

The offline tests make no Token Factory calls and need no credentials. They start the mock billing API on a random local port:

```bash
uv sync --frozen
uv run pytest
```

The 36 tests cover:

- each tool's own tests
- every guardrail: allowlist, open-bug rule, syntax check, scope check, rollback, repair budget, repairs of one tool taking turns, rollback when the checks can't even start, and checks that run without secrets
- the failure sorting: 429 retried, 401 needs a human, 404 is a bad argument, wrong output is a code bug, and a tool file that doesn't compile is a code bug
- the benchmark's check: every model's cost must match the API data, not just the total
- the live view server: it refuses other hosts and cross-site requests

The tests swap tool files in and out, and put your own versions back afterwards.

What was verified for this recipe:

- The 36 offline tests pass with Python 3.12 on macOS, using the committed `uv.lock`, and `pip-audit` finds no known vulnerabilities in the locked dependencies.
- The recorded results above come from a benchmark run against Token Factory during development in November 2026. Live Token Factory calls were not re-run for this cookbook copy. Run `uv run run_demo.py S1` to confirm your key's model access and cost.

## Limitations and cleanup

- **Small, realistic bugs.** The agent is only as good as the tests and contracts, because they decide what "fixed" means.
- **Local mock API.** Network time is tiny, so runs against a real API will be slower.
- **It edits code.** The agent rewrites files in `tools/` during a run, and each run resets them from `scenarios/working/` before and after. In a real project, let it patch on a branch or in a sandbox, and have a person review the diff before it ships.
- **Outside data reaches the fixer.** The failure report includes HTTP response bodies and runtime values, and the fixer writes code from it. Here every response comes from the recipe's own mock API. Against a real API, a hostile response could try to steer the patch. The scope check stops the obvious payloads (`import os`, `eval`, `__import__`, dunder and format-string tricks), and the checks run without API keys in their environment, but none of this is a sandbox. A patch can still use what the tool file already has: a tool that imports `Path` can read any file your user can read, `.env` included, and `get_json` can send data to the provider's host. A kept patch also runs inside the agent's process, which holds the key. Before pointing it at an API you don't control, run it in a container that holds only the recipe and a scoped key, or have a person approve each patch.
- **Local demo.** `app.py` and the mock API bind to `127.0.0.1` and have no authentication. The live view answers only requests for `127.0.0.1` or `localhost`, and starts runs only from same-origin JSON requests, so other websites can't start runs on your key. Keep it on localhost.

### Customize it

| What to change | Where |
| --- | --- |
| Model or prices | `MODEL_ID`, `PRICE_*` in `.env` |
| Agent and fixer instructions | `SYSTEM_PROMPT`, `FIXER_PROMPT` in `healing/agent.py` |
| Which files the agent can read | `PERMISSIONS` in `healing/agent.py` |
| Retry count, repair budget | `MAX_RETRIES`, `MAX_REPAIRS_PER_TOOL` in `config.py` |
| How failures are sorted | `HealingMiddleware` in `healing/healer.py` |
| Add a tool | `tools/<name>.py`, register it in `tools/__init__.py`, add `tests/test_<name>.py` and a contract |
| Add a situation | `scenarios/__init__.py` (plus a broken version in `scenarios/broken/`) |

The recipe creates no cloud resources. To clean up recorded runs and the environment:

```bash
rm -rf runs failures data reports .venv .env
```

## Source and license

Built by [Arindam Majumder](https://github.com/Arindam200). Based on the [LangChain Deep Agents docs](https://docs.langchain.com/oss/python/deepagents/overview) and [customization guide](https://docs.langchain.com/oss/python/deepagents/customization).

Released under this repository's [MIT license](../../../LICENSE).
