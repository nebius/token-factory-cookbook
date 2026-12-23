// Tiny Token Factory client for the browser. Talks to the local proxy (/api/chat), never to TF directly.

let pricingPromise = null;
export function getPricing() {
  pricingPromise ??= fetch('/api/models').then(r => r.json());
  return pricingPromise;
}

/** USD cost of one call, using cache-read pricing for cached prompt tokens. */
export function costOf(usage, price) {
  if (!usage || !price) return 0;
  const cached = usage.prompt_cache_hit_tokens ?? usage.prompt_tokens_details?.cached_tokens ?? 0;
  const fresh = Math.max(0, (usage.prompt_tokens || 0) - cached);
  return fresh * price.prompt + cached * price.cacheRead + (usage.completion_tokens || 0) * price.completion;
}

export function reasoningTokens(usage) {
  return usage?.reasoning_tokens ?? usage?.completion_tokens_details?.reasoning_tokens ?? 0;
}

/**
 * Streams a chat completion.
 * onDelta({reasoning, content}) is called with each new piece of text.
 * Resolves to { content, reasoning, usage, ttftMs, elapsedMs, finishReason }.
 */
export async function streamChat({ model, messages, effort, maxTokens = 32000, temperature, onDelta, signal, extra = {} }) {
  const t0 = performance.now();
  const body = {
    model, messages, stream: true, stream_options: { include_usage: true }, max_tokens: maxTokens, ...extra,
  };
  if (effort) body.reasoning_effort = effort;
  if (temperature != null) body.temperature = temperature;
  const res = await fetch('/api/chat', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body), signal });
  if (!res.ok || !res.headers.get('content-type')?.includes('event-stream')) {
    const txt = await res.text();
    let msg = txt; try { const j = JSON.parse(txt); msg = j.error?.message || j.detail || txt; } catch {}
    throw new Error(`${model}: ${msg}`);
  }
  const reader = res.body.getReader();
  const dec = new TextDecoder();
  let buf = '', content = '', reasoning = '', usage = null, ttftMs = null, finishReason = null;
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buf += dec.decode(value, { stream: true });
    let idx;
    while ((idx = buf.indexOf('\n')) >= 0) {
      const line = buf.slice(0, idx).trim(); buf = buf.slice(idx + 1);
      if (!line.startsWith('data:')) continue;
      const data = line.slice(5).trim();
      if (data === '[DONE]') continue;
      let j; try { j = JSON.parse(data); } catch { continue; }
      if (j.error) throw new Error(j.error.message || JSON.stringify(j.error));
      if (j.usage) usage = j.usage;
      const ch = j.choices?.[0];
      if (!ch) continue;
      if (ch.finish_reason) finishReason = ch.finish_reason;
      const d = ch.delta || {};
      const r = d.reasoning_content || d.reasoning || '';
      const c = d.content || '';
      if ((r || c) && ttftMs == null) ttftMs = performance.now() - t0;
      if (r) reasoning += r;
      if (c) content += c;
      if (r || c) onDelta?.({ reasoning: r, content: c, totalReasoning: reasoning, totalContent: content });
    }
  }
  return { content, reasoning, usage, ttftMs, elapsedMs: performance.now() - t0, finishReason };
}

export const fmt = {
  usd: v => v < 0.01 ? `$${v.toFixed(4)}` : `$${v.toFixed(3)}`,
  secs: ms => ms == null ? '–' : ms < 60_000 ? `${(ms / 1000).toFixed(1)}s` : `${Math.floor(ms / 60000)}m ${String(Math.round((ms % 60000) / 1000)).padStart(2, '0')}s`,
  int: n => (n ?? 0).toLocaleString('en-US'),
};

export async function saveRun(run) {
  try { const r = await fetch('/api/runs', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(run) }); return (await r.json()).saved; }
  catch { return null; }
}

/** Pulls the last fenced block of a given language (or any) out of a model reply. */
export function lastFence(text, lang) {
  const re = /```([\w-]*)\s*\n([\s\S]*?)```/g;
  let m, found = null;
  while ((m = re.exec(text))) if (!lang || m[1].toLowerCase() === lang) found = m[2];
  return found;
}

export function escapeHtml(s) {
  return String(s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}
