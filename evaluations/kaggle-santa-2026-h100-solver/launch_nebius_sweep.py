#!/usr/bin/env python3
"""Launch one headless, preemptible Nebius H100 SXM VM that runs the Santa 2026 sweep.

  python3 launch_nebius_sweep.py --batch demo --pids scored_0702 --dry-run
  python3 launch_nebius_sweep.py --batch demo --pids scored_0702

--dry-run renders the plan and calls nothing: no Nebius CLI, no network.
Without it, the launcher creates one boot disk and one preemptible VM. If the
preemptible request fails it deletes the disk and exits, unless you pass
--allow-on-demand. The VM powers itself off when the sweep ends (or after 310
minutes). Deleting the VM and the disk is up to you; see the README.

Reads NEBIUS_PROJECT_ID, NEBIUS_SUBNET_ID, KAGGLE_USERNAME and KAGGLE_KEY from
the environment. Spec files that contain the Kaggle key are written to a
private temporary folder and removed before the launcher exits.
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

SAFE_NAME = re.compile(r"^[A-Za-z0-9_-]{1,40}$")
WORK = "/opt/santa_sweep"
OUT = "/opt/santa_sweep_out"
CLOUD_INIT_LIMIT = 32000
HARD_FUSE_SEC = 18600   # 310 minutes: poweroff no matter what
RUNNER_TIMEOUT_SEC = 18000  # 300 minutes for the sweep itself
DRY_RUN_PLACEHOLDERS = {
    "NEBIUS_PROJECT_ID": "<PROJECT_ID>",
    "NEBIUS_SUBNET_ID": "<SUBNET_ID>",
    "KAGGLE_USERNAME": "<KAGGLE_USERNAME>",
    "KAGGLE_KEY": "<KAGGLE_KEY>",
}


def parse_args(argv=None):
    ap = argparse.ArgumentParser(description="Launch the Santa 2026 sweep on a preemptible Nebius H100 SXM VM.")
    ap.add_argument("--batch", required=True, help="batch name: letters, digits, _ and - only")
    ids = ap.add_mutually_exclusive_group(required=True)
    ids.add_argument("--pids", nargs="+", help="puzzle IDs, for example scored_0702")
    ids.add_argument("--pids-file", type=Path, help="local file with one puzzle ID per line")
    ap.add_argument("--threads", type=int, default=16)
    ap.add_argument("--dry-run", action="store_true", help="print the plan; call nothing")
    ap.add_argument("--allow-on-demand", action="store_true",
                    help="if the preemptible request fails, retry as an on-demand VM (billed at the on-demand rate)")
    return ap.parse_args(argv)


def read_env(dry_run):
    env = {}
    missing = []
    for name, placeholder in DRY_RUN_PLACEHOLDERS.items():
        value = os.environ.get(name, "")
        if not value:
            if dry_run:
                value = placeholder
            else:
                missing.append(name)
        env[name] = value
    if missing:
        sys.exit(f"Set these environment variables first: {', '.join(missing)}")
    return env


def load_pids(args):
    pids = args.pids if args.pids else [
        line.strip() for line in args.pids_file.read_text().splitlines() if line.strip()]
    bad = [p for p in pids if not SAFE_NAME.match(p)]
    if not pids or bad:
        sys.exit(f"Puzzle IDs must be non-empty and use letters, digits, _ or -: {bad[:5]}")
    return pids


def render_run_sh(batch, threads, kaggle_user):
    in_ds = f"{kaggle_user}/santa-2026-h100-sweep"
    out_ds = f"{kaggle_user}/santa-2026-h100-sweep-out"
    tag = batch.upper()
    return f"""#!/bin/bash
set -uo pipefail
(sleep {HARD_FUSE_SEC}; echo "[HARD_TIMEOUT_310M] forcing poweroff"; poweroff -f) &
trap 'echo "[$(date -u +%H:%M:%S)] EXIT_CODE=$? - powering off in 5s"; sleep 5; poweroff -f || shutdown -h now || true' EXIT
export HOME=/root
export KAGGLE_CONFIG_DIR=/root/.kaggle
export PATH="/usr/local/cuda/bin:/usr/local/bin:/root/.local/bin:$PATH"
mkdir -p {WORK} {OUT}
fail() {{ echo "[$(date -u +%H:%M:%S)] === H100_SWEEP_{tag}_FAILED $* ==="; exit 1; }}

