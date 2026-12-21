# Agent instructions: Kaggle Santa 2026 on a preemptible H100

For a coding agent asked to set this recipe up. `README.md` in this folder is
the version for people.

**Done means:** `nebius compute instance logs --id <INSTANCE_ID> --follow` ends
with `=== H100_SWEEP_<BATCH>_DONE ===`, and the user has deleted the VM and disk.

## Rules

- Run every command from this folder.
- Never print, echo or log `KAGGLE_KEY`, and never ask for it in chat. The
  user sets it in their own shell.
- The launcher creates a paid H100 VM and an 80 GiB disk. Never launch without
  a dry run first and the user's yes.
- Never pass `--allow-on-demand` unless the user asked for on-demand billing.
- Steps marked **Ask the user** need an answer before you go on. Do everything
  else without asking.

## Steps

1. Check `python3 --version` (3.10 or newer), `nebius version`, and
   `kaggle --version`. If a tool is missing, **ask the user** before installing it.

2. Run the offline tests. They need no key and no network.

   ```bash
   python3 -m unittest discover -s tests
   ```

3. **Ask the user** to set `NEBIUS_PROJECT_ID`, `NEBIUS_SUBNET_ID`,
   `KAGGLE_USERNAME` and `KAGGLE_KEY` in their shell, and for the paths to the
   competition `puzzles.csv` and their own submission CSV.

4. Stage the input dataset (offline):

   ```bash
   python3 stage_dataset.py --puzzles <puzzles.csv> --submission <submission.csv> --out staged
   ```

5. **Ask the user** before uploading: `kaggle datasets create -p staged --dir-mode zip`
   creates a private dataset in their Kaggle account.

6. Dry run, and show the user the plan:

   ```bash
   python3 launch_nebius_sweep.py --batch demo --pids scored_0702 --dry-run
   ```

7. **Ask the user** whether to launch, and say it bills a preemptible H100 VM
   for up to 310 minutes plus the disk until they delete it. On a yes:

   ```bash
   python3 launch_nebius_sweep.py --batch demo --pids scored_0702
   ```

8. Follow the log with the VM ID the launcher printed:
   `nebius compute instance logs --id <INSTANCE_ID> --follow`. A single 50-bit
   puzzle takes several minutes after the build. Puzzle results and timings vary.

## If it fails

| Output | What to do |
| --- | --- |
| `No VM was created; boot disk deleted.` | No preemptible capacity. Try later or another region; on-demand only if the user asks. |
| `FAILED input_download` or `missing_input=...` | The input dataset is missing or incomplete. Redo steps 4 and 5. |
| `FAILED runner_rc=... upload_rc=...` | Read the log above it. `upload_rc` other than 0 means the output dataset was not saved. |
| VM state `STOPPED` with no DONE or FAILED line | Preempted. Delete the VM and disk, then relaunch with the same `--batch`; finished puzzles are skipped. |

## Hand back to the user

Tell them what was launched (IDs are in `santa_<batch>_ids.json`), where the
results are (`<KAGGLE_USERNAME>/santa-2026-h100-sweep-out`), and that they must
delete the VM and disk:

```bash
nebius compute instance delete --id <INSTANCE_ID>
nebius compute disk delete --id <DISK_ID>
```
