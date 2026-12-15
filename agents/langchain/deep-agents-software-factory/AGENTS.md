# Agent instructions: Deep Agents software factory

For a coding agent asked to set this recipe up. `README.md` in this folder is
the version for people.

**Done means:** `uv run pytest` prints `27 passed`, and, if the user agrees to
a paid run, `uv run main.py --issues 1 --auto-approve` ends with
`1/1 tickets really fixed`.

## Rules

- Run every command from this folder.
- Never open, print or echo `.env`, and never ask for the API key in chat. The
  user types the key into the file. To add a setting, append a line. Loading
  the file into a command with `. ./.env` is fine.
- The model is `deepseek-ai/DeepSeek-V4.1-Flash-1017` (`MODEL` in
  `config.py`, overridden by `MODEL_ID` in `.env`). Check it against the live
  catalog before the first paid run (step 6). If it is missing, stop and tell
  the user; change it only with their agreement, and then set the `PRICE_*`
  values for the new model too.
- The recipe changes nothing outside this folder. Runs write to `runs/`.
- Steps marked **Ask the user** need an answer before you go on. Do everything
  else without asking.

## Steps

1. Check the tools: `python3 --version` (3.11 or newer), `uv --version` and
   `git --version`. If one is missing, **ask the user** before installing it.

2. Install the dependencies into `.venv` in this folder from the lockfile.

   ```bash
   uv sync --frozen
   ```

3. Run the offline tests. They need no key and make no paid calls.

   ```bash
   uv run pytest -q
   ```

   Expect `27 passed`. They take about 20 seconds, because every gate check
   copies the bookshop and runs pytest.

4. Create `.env` unless it exists.

   ```bash
   [ -f .env ] || cp env.example .env
   ```

5. **Ask the user** to open `.env`, replace `your_nebius_api_key` after
   `NEBIUS_API_KEY=` with their Token Factory key, save, and tell you when it
   is done. Keys are created at <https://tokenfactory.nebius.com>. Without a
   key, the user can still run `uv run app.py` and press **Replay recorded
   run**; skip to the hand-back.

6. Check the model is in the live catalog. This call is free.

   ```bash
   set -a; . ./.env; set +a
   curl -s https://api.tokenfactory.nebius.com/v1/models -H "Authorization: Bearer $NEBIUS_API_KEY" \
     | python3 -c 'import json,sys; ids={m["id"] for m in json.load(sys.stdin)["data"]}; print("deepseek-ai/DeepSeek-V4.1-Flash-1017" in ids)'
   ```

   `True` means go on. `False` means stop and tell the user (see Rules). If
   `.env` sets `MODEL_ID`, check that ID instead.

7. **Ask the user** whether you may make one paid run of one ticket. It costs
   well under a US cent (about $0.003 in the recorded run) and takes under a
   minute. On a yes:

   ```bash
   uv run main.py --issues 1 --auto-approve
   ```

   `--auto-approve` stops it asking at the terminal, which you can't answer.
   On a no, skip to the hand-back and say the paid run was not made.

8. Compare the output with a working run. It prints a panel naming the
   model, lines like `W1 ISSUE-1 picked up the ticket`, `GATE ISSUE-1
   (attempt 1)` with four `✓` checks, `✓ MERGED ISSUE-1`, then a table and:

   ```text
   1/1 tickets really fixed · merged 1 · broken but merged 0 · caught by the gate 0 · handed back 0 · existing tests pass
   ```

   The tool calls, the number of attempts, `caught by the gate`, tokens, cost
   and time vary from run to run. A ticket that is sent back once and then
   merges is a working run too. What matters: `1/1 tickets really fixed` and
   `broken but merged 0`.

## If it fails

| Output | What to do |
| --- | --- |
| `Set NEBIUS_API_KEY in .env first` | The key is missing or still the placeholder. Ask the user to fix `.env` (step 5). |
| `git is required` | Ask the user before installing git. |
| `401` or `Unauthorized` in an `error` line | The key is wrong or revoked. Ask the user for a new key in `.env`. |
| `404` or `model ... does not exist` | The model was retired. Stop and tell the user (see Rules). |
| `HANDED BACK ISSUE-1: still failing after 3 rejections` | The model missed the hidden rules three times. Not a setup problem: run it again only with the user's OK, since each run is paid. |
| Port 8810 already in use (from `app.py`) | `uv run app.py --port 8900` |

## Hand back to the user

Tell them what was set up and what you ran. How to run it themselves:

- `uv run app.py` opens the factory page at <http://127.0.0.1:8810>. Press
  **Run factory** for a live run of all six tickets (about $0.03), or
  **Replay recorded run** for free. Stop it with Ctrl+C.
- `uv run main.py` runs all six tickets in the terminal and asks before
  merging a change to `shop/pricing.py`. `--plain` runs the baseline agent
  with no gate.

Only they can create the key and approve paid runs. To remove everything:

```bash
rm -rf runs .venv .env
```
