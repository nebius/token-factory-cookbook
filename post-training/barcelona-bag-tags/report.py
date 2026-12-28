"""Build a standalone browser view of the recorded comparison. No model calls."""

import csv
import hashlib
import json
from pathlib import Path
from string import ascii_uppercase

HERE = Path(__file__).resolve().parent
CSV_SHA256 = "38eb02e2c855934e40189e5c9acde06ea5604bda285e9f2680d66106e260abd5"
READERS = {
    "astra": "Astra 6.3",
    "fable": "Fable 5.2",
    "stock": "Qwen3-0.6B base",
    "tuned": "Qwen3-0.6B fine-tuned",
}
TAG = ("C038", "D024", "A026")


def read_rows(path):
    # Normalize checkout line endings before verifying this dated recording.
    text = path.read_text(encoding="ascii")
    if hashlib.sha256(text.encode()).hexdigest() != CSV_SHA256:
        raise ValueError("Restore the original recorded.csv for this dated comparison.")
    rows = list(csv.DictReader(text.splitlines()))
    ids = [f"{group}{i:03}" for group in "ABCD" for i in range(1, 41)]
    if [row["id"] for row in rows] != ids:
        raise ValueError("Expected four ordered batches of 40 scans.")
    for row in rows:
        if any(len(row[k]) != 1 or row[k] not in ascii_uppercase for k in ("label", *READERS)):
            raise ValueError("Invalid recorded prediction.")
    return rows


def render(rows):
    by_id = {row["id"]: row for row in rows}
    target = "".join(by_id[i]["label"] for i in TAG)
    scores = []
    for key, name in READERS.items():
        hits = sum(row[key] == row["label"] for row in rows)
        percent = hits * 100 / len(rows)
        tag = "".join(by_id[i][key] for i in TAG)
        tiles = "".join(
            f'<span class="tile{" hit" if letter == expected else ""}">{letter}</span>'
            for letter, expected in zip(tag, target)
        )
        scores.append(f"""
        <tr class="{key}">
          <th scope="row">{name}</th>
          <td><div class="tiles" role="img" aria-label="{tag}">{tiles}</div></td>
          <td class="hits"><div class="measure">
            <div class="track"><div style="width:{percent}%"></div></div>
            <span><b>{hits}</b> / {len(rows)}</span>
          </div></td>
          <td class="accuracy">{percent:.1f}%</td>
        </tr>""")
    return (HTML.replace("@SCORES@", "".join(scores))
            .replace("@DEST@", target)
            .replace("@IDS@", " · ".join(TAG))
            .replace("@READERS@", json.dumps(READERS))
            .replace("@ROWS@", json.dumps(rows, separators=(",", ":"))))


