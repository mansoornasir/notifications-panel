"use strict";
// Visual editor (experimental): the real board in an iframe, text edited in place, slides reordered by dragging.
// This page owns the data (from the same /api as the classic panel). The board only draws it (visual-frame.js).
// Every save sends the whole item, because the server treats a missing field as empty.

const $ = (id) => document.getElementById(id);
const ROTATION = ["notice", "media", "gallery", "countdown"];
const KIND_NAME = { notice: "Text notice", media: "Poster / PDF / Video", gallery: "Photo gallery", countdown: "Countdown", event: "Event",
  calendar: "Calendar entry", ticker: "Ticker message" };
const STATUS_TEXT = { live: "On screen", scheduled: "Scheduled", expired: "Expired", pending: "Waiting for approval" };

let me = null, settings = {}, items = [], sel = null, shownId = null, frame = null;

function h(tag, attrs, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v == null || v === false) continue;
    if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
    else if (k === "class") e.className = v;
    else if (k in e && typeof v !== "string") e[k] = v;
    else e.setAttribute(k, v === true ? "" : v);
  }
  for (const k of kids.flat()) if (k != null && k !== false) e.append(k instanceof Node ? k : String(k));
  return e;
}

function toast(msg, err) {
  const t = $("toast");
  t.textContent = msg;
  t.className = err ? "err" : "";
  t.hidden = false;
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => (t.hidden = true), err ? 7000 : 2500);
}

async function api(method, path, body) {
  const r = await fetch("/api/" + path, {
    method, cache: "no-store",
    headers: body ? { "Content-Type": "application/json" } : {},
    body: body ? JSON.stringify(body) : undefined,
  });
  let data = {};
  try { data = await r.json(); } catch (e) {}
  if (r.status === 401) { $("app").hidden = true; $("login").hidden = false; throw new Error("Please log in"); }
  if (!r.ok) throw new Error(data.error || "Request failed (" + r.status + ")");
  return data;
}

// ---------- dates & status (same rules as the classic panel) ----------
function parseDate(s, endOfDay) {
  if (!s) return null;
  if (s.length === 10) return new Date(s + (endOfDay ? "T23:59:59" : "T00:00:00"));
  return new Date(s);
}
function status(i) {
  if (i.status === "pending") return "pending";
  const now = new Date();
  const from = parseDate(i.starts_at), until = parseDate(i.ends_at, true);
  if (until && until < now) return "expired";
  if (["event", "calendar", "countdown"].includes(i.kind) && parseDate(i.end_date || i.event_date, true) < now) return "expired";
  if (from && from > now) return "scheduled";
  return "live";
}
const ymd = (d) => d.toLocaleDateString("en-CA"); // YYYY-MM-DD in local time
const daysFromNow = (n) => ymd(new Date(Date.now() + n * 86400000));
const dtValue = (s, end) => (!s ? "" : s.length === 10 ? s + (end ? "T23:59" : "T00:00") : s.slice(0, 16));
const pill = (st) => h("span", { class: "pill " + st }, STATUS_TEXT[st]);

// ---------- data ----------
async function load() {
  const [a, b] = await Promise.all([api("GET", "items"), api("GET", "settings")]);
  items = a.items;
  settings = b.settings;
  if (sel != null && !items.some((i) => i.id === sel)) sel = null;
  renderStrip();
  // Don't rebuild the side panel under someone typing in it (a checkbox may rebuild: Urgent shows Flash).
  const act = document.activeElement;
  if (!(act && act.closest("#props") && act.type !== "checkbox")) renderProps();
  push();
}

// Redraw the board with the current data (also after a failed save, to bring the old text back).
function push(showId) {
  if (!frame) return;
  const onBoard = frame.nbEdit.setData(settings, items, isAdmin(), showId);
  if (showId !== undefined) shownId = showId;
  renderHidden(onBoard);
}

