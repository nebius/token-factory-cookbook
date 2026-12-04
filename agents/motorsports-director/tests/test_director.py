import asyncio
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import director  # noqa: E402


class FakeAgent:
    def __init__(self, answer="Opened VER and NOR."):
        self.answer = answer
        self.requests = []

    async def ainvoke(self, payload, config=None):
        self.requests.append(payload)
        self.config = config
        return {"messages": [type("Message", (), {"content": "thinking"})(), type("Message", (), {"content": self.answer})()]}


def test_system_prompt_carries_the_screen_bounds_and_the_seven_steps():
    prompt = director.system_prompt((0, 0), (3840, 2160))
    assert "(0, 0) and (3840, 2160)" in prompt
    assert all(f"{n})" in prompt for n in range(1, 8))
    assert "sync_players_to_live_timing" in prompt


def test_parse_point_accepts_commas_and_x():
    assert director.parse_point("1920,1080") == (1920, 1080)
    assert director.parse_point("3840x2160") == (3840, 2160)
    with pytest.raises(ValueError):
        director.parse_point("wide")


def test_direct_sends_the_user_prompt_and_returns_the_last_message():
    agent = FakeAgent()
    answer = asyncio.run(director.direct(agent))
    assert answer == "Opened VER and NOR."
    assert agent.requests == [{"messages": [{"role": "user", "content": director.USER_PROMPT}]}]
    assert agent.config == {"recursion_limit": 200}
    assert asyncio.run(director.direct(agent, max_steps=5)) == "Opened VER and NOR."
    assert agent.config == {"recursion_limit": 5}


def test_run_prints_the_marker_without_touching_the_network(monkeypatch, capsys):
    monkeypatch.delenv("NEBIUS_API_KEY", raising=False)
    assert asyncio.run(director.run(agent=FakeAgent("No drivers on a flying lap."), is_up=lambda: True)) == 0
    assert "Director response: No drivers on a flying lap." in capsys.readouterr().out


def test_run_stops_before_the_agent_when_multiviewer_is_down(capsys):
    agent = FakeAgent()
    assert asyncio.run(director.run(agent=agent, is_up=lambda: False)) == 2
    assert agent.requests == []
    assert "MultiViewer is not running" in capsys.readouterr().out


def test_check_reports_tools_model_and_multiviewer(capsys):
    class FakeModel:
        async def ainvoke(self, prompt):
            return type("Reply", (), {"content": "ready"})()

    assert asyncio.run(director.check(model=FakeModel(), tools=[1, 2, 3], is_up=lambda: False)) == 2
    out = capsys.readouterr().out
    assert "tools from mvf1: 3" in out and "Token Factory model: ready" in out and "MultiViewer: not running" in out
    assert asyncio.run(director.check(model=FakeModel(), tools=[], is_up=lambda: True)) == 0


def test_multiviewer_is_up_is_false_for_a_closed_port():
    assert director.multiviewer_is_up(("127.0.0.1", 9), timeout=0.2) is False


def test_mcp_server_is_the_mvf1_cli():
    assert director.MCP_SERVERS == {"mvf1": {"transport": "stdio", "command": "mvf1-cli", "args": ["mcp"]}}


def test_notebook_matches_the_script():
    notebook = json.loads((ROOT / "f1_director.ipynb").read_text())
    code = "\n".join("".join(cell["source"]) for cell in notebook["cells"] if cell["cell_type"] == "code")
    assert director.DEFAULT_MODEL in code
    assert "tool_token_limit_before_evict=350000" in code
    assert '"command": "mvf1-cli"' in code
    assert all(not cell.get("outputs") for cell in notebook["cells"] if cell["cell_type"] == "code")
    for cell in notebook["cells"]:
        if cell["cell_type"] == "code" and "".join(cell["source"]).strip():
            compile("async def _cell():\n" + "".join("    " + line for line in "".join(cell["source"]).splitlines(True)), "cell", "exec")
