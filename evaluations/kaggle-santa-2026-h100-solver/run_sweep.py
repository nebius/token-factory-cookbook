#!/usr/bin/env python3
"""Santa 2026 H100 sweep runner.

Runs the solver and the 48-register packer on each puzzle ID, keeps only programs
that pass verify_prog(), and checkpoints a summary every few puzzles.

Resume: if <out-dir>/<batch>_summary.json already exists (for example, downloaded
from the output dataset after a preemption), its wins and results are kept and
the puzzle IDs it lists as done are skipped. A puzzle that was running when the
VM stopped has no result yet, so it runs again from the start.
"""
import argparse
import csv
import glob
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

CHECKPOINT_EVERY = 5


def verify_prog(start, targets, lim, regs, prog):
    mem = [None] * regs
    for i, v in enumerate(start):
        if i >= regs:
            return False, "start > regs"
        mem[i] = v
    seen = set(start)
    for step, ins in enumerate(prog):
        if len(ins) != 4:
            return False, f"bad ins len at {step}"
        op, a, b, dst = ins
        if not (0 <= a < regs and 0 <= b < regs and 0 <= dst < regs):
            return False, f"reg out of range at {step}"
        va, vb = mem[a], mem[b]
        if va is None or vb is None:
            return False, f"uninit reg at {step}"
        if op == "+":
            res = va + vb
        elif op == "-":
            if va <= vb:
                return False, f"non-pos sub at {step}"
            res = va - vb
        elif op == "*":
            res = va * vb
        elif op == "/":
            if vb == 0 or va % vb != 0:
                return False, f"bad div at {step}"
            res = va // vb
        else:
            return False, f"bad op {op}"
        if not (1 <= res <= lim):
            return False, f"val out of range at {step}"
        mem[dst] = res
        seen.add(res)
    missing = [t for t in targets if t not in seen]
    if missing:
        return False, f"missing {len(missing)} targets"
    return True, "OK"


