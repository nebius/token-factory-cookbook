"""Shared pieces: paths, the system prompt, dataset loading and the client."""

from __future__ import annotations

import json
import os
from datetime import datetime
from pathlib import Path

import pyarrow.parquet as pq
from dotenv import load_dotenv
from openai import AsyncOpenAI

ROOT = Path(__file__).parent
RAW = ROOT / "data" / "raw"
DATASET_ID = "LiquidAI/phone-assistant-tools"
# The commit the recorded results were scored on. Set DATASET_REVISION=main for the newest.
DATASET_REVISION = os.environ.get("DATASET_REVISION") or "02100f57ab94eda248909b83a79e9d46a590d038"
DATASET_FILES = ["tools.json", "scoring.json", "test.parquet", "test_unseen.parquet"]

DEFAULT_BASE_URL = "https://api.tokenfactory.nebius.com/v1/"

SYSTEM_PROMPT = """You are the assistant on the user's phone and you can call the phone's tools.
It is {weekday}, {date} {time} in {timezone}. The user's locale is {locale}.

How to respond:
- Call every tool the request needs. Take argument values from the request and the date and time above. Include an optional argument only if the user stated it. Never make up a value.
- Work out relative dates and times ("tomorrow", "next Friday", "in 20 minutes") from the date and time above. Times are local. Use the formats in the tool descriptions: YYYY-MM-DDTHH:MM:SS, YYYY-MM-DD, HH:MM.
- If a tool is needed but a required detail is missing, ask one short question and do not call a tool.
- Answer small talk and general-knowledge questions directly, with no tool.
- If no tool can do what is asked, say so briefly and do not call a different tool. If only part of the request is possible, do that part and say what you could not do.
- Argument names and fixed choices are in English. Keep free text such as messages, notes and search queries in the user's language."""


def load_env() -> None:
    """Load .env from this folder. Variables already set in the shell win."""
    load_dotenv(ROOT / ".env")


def client() -> AsyncOpenAI:
    load_env()
    return AsyncOpenAI(
        base_url=os.environ.get("NEBIUS_BASE_URL") or DEFAULT_BASE_URL,
        api_key=os.environ["NEBIUS_API_KEY"],
        max_retries=0,
    )


def load_tools() -> list[dict]:
    return json.loads((RAW / "tools.json").read_text())


def load_split(split: str) -> list[dict]:
    rows = pq.read_table(RAW / f"{split}.parquet").to_pylist()
    for row in rows:
        row["gold"] = json.loads(row["calls"])
    return rows


def system_prompt(context: dict) -> str:
    now = datetime.fromisoformat(context["datetime"])
    return SYSTEM_PROMPT.format(
        weekday=now.strftime("%A"),
        date=now.strftime("%Y-%m-%d"),
        time=now.strftime("%H:%M"),
        timezone=context["timezone"],
        locale=context["locale"],
    )


def request_messages(row: dict) -> list[dict]:
    return [
        {"role": "system", "content": system_prompt(row["context"])},
        {"role": "user", "content": row["request"]},
    ]
