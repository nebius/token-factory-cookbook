[Cookbook](../../README.md) / [Model guides](../README.md) / GLM-5.4 debugging agent

# Fix a failing test suite with GLM-5.4 and get a typed report

GLM-5.4 on Nebius Token Factory is positioned for multi-step software engineering: source code,
test output and tool results in one context, with function calling and schema-constrained JSON.
This example uses all of that at once. It hands the model a small Python project with four bugs
and five failing tests, gives it four tools (`list_files`, `read_file`, `write_file`, `run_tests`),
and loops until the tests pass. A last request returns the fix report as JSON that matches a schema.
The script then runs the tests itself and prints the diff, the token usage and the cost.

The full walkthrough, including the request settings that matter for GLM-5.4, is on
[dev.nebius.com](https://dev.nebius.com/cookbook/glm-5-4-token-factory).

Setting this up with a coding agent? Point it at [AGENTS.md](AGENTS.md).

## Run it

Python 3.10 or newer is required (`app.py` uses `str | None`).

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
export NEBIUS_API_KEY="your-key"
.venv/bin/python app.py
```

With uv instead: `uv venv --python 3.12 .venv && uv pip install -r requirements.txt --python .venv/bin/python`.

Environment variables:

| Variable | Default | Purpose |
| --- | --- | --- |
| `NEBIUS_API_KEY` | required | Token Factory API key |
| `NEBIUS_BASE_URL` | `https://api.tokenfactory.nebius.com/v1` | API base URL |
| `NEBIUS_MODEL` | `zai-org/GLM-5.4` | Model ID |
| `GLM_REASONING_EFFORT` | unset (model default) | `low`, `medium`, `high`, `max` or `none` |
| `PROJECT_DIR` | `sample/` next to the script | Another project with a pytest suite to fix |

The agent works on a scratch copy in a temporary folder, so `sample/` stays broken and you can run
it again. `run_tests` executes pytest on code the model wrote, on your machine. The tools cannot
read or write outside the scratch copy and cannot edit test files, but the code under test runs
with your user's permissions. Run it in a container if you point `PROJECT_DIR` at code you do not trust.

## What a working run prints

Measured on December 2, 2026 with `zai-org/GLM-5.4` at the default reasoning effort (diff and
report shortened here):

```
tool list_files
tool read_file cart.py
tool read_file pricing.py
tool read_file test_cart.py
tool run_tests -> exit 1 (5 failed, 1 passed in 0.02s)
tool write_file cart.py
tool write_file pricing.py
tool run_tests -> exit 0 (6 passed in 0.01s)
--- a/cart.py
+++ b/cart.py
...
tests: passed (6 passed in 0.01s)
GLM response: All 6 tests pass. There were four distinct bugs:
...
{
  "bugs": [ ...four entries, each with file, root_cause and fix... ],
  "tests_passing": true,
  "follow_up_risks": []
}
usage: requests=7 prompt=12995 cached=384 completion=1569 reasoning=546
cost: $0.0247 at list price, wall 41 s
```

The order of tool calls, the wording and the token counts vary between runs. The checks are the
`tests: passed (6 passed ...)` line, which comes from the script's own pytest run and not from the
model, and an exit code of 0.

The same run at other settings on the same day, one run each:

| `GLM_REASONING_EFFORT` | Requests | Prompt tokens | Completion tokens | Reasoning tokens | Cost | Wall time | Tests |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| unset | 7 | 12,995 | 1,569 | 546 | $0.0247 | 41 s | 6 passed |
| `low` | 6 | 11,500 | 848 | 28 | $0.0198 | 17 s | 6 passed |
| `max` | 7 | 14,438 | 1,859 | 903 | $0.0284 | 34 s | 6 passed |
| `none` | 6 | 37,364 | 19,667 | 0 | $0.1388 | 228 s | 6 passed |

With reasoning off (`none`), the code fix was still right, but the model never re-ran the tests and
its closing summary fell into a loop that repeated one sentence for about 19,000 tokens. Keep
reasoning on for agent loops.

## Tests

`.venv/bin/python -m pytest -q` runs the loop against a fake client, including a full fix of the
sample project. No network and no key are needed.

## Troubleshooting

- `401`: the key is missing or the Authorization header is malformed; check that `NEBIUS_API_KEY` is exported in the shell you run from.
- `404` model not found: the ID is `zai-org/GLM-5.4`, case matters. Check `NEBIUS_MODEL` too, since it overrides the default.
- `429` tokens quota: request more quota for the model on the Token Factory console.
- `RuntimeError: the model was still calling tools after 20 rounds`: run it again; raise `max_rounds` in `run()` for a larger project.
- `tests: FAILED` and exit code 1: the model stopped before the suite was green. Run it again or raise the reasoning effort.
- Empty answer with `finish_reason: length`: reasoning tokens count against `max_tokens`; raise it.

The script creates no cloud resources. `unset NEBIUS_API_KEY` and delete `.venv` when done.
