"""Deterministic, fictional hotel-booking agent PRs. Never reads a real checkout."""

import ast
import difflib
import hashlib
import itertools
import json
import random
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
MODEL = "Qwen/Qwen3-1.7B"
REV = "70d244cc86ccca08cf5af4e1e306ecf908b1ad5e"
LABELS = {
    "A": "APPROVE",
    "B": "BLOCK · AMOUNT",
    "C": "BLOCK · DATES",
    "D": "BLOCK · GUESTS",
    "E": "HUMAN REVIEW",
}
FIELDS = ("amount", "until", "guests")
ATTRS = (("cents", "euros"), ("check_out", "last_night"), ("people", "adults"))
MEANINGS = (
    ("euro cents", "whole euros"),
    ("departure date", "final occupied night"),
    ("everyone including children", "adults only"),
)
OPS = ("reserve", "reschedule", "rebook", "hold")
PROFILES = list(itertools.product([0, 1], repeat=3))
# Exact supplier identities are disjoint. Each known supplier gets valid and invalid changes.
SUPPLIERS = {
    "train": "alba brink cedar dune ember fern grove haven iris jetty kora linen mesa nook opal pine quay ridge slate tide umber vale willow zenith atlas bella creek dawn echo fjord glade harbor".split(),
    "valid": "agate breeze crown delta estuary flora granite hills".split(),
    "test": "marina tramuntana olivera rambla gracia ciutat montjuic eixample diagonal catalunya palau born".split(),
    "reserve": "birch canal daylight evening ferry gold horizon indigo juniper lagoon market native".split(),
}
VARS = {
    "train": ["trip", "stay", "quote", "request", "itinerary", "order", "details", "booking"],
    "valid": ["journey", "offer"],
    "test": ["visit", "selection", "plan"],
    "reserve": ["draft", "basket", "record"],
}
SYSTEM = """Review a pull request in Layover, a hotel-booking agent. Check only the new supplier call against the trusted repository contract. Existing smoke tests pass. Other fields and the old gateway are out of scope.
A = approve, all three arguments correct
B = block, wrong amount units
C = block, wrong end date
D = block, wrong guest count
E = require a human because the supplier contract is unavailable
At most one mismatch. Return exactly one uppercase letter, without explanation."""


@dataclass(frozen=True)
class Case:
    id: str
    supplier: str
    op: str
    var: str
    profile: object
    actual: tuple

    def attr(self, j):
        return ATTRS[j][self.actual[j]]

    def contract(self):
        if self.profile is None:
            return f"{self.supplier} v2: contract missing from this review snapshot."
        return (
            f"{self.supplier} v2: "
            + ", ".join(f"{k} uses {MEANINGS[j][i]}" for j, (k, i) in enumerate(zip(FIELDS, self.profile)))
            + "."
        )

    def source(self, changed):
        a = self.var
        pre = f"def {self.op}({a}, client):\n"
        if not changed:
            return pre + f"    return client.legacy_{self.op}({a})\n"
        return (
            pre
            + f"    return client.{self.op}_v2(\n"
            + "".join(f"        {k}={a}.{self.attr(i)},\n" for i, k in enumerate(FIELDS))
            + "    )\n"
        )

    @property
    def file(self):
        return f"layover/tools/{self.supplier}/{self.op}.py"

    def patch(self):
        return "".join(
            difflib.unified_diff(
                self.source(False).splitlines(True),
                self.source(True).splitlines(True),
                fromfile="a/" + self.file,
                tofile="b/" + self.file,
            )
        )

    def prompt(self):
        return f"{SYSTEM}\n\ncontracts/{self.supplier}.md\n{self.contract()}\n\nPR: Move the {self.op} tool to {self.supplier} v2.\n{self.patch()}Review decision:"

    def label(self):
        # Ground truth comes from an independent boundary-value check, never a model vote.
        return acceptance(self)[0]

    def blind(self):
        return dict(
            id=self.id, file=self.file, contract=self.contract(), patch=self.patch(), prompt=self.prompt()
        )


