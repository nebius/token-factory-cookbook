# Agent instructions: Google ADK with Token Factory

For a coding agent setting up this recipe. [README.md](README.md) is the
version for people.

**Offline done means:** two configuration tests pass and the three Python
files compile. This checks configuration, not a live ADK tool call.

## Rules

- Run commands from this folder. The offline checks need Python 3.12+ only;
  they do not import ADK, install dependencies, use a key or make requests.
- Never open, print or echo `.env`, or ask for a key in chat. The user adds
  their key locally. Loading it with `. ./.env` is fine.
- `NEBIUS_MODEL` is a raw Token Factory model ID. The configuration adds the
  separate `openai/` LiteLLM transport prefix; preserve the raw ID itself.
- **Ask the user** before installing system tools, making paid requests or
  changing anything outside this folder.

## Offline dry run

1. Check `python3 --version`; it must be 3.12 or newer. If missing or too
   old, **ask the user** before installing or upgrading it.
2. Run:

   ```bash
   python3 -m unittest test_config.py -v
   python3 -m compileall -q agent.py config.py test_config.py
   ```

3. Expect `Ran 2 tests` and `OK`; compilation prints nothing on success.
   Stop here when only offline validation was requested.

## Optional live setup

1. Check `uv --version`; **ask the user** before installing it if missing.
   Install the locked dependencies with `uv sync --frozen --python 3.12`.
2. Create the local environment file without replacing an existing one:

   ```bash
   [ -f .env ] || cp env.example .env
   ```

3. **Ask the user** to add their key after `NEBIUS_API_KEY=` and confirm
   their chosen tool-capable `NEBIUS_MODEL`. Do not read the file. Keys come
   from <https://tokenfactory.nebius.com/project/api-keys>.
4. Load the environment and check the current model catalog:

   ```bash
   set -a; . ./.env; set +a
   curl -fsS https://api.tokenfactory.nebius.com/v1/models \
     -H "Authorization: Bearer $NEBIUS_API_KEY"
   ```

   If the exact model is missing, stop and **ask the user** to choose a
   current replacement. Never silently substitute a model.
5. **Ask the user** to approve billable requests, including possible tool
   turns and retries. This recipe has no measured cost estimate. On approval,
   run `uv run --frozen adk run .` and ask it to convert 100 USD to EUR.
6. Expect the local tool to return 86 EUR; generated wording varies. This is
   fixed demonstration data, not a current exchange rate. Stop the CLI after
   checking the result. Do not start the optional web server unless asked.

## If it fails

| Output | What to do |
| --- | --- |
| Missing `NEBIUS_API_KEY` or `NEBIUS_MODEL` | Ask the user to fill the local environment file; never print it. |
| Model missing or HTTP 404 | Stop and agree a model from the current catalog. |
| HTTP 401 | Ask the user to check their local key. |
| A conversion other than EUR is requested | The local tool deliberately returns an unsupported-currency error. |

## Hand back

Report which offline checks and live requests actually ran, the selected
model, whether the tool returned 86 EUR and any remaining failures. Delete
only this folder's `.env`, `.venv` and `__pycache__` to undo local setup;
preserve user work and any ADK session data they want to retain.
