[Cookbook](../../README.md) / [Applications and demos](../README.md) / Part Forge

# Part Forge: describe it, print it, with GLM-5.4

Describe a part in one sentence and get a printable STL.

**GLM-5.4** on [Nebius Token Factory](https://tokenfactory.nebius.com/) writes the part as parametric CAD code, with every dimension a named value. Your browser builds the solid and checks it. A built-in reviewer looks at four rendered views every round and sends notes back until the part is print-ready. Everything runs in the browser: there's no CAD software, Python or GPU to install.

Setting this up with a coding agent? Point it at [AGENTS.md](AGENTS.md).

![Part Forge replaying a recorded run: a 5-channel cable organizer, print-ready in 1 round for $0.029](assets/part-forge.png)

No key yet? Start the app and select **Watch a recorded run** to replay a real run for free.

## What you will build

A local web app that turns a sentence into a part you can print:

1. **Design.** GLM-5.4 reads your request and replies with a short spec (expected size and a checklist of features) and [manifold-3d](https://github.com/elalish/manifold) JavaScript that builds the part.
2. **Build and check.** The browser runs the code with the manifold-3d WASM kernel. Automatic checks confirm the part is one solid piece, sits flat on the print bed and matches the size in the spec. If the code throws or produces an empty solid, the error goes back to GLM-5.4 to fix. This doesn't use up a design round.
3. **Review.** The app renders ISO, front, right and top views into one image, and a reviewer model grades every checklist item and issue as high, medium or low.
4. **Revise.** The review and the check results go back to GLM-5.4 in the same conversation, so later rounds can reuse the cached prompt prefix. The loop stops when the part is print-ready or after the rounds you choose.
5. **Use it.** Orbit the part, step back through earlier rounds, compare code between rounds, and download the STL or a 1600×900 share card.
6. **Replay.** Open `/?replay=/examples/<file>.json` to rebuild a recorded run in the browser: every round's part, review, cost and the finale. It makes no model calls and needs no key.

A part is **print-ready** when every automatic check passes and the reviewer reports no high-severity issue with a score of at least 6/10. Any remaining medium or low notes are shown, not hidden.

```mermaid
flowchart LR
    A[One sentence] --> B[GLM-5.4<br/>spec + CAD code]
    B --> C[Browser builds the solid<br/>manifold-3d WASM]
    C -- error --> B
    C --> D[Automatic checks<br/>one piece, on bed, size]
    D --> E[Render 4 views]
    E --> F[Reviewer grades<br/>checklist + issues]
    F -- notes --> B
    F -- print-ready --> G[STL + share card]
```

### Model and configuration

| Setting | Value |
| --- | --- |
| Endpoint | `https://api.tokenfactory.nebius.com/v1/` (OpenAI-compatible), override with `NEBIUS_BASE_URL` |
| Designer | `zai-org/GLM-5.4`, reasoning effort `high` by default (UI: low to max) |
| Reviewer | `deepseek-ai/DeepSeek-V4.1-Flash-1017-fast` by default. `moonshotai/Kimi-K3.1-Pro` and `zai-org/GLM-5.3-Flash` are offered in the UI. The reviewer needs image input. |
| Rounds | 1 to 5, default 4. Up to 2 extra free retries for code that fails to build. |
| Prices | Read live from `/v1/models` when the page loads, so costs on screen match your account |

### Project layout

```text
part-forge/
├── server.js            # Static server + Token Factory streaming proxy (no dependencies)
├── public/
│   ├── index.html       # UI
│   ├── forge.js         # Design → build → check → review loop, viewer, STL and share card
│   ├── forge.css
│   ├── shared/          # tf.js (streaming client, cost maths), base.css
│   └── examples/        # Recorded runs you can replay: request, reviews, code, costs
├── assets/              # README screenshot
├── test/                # Credential-free tests (node --test)
├── env.example
└── AGENTS.md
```

## Requirements

- Node.js 20.12 or newer. There are no npm dependencies.
- A browser with WebGL.
- A Token Factory API key.
- Internet access. The page loads three.js 0.170.0 and manifold-3d 3.5.5 from the jsDelivr CDN, pinned to those versions.

**Costs.** Every **Forge it** makes paid requests: one GLM-5.4 call and one reviewer call per round. In our runs a full run cost $0.03 to $0.25. GLM-5.4 at `high` effort takes from 10 seconds to about 2 minutes per round, depending on the part.

## Set your API key

- **Option A, a `.env` file (recommended):** `cp env.example .env`, then put your key after `NEBIUS_API_KEY=`. The file is git-ignored. Create keys at <https://tokenfactory.nebius.com>.
- **Option B, one command only:** `NEBIUS_API_KEY=your-key npm start`. Use this for quick tests only, because the key lands in your shell history.

## Setup

There is nothing to install. From this folder:

```bash
cp env.example .env   # then add your key
```

## Run

```bash
npm start
```

Open <http://localhost:5174>, pick a preset or type a request, and select **Forge it**. To see a full run without spending anything, open <http://localhost:5174/?replay=/examples/cable-organizer-3-rounds.json> instead. Keep the tab in front while a run is going: browsers can pause network requests and animation in background tabs.

A run streams GLM-5.4's reasoning into the timeline, builds the part up from the bed in the viewer, and adds a thumbnail per round to the strip on the left. It finishes with a card such as **Print-ready in 3 rounds · 1m 44s · $0.092**. Each finished run is also saved as JSON in `runs/`.

Good first prompts are specific and dimensioned. The **Cable organizer** and **Spur gear** presets are a good start.

## What we measured

Recorded on Nebius Token Factory on 5 and 6 December 2026, designer `zai-org/GLM-5.4` at `high` effort, reviewer `deepseek-ai/DeepSeek-V4.1-Flash-1017-fast`. Results vary from run to run on the same prompt, as the three cable organizer runs show, so your numbers will differ.

| Part | Result | Rounds | Time | Cost |
| --- | --- | --- | --- | --- |
| Cable organizer ([recorded run](public/examples/cable-organizer-3-rounds.json)) | Print-ready, 1 minor note left | 3 (scores 4 → 5 → 6) | 1m 44s | $0.092 |
| Cable organizer, run 2, from this folder | Not print-ready after 4 rounds. The part had all 5 channels, but they were square instead of round. The reviewer also misread the count as 2 in the first rounds. | 4 | 3m 04s | $0.116 |
| Cable organizer, run 3, from this folder ([recorded run](public/examples/cable-organizer-1-round.json)) | Print-ready, reviewer score 10/10. The built part has 5 round 6.4 mm bores with 4.5 mm snap-in slots. | 1 | 48.5s | $0.029 |
| Phone stand | The reviewer caught a back support at about 75° instead of the requested 60°. GLM-5.4 corrected it in round 2: the built part measures 60.0°. That run's round-2 review reply was unreadable, so the app passed it on the automatic checks alone. | 2 | 10m 08s* | $0.123 |
| Wall hook for a broom handle | Not print-ready after 4 rounds: see the limitations below | 4 | 5m 32s* | $0.247 |

\* Model time. In these runs the browser tab was in the background, which paused the app between calls, so wall-clock time was longer. Most of the phone stand's time was one reviewer call that ran long. The reviewer now retries with reasoning off when that happens.

In the cable organizer run, the reviewer's first catch was a high-severity one: the channels ran along the 70 mm length instead of across the 20 mm width. The final code is 46 lines with every dimension a named constant (`L = 70`, `CH_R = 3.0`, `SLOT_W = 4.5`, `PITCH = 14`).

## Validate

Credential-free checks, which make no requests to Token Factory:

```bash
npm test
```

The tests start the server with no key and an unreachable base URL. They check that it serves the app and reports its configuration without the key. They also check that it requires a key, allows only the listed models, validates request bodies, refuses non-JSON and cross-site posts, answers only `localhost` Host headers, and refuses paths outside `public/`. Unit tests cover the cost maths (including cache-read pricing) and code-block parsing.

Live runs 2 and 3 in the table were made from this folder against `https://api.tokenfactory.nebius.com/v1` with the models above. The screenshot is run 3, replayed from its recorded file. The geometry claims in the table (channel count and shape, the phone stand's 60.0°) were measured on the built parts with manifold-3d ray casts, not taken from the reviewer.

## Limitations and cleanup

- **Vague prompts can loop.** "A small lip so it doesn't slide off" led GLM-5.4 to design a snap-in clip, and the reviewer misread the render. Neither gave way in 4 rounds. State dimensions and intent ("a 25 mm handle drops in from the top").
- **The reviewer can be wrong.** It only sees four renders. GLM-5.4 is told it may disagree with an issue and explain why, and you should look at the part before printing.
- **Generated code runs in your tab.** The CAD code is model-written JavaScript. It runs with only `Manifold` and `CrossSection` passed in, but it isn't sandboxed. Treat it like any code you didn't write.
- **Local use only.** The server binds to `127.0.0.1`, answers only `localhost` Host headers and accepts only same-origin JSON posts, so other websites can't spend your key. It has no authentication, so don't expose it to a network.
- **Print checks are geometric.** The app checks one piece, bed contact and size. It doesn't check wall thickness, overhangs or tolerances for your printer.
- **Cleanup.** Stop the server with Ctrl+C and delete `runs/` to remove saved runs. The app creates no external resources.

See also [Napkin to 3D print](../napkin-to-3d-print/) to start from a hand-drawn sketch and get CadQuery, STEP files and parameter sliders.

## Source and license

Built by [Shivay Lamba](https://github.com/shivaylamba) for this cookbook. Released under the repository [license](../../LICENSE). Uses [three.js](https://github.com/mrdoob/three.js) (MIT) and [manifold-3d](https://github.com/elalish/manifold) (Apache 2.0) from the jsDelivr CDN.
