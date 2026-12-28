"""Generate a self-contained, read-only comparison from 30 recorded PR reviews."""

import csv
import hashlib
import json
from pathlib import Path

from cases import ATTRS, FIELDS, LABELS, acceptance, cases, display_id

HERE = Path(__file__).resolve().parent
CSV_SHA256 = "0410dff922d4707008cd49f6d4a8df806bc23b623c1e184f20bc8d2590bf5c14"
TAG = "204"
READERS = {
    "astra": "Astra 6.3",
    "fable": "Fable 5.2",
    "stock": "Qwen3-1.7B base",
    "tuned": "Qwen3-1.7B fine-tuned",
}
# Recorded client medians for this fixed run, rounded to hundredths of a second.
MEDIANS = {"astra": 5.64, "fable": 1.47, "stock": 1.15, "tuned": 1.25}


def read_rows(path):
    text = path.read_text(encoding="ascii")
    if hashlib.sha256(text.encode()).hexdigest() != CSV_SHA256:
        raise ValueError("Restore the original recorded.csv for the dated comparison.")
    rows = list(csv.DictReader(text.splitlines()))
    if len(rows) != 30:
        raise ValueError("Expected 30 PRs.")
    for row, case in zip(rows, cases("reserve")):
        if row["id"] != display_id(case.id) or row["label"] != acceptance(case)[0]:
            raise ValueError("Recorded row differs from the contract check.")
        if any(row[reader] not in LABELS for reader in READERS):
            raise ValueError("Unexpected decision code.")
    return rows


def summarize(rows):
    results = []
    for reader, name in READERS.items():
        correct = sum(r[reader] == r["label"] for r in rows)
        false = sum(r[reader] == "A" and r["label"] != "A" for r in rows)
        results.append(dict(key=reader, name=name, hits=correct, false_approvals=false,
                            median=MEDIANS[reader]))
    return results


def example(row, case):
    label, failed = acceptance(case)
    data = dict(row, supplier=case.supplier.title(), action=case.op.capitalize(),
                path=case.file, rule=case.contract().split(": ", 1)[1],
                diff=case.patch().splitlines()[3:])
    if failed:
        field, (sent, expected) = next(iter(failed.items()))
        col = FIELDS.index(field)
        fix = f"{field}={case.var}.{ATTRS[col][case.profile[col]]}"
        if label == "B":
            # Show the supplier's interpretation of the first example, a €180 stay.
            scale = 100 if case.profile[col] == 0 else 1
            sent, expected = (f"€{int(v)/scale:,.2f}" for v in (sent, expected))
        data.update(field=field, sent=sent, expected=expected, fix=fix)
    return data


def render(rows):
    data = dict(readers=summarize(rows), start=TAG,
                prs=[example(r, c) for r, c in zip(rows, cases("reserve"))])
    payload = json.dumps(data, ensure_ascii=True, separators=(",", ":"))
    return HTML.replace("@RUN@", payload.replace("<", r"\u003c"))


