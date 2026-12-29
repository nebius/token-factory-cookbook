[Cookbook](../../README.md) / [Post-training](../README.md)

# Fine-tune Qwen3-1.7B to review pull requests

A hotel booking agent migrates to a new supplier. Its test suite sees a positive integer and passes the change. The hotel would charge €1.80 for a €180 stay. Would your reviewer catch it?

Use Nebius Token Factory to adapt a small model to three codebase conventions. Compare its decisions with base Qwen, Astra 6.3 and Fable 5.2. Then review a corrected commit in a disposable Git repository.

Setting this up with a coding agent? Point it at [AGENTS.md](AGENTS.md).

## Start without an account

From this directory, use Python 3.11 or later. Both commands work offline with the standard library.

```bash
python3 review.py
python3 report.py
```

Open `runs/report.html` in a browser. **1** approves, **2** requests a change, and **3** refers the PR to a person. Use **V** to reveal the decisions without voting. Use the arrow keys to try another PR. Start with **#204**, **#205** and **#206** to see each path.

![A booking change that sends euros to a supplier expecting cents. The base model approves it. The fine-tuned model requests a change.](pr-review.png)

The report uses [recorded decisions](recorded.csv) from December 23, 2026 UTC. No service is called. The script checks every expected decision against the synthetic contracts.

| Reviewer | Exact decisions | False approvals | Median per PR |
| --- | ---: | ---: | ---: |
| Astra 6.3 | 30/30 | 0 | 5.64 s |
| Fable 5.2 | 30/30 | 0 | 1.47 s |
| Qwen3-1.7B | 12/30 | 18 | 1.15 s |
| Qwen3-1.7B with LoRA | 30/30 | 0 | 1.25 s |

Base Qwen approved everything. It got the 12 valid PRs right, accepted all 12 defects and allowed six changes without a contract. A correct block must identify the wrong field. A referral counts as correct only when the evidence is missing. All scores reflect model decisions before the independent test.

## What the reviewer learns

The synthetic Python repository is called Layover. Each change replaces one legacy call with a three-argument supplier call. The reviewer has the proposed diff and a trusted contract taken from the base version. It must check the currency unit, the end of the stay and whether to include children in the guest count. There is at most one defect in each scored PR.

- [cases.py](cases.py) builds the diffs, separates the suppliers and verifies the expected outcomes on three sample stays.
- [field_checks.py](field_checks.py) extracts each changed argument and the relevant sentence from the contract. It does not compare the values or select the correct answer.
- [prepare.py](prepare.py) creates matched examples where changing one argument changes the label. Training computes loss only on the final decision token.
- [review.py](review.py) sends three questions to each Qwen in a single batch. For each field, `A` means match, `B` means mismatch, and `E` means unknown. All three must match for approval. An uncertain result or several mismatches require a human.
- [frontier.py](frontier.py) gives each external CLI the full diff and contract in one request. PR-level decisions use `A` for approval, `B` for amount, `C` for date, `D` for guests and `E` for human review.

Both Qwens use the same extraction, output choices and aggregation rule. Only the adapter differs. Between providers you are comparing workflows with different representations and client overhead. The data is synthetic, the templates repeat, and the task is narrow enough to solve with conventional checks. The result does not establish that any model is safe to approve real changes without supervision.

## Optional live setup

