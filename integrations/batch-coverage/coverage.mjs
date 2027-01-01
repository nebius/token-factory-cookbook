import { createHash } from 'node:crypto';
import { constants } from 'node:fs';
import { lstat, open } from 'node:fs/promises';

const MAX_LINE_BYTES = 1024 * 1024;
const MAX_ROWS = 100_000;
const MAX_ID_BYTES = 16 * 1024 * 1024;

async function readBatch(name, expectedSha256) {
  if (typeof expectedSha256 !== 'string' || !/^[a-f0-9]{64}$/i.test(expectedSha256)) {
    throw new Error(`${name} requires a 64-character hexadecimal SHA-256 digest`);
  }

  const url = new URL(name, import.meta.url);
  const notRegular = `${name} must be a regular file`;
  if (!(await lstat(url)).isFile()) throw new Error(notRegular);

  const ids = new Set();
  let rows = 0;
  let idBytes = 0;
  let lineNumber = 0;
  const decoder = new TextDecoder('utf-8', { fatal: true, ignoreBOM: true });

  function countLine(bytes) {
    lineNumber++;
    let record;
    try {
      const text = decoder.decode(bytes);
      if (text.trim() === '') return;
      record = JSON.parse(text);
    } catch {
      // Native parse errors can include private text from the request or response.
      throw new Error(`${name} line ${lineNumber} must contain valid UTF-8 JSON`);
    }
    const id = record?.custom_id;
    if (typeof id !== 'string' || !id.trim()) {
      throw new Error(`${name} line ${lineNumber} needs a nonblank string custom_id`);
    }
    if (++rows > MAX_ROWS) throw new Error(`${name} exceeds ${MAX_ROWS} rows`);
    if (ids.has(id)) return;
    idBytes += Buffer.byteLength(id);
    if (idBytes > MAX_ID_BYTES) throw new Error(`${name} exceeds 16 MiB of unique IDs`);
    ids.add(id);
  }

  // Hash and parse the same bytes. Bound the line buffer even if a newline never arrives.
  const hash = createHash('sha256');
  const line = Buffer.alloc(MAX_LINE_BYTES);
  let length = 0;
  const file = await open(url, constants.O_RDONLY | constants.O_NOFOLLOW | constants.O_NONBLOCK);
  try {
    if (!(await file.stat()).isFile()) throw new Error(notRegular);
    for await (const chunk of file.createReadStream({ autoClose: false })) {
      hash.update(chunk);
      let start = 0;
      while (start < chunk.length) {
        const lf = chunk.indexOf(10, start);
        const end = lf === -1 ? chunk.length : lf;
        if (length + end - start > MAX_LINE_BYTES) {
          throw new Error(`${name} line ${lineNumber + 1} exceeds 1 MiB`);
        }
        length += chunk.copy(line, length, start, end);
        if (lf === -1) break;
        countLine(line.subarray(0, length));
        length = 0;
        start = lf + 1;
      }
    }
    if (length) countLine(line.subarray(0, length));
  } finally {
    await file.close();
  }

  if (hash.digest('hex') !== expectedSha256.toLowerCase()) {
    throw new Error(`${name} SHA-256 mismatch`);
  }
  return { ids, rows };
}

// A response with an error still accounts for its ID. This checks coverage only.
export async function checkCoverage({ inputSha256, outputSha256 }) {
  const input = await readBatch('batch_input.jsonl', inputSha256);
  if (!input.rows) throw new Error('batch_input.jsonl contains no requests');
  const output = await readBatch('batch_output.jsonl', outputSha256);

  let matched = 0;
  for (const id of input.ids) {
    if (output.ids.has(id)) matched++;
  }
  const duplicateInputRows = input.rows - input.ids.size;
  const duplicateOutputRows = output.rows - output.ids.size;
  const missingIds = input.ids.size - matched;
  const unexpectedIds = output.ids.size - matched;
  return {
    inputRows: input.rows,
    outputRows: output.rows,
    duplicateInputRows,
    duplicateOutputRows,
    missingIds,
    unexpectedIds,
    coverageComplete: !duplicateInputRows && !duplicateOutputRows && !missingIds && !unexpectedIds,
  };
}
