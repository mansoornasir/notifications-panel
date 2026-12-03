"use strict";
// Control panel. Plain JS, no build step.

const $ = (id) => document.getElementById(id);
let items = [];
let settings = {};
let disk = {};

// h("div", {class: "x", onclick: fn}, child, "text", ...) -> element. Text is always set as text, never HTML.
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

function toast(msg) {
  const t = $("toast");
  t.textContent = msg;
  t.hidden = false;
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => (t.hidden = true), 2500);
}

async function api(method, path, body) {
  const r = await fetch("/api/" + path, {
    method,
    headers: body ? { "Content-Type": "application/json" } : {},
    body: body ? JSON.stringify(body) : undefined,
    cache: "no-store",
  });
  let data = {};
  try { data = await r.json(); } catch (e) {}
  if (r.status === 401 && !path.startsWith("login")) { showAuth(false); throw new Error("Please log in"); }
  if (!r.ok) throw new Error(data.error || "Request failed (" + r.status + ")");
  return data;
}

const LIMITS = { image: 20, pdf: 20, video: 200 }; // MB, same as server
function kindOf(file) {
  const ext = file.name.split(".").pop().toLowerCase();
  if (["jpg", "jpeg", "png", "webp", "gif"].includes(ext)) return "image";
  if (ext === "pdf") return "pdf";
  if (["mp4", "webm"].includes(ext)) return "video";
  return null;
}

function upload(file, onProgress) {
  const k = kindOf(file);
  if (!k) return Promise.reject(new Error("Allowed: JPG, PNG, WEBP, GIF, PDF, MP4, WEBM"));
  if (file.size > LIMITS[k] * 1024 * 1024) return Promise.reject(new Error(`File too large (max ${LIMITS[k]} MB for ${k})`));
  return send(file, "/api/upload?name=" + encodeURIComponent(file.name), onProgress).then((d) => d.files);
}

// POST a file as the raw request body, with progress. Resolves with the JSON reply.
function send(file, url, onProgress) {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", url);
    xhr.upload.onprogress = (e) => e.lengthComputable && onProgress(e.loaded / e.total);
    xhr.onload = () => {
      let d = {};
      try { d = JSON.parse(xhr.responseText); } catch (e) {}
      xhr.status === 200 ? resolve(d) : reject(new Error(d.error || "Upload failed (" + xhr.status + ")"));
    };
    xhr.onerror = () => reject(new Error("Upload failed: connection lost"));
    xhr.send(file);
  });
}

// ---------- dates & status ----------
function parseDate(s, endOfDay) {
  if (!s) return null;
  if (s.length === 10) s += endOfDay ? "T23:59:59" : "T00:00:00";
  return new Date(s);
}
function status(i) {
  const now = new Date();
  const from = parseDate(i.starts_at), until = parseDate(i.ends_at, true);
  if (until && until < now) return "expired";
  if ((i.kind === "event" || i.kind === "calendar") && parseDate(i.end_date || i.event_date, true) < now) return "expired";
  if (from && from > now) return "scheduled";
  return "live";
}
const STATUS_TEXT = { live: "Live", scheduled: "Scheduled", expired: "Expired" };
const fDate = new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short", year: "numeric" });
const fDT = new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short", hour: "numeric", minute: "2-digit" });
const showDate = (s) => (s ? (s.length > 10 ? fDT : fDate).format(parseDate(s)) : "");
const isVideo = (n) => /\.(mp4|webm)$/i.test(n);

function thumb(name, label) {
  if (!name) return h("div", { class: "thumb" }, label || "Text");
  if (isVideo(name)) return h("div", { class: "thumb" }, h("video", { src: "/media/" + name, muted: true, preload: "metadata" }));
  return h("div", { class: "thumb" }, h("img", { src: "/media/" + name, loading: "lazy", alt: "" }));
}

