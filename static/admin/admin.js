"use strict";
// Control panel. Plain JS, no build step.

const $ = (id) => document.getElementById(id);
let items = [];
let settings = {};
let disk = {};
let me = null; // { id, username, role }
const isAdmin = () => me && me.role === "admin";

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
  toast.timer = setTimeout(() => (t.hidden = true), 3000);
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

// Phone photos are 5-12 MB and far bigger than the TV. Redraw them at 1920 px at most before upload:
// less SD card space, and the Pi decodes them faster. Same format as before (PNG keeps transparency); GIF untouched.
const SHRINK_PX = 1920, SHRINK_ABOVE = 1.5 * 1024 * 1024;
async function shrink(file) {
  const ext = file.name.split(".").pop().toLowerCase();
  if (!["jpg", "jpeg", "png", "webp"].includes(ext)) return file;
  let bmp;
  try { bmp = await createImageBitmap(file); } catch (e) { return file; } // the browser applies EXIF rotation
  const scale = Math.min(1, SHRINK_PX / Math.max(bmp.width, bmp.height));
  if (scale === 1 && file.size <= SHRINK_ABOVE) return file;
  const c = h("canvas", { width: Math.round(bmp.width * scale), height: Math.round(bmp.height * scale) });
  c.getContext("2d").drawImage(bmp, 0, 0, c.width, c.height);
  const type = ext === "png" ? "image/png" : ext === "webp" ? "image/webp" : "image/jpeg";
  const blob = await new Promise((res) => c.toBlob(res, type, 0.85));
  // Keep the original if it isn't smaller, or if the browser can't write this format (Safari gives PNG for WebP).
  if (!blob || blob.type !== type || blob.size >= file.size) return file;
  return new File([blob], file.name, { type });
}

async function upload(file, onProgress) {
  const k = kindOf(file);
  if (!k) throw new Error("Allowed: JPG, PNG, WEBP, GIF, PDF, MP4, WEBM");
  if (k === "image") file = await shrink(file);
  if (file.size > LIMITS[k] * 1024 * 1024) throw new Error(`File too large (max ${LIMITS[k]} MB for ${k})`);
  return (await send(file, "/api/upload?name=" + encodeURIComponent(file.name), onProgress)).files;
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
  if (i.status === "pending") return "pending";
  const now = new Date();
  const from = parseDate(i.starts_at), until = parseDate(i.ends_at, true);
  if (until && until < now) return "expired";
  if ((i.kind === "event" || i.kind === "calendar" || i.kind === "countdown") && parseDate(i.end_date || i.event_date, true) < now) return "expired";
  if (from && from > now) return "scheduled";
  return "live";
}
const STATUS_TEXT = { live: "Live", scheduled: "Scheduled", expired: "Expired", pending: "Waiting for approval" };
const fDate = new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short", year: "numeric" });
const fDT = new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short", hour: "numeric", minute: "2-digit" });
const showDate = (s) => (s ? (s.length > 10 ? fDT : fDate).format(parseDate(s)) : "");
const utc = (s) => new Date(s.replace(" ", "T") + "Z"); // SQLite datetime('now')
const isVideo = (n) => /\.(mp4|webm)$/i.test(n);
// Icons (from Feather, MIT licence): drawn inline so the panel needs no icon font or internet.
const ICONS = {
  plus: '<path d="M12 5v14M5 12h14"/>',
  edit: '<path d="M17 3a2.83 2.83 0 1 1 4 4L7.5 20.5 2 22l1.5-5.5z"/>',
  trash: '<path d="M3 6h18M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/>',
  up: '<path d="M12 19V5M5 12l7-7 7 7"/>',
  down: '<path d="M12 5v14M19 12l-7 7-7-7"/>',
  check: '<path d="M20 6 9 17l-5-5"/>',
  notice: '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><path d="M14 2v6h6M16 13H8M16 17H8M10 9H8"/>',
  image: '<rect x="3" y="3" width="18" height="18" rx="2"/><circle cx="8.5" cy="8.5" r="1.5"/><path d="m21 15-5-5L5 21"/>',
  clock: '<circle cx="12" cy="12" r="10"/><path d="M12 6v6l4 2"/>',
  star: '<path d="M12 2l3.09 6.26L22 9.27l-5 4.87 1.18 6.88L12 17.77l-6.18 3.25L7 14.14 2 9.27l6.91-1.01z"/>',
  calendar: '<rect x="3" y="4" width="18" height="18" rx="2"/><path d="M16 2v4M8 2v4M3 10h18"/>',
  ticker: '<rect x="2" y="7" width="20" height="10" rx="2"/><path d="M6 12h8M16 10l2 2-2 2"/>',
  alert: '<path d="M10.29 3.86 1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z"/><path d="M12 9v4M12 17h.01"/>',
  settings: '<path d="M4 21v-7M4 10V3M12 21v-9M12 8V3M20 21v-5M20 12V3M1 14h6M9 8h6M17 16h6"/>',
  users: '<path d="M17 21v-2a4 4 0 0 0-4-4H5a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M23 21v-2a4 4 0 0 0-3-3.87M16 3.13a4 4 0 0 1 0 7.75"/>',
  activity: '<path d="M22 12h-4l-3 9L9 3l-3 9H2"/>',
  monitor: '<rect x="2" y="3" width="20" height="14" rx="2"/><path d="M8 21h8M12 17v4"/>',
  book: '<path d="M4 19.5A2.5 2.5 0 0 1 6.5 17H20"/><path d="M6.5 2H20v20H6.5A2.5 2.5 0 0 1 4 19.5v-15A2.5 2.5 0 0 1 6.5 2z"/>',
  logout: '<path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4M16 17l5-5-5-5M21 12H9"/>',
  upload: '<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4M17 8l-5-5-5 5M12 3v12"/>',
};
const KIND_ICON = { notice: "notice", media: "image", countdown: "clock", event: "star", calendar: "calendar", ticker: "ticker" };
const NAV_ICON = { notices: "notice", events: "star", calendar: "calendar", ticker: "ticker", emergency: "alert",
  settings: "settings", users: "users", activity: "activity" };
