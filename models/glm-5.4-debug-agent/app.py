"""Fix a failing test suite with GLM-5.4 on Nebius Token Factory, then get a typed report.

The model gets four tools over a scratch copy of the sample project: list_files, read_file,
write_file and run_tests. It reads the code, runs the tests, edits the source and re-runs the tests
until they pass. A last request asks for the report as schema-constrained JSON. The script then runs
the tests itself, prints the diff, and prints the token usage and cost of the whole loop.
"""

import difflib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

DEFAULT_BASE_URL = "https://api.tokenfactory.nebius.com/v1"
DEFAULT_MODEL = "zai-org/GLM-5.4"
SAMPLE_DIR = Path(__file__).with_name("sample")

# List price per 1M tokens for zai-org/GLM-5.4, read from the Token Factory catalog on 2026-12-02.
PRICE_INPUT, PRICE_CACHED_INPUT, PRICE_OUTPUT = 1.40, 0.26, 4.40

SYSTEM = (
    "You are fixing a small Python project whose test suite fails. Use the tools: list the files, "
    "read the code, run the tests, fix the source files, and run the tests again. Keep going until "
    "every test passes. The tests describe the intended behaviour, so never edit a test file. "
    "When the tests pass, reply with a short summary and no tool call."
)

REPORT_REQUEST = "Now return the report for this fix as JSON that matches the schema."

REPORT_SCHEMA = {
    "name": "fix_report",
    "strict": True,
    "schema": {
        "type": "object",
        "properties": {
            "bugs": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "file": {"type": "string"},
                        "root_cause": {"type": "string"},
                        "fix": {"type": "string"},
                    },
                    "required": ["file", "root_cause", "fix"],
                    "additionalProperties": False,
                },
            },
            "tests_passing": {"type": "boolean"},
            "follow_up_risks": {"type": "array", "items": {"type": "string"}},
        },
        "required": ["bugs", "tests_passing", "follow_up_risks"],
        "additionalProperties": False,
    },
}

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "list_files",
            "description": "List the files in the project.",
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_file",
            "description": "Read one project file.",
            "parameters": {
                "type": "object",
                "properties": {"path": {"type": "string", "description": "Path relative to the project root"}},
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "write_file",
            "description": "Replace one source file with new content. Test files are read-only.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Path relative to the project root"},
                    "content": {"type": "string", "description": "The complete new file content"},
                },
                "required": ["path", "content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_tests",
            "description": "Run the project's pytest suite and return the exit code and output.",
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
]