// ---------- views ----------
const VIEWS = {
  notices: {
    title: "Notices & media",
    kinds: ["notice", "media"],
    add: [["notice", "+ Text notice"], ["media", "+ Poster / PDF / Video"]],
    sort: (a, b) => a.sort - b.sort || a.id - b.id,
    movable: true,
    empty: "Nothing in the rotation yet. Add a text notice or upload a poster, PDF or video.",
    describe: (i) => {
      const parts = [];
      if (i.kind === "media") parts.push(i.media.length > 1 ? `${i.media.length} pages` : isVideo(i.media[0] || "") ? "Video" : "Image");
      else parts.push("Text notice");
      if (i.duration_s) parts.push(i.duration_s + "s");
      return parts;
    },
  },
  events: {
    title: "Upcoming events",
    kinds: ["event"],
    add: [["event", "+ Event"]],
    sort: (a, b) => (a.event_date < b.event_date ? -1 : 1),
    empty: "No events. Events appear in the sidebar until their date passes.",
    describe: (i) => [showDate(i.event_date), i.location],
  },
  calendar: {
    title: "Academic calendar",
    kinds: ["calendar"],
    add: [["calendar", "+ Calendar entry"]],
    sort: (a, b) => (a.event_date < b.event_date ? -1 : 1),
    empty: "No calendar entries. Add exams, holidays, registration dates…",
    describe: (i) => [i.category, showDate(i.event_date) + (i.end_date && i.end_date !== i.event_date ? " – " + showDate(i.end_date) : "")],
  },
  ticker: {
    title: "Ticker",
    kinds: ["ticker"],
    add: [["ticker", "+ Ticker message"]],
    sort: (a, b) => a.sort - b.sort || a.id - b.id,
    movable: true,
    empty: "No ticker messages. Short one-line updates scroll along the bottom of the screen.",
    describe: () => [],
  },
};

function currentView() {
  const v = location.hash.slice(1);
  return VIEWS[v] || v === "emergency" || v === "settings" ? v : "notices";
}

async function load() {
  const [a, b] = await Promise.all([api("GET", "items"), api("GET", "settings")]);
  items = a.items;
  settings = b.settings;
  disk = b;
  $("recovery-text").textContent = b.recovery_note || "";
  $("recovery").hidden = !b.recovery_note;
  document.documentElement.style.setProperty("--accent", settings.accent || "#1f6feb");
  render();
}

function render() {
  const view = currentView();
  document.querySelectorAll("nav a[data-view]").forEach((a) => a.classList.toggle("on", a.dataset.view === view));
  const main = $("view");
  if (view === "emergency") return main.replaceChildren(renderEmergency());
  if (view === "settings") return main.replaceChildren(...renderSettings());
  const v = VIEWS[view];
  const list = items.filter((i) => v.kinds.includes(i.kind)).sort(v.sort);
  const rows = list.map((i, n) => {
    const st = status(i);
    return h("div", { class: "item" },
      i.kind === "event" || i.kind === "calendar" || i.kind === "ticker" ? null : thumb(i.media[0]),
      h("div", { class: "info" },
        h("div", { class: "t", dir: "auto" }, i.title || i.body.slice(0, 80) || "(untitled)"),
        h("div", { class: "s" },
          h("span", { class: "pill " + st }, STATUS_TEXT[st]),
          i.priority === "urgent" ? h("span", { class: "pill urgent" }, "Urgent") : null,
          [...v.describe(i), i.starts_at && "from " + showDate(i.starts_at), i.ends_at && "until " + showDate(i.ends_at)]
            .filter(Boolean).join(" · "))),
      h("div", { class: "actions" },
        v.movable ? h("button", { class: "icon", title: "Move up", disabled: n === 0, onclick: () => move(i, "up") }, "↑") : null,
        v.movable ? h("button", { class: "icon", title: "Move down", disabled: n === list.length - 1, onclick: () => move(i, "down") }, "↓") : null,
        h("button", { onclick: () => openEditor(i.kind, i) }, "Edit"),
        h("button", { class: "danger", onclick: () => remove(i) }, "Delete")));
  });
  main.replaceChildren(
    h("div", { class: "head" }, h("h1", null, v.title),
      h("div", { class: "row" }, v.add.map(([k, label]) => h("button", { class: "primary", onclick: () => openEditor(k) }, label)))),
    rows.length ? h("div", { class: "list" }, rows) : h("div", { class: "empty" }, v.empty));
}

