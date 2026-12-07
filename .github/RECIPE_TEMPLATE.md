# Recipe name

Describe the outcome and how this example uses Nebius Token Factory.

Add agent setup instructions next to this file from the [agent instructions template](AGENTS_TEMPLATE.md), and link them from here in one line.

## What you will build

Explain the workflow and link to an architecture diagram or screenshot when it helps. Identify the model, framework, and tools used.

## Requirements

List the runtime versions, required service accounts, API keys, and local tools. Call out paid API calls and any external resources the recipe creates or changes.

## Set your API key

Keep this separate from the run steps. Offer both options and name the file readers copy:

- **Option A, a `.env` file (recommended):** `cp env.example .env`, then replace the placeholder with the key. The file is git-ignored.
- **Option B, one command only:** put `NEBIUS_API_KEY=your-key` in front of the run command. Say that this is for quick tests, because the key lands in shell history.

Do not tell readers to `export` the key.

## Setup

Provide commands that work from this recipe's directory. For a Python script, declare its dependencies with [PEP 723](https://peps.python.org/pep-0723/) inline metadata (`# /// script` block) so that `uv run script.py` needs no install step. For a larger project, use a `pyproject.toml` and `uv run`. Keep a short "without uv" fallback (venv and pip), and list the configuration readers must supply.

## Run

Give an exact run command, normally `uv run --env-file .env script.py`, with no key handling in it, and describe the expected output. Include a small sample input where possible.

## Validate

List tests, type checks, and build commands. Separate credential-free checks from live integrations. State what was actually verified, when relevant, and what remains untested.

## Limitations and cleanup

Describe the recipe's deployment assumptions, known limitations, and commands to remove resources it creates.

## Source and license

Credit the author and upstream project. If importing code, retain its license, record the upstream revision, and describe cookbook-specific changes.
