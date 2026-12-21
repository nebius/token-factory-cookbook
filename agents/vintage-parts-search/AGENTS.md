# Agent instructions: Vintage Parts Search

For a coding agent asked to set this recipe up. `README.md` in this folder is
the version for people.

**Done means:** `run_hermes.py` exits 0 and prints `Hermes response:`, a
`usage:` line and a `cost:` line.

## Rules

- Run every command from this folder.
- Never open, print or echo `.env`, and never ask for either API key in chat.
- Do not run `hermes setup` or Hermes's install script, and do not change the
  toolsets in `run_hermes.py`. The script keeps Hermes in `./hermes-home`
  and away from the shell on purpose.
- Steps marked **Ask the user** need an answer before you go on.

## Steps

1. Check for Python 3.11, 3.12 or 3.13. If none is present, **ask the user**.

2. `python3 -m venv .venv && .venv/bin/pip install -r requirements.txt`

3. `[ -f .env ] || cp env.example .env`, then **ask the user** to add their
   Token Factory key and their Tavily key to `.env`.

4. Free checks: `.venv/bin/python -m pytest -q` prints `7 passed`.

5. **Ask the user** whether you may make the paid run. On December 3, 2026 two
   runs cost $0.85 and $1.56 for the model, plus Tavily searches, and took
   three to five minutes. On a yes:

   ```bash
   set -a && . ./.env && set +a && PATH=".venv/bin:$PATH" .venv/bin/python run_hermes.py
   ```

6. Compare with a working run: three `step N:` lines, `Hermes response:` with
   fuel pump listings, then `usage:` and `cost:`. The vendors, prices and
   numbers differ on every run, so do not compare them.

## If it fails

| Output | What to do |
| --- | --- |
| `... is not set` | The keys were not loaded. Use the command in step 5 exactly. |
| `step N failed` | Run the command again once. If it fails again, report the message. |
| `401` | **Ask the user** to check the keys in `.env`. |

## Hand back to the user

Say what was installed and run, that the skill is in
`hermes-home/skills/z31_search`, that the vendor list and prices came from the
model and were not checked, and that `rm -rf .venv .env work hermes-home`
removes everything.
