# /// script
# requires-python = ">=3.11"
# dependencies = ["requests>=2.32.4,<3"]
# ///
"""Build one reusable CPU image and run disposable Qwen readers on Token Factory."""

import argparse
import base64
import hashlib
import inspect
import json
import math
import os
from pathlib import Path
import re
import sys
import time
import uuid

import requests

from prepare import encode

URL = "https://api.tokenfactory.nebius.com/sandboxes/v1/"
CACHE = Path(".sandbox.json")
ADAPTER = Path("adapter")
BASE_SHA = "f47f71177f32bcd101b7573ec9171e6a57f4f4d31148d38e382306f42996874b"
LIMITS = {"cpu": 4, "memory_mib": 8192}
ENV = {"PATH": "/usr/local/bin:/usr/bin:/bin", "HOME": "/root", "OMP_NUM_THREADS": "4",
       "OPENBLAS_NUM_THREADS": "1", "MKL_NUM_THREADS": "4", "PYTHONUNBUFFERED": "1"}

# Network access is needed only during this image build. Never pass the host
# environment or any credentials to the sandbox.
BUILD = """set -eu
export PIP_DISABLE_PIP_VERSION_CHECK=1
python3 -m pip install --no-cache-dir --only-binary=:all: --index-url https://download.pytorch.org/whl/cpu 'torch==2.16.0+cpu'
python3 -m pip install --no-cache-dir --only-binary=:all: transformers==5.27.1 peft==0.22.0 safetensors==0.8.0 accelerate==1.16.0
python3 - <<'SCRIPT'
import hashlib, shutil, urllib.request
from pathlib import Path
import torch, transformers, peft
base = "https://huggingface.co/Qwen/Qwen3-0.6B/resolve/c1899de289a04d12100db370d81485cdf75e47ca/"
root = Path("/opt/bcn/models/stock")
root.mkdir(parents=True, exist_ok=True)
for name in ("config.json", "generation_config.json", "tokenizer_config.json",
             "tokenizer.json", "vocab.json", "merges.txt", "model.safetensors"):
    with urllib.request.urlopen(base + name, timeout=150) as src, (root / name).open("wb") as dst:
        shutil.copyfileobj(src, dst, 2**20)
with (root / "model.safetensors").open("rb") as f:
    if hashlib.file_digest(f, "sha256").hexdigest() != "%s":
        raise ValueError("Base model checksum mismatch.")
SCRIPT
""" % BASE_SHA


def connect():
    key = os.environ.get("NEBIUS_API_KEY")
    project = os.environ.get("NEBIUS_AI_PROJECT")
    if not key or not project:
        raise ValueError("Set NEBIUS_API_KEY and NEBIUS_AI_PROJECT to use Sandboxes.")
    session = requests.Session()
    session.headers.update({"Authorization": "Bearer " + key, "Project": project})
    return session


def api(session, method, path, *, timeout=(10, 40), **kwargs):
    result = session.request(method, URL + path, timeout=timeout, allow_redirects=False, **kwargs)
    if not 200 <= result.status_code < 300:
        result.close()
        raise requests.HTTPError(f"Sandbox HTTP {result.status_code} for {method} {path}", response=result)
    return result


def launch(session, spec):
    result = api(session, "POST", "instances", json={**spec, "resources_limits": LIMITS, "env": ENV})
    return str(uuid.UUID(result.json()["uuid"]))


class MissingResource(RuntimeError):
    """Only a confirmed missing image or build is eligible for replacement."""


def lookup(session, resource, identifier):
    uid = str(uuid.UUID(identifier))
    route = f"inspect/{uid}/" if resource == "image" else f"operations/{uid}"
    try:
        return api(session, "GET", route).json()
    except requests.HTTPError as exc:
        if exc.response.status_code != 404:
            raise
        raise MissingResource(
            f"The cached {resource} is unavailable in this project. Check NEBIUS_AI_PROJECT. "
            "To start a paid replacement build, run "
            "uv run --env-file .env sandbox.py build --replace-missing --confirm-cost. "
            "Keep your local adapter/ directory."
        ) from None


def image_state(session):
    try:
        state = json.loads(CACHE.read_text())
    except FileNotFoundError:
        raise ValueError("No cached image. Build the sandbox image first. See README.md.") from None
    if state["project"] != session.headers["Project"]:
        raise ValueError("This image belongs to another project. Check NEBIUS_AI_PROJECT.")
    if "image" in state:
        image = lookup(session, "image", state["image"])
        if image.get("uuid") != state["image"]:
            raise ValueError("Unexpected image response. No new build started.")
    else:
        # A previous build may still be running. Do not replace it on a timeout.
        lookup(session, "build", state["build"])
    return state