function icon(name) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("class", "i");
  svg.setAttribute("aria-hidden", "true");
  svg.innerHTML = ICONS[name]; // constant markup above, never user text
  return svg;
}
function navIcons() {
  document.querySelectorAll("nav a[data-view]").forEach((a) => a.querySelector("svg") || a.prepend(icon(NAV_ICON[a.dataset.view])));
  for (const [sel, name] of [['a[href="/display"]', "monitor"], ['a[href="/admin/guide.html"]', "book"], ["#logout", "logout"]]) {
    const a = document.querySelector(".nav-foot " + sel);
    if (a && !a.querySelector("svg")) a.prepend(icon(name));
  }
}

const screenNames = () => (settings.screen_names || "").split(",").filter(Boolean);

function thumb(name, label, ic) {
  if (!name) return h("div", { class: "thumb" }, ic ? icon(ic) : null, label || "Text");
  if (isVideo(name)) return h("div", { class: "thumb" }, h("video", { src: "/media/" + name, muted: true, preload: "metadata" }));
  return h("div", { class: "thumb" }, h("img", { src: "/media/" + name, loading: "lazy", alt: "" }));
}

// ---------- views ----------
const VIEWS = {
  notices: {
    title: "Notices & media",
    kinds: ["notice", "media", "countdown"],
    add: [["notice", "Text notice"], ["media", "Poster / PDF / Video"], ["countdown", "Countdown"]],
    sort: (a, b) => a.sort - b.sort || a.id - b.id,
    movable: true,
    empty: "Nothing in the rotation yet. Add a text notice, a countdown, or upload a poster, PDF or video.",
    describe: (i) => {
      const parts = [];
      if (i.kind === "media") parts.push(i.media.length > 1 ? `${i.media.length} pages` : isVideo(i.media[0] || "") ? "Video" : "Image");
      else if (i.kind === "countdown") parts.push("Countdown to " + showDate(i.event_date));
      else parts.push("Text notice");
      if (i.link) parts.push("QR code");
      if (i.duration_s) parts.push(i.duration_s + "s");
      return parts;
    },
  },
  events: {
    title: "Upcoming events",
    kinds: ["event"],
    add: [["event", "Event"]],
    importKind: "event",
    sort: (a, b) => (a.event_date < b.event_date ? -1 : 1),
    empty: "No events. Events appear in the sidebar until their date passes.",
    describe: (i) => [showDate(i.event_date), i.location],
  },
  calendar: {
    title: "Academic calendar",
    kinds: ["calendar"],
    add: [["calendar", "Calendar entry"]],
    importKind: "calendar",
    sort: (a, b) => (a.event_date < b.event_date ? -1 : 1),
    empty: "No calendar entries. Add exams, holidays, registration dates, or import them from a spreadsheet.",
    describe: (i) => [i.category, showDate(i.event_date) + (i.end_date && i.end_date !== i.event_date ? " – " + showDate(i.end_date) : "")],
  },
  ticker: {
    title: "Ticker",
    kinds: ["ticker"],
    add: [["ticker", "Ticker message"]],
    sort: (a, b) => a.sort - b.sort || a.id - b.id,
    movable: true,
    empty: "No ticker messages. Short one-line updates scroll along the bottom of the screen.",
    describe: () => [],
  },
};
const ADMIN_VIEWS = ["emergency", "users", "activity"];

function currentView() {
  const v = location.hash.slice(1);
  if (VIEWS[v] || v === "settings") return v;
  if (ADMIN_VIEWS.includes(v) && isAdmin()) return v;
  return "notices";
}

async function load() {
  const t0 = Date.now();
  const [a, b] = await Promise.all([api("GET", "items"), api("GET", "settings")]);
  items = a.items;
  settings = b.settings;
  disk = b;
  renderAlerts(b.warnings || [], b.now * 1000 - (t0 + Date.now()) / 2);
  $("recovery-text").textContent = b.recovery_note || "";
  $("recovery").hidden = !b.recovery_note;
  document.documentElement.style.setProperty("--accent", settings.accent || "#1f6feb");
  const pending = items.filter((i) => i.status === "pending").length;
  $("nav-pending").textContent = pending && isAdmin() ? String(pending) : "";
  render();
}

// Problems found by the server, plus the board's clock compared with this computer's.
function renderAlerts(warnings, clockOffset) {
  const rows = warnings.map(([level, text]) => h("div", { class: "alert " + level, dir: "auto" }, text));
  if (Math.abs(clockOffset) > 5 * 60 * 1000) {
    const m = Math.round(Math.abs(clockOffset) / 60000);
    const by = m >= 2 * 24 * 60 ? Math.round(m / 1440) + " days" : m >= 120 ? Math.round(m / 60) + " hours" : m + " minutes";
    rows.unshift(h("div", { class: "alert warn" },
      h("span", null, `The board's clock is ${by} ${clockOffset < 0 ? "behind" : "ahead of"} this computer, so night sleep and start/end dates happen at the wrong time.` +
        (isAdmin() ? "" : " Ask an admin to fix it from this panel.")),
      isAdmin() ? h("button", { onclick: setClock }, "Set the board's clock to this computer's time") : null));
  }
  $("alerts").replaceChildren(...rows);
}

