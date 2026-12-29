// Part Forge: a zero-dependency local server.
// - Serves ./public
// - Proxies /api/chat to Nebius Token Factory (streaming), so the key never reaches the browser
// - /api/models returns live pricing for the allowed models
// - /api/runs saves finished runs as JSON under ./runs
// Local use only: it binds to 127.0.0.1, answers only localhost Host headers, and accepts
// POSTs only as same-origin JSON, so other websites can't spend your key.
import http from "node:http";
import { readFile, writeFile, mkdir } from "node:fs/promises";
import { existsSync, readFileSync } from "node:fs";
import { extname, join, normalize, sep } from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = fileURLToPath(new URL(".", import.meta.url));
const PUBLIC = join(ROOT, "public");

// Minimal .env loader (no dependency). Values already in the environment win.
if (existsSync(join(ROOT, ".env"))) {
  for (const line of readFileSync(join(ROOT, ".env"), "utf8").split("\n")) {
    const m = line.match(/^\s*([A-Z0-9_]+)\s*=\s*(.*?)\s*$/);
    if (m && process.env[m[1]] === undefined) process.env[m[1]] = m[2];
  }
}
const KEY = process.env.NEBIUS_API_KEY || "";
const BASE = (process.env.NEBIUS_BASE_URL || "https://api.tokenfactory.nebius.com/v1").replace(/\/$/, "");
const PORT = Number(process.env.PORT ?? 5174);

// The designer and the reviewer options offered in the UI. Nothing else can be called.
export const ALLOWED_MODELS = new Set([
  "zai-org/GLM-5.4",
  "deepseek-ai/DeepSeek-V4.1-Flash-1017-fast",
  "moonshotai/Kimi-K3.1-Pro",
  "zai-org/GLM-5.3-Flash",
]);

const TYPES = {
  ".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8",
  ".json": "application/json", ".svg": "image/svg+xml", ".png": "image/png",
};

const send = (res, status, body) => {
  res.writeHead(status, { "Content-Type": "application/json", "Cache-Control": "no-store" });
  res.end(JSON.stringify(body));
};

async function readBody(req, limit) {
  const chunks = [];
  let size = 0;
  for await (const c of req) {
    size += c.length;
    if (size > limit) throw Object.assign(new Error("body too large"), { status: 413 });
    chunks.push(c);
  }
  return Buffer.concat(chunks).toString("utf8");
}

const LOCAL_HOSTS = new Set(["localhost", "127.0.0.1", "[::1]"]);
const hostOk = (req) => LOCAL_HOSTS.has(String(req.headers.host || "").replace(/:\d+$/, ""));
/** Same-origin JSON only: blocks other sites (and DNS rebinding) from triggering paid runs. */
function postOk(req) {
  if (!String(req.headers["content-type"] || "").startsWith("application/json")) return [415, "expected application/json"];
  const origin = req.headers.origin;
  if (origin) {
    let u;
    try { u = new URL(origin); } catch { return [403, "bad origin"]; }
    if (!LOCAL_HOSTS.has(u.hostname) && u.hostname !== "localhost") return [403, "cross-site request refused"];
    if (u.host !== req.headers.host) return [403, "cross-site request refused"];
  }
  return null;
}

let modelsCache = null;
async function getModels() {
  if (modelsCache && Date.now() - modelsCache.t < 10 * 60_000) return modelsCache.data;
  const r = await fetch(`${BASE}/models?verbose=true`, { headers: { Authorization: `Bearer ${KEY}` } });
  if (!r.ok) throw Object.assign(new Error(`models request failed: ${r.status}`), { status: 502 });
  const j = await r.json();
  const data = Object.fromEntries((j.data || []).filter((m) => ALLOWED_MODELS.has(m.id)).map((m) => [m.id, {
    name: m.name, modality: m.architecture?.modality, context: m.context_length,
    prompt: Number(m.pricing?.prompt || 0), completion: Number(m.pricing?.completion || 0),
    cacheRead: Number(m.pricing?.input_cache_read || m.pricing?.prompt || 0),
  }]));
  modelsCache = { t: Date.now(), data };
  return data;
}

