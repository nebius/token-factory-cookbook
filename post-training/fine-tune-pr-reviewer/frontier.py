"""Single-turn, tools-off CLI clients for synthetic pull requests. No saved answers.

Call check(model) once before a run. predict(model, prompt) measures one fresh
CLI process including startup/network. Costs are API equivalents, not invoices.
Astra's JSON stream may omit server model identity, so the model is pinned on
the command line and any contradictory metadata is rejected.
"""

import json
import math
import os
import re
import shutil
import signal
import subprocess as sp
import tempfile
import threading
import time

MODELS = {"astra": "gpt-6.3-astra", "fable": "claude-fable-5-2"}
_COMMANDS = {"astra": "codex", "fable": "claude"}
_AUTH = {"astra": "Sign in with codex login.", "fable": "Sign in with claude auth login."}
_ACTIVE = set()
_LOCK = threading.RLock()


class FrontierError(RuntimeError):
    """Sanitized errors, safe for presentation without prompts or CLI logs."""


def _binary(model):
    if model not in MODELS:
        raise FrontierError("Choose astra or fable.")
    path = shutil.which(_COMMANDS[model])
    if not path:
        raise FrontierError(f"{_COMMANDS[model]} unavailable. Check PATH.")
    return os.path.abspath(path)


def _command(model):
    path = _binary(model)
    if model == "astra":
        return [
            path,
            "exec",
            "--model",
            MODELS[model],
            "--sandbox",
            "read-only",
            "--skip-git-repo-check",
            "--ephemeral",
            "--ignore-user-config",
            "--no-subagents",
            "--disable",
            "shell_tool",
            "--disable",
            "unified_exec",
            "--disable",
            "apps",
            "--disable",
            "browser_use",
            "--disable",
            "computer_use",
            "--disable",
            "hooks",
            "--disable",
            "memories",
            "-c",
            'web_search="disabled"',
            "-c",
            'model_reasoning_effort="medium"',
            "-c",
            "project_doc_max_bytes=0",
            "--color",
            "never",
            "--json",
            "-",
        ]
    return [
        path,
        "--print",
        "--model",
        MODELS[model],
        "--no-session-persistence",
        "--tools",
        "",
        "--strict-mcp-config",
        "--disable-slash-commands",
        "--no-chrome",
        "--restricted",
        "--setting-sources",
        "",
        "--permission-mode",
        "dontAsk",
        "--output-format",
        "json",
    ]


def _stop(child):
    if child.poll() is not None:
        return
    try:
        os.killpg(child.pid, signal.SIGTERM)
        try:
            child.wait(timeout=1.5)
        except sp.TimeoutExpired:
            os.killpg(child.pid, signal.SIGKILL)
            child.wait()
    except ProcessLookupError:
        pass


def cancel_all():
    """Stop only active CLI calls owned by this instance, including child processes."""
    with _LOCK:
        children = tuple(_ACTIVE)
    for child in children:
        _stop(child)


def _run(args, prompt, timeout):
    # Use existing CLI logins. Never pass project keys or parent session variables.
    keep = (
        "HOME",
        "USER",
        "LOGNAME",
        "SHELL",
        "LANG",
        "LC_ALL",
        "TMPDIR",
        "CODEX_HOME",
        "CLAUDE_CONFIG_DIR",
        "SSL_CERT_FILE",
        "NODE_EXTRA_CA_CERTS",
    )
    env = {k: os.environ[k] for k in keep if k in os.environ}
    env.update(PATH=os.environ["PATH"], NO_COLOR="1", TERM="dumb")
    try:
        with tempfile.TemporaryDirectory(prefix="layover-") as cwd:
            child = sp.Popen(
                args,
                cwd=cwd,
                env=env,
                stdin=sp.PIPE,
                stdout=sp.PIPE,
                stderr=sp.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                start_new_session=True,
            )
            try:
                with _LOCK:
                    _ACTIVE.add(child)
                out, err = child.communicate(prompt, timeout=timeout)
                return child.returncode, out, err
            finally:
                with _LOCK:
                    _ACTIVE.discard(child)
                _stop(child)
    except sp.TimeoutExpired:
        raise FrontierError(f"Reviewer CLI timed out after {timeout}s.") from None
    except OSError:
        raise FrontierError("Could not launch or read the reviewer CLI.") from None


def check(model: str) -> str:
    """Check binary and signed-in state, without sending a review request."""
    auth = ["login", "status"] if model == "astra" else ["auth", "status"]
    code, out, _ = _run([_binary(model), *auth], "", 12)
    if code:
        raise FrontierError(_AUTH[model])
    if model == "fable":
        try:
            if json.loads(out).get("loggedIn") is not True:
                raise FrontierError(_AUTH[model])
        except (ValueError, AttributeError):
            raise FrontierError("Claude login status unavailable.") from None
    return MODELS[model]


def _error(model, logs):
    detail = logs.lower()
    if any(x in detail for x in ("429", "rate limit", "usage limit", "quota exceeded")):
        raise FrontierError("Rate or usage limit reached. No retry or fallback.")
    if any(
        x in detail
        for x in (
            "401",
            "not logged",
            "unauthorized",
            "login required",
            "authenticate",
            "authentication",
            "sign in",
            "oauth",
        )
    ):
        raise FrontierError(_AUTH[model])
    raise FrontierError(f"{MODELS[model]} request failed. Check CLI access and network.")


