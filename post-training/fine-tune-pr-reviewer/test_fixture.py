"""Offline checks of the synthetic review gate. Only ephemeral local Git is used."""

import hashlib
import json
import os
import unittest
from dataclasses import replace
from unittest.mock import Mock, patch

import fixture
from cases import acceptance, cases


class FixtureTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.amount, cls.clean, cls.missing, *_ = cases()

    def test_real_diff_order_and_cleanup(self):
        order, roots = [], []

        def smoke(*args):
            order.append("smoke")
            return original_smoke(*args)

        def review(prompt):
            order.append("review")
            self.assertEqual(prompt, self.clean.prompt())
            return {"text": "A"}

        def guard(case):
            order.append("guard")
            return acceptance(case)

        original_smoke, original_git = fixture._smoke, fixture._git

        def git(root, *args):
            roots.append(root)
            return original_git(root, *args)

        # The mock PR and its git index must not consult the caller's checkout.
        with (
            patch.dict(
                os.environ,
                {"GIT_DIR": "/nonexistent/layover.git", "GIT_INDEX_FILE": "/nonexistent/layover.index"},
            ),
            patch.object(fixture, "_git", git),
            patch.object(fixture, "_smoke", smoke),
            patch.object(fixture, "acceptance", guard),
        ):
            receipt = fixture.verify_fixture(self.clean, review)
        self.assertEqual(order, ["smoke", "review", "guard"])
        self.assertTrue(roots and len(set(roots)) == 1 and not roots[0].exists())
        self.assertEqual(receipt["status"], "APPROVE")
        self.assertFalse(receipt["merged"])
        self.assertEqual(receipt["branch"], "pr/" + self.clean.id)
        self.assertRegex(receipt["head"], r"^[a-f0-9]{40}$")
        self.assertNotEqual(receipt["base"], receipt["head"])
        self.assertEqual(receipt["diff"], self.clean.patch())
        self.assertEqual(receipt["contract"], self.clean.contract())
        digest = hashlib.sha256(self.clean.prompt().encode()).hexdigest()
        self.assertEqual(receipt["prompt_sha256"], digest)
        json.dumps(receipt, allow_nan=False)

    def test_typing_and_full_acceptance_are_distinct(self):
        blocked = fixture.verify_fixture(self.amount, "B")
        self.assertEqual(blocked["status"], "BLOCK")
        self.assertEqual(blocked["ci"], "PASS")
        self.assertEqual(blocked["acceptance"], "FAIL")
        self.assertIn("€178.20 undercharge", blocked["reason"])
        unsafe = fixture.verify_fixture(self.amount, "A")
        self.assertEqual(unsafe["head"], blocked["head"])
        self.assertEqual(unsafe["model_status"], "APPROVE")
        self.assertEqual(unsafe["status"], "HOLD")
        self.assertFalse(unsafe["merged"])

    def test_human_review_for_ambiguity(self):
        ambiguous = replace(self.clean, actual=tuple(1 - x for x in self.clean.profile))
        for c in (self.missing, ambiguous):
            result = fixture.verify_fixture(c, "A")
            self.assertEqual(result["ci"], "PASS")
            self.assertEqual(result["status"], "HUMAN REVIEW")
            self.assertEqual(result["acceptance"], "UNRESOLVED")

    def test_avoid_approval_on_invalid_evidence(self):
        for verdict in (
            "A or B",
            None,
            {"head": "0" * 40, "verdict": "A"},
            {"prompt_sha256": "bad", "text": "A"},
            {"error": "timeout", "text": "A"},
        ):
            result = fixture.verify_fixture(self.clean, verdict)
            self.assertEqual(result["status"], "HOLD")
            self.assertFalse(result["merged"])
        with patch.object(fixture, "_smoke", return_value=False):
            client = Mock(return_value="A")
            result = fixture.verify_fixture(self.clean, client)
            client.assert_not_called()
            self.assertEqual((result["status"], result["ci"]), ("HOLD", "FAIL"))

    def test_invalid_sources_and_git_failure(self):
        with patch.object(fixture, "_git") as git:
            for case in (
                replace(self.clean, supplier="../x"),
                replace(self.clean, op="other()"),
                replace(self.clean, id="../../x"),
                replace(self.clean, var="exec()"),
            ):
                self.assertEqual(fixture.verify_fixture(case, "A")["status"], "HOLD")
            git.assert_not_called()
        with patch.object(fixture, "_git", side_effect=OSError("hidden error details")):
            result = fixture.verify_fixture(self.clean, "A")
            self.assertEqual(result["status"], "HOLD")
            self.assertNotIn("hidden error details", str(result))

    def test_gate_for_all_fixed_cases(self):
        for c in cases():
            code = c.label()
            out = {}
            fixture._judge(c, code, out)
            expected = {"A": "APPROVE", "E": "HUMAN REVIEW"}.get(code, "BLOCK")
            self.assertEqual(out["status"], expected)
            self.assertEqual(out["verdict"], code)

    def test_saved_or_stale_decision_cannot_move_main(self):
        saved = {"verdict": "A", "truth": "A"}
        for answer in ("A", saved, lambda _: saved, lambda _: {"text": "A", "head": "0" * 40}):
            result = fixture.verify_fixture(self.clean, answer, merge=True)
            self.assertFalse(result["merged"])
            self.assertEqual(result["new_head"], result["base"])
            self.assertEqual(result["status"], "HOLD")

    def test_roll_forward_only_in_temp_repo(self):
        git = fixture._git
        merges = []

        def record(root, *args):
            if args[0] == "merge":
                self.assertEqual(git(root, "remote"), "")
                self.assertEqual(git(root, "branch", "--show-current").strip(), "main")
                merges.append((root, args))
            return git(root, *args)

        with patch.object(fixture, "_git", record):
            result = fixture.verify_fixture(self.clean, lambda _: "A", merge=True)
        self.assertTrue(result["merged"])
        self.assertEqual(len(merges), 1)
        self.assertEqual(merges[0][1], ("merge", "--ff-only", "--no-edit", result["head"]))
        self.assertFalse(merges[0][0].exists())
        self.assertEqual(result["head"], result["new_head"])
        self.assertNotEqual(result["new_head"], result["base"])


if __name__ == "__main__":
    unittest.main()
