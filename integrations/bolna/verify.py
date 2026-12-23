# /// script
# requires-python = ">=3.9"
# dependencies = []
# ///
"""Verify a streamed shop answer directly on Nebius Token Factory."""
import json
import os
from pathlib import Path
import re
import sys
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

BASE = "https://api.tokenfactory.nebius.com/v1"
MODEL = "deepseek-ai/DeepSeek-V4.1-Flash-1017-fast"
QUESTION = "Are you open on Sunday?"


def request_body():
    prompt = Path(__file__).with_name("shop.txt").read_text(encoding="utf-8").strip()
    return {
        "model": MODEL,
        "stream": True,
        "temperature": 0.1,
        "max_tokens": 512,
        "messages": [
            {"role": "system", "content": prompt},
            {"role": "user", "content": QUESTION},
        ],
    }


def answer(lines):
    parts = []
    for line in lines:
        if not line.startswith(b"data:"):
            continue
        data = line[5:].strip()
        if data == b"[DONE]":
            text = "".join(parts).strip()
            if not text:
                raise ValueError("No spoken answer returned")
            return text
        event = json.loads(data)
        if "error" in event:
            raise ValueError("Provider returned a stream error")
        for choice in event.get("choices", []):
            if choice.get("finish_reason") == "length":
                raise ValueError("Truncated response")
            parts.append(choice["delta"].get("content") or "")
    raise ValueError("Incomplete stream")


def verify(key):
    headers = {"Authorization": "Bearer " + key, "Content-Type": "application/json"}
    with urlopen(Request(BASE + "/models", headers=headers), timeout=30) as response:
        if MODEL not in {item["id"] for item in json.load(response)["data"]}:
            raise ValueError("Model absent from catalog. Check the ID before retrying.")
    request = Request(BASE + "/chat/completions", headers=headers,
                      data=json.dumps(request_body()).encode())
    with urlopen(request, timeout=30) as response:
        reply = answer(response)
    print(QUESTION)
    print(reply)
    if not re.search(r"\bclosed\b", reply, re.I) or len(reply.split()) > 20:
        raise ValueError("Review the reply. Expected a short answer containing 'closed'.")


if __name__ == "__main__":
    key = os.getenv("NEBIUS_API_KEY")
    if not key:
        sys.exit("Set NEBIUS_API_KEY before running the live check.")
    try:
        verify(key)
    except HTTPError as exc:
        sys.exit(f"Token Factory HTTP {exc.code}. Check the key, quota and model ID.")
    except (URLError, TimeoutError, ValueError, KeyError) as exc:
        sys.exit(f"Verification failed: {exc}")
