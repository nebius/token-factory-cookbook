# Agent instructions: Qwen Code with Nebius Token Factory

For a coding agent asked to set up this recipe. [README.md](README.md) is the
version for people.

**Offline done means:** `node validate-config.mjs` prints
`Qwen Code Token Factory configuration is valid.` and
`node --test validate-config.test.mjs` reports two passing tests. This proves
the example configuration only. A live coding session needs the separate
approval and checks below.

## Rules

- Run commands from this folder. The offline dry run needs no key, Qwen Code
  installation, network access or changes outside this folder.
- Never open, print or echo `.env`, or ask for a key in chat. The user adds
  their key locally. Loading it with `. ./.env` is fine.
- The example uses `openai/gpt-oss-120b` as a raw provider-owned ID. Do not
  strip its `openai/` prefix or add another one.
- **Ask the user** before installing global tools, changing home-directory
  settings or making paid requests. Wait for their answer to each step.

## Offline dry run

1. Check Node.js with `node --version`; it must be 22 or newer. If missing
   or too old, **ask the user** before installing or upgrading it.
2. No dependencies need installing. Run:

   ```bash
   node validate-config.mjs
   node --test validate-config.test.mjs
   ```

3. Expect the validation message above and `# pass 2`, `# fail 0`. Timing and
   test-runner formatting vary. Stop here when only offline validation was
   requested.

## Optional live setup

1. Check `qwen --version`. If missing, **ask the user** before installing the
   global package with `npm install -g @qwen-code/qwen-code@latest`.
2. Create the local environment file without replacing an existing one:

   ```bash
   [ -f .env ] || cp env.example .env
   ```

3. **Ask the user** to open `.env`, add their key after `NEBIUS_API_KEY=`,
   save and confirm. Keys are created at
   <https://tokenfactory.nebius.com/project/api-keys>.
4. Check current availability without printing the key:

   ```bash
   set -a; . ./.env; set +a
   curl -fsS https://api.tokenfactory.nebius.com/v1/models \
     -H "Authorization: Bearer $NEBIUS_API_KEY" \
     | node -e 'let s=""; process.stdin.on("data", c => s += c); process.stdin.on("end", () => { const found = JSON.parse(s).data.some(m => m.id === "openai/gpt-oss-120b"); console.log(found ? "Model available" : "Model missing"); process.exitCode = found ? 0 : 1; });'
   ```

   If missing, stop and **ask the user** to choose a current coding/tool-use
   model. Update both model IDs and the display name only with agreement;
   the example's fixed-ID test will need updating too.
5. **Ask the user** before merging `settings.json` into
   `~/.qwen/settings.json`. Preserve other entries and back up any existing
   file before editing. The README describes the expected array shape.
6. **Ask the user** to choose a scratch repository and approve paid requests.
   Qwen Code can send multiple billable prompts per task; this recipe has
   not measured their cost. On approval, start `qwen` in that repository
   from the same shell, run `/doctor`, select the model with `/model`, and
   give it a small coding task with an existing failing test. Review the
   resulting diff and run that test; stop Qwen Code when finished.

## If it fails

| Output | What to do |
| --- | --- |
| Configuration validation errors | Restore the checked-in settings and rerun the offline checks. |
| `Model missing` or model-not-found response | Stop; agree a model from the current catalog. |
| HTTP 401 | Ask the user to check their local key; never print it. |
| Model absent from `/model` | Check the `modelProviders.openai` array and matching `model.name`; see the README. |

## Hand back to the user

Report which checks ran, whether a live request was authorized and made, the
model selected, the coding-test result and any remaining failures. Do not
call a configuration check a successful live integration. To undo, remove
only this recipe's model entry from the backed-up Qwen settings and delete
the local `.env`; keep unrelated user settings and work.
