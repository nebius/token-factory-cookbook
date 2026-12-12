// Part Forge: GLM-5.4 writes manifold-3d CAD code, the browser builds and measures it,
// a vision model on Token Factory inspects four rendered views, and GLM-5.4 revises.
import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { STLExporter } from 'three/addons/exporters/STLExporter.js';
import Module from 'https://cdn.jsdelivr.net/npm/manifold-3d@3.5.5/manifold.js';
import { streamChat, getPricing, costOf, reasoningTokens, fmt, saveRun, lastFence, escapeHtml } from '/shared/tf.js';

const GLM = 'zai-org/GLM-5.4';
const $ = id => document.getElementById(id);

const PRESETS = {
  'Phone stand': $('prompt').value,
  'Broom wall hook': 'A wall-mounted hook that holds a broom handle 25 mm in diameter. Two countersunk screw holes for 4 mm screws, 40 mm apart, vertically. The hook should hold the handle securely with a small lip so it does not slide off. Back plate about 30 × 70 mm, 5 mm thick.',
  'Cable organizer': 'A desk-edge cable organizer with 5 round channels for cables up to 6 mm in diameter. Each channel has a narrower opening (about 4.5 mm) at the top so cables snap in and stay. Flat bottom so it can be stuck to a desk with tape. Overall about 70 × 20 × 15 mm.',
  'Spur gear': 'A spur gear with 24 teeth, module 2 (pitch diameter 48 mm), 8 mm thick, with a 5 mm round bore that has a D-flat 0.5 mm deep for a motor shaft. Teeth should have an involute-like profile.',
  'Headphone hanger': 'An under-desk headphone hanger. A flat top plate 50 × 60 mm, 5 mm thick, with two countersunk screw holes. An arm goes down 40 mm and then curves out into a rounded hook 50 mm wide for the headband, with a raised lip at the end. Printable without supports when standing on its side.',
};

// ---------------------------------------------------------------- prompts
const API_NOTES = `
manifold-3d v3 API available in scope (units: mm, angles: degrees):
- Manifold.cube([x,y,z], center=false)                // corner at origin unless center=true
- Manifold.cylinder(height, rLow, rHigh=rLow, segments=0, center=false)   // along +Z
- Manifold.sphere(r, segments=0)
- Manifold.extrude(crossSection, height, nDiv=0, twistDeg=0, scaleTop=[1,1], center=false)
- Manifold.revolve(crossSection, segments=0, degrees=360)   // revolves the XY profile around the Y axis into 3D around Z
- Manifold.hull([manifolds or [x,y,z] points]), Manifold.union([..]), Manifold.difference([a, ...cutters])
- m.add(o), m.subtract(o), m.intersect(o), m.translate([x,y,z]), m.rotate([rx,ry,rz]), m.scale([sx,sy,sz]), m.mirror([nx,ny,nz]), m.hull()
- m.boundingBox() -> {min:[x,y,z], max:[x,y,z]}
- CrossSection.square([x,y], center=false), CrossSection.circle(r, segments=0)
- new CrossSection([[ [x,y], [x,y], ... ]], 'EvenOdd')   // polygon from contours. ALWAYS pass 'EvenOdd': with the default
                                                         // fill rule a clockwise contour silently becomes EMPTY.
- cs.offset(delta, 'Round'), cs.translate([x,y]), cs.rotate(deg), cs.add/subtract/intersect, CrossSection.hull([...])
- cs.extrude(height, ...) also works as a method.
`;

const DESIGN_SYSTEM = `You are a senior mechanical design engineer who writes parametric CAD as code for FDM 3D printing.
You write JavaScript for the manifold-3d library. The code runs inside: new Function('Manifold', 'CrossSection', code).
${API_NOTES}
Rules:
- Units are millimetres. Z is up. The finished part must rest on the build plate: its minimum Z must be exactly 0.
- The result must be ONE connected solid (no floating pieces). Overlap joined parts by at least 0.5 mm.
- Walls at least 2 mm thick. Prefer chamfers or 45° slopes over flat overhangs.
- Use 48 to 96 segments for round features so curves look smooth. Fillet or chamfer outer edges where cheap (e.g. offset(-r).offset(r, 'Round') on 2D profiles).
- Put all key dimensions in named constants at the top. Build up from simple solids; every feature in your checklist must exist in the geometry.
- No imports, no DOM, no async. End the code with \`return part;\` where part is a Manifold.

Reply with exactly two fenced blocks and nothing else important:
1. \`\`\`json
{"name": "...", "expected_size_mm": [x, y, z], "features": ["checkable feature 1", "..."], "print_orientation": "...", "notes": "..."}
\`\`\`
   features = 3 to 7 short, visually checkable statements describing what a correct part looks like.
2. \`\`\`js
// manifold-3d code
\`\`\``;

const INSPECT_SYSTEM = `You are a strict QA inspector for 3D-printable parts. You get one image with four rendered views of a part (labelled ISO, FRONT, RIGHT, TOP; Z is up, grid squares are 10 mm), the customer's request, the designer's feature checklist, and automatic measurements.
Judge only what you can actually see or what the measurements prove. Check every checklist item and the original request.
Severity rules:
- "high": the part clearly cannot do its job (wrong angle, missing feature, phone/cable/screw would not fit, not printable).
- "med": a clearly visible problem that makes it noticeably worse at its job.
- "low": cosmetic, nice-to-have, or anything you cannot verify from these four views. Never mark something high or med just because it is hard to see.
Do not ask for features the customer did not request. Small dimension differences (under ~2 mm) are "low".
Reply with only a JSON object:
{"verdict": "pass" | "revise", "score": 0-10, "checklist": [{"feature": "...", "ok": true|false, "why": "..."}], "issues": [{"severity": "high"|"med"|"low", "problem": "...", "fix": "concrete geometric change"}]}
Use "pass" only if there are no high or med issues.`;