async function setClock() {
  const t = new Intl.DateTimeFormat("en-GB", { dateStyle: "full", timeStyle: "short" }).format(new Date());
  if (!confirm(`Set the board's clock to ${t}?\n\nOnly if this computer's time is right.`)) return;
  try { await api("POST", "clock", { now: Date.now() }); toast("Board clock set"); await load(); } catch (e) { toast(e.message); }
}

async function render() {
  const view = currentView();
  document.querySelectorAll("nav a[data-view]").forEach((a) => a.classList.toggle("on", a.dataset.view === view));
  const main = $("view");
  if (view === "emergency") return main.replaceChildren(renderEmergency());
  if (view === "settings") return main.replaceChildren(...renderSettings());
  if (view === "users") return main.replaceChildren(...(await renderUsers()));
  if (view === "activity") return main.replaceChildren(...(await renderActivity()));
  const v = VIEWS[view];
  const list = items.filter((i) => v.kinds.includes(i.kind)).sort(v.sort);
  const rows = list.map((i, n) => {
    const st = status(i);
    const where = i.screens && i.screens.length ? "only " + i.screens.join(", ") : "";
    return h("div", { class: "item" + (st === "pending" ? " is-pending" : "") },
      i.kind === "event" || i.kind === "calendar" || i.kind === "ticker" ? h("div", { class: "kind-ic" }, icon(KIND_ICON[i.kind]))
        : thumb(i.media[0], i.kind === "countdown" ? "Countdown" : "Text", KIND_ICON[i.kind]),
      h("div", { class: "info" },
        h("div", { class: "t", dir: "auto" }, i.title || i.body.slice(0, 80) || "(untitled)"),
        h("div", { class: "s" },
          h("span", { class: "pill " + st }, STATUS_TEXT[st]),
          i.priority === "urgent" ? h("span", { class: "pill urgent" }, i.attention ? "Urgent, flashing" : "Urgent") : null,
          [...v.describe(i), where, i.starts_at && "from " + showDate(i.starts_at), i.ends_at && "until " + showDate(i.ends_at),
            i.created_by && "by " + i.created_by].filter(Boolean).join(" · "))),
      h("div", { class: "actions" },
        st === "pending" && isAdmin() ? h("button", { class: "primary", onclick: () => approve(i) }, icon("check"), "Approve") : null,
        v.movable ? h("button", { class: "icon", title: "Move up", "aria-label": "Move up", disabled: n === 0, onclick: () => move(i, "up") }, icon("up")) : null,
        v.movable ? h("button", { class: "icon", title: "Move down", "aria-label": "Move down", disabled: n === list.length - 1, onclick: () => move(i, "down") }, icon("down")) : null,
        h("button", { onclick: () => openEditor(i.kind, i) }, icon("edit"), "Edit"),
        h("button", { class: "danger", onclick: () => remove(i) }, icon("trash"), "Delete")));
  });
  main.replaceChildren(
    h("div", { class: "head" }, h("h1", null, v.title),
      h("div", { class: "row" },
        v.importKind ? h("button", { onclick: () => openImport(v.importKind) }, icon("upload"), "Import from Excel / CSV") : null,
        v.add.map(([k, label]) => h("button", { class: "primary", onclick: () => openEditor(k) }, icon("plus"), label)))),
    rows.length ? h("div", { class: "list" }, rows) : h("div", { class: "empty" }, v.empty));
}

async function move(i, dir) {
  try { await api("POST", `items/${i.id}/move`, { dir }); await load(); } catch (e) { toast(e.message); }
}

async function approve(i) {
  try { await api("POST", `items/${i.id}/approve`); toast("Approved. It shows on the display within 30 seconds."); await load(); } catch (e) { toast(e.message); }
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
      toast(text ? "Alert is now showing on every screen" : "Alert cleared");
      await load();
    } catch (e) { toast(e.message); }
  };
  return h("div", null,
    h("div", { class: "head" }, h("h1", null, "Emergency alert")),
    h("div", { class: "card" + (live ? " em-live" : "") },
      h("p", null, live ? h("strong", null, "An alert is showing on every screen right now.")
        : "Takes over every screen in red until you clear it. Use for closures, safety notices and urgent changes."),
      h("label", null, "Alert message", ta),
      h("div", { class: "row end" },
        live ? h("button", { onclick: () => save("") }, "Clear alert") : null,
        h("button", { class: "danger solid", onclick: () => ta.value.trim() ? save(ta.value.trim()) : toast("Write a message first") },
          icon("alert"), live ? "Update alert" : "Show alert now"))));
}

// ---------- settings ----------
const CITIES = [
  ["Karachi", 24.8607, 67.0011], ["Lahore", 31.5204, 74.3587], ["Islamabad", 33.6844, 73.0479],
  ["Rawalpindi", 33.5651, 73.0169], ["Peshawar", 34.0151, 71.5249], ["Quetta", 30.1798, 66.975],
  ["Multan", 30.1575, 71.5249], ["Faisalabad", 31.4504, 73.135], ["Hyderabad", 25.396, 68.3578],
  ["Gujranwala", 32.1877, 74.1945], ["Sialkot", 32.4945, 74.5229], ["Bahawalpur", 29.3956, 71.6836],
];

function card(title, ...kids) {
  return h("div", { class: "card", style: "margin-top:16px" }, h("h3", null, title), ...kids);
}

async function saveSettings(values, msg) {
  try { await api("PUT", "settings", values); toast(msg || "Saved"); await load(); } catch (e) { toast(e.message); }
}

