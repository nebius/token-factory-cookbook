#!/usr/bin/env python3
"""Stage the input dataset the VM downloads at boot. Offline: no network, no Kaggle calls.

  python3 stage_dataset.py --puzzles puzzles.csv --submission submission.csv --out staged

Copies the solver sources and run_sweep.py, copies the competition puzzles.csv,
turns your own Kaggle submission (columns id,program) into incumbents.json, and
writes dataset-metadata.json for <KAGGLE_USERNAME>/santa-2026-h100-sweep. Then:

  kaggle datasets create -p staged --dir-mode zip          # first time
  kaggle datasets version -p staged -m "update" --dir-mode zip   # later
"""
import argparse
import csv
import json
import os
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SOURCES = ["gold_bilevel_h100.cu", "gpu_bilevel_rebuilder.cuh", "gpjw_engine_v15.hpp", "pack48_gold.cpp", "run_sweep.py"]


def submission_to_incumbents(submission_csv, puzzle_ids):
    csv.field_size_limit(2**31 - 1)
    incumbents = {}
    with open(submission_csv) as f:
        for row in csv.DictReader(f):
            if row["id"] in puzzle_ids:
                incumbents[row["id"]] = json.loads(row["program"])
    return incumbents


def main(argv=None):
    ap = argparse.ArgumentParser(description="Stage the Santa 2026 sweep input dataset.")
    ap.add_argument("--puzzles", type=Path, required=True, help="competition puzzles.csv")
    ap.add_argument("--submission", type=Path, required=True, help="your submission CSV with id,program columns")
    ap.add_argument("--out", type=Path, required=True, help="folder to create")
    ap.add_argument("--kaggle-username", default=os.environ.get("KAGGLE_USERNAME", ""))
    args = ap.parse_args(argv)
    if not args.kaggle_username:
        sys.exit("Set KAGGLE_USERNAME or pass --kaggle-username")

    args.out.mkdir(parents=True, exist_ok=True)
    for name in SOURCES:
        shutil.copy2(HERE / name, args.out / name)
    shutil.copy2(args.puzzles, args.out / "puzzles.csv")

    with open(args.puzzles) as f:
        puzzle_ids = {row["id"] for row in csv.DictReader(f)}
    incumbents = submission_to_incumbents(args.submission, puzzle_ids)
    missing = sorted(puzzle_ids - incumbents.keys())
    if missing:
        print(f"warning: {len(missing)} puzzles have no program in the submission, e.g. {missing[:3]}")
    (args.out / "incumbents.json").write_text(json.dumps(incumbents, separators=(",", ":")))

    meta = {"title": "santa-2026-h100-sweep", "id": f"{args.kaggle_username}/santa-2026-h100-sweep",
            "licenses": [{"name": "CC0-1.0"}]}
    (args.out / "dataset-metadata.json").write_text(json.dumps(meta, indent=2) + "\n")
    print(f"Staged {len(SOURCES)} sources, puzzles.csv and {len(incumbents)} incumbents in {args.out}")
    print(f"Next: kaggle datasets create -p {args.out} --dir-mode zip")
    return 0


if __name__ == "__main__":
    sys.exit(main())