Use Python 3.12, [uv](https://docs.astral.sh/uv/), and a Token Factory project with [Qwen fine-tuning](https://docs.tokenfactory.nebius.com/post-training/models) and [Sandboxes access](https://docs.tokenfactory.nebius.com/sandboxes/start/set-up-access). No local GPU is required. The two-commit exercise also needs a POSIX shell and Git 2.28 or later.

### 1. Prepare and inspect the examples

```bash
uv run --python 3.12 prepare.py
```

This downloads a [pinned Qwen tokenizer](https://huggingface.co/Qwen/Qwen3-1.7B/tree/70d244cc86ccca08cf5af4e1e306ecf908b1ad5e) and checks its files. It verifies the checksums of 3,456 training and 480 validation examples under `data/`. Evaluation uses 30 PRs with different supplier and record names. No evaluation labels are uploaded.

### 2. Set your project credentials

```bash
[ -f .env ] || cp env.example .env
```

Edit the ignored `.env` locally. Enter your [project API key](https://tokenfactory.nebius.com/project/api-keys) in `NEBIUS_API_KEY` and the matching project ID in `NEBIUS_AI_PROJECT`. Supply your own hourly estimates for one consumed vCPU (`CPU_USD_PER_HOUR`) and one peak GiB (`GIB_USD_PER_HOUR`). Both must be positive to run live reviews. A one-off command can also inherit these four settings from the process environment. Avoid putting actual keys in command history.

For a pip setup instead of uv, run the following from this directory. Activate the environment, supply the four settings through your environment manager, then use `python` in place of `uv run --env-file .env`. The Python scripts do not read .env directly.

```bash
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt 'transformers==5.27.1' 'jinja2>=3.1.6,<4'
```

### 3. Train or export an existing adapter

**Billable step.** Check the project’s training and storage rates first. Submission uploads two datasets and starts one supervised fine-tune. On December 23, 2026, the run used 3,408,692 training tokens and 112 updates over 14 epochs. It took 20 minutes from submission to completion. The adapter used rank 32, alpha 64, dropout 0.02 and learning rate 0.00018. [train.py](train.py) contains the complete configuration.

```bash
uv run --env-file .env train.py submit --confirm-cost
uv run --env-file .env train.py status
```

Check the [post-training console](https://tokenfactory.nebius.com/post-training) until the job succeeds. If submission was interrupted, check the saved suffix in `training/` before retrying. When ready, download the last checkpoint.

```bash
uv run --env-file .env train.py export
```

Already completed this recipe in your project? Skip submission and add `--job-id YOUR_JOB_ID` to the export command. The export writes two adapter files and their receipt to `adapter/`. A fresh fine-tune can yield different scores.

### 4. Build the runtime

```bash
uv run --env-file .env sandbox.py build --confirm-cost
```

This billable build downloads and verifies the base model and creates a reusable CPU image in your own project. Rerun the command to resume polling after an interruption. The image reference is kept in `.sandbox.json`. For inference, [sandbox.py](sandbox.py) creates two network-disabled disposable sandboxes with four vCPUs and 8 GiB each. Only the tuned worker mounts the adapter. The loader verifies all 392 LoRA matrices.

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

### 5. Compare reviewers

Choose a run. Start with Qwen alone to avoid the two external CLI calls per PR.

```bash
uv run --env-file .env review.py --live --qwen-only
```

For four reviewers, install Codex CLI and Claude Code, sign in with `codex login` and `claude auth login` and confirm access to `gpt-6.3-astra` and `claude-fable-5-2`. The CLIs run in separate empty working directories. The live script tells both readers to use only the supplied text and rejects tool activity. Each receives the fictional contract and change. Codex can omit the model name in its events. The command pins the requested model and rejects contradictory metadata.

```bash
# Three live reviews per model, covering a block, approval and referral
uv run --env-file .env review.py --live

# One request per reviewer for each of the 30 PRs
uv run --env-file .env review.py --live --all

# Two commits with a scripted one-line fix and a fresh review
uv run --env-file .env review.py --live --story --step --merge-fixture
```

You can add `--qwen-only` to either longer mode. The terminal shows each model’s decision. The saved CSV pairs the decisions with the expected outcomes. Inspect `predictions.csv`, `requests.json` and `summary.json` under the new timestamped `runs/` directory. An invalid or missing result stops the run. A short or full comparison keeps each completed round in `progress.jsonl` if the next request fails. No recorded decision is substituted.

### 6. Check the gate and the costs

[story.py](story.py) creates a disposable local repository with no remote. It checks the commit, contract and diff, runs a smoke test and gets fresh decisions. The independent test can veto an unsafe approval. A scripted author edit changes `record.euros` to `record.cents`. The reviewer does not write that patch. After a fresh approval and passing checks, `--merge-fixture` permits a fast-forward only in the temporary repository. Omitting it leaves the branch unchanged. The demo neither reads your working repository nor approves real PRs.

The clients time complete requests, including network overhead and CLI process startup. Qwen setup is outside the active request timer. Its cost estimate uses cumulative guest CPU seconds and peak memory times wall seconds through the last reply, including setup and any wait between rounds. Astra uses [standard short-context API prices](https://developers.openai.com/api/docs/pricing) checked December 28, 2026, assuming 30-minute writes. Fable uses the USD estimate from Claude Code. Actual bills depend on account terms.

Each live command stops launching new rounds at **$5 combined estimated inference cost**. A round can cross the threshold. The estimate excludes training, image build, retained resources, failed calls, shutdown and human work. For the cost per correct decision, include all attempts in the numerator. Spread training cost over the expected number of reviews before deciding whether to switch.

### What I verified

On December 28, 2026 UTC, I reproduced the original input files byte for byte, exported the [Qwen3-1.7B](https://huggingface.co/Qwen/Qwen3-1.7B) adapter from the December 23 job and built a fresh image. I ran all four reviewers on both commits of PR #204. Astra, Fable and tuned Qwen caught the amount error. Base Qwen approved it. All four approved the correction. The independent test passed on the second commit and the temporary branch advanced. The training submission was checked offline against the original request. I reused the trained weights for the live test. During testing, a CLI attempted a tool call on an example with a missing contract. That run stopped. The live prompt now explicitly forbids searching for additional information. The recorded table remains the original December 23 run.

## Validate and clean up

```bash
uv run --with-requirements requirements.txt python -m unittest discover
```

Tests use local fixtures and temporary Git repositories. Downloading dependencies can require network access. No test submits a job or contacts a model. With the virtual environment active, `python -m unittest discover` runs the same tests.

The live client closes both workers. If interrupted, check the printed operation IDs and stop any active instances in Token Factory. Review retained datasets, checkpoints, image and file storage. Remove unneeded resources under your project’s retention policy. Removing local files does not delete remote resources. Keep your receipts until cleanup is complete. Remove generated data, runs, temporary environment and local settings when done.

## Source and license

Daniel Myers created this example. All hotel names, supplier rules, pull requests and bookings are synthetic. The code is covered by the [repository license](../../LICENSE). Model weights are downloaded from the [Qwen3-1.7B repository](https://huggingface.co/Qwen/Qwen3-1.7B) and are not redistributed here.