const isAdmin = () => !!me && me.role === "admin";
const rotation = () => items.filter((i) => ROTATION.includes(i.kind)).sort((a, b) => a.sort - b.sort || a.id - b.id);

// ---------- undo: one step back ----------
let undo = null; // { what, run }
function remember(what, run) {
  undo = { what, run };
  $("undo").hidden = false;
  $("undo").textContent = "Undo " + what;
}
async function doUndo() {
  if (!undo) return;
  const u = undo;
  undo = null;
  $("undo").hidden = true;
  try { await u.run(); toast("Undone"); } catch (e) { toast(e.message, true); }
  await load();
}
$("undo").addEventListener("click", doUndo);
const typingHere = (n) => n && (/^(INPUT|TEXTAREA|SELECT)$/.test(n.tagName) || n.isContentEditable);
document.addEventListener("keydown", (e) => {
  // Inside a text box Ctrl+Z is the browser's own text undo; elsewhere it undoes the last save.
  if ((e.ctrlKey || e.metaKey) && !e.shiftKey && e.key.toLowerCase() === "z" && !typingHere(document.activeElement)) {
    e.preventDefault();
    doUndo();
  }
});
const restorable = (i) => Object.fromEntries(Object.entries(i).filter(([k]) => !["id", "status", "sort", "created_at", "created_by"].includes(k)));

async function saveItem(old, next) {
  try {
    const r = await api("PUT", "items/" + old.id, next);
    remember("change", () => api("PUT", "items/" + old.id, old));
    toast(r.status === "pending" ? "Saved. It shows on the TV once an admin approves it." : "Saved");
    await load();
  } catch (e) {
    toast(e.message, true);
    renderProps(); // back to the saved values
    push();
  }
}

async function saveField(id, field, value) {
  if (field === "name" || field === "subtitle") {
    try {
      const was = settings[field];
      await api("PUT", "settings", { [field]: value });
      remember("change", () => api("PUT", "settings", { [field]: was }));
      toast("Saved");
      await load();
    } catch (e) { toast(e.message, true); push(); }
    return;
  }
  const old = items.find((i) => i.id === id);
  if (old) await saveItem(old, { ...old, [field]: value });
}

function select(id) {
  sel = id;
  const it = items.find((i) => i.id === id);
  if (it && ROTATION.includes(it.kind) && id !== shownId) {
    shownId = id;
    frame && frame.nbEdit.show(id);
  }
  frame && frame.nbEdit.highlight(id);
  renderStrip();
  renderProps();
  document.querySelectorAll(".hidden-list li").forEach((li) => li.classList.toggle("sel", +li.dataset.id === id));
}

// ---------- adding ----------
const NEW = {
  notice: () => ({ title: "New notice", body: "" }),
  countdown: () => ({ title: "New countdown", event_date: daysFromNow(7) }),
  event: () => ({ title: "New event", event_date: daysFromNow(1) + "T10:00" }),
  calendar: () => ({ title: "New calendar entry", event_date: daysFromNow(0), category: "other" }),
  ticker: () => ({ title: "New message" }),
};

async function create(kind, fields) {
  try {
    const r = await api("POST", "items", { kind, media: [], screens: [], priority: "normal", ...fields });
    remember("add", () => api("DELETE", "items/" + r.id));
    toast(r.status === "pending" ? "Added. It shows on the TV once an admin approves it." : "Added: type to change the text");
    await load();
    select(r.id);
    if (kind !== "media" && kind !== "gallery") frame.nbEdit.focus(r.id, "title");
  } catch (e) { toast(e.message, true); }
}

function add(kind) {
  if (kind === "media") return $("file").click();
  if (kind === "gallery") return $("photos").click();
  create(kind, NEW[kind]());
}

