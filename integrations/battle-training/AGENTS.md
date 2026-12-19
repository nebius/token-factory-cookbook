# Agent instructions: battle.training + Nebius Token Factory

For a coding agent asked to set this recipe up. `README.md` in this folder is the version for people.

**Done means:** `uv run battle_training_agent.py --dry-run --seeds 0` exits `0` and `pytest -q` passes all tests. If the user wants live bot generation, `uv run --env-file .env battle_training_agent.py --seeds 2 --out my_bot.mjs` exits `0` and writes `my_bot.mjs`.

## Rules

- Run every command from this folder (`integrations/battle-training/`).
- Never open, print, or echo `.env`, and never ask for the API key in chat. The user writes the key into `.env`.
- Always run the free `--dry-run` verification before making a paid Nebius Token Factory inference call.

## Steps

1. Verify Python and unit tests (no credentials required):
   ```bash
   python3 -m pytest -q
   ```
   Expected: `5 passed`.

2. Verify live `battle.training` MCP discovery (no credentials required):
   ```bash
   uv run battle_training_agent.py --dry-run --seeds 0 --out starter_snapshot.mjs
   ```
   Expected output contains `Discovered` MCP tools, `Starter validation issues: none`, and `Wrote starter snapshot to starter_snapshot.mjs`. Exact tool counts and starter length may change as `battle.training` updates its ruleset.

3. **Ask the user** before calling Nebius Token Factory (paid inference):
   - Have the user run `cp env.example .env` and paste their `NEBIUS_API_KEY` into `.env`.
   - Confirm the target model (`Qwen/Qwen3-Coder-480B-A35B-Instruct` by default) and seed count (`--seeds 2` or `--seeds 4`).

4. Run live bot generation and local benchmark:
   ```bash
   uv run --env-file .env battle_training_agent.py --seeds 2 --out my_bot.mjs
   ```
   Expected: exits `0`, writes `my_bot.mjs`, and prints match results against `house-starter` (exact scores vary per model run).

5. Clean up temporary artifacts when requested:
   ```bash
   rm -f starter_snapshot.mjs my_bot.mjs generated_controller.mjs
   ```