async function move(i, dir) {
  try { await api("POST", `items/${i.id}/move`, { dir }); await load(); } catch (e) { toast(e.message); }
}

async function remove(i) {
  if (!confirm(`Delete "${i.title || "this item"}"? This cannot be undone.`)) return;
  try { await api("DELETE", "items/" + i.id); toast("Deleted"); await load(); } catch (e) { toast(e.message); }
}

function renderEmergency() {
  const live = !!settings.emergency;
  const ta = h("textarea", { id: "em", dir: "auto", placeholder: "e.g. Campus closed today due to weather. Stay safe." }, settings.emergency || "");
  const save = async (text) => {
    try {
      await api("PUT", "settings", { emergency: text });
      toast(text ? "Alert is now showing on the display" : "Alert cleared");
      await load();
    } catch (e) { toast(e.message); }
  };
  return h("div", null,
    h("div", { class: "head" }, h("h1", null, "Emergency alert")),
    h("div", { class: "card" + (live ? " em-live" : "") },
      h("p", null, live ? h("strong", null, "An alert is showing on the display right now.")
        : "Takes over the whole screen in red until you clear it. Use for closures, safety notices and urgent changes."),
      h("label", null, "Alert message", ta),
      h("div", { class: "row end" },
        live ? h("button", { onclick: () => save("") }, "Clear alert") : null,
        h("button", { class: "danger solid", onclick: () => ta.value.trim() ? save(ta.value.trim()) : toast("Write a message first") },
          live ? "Update alert" : "Show alert now"))));
}

