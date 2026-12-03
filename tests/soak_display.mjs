// Long-running check that the display page does not slowly use up memory, the usual way kiosk screens
// die after days. Not part of the quick self-test. Needs Node 22+ and Chrome or Chromium (set CHROME to
// its path if it is not found). Works on this PC and on the Pi:
//   node tests/soak_display.mjs http://localhost:8080/display 24 soak.csv
// Opens the display in a headless browser for the given hours. Every 5 minutes it writes the page's JS heap,
// DOM node count and the whole browser's memory to the CSV, and at the end prints the growth per hour
// (after a 15-minute warm-up). The display's own nightly reload (03:00) shows up as a "reload" line.
import { spawn, execFileSync } from "node:child_process";
import { appendFileSync, existsSync, mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

const [url, hours = "24", csv = "soak.csv"] = process.argv.slice(2);
if (!url) { console.error("usage: node tests/soak_display.mjs <display url> [hours] [csv file]"); process.exit(2); }
const CHROME = process.env.CHROME || ["C:/Program Files/Google/Chrome/Application/chrome.exe", "/usr/bin/chromium",
  "/usr/bin/chromium-browser", "/usr/bin/google-chrome"].find((p) => existsSync(p));
const EVERY_MS = Number(process.env.SOAK_EVERY_S || 300) * 1000, WARMUP_MS = 15 * 60 * 1000, PORT = 9334;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

const browser = spawn(CHROME, ["--headless=new", "--hide-scrollbars", "--mute-audio", `--remote-debugging-port=${PORT}`,
  `--user-data-dir=${mkdtempSync(join(tmpdir(), "nb-soak-"))}`, "--window-size=1920,1080",
  "--autoplay-policy=no-user-gesture-required", "about:blank"], { stdio: "ignore" });

async function connect(wsUrl) {
  const ws = new WebSocket(wsUrl);
  await new Promise((r, j) => { ws.onopen = r; ws.onerror = j; });
  let n = 0;
  const waiting = new Map(), events = [];
  ws.onmessage = (m) => {
    const d = JSON.parse(m.data);
    if (d.id) { waiting.get(d.id)?.(d); waiting.delete(d.id); } else events.push(d);
  };
  const send = (method, params = {}) => new Promise((r) => { const id = ++n; waiting.set(id, r); ws.send(JSON.stringify({ id, method, params })); });
  return { send, events, close: () => ws.close() };
}

let list;
for (let i = 0; i < 100 && !list; i++) {
  try { list = await (await fetch(`http://127.0.0.1:${PORT}/json`)).json(); } catch { await sleep(200); }
}
const version = await (await fetch(`http://127.0.0.1:${PORT}/json/version`)).json();
const top = await connect(version.webSocketDebuggerUrl);
const page = await connect(list.find((t) => t.type === "page").webSocketDebuggerUrl);
await page.send("Page.enable");
await page.send("Runtime.enable");
await page.send("Performance.enable");
await page.send("Page.navigate", { url });

// Whole browser (all its processes): Windows working set or Linux resident memory, in MB.
async function browserMB() {
  const ids = ((await top.send("SystemInfo.getProcessInfo")).result?.processInfo || []).map((p) => p.id);
  if (!ids.length) return NaN;
  if (process.platform === "win32") {
    const out = execFileSync("powershell", ["-NoProfile", "-Command",
      `(Get-Process -Id ${ids.join(",")} -ErrorAction SilentlyContinue | Measure-Object WorkingSet64 -Sum).Sum`]);
    return Number(out) / 1048576;
  }
  let kb = 0;
  for (const id of ids) {
    try { kb += Number(/VmRSS:\s+(\d+)/.exec(readFileSync(`/proc/${id}/status`, "utf8"))[1]); } catch { /* gone */ }
  }
  return kb / 1024;
}

writeFileSync(csv, "minutes,js_heap_mb,dom_nodes,browser_mb,errors,note\n");
const start = Date.now(), rows = [];
let lastLoads = 0;
while (Date.now() - start < Number(hours) * 3600 * 1000) {
  await sleep(EVERY_MS);
  const m = Object.fromEntries(((await page.send("Performance.getMetrics")).result?.metrics || []).map((x) => [x.name, x.value]));
  const loads = page.events.filter((e) => e.method === "Page.loadEventFired").length;
  const errors = page.events.filter((e) => e.method === "Runtime.exceptionThrown").length;
  const row = { min: (Date.now() - start) / 60000, heap: m.JSHeapUsedSize / 1048576, nodes: m.Nodes, total: await browserMB() };
  const note = loads > lastLoads + (lastLoads ? 0 : 1) ? "reload" : "";
  lastLoads = loads;
  row.note = note;
  rows.push(row);
  appendFileSync(csv, `${row.min.toFixed(0)},${row.heap.toFixed(1)},${row.nodes},${row.total.toFixed(0)},${errors},${note}\n`);
}

// The nightly reload resets memory, which would hide a leak in one line fitted across it. So split the run at
// each reload, skip a warm-up at the start of each part, and judge the longest part.
const parts = [[]];
for (const r of rows) {
  if (r.note === "reload") parts.push([]);
  parts.at(-1).push(r);
}
const longest = parts.reduce((a, b) => (b.length > a.length ? b : a));
const from = longest.length ? longest[0].min : 0;
console.log(`${parts.length - 1} reload(s); growth below is for the longest stretch without one, minutes ${from.toFixed(0)}-${(longest.at(-1)?.min || 0).toFixed(0)}.`);

// Least-squares slope per hour over that stretch's samples after the warm-up.
const slope = (key) => {
  const pts = longest.filter((r) => (r.min - from) * 60000 >= WARMUP_MS && isFinite(r[key]));
  if (pts.length < 3) return NaN;
  const mx = pts.reduce((s, p) => s + p.min, 0) / pts.length, my = pts.reduce((s, p) => s + p[key], 0) / pts.length;
  const num = pts.reduce((s, p) => s + (p.min - mx) * (p[key] - my), 0), den = pts.reduce((s, p) => s + (p.min - mx) ** 2, 0);
  return (num / den) * 60;
};
const last = rows.at(-1) || {};
console.log(`Ran ${hours} h. End: JS heap ${last.heap?.toFixed(1)} MB, ${last.nodes} DOM nodes, browser ${last.total?.toFixed(0)} MB.`);
console.log(`Growth per hour after warm-up: JS heap ${slope("heap").toFixed(2)} MB, DOM nodes ${slope("nodes").toFixed(1)}, browser ${slope("total").toFixed(1)} MB.`);
console.log(`Page errors: ${page.events.filter((e) => e.method === "Runtime.exceptionThrown").length}. Samples in ${csv}`);
top.close();
page.close();
browser.kill();
