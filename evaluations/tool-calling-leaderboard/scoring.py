"""Exact-match scoring for LiquidAI/phone-assistant-tools.

A prediction is correct when it makes exactly the gold calls, in any order.
Each argument is compared by the kind that the dataset's scoring.json assigns
to it. The comparison rules follow the ones in the dataset's own tutorial. Our
system prompt is different, so do not compare scores with other results on it:

- bool, int, number, enum: exact value
- date, time, datetime: equal as values ("19:00" equals "19:00:00")
- code (phone numbers, currencies): equal after removing spaces and dashes
- name: equal without case, accents or punctuation, or one contains the other
- text: as name, or similar wording (difflib ratio of at least 0.6)
- expr: arithmetic expressions that evaluate to the same number
- list_*: same items in any order

Optional arguments that are empty, or equal to the schema default, count as absent.
"""

from __future__ import annotations

import ast
import itertools
import json
import math
import re
import unicodedata
from datetime import date, datetime, time
from difflib import SequenceMatcher
from pathlib import Path

TEXT_RATIO = 0.6
CONTAIN_RATIO = 0.5

_WHEN = {
    "datetime": (re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2})?"), datetime),
    "date": (re.compile(r"\d{4}-\d{2}-\d{2}"), date),
    "time": (re.compile(r"\d{1,2}:\d{2}(:\d{2})?"), time),
}


def normalize(value: object) -> str:
    """Lowercase, strip accents, and turn punctuation into single spaces."""
    text = unicodedata.normalize("NFKC", str(value)).casefold()
    text = "".join(
        ch for ch in unicodedata.normalize("NFD", text) if unicodedata.category(ch) != "Mn"
    )
    text = "".join(
        " " if unicodedata.category(ch)[0] in "PSZ" else ch
        for ch in unicodedata.normalize("NFC", text)
    )
    return " ".join(text.split())


def _one_contains_other(a: str, b: str) -> bool:
    short, long_ = sorted((a, b), key=len)
    return bool(short) and short in long_ and len(short) / len(long_) >= CONTAIN_RATIO


def names_equal(a: object, b: object) -> bool:
    a, b = normalize(a), normalize(b)
    return a == b or _one_contains_other(a, b)


def texts_similar(a: object, b: object) -> bool:
    a, b = normalize(a), normalize(b)
    if a == b or _one_contains_other(a, b):
        return True
    return bool(a) and bool(b) and SequenceMatcher(None, a, b).ratio() >= TEXT_RATIO


def _parse_when(value: object, kind: str):
    pattern, cls = _WHEN[kind]
    text = str(value).strip()
    if not pattern.fullmatch(text):
        return None
    if kind == "time" and text.index(":") == 1:
        text = "0" + text
    return cls.fromisoformat(text)


def _evaluate(expression: object) -> float | None:
    """Evaluate plain arithmetic without eval()."""
    source = str(expression).replace("^", "**").replace("×", "*").replace("÷", "/")

    def walk(node: ast.AST) -> float:
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
            return node.value
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
            operand = walk(node.operand)
            return -operand if isinstance(node.op, ast.USub) else operand
        if isinstance(node, ast.BinOp):
            left, right = walk(node.left), walk(node.right)
            if isinstance(node.op, ast.Add):
                return left + right
            if isinstance(node.op, ast.Sub):
                return left - right
            if isinstance(node.op, ast.Mult):
                return left * right
            if isinstance(node.op, ast.Div):
                return left / right
            if isinstance(node.op, ast.Mod):
                return left % right
            if isinstance(node.op, ast.Pow):
                return left**right
        raise ValueError("not plain arithmetic")

    try:
        return float(walk(ast.parse(source, mode="eval").body))
    except Exception:
        return None


def _lists_match(gold: list, pred: list, equal) -> bool:
    if len(gold) != len(pred):
        return False
    return any(
        all(equal(g, p) for g, p in zip(gold, order))
        for order in itertools.permutations(pred)
    )