function passwordCard() {
  const pw = { cur: h("input", { type: "password", autocomplete: "current-password" }), nw: h("input", { type: "password", autocomplete: "new-password" }) };
  const changePw = async () => {
    try { await api("POST", "password", { current: pw.cur.value, new: pw.nw.value }); pw.cur.value = pw.nw.value = ""; toast("Password changed"); }
    catch (e) { toast(e.message); }
  };
  return card("Your password",
    h("div", { class: "row" }, h("label", null, "Current password", pw.cur), h("label", null, "New password (8+ characters)", pw.nw)),
    h("div", { class: "row end" }, h("button", { onclick: changePw }, "Change password")));
}

function renderSettings() {
  if (!isAdmin()) return [h("div", { class: "head" }, h("h1", null, "Your account")),
    h("p", { class: "muted" }, `Logged in as ${me.username} (editor). An admin manages the display settings.`), passwordCard()];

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
    language: h("select", null, [["en", "English"], ["ur", "اردو (Urdu)"], ["both", "English and Urdu headings"]].map(([v, l]) =>
      h("option", { value: v, selected: settings.language === v }, l))),
    motion: h("select", null, [["lively", "Lively"], ["calm", "Calm (slides fade, nothing else moves)"], ["off", "Off (only the ticker moves)"]].map(([v, l]) =>
      h("option", { value: v, selected: (settings.motion || "lively") === v }, l))),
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
  const saveGeneral = () => {
    if (!f.sleepFrom.value !== !f.sleepUntil.value) return toast("Set both sleep times, or clear both");
    saveSettings({ name: f.name.value, subtitle: f.subtitle.value, slide_seconds: f.slide.value, accent: f.accent.value, logo: logo || "",
      sleep_from: f.sleepFrom.value, sleep_until: f.sleepUntil.value, language: f.language.value, motion: f.motion.value });
  };

  // Prayer times
  const p = {
    city: h("select", null, h("option", { value: "" }, "Choose a city to fill in…"), CITIES.map(([n]) => h("option", { value: n }, n))),
    lat: h("input", { type: "text", inputmode: "decimal", value: settings.prayer_lat, placeholder: "e.g. 31.5204" }),
    lon: h("input", { type: "text", inputmode: "decimal", value: settings.prayer_lon, placeholder: "e.g. 74.3587" }),
    asr: h("select", null, h("option", { value: "hanafi", selected: settings.prayer_asr !== "standard" }, "Hanafi (later Asr)"),
      h("option", { value: "standard", selected: settings.prayer_asr === "standard" }, "Standard (Shafi'i, Maliki, Hanbali)")),
  };
  p.city.addEventListener("change", () => {
    const c = CITIES.find(([n]) => n === p.city.value);
    if (c) { p.lat.value = c[1]; p.lon.value = c[2]; }
  });
  const PRAYERS = [["fajr", "Fajr"], ["zuhr", "Zuhr"], ["asr", "Asr"], ["maghrib", "Maghrib"], ["isha", "Isha"]];
  const jam = Object.fromEntries(PRAYERS.map(([k]) => [k, h("input", { type: "time", value: settings["jamaat_" + k] || "" })]));
  const savePrayers = () => saveSettings({ prayer_lat: p.lat.value.trim(), prayer_lon: p.lon.value.trim(), prayer_asr: p.asr.value,
    ...Object.fromEntries(PRAYERS.map(([k]) => ["jamaat_" + k, jam[k].value])) });

  // Screens and approval
  const scr = h("input", { type: "text", value: (settings.screen_names || "").replace(/,/g, ", "), placeholder: "e.g. library, cs-block, admin-block" });
  const approval = h("input", { type: "checkbox", checked: settings.require_approval === "1" });

  const gb = (b) => (b / 1024 ** 3).toFixed(1) + " GB";
  const ago = (s) => (s < 90 ? `${s} s` : s < 5400 ? `${Math.round(s / 60)} min` : `${Math.round(s / 3600)} h`) + " ago";
  const screens = disk.screens || [];
  const restoreProg = h("progress", { hidden: true, max: 1 });
  const restoreInput = h("input", { type: "file", accept: ".zip,application/zip", hidden: true });
  restoreInput.addEventListener("change", async () => {
    const file = restoreInput.files[0];
    restoreInput.value = "";
    if (!file || !confirm("Replace ALL current content with this backup?\n\nUser accounts and passwords also become the ones in the backup, and everyone is logged out.\n\nThis cannot be undone, so download a backup of the current content first if you might need it.")) return;
    restoreProg.hidden = false;
    try {
      await send(file, "/api/restore", (v) => (restoreProg.value = v));
      showAuth(false);
      $("auth-hint").textContent = "Backup restored. Log in with an account from the backup.";
    } catch (e) { toast(e.message); }
    restoreProg.hidden = true;
  });
  // Screens use plain HTTP (a kiosk would stop at a self-signed certificate warning), even if this page is HTTPS.
  const base = `http://${location.hostname}:${disk.http_port || location.port}`;
  return [
    h("div", { class: "head" }, h("h1", null, "Settings")),
    ...(disk.https_error ? [h("div", { class: "banner" }, h("p", null, disk.https_error))] : []),
    h("div", { class: "card" },
      h("h3", null, "Display"),
      h("label", null, "Institution name", f.name),
      h("label", null, "Subtitle ", h("span", { class: "hint" }, "(optional)"), f.subtitle),
      h("div", { class: "upload" }, h("label", null, "Logo ", h("span", { class: "hint" }, "(PNG with transparent background looks best)"), logoInput),
        prog, logoBox, logo ? h("button", { class: "link", onclick: () => { logo = ""; logoBox.replaceChildren(); } }, "Remove logo") : null),
      h("div", { class: "row" },
        h("label", null, "Seconds per slide", f.slide),
        h("label", null, "Accent colour", f.accent),
        h("label", null, "Screen labels", f.language),
        h("label", null, "Animations", f.motion)),
      h("div", { class: "row" },
        h("label", null, "Screen off at ", h("span", { class: "hint" }, "(optional)"), f.sleepFrom),
        h("label", null, "Screen on at", f.sleepUntil)),
      h("p", { class: "muted" }, "Every night between these times the screen turns off. It stays on during an emergency alert. Leave both empty to keep it on."),
      h("div", { class: "row end" }, h("button", { class: "primary", onclick: saveGeneral }, "Save"))),
    card("Prayer times",
      h("p", { class: "muted" }, "Shown in the sidebar when a location is set. Times are calculated on the board (Karachi method), so no internet is needed. A jamaat time, if you set one, is shown instead of the calculated start time."),
      h("div", { class: "row" }, h("label", null, "City", p.city), h("label", null, "Latitude", p.lat), h("label", null, "Longitude", p.lon), h("label", null, "Asr", p.asr)),
      h("div", { class: "row jamaat" }, PRAYERS.map(([k, n]) => h("label", null, n + " jamaat ", h("span", { class: "hint" }, "(optional)"), jam[k]))),
      h("div", { class: "row end" },
        h("button", { onclick: () => { p.lat.value = p.lon.value = ""; savePrayers(); } }, "Hide prayer times"),
        h("button", { class: "primary", onclick: savePrayers }, "Save"))),
    card("Screens",
      h("p", { class: "muted" }, "With more than one screen, name them here. Each item can then be shown on all screens or only some. A screen opens its own address:"),
      h("label", null, "Screen names ", h("span", { class: "hint" }, "(lower-case, separated by commas)"), scr),
      screenNames().length ? h("ul", { class: "urls" }, screenNames().map((n) => h("li", null, h("code", null, `${base}/display?screen=${n}`)))) : null,
      h("p", { class: "muted" }, "A screen without a name (", h("code", null, `${base}/display`), ") shows only items meant for all screens. On a Pi, set the name with setup-pi.sh --screen-name."),
      h("div", { class: "row end" }, h("button", { class: "primary", onclick: () => saveSettings({ screen_names: scr.value }) }, "Save")),
      h("p", { class: "muted" }, screens.length
        ? "Checked in: " + screens.map((s) => `${s.screen || "unnamed screen"} at ${s.ip}, ${ago(s.ago_s)}`).join(" · ") + "."
        : "No screen has checked in since the server started.")),
    card("Approval",
      h("label", { class: "check" }, approval, "Editors' new and changed items wait for an admin's approval before they show"),
      h("p", { class: "muted" }, "Admins approve them under Notices, Events, Calendar or Ticker. While an edited item waits, it is hidden from the screen."),
      h("div", { class: "row end" }, h("button", { class: "primary", onclick: () => saveSettings({ require_approval: approval.checked ? "1" : "0" }) }, "Save"))),
    passwordCard(),
    card("Backup",
      h("p", { class: "muted" }, "The board keeps its own daily copy of the database. To be safe if the SD card fails, also download a full backup (content, files and accounts) after big changes and keep it on another computer."),
      h("p", { class: "muted" }, usbText(disk.usb_backup)),
      h("p", { class: "muted" }, laptopText(disk.laptop_backup)),
      h("div", { class: "row end" }, restoreInput, restoreProg,
        disk.laptop_backup?.on ? h("button", { onclick: laptopOff }, "Turn off laptop backup") : null,
        h("button", { onclick: laptopSetup }, "Set up laptop backup…"),
        h("button", { onclick: () => restoreInput.click() }, "Restore from backup…"),
        h("a", { class: "btn", href: "/api/backup", download: "" }, "Download backup"))),
    h("p", { class: "muted" }, `Storage: ${gb(disk.disk_free)} free of ${gb(disk.disk_total)}.`),
  ];
}

