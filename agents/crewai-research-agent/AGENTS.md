# Agent instructions: CrewAI with Token Factory

For a coding agent setting up this recipe. [README.md](README.md) is the
version for people.

**Offline done means:** all three tests pass using the real CrewAI client
with a mocked HTTP transport. This does not verify model serving or answer
quality.

## Rules

- Run commands from this folder. Offline tests need no key and make no
  provider requests. Package installation needs network access.
- Never open, print or echo `.env`, or ask for a key in chat. The user adds
  their key locally; loading the file into a command is fine.
- The example model is the raw ID `Qwen/Qwen3-30B-A3B-Instruct-2507`.
  `custom_openai=True` selects the protocol; do not add a provider prefix.
- **Ask the user** before installing system tools, making paid requests or
  changing anything outside this folder.

## Offline dry run

1. Check `uv --version`. Python 3.12 is used for this reproducible dry run.
   If uv or that Python version is missing, **ask the user** before installing
   system tools. Existing uv-managed interpreters may be reused.
2. Install the locked local dependencies, then run:

   ```bash
   uv sync --frozen --python 3.12
   uv run --frozen --python 3.12 pytest -q
   uv run --frozen --python 3.12 python -m compileall -q agent.py tests
   ```

3. Expect `3 passed`; duration and warnings can vary. Compilation prints
   nothing on success. Stop here when only offline validation was requested.

## Optional live setup

1. Create a local environment file without replacing an existing one:

   ```bash
   [ -f .env ] || cp env.example .env
   ```

2. **Ask the user** to open `.env`, add their key after `NEBIUS_API_KEY=`,
   save and confirm. Keys come from
   <https://tokenfactory.nebius.com/project/api-keys>.
3. Check current availability before a paid run:

   ```bash
   set -a; . ./.env; set +a
   curl -fsS https://api.tokenfactory.nebius.com/v1/models \
     -H "Authorization: Bearer $NEBIUS_API_KEY"
   ```

   If the exact example model is absent, stop and **ask the user** to agree
   a current tool-capable model. Change `TOKEN_FACTORY_MODEL` and the README
   together, then rerun the offline checks.
4. **Ask the user** to approve several billable requests for a two-agent
   research task, with extra turns or retries possible. This recipe has no
   measured cost estimate. On approval run
   `uv run --frozen --python 3.12 python agent.py`.
5. Expect a short briefing that distinguishes the supplied evidence from
   recommendations. Check that the local lookup tool was used, the briefing
   stays within 150 words and missing evidence is acknowledged. Wording and
   token use vary; a successful HTTP response alone is not a quality pass.

## If it fails

| Output | What to do |
| --- | --- |
| `Set NEBIUS_API_KEY` or HTTP 401 | Ask the user to check their local environment file; never print it. |
| Model not found | Stop; agree a model from the current catalog. |
| Briefing invents unsupported facts | Record the failure; do not label the package ready. |

## Hand back

Report the offline results, whether a live run was authorized and made, the
model, observed tool use and quality failures. The old notebook URL forwards
to this maintained recipe; do not restore its divergent implementation.
Remove only this folder's `.env`, `.venv` and caches to undo local setup,
preserving user work and any generated records they want to keep.
