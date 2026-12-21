"""Download the pinned sample on demand. Nothing here needs a Token Factory key."""

import base64
import json
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path
from urllib.parse import quote
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
RUNS = ROOT / "runs" / "parsebench"
CACHE = RUNS / "_reference"
STUDY = json.loads((DATA / "study.json").read_bytes())
REV = STUDY["revision"]
BASE = f"https://huggingface.co/datasets/llamaindex/ParseBench-2/resolve/{REV}/"
PAGES = STUDY["pages"]
PROMPTS = STUDY["prompts"]
LIMIT = 12288


def verify(data, expected, name):
    if sha256(data).hexdigest() != expected:
        raise ValueError(
            f"Hash mismatch for {name}. Check versions and remove the damaged file before preparing again."
        )
    return data


def references(slug, download=False):
    page = PAGES[slug]
    url = BASE + page["subset"] + "/" + quote(page["source_id"], safe="")
    for ext in ("pdf", "test.json", "md"):
        if ext not in page["hashes"]:
            continue
        target = CACHE / f"{slug}.{ext}"
        expected = page["hashes"][ext]
        if target.exists():
            verify(target.read_bytes(), expected, target.name)
        elif download:
            with urlopen(url + "." + ext, timeout=90) as response:
                data = verify(response.read(), expected, target.name)
            with target.open("xb") as stream:
                stream.write(data)
        else:
            raise ValueError(f"Missing {target.name}. Run prepare --page {slug} first.")


def image(slug):
    path = CACHE / f"{slug}.png"
    return verify(path.read_bytes(), PAGES[slug]["hashes"]["image"], path.name)


def prepare(pages):
    from custom.render_page import render

    CACHE.mkdir(parents=True, exist_ok=True, mode=0o700)
    with ThreadPoolExecutor(4) as pool:
        list(pool.map(lambda slug: references(slug, download=True), pages))
    # PyMuPDF needs serial rendering, even if downloads run concurrently.
    for slug in pages:
        png = CACHE / f"{slug}.png"
        if not png.exists():
            render(CACHE / f"{slug}.pdf", 1, png)
        image(slug)
    print(f"Verified references and rendered images for {len(pages)} page(s).")


def request(model, slug):
    prompt = PROMPTS[int(PAGES[slug]["subset"] == "layout")]
    uri = "data:image/png;base64," + base64.b64encode(image(slug)).decode()
    return {
        "model": model,
        "temperature": 0,
        "max_tokens": LIMIT,
        "messages": [
            {"role": "system", "content": prompt["SYSTEM_PROMPT"]},
            {
                "role": "user",
                "content": [
                    {"type": "image_url", "image_url": {"url": uri}},
                    {"type": "text", "text": prompt["USER_PROMPT"]},
                ],
            },
        ],
    }