function renderSettings() {
  let logo = settings.logo;
  const logoBox = h("div", { class: "previews" }, logo ? thumb(logo) : null);
  const prog = h("progress", { hidden: true, max: 1 });
  const f = {
    name: h("input", { type: "text", value: settings.name, dir: "auto" }),
    subtitle: h("input", { type: "text", value: settings.subtitle, dir: "auto", placeholder: "e.g. Department of Computer Science" }),
    slide: h("input", { type: "number", min: 3, max: 600, value: settings.slide_seconds }),
    accent: h("input", { type: "color", value: settings.accent || "#1f6feb" }),
    sleepFrom: h("input", { type: "time", value: settings.sleep_from || "" }),
    sleepUntil: h("input", { type: "time", value: settings.sleep_until || "" }),
  };
  const logoInput = h("input", { type: "file", accept: "image/png,image/jpeg,image/webp" });
  logoInput.addEventListener("change", async () => {
    const file = logoInput.files[0];
    if (!file) return;
    prog.hidden = false;
    try { [logo] = await upload(file, (p) => (prog.value = p)); logoBox.replaceChildren(thumb(logo)); }
    catch (e) { toast(e.message); }
    prog.hidden = true;
  });
  const saveGeneral = async () => {
    try {
      if (!f.sleepFrom.value !== !f.sleepUntil.value) throw new Error("Set both sleep times, or clear both");
      await api("PUT", "settings", { name: f.name.value, subtitle: f.subtitle.value, slide_seconds: f.slide.value, accent: f.accent.value, logo: logo || "",
        sleep_from: f.sleepFrom.value, sleep_until: f.sleepUntil.value });
      toast("Saved");
      await load();
    } catch (e) { toast(e.message); }
  };
  const pw = { cur: h("input", { type: "password", autocomplete: "current-password" }), nw: h("input", { type: "password", autocomplete: "new-password" }) };
  const changePw = async () => {
    try { await api("POST", "password", { current: pw.cur.value, new: pw.nw.value }); pw.cur.value = pw.nw.value = ""; toast("Password changed"); }
    catch (e) { toast(e.message); }
  };
  const gb = (b) => (b / 1024 ** 3).toFixed(1) + " GB";
  const ago = (s) => (s < 90 ? `${s} s` : s < 5400 ? `${Math.round(s / 60)} min` : `${Math.round(s / 3600)} h`) + " ago";
  const screens = disk.screens || [];
  const restoreProg = h("progress", { hidden: true, max: 1 });
  const restoreInput = h("input", { type: "file", accept: ".zip,application/zip", hidden: true });
  restoreInput.addEventListener("change", async () => {
    const file = restoreInput.files[0];
    restoreInput.value = "";
    if (!file || !confirm("Replace ALL current content with this backup?\n\nThe admin password also becomes the one used when the backup was made.\n\nThis cannot be undone, so download a backup of the current content first if you might need it.")) return;
    restoreProg.hidden = false;
    try { await send(file, "/api/restore", (p) => (restoreProg.value = p)); toast("Backup restored"); await load(); }
    catch (e) { toast(e.message); }
    restoreProg.hidden = true;
  });
  return [
    h("div", { class: "head" }, h("h1", null, "Settings")),
    h("div", { class: "card" },
      h("h3", null, "Display"),
      h("label", null, "Institution name", f.name),
      h("label", null, "Subtitle ", h("span", { class: "hint" }, "(optional)"), f.subtitle),
      h("div", { class: "upload" }, h("label", null, "Logo ", h("span", { class: "hint" }, "(PNG with transparent background looks best)"), logoInput),
        prog, logoBox, logo ? h("button", { class: "link", onclick: () => { logo = ""; logoBox.replaceChildren(); } }, "Remove logo") : null),
      h("div", { class: "row" },
        h("label", null, "Seconds per slide", f.slide),
        h("label", null, "Accent colour", f.accent)),
      h("div", { class: "row" },
        h("label", null, "Screen off at ", h("span", { class: "hint" }, "(optional)"), f.sleepFrom),
        h("label", null, "Screen on at", f.sleepUntil)),
      h("p", { class: "muted" }, "Every night between these times the screen turns off. It stays on during an emergency alert. Leave both empty to keep it on."),
      h("div", { class: "row end" }, h("button", { class: "primary", onclick: saveGeneral }, "Save"))),
    h("div", { class: "card", style: "margin-top:16px" },
      h("h3", null, "Change password"),
      h("div", { class: "row" }, h("label", null, "Current password", pw.cur), h("label", null, "New password (8+ characters)", pw.nw)),
      h("div", { class: "row end" }, h("button", { onclick: changePw }, "Change password"))),
    h("div", { class: "card", style: "margin-top:16px" },
      h("h3", null, "Backup"),
      h("p", { class: "muted" }, "The board keeps its own daily copy of the database. To be safe if the SD card fails, also download a full backup (content and files) after big changes and keep it on another computer."),
      h("div", { class: "row end" }, restoreInput, restoreProg,
        h("button", { onclick: () => restoreInput.click() }, "Restore from backup…"),
        h("a", { class: "btn", href: "/api/backup", download: "" }, "Download backup"))),
    h("p", { class: "muted" }, `Storage: ${gb(disk.disk_free)} free of ${gb(disk.disk_total)}.`),
    h("p", { class: "muted" }, screens.length
      ? "Screens: " + screens.map((s) => `${s.ip} checked in ${ago(s.ago_s)}`).join(" · ") + "."
      : "No screen has checked in since the server started."),
  ];
}

// ---------- editor ----------
const KIND_TITLE = { notice: "Text notice", media: "Poster / PDF / Video", event: "Event", calendar: "Calendar entry", ticker: "Ticker message" };
let editing = null; // { kind, item, media, read }

