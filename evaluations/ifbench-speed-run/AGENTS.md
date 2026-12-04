# Agent instructions: IFBench speed run

For a coding agent asked to set this recipe up. `README.md` in this folder is
the version for people.

**Done means:** `speedrun.py --limit 5` prints `IFBench speed run:` and a table
row with `5` in the Samples column.

## Rules

- Run every command from this folder.
- Never open, print or echo `.env`, and never ask for the API key in chat. The
  user types the key into the file. Loading it with `. ./.env` is fine.
- Install from `requirements.txt`. Do not upgrade the pinned packages.
- Steps marked **Ask the user** need an answer before you go on.

## Steps

1. Check for Python 3.10 or newer. If it is missing, **ask the user** before
   installing anything.

2. Install the dependencies and the tokenizer data.

   ```bash
   python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
   .venv/bin/python -c "import nltk; nltk.download('punkt'); nltk.download('punkt_tab')"
   ```

3. Create `.env` unless it exists: `[ -f .env ] || cp env.example .env`

4. **Ask the user** to add their Token Factory key after `NEBIUS_API_KEY=` in
   `.env`. `OPENROUTER_API_KEY` is only needed for the provider comparison.

5. Run the free checks: `.venv/bin/python -m pytest -q` prints `6 passed`.

6. **Ask the user** whether you may make paid requests. Five samples cost a few
   cents; the full 300 cost $3.34 on December 3, 2026. On a yes:

   ```bash
   set -a && . ./.env && set +a && PATH=".venv/bin:$PATH" .venv/bin/python speedrun.py --limit 5
   ```

7. **Ask the user** again before the full run (the same command without
   `--limit 5`).

## If it fails

| Output | What to do |
| --- | --- |
| `ended with status error` | Read the error above it. Reinstall from `requirements.txt` and rerun step 2. |
| `401` | **Ask the user** to check the key in `.env`. |
| `429` | **Ask the user** to request quota for the model. |

## Hand back to the user

Say what was installed and run, that `runs/` holds logs with every prompt and
answer, and that `rm -rf .venv .env runs` removes everything.
