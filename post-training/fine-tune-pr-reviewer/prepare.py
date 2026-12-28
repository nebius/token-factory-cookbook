# /// script
# requires-python = ">=3.11"
# dependencies = ["transformers==5.27.1", "jinja2>=3.1.6,<4"]
# ///
"""Build reproducible, answer-masked examples for a single-argument reviewer."""

import hashlib
import json
from pathlib import Path
import tempfile
import urllib.request

from cases import MODEL, REV
from field_checks import field_dataset

TOKENIZER = {
    "config.json": "1ddb5b89ebc90dcb417a45c213d818577e65976454d29385c8f6140771d95197",
    "tokenizer.json": "aeb13307a71acd8fe81861d94ad54ab689df773318809eed3cbe794b4492dae4",
    "tokenizer_config.json": "d5d09f07b48c3086c508b30d1c9114bd1189145b74e982a265350c923acd8101",
}
ROWS = {"train": 3456, "validation": 480}
DIGESTS = {
    "train.jsonl": "e644f3f99506c99be6c029106a54978ecf7fe25c212b2537baf344465a11ce06",
    "validation.jsonl": "8ffb747929ea671a8fc21f0cadfd8b12f8e7954c832bd18ea5d75becf98123e1",
}


def tokenizer(folder):
    """Download only the three tokenizer assets from a pinned public revision."""
    from transformers import AutoTokenizer

    for name, expected in TOKENIZER.items():
        url = f"https://huggingface.co/{MODEL}/resolve/{REV}/{name}"
        with urllib.request.urlopen(url, timeout=90) as response:
            raw = response.read()
        if hashlib.sha256(raw).hexdigest() != expected:
            raise ValueError(f"Unexpected tokenizer file {name}.")
        (folder / name).write_bytes(raw)
    return AutoTokenizer.from_pretrained(folder, local_files_only=True, trust_remote_code=False)


def training_row(tok, prompt, answer):
    """Train on the A, B or E decision only, with the same prefix as inference."""
    prefix = tok.apply_chat_template(
        [{"role": "user", "content": prompt}],
        tokenize=True,
        add_generation_prompt=True,
        enable_thinking=False,
    )
    ids = prefix if isinstance(prefix, list) else prefix["input_ids"]
    label = tok.encode(answer, add_special_tokens=False)
    if answer not in ("A", "B", "E") or label != [ord(answer) - 33] or not 0 < len(ids) < 1500:
        raise ValueError("Unexpected tokenization or decision.")
    return {"input_ids": ids + label, "labels": [-100] * len(ids) + label,
            "attention_mask": [1] * (len(ids) + 1)}


def prepare():
    dest = Path("data")
    dest.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest) as tmp:
        stage = Path(tmp)
        tok = tokenizer(stage)
        for split, count in ROWS.items():
            pairs = field_dataset("valid" if split == "validation" else split)
            if len(pairs) != count:
                raise ValueError(f"Unexpected {split} size.")
            path = stage / (split + ".jsonl")
            with path.open("w", encoding="utf-8", newline="\n") as output:
                for prompt, answer in pairs:
                    example = training_row(tok, prompt, answer)
                    output.write(json.dumps(example, separators=(",", ":")) + "\n")
            if hashlib.sha256(path.read_bytes()).hexdigest() != DIGESTS[path.name]:
                raise ValueError(f"Unexpected {path.name} checksum. No files replaced.")
        for name in DIGESTS:
            (stage / name).replace(dest / name)


if __name__ == "__main__":
    prepare()
    print("Verified 3,456 training and 480 validation examples. Only the decision token receives loss.")
