"""Local-only rehearsal of a PR check. No remote, hooks or checkout code run.

verify_fixture(case, reviewer) calls reviewer(prompt) once after smoke CI. You
can also supply a verdict or a benchmark record to rehearse a saved decision.
The independent acceptance guard runs only after recording the model output.
Opt-in fast-forwards apply solely to the temporary repository created here.
"""

import ast
import hashlib
import os
import re
import shutil
import subprocess
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory

from cases import FIELDS, LABELS, OPS, SUPPLIERS, SYSTEM, VARS, Case, acceptance


class Hold(Exception):
    """Only fixed, safe messages reach the terminal."""


def _validated(c):
    # Only the built-in generator may supply filenames or Python source.
    if (
        type(c) is not Case
        or any(type(x) is not str for x in (c.id, c.supplier, c.op, c.var))
        or not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,63}", c.id)
        or c.op not in OPS
        or not any(c.supplier in names and c.var in VARS[split] for split, names in SUPPLIERS.items())
    ):
        raise Hold("Unrecognized synthetic PR.")
    for bits in (c.actual,) if c.profile is None else (c.actual, c.profile):
        if (
            type(bits) is not tuple
            or len(bits) != 3
            or any(type(v) is not int or v not in (0, 1) for v in bits)
        ):
            raise Hold("Invalid synthetic fields.")
    return Case(c.id, c.supplier, c.op, c.var, c.profile, c.actual)


def _git(root, *args):
    git = shutil.which("git", path=os.defpath)
    if not git:
        raise Hold("Git unavailable.")
    env = dict(
        PATH=os.defpath,
        HOME=str(root),
        LC_ALL="C",
        GIT_CONFIG_NOSYSTEM="1",
        GIT_CONFIG_GLOBAL=os.devnull,
        GIT_ATTR_NOSYSTEM="1",
        GIT_TERMINAL_PROMPT="0",
        GIT_ALLOW_PROTOCOL="",
        GIT_CEILING_DIRECTORIES=str(root.parent.resolve()),
    )
    if args[0] != "init":
        # Never let Git discover a repository above the temporary working tree.
        if not (root / ".git").is_dir() or (root / ".git").is_symlink():
            raise Hold("Fixture repository unavailable.")
        env.update(GIT_DIR=str(root / ".git"), GIT_WORK_TREE=str(root))
    # Deterministic SHAs allow a saved review receipt to be checked later.
    for role in ("AUTHOR", "COMMITTER"):
        env.update(
            {
                f"GIT_{role}_NAME": "Layover Demo",
                f"GIT_{role}_EMAIL": "fixture@example.invalid",
                f"GIT_{role}_DATE": "2026-12-01T12:00:00+00:00",
            }
        )
    return subprocess.run(
        [
            git,
            "--no-pager",
            "-c",
            "core.hooksPath=" + os.devnull,
            "-c",
            "core.fsmonitor=false",
            "-c",
            "commit.gpgSign=false",
            "-c",
            "protocol.allow=never",
            *args,
        ],
        cwd=root,
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
        timeout=10,
    ).stdout


def _stub_v2(*, amount, until, guests):
    """The existing smoke check only guarantees a well-formed booking."""
    return type(amount) is int and amount > 0 and type(until) is date and type(guests) is int and guests > 0


def _smoke(c, source):
    # Interpret only the three field references from the exact committed
    # fixture. Never import or eval code from the PR.
    if source != c.source(True):
        return False
    visit = dict(
        euros=180,
        cents=18000,
        check_out=date(2027, 1, 29),
        last_night=date(2027, 1, 28),
        adults=2,
        people=3,
    )
    call = ast.parse(source).body[0].body[0].value
    if not isinstance(call, ast.Call) or call.args or call.func.attr != c.op + "_v2":
        return False
    args = {
        kw.arg: visit[kw.value.attr]
        for kw in call.keywords
        if isinstance(kw.value, ast.Attribute) and kw.value.value.id == c.var
    }
    return tuple(args) == FIELDS and _stub_v2(**args)


