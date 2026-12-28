"""Build deterministic training rows and a four-reader test from public letter data.

Derived from David J. Slate, Letter Recognition (1991), UCI ML Repository.
https://doi.org/10.24432/C5ZP40 · https://creativecommons.org/licenses/by/4.0/
Changes include removing duplicate measurements, splitting rows, selecting
reference examples and encoding feature values as Qwen token IDs.
"""

import argparse
import hashlib
import io
import json
from pathlib import Path
import random
import string
import tempfile
import urllib.request
import zipfile

SOURCE_URL = "https://archive.ics.uci.edu/static/public/59/letter+recognition.zip"
SOURCE_DIGEST = "2b89f3602cf768d3c8355267d2f13f2417809e101fc2b5ceee10db19a60de6e2"
DIGESTS = {
    "train.jsonl": "acfb46eff797c4936b5b44369c025d4c2ed570af2f962e180f50e28455dbd4b8",
    "validation.jsonl": "0e8beaf3d06ecf2b36c7166b2d3460a463e7266f478d6fb10a4fe129a281fdcd",
    "scans.jsonl": "f407ae35852cfaef8cd00ec40e1fb28a08183b95a17e927ad539bd1bbf18b1a9",
    "prompt.txt": "1a6afaa51b8460b598216177d7de46df2df9f7eabb82a08aced8127ef1535fea",
}
# Zero-based source rows. Freeze the three training examples per letter so
# anyone can reproduce the prompt without installing a clustering library.
# For each letter, these were the points nearest to the three k-means centers
# in the original 16-D training data (random_state=237, n_init=10).
REFERENCES = (
    5783, 6809, 1824, 7616, 4736, 3064, 11543, 6270, 11147, 3388, 1083, 9608,
    5543, 12424, 111, 14970, 15728, 7317, 1413, 10936, 11265, 1791, 5763, 3839,
    3489, 12240, 2671, 10976, 15873, 11813, 1518, 13133, 2260, 10275, 1257, 13530,
    5122, 2406, 7396, 10968, 11406, 8368, 211, 13708, 15490, 13238, 244, 10750,
    15626, 4787, 2699, 6242, 11067, 9594, 15482, 12828, 6806, 12775, 9993, 8420,
    7341, 4269, 13005, 11958, 10757, 11369, 12489, 13358, 6424, 12920, 5496, 3724,
    4252, 14091, 6567, 8596, 13914, 12447,
)
INSTRUCTION = (
    "Classify each single capital A-Z from its 16 scaled image measurements (0-15). "
    "Fields: xbox,ybox,width,height,ink,xmean,ymean,xvar,yvar,xy,xxy,xyy,xedge,xedge_y,yedge,yedge_x. "
    "The first two are box position. Then width, height, pixel count, x/y means and variances, "
    "xy correlation, xxy and xyy moments, horizontal edge count and its correlation with y, "
    "vertical edge count and its correlation with x. Different fonts and distortion affect "
    "the measurements. Use the labeled reference scans as examples of likely shapes. "
    "Predict each row independently. No assumptions about label frequencies or ordering. "
    "Do not run tools or search. Return only one line per query, ID then space then one uppercase letter."
)


def encode(x):
    """Convert 16 integers into 240 threshold tokens and the Qwen ':' token."""
    if len(x) != 16 or any(type(v) is not int or not 0 <= v <= 15 for v in x):
        raise ValueError("Expected 16 integer measurements in the range 0–15.")
    # Each field gets one off/on pair of token IDs. A value of 3 activates
    # levels 1, 2 and 3, leaving the remaining twelve levels off.
    return [
        3000 + 2 * field + int(value >= level)
        for field, value in enumerate(x)
        for level in range(1, 16)
    ] + [25]