function openEditor(kind, item) {
  const it = item || { kind, title: "", body: "", media: [], priority: "normal" };
  editing = { kind, item, media: [...(it.media || [])] };
  $("editor-title").textContent = (item ? "Edit " : "New ") + KIND_TITLE[kind].toLowerCase();
  $("editor-err").textContent = "";
  const F = {};
  const fields = [];
  const text = (name, label, value, extra) => (F[name] = h("input", { type: "text", value: value || "", dir: "auto", ...extra }), h("label", null, label, F[name]));

  if (kind === "notice") {
    fields.push(text("title", "Title", it.title, { maxlength: 200 }));
    F.body = h("textarea", { dir: "auto", maxlength: 3000 }, it.body || "");
    fields.push(h("label", null, "Text ", h("span", { class: "hint" }, "(Urdu and English both work)"), F.body));
    fields.push(uploader("Image (optional)", "image/png,image/jpeg,image/webp,image/gif", true));
  }
  if (kind === "media") {
    fields.push(uploader("File: image, PDF (each page becomes a slide, max 10) or MP4 video (H.264, up to 1080p)",
      "image/png,image/jpeg,image/webp,image/gif,application/pdf,video/mp4,video/webm", false));
    fields.push(text("title", "Caption (optional)", it.title, { maxlength: 200 }));
  }
  if (kind === "notice" || kind === "media") {
    F.urgent = h("input", { type: "checkbox", checked: it.priority === "urgent" });
    F.duration = h("input", { type: "number", min: 3, max: 600, value: it.duration_s || "", placeholder: settings.slide_seconds });
    fields.push(h("div", { class: "row" },
      h("label", null, "Seconds on screen ", h("span", { class: "hint" }, "(videos play to the end)"), F.duration),
      h("label", { class: "check" }, F.urgent, "Urgent (shown first, red)")));
  }
  if (kind === "event") {
    fields.push(text("title", "Event name", it.title, { maxlength: 200, required: true }));
    F.date = h("input", { type: "date", value: (it.event_date || "").slice(0, 10), required: true });
    F.time = h("input", { type: "time", value: (it.event_date || "").slice(11, 16) });
    fields.push(h("div", { class: "row" }, h("label", null, "Date", F.date), h("label", null, "Time ", h("span", { class: "hint" }, "(optional)"), F.time)));
    fields.push(text("location", "Location (optional)", it.location, { maxlength: 200 }));
  }
  if (kind === "calendar") {
    fields.push(text("title", "Title", it.title, { maxlength: 200, required: true, placeholder: "e.g. Final exams" }));
    F.date = h("input", { type: "date", value: (it.event_date || "").slice(0, 10), required: true });
    F.end = h("input", { type: "date", value: (it.end_date || "").slice(0, 10) });
    fields.push(h("div", { class: "row" }, h("label", null, "Start date", F.date), h("label", null, "End date ", h("span", { class: "hint" }, "(optional)"), F.end)));
    F.category = h("select", null, ["exam", "holiday", "registration", "event", "other"].map((c) =>
      h("option", { value: c, selected: (it.category || "other") === c }, c[0].toUpperCase() + c.slice(1))));
    fields.push(h("label", null, "Type", F.category));
  }
  if (kind === "ticker") {
    fields.push(text("title", "Message", it.title, { maxlength: 200, required: true, placeholder: "e.g. Library open until 10 pm during exams" }));
  }

  F.starts = h("input", { type: "datetime-local", value: dtValue(it.starts_at) });
  F.ends = h("input", { type: "datetime-local", value: dtValue(it.ends_at, true) });
  fields.push(h("details", { open: !!(it.starts_at || it.ends_at) },
    h("summary", null, "Schedule (optional): show only between these times"),
    h("div", { class: "row" }, h("label", null, "Show from", F.starts), h("label", null, "Show until", F.ends))));

  editing.F = F;
  $("editor-fields").replaceChildren(...fields);
  $("editor").showModal();
}

function dtValue(s, end) {
  if (!s) return "";
  return s.length === 10 ? s + (end ? "T23:59" : "T00:00") : s.slice(0, 16);
}