def create_image(session):
    images = api(session, "GET", "images?limit=100").json()["images"]
    base = next((im for im in images if im.get("tag") == "python:3.12"
                 and not im.get("operation_uuid")), None)
    if not base:
        raise ValueError("Public python:3.12 image unavailable. Check the Sandbox image catalog.")
    op = launch(session, dict(image=base["uuid"], command="/bin/sh", args=["-c", BUILD],
                              disposable=False, timeout=900))
    print("Build operation", op, flush=True)
    state = {"project": session.headers["Project"], "build": op, "base": base["uuid"]}
    CACHE.write_text(json.dumps(state) + "\n")
    return state


def build(session, *, replace_missing=False):
    if CACHE.exists():
        try:
            state = image_state(session)
        except MissingResource:
            if not replace_missing:
                raise
            # Keep the old receipt out of Git and retain it if the new launch fails.
            archive = CACHE.parent / "runs" / f"previous-sandbox-{uuid.uuid4()}.json"
            archive.parent.mkdir(exist_ok=True)
            archive.write_bytes(CACHE.read_bytes())
            print("Previous receipt saved to", archive)
            state = create_image(session)
        if "image" in state:
            print("Using cached image", state["image"])
            return
    else:
        if replace_missing:
            raise ValueError("No saved receipt to replace. See README.md for the first build.")
        state = create_image(session)
    op = str(uuid.UUID(state["build"]))
    for _ in range(330):
        status = api(session, "GET", "operations/" + op).json()
        if status["status"] in ("FAILED", "SUCCESS", "CANCELLED"):
            break
        time.sleep(3)
    else:
        raise RuntimeError("Build pending. Run the same command to resume polling.")
    result = (status.get("metadata") or {}).get("result") or {}
    if status["status"] != "SUCCESS" or result.get("state", {}).get("exit_code") != 0:
        raise RuntimeError(f"Build failed. Check operation {op} before removing {CACHE} and retrying.")
    state["image"] = str(uuid.UUID(status["result_image_uuid"]))
    CACHE.write_text(json.dumps(state, indent=2) + "\n")
    print("Reusable image", state["image"])


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def verify_adapter(folder):
    meta = json.loads((folder / "provenance.json").read_text())
    if (not re.fullmatch(r"ftjob-[A-Za-z0-9_-]+", meta["job"])
            or type(meta["step"]) is not int or meta["step"] <= 0):
        raise ValueError("Invalid training receipt.")
    for filename, key in (("adapter_model.safetensors", "adapter"), ("adapter_config.json", "config")):
        if digest(folder / filename) != meta[key]:
            raise ValueError("Adapter checksum mismatch.")
    cfg = json.loads((folder / "adapter_config.json").read_text())
    if (cfg["base_model_name_or_path"], cfg["peft_type"], cfg["r"], cfg["lora_alpha"]) != (
            "Qwen/Qwen3-0.6B", "LORA", 64, 128):
        raise ValueError("Wrong base model or adapter configuration.")


def mounts(session):
    verify_adapter(ADAPTER)
    files = {}
    for name in ("adapter_config.json", "adapter_model.safetensors", "provenance.json"):
        path = ADAPTER / name
        sha = digest(path)
        try:
            file = api(session, "GET", "files/" + sha).json()
        except requests.HTTPError as exc:
            if exc.response.status_code != 404:
                raise
            with path.open("rb") as stream:
                file = api(session, "POST", "files", data=stream, timeout=(10, 220),
                           headers={"Content-Type": "application/octet-stream"}).json()
            print("Uploaded adapter file", name, file["uuid"], file=sys.stderr, flush=True)
        if file["sha256"] != sha or file["size"] != path.stat().st_size:
            raise ValueError("Uploaded file does not match the local export.")
        files["/opt/bcn/adapter/" + name] = {"uuid": str(uuid.UUID(file["uuid"])), "mode": "0644"}
    return files


