[Cookbook](../../README.md) / Tool-calling leaderboard

# Tool-calling leaderboard

![Four open models side by side: GLM-5.3 Flash 96.2%, DeepSeek V4.1 Flash 1214 91.4%, Kimi K3 94.6% and gpt-oss-120b 77.1% accurate on the same 799 requests](preview.png)

Score every tool-calling model on Nebius Token Factory on the same task, and get one table of
accuracy, latency and cost. Use the table to choose two or three models to try, then
[test those on your own tools](#test-your-own-tools) with the same recipe.

The model list is read from `GET /v1/models?verbose=true` at run time. A model launched tomorrow is
scored without a code change, and no model ID is written in the code.

Setting this up with a coding agent? Point it at [AGENTS.md](AGENTS.md).

## What you will build

`leaderboard.py` lists the live serverless models that advertise `tools`, runs `eval.py` once per
model, and prints the table. Each request sends all 108 tool definitions and one user message from
[LiquidAI/phone-assistant-tools](https://huggingface.co/datasets/LiquidAI/phone-assistant-tools)
through Chat Completions with `tool_choice="auto"`, `temperature=0` and `max_tokens=4096`. A
response is correct only if it makes exactly the expected calls and every argument matches.

## What this benchmark tests

The model plays the assistant on someone's phone. It gets one message and 108 tools, such as setting
an alarm, sending money or locking a door. It has to choose the right tools, fill in the details from
the message, and do nothing when it should not act.

There are 799 requests in 16 languages, about half of them in English, from the dataset's `test` and
`test_unseen` splits. They fall into six categories:

| Category | Requests | The right behavior |
|---|---|---|
| single | 377 | Call one tool |
| multi | 126 | Call two or three tools in one response |
| lookalike | 118 | Choose between similar tools |
| partial | 40 | Do the possible part and say what is not possible |
| clarify | 72 | Ask a question, call nothing |
| no_tool | 66 | No tool fits: answer in words or say it cannot be done, call nothing |

We picked this dataset for four reasons:

- Every request comes with all 108 tools, like a product with many features.
- 138 requests should not trigger any call, so a model that always acts loses points.
- It covers 16 languages.
- Code does the scoring, so anyone can repeat it, and the Apache-2.0 license allows reuse.

It is not an established benchmark. Liquid AI released it in October 2026 for a training tutorial and
does not say how the requests were written.

## Requirements

- [uv](https://docs.astral.sh/uv/), or Python 3.12 or newer with pip
- A Token Factory API key from <https://tokenfactory.nebius.com>
- A full run makes paid requests: 799 per model, 5,000 to 13,000 input tokens each. The recorded
  runs of 20 models came to $101.51 at list price. `leaderboard.py models` prints an estimate before you spend anything.

## Set your API key

- **Option A, a `.env` file (recommended):** `cp env.example .env`, then add your key after
  `NEBIUS_API_KEY=`. The file is git-ignored.
- **Option B, one command only:** put `NEBIUS_API_KEY=your-key` in front of a run command. Use this
  for quick tests only, because the key lands in shell history.

## Setup

```bash
uv sync
uv run fetch_data.py
```

`fetch_data.py` downloads four files (about 150 KB) into `data/raw/` at the dataset commit the
recorded results used. Without uv: `python3 -m venv .venv && .venv/bin/pip install -r requirements.txt`,
then run the scripts with `.venv/bin/python`.

## Run

```bash
uv run leaderboard.py models                                  # live models and estimated cost
uv run leaderboard.py run --run smoke --limit 5               # 10 requests per model
uv run leaderboard.py run --run full                          # all 799 requests per model
uv run leaderboard.py table --run full                        # print the table again
```

Choose models with `--only <id> <id>` or `--skip <id>`. `--jobs` sets how many models run at once
(default 4) and `--rpm` the request starts per minute for each model (default 36). A full run of one
model takes about 25 minutes at the defaults. Runs resume: a request already scored is not sent
again, so run the same command again after a failure.

Results go to `results/<run>/`: one folder per model with every request, answer and score,
`prices.json` with the prices read at run time, and `leaderboard.json` with the table plus counts
per category and language.

## Recorded results

Measured on the public Token Factory endpoint, one run per model. 18 models ran on December 22, 2026,
five at a time. Two launched later: `deepseek-ai/DeepSeek-V4.1-Flash-1214` ran on December 30 and
`deepseek-ai/DeepSeek-V4.1-Flash-1214-fast` on December 31. All 20 answered all 799 requests; none
returned malformed tool-call JSON. The rows and per-language counts are in [`recorded/`](recorded).

| Model | Exact match | single | multi | lookalike | partial | clarify | no_tool | Cut off | Median s | $ per 1,000 requests |
|---|---|---|---|---|---|---|---|---|---|---|
| `zai-org/GLM-5.3` | 97.1% | 98% | 97% | 99% | 88% | 96% | 98% | 3 | 1.2 | 12.60 |
| `reflection/beam` | 96.5% | 99% | 95% | 97% | 75% | 97% | 98% | 0 | 0.9 | 1.37 |
| `nvidia/Nemotron-3.5-Super-VL` | 96.2% | 95% | 94% | 99% | 98% | 99% | 100% | 0 | 1.1 | 3.57 |
| `zai-org/GLM-5.3-Flash` | 96.2% | 96% | 98% | 97% | 90% | 99% | 97% | 1 | 1.3 | 1.34 |
| `deepseek-ai/DeepSeek-V4-Pro-0813` | 95.0% | 95% | 94% | 95% | 90% | 96% | 100% | 0 | 2.4 | 12.91 |
| `moonshotai/Kimi-K3` | 94.6% | 96% | 84% | 97% | 92% | 97% | 100% | 0 | 1.4 | 24.28 |
| `moonshotai/Kimi-K3.1-Pro` | 93.7% | 97% | 79% | 97% | 92% | 97% | 98% | 1 | 1.9 | 16.74 |
| `deepseek-ai/DeepSeek-V4.1-Flash-1017-fast` | 92.6% | 92% | 94% | 91% | 82% | 94% | 100% | 0 | 0.8 | 5.64 |
| `deepseek-ai/DeepSeek-V4.1-Flash-1017` | 92.4% | 90% | 94% | 90% | 90% | 99% | 98% | 1 | 1.5 | 2.81 |
| `deepseek-ai/DeepSeek-V4.1-Flash-1214` | 91.4% | 90% | 94% | 89% | 78% | 96% | 100% | 0 | 1.7 | 2.81 |
| `deepseek-ai/DeepSeek-V4.1-Flash-1214-fast` | 91.2% | 90% | 94% | 90% | 78% | 96% | 97% | 0 | 0.6 | 5.64 |
| `zai-org/GLM-5.4` | 90.2% | 90% | 91% | 87% | 78% | 92% | 98% | 3 | 0.9 | 12.44 |
| `meta-models/muse-spark-open` | 89.0% | 92% | 91% | 87% | 62% | 83% | 95% | 0 | 2.0 | 12.29 |
| `Qwen/Qwen3.8-27B` | 83.0% | 89% | 79% | 89% | 48% | 53% | 98% | 1 | 0.7 | 5.18 |
| `openai/gpt-oss-120b` | 77.1% | 91% | 0% | 93% | 70% | 97% | 100% | 0 | 0.7 | 0.79 |
| `nvidia/NVIDIA-Nemotron-3-Nano-30B-A3B` \* | 76.6% | 89% | 0% | 92% | 85% | 97% | 97% | 10 | 3.1 | 0.87 |
| `Qwen/Qwen3-30B-A3B-Instruct-2507` | 75.2% | 81% | 72% | 81% | 25% | 51% | 97% | 0 | 1.4 | 0.96 |
| `thinkingmachines/Inkling-2-Small` | 72.3% | 72% | 74% | 66% | 42% | 85% | 88% | 0 | 0.9 | 4.00 |
| `nvidia/Nemotron-3_5-Lightning` | 67.0% | 75% | 67% | 78% | 35% | 12% | 79% | 0 | 0.9 | 0.75 |
| `google/gemma-3-27b-it` \* | 17.3% | 0% | 0% | 0% | 0% | 100% | 100% | 5 | 1.9 | 0.06 |

\* Left the serverless catalog during or just after the run.

What the numbers showed:

- `openai/gpt-oss-120b` and `nvidia/NVIDIA-Nemotron-3-Nano-30B-A3B` returned at most one tool call
  per response, so they scored 0% on `multi`. Five `multi` requests sent to `gpt-oss-120b` with
  `parallel_tool_calls=true` still returned one call each.
- `google/gemma-3-27b-it` advertised `tools` but its prompts measured about 315 tokens, against
  4,700 to 12,800 for the other models. The tool definitions did not reach the model, and it called
  no tool on any request.
- Leaving out Gemma 3, the only unexpected calls in about 40% of wrong answers were look-ups, such as
  listing alarms before deleting one. For `thinkingmachines/Inkling-2-Small` it was 203 of 221, and for
  `zai-org/GLM-5.4` 64 of 78. That can be a sensible first step in an agent, but it is wrong here.
- "Cut off" counts answers that hit `max_tokens`; they are scored as wrong.

Prices and the catalog change, and scores vary from run to run. Treat gaps of a point or two as ties.

## Test your own tools

The table ranks models on one job. Your tools and users are different, so your ranking may be too.
`own_tools.py` compares a shortlist on your tools. Try it on the example, a made-up online store with
9 tools and 20 requests:

```bash
uv run own_tools.py check examples/online-store                       # free, sends nothing
uv run own_tools.py run examples/online-store --only <model-id> <model-id>
```

Then copy the example and replace its files with yours: `cp -r examples/online-store my-tools`. Git
ignores `my-tools/`. The requests go to Token Factory, so take personal data out first.

| File | What goes in it |
|---|---|
| `tools.json` | Your tools, in the format you already send to Chat Completions |
| `cases.jsonl` | One request per line, with the calls you expect |
| `prompt.txt` | Your system prompt (optional). If requests say "tomorrow", write a fixed date in it |

```json
{"request": "Where is order A1042?", "calls": [{"name": "track_order", "arguments": {"order_id": "A1042"}}]}
{"request": "I want a refund.", "calls": []}
```

- `"calls": []` means the model should not call anything. Include some of these.
- `"also_ok"` lists other answers you accept, such as looking an order up before cancelling it.
- An argument set to `"*"` accepts any value. If it is optional, the model may also leave it out.

Text is compared without case or extra spaces. Everything else must match.

A run on December 29, 2026 cost under two cents:

```text
model                                            right  accuracy    95% range    acts  no call   sec  $/1k req
zai-org/GLM-5.3-Flash                            20/20      100%  84% to 100%   13/13      7/7   1.3      0.21
reflection/beam                                  20/20      100%  84% to 100%   13/13      7/7   0.6      0.25
nvidia/Nemotron-3_5-Lightning                    18/20       90%   70% to 97%   13/13      5/7   1.4      0.11
openai/gpt-oss-120b                              18/20       90%   70% to 97%   11/13      7/7   0.5      0.16
```

Twenty requests cannot separate these four, and the script says so. The wrong answers still differ:
one model made up a street and postcode, and another made one call where two were needed. Read
`results/own/<folder>/wrong-answers.md` before you choose.

Start with about 50 real requests. Answers are saved, so if you correct an expected call and run again,
nothing is sent twice. In random sets of 50 requests from the full run above, the top scorer was one of
the four best models about three times in four. With 200 requests it was 19 times in 20.

## Validate

```bash
uv run python -m unittest discover -s tests -v
```

33 tests cover the scorer, the table maths, the model filter, the recorded file and the own-tools mode. They need no
key, no network and no dataset. The live path was checked on December 24, 2026 from a clean copy:
setup, `models`, and a `--limit 2` run on two models.

## Limitations and cleanup

- One message and one turn only, in both modes. A model that makes one call per response may do well in an agent loop and still
  scores 0% on `multi` here.
- The expected answers are public, so newer models could have seen them in training.
- Only the calls are scored. For `clarify`, calling nothing passes; the question is not checked.
- Outside English there are 14 to 43 requests per language, too few to rank models by language.
- The prompt is ours, so do not compare these scores with other results on this dataset.
- One run per model at `temperature=0`. No confidence intervals.
- Median seconds is wall time for the whole response under shared load, with several models running
  at once. It is not a latency benchmark.
- Cost uses the prices read at run time and counts reasoning tokens as output tokens. It charges every
  prompt at the full input price. The catalog lists a lower price for cached input (`input_cache_read`),
  and every request here starts with the same tools, so your bill may be smaller.
- The system prompt in `common.py` is the same for every model and was not tuned for any of them.

`results/` holds every request and answer. `rm -rf .venv .env data results` removes everything.

## Source and license

Dataset: [LiquidAI/phone-assistant-tools](https://huggingface.co/datasets/LiquidAI/phone-assistant-tools),
Apache-2.0, commit `02100f57ab94eda248909b83a79e9d46a590d038`. It is downloaded at setup and not
redistributed here. `scoring.py` follows the comparison rules described in the dataset's tutorial.
