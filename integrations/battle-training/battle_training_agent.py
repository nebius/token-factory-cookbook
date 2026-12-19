# /// script
# requires-python = ">=3.10"
# dependencies = [
#     "openai>=1.65.0",
#     "python-dotenv>=1.0.1",
# ]
# ///
"""Build and locally benchmark a battle.training Season 3 bot using Nebius Token Factory.

Connects to the live battle.training Streamable HTTP MCP server
(https://api.battle.training/mcp) to fetch the Season 3 starter controller and
rules, asks an open coding model on Nebius Token Factory to improve the
controller, validates the generated JavaScript, and optionally runs a local
match against house-starter using the official battle.training SDK.

Run without credentials:
    uv run battle_training_agent.py --dry-run

Run with Nebius Token Factory:
    uv run --env-file .env battle_training_agent.py --seeds 4 --out bot.mjs
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

MCP_URL = "https://api.battle.training/mcp"
ARENA_SIM_URL = "https://api.battle.training/sdk/arena-sim.mjs"
LOCAL_TEST_URL = "https://api.battle.training/sdk/local-test.mjs"
NEBIUS_BASE_URL = "https://api.tokenfactory.nebius.com/v1"
DEFAULT_MODEL = "Qwen/Qwen3-Coder-480B-A35B-Instruct"
USER_AGENT = "nebius-token-factory-cookbook/battle-training"


def parse_mcp_response(raw_body: str) -> dict[str, Any]:
    """Parse either a JSON-RPC object or a Streamable HTTP SSE message."""
    text = raw_body.strip()
    if not text:
        raise ValueError("Empty MCP response body")
    for line in text.splitlines():
        if line.startswith("data: "):
            payload = line[6:].strip()
            if payload:
                return json.loads(payload)
    return json.loads(text)


def mcp_call(method: str, params: dict[str, Any] | None = None, timeout: int = 20) -> dict[str, Any]:
    """Invoke a JSON-RPC method on the battle.training Streamable HTTP MCP server."""
    body = json.dumps(
        {"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}
    ).encode("utf-8")
    req = urllib.request.Request(
        MCP_URL,
        data=body,
        headers={
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
            "User-Agent": USER_AGENT,
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:  # nosec B310
        data = parse_mcp_response(resp.read().decode("utf-8"))
    if "error" in data:
        raise RuntimeError(f"MCP error: {data['error']}")
    return data.get("result", {})


def fetch_mcp_context() -> dict[str, Any]:
    """Fetch available MCP tools, starter controller source, and current ladder snapshot."""
    tools_res = mcp_call("tools/list")
    tool_names = [t.get("name", "") for t in tools_res.get("tools", []) if isinstance(t, dict)]

    starter_res = mcp_call("tools/call", {"name": "get_starter", "arguments": {}})
    starter_code = "\n".join(
        item.get("text", "")
        for item in starter_res.get("content", [])
        if isinstance(item, dict) and item.get("type") == "text"
    ).strip()

    api_res = mcp_call("tools/call", {"name": "controller_api", "arguments": {"theater": "armor"}})
    api_doc = "\n".join(
        item.get("text", "")
        for item in api_res.get("content", [])
        if isinstance(item, dict) and item.get("type") == "text"
    ).strip()

    return {
        "tool_names": tool_names,
        "starter_code": starter_code,
        "api_doc_excerpt": api_doc[:4000],
    }


def extract_js_source(model_output: str) -> str:
    """Extract JavaScript controller source from raw text or a fenced markdown block."""
    match = re.search(r"```(?:javascript|js|mjs)?\s*\n(.*?)```", model_output, flags=re.DOTALL)
    return (match.group(1) if match else model_output).strip()


def validate_controller_source(source: str) -> list[str]:
    """Return a list of structural issues found in a battle.training JS controller."""
    issues: list[str] = []
    if len(source.splitlines()) < 10:
        issues.append("Controller source is unexpectedly short (<10 lines).")
    if not re.search(r"\b(?:export\s+(?:async\s+)?function\s+hello|hello\s*\(|hello\s*[:=])", source):
        issues.append("Missing `hello` handler in controller.")
    if not re.search(r"\b(?:export\s+(?:async\s+)?function\s+tick|tick\s*\(|tick\s*[:=])", source):
        issues.append("Missing `tick` handler in controller.")
    if "process.env" in source or "child_process" in source:
        issues.append("Controller must be pure deterministic JS without Node host access.")
    return issues


def build_generation_messages(starter_code: str, api_doc_excerpt: str, strategy_note: str) -> list[dict[str, str]]:
    """Construct chat messages for Nebius Token Factory."""
    system_prompt = (
        "You are an expert game AI engineer writing a deterministic JavaScript ES module "
        "controller for battle.training Season 3 (Combined Arms). "
        "Return ONLY valid JavaScript inside a single ```js fenced block. "
        "Preserve the `export default { hello(h) { ... }, tick(obs) { ... } }` structure from "
        "the starter, respect `h.rules.terrainSpeed[class] > 0`, and never import external packages."
    )
    user_prompt = (
        f"Strategy focus: {strategy_note}\n\n"
        "Controller API excerpt:\n"
        f"{api_doc_excerpt}\n\n"
        "Current starter controller:\n"
        f"```js\n{starter_code}\n```\n\n"
        "Improve target selection (focus-fire low-HP threats), objective control, and terrain "
        "avoidance so the controller consistently beats house-starter."
    )
    return [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_prompt},
    ]


def generate_controller(
    starter_code: str,
    api_doc_excerpt: str,
    *,
    api_key: str,
    model: str = DEFAULT_MODEL,
    base_url: str = NEBIUS_BASE_URL,
    strategy_note: str = "Coordinated focus-fire and early hill control across nature, city, and bridge maps.",
) -> str:
    """Call Nebius Token Factory to produce an improved controller."""
    from openai import OpenAI

    client = OpenAI(base_url=base_url, api_key=api_key)
    response = client.chat.completions.create(
        model=model,
        temperature=0.2,
        max_tokens=4096,
        messages=build_generation_messages(starter_code, api_doc_excerpt, strategy_note),
    )
    content = response.choices[0].message.content or ""
    return extract_js_source(content)


def run_local_benchmark(controller_path: Path, *, seeds: int = 2, opponents: str = "house-starter") -> tuple[int, str]:
    """Download the battle.training SDK into a temp directory and benchmark controller_path with Node."""
    if not shutil.which("node"):
        return -1, "Node.js not found on PATH; skipping local match benchmark."

    with tempfile.TemporaryDirectory(prefix="bt-sdk-") as tmp:
        tmp_dir = Path(tmp)
        for url, filename in [(ARENA_SIM_URL, "arena-sim.mjs"), (LOCAL_TEST_URL, "local-test.mjs")]:
            req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=25) as resp:  # nosec B310
                (tmp_dir / filename).write_bytes(resp.read())

        target_bot = tmp_dir / "controller.mjs"
        target_bot.write_text(controller_path.read_text(encoding="utf-8"), encoding="utf-8")

        cmd = [
            "node",
            str(tmp_dir / "local-test.mjs"),
            str(target_bot),
            "--rules",
            "s3",
            "--seeds",
            str(seeds),
            "--vs",
            opponents,
        ]
        proc = subprocess.run(cmd, cwd=tmp_dir, capture_output=True, text=True, timeout=120, check=False)  # nosec B603
        output = (proc.stdout + "\n" + proc.stderr).strip()
        return proc.returncode, output


def main(argv: list[str] | None = None) -> int:
    try:
        from dotenv import load_dotenv

        load_dotenv()
    except ImportError:
        pass

    parser = argparse.ArgumentParser(description="Generate and benchmark a battle.training bot via Nebius Token Factory.")
    parser.add_argument("--dry-run", action="store_true", help="Fetch live MCP context and validate starter without calling Nebius API.")
    parser.add_argument("--model", default=os.environ.get("NEBIUS_MODEL", DEFAULT_MODEL), help="Nebius Token Factory model ID.")
    parser.add_argument("--base-url", default=os.environ.get("NEBIUS_BASE_URL", NEBIUS_BASE_URL), help="OpenAI-compatible base URL.")
    parser.add_argument("--strategy", default="Coordinated focus-fire and early hill control across nature, city, and bridge maps.", help="Strategy instruction for the model.")
    parser.add_argument("--out", type=Path, default=Path("generated_controller.mjs"), help="Output path for the generated controller.")
    parser.add_argument("--seeds", type=int, default=2, help="Number of seeds for local-test.mjs (0 to skip).")
    parser.add_argument("--vs", default="house-starter", help="Comma-separated house bots for local-test.mjs.")
    args = parser.parse_args(argv)

    print(f"[1/4] Connecting to battle.training MCP ({MCP_URL})...")
    ctx = fetch_mcp_context()
    print(f"      Discovered {len(ctx['tool_names'])} MCP tools; starter length = {len(ctx['starter_code'])} chars.")

    if args.dry_run:
        issues = validate_controller_source(ctx["starter_code"])
        print(f"[2/4] Dry-run mode: skipped Nebius inference. Starter validation issues: {issues or 'none'}.")
        args.out.write_text(ctx["starter_code"] + "\n", encoding="utf-8")
        print(f"[3/4] Wrote starter snapshot to {args.out}.")
        if args.seeds > 0:
            code, out = run_local_benchmark(args.out, seeds=args.seeds, opponents=args.vs)
            print(f"[4/4] Local benchmark exit={code}:\n{out[:1200]}")
        else:
            print("[4/4] Local benchmark skipped (--seeds 0).")
        return 0 if not issues else 1

    api_key = os.environ.get("NEBIUS_API_KEY", "").strip()
    if not api_key:
        print("Error: NEBIUS_API_KEY is not set. Copy env.example to .env or pass --dry-run.", file=sys.stderr)
        return 2

    print(f"[2/4] Generating improved controller with {args.model} via Nebius Token Factory...")
    source = generate_controller(
        ctx["starter_code"],
        ctx["api_doc_excerpt"],
        api_key=api_key,
        model=args.model,
        base_url=args.base_url,
        strategy_note=args.strategy,
    )
    issues = validate_controller_source(source)
    args.out.write_text(source + "\n", encoding="utf-8")
    print(f"[3/4] Saved generated controller to {args.out} ({len(source.splitlines())} lines). Issues: {issues or 'none'}.")
    if issues:
        return 1

    if args.seeds > 0:
        print(f"[4/4] Running local Season 3 benchmark (--seeds {args.seeds} --vs {args.vs})...")
        code, out = run_local_benchmark(args.out, seeds=args.seeds, opponents=args.vs)
        print(out)
        return 0 if code == 0 else code

    print("[4/4] Done (local benchmark skipped with --seeds 0).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