echo "[$(date -u +%H:%M:%S)] === H100 SWEEP BOOT ({batch}) ==="
nvidia-smi --query-gpu=name,memory.total --format=csv,noheader || true

if ! command -v g++ >/dev/null 2>&1 || ! command -v pip3 >/dev/null 2>&1 || ! command -v unzip >/dev/null 2>&1; then
  DEBIAN_FRONTEND=noninteractive apt-get -o DPkg::Lock::Timeout=120 update -qq
  DEBIAN_FRONTEND=noninteractive apt-get -o DPkg::Lock::Timeout=120 install -y -qq g++ python3-pip unzip || fail "apt_install"
fi
command -v kaggle >/dev/null 2>&1 || python3 -m pip install --break-system-packages -q kaggle || fail "pip_kaggle"
KBIN=$(command -v kaggle || echo /usr/local/bin/kaggle)

# Inputs: sources, run_sweep.py, puzzles.csv, incumbents.json (see stage_dataset.py).
$KBIN datasets download -d {in_ds} -p {WORK} --unzip || fail "input_download"
for f in gold_bilevel_h100.cu gpu_bilevel_rebuilder.cuh gpjw_engine_v15.hpp pack48_gold.cpp run_sweep.py puzzles.csv incumbents.json; do
  [ -f "{WORK}/$f" ] || fail "missing_input=$f"
done

# Earlier results for this batch, if any, so a relaunch skips finished puzzles.
$KBIN datasets download -d {out_ds} -p {OUT} --unzip || echo "no earlier output dataset yet"
cat > {OUT}/dataset-metadata.json <<'META'
{{"title": "santa-2026-h100-sweep-out", "id": "{out_ds}", "licenses": [{{"name": "CC0-1.0"}}]}}
META

# Workload step: swap this command for any batch GPU job.
timeout {RUNNER_TIMEOUT_SEC} python3 -u {WORK}/run_sweep.py \\
  --work-dir {WORK} --pids-file {batch}_pids.txt --batch {batch} --threads {threads} --out-dir {OUT} \\
  2>&1 | tee -a {OUT}/{batch}.log
runner_rc=${{PIPESTATUS[0]}}

$KBIN datasets version -p {OUT} -m "{batch} final $(date -u +%H%M%S)" --dir-mode zip \\
  || $KBIN datasets create -p {OUT} --dir-mode zip
upload_rc=$?

# run_sweep.py exits 3 when only a checkpoint upload failed; the final upload above supersedes it.
if {{ [ "$runner_rc" -eq 0 ] || [ "$runner_rc" -eq 3 ]; }} && [ "$upload_rc" -eq 0 ]; then
  echo "[$(date -u +%H:%M:%S)] === H100_SWEEP_{tag}_DONE ==="
else
  fail "runner_rc=$runner_rc upload_rc=$upload_rc"
