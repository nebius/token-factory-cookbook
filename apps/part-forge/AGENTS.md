# Agent instructions: Part Forge

For a coding agent asked to set this recipe up. [README.md](README.md) is the
version for people.

**Done means:** `npm test` passes, `npm start` prints
`Part Forge on http://localhost:5174`, and with a key in `.env` the page at
that address shows **ready** in the top-left of the viewer with no yellow
"No NEBIUS_API_KEY found" banner.

## Rules

- Run every command from this folder.
- Never open, print or echo `.env`, and never ask for the API key in chat. The
  user types the key into the file. To add a setting, append a line.
- The model IDs live in `ALLOWED_MODELS` in `server.js` and in the selects in
  `public/index.html`. Do not change them unless a check against the live
  catalog (see the repository [AGENTS.md](../../AGENTS.md)) shows one is gone,
  and then only with the user's agreement.
- The recipe changes nothing outside this folder. Finished runs are written to
  `runs/` here.
- Steps marked **Ask the user** need an answer before you go on. Do everything
  else without asking.

## Steps

1. Check the tools.

   ```bash
   node --version
   ```

   Node.js must be 20.12 or newer. There are no npm dependencies to install.
   If Node is missing or older, **ask the user** before installing or
   upgrading it.

2. Run the tests. They are free, need no key and make no network requests.

   ```bash
   npm test
   ```

   Expect `ℹ pass 14` and `ℹ fail 0`.

3. Create `.env` unless it exists.

   ```bash
   [ -f .env ] || cp env.example .env
   ```

4. **Ask the user** to open `.env`, paste their Token Factory key after
   `NEBIUS_API_KEY=`, save, and tell you when it is done. Keys are created at
   <https://tokenfactory.nebius.com>.

5. Start the server in the background. It is up when it prints
   `Part Forge on http://localhost:5174`. If port 5174 is taken, append
   `PORT=5180` to `.env` and use that port instead.

   ```bash
   npm start
   ```

   Then check the key was picked up, without printing it:

   ```bash
   curl -s http://localhost:5174/api/config
   ```

   Expect `"hasKey":true`.

6. Check the app end to end for free. Tell the user to open
   <http://localhost:5174/?replay=/examples/cable-organizer-1-round.json>. It
   replays a recorded run with no model calls and ends on
   **Print-ready in 1 round · 48.5s · $0.029**. This needs no key.

7. Tell the user to open <http://localhost:5174> and keep that tab in front
   while a run is going. **Ask the user** before you start a run yourself:
   each **Forge it** makes paid requests, typically $0.03 to $0.25 for a full
   run, one GLM-5.4 call and one reviewer call per round.

8. A working run ends with a card in the viewer that reads
   **Print-ready in N rounds** (or **Best after N rounds**), a time and a
   cost. It also saves a JSON file in `runs/`. The part, the number of rounds,
   the time and the cost vary between runs.

## If it fails

| Output | What to do |
| --- | --- |
| Yellow banner "No NEBIUS_API_KEY found" | `.env` is missing or the key line is empty. Ask the user to fix it, then restart the server. |
| `EADDRINUSE` on start | Append `PORT=5180` to `.env`, restart, and use that port. |
| A timeline step says `401` or `invalid api key` | The key is wrong or revoked. Ask the user for a new one in `.env`. |
| A timeline step says `model not allowed` or `model not found` | A model was retired. Check the live catalog and ask the user before changing `ALLOWED_MODELS`. |
| The viewer stays on "loading CAD kernel…" | The page could not load three.js or manifold-3d from cdn.jsdelivr.net. Check the network or proxy. |
| A run stalls with no progress | The tab was in the background. Bring it to the front. |

## Hand back to the user

Tell them what you ran, that they start the app with `npm start` and open
<http://localhost:5174>, and that runs cost money only when they select
**Forge it**. To remove everything: stop the server with Ctrl+C and delete
`runs/` and `.env`.
