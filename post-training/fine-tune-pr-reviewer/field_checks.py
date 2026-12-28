"""Review an argument at a time. Extract evidence only, never infer the decision here.

One multi-field migration becomes three uniform comparisons. No label, verdict or
test fixture enters these inputs. Rules come only from the reviewed base contract.
"""

import re

FIELDS = ("amount", "until", "guests")


def checks(prompt):
    contract = prompt.split("\n\ncontracts/", 1)[1].split("\n\n", 1)[0].split("\n", 1)[1]
    supplier = contract.split(": ", 1)[0]
    clauses = contract.split(": ", 1)[1].rstrip(".").split(", ")
    proposed = re.findall(r"^\+        (\w+)=(\w+\.\w+),$", prompt, re.M)
    operation = re.findall(r"^\+    return client\.(\w+)\($", prompt, re.M)
    if len(operation) != 1 or len(proposed) != 3 or set(k for k, _ in proposed) != set(FIELDS):
        raise ValueError("Unsupported change")
    facts = []
    for index, key in enumerate(FIELDS):
        found = [c for c in clauses if c.startswith(key + " uses ")]
        detail = found[0] if len(found) == 1 else "mapping unavailable for " + key
        change = dict(proposed)[key]
        facts.append(
            "Layover PR review: does this changed argument follow the supplier contract? Return A if yes, B if wrong, E if the contract is missing.\n"
            f"{supplier} contract: {detail}.\nDiff: + {operation[0]}({key}={change})\nDecision:"
        )
    return facts


def aggregate(letters):
    if (
        len(letters) != 3
        or any(v not in ["A", "B", "E"] for v in letters)
        or "E" in letters
        or letters.count("B") > 1
    ):
        return "E"
    if "B" in letters:
        return "BCD"[letters.index("B")]
    return "A"


def training_pairs(case):
    from cases import acceptance

    verdict, failed = acceptance(case)
    for field, prompt in zip(FIELDS, checks(case.prompt())):
        yield prompt, ("E" if verdict == "E" else "B" if field in failed else "A")


def field_dataset(split):
    """Matched pairs for every contract/field/operation. No review or reserve prompts used."""
    import random

    from cases import OPS, PROFILES, SUPPLIERS, VARS, make_case

    if split not in ("train", "valid"):
        raise ValueError("Only train and validation allowed")
    result = []
    for j, sp in enumerate(SUPPLIERS[split]):
        prof = PROFILES[(5 * j + 3) % 8]
        for k, var in enumerate(VARS[split][:4]):
            for op in OPS:
                good = make_case(split, 0, sp, op, var, prof, "A")
                pos = list(training_pairs(good))
                for i, negative in enumerate("BCD"):
                    bad = make_case(split, 0, sp, op, var, prof, negative)
                    neg = list(training_pairs(bad))[i]
                    assert pos[i][1] == "A" and neg[1] == "B"
                    result.extend([pos[i], neg])
                if k == 0:
                    absent = make_case(split, 0, sp, op, var, prof, "E")
                    result.extend(training_pairs(absent))
    assert len(result) == len(dict(result))
    random.Random("field-specialist-" + split).shuffle(result)
    return result