// ---------------------------------------------------------------- state
let wasm, pricing;
let abort = null;
let current = null;         // {manifold, mesh, code, spec}
let history = [];           // GLM conversation (cache-friendly: prefix never changes)
let stats = {};             // per model
let runLog = null;
let lastCode = '';
let roundsView = [];        // per-round {geom, sheet, code, spec, meas} for the evolution strip
let finalSummary = null;

// ---------------------------------------------------------------- viewer
const viewerEl = $('viewer');
const renderer = new THREE.WebGLRenderer({ antialias: true });
renderer.setPixelRatio(devicePixelRatio);
viewerEl.prepend(renderer.domElement);
const scene = new THREE.Scene();
scene.background = new THREE.Color(0x0e1216);
const camera = new THREE.PerspectiveCamera(40, 1, 0.1, 5000);
camera.up.set(0, 0, 1);
camera.position.set(140, -160, 120);
const controls = new OrbitControls(camera, renderer.domElement);
controls.enableDamping = true;
scene.add(new THREE.HemisphereLight(0xdde8ff, 0x20242a, 1.6));
const sun = new THREE.DirectionalLight(0xffffff, 2.2); sun.position.set(80, -120, 200); scene.add(sun);
const fill = new THREE.DirectionalLight(0x9fb7ff, 0.6); fill.position.set(-120, 80, 60); scene.add(fill);
const grid = new THREE.GridHelper(300, 30, 0x3a4450, 0x222830); grid.rotation.x = Math.PI / 2; scene.add(grid);
const axes = new THREE.AxesHelper(25); axes.position.z = 0.05; scene.add(axes);
const partGroup = new THREE.Group(); scene.add(partGroup);
// "3D printer" reveal: a clipping plane rises from the bed, with a glowing layer where it cuts.
renderer.localClippingEnabled = true;
const printPlane = new THREE.Plane(new THREE.Vector3(0, 0, -1), 1e6);
const material = new THREE.MeshStandardMaterial({ color: 0xc8f169, roughness: 0.55, metalness: 0.05, flatShading: true, clippingPlanes: [printPlane] });
const edgeMat = new THREE.LineBasicMaterial({ color: 0x1b2410, transparent: true, opacity: 0.55, clippingPlanes: [printPlane] });
const layerGlow = new THREE.Mesh(new THREE.PlaneGeometry(1, 1), new THREE.MeshBasicMaterial({ color: 0xc8f169, transparent: true, opacity: 0.22, side: THREE.DoubleSide, depthWrite: false }));
layerGlow.visible = false; scene.add(layerGlow);
let reveal = null;

function resize() {
  const r = viewerEl.getBoundingClientRect();
  renderer.setSize(r.width, r.height, false);
  camera.aspect = r.width / r.height; camera.updateProjectionMatrix();
}
new ResizeObserver(resize).observe(viewerEl);
(function loop(now) {
  if (reveal) {
    const f = Math.min(1, (now - reveal.t0) / reveal.ms);
    const e = 1 - Math.pow(1 - f, 2);
    const z = reveal.z0 + (reveal.z1 - reveal.z0) * e;
    printPlane.constant = z;
    layerGlow.position.z = z;
    if (f >= 1) { printPlane.constant = 1e6; layerGlow.visible = false; const done = reveal.done; reveal = null; done(); }
  }
  controls.update(); renderer.render(scene, camera); requestAnimationFrame(loop);
})(performance.now());

function toGeometry(manifold) {
  const mesh = manifold.getMesh();
  const np = mesh.numProp, vp = mesh.vertProperties, n = vp.length / np;
  const pos = new Float32Array(n * 3);
  for (let i = 0; i < n; i++) { pos[i * 3] = vp[i * np]; pos[i * 3 + 1] = vp[i * np + 1]; pos[i * 3 + 2] = vp[i * np + 2]; }
  const g = new THREE.BufferGeometry();
  g.setAttribute('position', new THREE.BufferAttribute(pos, 3));
  g.setIndex(new THREE.BufferAttribute(new Uint32Array(mesh.triVerts), 1));
  g.computeVertexNormals();
  return g;
}

/** Shows a part; animates it "printing" up from the bed. Resolves when the reveal is done. */
function showPart(geom, { frame = true, animate = true } = {}) {
  partGroup.clear();
  const m = new THREE.Mesh(geom, material);
  partGroup.add(m);
  partGroup.add(new THREE.LineSegments(new THREE.EdgesGeometry(geom, 30), edgeMat));
  if (frame) frameCamera(camera, controls, geom, new THREE.Vector3(1, -1.15, 0.85));
  geom.computeBoundingBox();
  const bb = geom.boundingBox;
  if (!animate) { printPlane.constant = 1e6; return Promise.resolve(); }
  layerGlow.scale.set((bb.max.x - bb.min.x) * 1.25 + 6, (bb.max.y - bb.min.y) * 1.25 + 6, 1);
  layerGlow.position.set((bb.max.x + bb.min.x) / 2, (bb.max.y + bb.min.y) / 2, bb.min.z);
  layerGlow.visible = true;
  return new Promise(done => {
    let finished = false;
    const finish = () => { if (finished) return; finished = true; done(); };
    reveal = { t0: performance.now(), ms: 2200, z0: bb.min.z, z1: bb.max.z + 0.01, done: finish };
    // requestAnimationFrame pauses in hidden tabs; never let the run wait on the animation.
    setTimeout(() => { if (reveal?.done === finish) { reveal = null; printPlane.constant = 1e6; layerGlow.visible = false; } finish(); }, 2600);
  });
}

function frameCamera(cam, ctl, geom, dir) {
  geom.computeBoundingSphere();
  const s = geom.boundingSphere;
  const dist = s.radius / Math.sin((cam.fov * Math.PI / 180) / 2) * 1.15;
  cam.position.copy(s.center).add(dir.clone().normalize().multiplyScalar(dist));
  cam.near = dist / 100; cam.far = dist * 10; cam.updateProjectionMatrix();
  if (ctl) { ctl.target.copy(s.center); ctl.update(); } else cam.lookAt(s.center);
}

