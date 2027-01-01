# Check a batch for missing results after the terminal closes

You sent three requests to Nebius Token Factory. You downloaded three results. Can you join the files?

Look at the IDs in [the requests](batch_input.jsonl) and [the results](batch_output.jsonl). The last two results both belong to `request-1`. There is no result for `request-2`. Counting lines misses both problems.

Setting this up with a coding agent? Point it at [AGENTS.md](AGENTS.md).

## What you will build

Run a local check after the download step in [the batch notebook](../../batch.ipynb). Stream both JSONL files, compare their `custom_id` sets and check the bytes against the original SHA-256 digests. A [First Worker](https://github.com/primitivesystemsdev/examples/tree/d6792760e793f501df1308aeb52fcff98572853e/examples/first-worker-package) job lets you save the check now and pick it up in another process later. The queue stores the digests and the counts. The rows stay in the two files.

For a quick check in a notebook you can compare IDs directly. Use a saved job when scanning the files should outlive the submitting process.

## Requirements

Use Node.js 24.24+ on 24.x or 26.15.1+ on 26.x with npm 11, on one machine with private persistent storage. The included files are synthetic extracts, for local use only. This recipe makes no inference calls and needs no model, endpoint, account, API key or `.env`. Setup may download and run a pinned CLI from npm. The worker uses Node built-ins and runs offline.

## Setup

Run the commands from this directory. If you've already tried saving the check, keep the same directory and skip to [recovery](#recover-and-finish). Otherwise start from a clean copy.

```sh
node --test coverage.test.mjs
npm exec --cache=./.npm-cache --workspaces=false --ignore-scripts --yes --package=@primitivesystemsdev/first-worker@0.90.0 -- primitive-first-worker --init --from './coverage.mjs#checkCoverage'
```

The second command creates `first-job/` and uses `.npm-cache/` for the download. Skip the generator's generic demo commands. Review [the calculation](coverage.mjs) and the path and digest in `first-job/job.json` before importing it.

## Run

```sh
node first-job/worker.mjs check-module
```

Expect `{"status":"loaded"}`. Save one check using the [two file digests](manifest.json).

```sh
node first-job/worker.mjs request batch-1 --input-file manifest.json
```

Expect `pending`. You can close this terminal. No background process needs to stay open.

### Recover and finish

Back in the same directory, even if you missed the save reply, check the original request.

```sh
node first-job/worker.mjs confirm batch-1 --input-file manifest.json
```

If it says `succeeded`, skip to the result. If you get `conflict`, an error or no clear status, stop and check the original directory, code and manifest. Never submit again to find out.

If it says `pending` and no worker is active, finish that request in a new process.

```sh
node first-job/worker.mjs work-checked batch-1 --input-file manifest.json
```

Once the check succeeds, read its saved result.

```sh
node first-job/worker.mjs result-checked batch-1 --input-file manifest.json
```

```json
{"inputRows":3,"outputRows":3,"duplicateInputRows":0,"duplicateOutputRows":1,"missingIds":1,"unexpectedIds":0,"coverageComplete":false}
```

The job succeeded. The two files **fail** the coverage check. Keep the affected rows out of training data and investigate the missing and repeated IDs. Even with complete coverage, join by `custom_id`, never by row number. Check response status and errors separately.

## Validate

`node --test coverage.test.mjs` exercises reordered responses, duplicates, missing IDs, malformed data and changed files in temporary folders. It needs no npm setup. The walkthrough checks recovery from a second process. Neither test contacts Token Factory.

## Limitations and cleanup

- The checker accepts one input file and one output file. A row with an error still counts toward ID coverage. A separate error file is outside this comparison. A missing ID alone doesn't tell you to resubmit a request.
- Each nonblank line must be a UTF-8 JSON object with a nonblank string `custom_id`. IDs are compared exactly. Each file can have up to 100,000 records and 16 MiB of distinct ID text. Each physical line is limited to 1 MiB excluding the newline byte.
- For your own completed download, use a fresh private directory outside Git. Copy the calculation, keep the filenames and set both fields in a new manifest to the matching file digests. Freeze both files before saving the job. You can get the digests on macOS with `shasum -a 256 batch_input.jsonl batch_output.jsonl`. An edit after submission must not silently change a report.
- There is one local worker and no scheduler. If the worker stops during the scan, confirm the request and check that the worker has exited. A pending scan starts from the beginning. The original files are still needed.
- After a successful **synthetic** trial, remove only the `first-job/` and `.npm-cache/` directories created here if you no longer need the saved request. Keep them if the outcome is unclear.

## Source and license

This recipe uses the [cookbook license](../../LICENSE). Primitive Systems publishes the [MIT-licensed generator](https://github.com/primitivesystemsdev/examples/blob/d6792760e793f501df1308aeb52fcff98572853e/LICENSE). Version 0.90.0 generates the local worker with its own license. The example does not redistribute the generated files.