async function proxyChat(req, res) {
  let body;
  try { body = JSON.parse(await readBody(req, 25 * 1024 * 1024)); } catch (e) { return send(res, e.status || 400, { error: e.message }); }
  if (!body || typeof body !== "object" || !Array.isArray(body.messages)) return send(res, 400, { error: "messages must be an array" });
  if (!ALLOWED_MODELS.has(body.model)) return send(res, 400, { error: `model not allowed: ${body.model}` });
  if (!KEY) return send(res, 401, { error: "NEBIUS_API_KEY is not set. Copy env.example to .env and add your key." });

  const ac = new AbortController();
  res.on("close", () => { if (!res.writableEnded) ac.abort(); });
  try {
    let up;
    // Retry connection-level failures (not HTTP errors) a couple of times.
    for (let attempt = 1; ; attempt++) {
      try {
        up = await fetch(`${BASE}/chat/completions`, {
          method: "POST", signal: ac.signal,
          headers: { Authorization: `Bearer ${KEY}`, "Content-Type": "application/json" },
          body: JSON.stringify(body),
        });
        break;
      } catch (e) {
        if (ac.signal.aborted || attempt >= 3) throw e;
        await new Promise((r) => setTimeout(r, 400 * attempt));
      }
    }
    res.writeHead(up.status, { "Content-Type": up.headers.get("content-type") || "application/json", "Cache-Control": "no-cache" });
    for await (const chunk of up.body) res.write(chunk);
    res.end();
  } catch (e) {
    if (!res.headersSent) return send(res, 502, { error: String(e.message || e) });
    res.end();
  }
}

export const server = http.createServer(async (req, res) => {
  const url = new URL(req.url, "http://localhost");
  if (!hostOk(req)) return send(res, 403, { error: "this server only answers localhost" });
  try {
    if (req.method === "POST") {
      const bad = postOk(req);
      if (bad) return send(res, bad[0], { error: bad[1] });
      if (url.pathname === "/api/chat") return await proxyChat(req, res);
      if (url.pathname === "/api/runs") {
        const run = JSON.parse(await readBody(req, 5 * 1024 * 1024));
        await mkdir(join(ROOT, "runs"), { recursive: true });
        const name = `forge-${new Date().toISOString().replace(/[:.]/g, "-")}.json`;
        await writeFile(join(ROOT, "runs", name), JSON.stringify(run, null, 2));
        return send(res, 200, { saved: `runs/${name}` });
      }
      return send(res, 404, { error: "not found" });
    }
    if (req.method !== "GET" && req.method !== "HEAD") return send(res, 405, { error: "method not allowed" });
    if (url.pathname === "/api/config") return send(res, 200, { hasKey: Boolean(KEY), baseUrl: BASE, models: [...ALLOWED_MODELS] });
    if (url.pathname === "/api/models") {
      if (!KEY) return send(res, 401, { error: "NEBIUS_API_KEY is not set" });
      return send(res, 200, await getModels());
    }
    // static files
    let p = normalize(decodeURIComponent(url.pathname));
    if (p.endsWith("/") || p.endsWith(sep)) p += "index.html";
    const file = join(PUBLIC, p);
    if (!file.startsWith(PUBLIC + sep)) return send(res, 403, { error: "forbidden" });
    const data = await readFile(file);
    res.writeHead(200, { "Content-Type": TYPES[extname(file)] || "application/octet-stream", "Cache-Control": "no-store" });
    res.end(data);
  } catch (e) {
    if (e.code === "ENOENT" || e.code === "EISDIR") return send(res, 404, { error: "not found" });
    if (!res.headersSent) send(res, e.status || 500, { error: String(e.message || e) });
    else res.end();
  }
});

server.listen(PORT, "127.0.0.1", () => {
  const { port } = server.address();
  console.log(`Part Forge on http://localhost:${port}${KEY ? "" : "  (no NEBIUS_API_KEY set: the app will load but can't call models)"}`);
});
