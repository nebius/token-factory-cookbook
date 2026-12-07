import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import run_hermes  # noqa: E402


def test_config_points_hermes_at_token_factory_and_tavily(tmp_path):
    run_hermes.write_config(tmp_path / "home", "https://example.test/v1/", "org/model")
    text = (tmp_path / "home" / "config.yaml").read_text()
    assert "provider: custom" in text and "base_url: https://example.test/v1/" in text
    assert "default: org/model" in text and "backend: tavily" in text


def test_commands_are_one_shot_with_safe_toolsets(tmp_path):
    first = run_hermes.hermes_command(1, tmp_path / "u.json")
    assert first[:2] == ["hermes", "-z"] and run_hermes.THREAD in first[2]
    assert first[first.index("-t") + 1] == "web,file,skills,todo"
    assert "--skills" not in first
    third = run_hermes.hermes_command(3, tmp_path / "u.json")
    assert third[2] == "/z31_search fuel pump" and third[-2:] == ["--skills", "z31_search"]
    for banned in ("terminal", "code_execution", "computer_use", "--yolo"):
        assert banned not in " ".join(third)


def test_env_keeps_hermes_out_of_the_users_home(monkeypatch, tmp_path):
    monkeypatch.setenv("NEBIUS_API_KEY", "test-key")
    env = run_hermes.hermes_env(tmp_path, "https://example.test/v1/")
    assert env["HERMES_HOME"] == str(tmp_path) and env["OPENAI_API_KEY"] == "test-key"


def test_cost_adds_cached_input_at_its_own_price():
    totals = {"input_tokens": 1_000_000, "cache_read_tokens": 2_000_000, "output_tokens": 100_000}
    assert run_hermes.cost_usd(totals) == pytest.approx(3.00 + 0.60 + 1.50)


def test_main_runs_the_steps_in_order_and_prints_totals(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("NEBIUS_API_KEY", "k")
    monkeypatch.setenv("TAVILY_API_KEY", "t")
    seen = []

    def runner(step, work, home, base_url):
        seen.append(step)
        return f"answer {step}", {"input_tokens": 100, "cache_read_tokens": 1000, "output_tokens": 10, "api_calls": 2}, 5.0

    code = run_hermes.main(["--work", str(tmp_path / "w"), "--home", str(tmp_path / "h")], runner=runner)
    out = capsys.readouterr().out
    assert code == 0 and seen == [1, 2, 3]
    assert "Hermes response: answer 3" in out
    assert "usage: calls=6 input=300 cached=3000 output=30" in out
    assert (tmp_path / "h" / "config.yaml").exists()


def test_main_stops_without_keys(monkeypatch, capsys):
    monkeypatch.delenv("NEBIUS_API_KEY", raising=False)
    monkeypatch.setenv("TAVILY_API_KEY", "t")
    assert run_hermes.main([], runner=lambda *a: pytest.fail("should not run")) == 2
    assert "NEBIUS_API_KEY is not set" in capsys.readouterr().out


def test_committed_skill_is_well_formed():
    text = (ROOT / "z31_search" / "SKILL.md").read_text()
    assert text.startswith("---\nname: z31_search\n")
    uris = re.findall(r"`(https?://[^`]+)`", text)
    assert len(uris) >= 10
    assert all(u.startswith("https://") for u in uris)
    assert "/private/" not in text and "/Users/" not in text
