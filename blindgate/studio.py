"""Render an offline, single-file Studio from structured verification evidence."""

import json
from pathlib import Path

from .oracles import _amount, _amount_text, _bucket_amounts


_PAGE = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>BlindGate Studio</title>
<style>
:root{color-scheme:dark;--ground:#0A0B0E;--panel:#11141b;--panel-hi:#161b24;--border:#252a36;--border-hi:#363e50;--text:#f3f5f8;--muted:#9aa3b4;--green:#c8fb8c;--red:#ffac9f;--blue:#aebcff;--mono:ui-monospace,Consolas,monospace}
*{box-sizing:border-box}
body{margin:0;background:radial-gradient(960px 440px at 14% -8%,rgba(200,251,140,.08),transparent 62%),radial-gradient(760px 380px at 88% 0%,rgba(174,188,255,.07),transparent 58%),var(--ground);color:var(--text);font:15px/1.55 system-ui,-apple-system,sans-serif;-webkit-font-smoothing:antialiased}
main{max-width:1300px;margin:auto;padding:0 clamp(16px,4vw,56px) 64px}
header{display:flex;justify-content:space-between;align-items:center;gap:12px;min-height:66px;border-bottom:1px solid var(--border);color:var(--muted);font:12px var(--mono);letter-spacing:.08em}
header strong{display:flex;align-items:center;gap:11px;color:var(--text);font-size:14px;letter-spacing:.1em}
.hdr-right{display:flex;align-items:center;gap:10px;flex-wrap:wrap}
.pill{padding:3px 9px;border:1px solid var(--border-hi);border-radius:999px;background:rgba(255,255,255,.02);color:var(--muted);font-size:11px;letter-spacing:.04em}
.logo{width:14px;height:14px;border:1px solid var(--green);transform:rotate(45deg);box-shadow:inset 0 0 0 3px var(--ground),0 0 12px rgba(200,251,140,.3);background:var(--green)}
.hero{display:grid;grid-template-columns:1.1fr 1fr;gap:28px;align-items:end;padding:34px 0 26px;border-bottom:1px solid var(--border)}
h1,h2,h3,p{margin:0}
h1{font-size:clamp(34px,5vw,62px);font-weight:700;line-height:.98;letter-spacing:-.055em;background:linear-gradient(180deg,#fff 20%,#b6c0d4 100%);-webkit-background-clip:text;color:transparent}
.hero p,.sub{color:var(--muted);margin-top:10px;max-width:65ch}
.metrics{display:grid;grid-template-columns:repeat(3,1fr);gap:10px}
.metric{position:relative;overflow:hidden;background:linear-gradient(180deg,var(--panel-hi),var(--panel));border:1px solid var(--border);border-radius:8px;padding:14px 15px;min-width:0;box-shadow:inset 0 1px 0 rgba(255,255,255,.04)}
.metric::before{content:"";position:absolute;inset:0 0 auto 0;height:2px;background:var(--green)}
.metric:first-child::before{background:var(--red)}
.metric strong{display:block;font:600 clamp(22px,3vw,36px)/1.15 var(--mono);color:var(--green);letter-spacing:-.05em;font-variant-numeric:tabular-nums}
.metric:first-child strong{color:var(--red)}
.metric span{display:block;color:var(--muted);font-size:12px;margin-top:6px;line-height:1.35}
.howto{margin-top:16px;border:1px solid var(--border);background:linear-gradient(180deg,rgba(22,27,36,.75),rgba(17,20,27,.85));border-radius:8px;padding:10px 14px}
.howto summary{font:12px var(--mono);color:var(--blue);letter-spacing:.03em;cursor:pointer}
.howto-grid{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:10px;margin-top:12px}
.howto-step{padding:10px 12px;border:1px solid var(--border);border-radius:6px;background:#0c0e14;font-size:12px;color:var(--muted)}
.howto-step strong{display:block;color:var(--text);font:600 12px var(--mono);margin-bottom:4px}
.howto-step code{color:var(--green);font-family:var(--mono)}
.layout{display:grid;grid-template-columns:240px minmax(0,1fr);gap:32px;padding-top:26px}
nav{display:grid;gap:8px;align-content:start;position:sticky;top:18px}
button,select{font:inherit;color:inherit;background:var(--panel);border:1px solid var(--border);border-radius:7px;transition:border-color .15s ease,background .15s ease,box-shadow .15s ease}
button{display:grid;grid-template-columns:24px 1fr;gap:9px;align-items:start;padding:12px 13px;text-align:left;cursor:pointer;font-size:14px;line-height:1.4}
button span{color:var(--muted);font:12px var(--mono);padding-top:2px}
button[aria-pressed=true]{border-color:rgba(200,251,140,.75);background:linear-gradient(180deg,rgba(200,251,140,.11),rgba(200,251,140,.04));box-shadow:0 0 0 1px rgba(200,251,140,.18),0 8px 20px rgba(0,0,0,.28)}
button[aria-pressed=true] span{color:var(--green)}
button:hover{border-color:var(--border-hi);background:var(--panel-hi)}
:focus-visible{outline:2px solid var(--blue);outline-offset:3px}
.case-title{font-size:clamp(26px,3.6vw,44px);line-height:1.08;letter-spacing:-.04em}
section{margin-top:24px}
h3{font-size:15px;font-weight:600;letter-spacing:-.01em;margin-bottom:10px;color:#dfe5f1}
.frame{border:1px solid var(--border);background:linear-gradient(180deg,var(--panel-hi),var(--panel));border-radius:8px;overflow:hidden;min-width:0;box-shadow:inset 0 1px 0 rgba(255,255,255,.03)}
table{border-collapse:collapse;width:100%;text-align:left;font-size:14px}
th,td{padding:12px 14px;border-block-end:1px solid var(--border);overflow-wrap:anywhere}
th{color:var(--muted);font-weight:500;font-size:12px;text-transform:uppercase;letter-spacing:.05em;background:rgba(255,255,255,.015)}
tr:last-child td{border:0}
.tag{display:inline-block;padding:3px 8px;border:1px solid currentColor;border-radius:999px;font:600 11px/1.3 var(--mono);letter-spacing:.03em}
.good{color:var(--green);background:rgba(200,251,140,.08)}
.bad{color:var(--red);background:rgba(255,172,159,.08)}
.neutral{color:var(--blue);background:rgba(174,188,255,.08)}
.codes{display:flex;flex-wrap:wrap;gap:6px;margin-top:9px}
details{padding:11px 14px;border:1px solid var(--border);border-left:3px solid var(--border-hi);background:var(--panel);border-radius:7px;margin-top:10px}
details[open]{border-left-color:var(--blue)}
summary{cursor:pointer;overflow-wrap:anywhere;font-weight:500}
.finding{margin-top:9px;color:var(--muted);font-size:13px}
.pair{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px}
.card{padding:14px}
.card h4{margin:0 0 9px;font-size:14px;color:#eef2f9}
.caption{color:var(--muted);font-size:12px;font-family:var(--mono)}
svg{width:100%;height:auto;display:block;margin-top:8px}
.bucket{display:grid;grid-template-columns:minmax(52px,1fr) 2fr auto;align-items:center;gap:8px;margin:9px 0;font:11px var(--mono);overflow-wrap:anywhere}
.track{height:7px;background:#232833;border-radius:999px;overflow:hidden}
.fill{height:100%;background:var(--green);border-radius:999px}
.badfill{background:var(--red)}
select{padding:7px 12px;max-width:100%;cursor:pointer}
.controls{display:flex;flex-wrap:wrap;gap:10px;align-items:center;margin-bottom:10px}
pre{white-space:pre-wrap;overflow-wrap:anywhere;padding:10px;margin:8px 0 0;background:#0c0e14;border:1px solid var(--border);border-radius:6px;color:var(--muted);font:12px/1.55 var(--mono);max-height:320px;overflow:auto}
pre span{display:block;padding:0 4px;border-radius:3px}
.changed{background:rgba(255,172,159,.14);color:var(--red)}
.expected.changed{background:rgba(200,251,140,.12);color:var(--green)}
.receipt{display:grid;grid-template-columns:minmax(95px,auto) minmax(0,1fr);gap:7px 12px;margin:12px 0 0;font:11px/1.5 var(--mono)}
.receipt dt{color:var(--muted)}.receipt dd{margin:0;overflow-wrap:anywhere}.badge{margin-left:8px}
[hidden]{display:none!important}
@media(max-width:850px){.hero,.layout,.howto-grid{grid-template-columns:minmax(0,1fr)}.layout{gap:22px}nav{position:static;grid-template-columns:repeat(2,minmax(0,1fr))}.hero{padding-top:26px}}
@media(max-width:480px){.pair{grid-template-columns:1fr}.metric{padding:10px}th,td{padding:9px;font-size:12px}}
</style>
</head>
<body>
<main>
<header><strong><span class="logo" aria-hidden="true"></span> BLINDGATE</strong><div class="hdr-right"><span class="pill">OFFLINE · ZERO-DEP · DETERMINISTIC</span><span>STUDIO / V0.1.0</span></div></header>
<div class="hero"><div><h1>Verification<br>Studio</h1><p>Visible tests, independent checks, and workspace receipts.</p></div><div id="metrics" class="metrics"></div></div>
<details class="howto"><summary>How BlindGate works in 3 steps (seal → verify → check-receipt)</summary><div class="howto-grid"><div class="howto-step"><strong>1. Seal private holdouts</strong><code>python -m blindgate seal holdout.json --key-file referee.key --out capsule.json</code></div><div class="howto-step"><strong>2. Verify candidate patch</strong><code>python -m blindgate verify capsule.json --workspace candidate --key-file referee.key --out receipt.json --report report.json</code></div><div class="howto-step"><strong>3. Guard against stale edits</strong><code>python -m blindgate check-receipt receipt.json --workspace candidate</code></div></div></details>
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
const variants = record => ("buggy" in record || "clean" in record
  ? [["Buggy patch", record.buggy], ["Clean fix", record.clean]] : [["Candidate", record.candidate]]);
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
    const row = body.insertRow(), receipt = variant?.receipt;
    row.insertCell().textContent = label;
    row.insertCell().append(badge(!variant?.naive ? "NOT_RUN" : variant.naive.passed ? "PASS" : "FAIL"));
    const verdict = row.insertCell();
    verdict.append(badge(receipt?.verdict ?? "NOT_RUN"));
    if (receipt?.reason_codes?.length) {
      const codes = node("div", undefined, "codes");
      for (const code of receipt.reason_codes) codes.append(node("span", code, "tag bad"));
      verdict.append(codes);
      const details = node("details");
      details.append(node("summary", label + " findings"));
      for (const item of (variant.findings || [])) {
        details.append(node("p", item.code + " · " + item.detail, "finding"));
        if (item.projection) {
          details.open = true;
          if (item.case) details.append(node("p", item.case, "caption"));
          const pair = node("div", undefined, "pair");
          pair.append(...comparison(item.projection, "Expected output", "Actual output"));
          details.append(pair);
        }
      }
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
function graph(lineage) {
  if (!lineage) return null;
  const {source, records, has_before: hasBefore} = lineage;
  if (!source.length && !records.length) return null;
  const height = 31 + 39 * Math.max(source.length, records.length);
  const svg = svgNode("svg", {viewBox:"0 0 380 " + height, role:"img",
    "aria-label":"Input-to-output identity and successor links"});
  const pos = index => 34 + 39 * index;
  for (const [x,label] of [[9,hasBefore ? "BEFORE + BATCH" : "INPUT"],[205,"OUTPUT"]]) {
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
  const view = $("visual");
  view.replaceChildren();
  for (const [label, variant] of items) {
    const displays = variant?.display || [];
    if (!displays.some(item => item.buckets || item.lineage)) continue;
    const card = node("div", undefined, "frame card");
    card.append(node("h4", label));
    for (const item of displays) {
      if (!item.buckets && !item.lineage) continue;
      card.append(node("p", item.id, "caption"));
      if (item.buckets) {
        const {total, declared, matched, rows} = item.buckets;
        card.append(node("p", "Buckets " + total + " / active total " + declared,
                         "caption " + (matched ? "good" : "bad")));
        for (const {key, value, width} of rows) {
          const row = node("div", undefined, "bucket"), track = node("div", undefined, "track");
          const fill = node("div", undefined, "fill" + (matched ? "" : " badfill"));
          fill.style.width = width + "%";
          track.append(fill);
          row.append(node("span", key), track, node("span", value));
          card.append(row);
        }
      }
      const drawing = graph(item.lineage);
      if (drawing) card.append(drawing);
    }
    view.append(card);
  }
  $("visualSection").hidden = !view.childElementCount;
}
function comparison({leaves, labels = {}}, expectedTitle, observedTitle) {
  return [[expectedTitle,"expected"], [observedTitle,"observed"]].map(([title, side]) => {
    const card = node("div", undefined, "frame card"), code = node("pre");
    card.append(node("h4", title), code);
    for (const leaf of leaves) {
      code.append(node("span", leaf.path + " = " + (leaf[side] ?? "\u2205"),
                       leaf.changed ? "changed " + side : ""));
    }
    if (Object.keys(labels).length) {
      const alias = node("p", Object.entries(labels).map(([a,b]) => a + " → " + b).join(" · "), "caption");
      card.append(alias);
    }
    return card;
  });
}
function diffViewer(items) {
  const runs = items.flatMap(([label, variant]) => (variant?.display || []).flatMap(item =>
    item.perturbations.map(diff => ({label, id:item.id, ...diff}))));
  $("diffSection").hidden = !runs.length;
  const select = $("perturbations");
  select.replaceChildren();
  for (const run of runs) select.append(node("option", run.label + " / " + run.id + " / " + pretty(run.kind)));
  function render() {
    const run = runs[select.selectedIndex];
    if (!run) return;
    $("match").replaceChildren(badge(run.matched ? "PASS" : "FAIL"));
    $("diff").replaceChildren(...comparison(run, "Expected relationship", "Observed output"));
  }
  select.onchange = render;
  render();
}
function receipts(items) {
  $("receipts").replaceChildren();
  for (const [label, variant] of items) {
    if (!variant?.receipt?.workspace_digest) continue;
    const receipt = variant.receipt, details = node("details"), summary = node("summary", label + " ");
    summary.append(node("span", "MERKLE " + receipt.workspace_digest.slice(0, 12), "tag neutral badge"));
    const list = node("dl",undefined,"receipt");
    for (const [key, value] of [["Git HEAD",receipt.git_head || "No commit"],["Merkle root",receipt.merkle_root],
      ["Workspace",receipt.workspace_digest],["Capsule",receipt.capsule_digest],["Receipt",receipt.receipt_digest],
      ...Object.entries(receipt.manifest || {})]) list.append(node("dt",key),node("dd",value));
    details.append(summary,list);
    $("receipts").append(details);
  }
}
function show(index) {
  const record = report.cases[index], items = variants(record);
  navButtons.forEach((button, i) => button.setAttribute("aria-pressed", String(i === index)));
  $("title").textContent = record.title;
  $("context").textContent = record.context || "";
  matrix(items);
  evidence(items);
  diffViewer(items);
  receipts(items);
}
if (report.cases.length) show(0);
else {
  $("title").textContent = "No verification cases";
  for (const section of document.querySelectorAll("article section")) section.hidden = true;
}
</script>
</body>
</html>
"""


def _leaves(value, exact, path="$", pointer=""):
    if isinstance(value, dict) and value:
        for key, item in sorted(value.items()):
            part = key.replace("~", "~0").replace("/", "~1")
            yield from _leaves(item, exact, path + "[" + json.dumps(key) + "]", pointer + "/" + part)
    elif isinstance(value, list) and value:
        for index, item in enumerate(value):
            yield from _leaves(item, exact, f"{path}[{index}]", f"{pointer}/{index}")
    elif pointer in exact and isinstance(value, str):
        yield path, value
    elif type(value) in {int, float}:
        yield path, _amount_text(_amount(value))
    else:
        yield path, json.dumps(value, ensure_ascii=False, allow_nan=False)


def _comparison_leaves(evidence, actual_side):
    shared = evidence.get("exact_amount_paths", ())
    expected_key = "expected_exact_amount_paths"
    actual_key = f"{actual_side}_exact_amount_paths"
    fallback = () if expected_key in evidence or actual_key in evidence else shared
    expected = dict(_leaves(evidence["expected"], set(evidence.get(expected_key, fallback))))
    actual = dict(_leaves(evidence[actual_side], set(evidence.get(actual_key, fallback))))
    return [{"path": path, "expected": expected.get(path), "observed": actual.get(path),
             "changed": expected.get(path) != actual.get(path)}
            for path in sorted(expected.keys() | actual.keys())]


def _diff_display(diff):
    return {"kind": diff["kind"], "matched": diff["matched"], "labels": diff.get("labels", {}),
            "leaves": _comparison_leaves(diff, "observed")}


def _finding_display(item):
    if item["code"] == "OUTPUT_EXPECTATION_MISMATCH":
        return {**item, "projection": {"leaves": _comparison_leaves(item, "actual")}}
    return item


def _records(value):
    if isinstance(value, list) and all(isinstance(record, dict) and isinstance(record.get("id"), str)
                                       for record in value):
        return value
    return []


def _evidence_display(item):
    payload, output = item.get("input") or {}, item.get("output") or {}
    before, batch = _records(payload.get("before")), _records(payload.get("batch"))
    records = _records(output.get("records"))
    result = {"id": item["id"], "perturbations": [_diff_display(diff) for diff in item.get("perturbations", [])]}
    if records or (isinstance(output.get("records"), list) and not output["records"] and (before or batch)):
        result["lineage"] = {"source": before + batch, "records": records, "has_before": bool(before)}
    if isinstance(output.get("partitions"), dict) and "active_total" in output:
        try:
            amounts = _bucket_amounts(output["partitions"])
            declared = _amount(output["active_total"])
        except ValueError:
            return result, {}
        total = sum(amounts.values())
        result["buckets"] = {"total": _amount_text(total), "declared": _amount_text(declared),
                             "matched": total == declared, "rows": []}
        return result, amounts
    return result, {}


def _prepare_display(report):
    cases = []
    for case in report["cases"]:
        variants = {}
        pending = []
        largest = 1
        for name in ("buggy", "clean", "candidate"):
            variant = case.get(name)
            if not isinstance(variant, dict):
                continue
            evidence = []
            for item in variant.get("evidence", []):
                display, amounts = _evidence_display(item)
                if amounts:
                    largest = max(largest, max(map(abs, amounts.values()), default=0))
                    pending.append((display["buckets"]["rows"], amounts))
                evidence.append(display)
            variants[name] = {**variant, "display": evidence,
                              "findings": [_finding_display(item) for item in variant.get("findings", [])]}
        for rows, amounts in pending:
            for key, value in sorted(amounts.items()):
                rows.append({"key": key, "value": _amount_text(value),
                             "width": round(float(100 * abs(value) / largest), 4)})
        cases.append({**case, **variants})
    return {"cases": cases, "totals": report.get("totals")}


def render_studio(report, out):
    if "receipt" in report:
        report = {"cases": [{"title": "Workspace verification",
                             "context": "Findings and evidence from a sealed holdout.",
                             "candidate": report}]}
    payload = json.dumps(_prepare_display(report),
                         ensure_ascii=True, allow_nan=False).replace("<", r"\u003c")
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(_PAGE.replace("@@PAYLOAD@@", payload), encoding="utf-8")
