# Set up the Bolna voice agent

Work in this directory. Use [README.md](README.md) for the dashboard steps. The script only calls Nebius Token Factory.

1. Check `python3 --version` for Python 3.9 or newer. Run `python3 -m unittest -v` offline. Expect OK. No packages are needed.
2. Run `[ -f .env ] || cp env.example .env`. **Ask the user** to supply their own Token Factory key privately in .env if needed. Never read or print the file, or ask for the key in chat.
3. **Ask the user** before a live run. It checks the model catalog and sends one billable chat request. Run `uv run --env-file .env verify.py`, or `python3 verify.py` with NEBIUS_API_KEY already provided. Stop if the model is absent. The live reply should indicate the shop is closed on Sunday. Wording can vary.
4. **Ask the user** before configuring Bolna with their key, creating an agent or starting a paid microphone session. Follow the README and use shop.txt. Sign-in and key creation belong to the user. Verify the chat, call transcript and conversation model separately. End the call and report which checks ran. Preserve shared agents and keys.