def _prepare(root, c, out):
    def git(*args):
        return _git(root, *args)

    branch = "pr/" + c.id
    contract_path = "contracts/" + c.supplier + ".md"
    out.update(id=c.id, branch=branch, path=c.file, contract_path=contract_path)
    git("init", "--quiet", "--initial-branch=main", "--template=")
    (root / c.file).parent.mkdir(parents=True)
    (root / c.file).write_text(c.source(False))
    if c.profile is not None:
        (root / "contracts").mkdir()
        (root / contract_path).write_text(c.contract() + "\n")
    git("add", "--", ".")
    git("commit", "-qm", "Layover baseline")
    base = git("rev-parse", "HEAD").strip()
    git("checkout", "-qb", branch)
    (root / c.file).write_text(c.source(True))
    git("commit", "-qm", "Migrate supplier tool " + c.id, "--", c.file)
    head = git("rev-parse", "HEAD").strip()
    out.update(base=base, head=head, new_head=base)
    if git("remote") or git("diff", "--name-only", base, head).splitlines() != [c.file]:
        raise Hold("Unexpected repository state.")
    raw = git("diff", "--no-color", "--no-ext-diff", "--no-textconv", base, head, "--", c.file)
    # Strip Git's two metadata lines. Keep the entire actual unified diff.
    diff = raw.split("\n", 2)[2]
    contract = (
        git("show", base + ":" + contract_path).rstrip("\n")
        if c.profile is not None
        else f"{c.supplier} v2: contract missing from this review snapshot."
    )
    prompt = (
        f"{SYSTEM}\n\n{contract_path}\n{contract}\n\n"
        f"PR: Move the {c.op} tool to {c.supplier} v2.\n{diff}Review decision:"
    )
    if diff != c.patch() or prompt != c.prompt():
        raise Hold("Committed patch or prompt does not match the review request.")
    out.update(diff=diff, contract=contract, prompt_sha256=hashlib.sha256(prompt.encode()).hexdigest())
    out["ci"] = "FAIL"
    if not _smoke(c, git("show", head + ":" + c.file)):
        raise Hold("Supplier smoke test failed.")
    out["ci"] = "PASS"
    return prompt


def _judge(c, code, out):
    out["model_status"] = "APPROVE" if code == "A" else "HUMAN REVIEW" if code == "E" else "BLOCK"
    out["verdict"] = code
    if c.profile is None or sum(a != b for a, b in zip(c.actual, c.profile)) > 1:
        reason = "Missing supplier contract." if c.profile is None else "Multiple contract mismatches."
        out.update(status="HUMAN REVIEW", acceptance="UNRESOLVED", reason=reason)
        return
    expected, failures = acceptance(c)
    out.update(acceptance="PASS" if expected == "A" else "FAIL", failures=failures)
    if code == "A" and failures:
        reason = "The independent acceptance check rejected this approval."
        status = "HOLD"
    else:
        status, reason = out["model_status"], LABELS[code]
    if failures.get("amount") == ("180", "18000"):
        reason += " The supplier expects cents. Sending 180 charges €1.80 instead of €180.00, a €178.20 undercharge."
    out.update(status=status, reason=reason)


def _fast_forward(root, out):
    """Move only main in this throwaway repo, to the exact reviewed commit."""
    if (
        out["status"] != "APPROVE"
        or out["verdict"] != "A"
        or out["ci"] != "PASS"
        or out["acceptance"] != "PASS"
        or not re.fullmatch(r"[a-f0-9]{40}", out["head"])
    ):
        raise Hold("Missing approval or checks.")
    _git(root, "checkout", "-q", "main")
    if (
        _git(root, "rev-parse", "HEAD").strip() != out["base"]
        or _git(root, "rev-parse", "refs/heads/" + out["branch"]).strip() != out["head"]
        or _git(root, "status", "--porcelain")
        or _git(root, "remote")
    ):
        raise Hold("Base or PR branch changed after review.")
    _git(root, "merge", "--ff-only", "--no-edit", out["head"])
    new_head = _git(root, "rev-parse", "refs/heads/main").strip()
    if new_head != out["head"] or _git(root, "status", "--porcelain"):
        raise Hold("Could not verify local fast-forward.")
    out.update(new_head=new_head, merged=True)


def verify_fixture(case, verdict, *, merge=False):
    """Return a JSON-ready receipt. Only a fresh reviewer can merge the fixture."""
    out = dict(
        status="HOLD",
        model_status=None,
        verdict=None,
        ci="NOT RUN",
        acceptance="NOT RUN",
        head=None,
        base=None,
        new_head=None,
        path=None,
        diff=None,
        merged=False,
    )
    try:
        if type(merge) is not bool or (merge and not callable(verdict)):
            raise Hold("A fixture merge requires a fresh reviewer.")
        c = _validated(case)
        with TemporaryDirectory(prefix="layover-review-") as tmp:
            root = Path(tmp)
            prompt = _prepare(root, c, out)
            reply = verdict(prompt) if callable(verdict) else verdict
            if type(reply) is dict:
                if merge and ("text" not in reply or "verdict" in reply or "truth" in reply):
                    raise Hold("Saved reviews cannot merge a fixture.")
                if reply.get("error") or any(
                    reply.get(k, out[k]) != out[k] for k in ("id", "prompt_sha256", "head")
                ):
                    raise Hold("Failed or stale model review.")
                reply = reply.get("verdict", reply.get("text"))
            if type(reply) is not str or reply not in LABELS:
                raise Hold("Invalid or missing model response.")
            if (
                _git(root, "rev-parse", "HEAD").strip() != out["head"]
                or _git(root, "status", "--porcelain")
                or _git(root, "remote")
            ):
                raise Hold("PR changed after review.")
            _judge(c, reply, out)
            if merge and out["status"] == "APPROVE":
                _fast_forward(root, out)
    except Exception as exc:
        out.update(
            status="HOLD", reason=str(exc) if isinstance(exc, Hold) else "Review could not be verified."
        )
    return out
