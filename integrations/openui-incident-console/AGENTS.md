# Agent instructions: OpenUI incident console

For a coding agent asked to set this recipe up. `README.md` in this folder is
the version for people.

**Done means:** `npm run triage` ends with the line `console answer: ok`, and
the app at http://localhost:3000 answers the "Triage INC-2041" starter with a
page of badges, cards, a chart and tables.

## Rules

- Run every command from this folder.
- Never open, print or echo `.env`, and never ask for the API key in chat. The
  user types the key into the file. To add a setting, append a line.
- Model IDs come from the Token Factory catalog: `GET
  https://api.tokenfactory.nebius.com/v1/models`. The default is
  `deepseek-ai/DeepSeek-V4.1-Flash-1017`; set `NEBIUS_MODEL` in `.env` to
  change it. Pick a model whose catalog entry lists `tools`.
- This recipe changes no files outside this folder and no external systems.
  The incident data is a local fixture.
- Steps marked **Ask the user** need an answer before you go on. Do everything
  else without asking.

## Steps

1. Check Node: `node --version` must be 22.13 or newer.
2. Install: `npm ci`.
3. Run the offline checks, which need no key: `npm test` (15 tests pass) and
   `npm run typecheck`.
4. `cp env.example .env` if `.env` does not exist. **Ask the user** to put
   their Nebius Token Factory API key after `NEBIUS_API_KEY=` in `.env`, and
   wait until they say it is done.
5. **Ask the user** before the live run: it makes about four model calls and
   cost $0.0232 on December 11, 2026. Then run `npm run triage`. It takes one
   to two minutes.
6. Start the app with `npm run dev` as a background process. It is up when the
   output shows `Ready`. Tell the user to open http://localhost:3000 and pick a
   starter. Stop the server when they are done.

## A working run

```text
model: deepseek-ai/DeepSeek-V4.1-Flash-1017
prompt: Triage INC-2041: what broke, who is affected, and what should on-call do next?
tool: get_incident {"incident_id":"INC-2041"}
tool: list_incidents {"status":"open"}
tool: get_service_metrics {"service":"checkout-api","metric":"p95_latency_ms"}
...
answer: 22 lines of OpenUI Lang, 22 statements
components: Col x11, Text x9, Card x9, Caption x9, Badge x8, Title x7, Row x7, Spacer x6, Grid x2, Chart x2, Table x1, Code x1
errors: none
usage: prompt=53685 completion=5936 requests=4 wall=102.4s cost=$0.0232 at list price
console answer: ok
```

The tool calls, component counts, token counts and time vary between runs.
What must hold: `errors: none` and `console answer: ok`.

## If it fails

- `NEBIUS_API_KEY is not set`: `.env` is missing or the key line is empty.
- 401: the key is wrong or revoked. Ask the user to check it.
- 404 model not found: `NEBIUS_MODEL` names a model that is not in the catalog.
- `errors:` lists validation errors: the model used a component or prop the
  library does not have. Run it again; if it repeats with another model, keep
  the default model.
- Port 3000 in use: run `npm run dev -- -p 3001` and use that port.

<!-- BEGIN:nextjs-agent-rules -->

## This is NOT the Next.js you know

This version has breaking changes — APIs, conventions, and file structure may all differ from your training data. Read the relevant guide in `node_modules/next/dist/docs/` (resolved from this file's directory; in monorepos the `next` package may not be visible from the repo root) before writing any code. Heed deprecation notices.

This block is written and re-added by `next dev` — verify at `node_modules/next/dist/server/lib/generate-agent-files.js`. Removing it from a diff only re-creates the uncommitted change; committing it with your work keeps the tree clean.

<!-- END:nextjs-agent-rules -->

<!-- BEGIN:nextjs-agent-upgrade -->

## Next.js upgrade reminders

Upgrade reminders emitted by this project's installed Next.js CLI during `next dev` or `next build` are part of the `experimental.agentUpgrade` workflow. Follow these reminders' instructions while respecting user instructions declining upgrades.

<!-- END:nextjs-agent-upgrade -->
