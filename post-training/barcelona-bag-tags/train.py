# /// script
# requires-python = ">=3.11"
# dependencies = ["requests>=2.32.4,<3"]
# ///
"""Submit one paid Nebius Token Factory LoRA job or read an existing job."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
import time
import urllib.parse
import uuid

import requests

from prepare import DIGESTS

API = "https://api.tokenfactory.nebius.com/v1/"
MODEL = "Qwen/Qwen3-0.6B"
STATE = Path("training")
ADAPTER = Path("adapter")
ROWS = {"train": 14671, "validation": 400}
COLUMNS = ("input_ids", "labels", "attention_mask")
SCHEMA = [{"name": name, "type": {"name": "json"}} for name in COLUMNS]
PARAMETERS = {
    "batch_size": 4,
    "learning_rate": 0.0003,
    "n_epochs": 8,
    "warmup_ratio": 0.06,
    "weight_decay": 0.01,
    "packing": True,
    "max_grad_norm": 1.0,
    "context_length": 8192,
    "lora": True,
    "lora_r": 64,
    "lora_alpha": 128,
    "lora_dropout": 0.03,
}


def request(path, body=None, *, size=None):
    """GET metadata or weights, POST JSON or one binary dataset part."""
    key = os.getenv("NEBIUS_API_KEY")
    if not key:
        raise ValueError("Set NEBIUS_API_KEY in your environment.")
    headers = {"Authorization": "Bearer " + key}
    if isinstance(body, bytes):
        headers["Content-Type"] = "application/octet-stream"
    elif body is not None:
        headers["Content-Type"] = "application/json"
        body = json.dumps(body).encode()
    method = "GET" if body is None else "POST"
    options = dict(timeout=180, allow_redirects=False)
    result = requests.request(method, API + path, data=body, headers=headers, **options)
    if result.is_redirect:
        # File content may live behind a temporary signed object-storage URL.
        # Never redirect an API call or forward the project key to storage.
        if (result.status_code not in (302, 303, 307, 308) or size is None or body is not None
                or not re.fullmatch(r"files/file-[A-Za-z0-9_-]+/content", path)):
            raise ValueError("Unexpected API redirect.")
        location = result.headers["Location"]
        result.close()
        dest = urllib.parse.urlsplit(location)
        if dest.scheme != "https" or not dest.hostname or dest.username is not None or not dest.query:
            raise ValueError("Expected a signed HTTPS file URL.")
        result = requests.get(location, **options)
    with result as response:
        if not 200 <= response.status_code < 300:
            raise ValueError(f"Token Factory HTTP {response.status_code}. Check project access and job state.")
        if size is None:
            return response.json()
        content = response.content
        if len(content) != size:
            raise ValueError("Checkpoint file size mismatch.")
        return content


def inputs():
    """Verify both public files before uploading any data. Exclude all test rows."""
    data = {}
    for split in ROWS:
        path = Path("data") / (split + ".jsonl")
        raw = path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != DIGESTS[path.name]:
            raise ValueError(f"Unexpected {path}. Run prepare.py again.")
        data[split] = raw.splitlines(keepends=True)
    return data


def upload(name, split, lines):
    if len(lines) != ROWS[split]:
        raise ValueError(f"Unexpected row count for {split}.")
    upload_id = request("datasets/uploads", {"name": name, "folder": "/", "schema": SCHEMA})["id"]
    url = "datasets/uploads/" + upload_id
    parts = []
    for start in range(0, len(lines), 2600):
        chunk = b"".join(lines[start:start + 2600])
        info = request(url + "/parts", chunk)["upload_part_info"]
        if info["status"] != "SUCCESS":
            raise ValueError(f"Part upload failed for {name}.")
        parts.append(info["id"])
    request(url + "/complete", {"part_ids": parts})

    for _ in range(90):
        status = request(url)["upload_info"]
        if status["status"] == "COMPLETED":
            break
        if status["status"] in {"FAILED", "CANCELLED", "CANCELED"}:
            raise ValueError(f"Upload failed for {name}.")
        time.sleep(3)
    else:
        raise TimeoutError(f"Check dataset {name} in Token Factory.")

    ref = status["dataset"]
    dataset_id = ref.get("id") or ref["dataset_id"]
    dataset = request("datasets/" + dataset_id)
    if (dataset["status"] != "READY" or dataset["name"] != name or dataset["schema"] != SCHEMA
            or dataset["current_version_summary"]["row_count"] != ROWS[split]):
        raise ValueError(f"Unexpected dataset or row count for {name}.")
    # All three JSON columns must be mapped, including the masked labels.
    mapping = {k: {"type": "column", "name": k} for k in COLUMNS}
    return {"id": dataset_id, "version": dataset["current_version"], "type": split,
            "mapping": {"type": "pretokenized", **mapping}}


def submit():
    data = inputs()
    if not os.getenv("NEBIUS_API_KEY"):
        raise ValueError("Set NEBIUS_API_KEY in your environment.")
    # Reserve a receipt directory *before* the first write. On a timeout, check
    # the console for this suffix rather than blindly resubmitting a paid job.
    try:
        STATE.mkdir()
    except FileExistsError:
        raise ValueError("training/ exists. Check your previous job in Token Factory.") from None
    name = "barcelona-tags-" + uuid.uuid4().hex[:10]
    (STATE / "suffix.txt").write_text(name + "\n")
    print(f"Uploading two datasets for {name}", flush=True)
    sources = [upload(name + "-" + split, split, lines) for split, lines in data.items()]
    method = {"type": "supervised", "supervised": {"hyperparameters": PARAMETERS}}
    params = {"model_name": MODEL, "seed": 42, "suffix": name, "method": method}
    job = request("operations", {"type": "finetuning", "src": sources, "params": params})
    (STATE / "job.txt").write_text(job["id"] + "\n")
    print(job["id"], job["status"])


def status(job_id=None):
    job_id = job_id or (STATE / "job.txt").read_text().strip()
    if not re.fullmatch(r"ftjob-[A-Za-z0-9_-]+", job_id):
        raise ValueError("Expected a Token Factory fine-tuning job ID.")
    job = request("operations/" + job_id)
    params = job["params"]
    if job["id"] != job_id or params["model_name"] != MODEL:
        raise ValueError("Unexpected job or base model.")
    print(job_id, job["status"], "steps", params.get("trained_steps"), "/", params.get("total_steps"))
    return job


def export(job):
    if job["status"] != "succeeded":
        raise ValueError("Wait for a successful job before exporting.")
    if ADAPTER.exists():
        raise ValueError("Move the existing adapter/ directory before exporting another checkpoint.")
    path = "fine_tuning/jobs/" + job["id"] + "/checkpoints"
    checkpoints = request(path + "?limit=20")["data"]
    if not checkpoints:
        raise ValueError("No checkpoints available yet.")
    last = max(checkpoints, key=lambda cp: cp["step_number"])
    steps = job["params"]["total_steps"]
    if (last["fine_tuning_job_id"] != job["id"] or last["step_number"] != steps
            or job["params"]["trained_steps"] != steps):
        raise ValueError("The final checkpoint is unavailable.")
    files = last.get("result_files") or request(path + "/" + last["id"])["result_files"]
    wanted = {"adapter_config.json": "config", "adapter_model.safetensors": "adapter"}
    hashes = {}
    with tempfile.TemporaryDirectory(dir=".") as temp:
        folder = Path(temp)
        for file_id in files:
            if not re.fullmatch(r"file-[A-Za-z0-9_-]+", file_id):
                raise ValueError("Unexpected file ID.")
            meta = request("files/" + file_id)
            name = Path(meta["filename"]).name
            if name not in wanted:
                continue
            size = int(meta["bytes"])
            if not 0 < size < 180_000_000 or wanted[name] in hashes:
                raise ValueError("Unexpected adapter file size or duplicate name.")
            raw = request("files/" + file_id + "/content", size=size)
            (folder / name).write_bytes(raw)
            hashes[wanted[name]] = hashlib.sha256(raw).hexdigest()
        if len(hashes) != 2:
            raise ValueError("Missing LoRA weights or configuration.")
        config = json.loads((folder / "adapter_config.json").read_text())
        if (config["base_model_name_or_path"] != MODEL or config["peft_type"] != "LORA"
                or config["r"] != PARAMETERS["lora_r"] or config["lora_alpha"] != PARAMETERS["lora_alpha"]):
            raise ValueError("Expected the Qwen3-0.6B rank-64 LoRA adapter.")
        receipt = {"job": job["id"], "step": steps, **hashes}
        (folder / "provenance.json").write_text(json.dumps(receipt, indent=2) + "\n")
        folder.rename(ADAPTER)
    print("Exported adapter/ at step", steps)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subs = parser.add_subparsers(dest="command", required=True)
    paid = subs.add_parser("submit", help="Upload two datasets and submit one paid job.")
    paid.add_argument("--confirm-cost", action="store_true", required=True,
                      help="Accept charges for about 28.4 million training tokens plus storage.")
    for action in ("status", "export"):
        subs.add_parser(action).add_argument("--job-id", help="Read a previous job in your project.")
    args = parser.parse_args()
    try:
        if args.command == "submit":
            submit()
        else:
            job = status(args.job_id)
            if args.command == "export":
                export(job)
    except requests.RequestException:
        parser.error("Network error. Check the job in Token Factory before retrying.")
    except (ValueError, OSError, KeyError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
