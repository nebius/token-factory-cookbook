import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { copyFile, mkdir, mkdtemp, rm, writeFile } from 'node:fs/promises';
import { join } from 'node:path';
import test from 'node:test';
import { pathToFileURL } from 'node:url';

function sha256(data) {
  return createHash('sha256').update(data).digest('hex');
}

function row(id) {
  return JSON.stringify({ custom_id: id });
}

// Each test gets its own module and files. Leave the recipe and working directory alone.
async function fixture(t) {
  const dir = await mkdtemp(new URL('.coverage-test-', import.meta.url));
  t.after(() => rm(dir, { recursive: true, force: true }));
  const modulePath = join(dir, 'coverage.mjs');
  await copyFile(new URL('./coverage.mjs', import.meta.url), modulePath);
  const { checkCoverage } = await import(pathToFileURL(modulePath));
  const input = join(dir, 'batch_input.jsonl');
  const output = join(dir, 'batch_output.jsonl');
  return {
    input,
    checkCoverage,
    async run(requests, responses = '', digests = {}) {
      await writeFile(input, requests);
      await writeFile(output, responses);
      return checkCoverage({
        inputSha256: sha256(requests),
        outputSha256: sha256(responses),
        ...digests,
      });
    },
  };
}

test('unordered IDs match across chunks, blank lines and CRLF even for error responses', async t => {
  const { run } = await fixture(t);
  const id = 'x'.repeat(65536 - '{"custom_id":"'.length - 1) + '🐋';
  const requests = `${row(id)}\r\n \t\r\n${row('b')}`;
  const responses = `{"custom_id":"b","error":"failed"}\n${row(id)}\n`;
  const result = await run(requests, responses, { inputSha256: sha256(requests).toUpperCase() });
  assert.deepEqual(result, {
    inputRows: 2, outputRows: 2, duplicateInputRows: 0, duplicateOutputRows: 0,
    missingIds: 0, unexpectedIds: 0, coverageComplete: true,
  });
});

test('equal row counts can hide repeated, missing and unexpected IDs', async t => {
  const { run } = await fixture(t);
  const requests = ['a', 'b', 'b', 'b', 'c'].map(row).join('\n');
  const responses = ['a', 'a', 'x', 'y', 'y'].map(row).join('\n');
  assert.deepEqual(await run(requests, responses), {
    inputRows: 5, outputRows: 5, duplicateInputRows: 2, duplicateOutputRows: 2,
    missingIds: 2, unexpectedIds: 2, coverageComplete: false,
  });
});

test('duplicates on either side alone prevent complete coverage', async t => {
  const { run } = await fixture(t);
  const once = row('one');
  const twice = `${once}\n${once}`;
  assert.equal((await run(twice, once)).coverageComplete, false);
  assert.equal((await run(once, twice)).coverageComplete, false);
});

test('empty input fails and empty output means every ID is missing', async t => {
  const { run } = await fixture(t);
  await assert.rejects(run('  \n\t'), /contains no requests/);
  assert.deepEqual(await run(`${row('a')}\n${row('b')}`), {
    inputRows: 2, outputRows: 0, duplicateInputRows: 0, duplicateOutputRows: 0,
    missingIds: 2, unexpectedIds: 0, coverageComplete: false,
  });
});

test('each digest covers the original bytes including trailing whitespace', async t => {
  const { run } = await fixture(t);
  const data = row('a');
  await assert.rejects(run(data, data, { inputSha256: sha256(data + '\n') }), /input.jsonl SHA-256 mismatch/);
  await assert.rejects(run(data, data, { outputSha256: sha256(' ' + data) }), /output.jsonl SHA-256 mismatch/);
  await assert.rejects(run(data, data, { inputSha256: undefined }), /64-character/);
});

test('bad records report only a file, line number and reason', async t => {
  const { run } = await fixture(t);
  for (const invalid of ['null', '[]', '{}', row(null), row(1), row(''), row(' ')]) {
    await assert.rejects(run(invalid), /^Error: batch_input\.jsonl line 1 needs a nonblank string custom_id$/);
  }
  const invalidUtf8 = Buffer.concat([Buffer.from('{"custom_id":"'), Buffer.of(255), Buffer.from('"}')]);
  for (const invalid of ['{"private": "sensitive" trailing}', invalidUtf8]) {
    const output = Buffer.concat([Buffer.from('\n'), Buffer.from(invalid)]);
    await assert.rejects(run(row('a'), output), /^Error: batch_output\.jsonl line 2 must contain valid UTF-8 JSON$/);
  }
});

test('a directory cannot substitute for a regular input file', async t => {
  const { input, checkCoverage } = await fixture(t);
  await mkdir(input);
  await assert.rejects(checkCoverage({ inputSha256: sha256('') }), /must be a regular file/);
});

test('line, row and unique ID limits apply before returning results', async t => {
  const { run } = await fixture(t);
  const maxLine = row('a').padEnd(1024 * 1024);
  assert.equal((await run(maxLine + '\n', row('a'))).coverageComplete, true);
  await assert.rejects(run(maxLine + ' '), /line 1 exceeds 1 MiB/);
  await assert.rejects(run((row('a') + '\n').repeat(100_001)), /exceeds 100000 rows/);
  const largeIds = Array.from({ length: 17 }, (_, i) => row(String(i).padEnd(1_000_000, 'x')));
  await assert.rejects(run(largeIds.join('\n')), /exceeds 16 MiB of unique IDs/);
});