def training_row(letter, x):
    """Only the letter token contributes to the supervised loss."""
    if len(letter) != 1 or letter not in string.ascii_uppercase:
        raise ValueError("Expected one uppercase A–Z letter.")
    prompt = encode(x)
    target = 32 + ord(letter) - ord("A")
    return {
        "input_ids": prompt + [target],
        "labels": [-100] * len(prompt) + [target],
        "attention_mask": [1] * (len(prompt) + 1),
    }


def read_rows(source=None):
    if source is None:
        with urllib.request.urlopen(SOURCE_URL, timeout=30) as response:
            raw = response.read(2_000_000)
    else:
        raw = source.read_bytes()
    if raw.startswith(b"PK"):
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            with archive.open("letter-recognition.data") as stream:
                raw = stream.read(1_000_000)
    if hashlib.sha256(raw).hexdigest() != SOURCE_DIGEST:
        raise ValueError("Source checksum mismatch. Use the original UCI .data file or ZIP.")
    return [(line[0], tuple(map(int, line[2:].split(",")))) for line in raw.decode("ascii").splitlines()]


def split(rows):
    # Keep the first occurrence of each feature vector across both sides
    # of the original 16,000 / 4,000 boundary. Shuffle each side separately.
    seen = {}
    train, test = [], []
    for index, (letter, x) in enumerate(rows):
        if x in seen:
            if seen[x] != letter:
                raise ValueError("Conflicting labels for identical measurements.")
            continue
        seen[x] = letter
        (train if index < 16_000 else test).append(index)
    random.Random("bcn-bags-2027-v1/training").shuffle(train)
    random.Random("bcn-bags-2027-v1/test").shuffle(test)
    # Hold back 400 validation rows. Exclude 24 pilot rows and reserve
    # everything after the 160 comparison rows for a separate evaluation.
    return train[400:], train[:400], test[24:184]


def scan_rows(rows, indices):
    for position, index in enumerate(indices):
        letter, x = rows[index]
        sheet, offset = divmod(position, 40)
        yield {"id": f"{string.ascii_uppercase[sheet]}{offset + 1:03}", "x": x, "label": letter}


def write_jsonl(path, records):
    with path.open("w", encoding="ascii", newline="\n") as output:
        for record in records:
            output.write(json.dumps(record, separators=(",", ":")) + "\n")


def prepare(rows, directory):
    train, validation, test = split(rows)
    if (len(train), len(validation), len(test)) != (14_671, 400, 160):
        raise ValueError("Unexpected split sizes.")
    if not set(REFERENCES).issubset(train):
        raise ValueError("All reference examples must come from training.")
    prompt = [INSTRUCTION, "Reference scans (letter, then 16 features):"]
    for index in REFERENCES:
        letter, x = rows[index]
        prompt.append(letter + "," + ",".join(map(str, x)))
    prompt.append("Unlabeled queries (ID, then 16 features):")

    directory.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=directory) as temp:
        stage = Path(temp)
        for filename, indices in (("train.jsonl", train), ("validation.jsonl", validation)):
            write_jsonl(stage / filename, (training_row(*rows[i]) for i in indices))
        write_jsonl(stage / "scans.jsonl", scan_rows(rows, test))
        (stage / "prompt.txt").write_bytes(("\n".join(prompt) + "\n").encode("ascii"))
        for name, expected in DIGESTS.items():
            if hashlib.sha256((stage / name).read_bytes()).hexdigest() != expected:
                raise ValueError(f"Unexpected {name} checksum. No files replaced.")
        for name in DIGESTS:
            (stage / name).replace(directory / name)


def main():
    parser = argparse.ArgumentParser(description="Prepare the public UCI Letter Recognition data.")
    parser.add_argument("--source", type=Path, help="Use an original UCI .data or .zip file offline.")
    args = parser.parse_args()
    prepare(read_rows(args.source), Path("data"))
    print("Verified 14,671 training rows, 400 validation rows, 160 test scans and 78 reference examples.")


if __name__ == "__main__":
    main()