def _astra(out, err):
    settings = {
        "model": MODELS["astra"],
        "provider": "openai",
        "sandbox": "read-only",
        "reasoning effort": "medium",
    }
    for key, val in re.findall(r"(?m)^(model|provider|sandbox|reasoning effort): (.+)$", err):
        if val != settings[key]:
            raise FrontierError("Astra CLI settings changed.")
    if re.search(
        r"(?im)^(?:exec|tool |mcp call|web search)|(?:switched models?|model fallback|fallback model)", err
    ):
        raise FrontierError("Unexpected Astra tool or model switch.")
    turns, answers, usage = [], [], {}
    for line in out.splitlines():
        if not line.strip():
            continue
        event = json.loads(line)
        kind, item = event["type"], event.get("item", {})
        for record in (event, item):
            if any(record.get(k, settings[k]) != settings[k] for k in ("model", "provider")):
                raise FrontierError("Unexpected Astra model or provider.")
        # Some CLI builds report a transient reconnect on the JSON stream
        # before the same turn completes. Still require one answer and usage.
        if (
            kind == "error"
            and not answers
            and not item
            and re.fullmatch(r"Reconnecting\.{3} [0-9]+/[0-9]+", event.get("message", ""))
        ):
            print("Astra CLI reconnected during this request.", flush=True)
            continue
        if kind in ("thread.started", "turn.started", "turn.completed"):
            turns.append(kind)
            if kind == "turn.completed":
                usage = event.get("usage") or {}
        elif (
            turns == ["thread.started", "turn.started"]
            and kind in ("item.started", "item.completed")
            and item.get("type") in ("agent_message", "reasoning")
        ):
            if kind == "item.completed" and item["type"] == "agent_message":
                answers.append(item["text"])
        else:
            event_type = str(kind) + "/" + str(item.get("type", "-"))
            if not re.fullmatch(r"[a-z._-]{1,40}/[a-z._-]{1,40}", event_type):
                event_type = "unknown"
            raise FrontierError(f"Unexpected Astra event ({event_type}). Review discarded.")
    if turns != ["thread.started", "turn.started", "turn.completed"] or len(answers) != 1:
        raise FrontierError("Expected one complete Astra turn and one answer.")
    return answers[0], usage


def _fable(out):
    data = json.loads(out)
    if data.get("is_error"):
        _error("fable", out)
    models = data["modelUsage"]
    if set(models) != {MODELS["fable"]}:
        raise FrontierError("Fable 5.2 model ID could not be verified.")
    if data.get("permission_denials") or data.get("num_turns", 1) != 1:
        raise FrontierError("Unexpected Fable tool request or extra turn.")
    usage = models[MODELS["fable"]]
    if usage.get("webSearchRequests", 0) or usage.get("canonicalModel", MODELS["fable"]) != MODELS["fable"]:
        raise FrontierError("Unexpected Fable tool or model switch.")
    return data["result"], dict(usage, total_cost_usd=data.get("total_cost_usd"))


def _meter(model, usage):
    # Astra short context rates checked 2026-12-28, USD per million tokens.
    # https://developers.openai.com/api/docs/pricing
    # https://platform.claude.com/docs/en/about-claude/pricing
    astra = model == "astra"
    fields = (
        ("input_tokens", "cached_input_tokens", "cache_write_input_tokens", "output_tokens")
        if astra
        else ("inputTokens", "cacheReadInputTokens", "cacheCreationInputTokens", "outputTokens")
    )
    total, cached, writes, output = (usage.get(key) for key in fields)
    if (
        any(type(v) is not int or v < 0 for v in (total, cached, writes, output))
        or not output
        or (astra and total < cached + writes)
    ):
        raise FrontierError("Missing or invalid review token usage.")
    # Claude reports uncached input separately. Codex includes cache reads and
    # writes in the total. Both count reasoning inside the output token figure.
    if not astra:
        total += cached + writes
    if total == 0:
        raise FrontierError("Missing review input tokens.")
    if astra:
        if total > 272_000:
            raise FrontierError("Astra input exceeds this demo's pricing range.")
        # Assume 30-minute writes when Codex reports cache creation without a TTL.
        cost = ((total - cached - writes) * 8 + cached * 0.40 + writes * 10 + output * 40) / 1e6
        basis = "astra_api_standard"
    else:
        cost = next(
            (
                v
                for v in (usage.get("total_cost_usd"), usage.get("costUSD"))
                if type(v) in (int, float) and 0 < v < math.inf
            ),
            None,
        )
        if cost is None:
            raise FrontierError("Claude Code did not report a valid USD estimate.")
        basis = "claude_cli_list"
    return dict(
        input_tokens=total,
        cached_input_tokens=cached,
        cache_write_input_tokens=writes,
        output_tokens=output,
        cost_usd=cost,
        cost_basis=basis,
    )


def predict(model: str, prompt: str) -> dict:
    """Run a fresh request with a synthetic diff and supplier contract and return the raw reply."""
    if not isinstance(prompt, str) or not prompt.strip():
        raise FrontierError("A nonempty review prompt is required.")
    args = _command(model)
    started = time.monotonic()
    code, out, err = _run(args, prompt, 225)
    elapsed = time.monotonic() - started
    if code:
        _error(model, out + err)
    try:
        text, usage = _astra(out, err) if model == "astra" else _fable(out)
        if not isinstance(text, str) or not text.strip():
            raise FrontierError("The reviewer CLI returned an empty response.")
        return dict(text=text, provider_model=MODELS[model], elapsed_s=elapsed, **_meter(model, usage))
    except (KeyError, ValueError, TypeError, AttributeError, RecursionError, OverflowError):
        raise FrontierError("Malformed reviewer CLI response.") from None
