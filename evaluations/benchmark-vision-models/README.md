# Benchmark vision models on PDFs

If you need the total on an invoice, a model can get most of the page right and still give you the subtotal. This recipe shows you how to compare vision endpoints on Nebius Token Factory, then check the fields your application actually uses.

Setting this up with a coding agent? Point it at [AGENTS.md](AGENTS.md).

## What you will build

Start with the recorded scores for 11 endpoints on 65 pages from LlamaIndex's ParseBench 2. Pick candidates based on what you extract. Then use the [custom evaluation](custom/README.md) to compare accuracy, latency and estimated cost per passing page on your own documents.

![A local renderer sends a page image and prompt to a Token Factory vision model. The local scorer compares the saved JSON with the expected fields. The invoice ID and currency match, but the model returned the £30 subtotal instead of the £36 total.](images/architecture.png)

The diagram shows a live PDF workflow using a simulated reply from the [invoice demo](custom/README.md#check-the-scoring-offline). The expected values stay on your machine.

| If you want to… | Start here | What leaves your machine |
| --- | --- | --- |
| Explore the recorded results | `python3.12 bench.py replay` | Nothing |
| Try field scoring on synthetic invoices | `python3.12 custom/run.py --demo` | Nothing |
| Run a fresh comparison | [Run a pilot](#run-a-pilot) | A public page image and prompt per request |
| Test your own fields | [Label and test a page](custom/README.md#label-a-page) | Selected image or text, instructions and field names on execution |

## Read the recorded results

From `evaluations/benchmark-vision-models/`, run these with Python 3.12. Both use only the standard library and need no API key.

```bash
python3.12 bench.py replay
python3.12 bench.py replay --model moonshotai/Kimi-K3.1-Pro --page forms-05
```

The first command recomputes the overall and six capability scores from 715 recorded outcomes. The second shows **73.62** on one form. Neither command calls a model or grades a transcription.

| Recorded endpoint | Finished | Overall | Charts | Forms |
| --- | ---: | ---: | ---: | ---: |
| `moonshotai/Kimi-K3.1-Pro` | 61/65 | 84.46 | 59.80 | 79.85 |
| `meta-models/muse-spark-open` | 60/65 | 82.42 | 90.21 | 60.24 |

Kimi led overall on this sample. For charts, Muse scored higher. Kimi scored 99, 100 and 100 on three charts and hit the token limit on the other two. If you only count the answers that finished, you miss the failure your application has to handle.

A **model** generates text from the image. A **parser** turns that text into something your application can use, such as table cells or JSON fields. Here we hold the renderer, prompts and scoring code fixed across endpoints. Changing how you read a label can change the score even if the model returns exactly the same answer. Use [offline rescoring](custom/README.md#read-the-results) to measure that change separately.

<details>
<summary>Inside a vision model — how Gemma 3 reads a form</summary>

Here’s how one model in the study processes a view of `forms-05`. Other models can encode the same page differently.

![Gemma 3 encodes 4,096 image patches with SigLIP, pools and projects them into 256 visual tokens, and combines them with the prompt to generate a table row containing the registration number.](images/gemma-3.png)

[Gemma 3 technical report](https://arxiv.org/pdf/2503.19786#page=8)

</details>

## Requirements and setup

For downloads, rendering, grading or new requests, use Python 3.12 and [uv](https://docs.astral.sh/uv/). Run commands from this folder.

```bash
uv sync --locked --python 3.12
. .venv/bin/activate
```

Without uv, use a virtual environment and install the direct dependencies. The lockfile also pins transitive dependencies for the uv path.

```bash
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install parse-bench==2.2.4 PyMuPDF==2.2 Pillow==13.0.0
```

To prepare a single public page, download its PDF and scoring references from Hugging Face. The renderer checks the source files and PNG against the original SHA-256 hashes. This needs internet access and no model key.

```bash
python bench.py prepare --page forms-05
python bench.py run --name pilot --page forms-05 --model nvidia/Nemotron-3.5-Super-VL
```

Expect one verified page and a **dry run** with one planned request. No inference is sent until you add `--execute`.

## Set your API key

Only live account checks and new requests need a [Token Factory account and API key](https://tokenfactory.nebius.com/). Inference is billable. This recipe creates no hosted resources.

- **Recommended** — Run `[ -f .env ] || cp env.example .env`. Open the ignored `.env` file locally, enter your key after `NEBIUS_API_KEY=` and save. Use the uv commands below. For the activated pip environment, run `set -a; . ./.env; set +a` with shell tracing off, then replace `uv run --locked --env-file .env python` with `python`.
- **One command only** — Have a password manager inject `NEBIUS_API_KEY` into a single command, or use the Bash example below. Typing the key directly in a command can leave it in shell history.

```bash
( read -rs -p "Token Factory API key: " key && NEBIUS_API_KEY="$key" python models.py --vision --account )
```

## Run a pilot

Check which endpoints your project can use. The second command saves list prices and estimates spend using an example input size and the full output allowance. Both commands are read-only catalog requests. If the example endpoint is missing, choose an available vision ID and use it in every command.

```bash
uv run --locked --env-file .env python models.py --vision --account
uv run --locked --env-file .env python models.py --vision --account \
  --model nvidia/Nemotron-3.5-Super-VL --save-prices private/pilot.json \
  --cases 1 --input-tokens 5600 --max-tokens 12288
```

The estimate assumes 5,600 input tokens including the image. Actual usage varies. There is no hard dollar cap. After reviewing the estimate, this command sends **one paid request** to `https://api.tokenfactory.nebius.com/v1/chat/completions`.

```bash
uv run --locked --env-file .env python bench.py run --name pilot --page forms-05 \
  --model nvidia/Nemotron-3.5-Super-VL --prices private/pilot.json --execute
```

Inspect `runs/parsebench/pilot/pages.csv` for page credit and completion status. The model summary in `summary.csv` includes median request time and estimated USD. A missing price or incomplete usage makes the total unknown. To regrade the same saved replies locally, run `python bench.py score --name pilot`. This refreshes the two CSVs and preserves the original receipts.

For a larger run, select the same pages in `prepare` and `run`. Repeat `--page` or replace `--page forms-05` with `--all-pages`. Repeat `--model` for every candidate in both the price estimate and the run. Use a fresh run name and price filename. Preview without `--execute` first. The full sample costs 65 requests per endpoint, including any pages used in the pilot. No automatic retries.

## Validate

```bash
python -m unittest discover
python bench.py replay
python custom/run.py --demo
```

These checks work offline once installed. The tests render a generated PDF and grade a simulated API reply with the pinned ParseBench scorer. The demo's two fixtures pass one and two of three cases respectively. Actual endpoint outputs, latency and prices can change.

## Limitations and cleanup

This is a [small sample with fixed settings](data/README.md). Use the capability scores to shortlist models. For a final decision, test held-out PDFs with known answers and inspect errors on required fields. Changing token limits, reasoning settings or output parsing creates a different experiment.

The ignored `runs/` folder contains local references, replies and scores. Treat model output as untrusted text. Keep private data and any rate files in `private/`. To discard just the example pilot, remove `runs/parsebench/pilot/`. After saving any results you need, you can also delete `runs/parsebench/_reference/`, demo folders, `.venv/` and your local `.env`. Keep original PDFs and labels separate.

## Source and license

Adapted from [Tony Kipkemboi's evaluation](https://github.com/tonykipkemboi/token-factory-parsebench/tree/657f191ac31a7fb76a8a1e8de3b6f8bb0641b91d/benchmark). This recipe runs independently of the website and saves new results locally. Thanks to LlamaIndex for [ParseBench](https://github.com/run-llama/ParseBench) and its [full leaderboard](https://www.parsebench.ai/). See [sampling, attribution and dataset terms](data/README.md).