// Renders ISO / FRONT / RIGHT / TOP into one 2x2 PNG for the vision inspector.
function renderInspectorSheet(geom, dims) {
  const S = 512;
  const r = new THREE.WebGLRenderer({ antialias: true, preserveDrawingBuffer: true });
  r.setSize(S, S);
  const cam = new THREE.PerspectiveCamera(30, 1, 0.1, 5000); cam.up.set(0, 0, 1);
  const out = document.createElement('canvas'); out.width = S * 2; out.height = S * 2;
  const ctx = out.getContext('2d');
  const views = [
    ['ISO', new THREE.Vector3(1, -1.15, 0.85)], ['FRONT (looking +Y)', new THREE.Vector3(0, -1, 0.0001)],
    ['RIGHT (looking -X)', new THREE.Vector3(1, 0, 0.0001)], ['TOP (looking -Z)', new THREE.Vector3(0, -0.0001, 1)],
  ];
  views.forEach(([label, dir], i) => {
    if (label.startsWith('TOP')) cam.up.set(0, 1, 0); else cam.up.set(0, 0, 1);
    frameCamera(cam, null, geom, dir);
    r.render(scene, cam);
    const x = (i % 2) * S, y = Math.floor(i / 2) * S;
    ctx.drawImage(r.domElement, x, y);
    ctx.fillStyle = '#000a'; ctx.fillRect(x, y, S, 30);
    ctx.fillStyle = '#fff'; ctx.font = '600 17px system-ui'; ctx.fillText(label, x + 10, y + 21);
  });
  ctx.strokeStyle = '#444'; ctx.lineWidth = 2; ctx.beginPath(); ctx.moveTo(S, 0); ctx.lineTo(S, 2 * S); ctx.moveTo(0, S); ctx.lineTo(2 * S, S); ctx.stroke();
  ctx.fillStyle = '#000c'; ctx.fillRect(0, 2 * S - 30, 2 * S, 30);
  ctx.fillStyle = '#c8f169'; ctx.font = '15px ui-monospace, Menlo, monospace';
  ctx.fillText(`bounding box ${dims.map(d => d.toFixed(1)).join(' × ')} mm (X × Y × Z)   grid = 10 mm`, 12, 2 * S - 10);
  r.dispose();
  return out.toDataURL('image/png');
}

// ---------------------------------------------------------------- build + measure
function buildPart(code) {
  // Wrap in a block so code that re-declares `const { Manifold } = ...` shadows instead of throwing.
  const fn = new Function('Manifold', 'CrossSection', `{\n${code}\n}`);
  const part = fn(wasm.Manifold, wasm.CrossSection);
  if (!part || typeof part.getMesh !== 'function') throw new Error('Code did not return a Manifold (missing `return part;`?)');
  if (part.isEmpty() || part.numTri() === 0) {
    throw new Error('The code ran but the final solid is EMPTY (0 triangles). Usual causes: a CrossSection polygon wound clockwise without the \'EvenOdd\' fill rule, a subtract() that removes everything, or an intersect() of parts that do not overlap. Check each sub-part.');
  }
  return part;
}

function measure(part, spec) {
  const bb = part.boundingBox();
  const min = Array.from(bb.min), max = Array.from(bb.max);
  const dims = max.map((v, i) => v - min[i]);
  const bodies = part.decompose(); const nBodies = bodies.length; bodies.forEach(b => b.delete());
  const m = {
    dims, min, max, volume_cm3: part.volume() / 1000, triangles: part.numTri(), genus: part.genus(), bodies: nBodies,
  };
  const checks = [];
  checks.push({ name: 'solid', pass: !part.isEmpty() && m.volume_cm3 > 0.05, detail: `${m.volume_cm3.toFixed(1)} cm³` });
  checks.push({ name: 'one piece', pass: nBodies === 1, detail: `${nBodies} bod${nBodies === 1 ? 'y' : 'ies'}` });
  checks.push({ name: 'on plate', pass: Math.abs(min[2]) < 0.05, detail: `min Z ${min[2].toFixed(2)} mm` });
  const exp = spec?.expected_size_mm;
  if (Array.isArray(exp) && exp.length === 3) {
    const off = dims.map((d, i) => Math.abs(d - exp[i]) > Math.max(1.5, exp[i] * 0.1));
    checks.push({ name: 'size matches spec', pass: !off.some(Boolean), detail: `got ${dims.map(d => d.toFixed(1)).join('×')} vs spec ${exp.join('×')}` });
  }
  checks.push({ name: 'mesh size', pass: m.triangles < 300_000, detail: `${fmt.int(m.triangles)} tris` });
  return { m, checks };
}

// ---------------------------------------------------------------- UI helpers
function addStep(kind, title) {
  const el = document.createElement('div');
  el.className = `step ${kind}`;
  el.innerHTML = `<div class="head"><span>${title}</span><span class="meta"><span class="spin"></span></span></div><div class="think"></div><div class="body"></div>`;
  $('timeline').append(el);
  el.scrollIntoView({ block: 'end', behavior: 'smooth' });
  return {
    el,
    meta: html => (el.querySelector('.meta').innerHTML = html),
    think: t => { const th = el.querySelector('.think'); th.textContent = t.slice(-900); th.scrollTop = th.scrollHeight; },
    body: html => { el.querySelector('.body').innerHTML = html; },
    hideThink: () => el.querySelector('.think').remove(),
  };
}

