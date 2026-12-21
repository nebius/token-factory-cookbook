# Agent instructions: OpenCode with Token Factory

For a coding agent setting up this recipe. [README.md](README.md) is the
version for people.

**Offline done means:** the saved catalog fixture validates and all six tests
pass. The fixture is historical test data; it does not certify that its model
IDs are currently served or that a live coding task works.

## Rules

- Run commands from this folder. Offline checks never fetch a catalog or
  call a provider. Installing pytest needs package-registry access.
- Never open, print or echo `.env`, or ask for a key in chat. The user adds
  their key locally; loading the file into a command is fine.
- Use OpenCode's existing Nebius provider. Do not add a second provider,
  proxy or copied model registry. A CLI model argument has the form
  `nebius/<raw-Token-Factory-model-id>`.
- **Ask the user** before installing global tools, changing home settings
  or credentials, or making paid requests.

## Offline dry run

1. Check `uv --version`; reuse an existing Python 3.12 interpreter. If a
   required tool is missing, **ask the user** before installing system tools.
2. Create the local test environment and install the pinned test runner:

   ```bash
   uv venv --python 3.12 .venv
   uv pip install --python .venv/bin/python 'pytest==8.4.2'
   .venv/bin/python validate_provider.py --catalog fixtures/models-dev.json
   .venv/bin/python -m pytest -q test_validate_provider.py
   ```

3. Expect `Validated Models.dev provider nebius.` and `6 passed`. Timing
   varies. Stop here when only offline validation was requested.

## Optional live setup

1. Check `opencode --version`; **ask the user** before installing or
   upgrading the CLI. This offline dry run does not verify a CLI release.
2. Create the local environment file without replacing an existing one:

   ```bash
   [ -f .env ] || cp env.example .env
   ```

3. **Ask the user** to add their key after `NEBIUS_API_KEY=` and confirm.
   Keys come from <https://tokenfactory.nebius.com/project/api-keys>.
4. Load the environment and list the current Token Factory models:

   ```bash
   set -a; . ./.env; set +a
   curl -fsS https://api.tokenfactory.nebius.com/v1/models \
     -H "Authorization: Bearer $NEBIUS_API_KEY"
   ```

   **Ask the user** to choose an available tool-capable model. Validate that
   exact raw ID against current Models.dev metadata with
   `.venv/bin/python validate_provider.py --model '<raw-model-id>'`.
   If either source lacks it, stop and report the mismatch.
5. **Ask the user** to approve a paid coding task in a chosen scratch
   repository, including possible multiple requests and CLI cache/session
   writes under their home directory. This recipe has no measured cost.
   On approval, run the README's `opencode run --model nebius/<raw-model-id>`
   command there, with the key in the process environment.
6. Have it fix one existing failing test. Review the diff, rerun the test,
   check for unrelated edits and record any tool or model failures. Stop
   the CLI when done. A chat reply alone is not a coding-task pass.

## If it fails

| Output | What to do |
| --- | --- |
| Missing provider or model | Refresh metadata; do not create a duplicate provider or use a retired ID. |
| HTTP 401 | Ask the user to check their local key; never print it. |
| Model exists in only one catalog | Report the discrepancy and stop the live run. |
| Tool or test failure | Preserve the failure evidence; do not call the package ready. |

## Hand back

Report fixture/test results, CLI version if checked, live model choice,
whether a paid run occurred and the observed diff/test outcome. Delete only
this folder's `.env` and `.venv` to undo setup. Ask before removing CLI home
state or changing the user's scratch-repository work.
