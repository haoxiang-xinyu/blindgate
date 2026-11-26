"""Render an offline, single-file Studio from structured verification evidence."""

import json
from pathlib import Path


_PAGE = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>BlindGate Studio</title>
<style>
:root{color-scheme:dark;--ground:#0A0B0E;--panel:#111319;--border:#292d38;--text:#f4f4f6;--muted:#a6adbb;--green:#c8fb8c;--red:#ffac9f;--blue:#aebcff;--mono:ui-monospace,Consolas,monospace}
*{box-sizing:border-box}body{margin:0;background:var(--ground);color:var(--text);font:16px/1.55 system-ui,sans-serif}
main{max-width:1300px;margin:auto;padding:0 clamp(16px,4vw,60px) 66px}
header{display:flex;justify-content:space-between;align-items:center;min-height:74px;border-bottom:1px solid var(--border);color:var(--muted);font:12px var(--mono);letter-spacing:.09em}
header strong{display:flex;align-items:center;gap:11px;color:var(--text);font-size:14px}
.logo{width:14px;height:14px;border:1px solid var(--green);transform:rotate(45deg);box-shadow:inset 0 0 0 3px var(--ground);background:var(--green)}
.hero{display:grid;grid-template-columns:1.15fr 1fr;gap:32px;align-items:end;padding:56px 0 39px;border-bottom:1px solid var(--border)}
h1,h2,h3,p{margin:0}h1{font-size:clamp(46px,7vw,101px);font-weight:650;line-height:.94;letter-spacing:-.075em}
.hero p,.sub{color:var(--muted);margin-top:14px;max-width:65ch}
.metrics{display:grid;grid-template-columns:repeat(3,1fr);gap:8px}
.metric{background:var(--panel);border:1px solid var(--border);padding:14px;min-width:0}
.metric strong{display:block;font:500 clamp(21px,3.4vw,42px)/1.15 var(--mono);color:var(--green);letter-spacing:-.07em}
.metric span{display:block;color:var(--muted);font-size:12px;margin-top:6px}
.layout{display:grid;grid-template-columns:222px minmax(0,1fr);gap:34px;padding-top:32px}
nav{display:grid;gap:8px;align-content:start}
button,select{font:inherit;color:inherit;background:var(--panel);border:1px solid var(--border);border-radius:4px}
button{display:grid;grid-template-columns:22px 1fr;gap:9px;align-items:start;padding:13px;text-align:left;cursor:pointer;font-size:14px}
button span{color:var(--muted);font:12px var(--mono);padding-top:4px}
button[aria-pressed=true]{border-color:var(--green);background:#192019}
button:hover{border-color:var(--muted)}:focus-visible{outline:2px solid var(--blue);outline-offset:3px}
.case-title{font-size:clamp(30px,4vw,51px);line-height:1.05;letter-spacing:-.048em}
section{margin-top:26px}h3{font-size:17px;letter-spacing:-.02em;margin-bottom:10px}
.frame{border:1px solid var(--border);background:var(--panel);border-radius:6px;overflow:hidden;min-width:0}
table{border-collapse:collapse;width:100%;text-align:left;font-size:14px}
th,td{padding:12px;border-block-end:1px solid var(--border);overflow-wrap:anywhere}th{color:var(--muted);font-weight:500}tr:last-child td{border:0}
.tag{display:inline-block;padding:3px 7px;border:1px solid currentColor;border-radius:3px;font:11px/1.3 var(--mono);letter-spacing:.02em}
.good{color:var(--green)}.bad{color:var(--red)}.neutral{color:var(--blue)}
.codes{display:flex;flex-wrap:wrap;gap:6px;margin-top:9px}
details{padding:11px 13px;border:1px solid var(--border);background:var(--panel);border-radius:5px;margin-top:10px}
summary{cursor:pointer;overflow-wrap:anywhere}.finding{margin-top:9px;color:var(--muted);font-size:13px}
.pair{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px}
.card{padding:13px}.card h4{margin:0 0 9px;font-size:14px}.caption{color:var(--muted);font-size:12px}
svg{width:100%;height:auto;display:block;margin-top:8px}
.bucket{display:grid;grid-template-columns:minmax(52px,1fr) 2fr auto;align-items:center;gap:8px;margin:9px 0;font:11px var(--mono);overflow-wrap:anywhere}
.track{height:7px;background:#292e36;border-radius:2px}.fill{height:100%;background:var(--green);border-radius:2px}.badfill{background:var(--red)}
select{padding:7px 10px;max-width:100%}.controls{display:flex;flex-wrap:wrap;gap:10px;align-items:center;margin-bottom:10px}
pre{white-space:pre-wrap;overflow-wrap:anywhere;padding:0;margin:0;color:var(--muted);font:12px/1.55 var(--mono);max-height:320px;overflow:auto}
pre span{display:block}.changed{background:#31201f;color:var(--red)}.expected.changed{background:#202b20;color:var(--green)}
.receipt{display:grid;grid-template-columns:minmax(95px,auto) minmax(0,1fr);gap:7px 12px;margin:12px 0 0;font:11px/1.5 var(--mono)}
.receipt dt{color:var(--muted)}.receipt dd{margin:0;overflow-wrap:anywhere}.badge{margin-left:8px}
[hidden]{display:none!important}
@media(max-width:850px){.hero,.layout{grid-template-columns:1fr}.layout{gap:22px}nav{grid-template-columns:repeat(2,minmax(0,1fr))}.hero{padding-top:37px}}
@media(max-width:480px){.pair{grid-template-columns:1fr}.metric{padding:9px}th,td{padding:8px;font-size:12px}}
</style>
</head>
<body>
<main>
<header><strong><span class="logo" aria-hidden="true"></span> BLINDGATE</strong><span>STUDIO / V0.1.0</span></header>
<div class="hero"><div><h1>Verification<br>Studio</h1><p>Visible tests, independent checks, and workspace receipts.</p></div><div id="metrics" class="metrics"></div></div>
<div class="layout">
<nav id="cases" aria-label="Verification cases"></nav>
<article>
<h2 id="title" class="case-title"></h2><p id="context" class="sub"></p>
<section><h3>Naive Test vs BlindGate Oracle</h3><div id="matrix" class="frame"></div><div id="findings"></div></section>
<section id="visualSection"><h3>Record lineage &amp; bucket conservation</h3><div id="visual" class="pair"></div></section>
<section id="diffSection"><h3>Metamorphic perturbation diff</h3><div class="controls"><select id="perturbations" aria-label="Perturbation"></select><span id="match"></span></div><div id="diff" class="pair"></div></section>
<section><h3>Workspace Merkle receipts</h3><div id="receipts"></div></section>
</article>
</div>
</main>
<script type="application/json" id="payload">@@PAYLOAD@@</script>
<script>
"use strict";
const report = JSON.parse(document.getElementById("payload").textContent);
const $ = id => document.getElementById(id);
function node(tag, text, cls) {
  const el = document.createElement(tag);
  if (text !== undefined) el.textContent = text;
  if (cls) el.className = cls;
  return el;
}
function badge(verdict) {
  return node("span", verdict, "tag " + (verdict === "PASS" ? "good" : verdict === "FAIL" ? "bad" : "neutral"));
}
function pretty(value) { return value.replaceAll("_", " "); }
const variants = record => record.buggy ? [["Buggy patch", record.buggy], ["Clean fix", record.clean]] : [["Candidate", record.candidate]];
if (report.totals) {
  for (const [key, label] of [["naive_buggy_passes","Buggy patches passed visible tests"],["blindgate_buggy_catches","Buggy patches caught"],["blindgate_clean_passes","Clean fixes passed"]]) {
    const metric = node("div", undefined, "metric");
    metric.append(node("strong", report.totals[key] + "/" + report.totals.cases), node("span", label));
    $("metrics").append(metric);
  }
}
const navButtons = report.cases.map((record, index) => {
  const button = node("button");
  button.type = "button";
  button.append(node("span", String(index + 1).padStart(2, "0")), document.createTextNode(record.title));
  button.addEventListener("click", () => show(index));
  $("cases").append(button);
  return button;
});
function matrix(items) {
  const table = node("table"), head = table.createTHead().insertRow(), body = table.createTBody();
  for (const name of ["Patch", "Naive Test", "BlindGate Oracle"]) {
    const th = node("th", name);
    th.scope = "col";
    head.append(th);
  }
  $("findings").replaceChildren();
  for (const [label, variant] of items) {
    const row = body.insertRow(), receipt = variant.receipt;
    row.insertCell().textContent = label;
    row.insertCell().append(badge(!variant.naive ? "NOT_RUN" : variant.naive.passed ? "PASS" : "FAIL"));
    const verdict = row.insertCell();
    verdict.append(badge(receipt.verdict));
    if (receipt.reason_codes.length) {
      const codes = node("div", undefined, "codes");
      for (const code of receipt.reason_codes) codes.append(node("span", code, "tag bad"));
      verdict.append(codes);
      const details = node("details");
      details.append(node("summary", label + " findings"));
      for (const item of variant.findings) details.append(node("p", item.code + " · " + item.detail, "finding"));
      $("findings").append(details);
    }
  }
  $("matrix").replaceChildren(table);
}
function svgNode(name, attributes, text) {
  const el = document.createElementNS("http://www.w3.org/2000/svg", name);
  for (const [key, value] of Object.entries(attributes)) el.setAttribute(key, value);
  if (text !== undefined) el.textContent = text;
  return el;
}
function graph(input, output) {
  const before = input.before || [], records = output.records || [];
  const source = [...before, ...(input.batch || []).filter(record => record.id)];
  if (!source.length && !records.length) return null;
  const height = 31 + 39 * Math.max(source.length, records.length);
  const svg = svgNode("svg", {viewBox:"0 0 380 " + height, role:"img",
    "aria-label":"Input-to-output identity and successor links"});
  const pos = index => 34 + 39 * index;
  for (const [x,label] of [[9,before.length ? "BEFORE + BATCH" : "INPUT"],[205,"OUTPUT"]]) {
    svg.append(svgNode("text", {x,y:15,fill:"#a6adbb","font-size":10,"font-family":"monospace"}, label));
  }
  source.forEach((record, index) => {
    const revised = records.find(item => item.id === record.id);
    if (!revised) return;
    const target = records.findIndex(item => item.id === revised.superseded_by);
    const revision = records.indexOf(revised);
    for (const end of target < 0 ? [revision] : [revision, target]) {
      const unchanged = revised.status === record.status && revised.partition === record.partition;
      const paint = end === target ? "#aebcff" : unchanged ? "#c8fb8c" : "#ffac9f";
      const y1 = pos(index) + 10, y2 = pos(end) + 10;
      svg.append(svgNode("path", {d:"M155 " + y1 + " C174 " + y1 + " 177 " + y2 + " 203 " + y2,
        fill:"none",stroke:paint,"stroke-width":1.4,"stroke-dasharray":end === target ? "4 3" : "none"}));
      svg.append(svgNode("circle", {cx:202,cy:y2,r:2.5,fill:paint}));
    }
  });
  function draw(record,index,x,width) {
    const y = pos(index), color = (record.status === "voided" && !record.superseded_by) ||
      record.partition === null ? "#ffac9f" : "#dce2f2";
    const block = svgNode("g",{});
    block.append(svgNode("title",{},record.id + " · " + (record.status || "new") + " · " + (record.partition ?? "unassigned")));
    block.append(svgNode("rect",{x,y:y-9,width,height:31,rx:4,fill:"#191d27",stroke:"#373e50"}));
    block.append(svgNode("text",{x:x+7,y:y+3,fill:color,"font-size":10,"font-family":"monospace"},String(record.id).slice(0,22)));
    block.append(svgNode("text",{x:x+7,y:y+15,fill:color,"font-size":8,"font-family":"monospace"},
      ((record.status || "new") + " / " + (record.partition ?? "unassigned")).slice(0,30)));
    svg.append(block);
  }
  source.forEach((record,index) => draw(record,index,8,147));
  records.forEach((record,index) => draw(record,index,205,167));
  return svg;
}
function evidence(items) {
  $("visual").replaceChildren();
  const all = items.flatMap(([,variant]) => variant.evidence);
  $("visualSection").hidden = !all.length;
  const max = Math.max(1, ...all.flatMap(item => Object.values(item.output.partitions || {}).map(Math.abs)));
  for (const [label, variant] of items) {
    const card = node("div", undefined, "frame card");
    card.append(node("h4", label));
    for (const item of variant.evidence) {
      const buckets = item.output.partitions || {};
      const total = Object.values(buckets).reduce((a, b) => a + b, 0);
      const declared = item.output.active_total;
      card.append(node("p", item.id, "caption"));
      if (declared !== undefined) card.append(node("p", "Buckets " + total + " / active total " + declared,
                                                  "caption " + (total === declared ? "good" : "bad")));
      for (const key of Object.keys(buckets).sort()) {
        const row = node("div", undefined, "bucket"), track = node("div", undefined, "track");
        const fill = node("div", undefined, "fill" + (total === declared ? "" : " badfill"));
        fill.style.width = (100 * Math.abs(buckets[key]) / max) + "%";
        track.append(fill);
        row.append(node("span", key), track, node("span", buckets[key]));
        card.append(row);
      }
      const drawing = graph(item.input, item.output);
      if (drawing) card.append(drawing);
    }
    $("visual").append(card);
  }
}
function flatten(value, path = "$", result = {}) {
  if (value !== null && typeof value === "object" && Object.keys(value).length) {
    for (const key of Object.keys(value).sort()) flatten(value[key], path + "[" + JSON.stringify(key) + "]", result);
  } else result[path] = JSON.stringify(value);
  return result;
}
function diffViewer(items) {
  const runs = items.flatMap(([label, variant]) => variant.evidence.flatMap(item =>
    item.perturbations.map(diff => ({label, id:item.id, ...diff}))));
  $("diffSection").hidden = !runs.length;
  const select = $("perturbations");
  select.replaceChildren(...runs.map(run => node("option", run.label + " / " + run.id + " / " + pretty(run.kind))));
  function render() {
    const run = runs[select.selectedIndex];
    if (!run) return;
    $("match").replaceChildren(badge(run.matched ? "PASS" : "FAIL"));
    const expected = flatten(run.expected), observed = flatten(run.observed);
    const paths = [...new Set([...Object.keys(expected), ...Object.keys(observed)])].sort();
    $("diff").replaceChildren();
    for (const [title, data, cls] of [["Expected relationship",expected,"expected"],["Observed output",observed,"observed"]]) {
      const card = node("div", undefined, "frame card"), code = node("pre");
      card.append(node("h4", title), code);
      for (const path of paths) {
        const changed = expected[path] !== observed[path];
        code.append(node("span", path + " = " + (data[path] ?? "∅"), changed ? "changed " + cls : ""));
      }
      if (Object.keys(run.labels).length) {
        const alias = node("p", Object.entries(run.labels).map(([a,b]) => a + " → " + b).join(" · "), "caption");
        card.append(alias);
      }
      $("diff").append(card);
    }
  }
  select.onchange = render;
  render();
}
function receipts(items) {
  $("receipts").replaceChildren();
  for (const [label, variant] of items) {
    const receipt = variant.receipt, details = node("details"), summary = node("summary", label + " ");
    summary.append(node("span", "MERKLE " + receipt.workspace_digest.slice(0, 12), "tag neutral badge"));
    const list = node("dl",undefined,"receipt");
    for (const [key, value] of [["Git HEAD",receipt.git_head || "No commit"],["Merkle root",receipt.merkle_root],
      ["Workspace",receipt.workspace_digest],["Capsule",receipt.capsule_digest],["Receipt",receipt.receipt_digest],
      ...Object.entries(receipt.manifest)]) list.append(node("dt",key),node("dd",value));
    details.append(summary,list);
    $("receipts").append(details);
  }
}
function show(index) {
  const record = report.cases[index], items = variants(record);
  navButtons.forEach((button, i) => button.setAttribute("aria-pressed", String(i === index)));
  $("title").textContent = record.title;
  $("context").textContent = record.context;
  matrix(items);
  evidence(items);
  diffViewer(items);
  receipts(items);
}
if (report.cases.length) show(0);
</script>
</body>
</html>
"""


def render_studio(report, out):
    if "receipt" in report:
        report = {"cases": [{"title": "Workspace verification",
                             "context": "Findings and evidence from a sealed holdout.",
                             "candidate": report}]}
    payload = json.dumps({"cases": report["cases"], "totals": report.get("totals")},
                         ensure_ascii=True, allow_nan=False).replace("<", r"\u003c")
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(_PAGE.replace("@@PAYLOAD@@", payload), encoding="utf-8")
