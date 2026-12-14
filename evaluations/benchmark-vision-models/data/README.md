# What the recorded scores measure

Tony Kipkemboi compared 11 Nebius Token Factory endpoints serving 10 open-weight models in December 2026. The two DeepSeek endpoints serve the same model. This sample is independent of the [official LlamaIndex leaderboard](https://www.parsebench.ai/).

- [study.json](study.json) pins the dataset revision, page IDs, source paths, prompts, hashes and image sizes. It contains no page images or expected field values.
- [recorded.csv](recorded.csv) stores the status, score, available output digest, elapsed time in seconds and estimated USD per endpoint and page. It omits the transcriptions.
- [overview.csv](overview.csv) holds the original aggregate scores. The [runner](../bench.py) recomputes the six capability scores and overall score and checks them against these values.

## Sample and requests

We excluded six pilot pages and 21 image-only layout cases from [ParseBench 2](https://huggingface.co/datasets/llamaindex/ParseBench-2/tree/66b3830444683607d68ac247b4b0295e101dcc4c). Within each of the 13 subsets we sorted PDF paths by the SHA-256 digest of `20261214:<subset>/<filename>.pdf` and selected the first five. Some pages share a source document. Use the manifest for the exact selection.

We rendered each page in RGB at 300 dpi, downsampled with Lanczos above 4.1 megapixels and sent a PNG to chat completions. The input excludes the PDF text layer. The prompt asks for Markdown with HTML tables on 60 pages. The five layout pages use a separate prompt requesting labeled blocks and bounding boxes on a 0–1000 scale.

The study used temperature 0, endpoint-default reasoning, up to 12,288 completion tokens including reasoning and a 290-second socket timeout. Higher token budgets, reasoning experiments and alternate parsers are excluded. Recorded timings came from concurrent workers. The Cookbook runner issues requests sequentially without automatic retries. Report live results separately. Treat historical price estimates as a snapshot. If any attempt lacks a cost, the endpoint's total is unknown.

## Scoring

The [adapter](../metric.py) uses `parse-bench==2.2.4`. Page scores are percentages rounded to two decimals. Of the 715 attempts, 637 finished, 74 reached the output limit, three failed and one returned empty text. Those 78 have a blank score. They stay in the denominator and earn zero credit. A completed answer can also score zero. If the scorer itself fails, the run stops for inspection.

Each capability contributes one sixth of the overall score. We apply the [ParseBench 2 weights](https://github.com/run-llama/ParseBench/blob/c343c2e2cddd4226c9093053a9070a44cdc213ca/README.md#L44-L55) to the mean page credits within each subset.

| Capability | Weights |
| --- | --- |
| Text | All from text pages |
| Formatting | 75% formatting on text pages, 12.5% headings, 6.25% strikeout and 6.25% underline |
| Tables | 50% general tables, 12.5% each for complex headers, financial, insurance filing and dense tables |
| Charts | All from charts |
| Layout | All from visual grounding |
| Forms | 87.5% forms and 12.5% fillable forms |

## Attribution

The prompts and scoring conventions come from [LlamaIndex ParseBench](https://github.com/run-llama/ParseBench/tree/c343c2e2cddd4226c9093053a9070a44cdc213ca), distributed under [Apache 2.0](LICENSE). The prompts are packaged as JSON, with a separate adapter for the hosted responses. The [dataset's copyright statement](https://huggingface.co/datasets/llamaindex/ParseBench-2#copyright-statement) applies to the source material. The recipe downloads references to an ignored local cache only when requested.

The [original study](https://github.com/tonykipkemboi/token-factory-parsebench/tree/657f191ac31a7fb76a8a1e8de3b6f8bb0641b91d) supplied the scores, renderer, catalog helper and custom evaluation. The Cookbook version separates the numeric data from the web app, adds local price files and tests, and uses explicit opt-in for new requests.