$("file").addEventListener("change", async () => {
  const file = $("file").files[0];
  $("file").value = "";
  if (!file) return;
  const bar = $("progress");
  bar.hidden = false;
  bar.value = 0;
  let files = null;
  try { files = await upload(file, (p) => (bar.value = p)); } catch (e) { toast(e.message, true); } // upload.js: photos shrunk first
  bar.hidden = true;
  if (files) create("media", { title: "", media: files });
});
// A gallery: many photos at once, each shrunk and uploaded in turn. It ends by itself after a week.
$("photos").addEventListener("change", async () => {
  const files = [...$("photos").files].slice(0, 60); // GALLERY_MAX in server.py
  $("photos").value = "";
  if (!files.length) return;
  const bar = $("progress");
  bar.hidden = false;
  const media = [];
  for (let n = 0; n < files.length; n++) {
    try { media.push(...(await upload(files[n], (p) => (bar.value = (n + p) / files.length)))); }
    catch (e) { toast(`${files[n].name}: ${e.message}`, true); }
  }
  bar.hidden = true;
  const week = new Date(Date.now() + 7 * 86400000).toLocaleDateString("en-CA") + "T23:59";
  if (media.length) create("gallery", { title: "New gallery", media, ends_at: week });
});
document.querySelectorAll("[data-new]").forEach((b) => b.addEventListener("click", () => add(b.dataset.new)));

// ---------- slide strip (drag to reorder) ----------
let dragId = null;
function renderStrip() {
  const list = rotation();
  $("strip").replaceChildren(...list.map((i) => {
    const pic = h("div", { class: "pic" });
    const file = i.media[0];
    if (file && /\.(mp4|webm)$/i.test(file)) pic.append(h("video", { src: "/media/" + file, muted: true, preload: "metadata" }));
    else if (file) pic.append(h("img", { src: "/media/" + file, alt: "", loading: "lazy" }));
    else pic.textContent = KIND_NAME[i.kind];
    const tile = h("div", { class: "tile" + (i.id === sel ? " sel" : ""), draggable: "true", tabindex: "0", role: "button",
      onclick: () => select(i.id), onkeydown: (e) => e.key === "Enter" && select(i.id),
      ondragstart: (e) => { dragId = i.id; e.dataTransfer.effectAllowed = "move"; },
      ondragover: (e) => { e.preventDefault(); tile.classList.add("drop-before"); },
      ondragleave: () => tile.classList.remove("drop-before"),
      ondrop: (e) => { e.preventDefault(); e.stopPropagation(); tile.classList.remove("drop-before"); moveTo(dragId, i.id); } },
    pic, h("div", { class: "t", dir: "auto" }, i.title || i.body.slice(0, 40) || KIND_NAME[i.kind]),
    h("div", null, pill(status(i)), i.priority === "urgent" ? h("span", { class: "pill urgent" }, "Urgent") : null));
    return tile;
  }));
}
$("strip").addEventListener("dragover", (e) => e.preventDefault());
$("strip").addEventListener("drop", (e) => { e.preventDefault(); moveTo(dragId, null); }); // dropped after the last tile

// The server moves one step at a time: step the item until it sits just before the target (or at the end).
async function moveTo(id, beforeId) {
  const ids = rotation().map((i) => i.id);
  const from = ids.indexOf(id);
  if (from < 0 || id === beforeId) return;
  const wasBefore = ids[from + 1] ?? null;
  let to = beforeId == null ? ids.length - 1 : ids.indexOf(beforeId);
  if (beforeId != null && from < to) to -= 1;
  try {
    for (let n = 0; n < Math.abs(to - from); n++) await api("POST", `items/${id}/move`, { dir: to > from ? "down" : "up" });
    if (to !== from) {
      toast("Order saved");
      remember("move", () => moveTo(id, wasBefore));
    }
  } catch (e) { toast(e.message, true); }
  await load();
}

