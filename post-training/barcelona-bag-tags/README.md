[Cookbook](../../README.md) / [Post-training](../README.md)

# Read a Barcelona bag tag with fine-tuned Qwen3-0.6B

Three distorted letters on a suitcase should read **BCN**. Can a 0.6B model learn this narrow task on Nebius Token Factory? Compare Astra 6.3, Fable 5.2 and Qwen3-0.6B before and after low-rank adaptation (LoRA). Inspect the mistakes and use your own Token Factory project to repeat the experiment.

Setting this up with a coding agent? Point it at [AGENTS.md](AGENTS.md).

![Recorded Barcelona comparison. Fine-tuned Qwen reads BCN and correctly classifies 150 of the 160 individual letters.](board.png)

## Start without an account

Run from this directory with Python 3.11 or later. No dependencies, tokens or network calls are needed for these two commands.

```bash
python3 compare.py
python3 report.py
```

Open the printed local URL. The report reads [recorded.csv](recorded.csv), a compact table of predictions from December 22, 2026 UTC. It never contacts a model. Four requests per reader each carried 40 test letters. The tag is hand-picked from the test set. The count covers all 160 individual letters.

| Reader | Selected tag | Correct letters |
| --- | --- | ---: |
| Astra 6.3 | SKW | 97/160 |
| Fable 5.2 | BKV | 92/160 |
| Qwen3-0.6B | JJJ | 9/160 |
| Qwen3-0.6B + LoRA | BCN | 150/160 |

Select the tuned model’s mistakes. On `A005` it reads **B** instead of **H**. On `A024` the base model was correct and tuning changed **J** to **I**. Inspect the two regressions alongside the 143 corrected errors.

### Repeating the experiment

On December 28, 2026 UTC, I regenerated the inputs, exported the original 896-step checkpoint and ran all 160 rows again in four batches. Fresh predictions matched 91 letters for Astra, 86 for Fable, 9 for base Qwen and 150 for tuned Qwen. Fable finished its four requests in 13.16 seconds, while the tuned CPU sandbox took 64.07 seconds of active time. These are client measurements for this batch size. The saved December 22 predictions stay fixed so you can inspect the same examples. I reused the original adapter for this verification.

## What the readers see

This is a numerical letter classification exercise. The suitcase is a story for the example. Each row represents a distorted capital letter as 16 integers in the range 0–15. The data contains no photographs, barcode strings, routes or passenger information. An input ID identifies a row and carries no answer.

Astra (`gpt-6.3-astra`) and Fable (`claude-fable-5-2`) get a text prompt with 78 labeled training examples, three per letter. The Qwen readers share a custom encoding and can select only one of A–Z. Value 3 in one field produces three on and twelve off tokens. Sixteen fields give 240 tokens, then a separator. Training masks that prefix and computes the loss only on the correct letter. At inference, both Qwens see the same 241-token prefix. There is no retrieval.

**Interpret the control carefully.** Base Qwen has never learned the meaning of those token pairs. The difference between the two Qwens measures adaptation to this encoding. The four-way comparison includes different prompts, representations and runtimes. It cannot establish a general model ranking, real airport reliability or accuracy on entire tags. Compare a conventional classifier before adopting a language model for tabular data.

## Optional live run