def merge_adapter(model, folder, torch):
    from peft import LoraConfig, get_peft_model
    from safetensors.torch import load_file

    verify_adapter(folder)
    cfg = LoraConfig.from_pretrained(str(folder), local_files_only=True)
    tuned = get_peft_model(model, cfg)
    # The export and PEFT give the same LoRA matrices different name prefixes.
    def canonical(name):
        return name.removeprefix("base_model.model.").replace(".default.weight", ".weight")

    raw = load_file(str(folder / "adapter_model.safetensors"), device="cpu")
    source = {canonical(k): v for k, v in raw.items()}
    target = {canonical(k): v for k, v in tuned.named_parameters() if ".lora_" in k}
    if len(raw) != 392 or len(source) != 392 or source.keys() != target.keys():
        raise ValueError("Incomplete LoRA export.")
    with torch.no_grad():
        for name, param in target.items():
            value = source[name]
            if param.shape != value.shape or not torch.isfinite(value).all() or not value.count_nonzero():
                raise ValueError("Invalid LoRA tensor.")
            param.copy_(value)
    if "default" not in tuned.active_adapters:
        raise ValueError("Adapter unavailable.")
    return tuned.eval().merge_and_unload(safe_merge=True)


def guest(tuned):
    """This function runs in the guest. Send one JSON line per batch."""
    import sys
    import resource
    start = time.monotonic()
    pipe, sys.stdout = sys.stdout, sys.stderr

    def emit(**record):
        record["meter"] = dict(cpu_seconds=time.process_time(), wall_seconds=time.monotonic() - start,
                               peak_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)
        print(json.dumps(record, allow_nan=False), file=pipe, flush=True)

    os.environ.update(HF_HUB_OFFLINE="1", TOKENIZERS_PARALLELISM="false", HF_HUB_DISABLE_PROGRESS_BARS="1")
    import torch
    from transformers import AutoModelForCausalLM, AutoTokenizer

    folder = Path("/opt/bcn/models/stock")
    if digest(folder / "model.safetensors") != BASE_SHA:
        raise ValueError("Base weights mismatch.")
    tok = AutoTokenizer.from_pretrained(str(folder), local_files_only=True)
    if any(tok.encode(chr(i + 33), add_special_tokens=False) != [i] for i in range(32, 58)):
        raise ValueError("Unexpected label token IDs.")
    model = AutoModelForCausalLM.from_pretrained(
        str(folder), dtype=torch.bfloat16, attn_implementation="sdpa",
        local_files_only=True, trust_remote_code=False, use_safetensors=True).eval()
    if tuned:
        model = merge_adapter(model, Path("/opt/bcn/adapter"), torch)

    @torch.inference_mode()
    def classify(xs):
        ids = torch.tensor([encode(x) for x in xs], dtype=torch.long)
        scores = model(input_ids=ids, logits_to_keep=1, use_cache=False).logits[:, 0, 32:58]
        if not torch.isfinite(scores).all():
            raise ValueError("Invalid Qwen scores.")
        return [chr(65 + i) for i in scores.argmax(dim=1).tolist()]

    classify([[v] * 16 for v in (0, 7, 15)])
    emit(ready=True, tuned=tuned)
    for line in sys.stdin:
        req = json.loads(line)
        rows = req["rows"]
        out = []
        for i in range(0, len(rows), 32):
            out.extend(classify([r["x"] for r in rows[i:i + 32]]))
        emit(req=req["req"], predictions=dict(zip((r["id"] for r in rows), out, strict=True)))


def program(tuned):
    # Transfer only the inference code. Training files, labels and API keys stay off the VM.
    funcs = (encode, digest, verify_adapter, merge_adapter, guest)
    return ("import json, hashlib, re, time, os\nfrom pathlib import Path\n"
            + f"BASE_SHA = {BASE_SHA!r}\n"
            + "\n".join(inspect.getsource(f) for f in funcs)
            + f"\nguest({bool(tuned)!r})\n")


def messages(session, path):
    """Read stdout, including split records, without resubmitting a request."""
    partial = b""
    cursor = -1
    for attempt in range(5):
        query = "?follow=1" + (f"&since={cursor}" if cursor >= 0 else "")
        try:
            with api(session, "GET", path + "/events" + query, stream=True, timeout=(10, 95)) as stream:
                for line in stream.iter_lines(chunk_size=1):
                    if line == b"event: sse_error":
                        break
                    if not line.startswith(b"data:"):
                        continue
                    event = json.loads(line[5:])
                    if event["id"] <= cursor:
                        continue
                    cursor = event["id"]
                    if event.get("spid") != 1:
                        continue
                    if event["type"] == "exit":
                        raise RuntimeError(f"Sandbox stopped. Check {path} in Token Factory.")
                    if event["type"] != "stdout":
                        continue
                    data = event["data"]
                    value = data["value"]
                    partial += base64.b64decode(value) if data.get("encoding") == "base64" else value.encode()
                    while b"\n" in partial:
                        raw, partial = partial.split(b"\n", 1)
                        yield json.loads(raw)
        except requests.HTTPError as exc:
            if exc.response.status_code not in (410, 425, 502, 503, 504):
                raise
        except requests.RequestException:
            pass
        time.sleep(.25 * (attempt + 1))
    raise RuntimeError(f"Lost the result stream for {path}.")