class Workspace:
    """A scratch copy of the project. Every tool is confined to it."""

    def __init__(self, source: Path, root: Path):
        self.root = root.resolve()
        shutil.copytree(source, self.root, dirs_exist_ok=True, ignore=shutil.ignore_patterns("__pycache__", ".pytest_cache"))
        self.original = {path: self.read_file(path) for path in self.list_files()}

    def _resolve(self, path: str) -> Path:
        target = (self.root / path).resolve()
        if target != self.root and self.root not in target.parents:
            raise ValueError(f"{path} is outside the project")
        return target

    def list_files(self) -> list[str]:
        return sorted(
            str(p.relative_to(self.root))
            for p in self.root.rglob("*")
            if p.is_file() and "__pycache__" not in p.parts and ".pytest_cache" not in p.parts
        )

    def read_file(self, path: str) -> str:
        return self._resolve(path).read_text()

    def write_file(self, path: str, content: str) -> str:
        target = self._resolve(path)
        if target.name.startswith("test_") or target.name == "conftest.py":
            raise ValueError("test files are read-only; fix the source instead")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content)
        return f"wrote {path} ({len(content)} characters)"

    def run_tests(self) -> dict:
        try:
            done = subprocess.run(
                [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"],
                cwd=self.root,
                capture_output=True,
                text=True,
                timeout=120,
                env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
            )
        except subprocess.TimeoutExpired:
            return {"exit_code": 124, "output": "pytest timed out after 120 seconds"}
        return {"exit_code": done.returncode, "output": (done.stdout + done.stderr)[-6000:]}

    def diff(self) -> str:
        chunks = []
        for path in self.list_files():
            before = self.original.get(path, "")
            after = self.read_file(path)
            if before != after:
                chunks.extend(
                    difflib.unified_diff(
                        before.splitlines(), after.splitlines(), f"a/{path}", f"b/{path}", lineterm=""
                    )
                )
        return "\n".join(chunks)


def call_tool(workspace: Workspace, name: str, arguments: str) -> tuple[str, str]:
    """Run one tool call. Return the text for the model and a short line for the terminal."""
    try:
        args = json.loads(arguments or "{}")
        if name == "list_files":
            return json.dumps(workspace.list_files()), "list_files"
        if name == "read_file":
            return workspace.read_file(args["path"]), f"read_file {args['path']}"
        if name == "write_file":
            return workspace.write_file(args["path"], args["content"]), f"write_file {args['path']}"
        if name == "run_tests":
            result = workspace.run_tests()
            lines = result["output"].strip().splitlines()
            return json.dumps(result), f"run_tests -> exit {result['exit_code']} ({lines[-1] if lines else 'no output'})"
        return json.dumps({"error": f"unknown tool {name}"}), f"{name} -> unknown tool"
    except Exception as error:  # the model sees the error and can correct itself
        return json.dumps({"error": str(error)}), f"{name} -> error: {error}"


def assistant_turn(message) -> dict:
    """Rebuild the assistant message so it can be sent back whole, reasoning included."""
    turn = {"role": "assistant", "content": message.content or ""}
    reasoning = (message.model_extra or {}).get("reasoning_content")
    if reasoning:
        turn["reasoning_content"] = reasoning
    if message.tool_calls:
        turn["tool_calls"] = [
            {
                "id": call.id,
                "type": "function",
                "function": {"name": call.function.name, "arguments": call.function.arguments},
            }
            for call in message.tool_calls
        ]
    return turn


def add_usage(totals: dict, usage) -> None:
    totals["requests"] += 1
    if usage is None:
        return
    totals["prompt_tokens"] += usage.prompt_tokens or 0
    totals["completion_tokens"] += usage.completion_tokens or 0
    prompt_details = getattr(usage, "prompt_tokens_details", None)
    totals["cached_tokens"] += (getattr(prompt_details, "cached_tokens", None) or 0) if prompt_details else 0
    details = getattr(usage, "completion_tokens_details", None)
    totals["reasoning_tokens"] += (getattr(details, "reasoning_tokens", None) or 0) if details else 0


def cost_usd(totals: dict) -> float:
    uncached = totals["prompt_tokens"] - totals["cached_tokens"]
    return (
        uncached * PRICE_INPUT + totals["cached_tokens"] * PRICE_CACHED_INPUT + totals["completion_tokens"] * PRICE_OUTPUT
    ) / 1_000_000


def run(client, model: str, workspace: Workspace, reasoning_effort: str | None = None, max_rounds: int = 20):
    """Run the fix loop, then ask for the typed report. Return (summary, report, totals)."""
    messages = [
        {"role": "system", "content": SYSTEM},
        {"role": "user", "content": "The test suite is failing. Find out why and fix it."},
    ]
    extra_body = {"reasoning_effort": reasoning_effort} if reasoning_effort else {}
    totals = {"requests": 0, "prompt_tokens": 0, "cached_tokens": 0, "completion_tokens": 0, "reasoning_tokens": 0}

    for _ in range(max_rounds):
        response = client.chat.completions.create(
            model=model, messages=messages, tools=TOOLS, max_tokens=16000, extra_body=extra_body
        )
        message = response.choices[0].message
        add_usage(totals, response.usage)
        messages.append(assistant_turn(message))
        if not message.tool_calls:
            break
        for call in message.tool_calls:
            result, line = call_tool(workspace, call.function.name, call.function.arguments)
            print(f"tool {line}")
            messages.append({"role": "tool", "tool_call_id": call.id, "content": result})
    else:
        raise RuntimeError(f"the model was still calling tools after {max_rounds} rounds")

    summary = message.content or ""
    messages.append({"role": "user", "content": REPORT_REQUEST})
    response = client.chat.completions.create(
        model=model,
        messages=messages,
        max_tokens=16000,
        response_format={"type": "json_schema", "json_schema": REPORT_SCHEMA},
        extra_body=extra_body,
    )
    add_usage(totals, response.usage)
    report = json.loads(response.choices[0].message.content)
    return summary, report, totals


def main(argv=None, client=None) -> int:
    if client is None:
        from openai import OpenAI

        client = OpenAI(
            api_key=os.environ["NEBIUS_API_KEY"],
            base_url=os.environ.get("NEBIUS_BASE_URL", DEFAULT_BASE_URL),
        )
    model = os.environ.get("NEBIUS_MODEL", DEFAULT_MODEL)
    effort = os.environ.get("GLM_REASONING_EFFORT") or None
    source = Path(os.environ.get("PROJECT_DIR", SAMPLE_DIR))

    started = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="glm-fix-") as scratch:
        workspace = Workspace(source, Path(scratch) / "project")
        summary, report, totals = run(client, model, workspace, reasoning_effort=effort)
        final = workspace.run_tests()
        diff = workspace.diff()
    wall = time.monotonic() - started

    print(diff)
    lines = final["output"].strip().splitlines()
    print(f"tests: {'passed' if final['exit_code'] == 0 else 'FAILED'} ({lines[-1] if lines else 'no output'})")
    print(f"GLM response: {summary}")
    print(json.dumps(report, indent=2))
    print(
        f"usage: requests={totals['requests']} prompt={totals['prompt_tokens']} cached={totals['cached_tokens']} "
        f"completion={totals['completion_tokens']} reasoning={totals['reasoning_tokens']}"
    )
    print(f"cost: ${cost_usd(totals):.4f} at list price, wall {wall:.0f} s")
    return 0 if final["exit_code"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