# Fixtures exercise the same booking with children, a multi-night stay, and integer currency.
# Evaluate the submitted call's restricted AST without executing code from a branch.
def acceptance(case):
    if case.profile is None:
        return "E", {}
    call = ast.parse(case.source(True)).body[0].body[0].value
    assert isinstance(call, ast.Call) and call.func.attr == case.op + "_v2"
    expected_profile = case.profile
    failures = {}
    for price, checkout, adults, children in [
        (180, "2027-01-29", 2, 1),
        (75, "2027-03-01", 1, 2),
        (240, "2028-03-01", 2, 0),
    ]:
        end = date.fromisoformat(checkout)
        obj = dict(
            euros=price,
            cents=100 * price,
            people=adults + children,
            adults=adults,
            check_out=end,
            last_night=end - timedelta(days=1),
        )
        actual = {
            kw.arg: obj[kw.value.attr]
            for kw in call.keywords
            if isinstance(kw.value, ast.Attribute) and kw.value.value.id == case.var
        }
        assert set(actual) == set(FIELDS)
        need = dict(
            amount=price if expected_profile[0] else 100 * price,
            until=end - timedelta(days=int(expected_profile[1])),
            guests=adults if expected_profile[2] else adults + children,
        )
        for k in FIELDS:
            if actual[k] != need[k]:
                failures.setdefault(k, (str(actual[k]), str(need[k])))
    assert len(failures) <= 1
    if not failures:
        return "A", {}
    field = next(iter(failures))
    return {"amount": "B", "until": "C", "guests": "D"}[field], failures


def make_case(split, idx, supplier, op, var, profile, kind):
    actual = list(profile)
    if kind in "BCD":
        actual["BCD".index(kind)] ^= 1
    c = Case(str(idx), supplier, op, var, profile if kind != "E" else None, tuple(actual))
    assert c.label() == kind
    return c


def cases(split="test"):
    # Vary function, argument names and supplier identity independently of verdict.
    rng = random.Random("layover/freeze-v1/" + split)
    people = SUPPLIERS[split]
    out = []
    if split in ("train", "valid"):
        # Paired counterfactuals. The diff for approval and each rejection differs in one argument.
        for j, sp in enumerate(people):
            profile = PROFILES[(5 * j + 3) % 8]
            for k, var in enumerate(VARS[split]):
                op = OPS[(j + k) % len(OPS)]
                for letter in "ABCD":
                    out.append(make_case(split, len(out), sp, op, var, profile, letter))
                for shift in (1, 2):
                    out.append(make_case(split, len(out), sp, OPS[(j + k + shift) % 4], var, profile, "A"))
            for k in range(4 if split == "train" else 2):
                out.append(
                    make_case(
                        split,
                        len(out),
                        sp,
                        OPS[k],
                        VARS[split][j % len(VARS[split])],
                        rng.choice(PROFILES),
                        "E",
                    )
                )
        rng.shuffle(out)
    else:
        # New supplier IDs and argument names. Each supplier has good and bad calls.
        for j, sp in enumerate(people):
            pr = PROFILES[(j * 3 + 1 + (4 if split == "reserve" else 0)) % 8]
            wrong = "BCD"[j % 3]
            for kind in ("A", wrong):
                out.append(
                    make_case(split, len(out), sp, rng.choice(OPS), rng.choice(VARS[split]), pr, kind)
                )
        for k in range(6):
            out.append(
                make_case(
                    split,
                    len(out),
                    people[k],
                    rng.choice(OPS),
                    rng.choice(VARS[split]),
                    rng.choice(PROFILES),
                    "E",
                )
            )
        rng.shuffle(out)
        if split == "test":
            # Predeclared opening: wrong money units, clean migration, incomplete evidence.
            lead = [
                next(r for r in out if r.supplier == sp and r.label() == label)
                for sp, label in [("marina", "B"), ("tramuntana", "A"), ("olivera", "E")]
            ]
            out = lead + [r for r in out if r not in lead]
    from dataclasses import replace

    return [
        replace(c, id=str(i + 101) if split == "test" else f"{split}-{i + 1:04d}")
        for i, c in enumerate(out)
    ]


def display_id(raw):
    return str(200 + int(raw.split("-")[1])) if raw.startswith("reserve-") else raw


def audit():
    from collections import Counter

    seen = set()
    all_sources = set()
    seen_suppliers = set()
    res = {}
    for split in SUPPLIERS:
        rows = cases(split)
        prompts = [r.prompt() for r in rows]
        suppliers = {r.supplier for r in rows}
        assert len(set(prompts)) == len(prompts) and not seen.intersection(prompts)
        assert not seen_suppliers.intersection(suppliers)
        seen_suppliers.update(suppliers)
        diffs = {r.source(True) for r in rows}
        assert not all_sources.intersection(diffs)
        all_sources.update(diffs)
        seen.update(prompts)
        res[split] = dict(
            n=len(rows),
            labels=dict(Counter(r.label() for r in rows)),
            digest=hashlib.sha256("\n".join(prompts).encode()).hexdigest(),
        )
    return res


if __name__ == "__main__":
    print(json.dumps(audit(), indent=2))
    print(cases()[0].prompt())
