# Compare models on your own PDF fields

Use this test when you can write down the exact answer you need, such as an invoice ID and amount due. Follow the [recipe setup](../README.md) and run these commands from `evaluations/benchmark-vision-models/`. Coding agents should use the [agent guide](../AGENTS.md).

## Check the scoring offline

```sh
python custom/run.py --demo
python -m unittest discover -s custom
```

The demo uses three [synthetic invoices](examples.jsonl) and two sets of canned replies. Both confuse one subtotal with the amount due. The first also stops halfway through another answer. All rates, token counts and timings below are illustrative. No key or network access is needed.

| Fixture | Correct fields | Passing cases | Median seconds | USD | USD per pass |
| --- | ---: | ---: | ---: | ---: | ---: |
| offline-fixture | 5/9 | 1/3 | 0.5 | 0.00024 | 0.00024 |
| offline-fixture-b | 8/9 | 2/3 | 0.8 | 0.00042 | 0.00021 |

The second fixture costs more in total. Because it passes twice as many cases, each passing case costs less.

## Label a page

Put a PDF you have permission to process in `private/sample.pdf`. Render one page locally. Page numbers start at 1.

```sh
python custom/render_page.py private/sample.pdf --page 1 --output private/pages/sample-1.png
```

Rendering uses 300 dpi RGB, with Lanczos downsampling above 4.1 megapixels. The helper refuses to overwrite existing files. Inspect the PNG and create `private/cases.jsonl` with one JSON object per line. Replace the example labels with the values you see.

```jsonl
{"id":"case-1","image":"pages/sample-1.png","expected":{"invoice_id":"00421","currency":"GBP","total":"19.20"}}
```

- Use a unique ID and the same fields in every case. Strings preserve leading zeros and trailing decimal places. Use JSON `null` for a field you verified was absent.
- Each case takes either a PNG or JPEG path relative to the cases file, or a `text` string in place of `image`. All selected cases are loaded into memory.
- To define ambiguous fields, put instructions such as “Extract the final amount due after tax, without a currency symbol” in `private/task.txt` and add `--prompt private/task.txt`. Keep the same prompt across models.
- Reserve unseen documents for the final comparison. Split by template or customer if pages share a layout.

## Preview a pilot

Choose two vision endpoints available to your Nebius Token Factory account using the [recipe guide](../README.md). Load your key as described in the recipe. The following command checks access and saves public list prices. It makes no inference requests.

```sh
uv run --locked --env-file .env python models.py --vision --account --model '<model-id-a>' --model '<model-id-b>' \
  --save-prices private/prices.json
```

You can also supply your own rates in `private/prices.json`. Use exact endpoint IDs and numeric USD rates per million tokens. These placeholders and rates only illustrate the format.

```json
{
  "<model-id-a>": {"input": 0.5, "output": 1.5},
  "<model-id-b>": {"input": 1, "output": 2, "cached_input": 0.25}
}
```

Run the preview with the same IDs. The preview validates the selected inputs and prices offline.

```sh
python custom/run.py --cases private/cases.jsonl --limit 1 \
  --model '<model-id-a>' --model '<model-id-b>' --prices private/prices.json
```

One page across two models means two calls and up to 2,048 completion tokens. Input tokens, including the image, cost extra. After reviewing the data and budget, replace `python` with `uv run --locked --env-file .env python` and append **`--execute`** to send paid requests. Only the selected image or text, instructions, field names and inference settings go to the chat API. Keep keys, labels and identifying details out of the prompt.

The runner makes one sequential attempt per case and model with temperature 0, `--max-tokens 1024` and `--timeout 90` seconds per socket operation. It never retries. HTTP 400, 401, 402, 403 and 404 stop the run. Removing `--limit` includes every row, even a previously billed pilot case.

## Read the results

- A whole case passes when the reply finishes and contains one JSON object with exactly the expected keys and values. An extra key fails the case. Matching fields still earn credit. A missing key fails even when the expected value is null. Duplicate keys, invalid JSON, truncation and request failures earn zero field credit.
- Median request time includes failed attempts. Estimated spend includes all attempts. Divide that spend by passing cases for USD per pass. With no passes, that metric is undefined.
- Missing prices or incomplete input and output usage for even one attempt make that model's cost unknown (`n/a` in the console, `null` in JSON). Reported cached tokens use `cached_input` when supplied. Remaining input tokens use the regular input rate. Actual charges may vary.

Each demo or execution creates a local folder under `runs/`. Inspect `summary.json` for field percentages, failure counts and cost, and `scores.json` for individual matches. **Keep the folder private.** The plan records the prompt, rates, settings, IDs and dataset hash in `plan.json`. The file `replies.jsonl` contains expected answers, model replies, timing and usage.

To test a different parser, edit `parse()` in [run.py](run.py) and replay the saved replies offline. Substitute the printed run folder. This writes a new `rescore-*` subfolder and preserves the original scores.

```sh
python custom/run.py --rescore 'runs/<run-id>'
```

Remove generated run folders and local page images when you finish. Keep your original documents and labels separate from files you share.