function laptopText(l) {
  if (!l) return "";
  if (!l.on) return "Laptop backup: a staff laptop can download a full copy every day by itself, whenever it is on and on the campus network. Its folder can be inside Google Drive for desktop, so the copies also reach the cloud.";
  return l.last ? `Laptop backup: newest copy taken ${l.last}.` : "Laptop backup: set up, but no laptop has taken a copy yet.";
}

async function laptopSetup() {
  if (!confirm("Download the laptop backup script?\n\nRun it on the laptop that should keep the copies: right-click it, then Run with PowerShell.\n\nThe file holds a key that can download all content and accounts, so keep it on that laptop only. Making a new one stops any laptop set up before.")) return;
  try {
    const { script } = await api("POST", "laptop-backup");
    const a = h("a", { href: URL.createObjectURL(new Blob([script], { type: "text/plain" })), download: "notice-board-laptop-backup.ps1" });
    document.body.append(a);
    a.click();
    a.remove();
    toast("Saved notice-board-laptop-backup.ps1: right-click it, Run with PowerShell");
    render();
  } catch (e) { toast(e.message); }
}

async function laptopOff() {
  if (!confirm("Turn off laptop backup? The laptop's key stops working; copies already on it are kept.")) return;
  try { await api("DELETE", "laptop-backup"); toast("Laptop backup turned off"); render(); } catch (e) { toast(e.message); }
}

function usbText(u) {
  if (!u) return "";
  if (u.error) return "USB backup failed: " + u.error;
  if (!u.folder) return "USB backup: plug in a USB drive with a folder named notice-board-backups at the top, and the board copies a full backup to it every night (it keeps the newest 3).";
  return u.last ? `USB backup: newest copy is ${u.last} on ${u.folder}.` : `USB backup: drive found at ${u.folder}; the first copy is made within the hour.`;
}

