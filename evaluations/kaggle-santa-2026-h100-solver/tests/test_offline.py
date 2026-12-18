"""Offline tests: no GPU, no Nebius CLI, no Kaggle, no network.

Run from the recipe folder:  python3 -m unittest discover -s tests
"""
import io
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

import launch_nebius_sweep as launcher  # noqa: E402
import run_sweep  # noqa: E402

ENV = {"NEBIUS_PROJECT_ID": "project-test", "NEBIUS_SUBNET_ID": "subnet-test",
       "KAGGLE_USERNAME": "tester", "KAGGLE_KEY": "dummy-key-123"}


def ok(stdout):
    return subprocess.CompletedProcess([], 0, stdout=stdout, stderr="")


def fail(stderr="no capacity"):
    return subprocess.CompletedProcess([], 1, stdout="", stderr=stderr)


class VerifyProgTest(unittest.TestCase):
    def test_accepts_valid_program(self):
        # 3 + 4 = 7, 7 * 3 = 21
        good, msg = run_sweep.verify_prog([3, 4], [7, 21], 100, 4, [["+", 0, 1, 2], ["*", 2, 0, 3]])
        self.assertTrue(good, msg)

    def test_rejects_bad_programs(self):
        cases = [
            ([["-", 0, 1, 2]], "non-pos sub"),
            ([["/", 1, 0, 2]], "bad div"),
            ([["+", 0, 1, 9]], "reg out of range"),
            ([["*", 1, 1, 2], ["*", 2, 2, 2], ["*", 2, 2, 2]], "val out of range"),
            ([["+", 0, 1, 2]], "missing"),
        ]
        for prog, expected in cases:
            good, msg = run_sweep.verify_prog([3, 4], [99], 1000, 4, prog)
            self.assertFalse(good)
            self.assertIn(expected, msg)


class LauncherTest(unittest.TestCase):
    def run_launcher(self, argv, env=ENV):
        out = io.StringIO()
        with mock.patch.dict(os.environ, env, clear=True), redirect_stdout(out):
            try:
                rc = launcher.main(argv)
            except SystemExit as e:
                rc = e.code
        return rc, out.getvalue()

    def test_dry_run_is_offline_and_not_a_batch_name(self):
        with mock.patch("subprocess.run") as run:
            rc, out = self.run_launcher(["--batch", "demo", "--pids", "scored_0702", "--dry-run"])
        self.assertEqual(rc, 0)
        run.assert_not_called()
        self.assertIn("DRY RUN", out)
        self.assertIn('"name": "santa-demo-disk-', out)
        self.assertNotIn("dry-run", out.split("DRY RUN", 1)[1].split("{", 1)[0])
        self.assertNotIn(ENV["KAGGLE_KEY"], out)

    def test_dry_run_needs_no_credentials(self):
        with mock.patch("subprocess.run") as run:
            rc, _ = self.run_launcher(["--batch", "demo", "--pids", "scored_0702", "--dry-run"], env={})
        self.assertEqual(rc, 0)
        run.assert_not_called()

    def test_preemptible_failure_deletes_disk_without_on_demand(self):
        calls = []

        def fake(cmd, **kw):
            calls.append(cmd)
            if cmd[2:4] == ["disk", "create"]:
                return ok(json.dumps({"metadata": {"id": "disk-1"}}))
            if cmd[2:4] == ["instance", "create"]:
                return fail()
            return ok("{}")

        with tempfile.TemporaryDirectory() as d, mock.patch("subprocess.run", side_effect=fake):
            cwd = os.getcwd()
            os.chdir(d)
            try:
                rc, _ = self.run_launcher(["--batch", "demo", "--pids", "scored_0702"])
            finally:
                os.chdir(cwd)
        self.assertNotEqual(rc, 0)
        self.assertEqual(sum(c[2:4] == ["instance", "create"] for c in calls), 1)
        self.assertEqual(sum(c[2:4] == ["disk", "create"] for c in calls), 1)
        self.assertIn(["nebius", "compute", "disk", "delete", "--id", "disk-1"], calls)

    def test_on_demand_only_with_flag_and_one_disk(self):
        specs = []

        def fake(cmd, **kw):
            if cmd[2:4] == ["disk", "create"]:
                return ok(json.dumps({"metadata": {"id": "disk-1"}}))
            if cmd[2:4] == ["instance", "create"]:
                path = Path(cmd[cmd.index("--file") + 1])
                self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
                self.assertEqual(stat.S_IMODE(path.parent.stat().st_mode), 0o700)
                specs.append((path, json.loads(path.read_text())))
                return fail() if len(specs) == 1 else ok(json.dumps({"metadata": {"id": "vm-1"}}))
            return ok("{}")

        with tempfile.TemporaryDirectory() as d, mock.patch("subprocess.run", side_effect=fake) as run:
            cwd = os.getcwd()
            os.chdir(d)
            try:
                rc, out = self.run_launcher(["--batch", "demo", "--pids", "scored_0702", "--allow-on-demand"])
                ids = json.loads(Path("santa_demo_ids.json").read_text())
            finally:
                os.chdir(cwd)
        self.assertEqual(rc, 0)
        self.assertIn("preemptible", specs[0][1]["spec"])
        self.assertNotIn("preemptible", specs[1][1]["spec"])
        disk_creates = [c for c in run.call_args_list if c.args[0][2:4] == ["disk", "create"]]
        self.assertEqual(len(disk_creates), 1)
        for path, _ in specs:
            self.assertFalse(path.exists(), "spec file with the key was left behind")
            self.assertFalse(path.parent.exists(), "private temp folder was left behind")
        self.assertEqual(ids, {"batch": "demo", "vm_id": "vm-1", "disk_id": "disk-1", "billing": "on-demand"})
        self.assertNotIn(ENV["KAGGLE_KEY"], json.dumps(ids))
        self.assertIn("LAUNCHED VM=vm-1 DISK=disk-1", out)

    def test_rejects_unsafe_ids(self):
        with mock.patch("subprocess.run") as run:
            rc, _ = self.run_launcher(["--batch", "demo", "--pids", "a;rm -rf /", "--dry-run"])
        self.assertNotEqual(rc, 0)
        run.assert_not_called()

    def test_run_sh_checks_runner_and_upload(self):
        sh = launcher.render_run_sh("demo", 16, "tester")
        self.assertIn("runner_rc=${PIPESTATUS[0]}", sh)
        self.assertIn("upload_rc=$?", sh)
        done = sh.index("H100_SWEEP_DEMO_DONE")
        self.assertGreater(done, sh.index('[ "$upload_rc" -eq 0 ]'))
        self.assertIn('fail "runner_rc=$runner_rc upload_rc=$upload_rc"', sh)
        self.assertIn("--pids-file demo_pids.txt", sh)
        self.assertIn("sleep 18600", sh)

    def test_cloud_init_writes_pid_list(self):
        args = launcher.parse_args(["--batch", "demo", "--pids", "scored_0702", "scored_0209"])
        _, _, cloud_init = launcher.build_plan(args, ENV, ["scored_0702", "scored_0209"])
        self.assertIn("/opt/santa_sweep/demo_pids.txt", cloud_init)
        self.assertIn("      scored_0209", cloud_init)


class ResumeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.work, self.out = root / "work", root / "out"
        self.work.mkdir()
        self.out.mkdir()
        self.pids = [f"p{i}" for i in range(6)]
        (self.work / "pids.txt").write_text("\n".join(self.pids) + "\n")
        rows = ["id,starting_values,targets,value_limit,registers"]
        rows += [f'{p},"[3, 4]","[7]",100,4' for p in self.pids]
        (self.work / "puzzles.csv").write_text("\n".join(rows) + "\n")
        prog = [["+", 0, 1, 2], ["+", 0, 0, 3]]
        (self.work / "incumbents.json").write_text(json.dumps({p: prog for p in self.pids}))
        done = [{"pid": p, "maxb": 3, "inc": 2, "s1_best": 1, "best_soft": 1, "best_48": 1 if p == "p0" else 2,
                 "delta_48": -1 if p == "p0" else 0, "n_cands": 0, "sec": 1.0, "rc": 0} for p in self.pids[:5]]
        (self.out / "b1_summary.json").write_text(json.dumps(
            {"batch": "b1", "done": 5, "total": 6, "tot_delta": -1, "n_wins": 1,
             "wins": {"p0": {"inc": 2, "new": 1, "delta": -1}}, "results": done}))

    def tearDown(self):
        self.tmp.cleanup()

    def test_skips_done_ids_and_keeps_wins(self):
        solved = []

        def fake_solve(pid, *a, **kw):
            solved.append(pid)
            return ({"pid": pid, "maxb": 3, "inc": 2, "s1_best": 1, "best_soft": 1, "best_48": 1,
                     "delta_48": -1, "n_cands": 1, "sec": 1.0, "rc": 0}, [["+", 0, 1, 2]])

        argv = ["--work-dir", str(self.work), "--pids-file", "pids.txt", "--batch", "b1",
                "--out-dir", str(self.out), "--scratch-dir", str(self.out / "scratch"), "--no-upload"]
        with mock.patch.object(run_sweep, "compile_binaries", return_value=True), \
                mock.patch.object(run_sweep, "solve_one", side_effect=fake_solve), \
                redirect_stdout(io.StringIO()):
            rc = run_sweep.main(argv)
        self.assertEqual(rc, 0)
        self.assertEqual(solved, ["p5"])
        summary = json.loads((self.out / "b1_summary.json").read_text())
        self.assertEqual(sorted(summary["wins"]), ["p0", "p5"])
        self.assertEqual(summary["n_wins"], 2)
        self.assertEqual(summary["done"], 6)
        self.assertEqual(summary["tot_delta"], -2)
        self.assertEqual(len(summary["results"]), 6)

    def test_other_batch_summary_is_ignored(self):
        results, wins = run_sweep.load_state(self.out / "b1_summary.json", "b2")
        self.assertEqual((results, wins), ([], {}))


if __name__ == "__main__":
    unittest.main()