function bump(model, label, res, price) {
  const s = (stats[model] ??= { label, calls: 0, out: 0, reasoning: 0, prompt: 0, cached: 0, ms: 0, usd: 0 });
  const u = res.usage || {};
  s.calls++; s.out += u.completion_tokens || 0; s.reasoning += reasoningTokens(u); s.prompt += u.prompt_tokens || 0;
  s.cached += u.prompt_cache_hit_tokens ?? u.prompt_tokens_details?.cached_tokens ?? 0;
  s.ms += res.elapsedMs; s.usd += costOf(u, price);
  renderStats();
}

function renderStats() {
  const rows = Object.values(stats);
  $('stats').querySelector('tbody').innerHTML = rows.map(s =>
    `<tr><td>${s.label}</td><td>${s.calls}</td><td>${fmt.int(s.out)}</td><td>${fmt.secs(s.ms)}</td><td>${fmt.usd(s.usd)}</td></tr>`).join('');
  const tot = rows.reduce((a, s) => ({ out: a.out + s.out, ms: a.ms + s.ms, usd: a.usd + s.usd }), { out: 0, ms: 0, usd: 0 });
  $('stats').querySelector('tfoot').innerHTML = rows.length ? `<tr><td>Total</td><td></td><td>${fmt.int(tot.out)}</td><td>${fmt.secs(tot.ms)}</td><td>${fmt.usd(tot.usd)}</td></tr>` : '';
  const g = stats[GLM];
  $('cacheNote').textContent = g && g.prompt ? `GLM-5.4 prompt cache: ${fmt.int(g.cached)} of ${fmt.int(g.prompt)} prompt tokens served from cache (${Math.round(100 * g.cached / g.prompt)}%).${g.cached ? ' Revisions resend the same prefix, so later rounds can reuse it.' : ' Caching is best-effort and did not hit this run.'}` : '';
}

function renderChecks(checks) {
  $('checks').innerHTML = checks.map(c => `<span class="check ${c.pass ? 'pass' : 'fail'}" title="${escapeHtml(c.detail)}">${c.pass ? '✓' : '✗'} ${c.name}</span>`).join('');
}

let codeTab = 'code';
function renderCode() {
  const el = $('code');
  if (!current) { el.textContent = ''; return; }
  if (codeTab === 'code') el.textContent = current.code;
  else if (codeTab === 'spec') el.textContent = JSON.stringify(current.spec, null, 2);
  else el.innerHTML = lineDiff(lastCode, current.code);
}
document.querySelectorAll('.tab').forEach(t => t.onclick = () => {
  document.querySelectorAll('.tab').forEach(x => x.classList.toggle('on', x === t)); codeTab = t.dataset.tab; renderCode();
});

function lineDiff(a, b) {
  if (!a) return '<span class="muted">No earlier round yet.</span>';
  const A = a.split('\n'), B = b.split('\n');
  // LCS diff, fine for a few hundred lines
  const dp = Array.from({ length: A.length + 1 }, () => new Uint16Array(B.length + 1));
  for (let i = A.length - 1; i >= 0; i--) for (let j = B.length - 1; j >= 0; j--) dp[i][j] = A[i] === B[j] ? dp[i + 1][j + 1] + 1 : Math.max(dp[i + 1][j], dp[i][j + 1]);
  let i = 0, j = 0; const out = [];
  while (i < A.length || j < B.length) {
    if (i < A.length && j < B.length && A[i] === B[j]) { out.push(escapeHtml('  ' + A[i])); i++; j++; }
    else if (j < B.length && (i >= A.length || dp[i][j + 1] >= dp[i + 1][j])) { out.push(`<span class="add">${escapeHtml('+ ' + B[j])}</span>`); j++; }
    else { out.push(`<span class="del">${escapeHtml('- ' + A[i])}</span>`); i++; }
  }
  return out.join('\n');
}

// ---------------------------------------------------------------- model calls
function parseDesign(text) {
  const code = lastFence(text, 'js') || lastFence(text, 'javascript');
  let spec = null;
  const js = lastFence(text, 'json');
  if (js) try { spec = JSON.parse(js); } catch {}
  if (!code) throw new Error('GLM-5.4 reply had no ```js block');
  return { code, spec };
}

async function callGLM(userMsg, title, effort) {
  history.push({ role: 'user', content: userMsg });
  const step = addStep('glm', title);
  const t0 = performance.now();
  const tick = setInterval(() => step.meta(`<span class="spin"></span> ${fmt.secs(performance.now() - t0)}`), 250);
  let chars = 0;
  try {
    let res;
    // Long streams occasionally drop mid-response; retry once instead of ending the run.
    for (let attempt = 1; ; attempt++) {
      try {
        res = await streamChat({
          model: GLM, effort, maxTokens: 64000, temperature: 1, signal: abort.signal,
          messages: [{ role: 'system', content: DESIGN_SYSTEM }, ...history],
          onDelta: d => { chars = d.totalReasoning.length + d.totalContent.length; step.think(d.totalContent ? d.totalContent : d.totalReasoning); },
        });
        break;
      } catch (e) {
        if (e.name === 'AbortError' || attempt >= 2) throw e;
        step.think(`(stream dropped: ${e.message}. Retrying…)`);
      }
    }
    clearInterval(tick);
    history.push({ role: 'assistant', content: res.content });
    bump(GLM, 'GLM-5.4', res, pricing[GLM]);
    const u = res.usage || {};
    step.meta(`${fmt.secs(res.elapsedMs)} · ${fmt.int(reasoningTokens(u))} think + ${fmt.int((u.completion_tokens || 0) - reasoningTokens(u))} out tok · ${fmt.usd(costOf(u, pricing[GLM]))}`);
    step.hideThink();
    return { res, step };
  } catch (e) { clearInterval(tick); step.el.classList.add('err'); step.meta('failed'); step.body(escapeHtml(e.message)); throw e; }
}

