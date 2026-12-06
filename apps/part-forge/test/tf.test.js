// Unit tests for the browser helpers that need no DOM.
import { test } from "node:test";
import assert from "node:assert/strict";
import { costOf, reasoningTokens, lastFence, fmt } from "../public/shared/tf.js";

const price = { prompt: 1.4e-6, completion: 4.4e-6, cacheRead: 0.26e-6 };

test("costOf bills cached prompt tokens at the cache-read price", () => {
  const usage = { prompt_tokens: 1000, completion_tokens: 500, prompt_cache_hit_tokens: 600 };
  const want = 400 * 1.4e-6 + 600 * 0.26e-6 + 500 * 4.4e-6;
  assert.ok(Math.abs(costOf(usage, price) - want) < 1e-12);
  assert.equal(costOf(null, price), 0);
});

test("reasoningTokens reads either usage shape", () => {
  assert.equal(reasoningTokens({ reasoning_tokens: 12 }), 12);
  assert.equal(reasoningTokens({ completion_tokens_details: { reasoning_tokens: 7 } }), 7);
  assert.equal(reasoningTokens({}), 0);
});

test("lastFence returns the last block of a language", () => {
  const reply = "```json\n{\"a\":1}\n```\ntext\n```js\nconst x = 1;\n```\n```js\nreturn part;\n```";
  assert.equal(lastFence(reply, "json").trim(), '{"a":1}');
  assert.equal(lastFence(reply, "js").trim(), "return part;");
  assert.equal(lastFence("no code here", "js"), null);
});

test("fmt formats time and money", () => {
  assert.equal(fmt.secs(104_000), "1m 44s");
  assert.equal(fmt.secs(9_400), "9.4s");
  assert.equal(fmt.usd(0.092), "$0.092");
});
