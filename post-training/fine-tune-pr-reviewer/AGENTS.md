# Agent instructions for the pull request reviewer

Read [README.md](README.md) first. Run all commands from this directory. A successful free walkthrough prints four scores and generates an interactive report. Never point this recipe at a real repository.

## Start offline

1. Check `python3 --version`. Use Python 3.11 or later. Ask the user before installing a system tool or modifying files outside this directory.
2. Run `python3 review.py` and `python3 report.py`. No keys, models or third-party packages are needed. Check for `runs/report.html` and give the user the local link.
3. Show the cost of the mistake on change 204. The recorded run scores 30, 30, 12 and 30 out of 30. The base Qwen model made 18 incorrect approvals. These are recorded synthetic examples. Never present them as fresh predictions.
4. With Git 2.28+ and uv available, run `uv run --with-requirements requirements.txt python -m unittest discover`. It may install dependencies into an isolated environment. The tests do not need a key. If uv is missing, use the virtual environment steps in the README.

## Only if the user wants live reviews

- **Ask the user** before downloading data, setting up a project, starting paid work or sending examples to another provider. Only the user signs in to services. Use public synthetic examples only.
- **Ask the user** to confirm fine-tuning and Sandboxes access in the same Nebius Token Factory project. Run `[ -f .env ] || cp env.example .env`. Have them fill in the key, project ID and two hourly rates in that file. Never read, print or echo the file or request credentials in chat.
- Check for an existing matching adapter or job first. For new training, `uv run --python 3.12 prepare.py` downloads the public tokenizer and generates 3,456 training and 480 validation examples. **Ask the user** before a billable submission and explain the roughly 3.41 million training tokens and storage. Only after approval, use the README commands. If interrupted, check the saved training suffix and job state. Do not resubmit automatically.
- **Ask the user** before the image build. It creates a reusable CPU image. The live reviewer starts two disposable sandboxes and uploads the adapter files into the project. Explain the costs, including storage. Check the operation if a build fails.
- **Ask the user** before each live run. Offer `--qwen-only` to skip external CLIs. With both providers enabled, the short run sends three synthetic diffs to each CLI, the two-commit story sends two, and the full run sends 30. The $5 estimate stops subsequent review rounds only. Charges can exceed it.
- Run `--merge-fixture` only with explicit approval. This can advance only a synthetic, temporary Git branch. Never grant access to the user's repository, merge a hosted PR, or turn model output into executable commands.
- Verify the saved results in the new `runs/` subdirectory. Check that counts match the selected run. Keep incomplete or unverified attempts separate from scored runs. Report model decisions before the independent check, false approvals, latency and estimated cost. Do not fill in missing predictions. Follow the cleanup section of the README and ask before removing resources.

## Existing sandbox images

If `.sandbox.json` exists, use `uv run --env-file .env sandbox.py check` to verify the image without launching a worker. If the image or build is missing, confirm the project and keep the local adapter. **Ask the user** before a paid replacement. Only after approval run `uv run --env-file .env sandbox.py build --replace-missing --confirm-cost`. Never retry a paid build automatically or train a new adapter just because an image is unavailable.