async function inspect(model, request, spec, measurement, sheet) {
  const label = model.includes('DeepSeek') ? 'DeepSeek V4.1 Flash FAST' : model.split('/')[1];
  const step = addStep('ds', `${label} reviews the renders`);
  const t0 = performance.now();
  const tick = setInterval(() => step.meta(`<span class="spin"></span> ${fmt.secs(performance.now() - t0)}`), 250);
  const text = `Customer request:\n${request}\n\nDesigner's checklist:\n${(spec?.features || []).map(f => '- ' + f).join('\n')}\n\nAutomatic measurements:\n${JSON.stringify(measurement.m)}\nAutomatic checks:\n${measurement.checks.map(c => `${c.pass ? 'PASS' : 'FAIL'} ${c.name}: ${c.detail}`).join('\n')}`;
  const parse = res => {
    const src = res.content.trim() || res.reasoning;   // some replies put everything in reasoning
    try { const r = JSON.parse((lastFence(src) || src).replace(/^[^{]*/, '').replace(/[^}]*$/, '')); return r.verdict ? r : null; } catch { return null; }
  };
  try {
    const messages = [{ role: 'system', content: INSPECT_SYSTEM }, { role: 'user', content: [{ type: 'text', text }, { type: 'image_url', image_url: { url: sheet } }] }];
    let ms = 0, usd = 0, report = null, res;
    // First try with a little reasoning; if it rambles past the budget, retry with reasoning off.
    for (const effort of ['low', 'none']) {
      res = await streamChat({
        model, maxTokens: 8000, temperature: 0.2, effort, signal: abort.signal, messages,
        onDelta: d => step.think(d.totalContent || d.totalReasoning),
      });
      bump(model, label, res, pricing[model]);
      ms += res.elapsedMs; usd += costOf(res.usage, pricing[model]);
      report = parse(res);
      if (report) break;
      step.think(`(reply unreadable, finish=${res.finishReason}; retrying with reasoning off)`);
    }
    clearInterval(tick);
    step.meta(`${fmt.secs(ms)} · ${fmt.usd(usd)}`);
    step.hideThink();
    report ??= { verdict: 'unknown', issues: [], raw: res.content, finish: res.finishReason };
    if (report.verdict === 'unknown') step.el.classList.add('err');
    step.body(reportHtml(report));
    return report;
  } catch (e) { clearInterval(tick); step.el.classList.add('err'); step.meta('failed'); step.body(escapeHtml(e.message)); throw e; }
}

function reportHtml(report) {
  const items = (report.checklist || []).map(c => `<li class="${c.ok ? 'ok' : 'bad'}">${c.ok ? '✓' : '✗'} ${escapeHtml(c.feature)}${c.ok ? '' : ` <span class="muted">· ${escapeHtml(c.why || '')}</span>`}</li>`).join('');
  const issues = (report.issues || []).map(i => `<li class="sev-${escapeHtml(i.severity)}"><b>${escapeHtml(i.severity)}</b> ${escapeHtml(i.problem)}${i.fix ? `<br><span class="muted">fix: ${escapeHtml(i.fix)}</span>` : ''}</li>`).join('');
  const verdict = report.verdict === 'pass' ? 'Pass' : report.verdict === 'unknown' ? 'Unreadable reply' : 'Revise';
  return `<b class="${report.verdict === 'pass' ? 'ok' : 'warn'}">${verdict}</b>${report.score != null ? ` · score ${escapeHtml(report.score)}/10` : ''}${items ? `<ul>${items}</ul>` : ''}${issues ? `<ul>${issues}</ul>` : ''}`;
}

