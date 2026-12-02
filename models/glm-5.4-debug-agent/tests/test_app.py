import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import app  # noqa: E402

FIXED_PRICING = '''from decimal import ROUND_HALF_UP, Decimal


def round_money(amount):
    return amount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def apply_coupon(subtotal, coupon):
    if coupon is None:
        return subtotal
    if coupon["type"] == "percent":
        return subtotal - subtotal * Decimal(str(coupon["value"])) / 100
    return max(subtotal - Decimal(str(coupon["value"])), Decimal("0"))
'''

FIXED_CART = '''from decimal import Decimal

from pricing import apply_coupon, round_money


class Cart:
    def __init__(self, items=None, tax_rate="0.08"):
        self.items = list(items) if items else []
        self.tax_rate = Decimal(tax_rate)

    def add(self, name, price, quantity=1):
        self.items.append((name, Decimal(price), quantity))

    def subtotal(self):
        return sum((price * quantity for _, price, quantity in self.items), Decimal("0"))

    def total(self, coupon=None):
        discounted = apply_coupon(self.subtotal(), coupon)
        return round_money(discounted * (1 + self.tax_rate))
'''

REPORT = {
    "bugs": [{"file": "cart.py", "root_cause": "shared default list", "fix": "use None"}],
    "tests_passing": True,
    "follow_up_risks": [],
}


def _message(content="", tool_calls=None, reasoning=None):
    message = SimpleNamespace(content=content, tool_calls=tool_calls, model_extra={})
    if reasoning is not None:
        message.model_extra["reasoning_content"] = reasoning
    return message


def _response(message, prompt=100, cached=0, completion=20, reasoning=5):
    usage = SimpleNamespace(
        prompt_tokens=prompt,
        completion_tokens=completion,
        prompt_tokens_details=SimpleNamespace(cached_tokens=cached),
        completion_tokens_details=SimpleNamespace(reasoning_tokens=reasoning),
    )
    return SimpleNamespace(choices=[SimpleNamespace(message=message)], usage=usage)


def _call(call_id, name, **arguments):
    return SimpleNamespace(id=call_id, function=SimpleNamespace(name=name, arguments=json.dumps(arguments)))


class FakeClient:
    def __init__(self, responses):
        self.responses = list(responses)
        self.requests = []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def _create(self, **kwargs):
        self.requests.append({**kwargs, "messages": list(kwargs["messages"])})
        return self.responses.pop(0)


def _fixing_client():
    return FakeClient(
        [
            _response(_message(tool_calls=[_call("c1", "run_tests")], reasoning="see what fails")),
            _response(
                _message(
                    tool_calls=[
                        _call("c2", "write_file", path="pricing.py", content=FIXED_PRICING),
                        _call("c3", "write_file", path="cart.py", content=FIXED_CART),
                    ]
                ),
                cached=80,
            ),
            _response(_message(tool_calls=[_call("c4", "run_tests")])),
            _response(_message(content="All six tests pass.")),
            _response(_message(content=json.dumps(REPORT))),
        ]
    )


@pytest.fixture
def workspace(tmp_path):
    return app.Workspace(app.SAMPLE_DIR, tmp_path / "project")


def test_sample_project_starts_broken(workspace):
    assert workspace.run_tests()["exit_code"] == 1


def test_run_fixes_the_project_and_returns_the_typed_report(workspace):
    client = _fixing_client()

    summary, report, totals = app.run(client, "test-model", workspace, reasoning_effort="high")

    assert summary == "All six tests pass."
    assert report == REPORT
    assert workspace.run_tests()["exit_code"] == 0
    assert totals == {
        "requests": 5,
        "prompt_tokens": 500,
        "cached_tokens": 80,
        "completion_tokens": 100,
        "reasoning_tokens": 25,
    }
    assert "+++ b/cart.py" in workspace.diff() and "+++ b/pricing.py" in workspace.diff()

    second = client.requests[1]
    assert second["extra_body"] == {"reasoning_effort": "high"}
    assert second["messages"][2]["reasoning_content"] == "see what fails"
    assert second["messages"][3]["role"] == "tool" and second["messages"][3]["tool_call_id"] == "c1"
    assert json.loads(second["messages"][3]["content"])["exit_code"] == 1

    last = client.requests[-1]
    assert last["response_format"]["type"] == "json_schema"
    assert last["response_format"]["json_schema"]["strict"] is True
    assert "tools" not in last
    assert last["messages"][-1] == {"role": "user", "content": app.REPORT_REQUEST}


def test_test_files_are_read_only(workspace):
    result, line = app.call_tool(workspace, "write_file", json.dumps({"path": "test_cart.py", "content": ""}))
    assert "read-only" in result and "error" in line
    assert "def test_" in workspace.read_file("test_cart.py")


def test_tools_cannot_leave_the_project(workspace):
    result, _ = app.call_tool(workspace, "read_file", json.dumps({"path": "../../etc/passwd"}))
    assert "outside the project" in result
    result, _ = app.call_tool(workspace, "write_file", json.dumps({"path": "../escape.py", "content": "x"}))
    assert "outside the project" in result
    assert not (workspace.root.parent / "escape.py").exists()


def test_unknown_tool_and_bad_arguments_are_reported_to_the_model(workspace):
    assert "unknown tool" in app.call_tool(workspace, "bash", "{}")[0]
    assert "error" in app.call_tool(workspace, "read_file", "not json")[0]


def test_run_stops_after_max_rounds(workspace):
    client = FakeClient([_response(_message(tool_calls=[_call("c", "list_files")])) for _ in range(3)])
    with pytest.raises(RuntimeError):
        app.run(client, "m", workspace, max_rounds=3)


def test_cost_uses_the_cached_input_price():
    totals = {"prompt_tokens": 1_000_000, "cached_tokens": 500_000, "completion_tokens": 100_000}
    assert app.cost_usd(totals) == pytest.approx(0.5 * 1.40 + 0.5 * 0.26 + 0.1 * 4.40)


def test_main_prints_diff_marker_usage_and_leaves_the_sample_untouched(monkeypatch, capsys):
    monkeypatch.delenv("PROJECT_DIR", raising=False)
    monkeypatch.delenv("GLM_REASONING_EFFORT", raising=False)
    before = (app.SAMPLE_DIR / "cart.py").read_text()

    assert app.main(client=_fixing_client()) == 0

    out = capsys.readouterr().out
    assert "tool run_tests -> exit 1" in out
    assert "+++ b/cart.py" in out
    assert "tests: passed (6 passed" in out
    assert "GLM response: All six tests pass." in out
    assert "usage: requests=5 prompt=500 cached=80 completion=100 reasoning=25" in out
    assert "cost: $" in out
    assert (app.SAMPLE_DIR / "cart.py").read_text() == before