// ---------- users & activity (admin) ----------
async function renderUsers() {
  const { users } = await api("GET", "users");
  const nu = { name: h("input", { type: "text", autocomplete: "off", placeholder: "e.g. sara" }), pw: h("input", { type: "password", autocomplete: "new-password" }),
    role: h("select", null, h("option", { value: "editor" }, "Editor"), h("option", { value: "admin" }, "Admin")) };
  const add = async () => {
    try { await api("POST", "users", { username: nu.name.value.trim(), password: nu.pw.value, role: nu.role.value }); toast("User added"); render(); }
    catch (e) { toast(e.message); }
  };
  const change = async (u, body, msg) => {
    try { await api("PUT", "users/" + u.id, body); toast(msg); if (u.id === me.id && body.role === "editor") return start(); render(); }
    catch (e) { toast(e.message); render(); }
  };
  const rows = users.map((u) => h("div", { class: "item" },
    h("div", { class: "info" }, h("div", { class: "t" }, u.username + (u.id === me.id ? " (you)" : "")),
      h("div", { class: "s" }, "since " + fDate.format(utc(u.created_at)))),
    h("div", { class: "actions" },
      h("select", { onchange: (e) => change(u, { role: e.target.value }, "Role changed") },
        ["editor", "admin"].map((r) => h("option", { value: r, selected: u.role === r }, r === "admin" ? "Admin" : "Editor"))),
      h("button", { onclick: () => { const pw = prompt(`New password for ${u.username} (8+ characters):`); if (pw) change(u, { password: pw }, "Password changed"); } }, "Set password"),
      u.id === me.id ? null : h("button", { class: "danger", onclick: async () => {
        if (!confirm(`Remove ${u.username}? They are logged out at once.`)) return;
        try { await api("DELETE", "users/" + u.id); toast("Removed"); render(); } catch (e) { toast(e.message); }
      } }, "Remove"))));
  return [
    h("div", { class: "head" }, h("h1", null, "Users")),
    h("p", { class: "muted" }, "Admins can do everything. Editors add and change notices, events, the calendar and the ticker, but not settings, users, the emergency alert or backups."),
    h("div", { class: "list" }, rows),
    card("Add a user",
      h("div", { class: "row" }, h("label", null, "User name", nu.name), h("label", null, "Password (8+ characters)", nu.pw), h("label", null, "Role", nu.role)),
      h("div", { class: "row end" }, h("button", { class: "primary", onclick: add }, "Add user"))),
  ];
}

async function renderActivity() {
  const { activity } = await api("GET", "activity");
  const fAt = new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
  return [
    h("div", { class: "head" }, h("h1", null, "Activity")),
    h("p", { class: "muted" }, "Who changed what, newest first (the last 2000 actions are kept)."),
    activity.length ? h("table", { class: "log" },
      h("thead", null, h("tr", null, h("th", null, "When"), h("th", null, "Who"), h("th", null, "What"), h("th", null, "Details"))),
      h("tbody", null, activity.map((a) => h("tr", null, h("td", null, fAt.format(utc(a.at))), h("td", null, a.username),
        h("td", null, a.action), h("td", { dir: "auto" }, a.detail)))))
      : h("div", { class: "empty" }, "Nothing yet."),
  ];
}

// ---------- editor ----------
const KIND_TITLE = { notice: "Text notice", media: "Poster / PDF / Video", countdown: "Countdown", event: "Event", calendar: "Calendar entry", ticker: "Ticker message" };
let editing = null; // { kind, item, media, F }

