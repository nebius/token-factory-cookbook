"""Unit tests for the battle.training + Nebius Token Factory integration."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

import battle_training_agent as bta


def test_parse_mcp_response_sse_and_json() -> None:
    sse = 'event: message\ndata: {"jsonrpc":"2.0","id":1,"result":{"tools":[{"name":"get_starter"}]}}\n'
    parsed = bta.parse_mcp_response(sse)
    assert parsed["result"]["tools"][0]["name"] == "get_starter"

    plain = json.dumps({"jsonrpc": "2.0", "id": 1, "result": {"ok": True}})
    assert bta.parse_mcp_response(plain)["result"]["ok"] is True


def test_extract_js_source_strips_markdown_fence() -> None:
    raw = "Here is the updated controller:\n```javascript\nexport function hello(h) { return {}; }\nexport function tick(o, s) { return []; }\n```\nEnjoy!"
    extracted = bta.extract_js_source(raw)
    assert extracted.startswith("export function hello")
    assert "```" not in extracted


def test_validate_controller_source_accepts_valid_module() -> None:
    valid = "\n".join(
        [
            "// sample controller",
            "export default {",
            "  hello(h) {",
            "    return { rules: h.rules };",
            "  },",
            "  tick(obs) {",
            "    const units = [];",
            "    for (const unit of obs.units || []) {",
            "      units.push({ id: unit.id, throttle: 0 });",
            "    }",
            "    return { units };",
            "  },",
            "};",
        ]
    )
    assert bta.validate_controller_source(valid) == []


def test_validate_controller_source_catches_missing_exports_and_unsafe_apis() -> None:
    bad = "const secret = process.env.NEBIUS_API_KEY;\nconsole.log(secret);\n"
    issues = bta.validate_controller_source(bad)
    assert any("hello" in i for i in issues)
    assert any("tick" in i for i in issues)
    assert any("deterministic" in i for i in issues)


def test_dry_run_cli_without_credentials(tmp_path: Path) -> None:
    out_file = tmp_path / "starter.mjs"
    sample_starter = "\n".join(
        [f"// line {i}" for i in range(8)]
        + [
            "export function hello(h) { return {}; }",
            "export function tick(obs, state) { return []; }",
        ]
    )
    fake_ctx = {
        "tool_names": ["get_starter", "controller_api"],
        "starter_code": sample_starter,
        "api_doc_excerpt": "Armor controller API",
    }
    with patch.object(bta, "fetch_mcp_context", return_value=fake_ctx):
        rc = bta.main(["--dry-run", "--seeds", "0", "--out", str(out_file)])
    assert rc == 0
    assert out_file.exists()
    assert "export function tick" in out_file.read_text(encoding="utf-8")
