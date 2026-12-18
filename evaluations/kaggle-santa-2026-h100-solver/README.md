[Cookbook](../../README.md) / Kaggle Santa 2026 on a preemptible H100

# Kaggle Santa 2026 on a preemptible Nebius H100

Shorten Kaggle Santa 2026 ("The Elf Calculator") programs that must fit in 48 registers, using a CUDA
meet-in-the-middle solver on one preemptible Nebius `gpu-h100-sxm` VM. The launcher runs the sweep
headless through `cloud-init`, checkpoints results to a Kaggle dataset, and powers the VM off when it ends.

This recipe does not call Token Factory. It is a GPU batch workload; the launcher pattern works for any
CUDA job. The walkthrough is on [dev.nebius.com](https://dev.nebius.com/cookbook/kaggle-santa-2026-h100-solver).
Setting this up with a coding agent? Point it at [AGENTS.md](AGENTS.md).

## What you will build

| File | Role |
| --- | --- |
| `gold_bilevel_h100.cu` | Solver: top-cloud curriculum, multi-basin annealing, and GPU closure search |
| `gpu_bilevel_rebuilder.cuh` | 16 GPU contexts with HBM3 hash, Bloom, and sorted tables; 5-op and 6-op closure kernels |
| `gpjw_engine_v15.hpp` | Value-set annealing engine used by stage 2 |
| `pack48_gold.cpp` | Exact 48-register packer |
| `run_sweep.py` | Per-puzzle loop, `verify_prog`, checkpoints, and resume |
| `launch_nebius_sweep.py` | Creates one boot disk and one preemptible H100 VM with a 310-minute poweroff fuse |
| `stage_dataset.py` | Builds the input dataset the VM downloads at boot |
| `tests/test_offline.py` | Offline tests: no GPU, no Nebius CLI, no Kaggle |

## Requirements

- A Nebius project with `gpu-h100-sxm` (`1gpu-16vcpu-200gb`) quota, the [Nebius CLI](https://docs.nebius.com/cli/install)
  signed in, and a subnet with internet access.
- A Kaggle account, the `kaggle` CLI, the competition's `puzzles.csv`, and your own submission CSV
  (`id,program`). Your submission is the baseline each puzzle has to beat.
- Python 3.10 or newer locally. The CUDA build happens on the VM.

The launcher creates a paid VM and an 80 GiB disk. The VM powers itself off; deleting it and the disk is up to you.

## Setup

Put the four values in your shell for this session. Never commit them.

```bash
export NEBIUS_PROJECT_ID="<PROJECT_ID>"
export NEBIUS_SUBNET_ID="<SUBNET_ID>"
export KAGGLE_USERNAME="<KAGGLE_USERNAME>"
export KAGGLE_KEY="<KAGGLE_KEY>"
```

Stage and upload the input dataset (`<KAGGLE_USERNAME>/santa-2026-h100-sweep`):

```bash
python3 stage_dataset.py --puzzles puzzles.csv --submission submission.csv --out staged
kaggle datasets create -p staged --dir-mode zip
```

After you change a source file or a new submission, refresh it with
`kaggle datasets version -p staged -m "update" --dir-mode zip`.

## Run

Check the plan first. `--dry-run` calls nothing and prints the disk and VM specs with the key redacted:

```bash
python3 launch_nebius_sweep.py --batch demo --pids scored_0702 --dry-run
```

Then launch one puzzle:

```bash
python3 launch_nebius_sweep.py --batch demo --pids scored_0702
nebius compute instance logs --id "<INSTANCE_ID>" --follow
```

For a batch, put one ID per line in a file and pass `--pids-file batch1_pids.txt`. If the preemptible
request fails, the launcher deletes the disk and stops. Add `--allow-on-demand` only if you accept the
on-demand rate.

## Expected output

The launcher prints `LAUNCHED VM=<id> DISK=<id> (preemptible)` and saves both IDs to
`santa_<batch>_ids.json`. The serial log shows the GPU name, the build, one block per puzzle, and either
`>>> [VERIFIED WIN!] <pid> (<bits>b): <old> -> <new> (<delta>)` or `--- [no win] ...`.

The log ends with `=== H100_SWEEP_DEMO_DONE ===` only when the runner and the final upload both
succeeded. Otherwise it ends with `=== H100_SWEEP_DEMO_FAILED ... ===` and the reason. The VM powers off
either way. Results land in `<KAGGLE_USERNAME>/santa-2026-h100-sweep-out`: `<batch>_summary.json`,
`<batch>.log`, and one `win_<pid>_<len>.json` per improved puzzle.

## Resume after preemption

The VM is created with `on_preemption: STOP`, and `cloud-init` does not rerun the sweep on a restart.
To resume, delete the stopped VM and its disk, then launch again with the same `--batch` and IDs. The new
VM downloads the output dataset; `run_sweep.py` keeps the saved wins and results and skips the puzzles
already done. A puzzle that was running when the VM stopped runs again from the start, and anything
finished after the last checkpoint upload (every 5 puzzles) is lost.

## Validate

Offline, from this folder:

```bash
python3 -m unittest discover -s tests
```

These tests mock the Nebius CLI. They check that `--dry-run` calls nothing, that only one disk is
created, that on-demand needs `--allow-on-demand`, that spec files holding the key are private and
removed, that `run.sh` checks both exit codes, and that a resumed run skips finished IDs and keeps wins.

The December 2026 measurements on the walkthrough page came from an earlier version of these scripts.
This version, with the changes above, has not been run on an H100 yet.

## Limitations and cleanup

- Spot capacity varies by region; a preemptible request can fail.
- The Kaggle key reaches the VM through `cloud-init` user data, which processes on the VM can read.
  Use a key you can revoke.

Delete the VM and its boot disk when you are done; the disk keeps billing after poweroff:

```bash
nebius compute instance delete --id "<INSTANCE_ID>"
nebius compute disk delete --id "<DISK_ID>"
```

## Source and license

Written by AbdulMajed Raja for the Nebius cookbook. Previously published at
`amrrs/kaggle-santa-2026-h100-solver` (revision `7c83740`); this copy adds `stage_dataset.py`, the tests,
resume, and the launcher fixes.