// ---------------------------------------------------------------- main loop
async function forge() {
  const request = $('prompt').value.trim();
  if (!request) return;
  const effort = $('effort').value, maxRounds = +$('rounds').value, inspector = $('inspector').value;
  abort = new AbortController();
  $('go').disabled = true; $('stop').disabled = false; $('stl').disabled = true; $('snap').disabled = true;
  $('timeline').innerHTML = ''; $('checks').innerHTML = ''; $('dims').textContent = ''; partGroup.clear();
  $('strip').innerHTML = ''; $('finale').classList.remove('on'); controls.autoRotate = false; $('share').disabled = true;
  history = []; stats = {}; current = null; lastCode = ''; roundsView = []; renderStats(); renderCode();
  runLog = { demo: 'forge', request, effort, inspector, startedAt: new Date().toISOString(), rounds: [] };
  const t0 = performance.now();
  let msg = `Design this part:\n\n${request}`;
  let outcome = 'max rounds reached';
  let fixes = 0;
  let minorLeft = 0;

  try {
    for (let round = 1; round <= maxRounds; round++) {
      $('roundLabel').textContent = `Round ${round} of ${maxRounds} · GLM-5.4 designing`;
      const { res, step } = await callGLM(msg, round === 1 ? 'GLM-5.4 designs the part' : `GLM-5.4 revises (round ${round})`, effort);
      const rec = { round, glm: { usage: res.usage, ms: res.elapsedMs } };
      runLog.rounds.push(rec);

      let design, part;
      try {
        design = parseDesign(res.content);
        part = buildPart(design.code);
      } catch (e) {
        step.body(`<span class="bad">Build failed:</span> ${escapeHtml(e.message)}${fixes < 2 ? ' <span class="muted">· sending the error back (does not use up a round)</span>' : ''}`);
        rec.error = e.message;
        msg = `The code failed when run:\n${e.message}\nFix it and reply again with the same two blocks (full code).`;
        if (fixes < 2) { fixes++; round--; }   // build errors get a free retry, up to 2 per run
        continue;
      }
      if (current) lastCode = current.code;
      current?.manifold?.delete?.();
      current = { manifold: part, code: design.code, spec: design.spec };
      renderCode();
      const geom = toGeometry(part);
      $('roundLabel').textContent = `Round ${round} of ${maxRounds} · printing preview`;
      await showPart(geom);
      const meas = measure(part, design.spec);
      renderChecks(meas.checks);
      $('dims').textContent = `${meas.m.dims.map(d => d.toFixed(1)).join(' × ')} mm · ${meas.m.volume_cm3.toFixed(1)} cm³`;
      $('stl').disabled = false;
      step.body(`<b>${escapeHtml(design.spec?.name || 'Part')}</b> · ${design.code.split('\n').length} lines of CAD code`);
      rec.measure = meas;
      rec.spec = design.spec;
      rec.code = design.code;

      $('roundLabel').textContent = `Round ${round} of ${maxRounds} · inspecting`;
      const sheet = renderInspectorSheet(geom, meas.m.dims);
      $('snapImg').src = sheet; $('snap').disabled = false;
      const report = await inspect(inspector, request, design.spec, meas, sheet);
      rec.inspection = report;

      const failed = meas.checks.filter(c => !c.pass);
      const nIssues = (report.issues || []).filter(i => i.severity !== 'low').length + failed.length;
      // Print-ready = all automatic checks pass and nothing blocking: no "high" issue and score >= 6
      // (or an outright "pass"). Remaining med/low issues are reported, not hidden.
      const highs = (report.issues || []).filter(i => i.severity === 'high').length;
      const minor = (report.issues || []).filter(i => i.severity !== 'high').length;
      const passed = failed.length === 0 && (report.verdict === 'pass' || report.verdict === 'unknown' || (highs === 0 && (report.score ?? 0) >= 6));
      addThumb(round, { geom, sheet, code: design.code, spec: design.spec, meas }, passed, passed ? (minor ? `ready · ${minor} minor` : 'pass ✓') : `${nIssues} issue${nIssues === 1 ? '' : 's'}`);
      if (passed) {
        minorLeft = report.verdict === 'pass' ? 0 : minor;
        outcome = report.verdict === 'unknown' ? `checks passed in round ${round} (inspector unreadable)` : `passed in round ${round}${minorLeft ? ` (${minorLeft} minor issue${minorLeft === 1 ? '' : 's'} left)` : ''}`;
        break;
      }
      if (round === maxRounds) break;
      msg = `Round ${round} feedback.\n\nAutomatic checks:\n${meas.checks.map(c => `${c.pass ? 'PASS' : 'FAIL'} ${c.name}: ${c.detail}`).join('\n')}\n\n` +
        `Inspector report (a vision model looking at ISO/FRONT/RIGHT/TOP renders):\n${JSON.stringify({ checklist: report.checklist, issues: report.issues }, null, 1)}\n\n` +
        `Fix every FAIL and every high/med issue. If you think an inspector issue is wrong, say so in "notes" and keep that part. Reply with the same two blocks (full updated code).`;
    }
  } catch (e) {
    if (e.name === 'AbortError') outcome = 'stopped'; else { outcome = 'error: ' + e.message; console.error(e); }
  }

  const total = Object.values(stats).reduce((a, s) => a + s.usd, 0);
  const wall = performance.now() - t0;
  $('roundLabel').textContent = `Done · ${outcome}`;
  if (current) {
    const roundsUsed = roundsView.filter(Boolean).length || runLog.rounds.length;
    const ok = outcome.startsWith('passed') || outcome.startsWith('checks passed');
    const toks = Object.values(stats).reduce((a, s) => a + s.out, 0);
    showFinale({ ok, roundsUsed, wall, total, toks, outcome, minorLeft });
  }
  const fin = addStep('sys', `Finished: ${outcome}`);
  fin.hideThink();
  fin.meta(`${fmt.secs(wall)} wall · ${fmt.usd(total)}`);
  runLog.outcome = outcome; runLog.wallMs = wall; runLog.totalUsd = total; runLog.stats = stats; runLog.finalCode = current?.code;
  const saved = await saveRun(runLog);
  if (saved) fin.body(`<span class="muted">Saved to ${escapeHtml(saved)}</span>`);
  $('go').disabled = false; $('stop').disabled = true;
}

function showFinale(f) {
  $('finale').innerHTML = `<div class="big">${f.ok ? `<em>Print-ready</em> in ${f.roundsUsed} round${f.roundsUsed === 1 ? '' : 's'}` : `Best after ${f.roundsUsed} rounds`}</div>${f.ok && f.minorLeft ? `<div class="muted" style="font-size:12.5px;margin-top:2px">${f.minorLeft} minor issue${f.minorLeft === 1 ? '' : 's'} left, none blocking</div>` : ''}
    <div class="row3"><span>${fmt.secs(f.wall)}<small>wall clock</small></span><span>${fmt.usd(f.total)}<small>total cost</small></span><span>${fmt.int(f.toks)}<small>tokens out</small></span><span>2<small>models · 1 API</small></span></div>`;
  $('finale').classList.add('on');
  controls.autoRotate = true; controls.autoRotateSpeed = 1.2;
  $('share').disabled = false;
  finalSummary = f;
}

