import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import speedrun  # noqa: E402


def _header(status="success", samples=300, strict=0.8, loose=0.85, inp=1000, out=60000, reasoning=50000):
    metric = lambda value: SimpleNamespace(value=value)  # noqa: E731
    score = SimpleNamespace(
        metrics={
            "strict_prompt_accuracy": metric(strict),
            "strict_instruction_accuracy": metric(strict + 0.05),
            "loose_prompt_accuracy": metric(loose),
            "loose_instruction_accuracy": metric(loose + 0.05),
            "strict_prompt_stderr": metric(0.01),
        }
    )
    usage = SimpleNamespace(input_tokens=inp, output_tokens=out, reasoning_tokens=reasoning)
    return SimpleNamespace(
        status=status,
        stats=SimpleNamespace(model_usage={"m": usage}),
        results=SimpleNamespace(scores=[score], completed_samples=samples),
    )


def test_summarize_computes_throughput_from_wall_time():
    row = speedrun.summarize("nebius/x", _header(), wall_seconds=600.0)
    assert row["samples"] == 300
    assert row["strict_prompt_accuracy"] == 0.8
    assert row["loose_instruction_accuracy"] == 0.9
    assert row["output_tokens_per_second"] == 100.0
    assert row["reasoning_tokens"] == 50000
    assert "strict_prompt_stderr" not in row


def test_summarize_without_wall_time_reports_no_speed():
    row = speedrun.summarize("nebius/x", _header(), wall_seconds=None)
    assert row["wall_seconds"] is None and row["output_tokens_per_second"] is None


def test_a_failed_eval_is_an_error():
    with pytest.raises(RuntimeError):
        speedrun.summarize("nebius/x", _header(status="error"), wall_seconds=1.0)


def test_bench_command_passes_the_limit_only_when_set(tmp_path):
    assert "--limit" not in speedrun.bench_command("nebius/x", tmp_path, None)
    assert speedrun.bench_command("nebius/x", tmp_path, 5)[-2:] == ["--limit", "5"]
    assert speedrun.bench_command("nebius/x", tmp_path, 5)[:5] == ["bench", "eval", "ifbench", "--model", "nebius/x"]


def test_main_runs_each_model_and_writes_the_summary(tmp_path, capsys):
    calls = []

    def runner(model, log_dir, limit):
        calls.append((model, log_dir.name, limit))
        return 300.0 if model.startswith("nebius") else 900.0

    code = speedrun.main(
        ["nebius/org/Model-A", "openrouter/org/model-a", "--limit", "5", "--out", str(tmp_path)],
        runner=runner,
        reader=lambda log_dir: _header(),
    )

    assert code == 0
    assert calls == [("nebius/org/Model-A", "nebius-org-model-a", 5), ("openrouter/org/model-a", "openrouter-org-model-a", 5)]
    rows = json.loads((tmp_path / "summary.json").read_text())
    assert [r["output_tokens_per_second"] for r in rows] == [200.0, 66.7]
    out = capsys.readouterr().out
    assert "IFBench speed run:" in out
    assert "| nebius/org/Model-A | 300 | 0.8 | 0.85 | 60000 | 300.0 | 200.0 |" in out
    assert (tmp_path / "summary.md").read_text().count("\n") == 4


def test_summarize_only_makes_no_runs(tmp_path):
    def runner(*_):
        raise AssertionError("no eval should run")

    assert speedrun.main(["nebius/x", "--summarize-only", "--out", str(tmp_path)], runner=runner, reader=lambda d: _header()) == 0
