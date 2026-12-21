[Cookbook](../../README.md) / [Integrations](../README.md) / OpenUI incident console

# OpenUI incident console

An on-call console where the answer is the interface. Ask about an incident and a model on [Nebius Token Factory](https://tokenfactory.nebius.com/) calls read-only tools for alerts, metrics, deploys and runbooks. It then answers with [OpenUI](https://www.openui.com/) components: severity badges, impact cards, a latency chart against its baseline, the timeline as a table, the deploy's config changes, the rollback command and a checklist. Nobody built a dashboard for this question; the model composed it from a vetted component library, and every number on it came from a tool.

Setting this up with a coding agent? Point it at [AGENTS.md](AGENTS.md).

![The console triaging INC-2041: badges, impact cards, a latency chart, the deploy that lines up with the start and the rollback command](screenshots/triage-inc-2041.png)

## What you will build

A Next.js chat app with a LangGraph agent behind it, adapted from OpenUI's self-hosted starter.

```text
browser (OpenUI AgentInterface)
   |  POST /api/chat, streamed back as it is written
   v
LangGraph agent (src/agent.ts)
   |-- Token Factory model: deepseek-ai/DeepSeek-V4.1-Flash-1017 (Chat Completions, tools)
   |-- tools: list_incidents, get_incident, get_service_metrics, get_recent_deploys, get_runbook
   '-- system prompt: the OpenUI component library + incident rules (src/prompt.ts)
```

- **The model writes UI, not prose.** The system prompt lists the components the browser can render and how to call them. The model replies in OpenUI Lang, and the browser renders each component as soon as its line arrives.
- **Tools keep it honest.** The incident rules in `src/prompt.ts` tell the model to show only values that a tool returned in this conversation. Impact figures such as failed requests are computed in the tool, not by the model.
- **The data is a fixture.** `src/lib/incidents/data.ts` is a frozen snapshot of a fictional storefront at 10:55 UTC: a SEV-2 on `checkout-api` after a deploy cut its database pool from 50 to 10, plus two quieter incidents. Swap those functions for calls to your alerting, metrics and deploy APIs to point the console at real systems.
- **The answer is checked like the browser would.** `src/lib/check-answer.ts` parses a reply with OpenUI's parser against the same library and reports any component or prop the renderer would drop.

## Requirements

- Node.js 22.13 or newer and npm.
- A Nebius Token Factory API key. Each question is a few model calls; the triage run below cost $0.0232.
- No other services. The tools read local sample data.

## Set your API key

- **Option A, a `.env` file (recommended):** `cp env.example .env`, then replace the placeholder with your key. The file is git-ignored, and both `npm run dev` and `npm run triage` read it.
- **Option B, one command only:** put `NEBIUS_API_KEY=your-key` in front of `npm run triage`. Use this for quick tests only, because the key lands in your shell history.

`NEBIUS_MODEL` and `NEBIUS_BASE_URL` are optional. Any Token Factory model that supports tool calls works; set `NEBIUS_MODEL` to its ID.

## Setup

```bash
npm ci
```

## Run

Start the app and open http://localhost:3000:

```bash
npm run dev
```

Pick a starter, or type your own question:

| Starter | What the model builds |
|---|---|
| Triage INC-2041 | Badges, impact cards, a latency chart against baseline, the timeline, the deploy's config changes, the rollback command and next steps |
| What's on fire right now? | Open incidents, most severe first |
| Did the deploy do it? | Latency and error rate before and after the 09:42 deploy, next to what the deploy changed |
| Draft a status update | A form with a customer-language draft ready to edit and post |

On December 11, 2026, answers took from 10.5 seconds (the incident list) to 2.8 minutes (the deploy comparison); a triage took 55 to 102 seconds. The model makes several tool calls and then writes the whole page, which fills in as the answer streams.

![A status page draft: the facts it may use, a status select, the editable text and a customer preview](screenshots/status-update-draft.png)

### Run it from the terminal

`npm run triage` runs the same agent once without the browser, prints every tool call, checks the answer with the OpenUI parser and prints usage and cost:

```bash
npm run triage
npm run triage -- "Draft a customer-facing status page update for INC-2041."
npm run triage -- --save answer.oui
```

Measured on December 11, 2026 with `deepseek-ai/DeepSeek-V4.1-Flash-1017`:

```text
model: deepseek-ai/DeepSeek-V4.1-Flash-1017
prompt: Triage INC-2041: what broke, who is affected, and what should on-call do next?
tool: get_incident {"incident_id":"INC-2041"}
tool: list_incidents {"status":"open"}
tool: get_service_metrics {"service":"checkout-api","metric":"p95_latency_ms"}
tool: get_service_metrics {"service":"checkout-api","metric":"error_rate_pct"}
tool: get_service_metrics {"service":"checkout-api","metric":"requests_per_min"}
tool: get_runbook {"service":"checkout-api"}
tool: get_service_metrics {"metric":"error_rate_pct","service":"payments-gateway"}
answer: 22 lines of OpenUI Lang, 22 statements
components: Col x11, Text x9, Card x9, Caption x9, Badge x8, Title x7, Row x7, Spacer x6, Grid x2, Chart x2, Table x1, Code x1
errors: none
usage: prompt=53685 completion=5936 requests=4 wall=102.4s cost=$0.0232 at list price
console answer: ok
```

The tool calls, the layout and the wording change from run to run. The facts should not: 13,653 failed requests since 09:45, a 181 ms p95 baseline, `v2.14.0` landing 3 minutes before the start, and `deployctl rollback checkout-api --to v2.13.2`. The cost uses the list price the script reads from `/v1/models?verbose=true`; on December 11, 2026 that was $0.30 per 1M input tokens and $1.20 per 1M output tokens. Most of the input is the OpenUI system prompt, sent again on each of the agent's model calls.

## Validate

Credential-free:

```bash
npm test          # tools and impact maths, the system prompt, and a recorded answer parsed with OpenUI
npm run typecheck
npm run lint
npm run build
```

`tests/fixtures/inc-2041-answer.oui.txt` is the answer from the run above. The tests check that it parses with no validation errors, so a library upgrade that breaks the component contract fails offline.

Live, which spends a few cents: `npm run triage`, and the four starters in the browser. On December 11, 2026 the triage, open-incidents and deploy starters rendered in the browser with no OpenUI errors in the console, and the status-update prompt passed `npm run triage` with `errors: none` (prompt=52471 completion=6159, $0.0231).

## Make it yours

- **Real data.** Replace the functions in `src/lib/incidents/tools.ts` with calls to your alerting, metrics and deploy APIs, and keep returning `{ error }` with the valid choices so the model can retry.
- **House rules.** Edit `INCIDENT_RULES` in `src/prompt.ts`. They are added after the library's own rules, so they win where they disagree.
- **Components.** `src/lib/library.ts` re-exports OpenUI's default library. Change it and run `npm run generate` to rebuild `src/generated/spec.json`.
- **Model.** Set `NEBIUS_MODEL`. A faster model shortens the wait for the whole page; a weaker one makes more component mistakes, which the parser drops or tolerates.

## Limitations and cleanup

- The tools read fixed sample data. Nothing in this recipe changes a real system, and the rollback command is text on the page.
- The model drafts; people decide. In one run the status draft dated the scale-out to 10:22, when its effect showed, instead of 10:18, when it happened. Review drafts before you post them.
- The chat keeps no history on the server. Each request sends the whole conversation.

Stop the dev server with Ctrl+C. To remove everything: `rm -rf node_modules .next .env`.

## Source and license

Adapted from OpenUI's [`templates/openui-self-hosted`](https://github.com/thesysdev/openui/tree/1d57534909714a1006ad5614444a6bfb3532dc1d/templates/openui-self-hosted) at revision `1d57534909714a1006ad5614444a6bfb3532dc1d`, MIT licensed; see [LICENSE-OPENUI](LICENSE-OPENUI). Changes for this cookbook: the weather tool is replaced by five incident tools over sample data, the system prompt gains incident rules, the model client reads `NEBIUS_*` settings with Token Factory defaults, and the recipe adds the terminal runner, the answer checker, tests and new starters.