class Reader:
    """Keep one network-disabled CPU sandbox warm for the context lifetime."""

    def __init__(self, tuned=False):
        self.tuned = tuned
        self.operation = None

    def __enter__(self):
        self.session = connect()
        self.last = {}
        self.sequence = 0
        try:
            state = image_state(self.session)
            if "image" not in state:
                raise ValueError("Incomplete build. Run sandbox.py build --confirm-cost to resume polling.")
            spec = dict(image=str(uuid.UUID(state["image"])), command="/usr/local/bin/python3",
                        args=["-u", "-B", "-c", program(self.tuned)], networking={"enabled": False},
                        stdin={"value": "", "close": False}, disposable=True, timeout=1800)
            if self.tuned:
                spec["files"] = mounts(self.session)
            self.operation = launch(self.session, spec)
            self.path = "operations/" + self.operation
            self.events = messages(self.session, self.path)
            ready = self.receive()
            if ready.get("ready") is not True or ready.get("tuned") is not self.tuned:
                raise RuntimeError("Unexpected sandbox greeting.")
            return self
        except BaseException:
            self.close()
            raise

    def receive(self):
        answer = next(self.events)
        meter = answer["meter"]
        for key in ("cpu_seconds", "wall_seconds", "peak_kib"):
            value = meter[key]
            if type(value) not in (float, int) or not math.isfinite(value) or value < self.last.get(key, 0):
                raise ValueError("Invalid sandbox meter.")
        self.last = meter
        return answer

    def send(self, text, close=False):
        api(self.session, "POST", self.path + "/subprocesses/1/stdin",
            json={"value": text, "close": close, "encoding": "ascii"}, timeout=(5, 20))

    def predict(self, rows):
        if not isinstance(rows, list) or not 1 <= len(rows) <= 160:
            raise ValueError("Use 1 to 160 scans.")
        seen = set()
        for row in rows:
            if not isinstance(row, dict) or set(row) != {"id", "x"} or not isinstance(row["x"], list):
                raise ValueError("Expected only id and x.")
            key = row["id"]
            if not isinstance(key, str) or not 1 <= len(key) <= 128 or key in seen:
                raise ValueError("Invalid or duplicate scan ID.")
            seen.add(key)
            encode(row["x"])
        self.sequence += 1
        self.send(json.dumps({"rows": rows, "req": self.sequence}) + "\n")
        reply = self.receive()
        predictions = reply["predictions"]
        if (reply["req"] != self.sequence or not isinstance(predictions, dict) or set(predictions) != seen
                or any(not isinstance(x, str) or not re.fullmatch("[A-Z]", x) for x in predictions.values())):
            raise ValueError("Invalid response from Qwen.")
        return reply

    def close(self):
        try:
            if self.operation:
                self.events.close()
                try:
                    self.send("", close=True)
                except requests.RequestException:
                    try:
                        api(self.session, "DELETE", self.path, timeout=(4, 5))
                    except requests.RequestException:
                        print("Check operation", self.operation, "in Token Factory.")
                self.operation = None
        finally:
            self.session.close()

    def __exit__(self, *args):
        self.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["build", "check"])
    parser.add_argument("--replace-missing", action="store_true",
                        help="Allow a replacement only when the cached resource returns HTTP 404.")
    parser.add_argument("--confirm-cost", action="store_true", help="Allow a billable image build.")
    args = parser.parse_args()
    if args.action == "check" and (args.confirm_cost or args.replace_missing):
        parser.error("The check command takes no build flags.")
    if args.action == "build" and not args.confirm_cost:
        parser.error("Add --confirm-cost to build a persistent image in your project.")
    try:
        with connect() as session:
            if args.action == "check":
                if "image" not in image_state(session):
                    raise ValueError("Incomplete build. Run sandbox.py build --confirm-cost to resume polling.")
                print("Cached image available in the selected project.")
            else:
                build(session, replace_missing=args.replace_missing)
    except requests.HTTPError as exc:
        parser.error(f"Sandbox HTTP {exc.response.status_code}. Check your credentials, project and quota.")
    except requests.RequestException:
        parser.error("Sandbox request failed. Check the operation before retrying.")
    except (ValueError, RuntimeError, OSError, KeyError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