def extract_inc_vals(start, regs, prog):
    mem = [None] * regs
    for i, v in enumerate(start):
        mem[i] = v
    seen = set(start)
    vals = []
    for op, a, b, dst in prog:
        va, vb = mem[a], mem[b]
        res = va + vb if op == "+" else (va - vb if op == "-" else (va * vb if op == "*" else va // vb))
        mem[dst] = res
        if res not in seen:
            seen.add(res)
            vals.append(res)
    return vals


def load_puzzles(csv_path):
    out = {}
    with open(csv_path) as f:
        for row in csv.DictReader(f):
            out[row["id"]] = (
                json.loads(row["starting_values"]),
                json.loads(row["targets"]),
                int(row["value_limit"]),
                int(row["registers"]),
            )
    return out


def load_state(summary_fn, batch):
    """Return (results, wins) from a saved summary, or empty ones."""
    if not summary_fn.exists():
        return [], {}
    try:
        saved = json.loads(summary_fn.read_text())
    except (OSError, json.JSONDecodeError) as e:
        print(f"  [RESUME] ignoring unreadable {summary_fn.name}: {e}", flush=True)
        return [], {}
    if saved.get("batch") != batch:
        print(f"  [RESUME] {summary_fn.name} belongs to batch {saved.get('batch')!r}; starting fresh", flush=True)
        return [], {}
    return list(saved.get("results", [])), dict(saved.get("wins", {}))


def write_summary(summary_fn, batch, pids, results, wins):
    done_ids = {r["pid"] for r in results}
    summary_fn.write_text(json.dumps({
        "batch": batch,
        "done": len(done_ids & set(pids)),
        "total": len(pids),
        "tot_delta": sum(r["delta_48"] for r in results),
        "n_wins": len(wins),
        "wins": wins,
        "results": results,
    }, indent=2))


def checkpoint_upload(out_dir, message):
    """Upload a new version of the output dataset. Returns True on success."""
    kbin = shutil.which("kaggle") or "/usr/local/bin/kaggle"
    r = subprocess.run([kbin, "datasets", "version", "-p", str(out_dir), "-m", message, "--dir-mode", "zip"],
                       capture_output=True, text=True)
    if r.returncode == 0:
        print(f"  [CKPT uploaded: {message}]", flush=True)
        return True
    r2 = subprocess.run([kbin, "datasets", "create", "-p", str(out_dir), "--dir-mode", "zip"],
                        capture_output=True, text=True)
    ok = r2.returncode == 0
    print(f"  [CKPT {'created' if ok else 'FAILED'} rc={r2.returncode}] {r2.stderr.strip()[:160]}", flush=True)
    return ok


def compile_binaries(work):
    r1 = subprocess.run(
        ["nvcc", "-O3", "-std=c++17", "-arch=native", "-Xcompiler", "-pthread",
         str(work / "gold_bilevel_h100.cu"), "-o", str(work / "gold_bilevel_h100")],
        capture_output=True, text=True)
    if r1.returncode != 0:
        print("NVCC FAILED:\n" + r1.stdout + "\n" + r1.stderr, flush=True)
        return False
    r2 = subprocess.run(
        ["g++", "-O3", "-std=c++17", "-pthread",
         str(work / "pack48_gold.cpp"), "-o", str(work / "pack48_gold")],
        capture_output=True, text=True)
    if r2.returncode != 0:
        print("G++ pack48_gold FAILED:\n" + r2.stdout + "\n" + r2.stderr, flush=True)
        return False
    return True


def read_unpacked_candidates(prefix, best_len):
    """Collect unique unpacked DAGs shorter than best_len, shortest first."""
    cands, seen_keys = [], set()
    for ufn in sorted(glob.glob(prefix + "*_unpacked.txt")):
        lines = Path(ufn).read_text().splitlines()
        i = 0
        while i < len(lines):
            if not lines[i].startswith("BEGIN "):
                i += 1
                continue
            hdr = lines[i].split()
            j = i + 1
            while j < len(lines) and lines[j].strip() != "END":
                j += 1
            if len(hdr) >= 6 and j < len(lines):
                n_inp = int(hdr[5])
                ov48 = int(hdr[6]) if len(hdr) >= 7 else 999999
                if n_inp < best_len:
                    body = lines[i + 1:j]
                    vkey = tuple(sorted(int(b.split()[0]) for b in body[2:] if b.strip()))
                    if vkey not in seen_keys:
                        seen_keys.add(vkey)
                        clean_hdr = f"{hdr[1]} {hdr[2]} {hdr[3]} {hdr[4]} {hdr[5]}"
                        cands.append((n_inp, ov48, clean_hdr + "\n" + "\n".join(body) + "\n"))
            i = j + 1
    cands.sort(key=lambda x: (x[0], x[1]))
    return cands


def solve_one(pid, puzzle, inc, work, csv_path, scratch, threads):
    st, tg, lim, regs = puzzle
    maxb = max(t.bit_length() for t in tg)
    inc_len = len(inc)
    ok_inc, msg_inc = verify_prog(st, tg, lim, regs, inc)
    if not ok_inc:
        raise ValueError(f"incumbent {pid} failed verify: {msg_inc}")

    # Adaptive budget: 50-bit puzzles get more time than 40-bit ones.
    s1 = 130 if maxb >= 45 else 80
    s2 = 190 if maxb >= 45 else 110
    pack_sec = 15 if maxb >= 45 else 10

    pdir = scratch / pid
    if pdir.exists():
        shutil.rmtree(pdir)
    pdir.mkdir(parents=True, exist_ok=True)
    seed_fn = pdir / f"{pid}_seed.txt"
    seed_fn.write_text(" ".join(str(v) for v in extract_inc_vals(st, regs, inc)) + "\n")
    prefix = str(pdir / f"run_{pid}")

    print(f"=== {pid} inc={inc_len} maxB={maxb} (s1={s1}s s2={s2}s) ===", flush=True)
    t0 = time.time()
    cmd = [
        str(work / "gold_bilevel_h100"),
        "--csv", str(csv_path), "--pid", pid, "--prefix", prefix,
        "--topcloud-curr", "--beam", "12", "--init-seeds", str(seed_fn),
        "--stage1-sec", str(s1), "--stage2-sec", str(s2),
        "--threads", str(threads), "--relax-r", "56", "--target-len", str(inc_len),
    ]
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1)
    best_soft, s1_best = inc_len, 9999
    for line in p.stdout:
        if any(k in line for k in ("Stage 1 CURRICULUM DONE", "GOLD BILEVEL H100 DONE", "Wave 3 DONE", "[TOPCLOUD]")):
            print("  " + line, end="", flush=True)
        if "Stage 1 CURRICULUM DONE" in line and "best=" in line:
            try:
                s1_best = int(line.split("best=")[1].split()[0])
            except (IndexError, ValueError):
                pass
        if "meltedSoft=" in line:
            try:
                best_soft = min(best_soft, int(line.split("meltedSoft=")[1].split()[0]))
            except (IndexError, ValueError):
                pass
    rc = p.wait()

    best_len, best_prog = inc_len, None
    found_fn = Path(prefix + "_found.txt")
    if found_fn.exists():
        for line in found_fn.read_text().splitlines():
            parts = line.strip().split(" ", 2)
            if len(parts) < 3:
                continue
            prog = json.loads(parts[2])
            if verify_prog(st, tg, lim, regs, prog)[0] and len(prog) < best_len:
                best_len, best_prog = len(prog), prog

    cands = read_unpacked_candidates(prefix, best_len)
    for ci, (n_inp, _ov48, payload) in enumerate(cands[:6]):
        if n_inp >= best_len:
            break
        pr = subprocess.run(
            [str(work / "pack48_gold"), str(pack_sec), str(threads), str(6208 + ci * 17), str(best_len - 1), "48", "4"],
            input=payload, capture_output=True, text=True)
        out_s = pr.stdout.strip()
        if out_s.startswith("["):
            prog = json.loads(out_s)
            if verify_prog(st, tg, lim, regs, prog)[0] and len(prog) < best_len:
                best_len, best_prog = len(prog), prog

    shutil.rmtree(pdir, ignore_errors=True)
    result = {
        "pid": pid, "maxb": maxb, "inc": inc_len, "s1_best": s1_best, "best_soft": best_soft,
        "best_48": best_len, "delta_48": best_len - inc_len, "n_cands": len(cands),
        "sec": round(time.time() - t0, 1), "rc": rc,
    }
    return result, best_prog


def parse_args(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--work-dir", type=Path, default=Path("/opt/santa_sweep"),
                    help="folder holding the sources, puzzles.csv and incumbents.json")
    ap.add_argument("--puzzles", default="puzzles.csv", help="puzzle CSV, relative to --work-dir")
    ap.add_argument("--pids-file", required=True, help="one puzzle ID per line, relative to --work-dir")
    ap.add_argument("--incumbents", default="incumbents.json", help="baseline programs, relative to --work-dir")
    ap.add_argument("--batch", required=True, help="batch name used for the summary and log files")
    ap.add_argument("--threads", type=int, default=16)
    ap.add_argument("--out-dir", type=Path, default=Path("/opt/santa_sweep_out"))
    ap.add_argument("--scratch-dir", type=Path, default=Path("/tmp/santa_sweep_scratch"))
    ap.add_argument("--no-upload", action="store_true", help="skip Kaggle checkpoint uploads")
    return ap.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    work = args.work_dir
    csv_path = work / args.puzzles
    args.out_dir.mkdir(parents=True, exist_ok=True)
    args.scratch_dir.mkdir(parents=True, exist_ok=True)

    puzzles = load_puzzles(csv_path)
    inc_data = json.loads((work / args.incumbents).read_text())
    pids = [p.strip() for p in (work / args.pids_file).read_text().splitlines() if p.strip()]
    unknown = [p for p in pids if p not in puzzles or p not in inc_data]
    if unknown:
        print(f"Missing from puzzles.csv or incumbents: {', '.join(unknown[:10])}", flush=True)
        return 2

    summary_fn = args.out_dir / f"{args.batch}_summary.json"
    results, wins = load_state(summary_fn, args.batch)
    done_ids = {r["pid"] for r in results}
    todo = [p for p in pids if p not in done_ids]
    if done_ids:
        print(f"[RESUME] {len(done_ids & set(pids))}/{len(pids)} already done, {len(wins)} wins kept; "
              f"running {len(todo)}", flush=True)

    if todo:
        print(f"=== Compiling gold_bilevel_h100 + pack48_gold ({args.batch}: {len(todo)} puzzles) ===", flush=True)
        t_c0 = time.time()
        if not compile_binaries(work):
            return 1
        print(f"Compiled in {time.time() - t_c0:.1f}s", flush=True)

    upload_failed = False
    t_all0 = time.time()
    for n, pid in enumerate(todo, 1):
        print(f"\n[{n}/{len(todo)} | {time.time() - t_all0:.0f}s]", flush=True)
        result, prog = solve_one(pid, puzzles[pid], inc_data[pid], work, csv_path, args.scratch_dir, args.threads)
        results.append(result)
        if prog is not None:
            wins[pid] = {"inc": result["inc"], "new": result["best_48"], "delta": result["delta_48"]}
            (args.out_dir / f"win_{pid}_{result['best_48']}.json").write_text(json.dumps(prog, separators=(",", ":")))
            print(f"  >>> [VERIFIED WIN!] {pid} ({result['maxb']}b): {result['inc']} -> {result['best_48']} "
                  f"({result['delta_48']:+d}) in {result['sec']}s", flush=True)
        else:
            print(f"  --- [no win] {pid} ({result['maxb']}b): inc={result['inc']} s1={result['s1_best']} "
                  f"soft={result['best_soft']} cands={result['n_cands']} rc={result['rc']} in {result['sec']}s", flush=True)
        write_summary(summary_fn, args.batch, pids, results, wins)

        if not args.no_upload and (n % CHECKPOINT_EVERY == 0 or n == len(todo)):
            done = len({r["pid"] for r in results} & set(pids))
            tot = sum(r["delta_48"] for r in results)
            # The last upload decides: a later success carries every earlier result.
            upload_failed = not checkpoint_upload(
                args.out_dir, f"{args.batch} {done}/{len(pids)} wins={len(wins)} delta={tot:+d}")

    tot = sum(r["delta_48"] for r in results)
    print(f"\n=== SWEEP {args.batch} FINISHED: {tot:+d} ops across {len(wins)}/{len(pids)} puzzles ===", flush=True)
    return 3 if upload_failed else 0


if __name__ == "__main__":
    sys.exit(main())
