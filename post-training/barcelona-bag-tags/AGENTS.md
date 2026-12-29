# Agent instructions for the Barcelona bag tag

Run everything from this directory. Read [README.md](README.md) for context. The default path is a free, local rescore. A successful setup prints the four recorded hit counts and creates a browsable local report.

1. Confirm Python 3.11+ with `python3 --version`. Ask the user before installing missing system tools or changing anything outside this directory.
2. Run `python3 compare.py` and `python3 report.py`. Neither connects to a provider. Check for 97, 92, 9 and 150 correct out of 160, in that order. Confirm `runs/report.html` exists. Give the user the path. Explain that BCN comes from three selected readings, and inspect A005, where tuned Qwen still fails.
3. If uv is available, run `uv run --no-project --with-requirements requirements.txt python -m unittest discover`. This may download dependencies. Without uv, use a local virtual environment as described in the README. Test cases need no keys or API access.
4. **Ask the user** whether to continue with the optional live workflow. Stop here for a recorded walkthrough. For live use, run `python3 prepare.py` to download and verify the public UCI data. It writes under `data/`. Check the training, validation and test counts printed by the script.
5. **Ask the user** to create or select a project with access to fine-tuning and Sandboxes. Use `[ -f .env ] || cp env.example .env`. Have them enter the key, project ID and their two hourly rate estimates directly into the file. Never read, print or echo the file, request a key in chat or log credentials. Do not use private or customer data.
6. **Ask the user** for separate approval before each paid or resource-creating step. Explain the scope and likely costs first. A new training job processes about 28.4 million tokens, plus storage. Prefer their own existing compatible checkpoint if available. Use the README commands. Never resubmit automatically. If `training/` exists, inspect the job state first.
7. The sandbox build creates a reusable image. A live comparison starts two disposable CPU sandboxes and mounts the exported adapter in one. **Ask the user** before invoking either external CLI. Only the user signs in to Codex and Claude Code. Offer `--qwen-only` if either is unavailable. Each round sends only public measurements and example letters to the CLIs. The $5 estimate stops subsequent rounds. It excludes training, building and storage, and requests can overrun it.
8. Verify live results from the new timestamped directory. Never substitute the recorded data on failure. Report the input set, model names, hits, timings, estimation assumptions and any incomplete rounds.

If an export or image build is interrupted, check the saved operation before repeating it. See the README for cleanup. Do not delete existing data, adapters, or remote resources without approval.

## Existing sandbox images

If `.sandbox.json` exists, use `uv run --env-file .env sandbox.py check` to verify the image without launching a worker. If the image or build is missing, confirm the project and keep the local adapter. **Ask the user** before a paid replacement. Only after approval run `uv run --env-file .env sandbox.py build --replace-missing --confirm-cost`. Never retry a paid build automatically or train a new adapter just because an image is unavailable.