function openEditor(kind, item) {
  const it = item || { kind, title: "", body: "", media: [], priority: "normal", screens: [] };
  editing = { kind, item, media: [...(it.media || [])] };
  $("editor-title").textContent = (item ? "Edit " : "New ") + KIND_TITLE[kind].toLowerCase();
  $("editor-err").textContent = "";
  const F = {};
  const fields = [];
  const text = (name, label, value, extra) => (F[name] = h("input", { type: "text", value: value || "", dir: "auto", ...extra }), h("label", null, label, F[name]));

  if (kind === "notice") {
    fields.push(text("title", "Title", it.title, { maxlength: 200 }));
    F.body = h("textarea", { dir: "auto", maxlength: 3000 }, it.body || "");
    fields.push(h("label", null, "Text ", h("span", { class: "hint" }, "(Urdu and English both work. Put ** before and after words to make them bold, like **Monday**. Start a line with - to make a bullet point.)"), F.body));
    fields.push(uploader("Image (optional)", "image/png,image/jpeg,image/webp,image/gif", true));
  }
  if (kind === "media") {
    fields.push(uploader("File: image, PDF (each page becomes a slide, max 10) or MP4 video (H.264, up to 1080p)",
      "image/png,image/jpeg,image/webp,image/gif,application/pdf,video/mp4,video/webm", false));
    fields.push(text("title", "Caption (optional)", it.title, { maxlength: 200 }));
  }
  if (kind === "notice" || kind === "media") {
    fields.push(text("link", "Link (optional): shown as a QR code students can scan", it.link,
      { maxlength: 100, dir: "ltr", type: "url", placeholder: "https://… (short links scan best, max 100 characters)" }));
  }
  if (kind === "countdown") {
    fields.push(text("title", "Counting down to", it.title, { maxlength: 200, required: true, placeholder: "e.g. Final examinations" }));
    F.date = h("input", { type: "date", value: (it.event_date || "").slice(0, 10), required: true });
    F.time = h("input", { type: "time", value: (it.event_date || "").slice(11, 16) });
    fields.push(h("div", { class: "row" }, h("label", null, "Date", F.date), h("label", null, "Time ", h("span", { class: "hint" }, "(optional: counts hours on the last day)"), F.time)));
    fields.push(h("p", { class: "muted" }, "Shown in the rotation as \"12 days to go\" and removed by itself once the date has passed."));
  }
  if (kind === "notice" || kind === "media" || kind === "countdown") {
    F.urgent = h("input", { type: "checkbox", checked: it.priority === "urgent" });
    F.duration = h("input", { type: "number", min: 3, max: 600, value: it.duration_s || "", placeholder: settings.slide_seconds });
    F.attention = h("input", { type: "checkbox", checked: !!it.attention });
    const flash = h("label", { class: "check" }, F.attention, "Flash to grab attention ", h("span", { class: "hint" }, "(shakes in, red border pulses)"));
    flash.hidden = !F.urgent.checked;
    F.urgent.addEventListener("change", () => (flash.hidden = !F.urgent.checked));
    fields.push(h("div", { class: "row" },
      h("label", null, "Seconds on screen ", h("span", { class: "hint" }, "(videos play to the end)"), F.duration),
      h("div", null, h("label", { class: "check" }, F.urgent, "Urgent (shown first, red)"), flash)));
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

  if (screenNames().length) {
    const chosen = new Set(it.screens || []);
    F.allScreens = h("input", { type: "checkbox", checked: !chosen.size });
    F.screens = screenNames().map((n) => h("input", { type: "checkbox", value: n, checked: chosen.has(n) }));
    const sync = () => F.screens.forEach((c) => (c.disabled = F.allScreens.checked));
    F.allScreens.addEventListener("change", sync);
    sync();
    fields.push(h("fieldset", { class: "screens" }, h("legend", null, "Show on"),
      h("label", { class: "check" }, F.allScreens, "All screens"),
      F.screens.map((c) => h("label", { class: "check" }, c, c.value))));
  }

  F.starts = h("input", { type: "datetime-local", value: dtValue(it.starts_at) });
  F.ends = h("input", { type: "datetime-local", value: dtValue(it.ends_at, true) });
  fields.push(h("details", { open: !!(it.starts_at || it.ends_at) },
    h("summary", null, "Schedule (optional): show only between these times"),
    h("div", { class: "row" }, h("label", null, "Show from", F.starts), h("label", null, "Show until", F.ends))));

  if (!isAdmin() && settings.require_approval === "1") {
    fields.push(h("p", { class: "note" }, item && item.status === "published"
      ? "An admin must approve your changes. Until then this item is hidden from the screen."
      : "An admin must approve this before it shows on the screen."));
  }

  editing.F = F;
  $("editor-fields").replaceChildren(...fields);
  $("editor-fields").oninput = $("editor-fields").onchange = schedulePreview;
  showPreview(false);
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
    if (optional && editing.media.length) previews.append(h("button", { type: "button", class: "link", onclick: () => { editing.media = []; draw(); schedulePreview(); } }, "Remove image"));
  };
  input.addEventListener("change", async (ev) => {
    ev.stopPropagation(); // not a form edit: the preview updates once the upload is done
    const file = input.files[0];
    if (!file) return;
    $("editor-err").textContent = "";
    $("editor-save").disabled = true;
    prog.hidden = false;
    prog.value = 0;
    try {
      const names = await upload(file, (p) => (prog.value = p));
      editing.media = optional ? names.slice(0, 1) : names;
      draw();
      schedulePreview();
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

// The item as the API wants it, from the editor's fields.
function collect() {
  const { kind, F } = editing;
  return {
    kind,
    title: F.title ? F.title.value : "",
    body: F.body ? F.body.value : "",
    location: F.location ? F.location.value : "",
    link: F.link ? F.link.value.trim() : "",
    media: editing.media,
    priority: F.urgent && F.urgent.checked ? "urgent" : "normal",
    attention: !!(F.urgent && F.urgent.checked && F.attention.checked),
    duration_s: F.duration ? F.duration.value || null : null,
    category: F.category ? F.category.value : "",
    event_date: F.date ? F.date.value + (F.time && F.time.value ? "T" + F.time.value : "") : null,
    end_date: F.end ? F.end.value || null : null,
    starts_at: F.starts.value || null,
    ends_at: F.ends.value || null,
    screens: F.screens && !F.allScreens.checked ? F.screens.filter((c) => c.checked).map((c) => c.value) : [],
  };
}

async function saveEditor(ev) {
  ev.preventDefault();
  const { item } = editing;
  $("editor-save").disabled = true;
  try {
    const r = await api(item ? "PUT" : "POST", item ? "items/" + item.id : "items", collect());
    $("editor").close();
    toast(r.status === "pending" ? "Saved. It shows once an admin approves it." : "Saved. The display updates within 30 seconds.");
    await load();
  } catch (e) {
    $("editor-err").textContent = e.message;
  }
  $("editor-save").disabled = false;
}

// ---------- live preview (the real display page in an iframe) ----------
let previewTimer = null;
function showPreview(on) {
  const box = $("editor-preview");
  $("editor").classList.toggle("wide", on);
  box.hidden = !on;
  $("editor-preview-btn").textContent = on ? "Hide preview" : "Preview";
  if (!on) return box.replaceChildren();
  const d = collect();
  const q = new URLSearchParams({ preview: "1" });
  if (d.screens.length) q.set("screen", d.screens[0]);
  const frame = h("iframe", { src: "/display?" + q, title: "Preview of the display" });
  frame.addEventListener("load", () => setTimeout(postPreview, 300));
  box.replaceChildren(frame, h("p", { class: "muted" }, "This is how it will look on the screen. It updates as you type; nothing is saved until you press Save."));
}
function schedulePreview() {
  clearTimeout(previewTimer);
  previewTimer = setTimeout(postPreview, 300);
}
function postPreview() {
  const frame = $("editor-preview").querySelector("iframe");
  if (!frame || !frame.contentWindow || !editing) return;
  const d = collect();
  frame.contentWindow.postMessage({ item: { ...d, id: editing.item ? editing.item.id : null, duration_s: d.duration_s ? +d.duration_s : null } }, location.origin);
}

// ---------- import from Excel / CSV ----------
let importing = null; // { kind, file }
function openImport(kind) {
  importing = { kind, file: null };
  $("import-title").textContent = kind === "calendar" ? "Import the academic calendar" : "Import events";
  $("import-help").textContent = kind === "calendar"
    ? "Upload an Excel (.xlsx) or CSV file. First row: Title, Start date, End date, Type (Exam, Holiday, Registration, Event or Other). Dates like 15/12/2026 (day first) or 2026-12-15."
    : "Upload an Excel (.xlsx) or CSV file. First row: Title, Date, Time, Location. Dates like 15/12/2026 (day first); times like 14:30 or 2:30 PM.";
  $("import-template").href = "/api/import-template?kind=" + kind;
  $("import-file").value = "";
  $("import-result").replaceChildren();
  $("import-err").textContent = "";
  $("import-go").disabled = true;
  $("import-go").textContent = "Import";
  $("importer").showModal();
}

async function checkImport(commit) {
  const q = new URLSearchParams({ kind: importing.kind, name: importing.file.name });
  if (commit) q.set("commit", "1");
  return send(importing.file, "/api/import?" + q, () => {});
}

$("import-file").addEventListener("change", async () => {
  importing.file = $("import-file").files[0];
  $("import-err").textContent = "";
  $("import-result").replaceChildren();
  $("import-go").disabled = true;
  if (!importing.file) return;
  try {
    const r = await checkImport(false);
    const cal = importing.kind === "calendar";
    const rows = r.items.map((i) => h("tr", null, h("td", { dir: "auto" }, i.title), h("td", null, showDate(i.event_date)),
      h("td", null, cal ? (i.end_date ? showDate(i.end_date) : "") : i.location), cal ? h("td", null, i.category) : null));
    $("import-result").replaceChildren(
      r.errors.length ? h("div", { class: "errors" }, h("strong", null, "Fix these rows in the file, then choose it again:"), h("ul", null, r.errors.map((e) => h("li", { dir: "auto" }, e)))) : null,
      r.items.length ? h("div", { class: "table-wrap" }, h("table", { class: "log" },
        h("thead", null, h("tr", null, h("th", null, "Title"), h("th", null, cal ? "Start" : "Date"), h("th", null, cal ? "End" : "Location"), cal ? h("th", null, "Type") : null)),
        h("tbody", null, rows))) : null);
    $("import-go").disabled = !!r.errors.length || !r.items.length;
    $("import-go").textContent = `Import ${r.items.length} ${r.items.length === 1 ? "entry" : "entries"}`;
  } catch (e) {
    $("import-err").textContent = e.message;
  }
});

$("import-form").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  $("import-go").disabled = true;
  try {
    const r = await checkImport(true);
    $("importer").close();
    toast(`Imported ${r.items.length} entries`);
    await load();
  } catch (e) {
    $("import-err").textContent = e.message;
    $("import-go").disabled = false;
  }
});
$("import-cancel").addEventListener("click", () => $("importer").close());

// ---------- auth ----------
let setupMode = false;
function showAuth(needsSetup, needsCode) {
  setupMode = needsSetup;
  me = null;
  $("panel").hidden = true;
  $("auth").hidden = false;
  $("auth-hint").textContent = needsSetup ? "First run: create the admin account." : "Log in to manage the display.";
  $("auth-pw2-row").hidden = !needsSetup;
  $("auth-code-row").hidden = !needsCode;
  if (needsSetup && !$("auth-user").value) $("auth-user").value = "admin";
  $("auth-pw").autocomplete = needsSetup ? "new-password" : "current-password";
  $("auth-btn").textContent = needsSetup ? "Create account" : "Log in";
  ($("auth-user").value ? $("auth-pw") : $("auth-user")).focus();
}

$("auth-form").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  $("auth-err").textContent = "";
  const pw = $("auth-pw").value;
  if (setupMode && pw !== $("auth-pw2").value) return ($("auth-err").textContent = "Passwords do not match");
  $("auth-btn").disabled = true;
  try {
    await api("POST", setupMode ? "setup" : "login", { username: $("auth-user").value.trim(), password: pw, code: $("auth-code").value });
    $("auth-pw").value = $("auth-pw2").value = "";
    await start();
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
$("editor-preview-btn").addEventListener("click", () => showPreview($("editor-preview").hidden));
$("editor").addEventListener("close", () => showPreview(false));
window.addEventListener("hashchange", render);

async function start() {
  try {
    const r = await api("GET", "me");
    if (!r.authed) return showAuth(r.needs_setup, r.needs_code);
    me = r.user;
    $("auth").hidden = true;
    $("panel").hidden = false;
    $("who").textContent = `${me.username} (${me.role})`;
    document.querySelectorAll("[data-admin]").forEach((e) => (e.hidden = !isAdmin()));
    $("nav-settings").textContent = isAdmin() ? "Settings" : "Your account";
    navIcons();
    await load();
  } catch (e) {
    $("view").textContent = "Cannot reach the server: " + e.message;
  }
}
start();