fi
"""


def render_cloud_init(files):
    lines = ["#cloud-config", "write_files:"]
    for path, perm, content in files:
        lines += [f"  - path: {path}", f"    permissions: '{perm}'", "    content: |"]
        lines += ["      " + cl for cl in content.splitlines()]
    lines += ["runcmd:", f"  - bash {WORK}/run.sh > /dev/ttyS0 2>&1"]
    return "\n".join(lines) + "\n"


def build_plan(args, env, pids):
    kaggle_json = json.dumps({"username": env["KAGGLE_USERNAME"], "key": env["KAGGLE_KEY"]})
    files = [
        ("/root/.kaggle/kaggle.json", "0600", kaggle_json),
        (f"{WORK}/{args.batch}_pids.txt", "0644", "\n".join(pids) + "\n"),
        (f"{WORK}/run.sh", "0755", render_run_sh(args.batch, args.threads, env["KAGGLE_USERNAME"])),
    ]
    cloud_init = render_cloud_init(files)
    if len(cloud_init) > CLOUD_INIT_LIMIT:
        sys.exit(f"cloud-init is {len(cloud_init)} chars; the limit is {CLOUD_INIT_LIMIT}. Use a shorter ID list.")

    ts = time.strftime("%m%d-%H%M%S")
    disk_spec = {
        "metadata": {"parent_id": env["NEBIUS_PROJECT_ID"], "name": f"santa-{args.batch}-disk-{ts}"},
        "spec": {"size_gibibytes": 80, "type": "NETWORK_SSD",
                 "source_image_family": {"image_family": "ubuntu24.04-cuda12"}},
    }

    def vm_spec(disk_id, preemptible):
        spec = {
            "metadata": {"parent_id": env["NEBIUS_PROJECT_ID"], "name": f"santa-{args.batch}-vm-{ts}"},
            "spec": {
                "resources": {"platform": "gpu-h100-sxm", "preset": "1gpu-16vcpu-200gb"},
                "boot_disk": {"attach_mode": "READ_WRITE", "existing_disk": {"id": disk_id}},
                "network_interfaces": [{"name": "eth0", "subnet_id": env["NEBIUS_SUBNET_ID"],
                                        "ip_address": {}, "public_ip_address": {}}],
                "cloud_init_user_data": cloud_init,
                "recovery_policy": "FAIL",
            },
        }
        if preemptible:
            spec["spec"]["preemptible"] = {"on_preemption": "STOP", "priority": 1}
            spec["spec"]["follows_spot_price"] = {}
        return spec

    return disk_spec, vm_spec, cloud_init


def redact(text, secret):
    return text.replace(secret, "<KAGGLE_KEY redacted>") if secret else text


def write_private(folder, name, data):
    path = Path(folder) / name
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(data)
    return path


def nebius(cmd):
    return subprocess.run(["nebius", *cmd], capture_output=True, text=True)


def main(argv=None):
    args = parse_args(argv)
    if not SAFE_NAME.match(args.batch):
        sys.exit("--batch must use letters, digits, _ or - (at most 40 characters)")
    env = read_env(args.dry_run)
    pids = load_pids(args)
    disk_spec, vm_spec, cloud_init = build_plan(args, env, pids)
    attempts = [True] + ([False] if args.allow_on_demand else [])

    if args.dry_run:
        print(f"DRY RUN: nothing was created. {len(pids)} puzzle(s): {' '.join(pids[:10])}"
              f"{' ...' if len(pids) > 10 else ''}")
        print(f"cloud-init size: {len(cloud_init)} chars")
        print("1. nebius compute disk create --file <disk.json>")
        print(json.dumps(disk_spec, indent=2))
        for n, pre in enumerate(attempts, 2):
            label = "preemptible" if pre else "on-demand fallback (--allow-on-demand)"
            print(f"{n}. nebius compute instance create --file <vm.json>  # {label}")
        shown = vm_spec("<DISK_ID>", True)
        print(redact(json.dumps(shown, indent=2), env["KAGGLE_KEY"]))
        return 0

    tmp = tempfile.mkdtemp(prefix="santa-launch-")  # mode 0700
    try:
        disk_file = write_private(tmp, "disk.json", json.dumps(disk_spec))
        r = nebius(["compute", "disk", "create", "--file", str(disk_file), "--format", "json"])
        if r.returncode != 0:
            sys.exit(f"Disk creation failed: {r.stderr.strip()[:300]}")
        disk_id = json.loads(r.stdout)["metadata"]["id"]
        print(f"Boot disk created: {disk_id}", flush=True)

        vm_id = chosen = None
        for pre in attempts:
            label = "preemptible" if pre else "on-demand"
            vm_file = write_private(tmp, "vm.json", json.dumps(vm_spec(disk_id, pre)))
            print(f"Requesting {label} gpu-h100-sxm/1gpu-16vcpu-200gb ...", flush=True)
            r = nebius(["compute", "instance", "create", "--file", str(vm_file), "--format", "json"])
            vm_file.unlink()
            if r.returncode == 0:
                vm_id, chosen = json.loads(r.stdout)["metadata"]["id"], label
                break
            print(f"  {label} request failed: {redact(r.stderr.strip()[:300], env['KAGGLE_KEY'])}", flush=True)

        if not vm_id:
            d = nebius(["compute", "disk", "delete", "--id", disk_id])
            note = "deleted" if d.returncode == 0 else f"NOT deleted, remove it by hand: {disk_id}"
            hint = "" if args.allow_on_demand else " Rerun later, or add --allow-on-demand to pay the on-demand rate."
            sys.exit(f"No VM was created; boot disk {note}.{hint}")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    ids = {"batch": args.batch, "vm_id": vm_id, "disk_id": disk_id, "billing": chosen}
    Path(f"santa_{args.batch}_ids.json").write_text(json.dumps(ids, indent=2) + "\n")
    print(f"LAUNCHED VM={vm_id} DISK={disk_id} ({chosen})", flush=True)
    print(f"Follow the log: nebius compute instance logs --id {vm_id} --follow", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
