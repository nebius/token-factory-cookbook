# Agent instructions: Motorsports Director

For a coding agent asked to set this recipe up. `README.md` in this folder is
the version for people.

**Done means:** `director.py --check` prints `tools from mvf1: 23` and
`Token Factory model: ready`. The full run also needs MultiViewer, which only
the user can install, sign in to and start.

## Rules

- Run every command from this folder.
- Never open, print or echo `.env`, and never ask for the API key in chat.
- Do not install MultiViewer or sign in to F1 TV. That is the user's step.
- The script opens, moves and closes MultiViewer players. **Ask the user**
  before the full run.

## Steps

1. Check for Python 3.10 or newer. If it is missing, **ask the user**.

2. `python3 -m venv .venv && .venv/bin/pip install -r requirements.txt`

3. `[ -f .env ] || cp env.example .env`, then **ask the user** to add their
   Token Factory key after `NEBIUS_API_KEY=`.

4. Free checks: `.venv/bin/python -m pytest -q` prints `9 passed`.

5. **Ask the user** whether you may make one short paid request (a fraction of
   a cent). On a yes:

   ```bash
   set -a && . ./.env && set +a && PATH=".venv/bin:$PATH" .venv/bin/python director.py --check
   ```

   Exit code 2 with `MultiViewer: not running` is expected until step 6.

6. **Ask the user** to open MultiViewer, pick a session, open Live Timing and
   press play, and whether you may run the director. On a yes, run the command
   from step 5 without `--check`. A working run ends with `Director response:`.

## If it fails

| Output | What to do |
| --- | --- |
| `MultiViewer is not running` | **Ask the user** to do step 6. |
| `ImportError ... RequestContext` | Reinstall from `requirements.txt`. |
| `401` | **Ask the user** to check the key in `.env`. |

## Hand back to the user

Say what was installed and which checks ran, whether the full run was made,
and that `rm -rf .venv .env` removes everything.
