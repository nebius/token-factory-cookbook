# Agent instructions: GLM-5.4 debugging agent

For a coding agent asked to set this recipe up. `README.md` in this folder is
the version for people.

**Done means:** `.venv/bin/python app.py` exits 0 and prints
`tests: passed (6 passed ...)`.

## Rules

- Run every command from this folder.
- Never open, print or echo `.env`, and never ask for the API key in chat. The
  user types the key into the file. To add a setting, append a line. Loading
  the file into a command with `. ./.env` is fine.
- The model ID is `zai-org/GLM-5.4`. Do not change it unless the user asks.
- Do not fix `sample/` yourself. It is broken on purpose; the recipe's model
  fixes a scratch copy and leaves `sample/` as it is.
- Steps marked **Ask the user** need an answer before you go on. Do everything
  else without asking.

## Steps

1. Check for Python 3.10 or newer with `python3 --version`. If it is missing
   or older, **ask the user** before installing anything.

2. Install the dependencies inside this folder.

   ```bash
   python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
   ```

3. Create `.env` unless it exists.

   ```bash
   [ -f .env ] || cp env.example .env
   ```

4. **Ask the user** to open `.env`, add their Token Factory key after
   `NEBIUS_API_KEY=`, save, and tell you when it is done. Keys are created at
   <https://tokenfactory.nebius.com>.

5. Run the free checks. They need no key and no network.

   ```bash
   .venv/bin/python -m pytest -q
   ```

   A working setup prints `8 passed`.

6. **Ask the user** whether you may make the paid requests. One run made 7
   requests and cost $0.0247 at list price on December 2, 2026. On a yes, run
   the recipe. On a no, skip to the hand-back and say the paid run was not made.

   ```bash
   set -a && . ./.env && set +a && .venv/bin/python app.py
   ```

7. Compare the output with a working run: several `tool ...` lines, a diff of
   `cart.py` and `pricing.py`, `tests: passed (6 passed in ...)`, a
   `GLM response:` line, a JSON report with `"tests_passing": true`, then a
   `usage:` line and a `cost:` line. The order of tool calls, the wording and
   every number vary between runs, so do not compare them.

## If it fails

| Output | What to do |
| --- | --- |
| `KeyError: 'NEBIUS_API_KEY'` | The key was not loaded. Run the command in step 6 exactly, with `. ./.env`. |
| `401` | **Ask the user** to check the key in `.env`. |
| `404` model not found | Run `unset NEBIUS_MODEL` and try again. |
| `429` | **Ask the user** to request quota for the model on the Token Factory console. |
| `tests: FAILED`, exit code 1 | Run the command again once. If it fails again, report the output. |
| `the model was still calling tools after 20 rounds` | Run the command again once. |

## Hand back to the user

Tell them the virtual environment and `.env` were created in this folder, which
checks you ran, and whether the paid run was made. They can run it again with
the command in step 6. To remove everything: `rm -rf .venv .env`.