// ---------- side panel: the selected item's settings ----------
function renderProps() {
  const box = $("props");
  const it = items.find((i) => i.id === sel);
  if (!it) {
    box.replaceChildren(h("div", { class: "card" }, h("h3", null, "How it works"),
      h("ul", null,
        h("li", null, "Click any text on the board and type. It is saved when you click somewhere else (Enter saves a one-line text, Esc cancels)."),
        h("li", null, "Click a slide below the board to show it; drag slides to change their order."),
        h("li", null, "Use + Add on the board to add an event, a calendar entry or a ticker line."),
        h("li", null, "Click an item to set its dates, urgency and schedule here."),
        h("li", null, "Settings, users, backups and the emergency alert stay in the classic control panel."))));
    return;
  }
  const f = {};
  const field = (label, input, hint) => h("label", null, label, hint ? h("span", { class: "hint" }, " " + hint) : null, input);
  const kids = [h("h3", null, KIND_NAME[it.kind]), h("div", null, pill(status(it)), it.created_by ? h("span", { class: "muted" }, "by " + it.created_by) : null)];

  f.title = h("input", { type: "text", value: it.title, dir: "auto", maxlength: 200 });
  kids.push(field(it.kind === "media" ? "Caption" : it.kind === "gallery" ? "Event name" : "Title", f.title,
    ["media", "notice", "gallery"].includes(it.kind) ? "(optional)" : ""));
  if (it.kind === "gallery") kids.push(h("p", { class: "muted" }, `${it.media.length} photos. To add or remove photos, use the classic control panel.`));
  if (it.kind === "notice") {
    f.body = h("textarea", { dir: "auto", maxlength: 3000 }, it.body);
    kids.push(field("Text", f.body, "(put ** before and after words for bold; start a line with - for a bullet)"));
  }
  if (it.kind === "event" || it.kind === "countdown") {
    f.date = h("input", { type: "date", value: (it.event_date || "").slice(0, 10) });
    f.time = h("input", { type: "time", value: (it.event_date || "").slice(11, 16) });
    kids.push(h("div", { class: "row" }, field("Date", f.date), field("Time", f.time, "(optional)")));
  }
  if (it.kind === "event") {
    f.location = h("input", { type: "text", value: it.location, dir: "auto", maxlength: 200 });
    kids.push(field("Place", f.location, "(optional)"));
  }
  if (it.kind === "calendar") {
    f.date = h("input", { type: "date", value: (it.event_date || "").slice(0, 10) });
    f.end = h("input", { type: "date", value: (it.end_date || "").slice(0, 10) });
    f.category = h("select", null, [["exam", "Exam"], ["holiday", "Holiday"], ["registration", "Registration"], ["event", "Event"], ["other", "Other"]]
      .map(([v, l]) => h("option", { value: v, selected: (it.category || "other") === v }, l)));
    kids.push(h("div", { class: "row" }, field("From", f.date), field("To", f.end, "(optional)")), field("Type", f.category));
  }
  if (ROTATION.includes(it.kind)) {
    f.duration = h("input", { type: "number", min: 3, max: 600, value: it.duration_s || "", placeholder: settings.slide_seconds });
    kids.push(field(it.kind === "gallery" ? "Seconds per photo" : "Seconds on screen", f.duration));
    f.urgent = h("input", { type: "checkbox", checked: it.priority === "urgent" });
    f.attention = h("input", { type: "checkbox", checked: !!it.attention });
    kids.push(h("label", { class: "check" }, f.urgent, "Urgent (shown first, red)"));
    if (it.priority === "urgent") kids.push(h("label", { class: "check" }, f.attention, "Flash to grab attention"));
  }
  if (it.kind === "notice" || it.kind === "media") {
    f.link = h("input", { type: "text", value: it.link, placeholder: "https://… (shown as a QR code)" });
    kids.push(field("Link", f.link, "(optional)"));
  }
  f.starts = h("input", { type: "datetime-local", value: dtValue(it.starts_at) });
  f.ends = h("input", { type: "datetime-local", value: dtValue(it.ends_at, true) });
  kids.push(h("div", { class: "row" }, field("Show from", f.starts), field("Show until", f.ends)));

  const collect = () => {
    const next = { ...it, title: f.title.value.trim(), starts_at: f.starts.value || null, ends_at: f.ends.value || null };
    if (f.body) next.body = f.body.value;
    if (f.time) next.event_date = f.date.value + (f.time.value ? "T" + f.time.value : "");
    else if (f.date) next.event_date = f.date.value;
    if (f.end) next.end_date = f.end.value || null;
    if (f.category) next.category = f.category.value;
    if (f.location) next.location = f.location.value;
    if (f.duration) next.duration_s = f.duration.value || null;
    if (f.urgent) {
      next.priority = f.urgent.checked ? "urgent" : "normal";
      next.attention = f.urgent.checked && f.attention.checked;
    }
    if (f.link) next.link = f.link.value.trim();
    return next;
  };
  const card = h("div", { class: "card" }, kids,
    h("div", { class: "actions" },
      h("button", { class: "danger", onclick: async () => {
        if (!confirm(`Delete "${it.title || KIND_NAME[it.kind]}"?`)) return;
        try {
          await api("DELETE", "items/" + it.id);
          // shortcut: undo adds a copy; its uploaded files are only kept until the server restarts (startup sweep).
          remember("delete", () => api("POST", "items", restorable(it)));
          toast("Deleted");
          sel = null;
          await load();
        } catch (e) { toast(e.message, true); }
      } }, "Delete"),
      h("button", { onclick: () => { sel = null; frame && frame.nbEdit.highlight(null); renderStrip(); renderProps(); } }, "Done")));
  card.addEventListener("change", () => saveItem(it, collect()));
  box.replaceChildren(card);
}

