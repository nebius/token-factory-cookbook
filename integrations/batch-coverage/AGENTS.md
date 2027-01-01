# Check a downloaded batch with a local worker

For a coding agent setting up the [batch coverage recipe](README.md). The goal is to recover one saved check and show that three results can still leave a request missing.

## Rules

- Run the commands from this recipe folder. Use only the supplied synthetic files. Never open or print `.env`. No key, model, API, account or paid run is involved.
- Check for `first-job/` before setup. If it exists or a save may already have happened, skip to step 4 in the original folder. If you can't identify that folder, stop. Never clear a queue to start over.
- **Ask the user** before installing missing tools, using their own data or changing anything outside this folder.

## Steps

1. Check `node --version` and `npm --version`. Use Node 24.24+ on 24.x or 26.15.1+ on 26.x with npm 11. Run the local tests. Expect eight passes.

   ```sh
   node --test coverage.test.mjs
   ```

2. For a fresh trial, generate a worker. npm may download and run the pinned CLI without a prompt. Use only this command. Skip the generator's generic demo.

   ```sh
   npm exec --cache=./.npm-cache --workspaces=false --ignore-scripts --yes --package=@primitivesystemsdev/first-worker@0.90.0 -- primitive-first-worker --init --from './coverage.mjs#checkCoverage'
   ```

   Review `coverage.mjs` and `first-job/job.json`. Expect `./coverage.mjs#checkCoverage` and the file's SHA-256. The following command loads the module. Stop unless it prints `{"status":"loaded"}`.

   ```sh
   node first-job/worker.mjs check-module
   ```

3. Save the check **once**. The expected status is `pending`. If the reply is missing, continue to the read-only check.

   ```sh
   node first-job/worker.mjs request batch-1 --input-file manifest.json
   ```

4. In a new process, check the request in the same directory.

   ```sh
   node first-job/worker.mjs confirm batch-1 --input-file manifest.json
   ```

   If `succeeded`, skip to step 6. Only go to step 5 for `pending` with no active worker. Stop on any other outcome.

5. Run the worker once. Expect `succeeded`. If interrupted, go back to step 4 after confirming it has exited.

   ```sh
   node first-job/worker.mjs work-checked batch-1 --input-file manifest.json
   ```

6. Read the saved counts.

   ```sh
   node first-job/worker.mjs result-checked batch-1 --input-file manifest.json
   ```

   Expect this result. Compare the fields, ignoring whitespace and key order.

   ```json
   {"inputRows":3,"outputRows":3,"duplicateInputRows":0,"duplicateOutputRows":1,"missingIds":1,"unexpectedIds":0,"coverageComplete":false}
   ```

## If it fails

| Output | Next step |
| --- | --- |
| Missing module or npm download failure | Stop and report the setup step that failed. Don't submit a check. |
| A conflict, missing request or digest mismatch | Keep the queue and both files. Check the original folder, revision and manifest. Stop before any changes. |
| A different result | Report the discrepancy without printing batch rows or submitting anything. |

## Hand back to the user

Explain that the scan completed but one response ID is duplicated and one is missing. Stop before joining rows or sending requests. Give the step 6 command for reading the result again. Report that no live API was tested. After the synthetic trial, the user can remove the newly created `first-job/` and `.npm-cache/` if they no longer need the receipt.
