# Agent instructions: tool-calling leaderboard

For a coding agent asked to set this recipe up. `README.md` in this folder is
the version for people.

**Done means:** `uv run leaderboard.py run --run smoke --limit 2 --only <one model ID>`
prints `done   <model ID>` and a table row with `4/4` in the `scored` column
(`--limit 2` takes two requests from each of the two test splits).

## Rules

- Run every command from this folder.
- Never open, print or echo `.env`, and never ask for the API key in chat. The
  user types the key into the file. The scripts load `.env` themselves.
- Never write a model ID into a file. IDs come from `uv run leaderboard.py models`,
  which reads `GET /v1/models?verbose=true`.
- Do not edit `scoring.py` or the system prompt in `common.py`; scores would stop
  being comparable with `recorded/`.
- Steps marked **Ask the user** need an answer before you go on. Do everything
  else without asking.

## Steps

1. Check that `uv --version` works. If it does not, **ask the user** before
   installing it, or use the pip fallback in `README.md`.

2. Install and download the dataset (four files, about 150 KB, no key needed).
   The download prints four `saved data/raw/...` lines.

   ```bash
   uv sync
   uv run fetch_data.py
   ```

3. Run the free checks. The last line is `OK` after `Ran 33 tests`.

   ```bash
   uv run python -m unittest discover -s tests
   ```

4. Create `.env` unless it exists: `[ -f .env ] || cp env.example .env`

5. **Ask the user** to open `.env`, add their Token Factory key after
   `NEBIUS_API_KEY=`, save, and tell you when it is done. Keys are created at
   <https://tokenfactory.nebius.com>.

6. List the models and the estimated cost. This call is free, and it confirms
   the key works. The list is sorted cheapest first.

   ```bash
   uv run leaderboard.py models
   ```

7. **Ask the user** whether you may make paid requests, and which model to try.
   Four requests cost well under a cent on the cheapest model and under 15
   cents on the most expensive, at December 2026 prices. On a yes, take a model
   ID from step 6:

   ```bash
   uv run leaderboard.py run --run smoke --limit 2 --only <model ID>
   ```

   On a no, skip to the hand-back and say no paid run was made.

8. **Ask the user** before a full run. Show them the estimated input cost
   line from step 6 first and say that output tokens are extra. The recorded run of 18 models came to $94.76 at list price and took about 90 minutes with `--jobs 5`.

   ```bash
   uv run leaderboard.py run --run full
   ```

A working run prints one `done` line per model, then a table and a
`Cost of this run` line. Scores, seconds and costs vary; the model list varies
with the catalog. With the pip fallback, replace `uv run` with `.venv/bin/python`.

## Compare models on the user's own tools

Do this when the user asks which model suits their product. It needs steps 1 to 5 (without the dataset download).

1. Copy the example: `[ -d my-tools ] || cp -r examples/online-store my-tools`. Git ignores `my-tools/`.
2. Replace `my-tools/tools.json` with the user's real tool definitions, unchanged, and `my-tools/prompt.txt`
   with their system prompt.
3. Write `my-tools/cases.jsonl` from requests the user gives you. **Ask the user** for real ones and to
   confirm the expected calls. Never invent expected calls and present them as theirs. Take out personal
   data, because the requests go to Token Factory. Include requests where nothing should be called.
4. Run `uv run own_tools.py check my-tools` until it prints `OK`.
5. **Ask the user** which two or three models to compare, then:

   ```bash
   uv run own_tools.py run my-tools --only <model ID> <model ID>
   ```

6. Read `results/own/my-tools/wrong-answers.md` with the user. If an expected call was the mistake, fix
   the case and run again; nothing is sent twice. Do not loosen a case only to raise a score.

Report the counts, the range and the cost. If the script says the models are too close to separate, say
that; do not name a winner.

## If it fails

| Output | What to do |
| --- | --- |
| `KeyError: 'NEBIUS_API_KEY'` | The key is not in `.env`. Go back to step 5. |
| `401` | **Ask the user** to check the key in `.env`. |
| `FileNotFoundError: ... data/raw/tools.json` | Run `uv run fetch_data.py`. |
| `FAILED <model>` | Read `results/<run>/<model folder>/run.log`. `is not served at this base URL` means the model left the catalog during the run; nothing to fix. |
| `warning: N rows failed` in a `run.log`, or `scored` below the total | Run the same command again. Only the missing requests are sent. |
| Many `429` retries | Lower `--jobs` or `--rpm`. |

## Hand back to the user

Say what was installed and run and what it cost (the `Cost of this run` line), that `results/` holds every
request and answer, that `uv run leaderboard.py table --run <run>` reprints the
table, and that `rm -rf .venv .env data results` removes everything.
