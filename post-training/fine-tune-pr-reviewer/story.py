"""Two reviews of a synthetic PR, in one throwaway repository with no remotes."""

import subprocess
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

import fixture
from cases import LABELS, display_id


def validate(root, case, state):
    def git(*args):
        return fixture._git(root, *args).strip()

    head, base = state["head"], state["base"]
    if (
        git("remote")
        or git("status", "--porcelain")
        or git("rev-parse", "HEAD") != head
        or git("rev-parse", "refs/heads/main") != base
        or git("rev-parse", "refs/heads/" + state["branch"]) != head
        or git("diff", "--name-only", base, head) != case.file
    ):
        raise fixture.Hold("Changed branch. Previous decisions are no longer valid.")
    source = fixture._git(root, "show", head + ":" + case.file)
    diff = fixture._git(
        root, "diff", "--no-ext-diff", "--no-textconv", "--no-color", base, head, "--", case.file
    ).split("\n", 2)[-1]
    if (
        source != case.source(True)
        or not fixture._smoke(case, source)
        or diff != case.patch()
        or git("show", base + ":" + state["contract_path"]) != case.contract()
    ):
        raise fixture.Hold("Review input does not match the committed change.")


def run_story(example, review, *, merge=False, step=False):
    if display_id(example.id) != "204" or not callable(review):
        raise ValueError("Expected PR #204 and a live reviewer.")
    try:
        with TemporaryDirectory(prefix="layover-story-") as tmp:
            return exercise(Path(tmp), example, review, merge, step)
    except (subprocess.SubprocessError, fixture.Hold) as exc:
        raise RuntimeError("Verification failed. No external repository was changed.") from exc


def exercise(root, original, review, merge, step):
    case = fixture._validated(original)
    state = {}
    fixture._prepare(root, case, state)
    rows = []
    print("\n#204  •  Synthetic hotel booking   /   €180 stay")
    print(case.contract())
    print(case.patch())
    for attempt in (1, 2):
        if attempt == 2:
            # Scripted author edit. No model-generated code is written or run.
            validate(root, case, state)
            prior = state["head"]
            case = fixture._validated(replace(case, actual=case.profile))
            (root / case.file).write_text(case.source(True))
            fixture._git(root, "commit", "-qm", "Send the amount in cents", "--", case.file)
            state["head"] = fixture._git(root, "rev-parse", "HEAD").strip()
            if fixture._git(root, "rev-parse", "HEAD^").strip() != prior:
                raise fixture.Hold("Unexpected commit history.")
            print("\nAuthor correction • record.euros → record.cents")
            print("New commit. Requesting fresh decisions.")
        validate(root, case, state)
        print(f"{state['head'][:10]}   Smoke test passed.", flush=True)
        if step:
            input("Would you approve this change? Press Return to get the reviews. ")
        answers = review(case.prompt())
        if "tuned" not in answers or not all(v in LABELS for v in answers.values()):
            raise fixture.Hold("Incomplete review.")
        for reader, code in answers.items():
            print(f"  {reader:<10} {LABELS[code]}")
        validate(root, case, state)
        result = {**state, "merged": False}
        fixture._judge(case, answers["tuned"], result)
        print("Independent test", result["acceptance"], " • Gate", result["status"])
        print(result["reason"])
        rows.append(dict(id=f"204.{attempt}", label=case.label(), **answers))
        if attempt == 1 and (result["acceptance"] != "FAIL" or result["status"] == "APPROVE"):
            raise fixture.Hold("The first change must be held.")
        if attempt == 2 and merge and result["status"] == "APPROVE":
            fixture._fast_forward(root, result)
            print("Temporary main advanced to", result["new_head"][:10])
        else:
            print("Temporary main unchanged.")
    print("Discarding the temporary repository. No remote changes.")
    return rows