The steps below create billable resources. For the two Qwen readers, use a project with [fine-tuning](https://docs.tokenfactory.nebius.com/post-training/models) and [Sandboxes access](https://docs.tokenfactory.nebius.com/sandboxes/start/set-up-access). The client needs Python 3.11+, preferably 3.12, and [uv](https://docs.astral.sh/uv/). Allow space for a local dataset and an adapter of about 81 MB. No local GPU is required.

### 1. Prepare the public dataset

```bash
python3 prepare.py
```

This downloads the UCI archive, validates its checksum, removes repeated vectors before splitting and regenerates four checksum-verified files. With a downloaded copy, use `python3 prepare.py --source /path/to/letter-recognition.data`. The program keeps the first occurrence of each vector on its original side of the 16,000-row boundary. It shuffles each partition with a fixed seed. It uses 14,671 rows for training and 400 for validation. The evaluation skips 24 pilot rows and uses the next 160. The remaining 3,413 rows stay out of this comparison. The three tag rows are `C038`, `D024` and `A026`.

### 2. Set your API key

Copy the blank settings file once and edit it locally. Keep it out of Git.

```bash
[ -f .env ] || cp env.example .env
```

Set `NEBIUS_API_KEY` to your [project key](https://tokenfactory.nebius.com/project/api-keys) and `NEBIUS_AI_PROJECT` to the same project's ID. Set `CPU_USD_PER_HOUR` to your estimate per consumed vCPU-hour and `GIB_USD_PER_HOUR` to your estimate per peak GiB-hour. Both must be positive for live scoring. Use the prices for your project. For a one-off status check you can prefix the command with `NEBIUS_API_KEY=your-key` instead. A literal key can remain in shell history.

Without uv, create a virtual environment, install the local dependencies, then use `python -B` instead of `uv run --env-file .env` while the four settings are present in the process environment. The scripts do not parse .env themselves.

```bash
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
```

### 3. Train or reuse an adapter

**Check training and storage charges first.** The December 21, 2026 run processed 28,399,488 training tokens in 896 steps. The $5 comparison cutoff does not cover this job. If you already have a matching training job, skip submission and use `uv run --env-file .env train.py export --job-id YOUR_JOB_ID`.

```bash
uv run --env-file .env train.py submit --confirm-cost
uv run --env-file .env train.py status
```

The submission uploads only the training and validation files. Check the [post-training console](https://tokenfactory.nebius.com/post-training) or repeat the status command until it reports `succeeded`. If submission is interrupted, look up the suffix in `training/suffix.txt` before taking another action.

```bash
uv run --env-file .env train.py export
```

The script downloads the final checkpoint into `adapter/`. A new run can produce different results. The recipe uses `Qwen/Qwen3-0.6B`, rank 64, alpha 128, dropout 0.03, learning rate 0.0003, batch size 4, 8 epochs and packing into 8,192-token contexts. See [train.py](train.py) for the complete configuration.

### 4. Build a reusable sandbox image

```bash
uv run --env-file .env sandbox.py build --confirm-cost
```

The build installs CPU PyTorch, Transformers and PEFT, then downloads a [pinned Qwen checkpoint](https://huggingface.co/Qwen/Qwen3-0.6B/tree/c1899de289a04d12100db370d81485cdf75e47ca) and verifies the weights. It saves the operation and image references in `.sandbox.json`. Rerunning this command resumes the same build or uses its completed image. Check the operation in the console if the build fails.

#### If a previous image is missing

From this recipe directory, check the image saved in `.sandbox.json`. This makes a read-only request. It does not create an image, launch a worker or invoke a model.

```bash
uv run --env-file .env sandbox.py check
```

If the check reports a missing image or build, first confirm your project ID. An image can become unavailable after a cluster change. To authorize a **billable replacement** for a missing image or build, run the following once.

```bash
uv run --env-file .env sandbox.py build --replace-missing --confirm-cost
```

The script reuses a valid image, resumes an existing build and replaces a missing resource only after a 404. It saves the previous receipt under `runs/` before replacing it. Keep your `adapter/`, `data/` and `training/` folders. The next tuned run uploads any missing adapter files from the local export. No new fine-tuning job is needed. If you have no receipt yet, use the normal build command above.

### 5. Run the comparison

To compare just the two Qwens, use `uv run --env-file .env compare.py --live --qwen-only`. For all four readers, first install current Codex CLI and Claude Code versions on your PATH with access to the specified models. Sign in with `codex login` and `claude auth login`. Both CLIs run in fresh directories with tools disabled. The public examples and measurements go to both providers. The evaluation key remains on the client.

Choose **one** of these live commands. Each creates two disposable Token Factory CPU sandboxes with networking disabled, 4 vCPUs and 8 GiB each. Only the tuned worker mounts the exported adapter. The program checks all 392 adapter tensors. Each reader finishes the current batch before any starts the next one.

```bash
# Three selected letters, one request per letter per reader
uv run --env-file .env compare.py --live

# First ten letters, one request per letter per reader
uv run --env-file .env compare.py --live --set ten

# The full evaluation, four requests of 40 letters per reader
uv run --env-file .env compare.py --live --set all
```

Fresh scores appear in the terminal and under `runs/<timestamp>/`. A failed reader stops the comparison. No recorded answers replace missing predictions. Active time includes client calls and network time, excluding model setup and waiting for other readers. A fresh CLI process starts per request. Codex may omit the server model ID in its events. The command pins Astra and checks any returned identity.

The client uses [Astra's standard short-context rates](https://developers.openai.com/api/docs/pricing) checked December 28, 2026, assuming 30-minute cache writes, and the cost reported by Claude Code. Qwen estimates combine CPU time and peak memory multiplied by elapsed sandbox time through the last answer. That includes loading and idle time between answers. These estimates exclude image creation, training, storage, shutdown and failed calls. They are separate from subscription invoices. Cost per correct letter divides the full measured spend by the number correct. A dash means no correct predictions.

**A $5 threshold applies per live comparison.** It prevents another round after the combined estimate reaches $5. A batch already underway can exceed it. Review your rates and limits before running.

## Validate and clean up

```bash
uv run --no-project --with-requirements requirements.txt python -m unittest discover
```

All tests use local fixtures. Dependency installation may require a network connection. Without uv, run `python -m unittest discover` inside the virtual environment. The test suite does not submit jobs.

The client closes the readers when finished. If interrupted, check the two printed operation IDs in Token Factory and stop any active instances. Review retained datasets, checkpoints, uploaded files and the reusable image in your project. Remove unneeded resources using your project's available controls and retention policy. Deleting local files does not remove remote resources. To reset a local copy, remove its generated `runs/` and `data/` folders. Keep `training/`, `adapter/` and `.sandbox.json` until you have accounted for their remote resources. Remove `.env` when done.

## Source and license

Daniel Myers adapted the Barcelona tag demo for this cookbook. [David J. Slate, Letter Recognition (1991)](https://doi.org/10.24432/C5ZP40), UCI Machine Learning Repository, [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Changes include deduplication, deterministic partitioning, feature encoding, reference selection and the addition of model predictions. The base model and adapter are not distributed here. The [Qwen model card](https://huggingface.co/Qwen/Qwen3-0.6B) provides its license.