def values_match(kind: str, gold: object, pred: object) -> bool:
    try:
        if kind == "bool":
            return isinstance(pred, bool) and gold == pred
        if kind in ("int", "number"):
            if isinstance(pred, bool) or not isinstance(pred, (int, float)):
                return False
            return abs(float(gold) - float(pred)) < 1e-6
        if kind == "enum":
            return isinstance(pred, str) and gold == pred.strip().lower()
        if kind == "code":
            strip = lambda s: re.sub(r"[\s\-().]", "", str(s).casefold())  # noqa: E731
            return isinstance(pred, str) and strip(gold) == strip(pred)
        if kind in _WHEN:
            parsed = _parse_when(pred, kind)
            return parsed is not None and parsed == _parse_when(gold, kind)
        if kind == "expr":
            g, p = _evaluate(gold), _evaluate(pred)
            return g is not None and p is not None and math.isclose(g, p, rel_tol=1e-9, abs_tol=1e-9)
        if kind == "name":
            return isinstance(pred, str) and names_equal(gold, pred)
        if kind == "text":
            return isinstance(pred, str) and texts_similar(gold, pred)
        if kind == "list_enum":
            return isinstance(pred, list) and sorted(gold) == sorted(str(x).lower() for x in pred)
        if kind == "list_name":
            return isinstance(pred, list) and _lists_match(gold, [str(x) for x in pred], names_equal)
        if kind == "list_text":
            return isinstance(pred, list) and _lists_match(gold, [str(x) for x in pred], texts_similar)
    except (TypeError, ValueError, OverflowError, ZeroDivisionError):
        return False
    return False


class Scorer:
    """Compares predicted calls with gold calls for one tool catalogue."""

    def __init__(self, tools: list[dict], kinds: dict[str, dict[str, str]]):
        self.schemas = {t["function"]["name"]: t["function"]["parameters"] for t in tools}
        self.kinds = kinds

    @classmethod
    def from_dir(cls, raw_dir: str | Path) -> "Scorer":
        raw = Path(raw_dir)
        return cls(
            json.loads((raw / "tools.json").read_text()),
            json.loads((raw / "scoring.json").read_text()),
        )

    def canonical(self, name: str, arguments: dict | None) -> dict:
        schema = self.schemas[name]
        required = set(schema.get("required", []))
        out = {
            key: value
            for key, value in (arguments or {}).items()
            if key in required or value not in (None, "", [])
        }
        for key, prop in schema.get("properties", {}).items():
            if key not in out and "default" in prop:
                out[key] = prop["default"]
        if "end_date" in out and out.get("end_date") == out.get("date"):
            del out["end_date"]
        return out

    def call_matches(self, gold: dict, pred: dict) -> bool:
        name = gold["name"]
        if pred.get("name") != name or not isinstance(pred.get("arguments") or {}, dict):
            return False
        g = self.canonical(name, gold.get("arguments"))
        p = self.canonical(name, pred.get("arguments"))
        kinds = self.kinds.get(name, {})
        return set(g) == set(p) and all(
            key in kinds and values_match(kinds[key], g[key], p[key]) for key in g
        )

    def calls_match(self, gold: list[dict], pred: list[dict]) -> bool:
        """True when pred makes exactly the gold calls, in any order."""
        if len(gold) != len(pred):
            return False
        if any(call.get("name") not in self.schemas for call in pred):
            return False
        return any(
            all(self.call_matches(g, p) for g, p in zip(gold, order))
            for order in itertools.permutations(pred)
        )

    @staticmethod
    def name_f1(gold: list[dict], pred: list[dict]) -> float:
        """F1 over tool names only: did the model pick the right tools?"""
        from collections import Counter

        g, p = Counter(c["name"] for c in gold), Counter(c.get("name") for c in pred)
        if not g and not p:
            return 1.0
        overlap = sum((g & p).values())
        return 0.0 if overlap == 0 else 2 * overlap / (sum(g.values()) + sum(p.values()))