function uploader(label, accept, optional) {
  const input = h("input", { type: "file", accept });
  const prog = h("progress", { max: 1, hidden: true });
  const previews = h("div", { class: "previews" });
  const draw = () => {
    previews.replaceChildren(...editing.media.map((m) => thumb(m)));
    if (optional && editing.media.length) previews.append(h("button", { type: "button", class: "link", onclick: () => { editing.media = []; draw(); } }, "Remove image"));
  };
  input.addEventListener("change", async () => {
    const file = input.files[0];
    if (!file) return;
    $("editor-err").textContent = "";
    $("editor-save").disabled = true;
    prog.hidden = false;
    prog.value = 0;
    try {
      const names = await upload(file, (p) => (prog.value = p));
      editing.media = optional ? names.slice(0, 1) : names;
      if (file.name.toLowerCase().endsWith(".pdf")) prog.value = 1;
      draw();
    } catch (e) {
      $("editor-err").textContent = e.message;
    }
    input.value = "";
    prog.hidden = true;
    $("editor-save").disabled = false;
  });
  setTimeout(draw);
  return h("div", { class: "upload" }, h("label", null, label, input), prog, previews);
}

async function saveEditor(ev) {
  ev.preventDefault();
  const { kind, item, F } = editing;
  const body = {
    kind,
    title: F.title ? F.title.value : "",
    body: F.body ? F.body.value : "",
    location: F.location ? F.location.value : "",
    media: editing.media,
    priority: F.urgent && F.urgent.checked ? "urgent" : "normal",
    duration_s: F.duration ? F.duration.value || null : null,
    category: F.category ? F.category.value : "",
    event_date: F.date ? F.date.value + (F.time && F.time.value ? "T" + F.time.value : "") : null,
    end_date: F.end ? F.end.value || null : null,
    starts_at: F.starts.value || null,
    ends_at: F.ends.value || null,
  };
  $("editor-save").disabled = true;
  try {
    await api(item ? "PUT" : "POST", item ? "items/" + item.id : "items", body);
    $("editor").close();
    toast("Saved. The display updates within 30 seconds.");
    await load();
  } catch (e) {
    $("editor-err").textContent = e.message;
  }
  $("editor-save").disabled = false;
}

// ---------- auth ----------
let setupMode = false;
function showAuth(needsSetup) {
  setupMode = needsSetup;
  $("panel").hidden = true;
  $("auth").hidden = false;
  $("auth-hint").textContent = needsSetup ? "First run: choose an admin password (8+ characters)." : "Log in to manage the display.";
  $("auth-pw2-row").hidden = !needsSetup;
  $("auth-pw").autocomplete = needsSetup ? "new-password" : "current-password";
  $("auth-btn").textContent = needsSetup ? "Set password" : "Log in";
  $("auth-pw").focus();
}

$("auth-form").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  $("auth-err").textContent = "";
  const pw = $("auth-pw").value;
  if (setupMode && pw !== $("auth-pw2").value) return ($("auth-err").textContent = "Passwords do not match");
  $("auth-btn").disabled = true;
  try {
    await api("POST", setupMode ? "setup" : "login", { password: pw });
    $("auth-pw").value = $("auth-pw2").value = "";
    start();
  } catch (e) {
    $("auth-err").textContent = e.message;
  }
  $("auth-btn").disabled = false;
});

$("logout").addEventListener("click", async () => {
  await api("POST", "logout").catch(() => {});
  showAuth(false);
});

$("recovery-ok").addEventListener("click", async () => {
  try { await api("DELETE", "recovery-note"); $("recovery").hidden = true; } catch (e) { toast(e.message); }
});

$("editor-form").addEventListener("submit", saveEditor);
$("editor-cancel").addEventListener("click", () => $("editor").close());
window.addEventListener("hashchange", render);

async function start() {
  try {
    const me = await api("GET", "me");
    if (!me.authed) return showAuth(me.needs_setup);
    $("auth").hidden = true;
    $("panel").hidden = false;
    await load();
  } catch (e) {
    $("view").textContent = "Cannot reach the server: " + e.message;
  }
}
start();
