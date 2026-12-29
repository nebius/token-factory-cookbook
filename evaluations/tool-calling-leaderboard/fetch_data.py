"""Download the dataset files into data/raw.

    uv run fetch_data.py
"""

import httpx

from common import DATASET_FILES, DATASET_ID, DATASET_REVISION, RAW

RAW.mkdir(parents=True, exist_ok=True)
for name in DATASET_FILES:
    target = RAW / name
    if target.exists():
        continue
    url = f"https://huggingface.co/datasets/{DATASET_ID}/resolve/{DATASET_REVISION}/{name}"
    with httpx.stream("GET", url, follow_redirects=True, timeout=120) as response:
        response.raise_for_status()
        with target.open("wb") as handle:
            for chunk in response.iter_bytes():
                handle.write(chunk)
    print(f"saved data/raw/{name}")
