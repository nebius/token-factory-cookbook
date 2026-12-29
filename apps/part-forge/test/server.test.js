// Credential-free checks for the Part Forge server. No request reaches Token Factory.
import { test, before, after } from "node:test";
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { request } from "node:http";
import { fileURLToPath } from "node:url";

const ROOT = fileURLToPath(new URL("..", import.meta.url));
let child;
let port;

before(async () => {
  child = spawn(process.execPath, ["server.js"], {
    cwd: ROOT,
    // An empty key and an unreachable base URL: nothing can leave the machine.
    env: { ...process.env, PORT: "0", NEBIUS_API_KEY: "", NEBIUS_BASE_URL: "http://127.0.0.1:9/v1" },
    stdio: ["ignore", "pipe", "inherit"],
  });
  port = await new Promise((resolve, reject) => {
    let out = "";
    child.stdout.on("data", (d) => {
      out += d;
      const m = out.match(/http:\/\/localhost:(\d+)/);
      if (m) resolve(Number(m[1]));
    });
    child.on("exit", (code) => reject(new Error(`server exited with ${code}`)));
  });
});

after(() => child?.kill());

/** Raw HTTP so tests can set any Host header. */
function call(path, { method = "GET", headers = {}, body } = {}) {
  return new Promise((resolve, reject) => {
    const req = request({ host: "127.0.0.1", port, path, method, headers: { host: `localhost:${port}`, ...headers } }, (res) => {
      let data = "";
      res.on("data", (c) => (data += c));
      res.on("end", () => resolve({ status: res.statusCode, type: res.headers["content-type"] || "", body: data }));
    });
    req.on("error", reject);
    if (body) req.write(body);
    req.end();
  });
}
const chat = (payload, headers = {}) =>
  call("/api/chat", { method: "POST", headers: { "content-type": "application/json", ...headers }, body: JSON.stringify(payload) });
const MSG = [{ role: "user", content: "hi" }];

test("serves the app", async () => {
  const r = await call("/");
  assert.equal(r.status, 200);
  assert.match(r.body, /<title>Part Forge/);
});

test("reports config without exposing a key", async () => {
  const cfg = JSON.parse((await call("/api/config")).body);
  assert.equal(cfg.hasKey, false);
  assert.ok(cfg.models.includes("zai-org/GLM-5.4"));
  assert.ok(!("key" in cfg) && !JSON.stringify(cfg).includes("Bearer"));
});

test("requires a key before calling a model", async () => {
  const r = await chat({ model: "zai-org/GLM-5.4", messages: MSG });
  assert.equal(r.status, 401);
  assert.match(r.body, /NEBIUS_API_KEY/);
});

test("only allows the listed models", async () => {
  const r = await chat({ model: "some-org/expensive-model", messages: MSG });
  assert.equal(r.status, 400);
  assert.match(r.body, /not allowed/);
});

test("validates the request body", async () => {
  assert.equal((await chat({ model: "zai-org/GLM-5.4" })).status, 400);
  const r = await call("/api/chat", { method: "POST", headers: { "content-type": "application/json" }, body: "{not json" });
  assert.equal(r.status, 400);
});

test("refuses non-JSON posts, which a cross-site form could send", async () => {
  const r = await call("/api/chat", { method: "POST", headers: { "content-type": "text/plain" }, body: "{}" });
  assert.equal(r.status, 415);
});

test("refuses cross-site requests", async () => {
  const r = await chat({ model: "zai-org/GLM-5.4", messages: MSG }, { origin: "https://evil.example" });
  assert.equal(r.status, 403);
  const ok = await chat({ model: "zai-org/GLM-5.4", messages: MSG }, { origin: `http://localhost:${port}` });
  assert.equal(ok.status, 401); // same origin passes the check and reaches the key check
});

test("answers only localhost Host headers (DNS rebinding)", async () => {
  const r = await call("/", { headers: { host: "attacker.example" } });
  assert.equal(r.status, 403);
});

test("refuses paths outside public/", async () => {
  for (const p of ["/../server.js", "/%2e%2e/server.js", "/..%2fenv.example"]) {
    const r = await call(p);
    assert.ok(r.status === 403 || r.status === 404, `${p} -> ${r.status}`);
    assert.doesNotMatch(r.body, /NEBIUS_API_KEY|createServer/);
  }
});

test("serves the recorded runs used by replay, without needing a key", async () => {
  for (const f of ["cable-organizer-1-round.json", "cable-organizer-3-rounds.json"]) {
    const r = await call(`/examples/${f}`);
    assert.equal(r.status, 200);
    const run = JSON.parse(r.body);
    assert.match(run.outcome, /^passed/);
    assert.ok(run.finalCode.includes("return part"));
    assert.doesNotMatch(r.body, /Bearer|NEBIUS_API_KEY=/);
  }
});
