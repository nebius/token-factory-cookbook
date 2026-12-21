# Benchmark vision models on PDFs with Nebius Token Factory

Work from this folder. The [recipe](README.md) is for people. Assume an offline walkthrough unless the user requests a new comparison.

**Done means** you verified the recorded sample and the synthetic invoice demo, and showed the user which results matter for their task. For an approved live run, also show the number of requests, failures, scores, cost coverage and where the local results are saved.

## 1. Start offline

Check for Python 3.12. Use uv if available. **Ask the user** before installing system tools or changing files outside the recipe. Never open, print, source into logs or commit `.env`. Never put credentials in prompts or commands.

```bash
python3.12 --version
uv --version
uv sync --locked --python 3.12
uv run --locked python -m unittest discover
uv run --locked python bench.py replay
uv run --locked python bench.py replay --model moonshotai/Kimi-K3.1-Pro --page forms-05
uv run --locked python custom/run.py --demo
uv run --locked python bench.py run --name pilot --page forms-05 --model nvidia/Nemotron-3.5-Super-VL
```

If uv is missing, create a local environment with `python3.12 -m venv .venv` and `. .venv/bin/activate`. Install `python -m pip install parse-bench==2.2.4 PyMuPDF==2.2 Pillow==13.0.0`. Use `python` in place of `uv run --locked python` in this guide. For keyed commands with this fallback load the user's settings in a shell with tracing off using `set -a; . ./.env; set +a`.

Look for these results.

- Tests pass. Replay verifies 715 recorded outcomes, 65 pages and 13 subsets. Kimi has 73.62 credit on `forms-05`. This is aggregation of recorded scores. It doesn't download or rerun the models.
- The two synthetic fixtures pass 33.33% and 66.67% of cases. The demo prints a new folder under `runs/`. Run `uv run --locked python custom/run.py --rescore runs/DEMO_ID` with that folder to verify the same scores without any inference.
- The pilot preview reports `Requests: 1` and 12,288 possible output tokens, then says it sent nothing.

Stop here for an offline walkthrough. For a new evaluation establish the decision first. Which errors would break the application? What makes a page usable, and what are the budget and time constraints?

## 2. Choose the pages and metric

- **Public study**. For a single form, run `uv run --locked python bench.py prepare --page forms-05`. It downloads the pinned Hugging Face files, renders the page locally and verifies hashes. For the full sample substitute `--all-pages` in prepare, preview and execution. Start with one page. Report an overall study score only with all 65 pages.
- **Their workload**. **Ask the user** which files they can share with Token Factory. Keep approved PDFs and a labeled holdout in `private/`. Render a page with `uv run --locked python custom/render_page.py private/sample.pdf --page 1 --output private/pages/sample-1.png`. Write one line per case in `private/cases.jsonl`, for example `{"id":"invoice-1","image":"pages/sample-1.png","expected":{"total":"19.20","currency":"GBP"}}`. Get the correct values from the user or their verified records. Use strings for exact values, null for known absence. Never use a model guess as a reference. The model sees field names and page content. Labels stay local.
- For another task, replace the fields with the user's success criteria. If exact matching won't work, agree on a scoring rule first. Add synthetic examples and tests for that rule, then regrade saved replies locally. Label the new results separately.

## 3. Check access and budget

**Ask the user** to sign in or create their own [Token Factory account](https://tokenfactory.nebius.com/) if needed. Create the file with `[ -f .env ] || cp env.example .env`. **Ask the user** to type the key after `NEBIUS_API_KEY=` in that file, save and confirm. Never ask them to paste a key into chat.

```bash
uv run --locked --env-file .env python models.py --vision --account
uv run --locked --env-file .env python models.py --vision --account \
  --model nvidia/Nemotron-3.5-Super-VL --save-prices private/pilot.json \
  --cases 1 --input-tokens 5600 --max-tokens 12288
```

Use exact IDs available to this account. **Ask the user** before changing a requested model. Repeat `--model` to compare endpoints. Adjust the number of cases per model and the estimated input tokens. For the private runner use `--max-tokens 1024` in the estimate. Prices and availability vary. Estimates include assumed image tokens and the full completion allowance. They aren't spending limits.

## 4. Preview and run only the approved test

Run one preview with the selected IDs and counts. Both are free.

```bash
uv run --locked python bench.py run --name pilot --page forms-05 \
  --model nvidia/Nemotron-3.5-Super-VL --prices private/pilot.json
uv run --locked python custom/run.py --cases private/cases.jsonl --limit 1 \
  --model nvidia/Nemotron-3.5-Super-VL --prices private/pilot.json
```

**Ask the user** before paid calls. Tell them which pages and fields will leave their machine, the models, request count and estimated cost. If approved, repeat just that preview command with `--env-file .env` immediately after `--locked` and `--execute` at the end. Do not retry or expand a pilot without approval. If declined, hand back the free results.

## 5. Check and hand back

Read the score summaries. Keep the prompts and sample fixed across endpoints. Compare failure counts, task scores, median time and estimated spend. With custom fields also compare cost per passing case. Check wrong fields against the labels before suggesting changes. Treat missing usage as unknown. Keep confidential text and model replies out of shared reports.

| Symptom | Next step |
| --- | --- |
| Missing reference or hash mismatch | Check the lockfile and the named file. Move only the damaged cache file aside, then repeat prepare. Never skip verification. |
| Model unavailable or authorization error | Stop. Have the user check project access or billing. Check the catalog again before proposing a new run. |
| Existing run or price file | Use a new name. To regrade a complete public run locally, use `uv run --locked python bench.py score --name pilot`. |
| Truncated or timed-out reply | Keep the original result and count the failure. Any approved retry belongs in a separate run. |

Show the user the local paths and the command to reproduce their result. Separate recorded, simulated and fresh data. Explain what remains untested. To clean up, the user can remove the generated run directories and `.venv/`, then their local `.env` if no longer needed. Preserve source documents and labels. Never push a user's inputs or results.