// Sidebar and ticker items the board is not showing right now (scheduled, past, waiting, or beyond the first six).
function renderHidden(onBoard) {
  const off = items.filter((i) => !ROTATION.includes(i.kind) && !onBoard.includes(i.id))
    .sort((a, b) => a.kind.localeCompare(b.kind) || (a.event_date || "").localeCompare(b.event_date || ""));
  $("hidden-box").replaceChildren(...(off.length ? [h("div", { class: "card" },
    h("h3", null, "Not on the board right now"),
    h("p", { class: "muted" }, "Scheduled, past, waiting for approval, or more than six in a list. Click one to change it."),
    h("ul", { class: "hidden-list" }, off.map((i) => h("li", { "data-id": i.id, class: i.id === sel ? "sel" : null, onclick: () => select(i.id) },
      pill(status(i)), h("bdi", null, i.title), h("span", { class: "muted" }, " · " + KIND_NAME[i.kind])))))] : []));
}

// ---------- the board ----------
window.nbVisual = {
  frameReady() { frame = $("board").contentWindow; push(); },
  select, saveField, add, undo: doUndo,
  selected: () => sel,
  refresh: () => push(),
};

$("board").addEventListener("load", () => {
  const doc = $("board").contentDocument;
  const s = doc.createElement("script");
  s.src = "/admin/visual-frame.js";
  doc.body.append(s);
});
$("board").src = "/display?preview=1&edit=1"; // only now, so the load above cannot be missed

// Draw the 1920x1080 board at whatever width the page has.
new ResizeObserver(() => {
  const wrap = $("board-wrap");
  const k = wrap.clientWidth / 1920;
  wrap.style.height = 1080 * k + "px";
  $("board").style.transform = `scale(${k})`;
}).observe($("board-wrap"));

(async () => {
  try {
    const r = await api("GET", "me");
    if (!r.authed) { $("login").hidden = false; return; }
    me = r.user;
    $("who").textContent = `${me.username} (${me.role})`;
    $("app").hidden = false;
    await load();
  } catch (e) {
    toast("Cannot reach the board: " + e.message, true);
  }
})();