HTML = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>Barcelona bag tags · Four readers</title>
<style>
:root{--navy:#10233a;--ink:#11283d;--lime:#ceff65;--paper:#f7f6f0;--rule:#d7ddda;
  --gray:#506374;--teal:#14735d;--mono:ui-monospace,'SFMono-Regular',Consolas,monospace}
*{box-sizing:border-box}
body{margin:0;color:var(--ink);background:var(--paper);font:16px/1.45 -apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif;font-variant-numeric:tabular-nums}
.wrap{width:min(92%,1160px);margin:auto}
h1,h2,p{margin:0}
header{background:var(--navy);color:var(--paper)}
.upper,thead,.caption{font:600 12px/1.35 var(--mono);letter-spacing:.09em;text-transform:uppercase}
.mast,.hero,.nav,.actions,.label,.ticket,.measure,.tiles{display:flex;align-items:center}
.mast,.hero,.nav,.measure{justify-content:space-between}
.mast{padding:17px 0;border-bottom:1px solid #405062;gap:16px}
.label{gap:12px}
.mast .label{color:var(--lime);font-size:14px}
.mast time{color:#dee6ea}
.hero{gap:34px;padding:29px 0 33px}
h1{font-size:clamp(36px,4.7vw,63px);line-height:1.05;letter-spacing:-.047em;font-weight:660}
.hero p{color:#d2dce4;font-size:clamp(16px,1.48vw,19px);max-width:61ch;margin-top:13px}
.ticket{background:var(--paper);color:var(--navy);border-radius:9px;position:relative;flex-shrink:0}
.code{padding:15px 24px 13px;min-width:198px}
.code strong{font-size:63px;letter-spacing:.01em;line-height:1.08;font-weight:800}
.code .upper{font-size:11px}
.stub{position:relative;display:grid;place-items:center;align-self:stretch;width:70px;border-left:2px dashed #a9b5af}
.stub:before,.stub:after{content:"";position:absolute;left:-10px;width:18px;height:18px;background:var(--navy);border-radius:50%}
.stub:before{top:-9px}.stub:after{bottom:-9px}
.stripes{width:36px;height:80%;background:repeating-linear-gradient(var(--navy) 0 2px,transparent 2px 4px,var(--navy) 4px 9px,transparent 9px 11px,var(--navy) 11px 12px,transparent 12px 15px,var(--navy) 15px 18px,transparent 18px 22px)}
table{border-collapse:collapse;width:100%;table-layout:fixed;margin-top:17px}
th,td{text-align:left;padding:11px 20px;border-bottom:1px solid var(--rule)}
thead th{color:var(--gray);font-weight:600;white-space:nowrap}
thead th:nth-child(1){width:29%}thead th:nth-child(2){width:21%}thead th:nth-child(4){width:16%}
th:last-child,.accuracy{text-align:right}
tbody th{font-weight:610;font-size:clamp(17px,1.7vw,22px);letter-spacing:-.025em}
.tiles{gap:5px}
.tile{display:grid;place-items:center;width:34px;height:41px;border-radius:4px;font:650 25px var(--mono);
  color:white;background:linear-gradient(#172d46 49%,#07172a 49% 51%,#10233a 51%)}
.tile.hit{color:var(--lime)}
.measure{gap:18px;font:16px var(--mono);color:var(--gray);white-space:nowrap}
.measure b{font-size:20px;color:var(--navy)}
.track{flex:1;background:#dce3e1;border-radius:2px}
.track div{height:9px;background:#52728d;border-radius:2px}
.accuracy{font-size:25px;font-weight:650;letter-spacing:-.025em}
.tuned{background:#e4f2d8}.tuned .track{background:#c4dbbc}.tuned .track div{background:var(--teal)}
.caption{font-weight:500;color:var(--gray);letter-spacing:.025em;padding:15px 0;display:flex;gap:10px 20px;flex-wrap:wrap;justify-content:space-between}
section{margin:35px 0 28px}
h2{font-size:30px;letter-spacing:-.035em}
.nav,.actions{gap:12px;flex-wrap:wrap}
button,select{font:inherit;color:var(--ink);background:white;padding:8px 12px;border:1px solid #b6c3c9;border-radius:6px;cursor:pointer}
button:hover,select:hover{border-color:var(--teal)}button:disabled{opacity:.5;cursor:default}
:focus-visible{outline:3px solid var(--teal);outline-offset:3px}
#scan{font-family:var(--mono)}
#result{display:grid;grid-template-columns:repeat(5,1fr);background:white;border:1px solid var(--rule);border-radius:8px;margin-top:18px;overflow:hidden}
#result div{display:grid;align-content:space-between;padding:14px 18px;gap:9px;border-left:1px solid var(--rule);font-size:15px}
#result div:first-child{color:white;background:var(--navy);border:0}
#result strong{font:650 29px var(--mono)}
#result small{font:600 14px/1.25 system-ui,sans-serif;vertical-align:middle}
.yes{color:var(--teal)}.no{color:#aa3a24}
#note,footer{font-size:15px;color:var(--gray)}#note{margin-top:13px}
footer{border-top:1px solid var(--rule);padding:20px 0 36px}
@media(max-width:950px){
  th,td{padding:10px}.measure{font-size:14px;gap:10px}.tile{width:29px;height:37px}
  .code{padding:12px 16px;min-width:0}.stub{width:55px}.code strong{font-size:48px}
  #result div{padding:14px}
}
@media(max-width:740px){
  .mast{align-items:start}.mast time{font-size:10px;text-align:right;max-width:14ch}
  .hero{flex-wrap:wrap;padding:21px 0;gap:17px}.hero p{line-height:1.4}
  .ticket{width:100%;justify-content:space-between}.code{display:flex;align-items:center;gap:12px;flex-wrap:wrap}
  .code strong{order:-1;font-size:32px}.code div:last-child{display:none}
  .track{display:none}.tile{width:22px;height:30px;font-size:18px}.tiles{gap:2px}
  .measure{font-size:12px;justify-content:center}.measure b{font-size:15px}
  th,td{padding:10px 3px}thead th{font-size:10px;letter-spacing:.01em;white-space:normal}
  tbody th{font-size:14px;line-height:1.3}.accuracy{font-size:17px}
  thead th:nth-child(1){width:32%}thead th:nth-child(2){width:24%}thead th:nth-child(4){width:19%}
  thead th:nth-child(3){text-align:center}
  .caption{font-size:11px;gap:4px}section{margin-top:16px}
  #result{grid-template-columns:repeat(2,1fr)}
  #result div{border-top:1px solid var(--rule)}
  #result div:first-child{grid-column:1/-1;display:flex;align-items:center;justify-content:space-between}
  .actions{gap:6px}button,select{font-size:14px;padding:9px}
}
@media(max-width:380px){
  .tile{width:18px}.accuracy{font-size:15px}tbody th{font-size:13px}.measure{font-size:11px}
}
</style>
</head>
<body>
<header>
  <div class="wrap">
    <div class="mast upper">
      <div class="label"><svg width="28" height="26" viewBox="0 0 28 26" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true">
        <rect x="2" y="6" width="24" height="16" rx="3"/><path d="M10 6V2h8v4M8 6v16M20 6v16M6 23v2M22 23v2"/>
      </svg>Bag tag lab</div>
      <time datetime="2026-12-22">Recorded run · 22 Dec 2026</time>
    </div>
    <div class="hero">
      <div>
        <h1>One tag, four readers</h1>
        <p>Three hand-picked letters spell BCN for Barcelona. The scores below cover all 160 held-out letters, each represented by 16 measurements.</p>
      </div>
      <div class="ticket">
        <div class="code">
          <div class="upper">Barcelona</div>
          <strong>@DEST@</strong>
          <div class="upper">@IDS@</div>
        </div>
        <div class="stub" aria-hidden="true"><div class="stripes"></div></div>
      </div>
    </div>
  </div>
</header>
<main class="wrap">
  <table aria-label="Selected tag predictions and accuracy on the full test">
    <thead><tr><th scope="col">Reader</th><th scope="col">Selected tag</th>
      <th scope="col">Correct letters</th><th scope="col">Accuracy</th></tr></thead>
    <tbody>@SCORES@</tbody>
  </table>
  <div class="caption"><span>Highlighted letters match the tag</span><span>4 batches × 40 letters · 22 Dec 2026</span></div>
  <section aria-labelledby="inspect">
    <div class="nav">
      <h2 id="inspect">Inspect a scan</h2>
      <div class="actions">
        <select id="filter" aria-label="Filter scans"></select>
        <button id="prev" type="button" aria-label="Previous scan">←</button>
        <select id="scan" aria-label="Select a scan"></select>
        <button id="next" type="button" aria-label="Next scan">→</button>
      </div>
    </div>
    <div id="result" aria-live="polite"></div>
    <p id="note"></p>
    <noscript>Enable JavaScript to inspect individual scans.</noscript>
  </section>
  <footer>These are recorded classifications of individual letters from the UCI Letter Recognition dataset.
  The bag tag is an illustration. The models received numerical measurements.
  Astra and Fable saw 78 labeled examples. Both Qwen readers used the same threshold encoding,
  and the fine-tuned reader learned from 14,671 training examples on Nebius Token Factory.</footer>
</main>
<script>
const rows = @ROWS@;
const readers = @READERS@;
const get = id => document.getElementById(id);
const filter = get('filter'), scan = get('scan');
const groups = [
  ['All scans', rows],
  ['Tuned Qwen errors', rows.filter(r => r.tuned !== r.label)],
  ['Fixed by tuning', rows.filter(r => r.stock !== r.label && r.tuned === r.label)],
  ['Regressed after tuning', rows.filter(r => r.stock === r.label && r.tuned !== r.label)],
  ['All readers agree', rows.filter(r => new Set(Object.keys(readers).map(k => r[k])).size === 1)],
  ['Selected tag', '@IDS@'.split(' · ').map(id => rows.find(r => r.id === id))]
];
function draw() {
  const pool = groups[filter.selectedIndex][1];
  const i = scan.selectedIndex;
  const row = pool[i];
  get('prev').disabled = i <= 0;
  get('next').disabled = i + 1 >= pool.length;
  get('result').replaceChildren();
  for (const [key, name] of Object.entries({label:'Expected letter', ...readers})) {
    const block = document.createElement('div');
    block.textContent = name;
    const value = document.createElement('strong');
    value.textContent = row[key];
    if (key !== 'label') {
      const hit = row[key] === row.label;
      const verdict = document.createElement('small');
      verdict.textContent = hit ? '  Match' : '  Miss';
      verdict.className = hit ? 'yes' : 'no';
      value.append(verdict);
    }
    block.append(value);
    get('result').append(block);
  }
  const held = pool.length;
  get('note').textContent = `Scan ${i + 1} of ${held} in this view. Filtering never changes the scores above.`;
}
function refresh() {
  const pool = groups[filter.selectedIndex][1];
  scan.replaceChildren(...pool.map(r => new Option(r.id, r.id)));
  draw();
}
groups.forEach(([label, pool], i) => {
  const option = new Option(`${label} (${pool.length})`, i);
  option.disabled = !pool.length;
  filter.add(option);
});
filter.onchange = refresh;
scan.onchange = draw;
get('prev').onclick = () => { scan.selectedIndex--; draw(); };
get('next').onclick = () => { scan.selectedIndex++; draw(); };
refresh();
</script>
</body>
</html>
"""


def main():
    rows = read_rows(HERE / "recorded.csv")
    path = HERE / "runs" / "report.html"
    path.parent.mkdir(exist_ok=True)
    path.write_text(render(rows), encoding="utf-8")
    print(f"Recorded comparison ready at {path.as_uri()}")


if __name__ == "__main__":
    main()