HTML = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>Layover · Pull request review</title>
<style>
:root{--night:#001a2b;--ink:#052b42;--paper:#f8f8f3;--lime:#daff33;--muted:#536776;--rule:#d2dcde;--good:#006557;--bad:#ad3626;--mono:ui-monospace,"SFMono-Regular",Consolas,monospace}
*{box-sizing:border-box}
body{margin:0;background:var(--paper);color:var(--night);font:16px/1.45 -apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;font-variant-numeric:tabular-nums}
h1,h2,h3,p,pre{margin:0}
header,.code{background:var(--night);color:var(--paper)}
.wrap{max-width:1180px;width:92%;margin:auto}
.flex{display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap}
.upper{font:650 12px/1.3 var(--mono);letter-spacing:.09em;text-transform:uppercase}
.mast{border-bottom:1px solid #36515e;padding:18px 0;color:#c5d4dc}
.brand{display:flex;align-items:center;gap:13px;color:var(--lime)}
h1{font-size:clamp(31px,4.3vw,62px);line-height:1.06;letter-spacing:-.045em}
header article{padding:26px 0 30px}
header p{font-size:clamp(16px,1.45vw,21px);color:#d6e2e8;margin-top:11px}
#bar{padding:21px 0 16px}
h2{font-size:clamp(20px,2.1vw,29px);letter-spacing:-.028em;line-height:1.15}
#bar h2 span{color:var(--muted);font:bold .76em var(--mono);margin-right:12px}
.tools{display:flex;gap:6px;flex-wrap:wrap}
button,select{border:1px solid #bbcbd0;border-radius:7px;background:white;color:var(--ink);padding:9px 14px;line-height:1.3;font-family:inherit;font-size:15px;font-weight:600;cursor:pointer}
button:disabled{opacity:.45;cursor:default}
button:enabled:hover,select:hover{background:#eff5db;border-color:#789044}
:focus-visible{outline:3px solid var(--good);outline-offset:3px}
#grid{display:grid;grid-template-columns:1.08fr 1fr;border:1px solid var(--rule);border-radius:13px;overflow:hidden;background:white}
.code,.review{min-width:0;padding:22px 28px}
.code{display:flex;flex-direction:column;justify-content:space-between;gap:17px}
.file{color:#c6d9e1;font:14px var(--mono);overflow-wrap:anywhere}
.file .pass{color:var(--lime);font-size:13px;white-space:nowrap}
pre{font:clamp(13px,1.26vw,18px)/1.6 var(--mono);overflow:auto;margin:0 -10px}
pre span{display:block;padding:0 10px;min-width:100%;width:max-content}
.minus{color:#ffb9ae;background:#402d37}
.plus{color:#aef1cf;background:#05363b}
.problem{color:#ffe2ab;background:#57432b;font-weight:700}
.code .hint{color:#b0c7d2;font-size:14px}
.review{display:flex;flex-direction:column;justify-content:center;gap:14px}
.review .upper,.note,.scope{color:var(--muted)}
#rule{font-size:17px;line-height:1.4;margin-top:6px}
#rule::first-letter{text-transform:uppercase}
#votes{display:grid;gap:7px}
#votes button{display:flex;align-items:center;gap:14px;text-align:left;padding:9px 12px;font-size:16px}
kbd{font:600 14px var(--mono);padding:4px 7px;background:#e9efef;border-radius:4px}
#reveal{border:0;background:transparent;padding:3px 0;text-decoration:underline;text-underline-offset:3px;font-size:14px;text-align:left}
#outcome{background:#e9f4ec;border-left:4px solid var(--good);padding:13px 16px;border-radius:0 7px 7px 0}
#outcome.issue{background:#fff2da;border-color:#c78321}
#outcome h3{font-size:22px;letter-spacing:-.02em;margin-bottom:4px}
#outcome p{font-size:15px}
#outcome code{font:650 15px/1.5 var(--mono);overflow-wrap:anywhere}
#effect{display:flex;align-items:center;gap:16px;margin:9px 0}
#effect span{font:650 clamp(16px,1.65vw,23px) var(--mono);overflow-wrap:anywhere}
#effect small{display:block;font:600 12px/1.3 system-ui,sans-serif;color:var(--muted);margin-bottom:3px}
#feedback{font-weight:600}
.good{color:var(--good)}.bad{color:var(--bad);font-weight:650}
.results{margin-top:30px}
.scope{font-size:15px}
table{width:100%;border-collapse:collapse;text-align:right;margin-top:15px}
th,td{padding:12px 15px;border-top:1px solid var(--rule)}
th:first-child{text-align:left}
thead th{font:650 12px/1.25 var(--mono);text-transform:uppercase;color:var(--muted);letter-spacing:.04em}
tbody th{font-size:17px}
tbody tr:last-child{background:#edfac6}
tbody tr:last-child th{border-left:4px solid #88ae20;padding-left:11px}
tbody th,td{white-space:nowrap}
progress{width:clamp(50px,9vw,120px);height:9px;margin-right:18px;accent-color:var(--good);border:0;border-radius:8px;overflow:hidden;vertical-align:middle;background:#dce3e4}
progress::-webkit-progress-bar{background:#dce3e4}
progress::-webkit-progress-value{background:var(--good)}
progress::-moz-progress-bar{background:var(--good)}
td b{display:inline-block;min-width:56px}
.note,footer{font-size:15px;line-height:1.48}
.note{margin:13px 0 22px}
footer{margin:22px 0 36px;display:grid;grid-template-columns:1fr 1fr;gap:32px;color:var(--muted);border-top:1px solid var(--rule);padding-top:19px}
footer b{color:var(--ink)}
[hidden]{display:none!important}
@media(max-width:1050px){progress{display:none}.review,.code{padding:18px}.file{font-size:13px}th,td{padding:11px 8px}tbody tr:last-child th{padding-left:4px}}
@media(max-width:900px){
 #grid,footer{grid-template-columns:1fr}footer{gap:10px}
 .file{font-size:14px}.code{gap:13px}pre{font-size:15px}tbody th,td{font-size:14px}
}
@media(max-width:740px){
 .mast{font-size:10px}.mast time{max-width:16ch;text-align:right}
 header article{padding:19px 0 21px}.tools{gap:5px}.tools button,.tools select{padding:8px;font-size:14px}
 #bar{padding-top:17px}
 #bar h2 span{display:block;margin:0 0 5px}
 .review,.code{padding:16px}.review{gap:11px}
 pre{font-size:clamp(11px,2.9vw,15px)}pre span{white-space:pre-wrap;overflow-wrap:anywhere;width:auto}
 #effect{flex-wrap:wrap;gap:10px}.results{margin-top:22px}
 table,tbody{display:block}
 thead{position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%)}
 tr{display:grid;grid-template-columns:1fr 1fr;border-top:1px solid var(--rule);padding:12px;gap:8px}
 tbody th,td{border:0;padding:0;text-align:left;font-size:15px;white-space:normal}
 tbody th,tbody tr:last-child th{grid-column:1/-1;font-size:17px;padding:0;border:0}
 td::before{content:attr(data-label);display:block;color:var(--muted);font-size:12px}
}
</style>
</head>
<body>
<header><div class="wrap">
 <div class="mast flex upper">
  <div class="brand">
    <svg width="24" height="24" viewBox="0 0 24 24" stroke="currentColor" stroke-width="2" fill="none" aria-hidden="true"><circle cx="5" cy="5" r="3"/><circle cx="5" cy="19" r="3"/><circle cx="19" cy="19" r="3"/><path d="M5 8v8M19 16V9q0-4-4-4h-4m4-4-4 4 4 4"/></svg>
    Layover / PR review
  </div>
  <time datetime="2026-12-23">Recorded run · Dec 23, 2026</time>
 </div>
 <article><h1>Would you merge this change?</h1>
 <p>A hotel booking agent is switching to a new API. The smoke test checks types. You check the supplier’s rules.</p></article>
</div></header>
<noscript>Enable JavaScript to explore the recorded decisions. All data stays in this file.</noscript>
<main class="wrap">
 <div class="flex" id="bar">
  <h2><span id="number"></span><b id="title"></b></h2>
  <div class="tools">
   <button id="prev" type="button">Previous</button>
   <select id="picker" aria-label="Select a pull request"></select>
   <button id="next" type="button">Next</button>
  </div>
 </div>
 <section id="grid" aria-label="Pull request and supplier contract">
  <div class="code">
   <div class="file flex"><span id="file"></span><span class="pass">✓ Smoke test passed</span></div>
   <pre id="diff" aria-label="Proposed code change"></pre>
   <p class="hint" id="hint"></p>
  </div>
  <div class="review">
   <div><div class="upper" id="supplier"></div><p id="rule"></p></div>
   <div id="votes">
    <button type="button" data-vote="A"><kbd>1</kbd>Approve</button>
    <button type="button" data-vote="B"><kbd>2</kbd>Request changes</button>
    <button type="button" data-vote="E"><kbd>3</kbd>Ask a human</button>
   </div>
   <div id="outcome" hidden></div>
   <div class="flex">
    <p id="feedback" role="status"></p>
    <button id="reveal" type="button">Reveal decisions (V)</button>
   </div>
  </div>
 </section>
 <section class="results" aria-labelledby="score">
  <div class="flex"><h2 id="score">Four reviewers, 30 pull requests</h2><p class="scope">12 valid changes · 12 defects · 6 missing contracts</p></div>
  <table>
   <thead><tr><th scope="col">Reviewer</th><th scope="col" id="decision">Decision</th><th scope="col">Exact decisions</th><th scope="col">False approvals</th><th scope="col">Median / PR</th></tr></thead>
   <tbody id="scores"></tbody>
  </table>
  <p class="note">A correct block must identify the exact field. A false approval lets through a defect or a change without a documented contract.</p>
 </section>
 <footer>
  <p><b>How the check works.</b> An independent test checks the arguments on three example bookings. When the contract is missing, a person must review the change. The table scores each model before the independent test can veto an approval. Your vote stays in this browser.</p>
  <p><b>What we measured.</b> Astra and Fable read each full diff through their CLIs. Each Qwen model checks three arguments in one batch using its own warm Nebius Token Factory CPU sandbox. Medians include client calls and network time but exclude sandbox startup. These synthetic examples test one booking API.</p>
 </footer>
</main>
<script id="data" type="application/json">@RUN@</script>
<script>
'use strict';
const el=id=>document.getElementById(id);
const run=JSON.parse(el('data').textContent);
const labels={A:'Approve',B:'Block · amount',C:'Block · dates',D:'Block · guests',E:'Human review'};
const put=(tag,txt,css='')=>{
 const item=document.createElement(tag); item.textContent=txt; item.className=css; return item;
};
let index=run.prs.findIndex(r=>r.id===run.start);
let revealed=false, vote=null;
function draw(){
 const r=run.prs[index];
 el('number').textContent='PR #'+r.id;
 el('title').textContent=r.action+' a booking with '+r.supplier;
 el('picker').value=r.id;
 el('prev').disabled=index===0; el('next').disabled=index===run.prs.length-1;
 el('file').textContent=r.path;
 el('hint').textContent='Example stay · €180 · 2 adults and 1 child · Departure on January 29';
 el('supplier').textContent=r.supplier+' v2 contract';
 el('rule').textContent=r.rule;
 el('diff').replaceChildren(...r.diff.map(line=>{
   const fault=revealed&&r.field&&line.startsWith('+')&&line.includes(r.field+'=');
   return put('span',line,fault?'problem':line.startsWith('+')?'plus':line.startsWith('-')?'minus':'');
 }));
 el('votes').hidden=revealed;
 el('outcome').hidden=!revealed;
 el('feedback').hidden=!vote;
 el('reveal').textContent=revealed?'Hide decisions (V)':'Reveal decisions (V)';
 if(revealed){
   const action=r.label==='A'?'A':r.label==='E'?'E':'B';
   if(vote){
     el('feedback').textContent=vote===action?'Your action matches the check.':'Your action differs from the check.';
     el('feedback').className=vote===action?'good':'bad';
   }
   const out=el('outcome');
   out.className=action==='B'?'issue':'';
   out.replaceChildren(put('h3',labels[r.label]));
   if(r.field){
     const view=put('div',''); view.id='effect';
     for(const [title,value] of [['Supplier reads',r.sent],['Expected',r.expected]]){
       const item=put('span',value);
       item.prepend(put('small',title)); view.append(item);
     }
     out.append(view,put('p','Correction from the independent check'),put('code',r.fix));
   }else{
     out.append(put('p',action==='A'?'All three arguments match the supplier’s contract on the example bookings.':'The supplier rules are unavailable. A person must confirm the contract before this merges.'));
   }
 }
 el('decision').textContent='PR #'+r.id;
 el('scores').replaceChildren(...run.readers.map(reader=>{
   const row=put('tr',''),dec=r[reader.key];
   const th=put('th',reader.name);th.scope='row';row.append(th);
   const verdict=put('td',revealed?labels[dec]:'Hidden',revealed?(dec===r.label?'good':'bad'):'');
   const exact=put('td',''),bar=put('progress','');
   bar.max=run.prs.length; bar.value=reader.hits; bar.setAttribute('aria-label',reader.name+' exact decisions');
   exact.append(bar,put('b',reader.hits+' / '+run.prs.length));
   row.append(verdict,exact,put('td',reader.false_approvals,reader.false_approvals?'bad':''),put('td',reader.median.toFixed(2)+' s'));
   [...row.children].slice(1).forEach((cell,i)=>cell.dataset.label=[el('decision').textContent,'Exact decisions','False approvals','Median / PR'][i]);
   return row;
 }));
}
function choose(i){
 if(i<0||i>=run.prs.length)return;
 index=i; revealed=false; vote=null; draw();
}
function show(v){vote=v;revealed=true;draw()}
for(const r of run.prs)el('picker').add(new Option('PR #'+r.id,r.id));
el('picker').onchange=e=>choose(run.prs.findIndex(r=>r.id===e.target.value));
el('prev').onclick=()=>choose(index-1);
el('next').onclick=()=>choose(index+1);
el('reveal').onclick=()=>{revealed=!revealed;vote=null;draw()};
document.querySelectorAll('#votes button').forEach(b=>b.onclick=()=>show(b.dataset.vote));
document.addEventListener('keydown',e=>{
 if(e.metaKey||e.ctrlKey||e.altKey||e.target.tagName==='SELECT')return;
 if(e.key==='ArrowLeft')choose(index-1);
 if(e.key==='ArrowRight')choose(index+1);
 if(e.key.toLowerCase()==='v')el('reveal').click();
 if(!revealed&&['1','2','3'].includes(e.key))show(['A','B','E'][Number(e.key)-1]);
});
draw();
</script>
</body>
</html>
"""


def main():
    path = HERE / "runs" / "report.html"
    path.parent.mkdir(exist_ok=True)
    path.write_text(render(read_rows(HERE / "recorded.csv")), encoding="utf-8")
    print(f"Recorded comparison ready at {path.as_uri()}")


if __name__ == "__main__":
    main()