// ---------------------------------------------------------------- replay a recorded run (free, no key)
/** Rebuilds a saved run from /examples/*.json: parts, reviews, costs and finale. No model calls. */
async function replay(path) {
  if (!/^\/examples\/[\w.-]+\.json$/.test(path)) throw new Error('replay only loads files from /examples/');
  const run = await (await fetch(path)).json();
  $('prompt').value = run.request || '';
  $('timeline').innerHTML = ''; $('strip').innerHTML = ''; $('finale').classList.remove('on');
  stats = run.stats || {}; renderStats();
  roundsView = []; current = null; lastCode = '';
  const recs = run.rounds || [];
  const lastOk = [...recs].reverse().find(r => !r.error);
  const ok = /^(passed|checks passed)/.test(run.outcome || '');
  const minorLeft = Number((run.outcome || '').match(/\((\d+) minor/)?.[1] || 0);
  for (const rec of recs) {
    const u = rec.glm?.usage || {};
    const g = addStep('glm', rec.round === 1 && !recs.slice(0, recs.indexOf(rec)).length ? 'GLM-5.4 designs the part' : `GLM-5.4 ${rec.error ? 'fixes its code' : 'revises'} (round ${rec.round})`);
    g.hideThink();
    g.meta(`${fmt.secs(rec.glm?.ms)} · ${fmt.int(reasoningTokens(u))} think + ${fmt.int((u.completion_tokens || 0) - reasoningTokens(u))} out tok`);
    if (rec.error) { g.body(`<span class="bad">Build failed:</span> ${escapeHtml(rec.error)}`); continue; }
    const code = rec.code || (rec === lastOk ? run.finalCode : null);
    let view = null;
    if (code) {
      const part = buildPart(code);
      const geom = toGeometry(part);
      await showPart(geom, { animate: false });
      const meas = rec.measure || measure(part, rec.spec);
      renderChecks(meas.checks);
      $('dims').textContent = `${meas.m.dims.map(d => d.toFixed(1)).join(' × ')} mm · ${meas.m.volume_cm3.toFixed(1)} cm³`;
      const sheet = renderInspectorSheet(geom, meas.m.dims);
      $('snapImg').src = sheet; $('snap').disabled = false; $('stl').disabled = false;
      if (current) lastCode = current.code;
      current = { manifold: part, code, spec: rec.spec };
      renderCode();
      view = { geom, sheet, code, spec: rec.spec, meas };
      g.body(`<b>${escapeHtml(rec.spec?.name || 'Part')}</b> · ${code.split('\n').length} lines of CAD code`);
    } else g.body('<span class="muted">Code for this round was not recorded.</span>');
    const r = addStep('ds', 'Reviewer checks the renders');
    r.hideThink(); r.meta('recorded');
    if (rec.inspection) r.body(reportHtml(rec.inspection));
    const ins = rec.inspection || {};
    const pass = rec === lastOk && /^(passed|checks passed)/.test(run.outcome || '');
    const n = (ins.issues || []).filter(i => i.severity !== 'low').length;
    await addThumb(rec.round, view, pass, pass ? (minorLeft ? `ready · ${minorLeft} minor` : 'pass ✓') : `${n} issue${n === 1 ? '' : 's'}`);
  }
  const toks = Object.values(stats).reduce((a, s) => a + (s.out || 0), 0);
  showFinale({ ok, roundsUsed: recs.filter(r => !r.error).length, wall: run.wallMs, total: run.totalUsd, toks, outcome: run.outcome, minorLeft });
  const fin = addStep('sys', `Recorded run: ${run.outcome}`);
  fin.hideThink(); fin.meta(`${fmt.secs(run.wallMs)} wall · ${fmt.usd(run.totalUsd || 0)}`);
  fin.body(`<span class="muted">Replayed from ${escapeHtml(path)}. No model calls were made.</span>`);
  $('roundLabel').textContent = 'Replay · recorded run';
}

// ---------------------------------------------------------------- evolution strip + share card
/** Crops the ISO quadrant out of the inspector sheet for a thumbnail. */
function isoThumb(sheet) {
  return new Promise(res => {
    const img = new Image();
    img.onload = () => { const c = document.createElement('canvas'); c.width = c.height = 256; c.getContext('2d').drawImage(img, 0, 30, 512, 482, 0, 0, 256, 256); res(c.toDataURL('image/png')); };
    img.src = sheet;
  });
}

async function addThumb(round, view, pass, caption) {
  roundsView[round] = view;
  const el = document.createElement('div');
  el.className = `th ${pass ? 'pass' : 'fail'}`;
  el.dataset.round = round;
  const src = view?.sheet ? await isoThumb(view.sheet) : null;
  el.innerHTML = `${src ? `<img src="${src}" alt="">` : '<div style="aspect-ratio:1;display:grid;place-items:center;color:var(--bad);font-size:28px">✗</div>'}<div class="cap"><span>R${round}</span><span class="${pass ? 'ok' : 'bad'}">${escapeHtml(caption)}</span></div>`;
  if (view) view.thumb = src;
  el.onclick = () => {
    if (!view) return;
    document.querySelectorAll('.strip .th').forEach(t => t.classList.toggle('on', t === el));
    showPart(view.geom, { frame: false, animate: false });
    renderChecks(view.meas.checks);
    $('snapImg').src = view.sheet;
  };
  $('strip').append(el);
}

function wrapText(ctx, text, x, y, maxW, lh, maxLines) {
  const words = text.split(/\s+/); let line = '', n = 0;
  for (const w of words) {
    const t = line ? line + ' ' + w : w;
    if (ctx.measureText(t).width > maxW && line) { ctx.fillText(line, x, y + n * lh); line = w; if (++n >= maxLines - 1) { ctx.fillText(line + ' …', x, y + n * lh); return; } }
    else line = t;
  }
  ctx.fillText(line, x, y + n * lh);
}

/** 1600×900 PNG: hero render, the round-by-round evolution, the numbers. Made for an X post. */
async function shareCard() {
  const W = 1600, H = 900;
  const c = document.createElement('canvas'); c.width = W; c.height = H;
  const ctx = c.getContext('2d');
  const grd = ctx.createLinearGradient(0, 0, W, H); grd.addColorStop(0, '#0b0d10'); grd.addColorStop(1, '#141a12');
  ctx.fillStyle = grd; ctx.fillRect(0, 0, W, H);
  // hero: always the 3/4 ISO angle, whatever the auto-rotate is showing
  const mesh = partGroup.children.find(c => c.isMesh);
  const saved = { pos: camera.position.clone(), target: controls.target.clone() };
  if (mesh) frameCamera(camera, controls, mesh.geometry, new THREE.Vector3(1, -1.15, 0.85));
  renderer.render(scene, camera);
  const hero = renderer.domElement;
  const hw = 900, hh = Math.min(780, hw * hero.height / hero.width);
  const sx = Math.max(0, (hero.width - hero.height * hw / hh) / 2);
  ctx.drawImage(hero, sx, 0, hero.width - 2 * sx, hero.height, 40, 60, hw, hh);
  ctx.strokeStyle = '#252c35'; ctx.lineWidth = 2; ctx.strokeRect(40, 60, hw, hh);
  camera.position.copy(saved.pos); controls.target.copy(saved.target); controls.update();
  // right column
  const X = 980;
  ctx.fillStyle = '#8b96a3'; ctx.font = '600 20px system-ui'; ctx.fillText('Nebius Token Factory · Part Forge', X, 92);
  ctx.fillStyle = '#e7ebef'; ctx.font = '700 44px system-ui';
  ctx.fillText(finalSummary?.ok ? 'Text → printable part' : 'Text → 3D part', X, 150);
  ctx.fillStyle = '#c9d1d9'; ctx.font = '22px system-ui';
  wrapText(ctx, `“${$('prompt').value.trim()}”`, X, 196, 580, 30, 5);
  // stats
  const s = finalSummary || {};
  const kpis = [[fmt.secs(s.wall), 'wall clock'], [fmt.usd(s.total || 0), 'total cost'], [`${s.roundsUsed || 0}`, `round${s.roundsUsed === 1 ? '' : 's'}`]];
  kpis.forEach(([v, k], i) => {
    const x = X + i * 200;
    ctx.fillStyle = '#c8f169'; ctx.font = '700 46px ui-monospace, Menlo, monospace'; ctx.fillText(v, x, 420);
    ctx.fillStyle = '#8b96a3'; ctx.font = '18px system-ui'; ctx.fillText(k, x, 448);
  });
  // evolution thumbnails
  if (s.ok && s.minorLeft) { ctx.fillStyle = '#8b96a3'; ctx.font = '17px system-ui'; ctx.fillText(`${s.minorLeft} minor inspector note${s.minorLeft === 1 ? '' : 's'} left, none blocking`, X, 476); }
  ctx.fillStyle = '#8b96a3'; ctx.font = '600 16px system-ui'; ctx.fillText('How it got there', X, 508);
  for (let i = 0; i < Math.min(4, roundsView.length - 1); i++) {
    const v = roundsView[i + 1]; const x = X + i * 150, y = 515;
    ctx.strokeStyle = v ? '#2d3541' : '#6a2d2d'; ctx.strokeRect(x, y, 136, 136);
    if (v?.thumb) { const img = new Image(); img.src = v.thumb; await img.decode(); ctx.drawImage(img, x, y, 136, 136); }
    else { ctx.fillStyle = '#ff7a7a'; ctx.font = '40px system-ui'; ctx.fillText('✗', x + 52, y + 82); }
    ctx.fillStyle = '#e7ebef'; ctx.font = '15px ui-monospace, Menlo'; ctx.fillText(`R${i + 1}`, x, y + 158);
  }
  // models
  ctx.font = '20px system-ui';
  ctx.fillStyle = '#8ab4ff'; ctx.fillText('● GLM-5.4 writes the CAD code', X, 735);
  ctx.fillStyle = '#ffb86b'; ctx.fillText('● DeepSeek V4.1 Flash FAST inspects the renders', X, 768);
  ctx.fillStyle = '#8b96a3'; ctx.font = '18px system-ui'; ctx.fillText('One API key. Code: Token Factory cookbook', X, 820);
  const a = document.createElement('a');
  a.href = c.toDataURL('image/png'); a.download = 'part-forge-card.png'; a.click();
}

// ---------------------------------------------------------------- wiring
if (new URLSearchParams(location.search).has('rec')) document.body.classList.add('rec');
$('share').onclick = shareCard;
$('presets').innerHTML = Object.keys(PRESETS).map(k => `<button class="chip" data-k="${escapeHtml(k)}">${escapeHtml(k)}</button>`).join('');
$('presets').onclick = e => { const k = e.target.dataset?.k; if (k) $('prompt').value = PRESETS[k]; };
$('go').onclick = forge;
$('stop').onclick = () => abort?.abort();
$('snap').onclick = () => $('snapImg').classList.toggle('on');
$('snapImg').onclick = () => $('snapImg').classList.remove('on');
$('stl').onclick = () => {
  const mesh = partGroup.children.find(c => c.isMesh);
  if (!mesh) return;
  const data = new STLExporter().parse(mesh, { binary: true });
  const a = document.createElement('a');
  a.href = URL.createObjectURL(new Blob([data], { type: 'model/stl' }));
  a.download = `${(current?.spec?.name || 'part').replace(/\W+/g, '-').toLowerCase()}.stl`;
  a.click();
};

$('roundLabel').textContent = 'loading CAD kernel…';
[wasm, pricing] = await Promise.all([Module().then(m => { m.setup(); return m; }), getPricing()]);
// Forgiving aliases for method names models often reach for (e.g. part.union(other)).
// (Instances inherit from the wasm binding's prototype, not the JS wrapper's, so patch a real instance's.)
for (const sample of [wasm.Manifold.cube([1, 1, 1]), wasm.CrossSection.square([1, 1])]) {
  const P = Object.getPrototypeOf(sample);
  sample.delete();
  P.union ??= function (o) { return this.add(o); };
  P.difference ??= function (o) { return this.subtract(o); };
  P.intersection ??= function (o) { return this.intersect(o); };
}
$('roundLabel').textContent = 'ready';
fetch('/api/config').then(r => r.json()).then(c => { if (!c.hasKey) { $('nokey').hidden = false; $('go').disabled = true; } }).catch(() => {});
const replayPath = new URLSearchParams(location.search).get('replay');
if (replayPath) replay(replayPath).catch(e => { $('roundLabel').textContent = 'Replay failed: ' + e.message; console.error(e); });
// expose for debugging / scripted runs
window.forgeDebug = { buildPart, measure, get current() { return current; }, get stats() { return stats; } };
