"use strict";
// Control panel. Plain JS, no build step.

const $ = (id) => document.getElementById(id);
let items = [];
let settings = {};
let disk = {};
let me = null; // { id, username, role }
const isAdmin = () => me && me.role === "admin";

// h() and parseDate() are in upload.js, shared with the visual editor.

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

// ---------- dates & status (status() and parseDate() are in upload.js) ----------
const STATUS_TEXT = { live: "Live", scheduled: "Scheduled", expired: "Expired", pending: "Waiting for approval", paused: "Paused" };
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
  camera: '<path d="M23 19a2 2 0 0 1-2 2H3a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h4l2-3h6l2 3h4a2 2 0 0 1 2 2z"/><circle cx="12" cy="13" r="4"/>',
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
  card: '<rect x="1" y="4" width="22" height="16" rx="2"/><path d="M1 10h22"/>',
  userPlus: '<path d="M16 21v-2a4 4 0 0 0-4-4H5a4 4 0 0 0-4 4v2"/><circle cx="8.5" cy="7" r="4"/><path d="M20 8v6M23 11h-6"/>',
  cog: '<circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06A1.65 1.65 0 0 0 4.68 15a1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06A1.65 1.65 0 0 0 9 4.68a1.65 1.65 0 0 0 1-1.51V3a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06A1.65 1.65 0 0 0 19.4 9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 1 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z"/>',
  link: '<path d="M10 13a5 5 0 0 0 7.54.54l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71"/><path d="M14 11a5 5 0 0 0-7.54-.54l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71"/>',
  hash: '<path d="M4 9h16M4 15h16M10 3 8 21M16 3l-2 18"/>',
  lock: '<rect x="3" y="11" width="18" height="11" rx="2"/><path d="M7 11V7a5 5 0 0 1 10 0v4"/>',
  search: '<circle cx="11" cy="11" r="8"/><path d="m21 21-4.35-4.35"/>',
  pause: '<rect x="6" y="4" width="4" height="16"/><rect x="14" y="4" width="4" height="16"/>',
  play: '<path d="M5 3l14 9-14 9V3z"/>',
  undo: '<path d="M9 14 4 9l5-5"/><path d="M4 9h11a5 5 0 0 1 0 10h-4"/>',
  phone: '<rect x="5" y="2" width="14" height="20" rx="2"/><path d="M12 18h.01"/>',
  power: '<path d="M18.36 6.64a9 9 0 1 1-12.73 0"/><path d="M12 2v10"/>',
  chat: '<path d="M21 11.5a8.38 8.38 0 0 1-.9 3.8 8.5 8.5 0 0 1-7.6 4.7 8.38 8.38 0 0 1-3.8-.9L3 21l1.9-5.7a8.38 8.38 0 0 1-.9-3.8 8.5 8.5 0 0 1 4.7-7.6 8.38 8.38 0 0 1 3.8-.9h.5a8.48 8.48 0 0 1 8 8v.5z"/>',
};
const KIND_ICON = { card: "notice", notice: "notice", media: "image", gallery: "camera", countdown: "clock", event: "star", calendar: "calendar", ticker: "ticker", lostfound: "search", counsel: "chat",
  classchange: "clock", helpline: "users", blood: "alert", achievement: "star" };
const NAV_ICON = { notices: "notice", events: "star", calendar: "calendar", ticker: "ticker", lostfound: "search", counsel: "chat", daily: "book",
  classchange: "clock", helpline: "users", blood: "alert", achievement: "star", datesheets: "calendar", emergency: "alert",
  settings: "settings", users: "users", activity: "activity", board: "power",
  "cards-enrol": "userPlus", "cards-students": "card", "cards-return": "undo", "cards-settings": "cog" };
function icon(name) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("class", "i");
  svg.setAttribute("aria-hidden", "true");
  svg.innerHTML = ICONS[name]; // constant markup above, never user text
  return svg;
}
// Side menu groups stay as each browser left them (open or folded).
function navGroups() {
  let open = {};
  try { open = JSON.parse(localStorage.getItem("navOpen") || "{}"); } catch {}
  document.querySelectorAll("nav details.nav-group").forEach((g) => {
    g.open = !!open[g.dataset.group];
    g.addEventListener("toggle", () => { open[g.dataset.group] = g.open; localStorage.setItem("navOpen", JSON.stringify(open)); });
  });
}
navGroups(); // once: the menu itself never changes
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
    kinds: ["notice", "media", "gallery", "countdown"],
    add: [["card", "Notice card"], ["notice", "Text notice"], ["media", "Poster / PDF / Video"], ["gallery", "Photo gallery"], ["countdown", "Countdown"]],
    sort: (a, b) => a.sort - b.sort || a.id - b.id,
    movable: true,
    empty: "Nothing in the rotation yet. Add a text notice, a countdown, or upload a poster, PDF or video.",
    describe: (i) => {
      const parts = [];
      if (i.kind === "media") parts.push(i.media.length > 1 ? `${i.media.length} pages` : isVideo(i.media[0] || "") ? "Video" : "Image");
      else if (i.kind === "gallery") parts.push(`Gallery, ${i.media.length} photo${i.media.length === 1 ? "" : "s"}`);
      else if (i.kind === "countdown") parts.push("Countdown to " + showDate(i.event_date));
      else parts.push(isCard(i) ? "Notice card: " + CARD_TYPES[i.facts.type || "general"] : "Text notice");
      if ((i.kind === "notice" || i.kind === "media") && i.event_date) parts.push("Last date " + showDate(i.event_date));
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
    empty: "No ticker messages. Short one-line updates show along the bottom of the screen.",
    describe: () => [],
  },
  lostfound: {
    title: "Lost & found",
    kinds: ["lostfound"],
    add: [["lostfound", "Lost or found item"]],
    sort: (a, b) => a.sort - b.sort || a.id - b.id,
    movable: true,
    empty: "Nothing lost or found. Items show in a small box at the bottom right of the screen, one at a time in this order, and go away by themselves after two weeks.",
    describe: (i) => [i.category === "lost" ? "Lost" : "Found", i.location, i.duration_s && i.duration_s + "s"],
  },
  counsel: {
    title: "Counselling hours",
    kinds: ["counsel"],
    add: [["counsel", "Teacher's hours"]],
    importKind: "counsel",
    sort: (a, b) => a.title.localeCompare(b.title),
    empty: "No counselling hours yet. Add each teacher with the days and times students can come to them. Each day a slide in the rotation lists that day's teachers, times and rooms (8 to a slide); a time leaves the slide once it is over. Pause a teacher who is away.",
    describe: (i) => [slotsText(i.slots), i.location],
  },
  classchange: {
    title: "Class changes",
    kinds: ["classchange"],
    add: [["classchange", "Class change"]],
    sort: (a, b) => (a.event_date || "").localeCompare(b.event_date || "") || (a.location || "").localeCompare(b.location || ""),
    empty: "No class changes. Add a cancelled class, a room change, a teacher on leave or an extra class. Today's and tomorrow's show on a slide in the rotation, grouped by department, and each leaves by itself after its day.",
    describe: (i) => [CC_TYPES[i.category], showDate(i.event_date), i.location, i.body],
  },
  helpline: {
    title: "Help & complaints",
    kinds: ["helpline"],
    add: [["helpline", "Contact"]],
    sort: (a, b) => (a.category === b.category ? a.sort - b.sort || a.id - b.id : a.category === "committee" ? -1 : 1),
    movable: true,
    empty: "No contacts yet. The HEC harassment policy asks that the inquiry committee's members are shown on notice boards: add each member, then helplines (e.g. Rescue 1122). They show together on one slide in the rotation.",
    describe: (i) => [i.category === "committee" ? "Harassment inquiry committee" : "Helpline", i.location, i.body],
  },
  blood: {
    title: "Blood donation",
    kinds: ["blood"],
    add: [["blood", "Blood request"]],
    sort: (a, b) => b.id - a.id,
    empty: "No blood requests. A request shows as a red slide in the rotation, before other notices, and leaves by itself after two days.",
    describe: (i) => [i.category, i.location, i.body],
  },
  achievement: {
    title: "Proud of you",
    kinds: ["achievement"],
    add: [["achievement", "Achievement"]],
    importKind: "achievement",
    sort: (a, b) => a.sort - b.sort || a.id - b.id,
    movable: true,
    empty: "No achievements yet. Celebrate a position holder, a prize, a sports win or a scholarship: the student's name, programme and what they achieved, with a photo only if they agree. Each shows for two weeks.",
    describe: (i) => [i.location, i.media[0] ? "With photo" : "No photo"],
  },
};
const CC_TYPES = { cancelled: "Cancelled", room: "Room changed", leave: "Teacher on leave", extra: "Extra class" };
// Counselling hours: d is the weekday as JS getDay() counts it, 0 = Sunday (server.py clean_slots)
const WEEKDAYS = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"];
const slotsText = (slots) => (slots || []).map((s) => `${WEEKDAYS[s.d].slice(0, 3)} ${s.from}–${s.to}`).join(", ");
const ADMIN_VIEWS = ["daily", "emergency", "users", "activity", "board", "cards-enrol", "cards-students", "cards-return", "cards-settings"];

function currentView() {
  const v = location.hash.slice(1);
  if (VIEWS[v] || v === "settings" || v === "datesheets") return v;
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
  document.documentElement.style.setProperty("--accent", settings.accent || "#29166f");
  document.querySelector(".nav-title").textContent = settings.name || "Notice Board"; // the college, not the product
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
  if (!me) return; // logged out: the panel is hidden, and Settings would read me.username
  const view = currentView();
  document.querySelectorAll("nav a[data-view]").forEach((a) => a.classList.toggle("on", a.dataset.view === view));
  document.querySelectorAll("nav details.nav-group").forEach((g) => { if (g.querySelector("a.on")) g.open = true; }); // the open page's group
  const main = $("view");
  main.closest("main").classList.toggle("wide", view === "datesheets" && !!sheetDraft); // the PDF beside the grid needs the room
  if (view === "emergency") return main.replaceChildren(renderEmergency());
  if (view === "settings") return main.replaceChildren(...renderSettings());
  // The user may have moved to another page during a slow await: then that page stays
  const put = (kids) => { if (currentView() === view) main.replaceChildren(...kids); };
  if (view.startsWith("cards-")) return put(await renderCards(view));
  if (view === "users") return put(await renderUsers());
  if (view === "datesheets") return put(await renderDateSheets());
  if (view === "daily") return put(await renderDailyPage());
  if (view === "activity") return put(await renderActivity());
  if (view === "board") return put(await renderBoard());
  const v = VIEWS[view];
  const list = items.filter((i) => v.kinds.includes(i.kind)).sort(v.sort);
  const rows = list.map((i, n) => {
    const st = status(i);
    const where = (i.programmes || []).length ? `only on ${i.programmes.map(progName).join(", ")} students' card taps`
      : i.screens && i.screens.length ? "only " + i.screens.join(", ") : "";
    const canFlag = st !== "pending" && (isAdmin() || settings.require_approval !== "1");
    return h("div", { class: "item" + (st === "pending" ? " is-pending" : st === "paused" ? " is-paused" : "") },
      ["event", "calendar", "ticker", "counsel", "classchange", "helpline", "blood"].includes(i.kind) ? h("div", { class: "kind-ic" }, icon(KIND_ICON[i.kind]))
        : thumb(i.media[0], i.kind === "countdown" ? "Countdown" : i.kind === "lostfound" || i.kind === "achievement" ? "No photo" : "Text", KIND_ICON[i.kind]),
      h("div", { class: "info" },
        h("div", { class: "t", dir: "auto" }, i.title || i.body.slice(0, 80) || "(untitled)"),
        h("div", { class: "s" },
          h("span", { class: "pill " + st }, STATUS_TEXT[st]),
          i.pinned ? h("span", { class: "pill urgent" }, "Emergency: only this shows")
            : i.priority === "urgent" ? h("span", { class: "pill urgent" }, i.attention ? "Urgent, flashing" : "Urgent") : null,
          [...v.describe(i), where, i.starts_at && "from " + showDate(i.starts_at), i.ends_at && "until " + showDate(i.ends_at),
            i.created_by && "by " + i.created_by, i.pushed_at && `sent to ${i.pushed_n} phone${i.pushed_n === 1 ? "" : "s"} ${showDate(i.pushed_at.replace(" ", "T"))}`].filter(Boolean).join(" · "))),
      h("div", { class: "actions" },
        st === "pending" && isAdmin() ? h("button", { class: "primary", onclick: () => approve(i) }, icon("check"), "Approve") : null,
        v.movable ? h("button", { class: "icon", title: "Move up", "aria-label": "Move up", disabled: n === 0, onclick: () => move(i, "up") }, icon("up")) : null,
        v.movable ? h("button", { class: "icon", title: "Move down", "aria-label": "Move down", disabled: n === list.length - 1, onclick: () => move(i, "down") }, icon("down")) : null,
        canFlag && ROTATION_KINDS.includes(i.kind) && st !== "paused" ? h("button", { class: i.pinned ? "danger" : "", onclick: () => toggleEmergency(i) },
          icon("alert"), i.pinned ? "Stop emergency" : "Make emergency") : null,
        canFlag ? h("button", { onclick: () => togglePause(i, st) }, icon(st === "paused" ? "play" : "pause"), st === "paused" ? "Resume" : "Pause") : null,
        i.kind === "lostfound" ? h("button", { onclick: () => markReturned(i) }, icon("check"), i.category === "lost" ? "Found" : "Returned") : null,
        canPush(i, st) ? h("button", { class: "icon", title: "Send to students' phones", "aria-label": "Send to students' phones", onclick: () => sendToPhones(i) }, icon("phone")) : null,
        shareText(i) ? h("button", { class: "icon", title: "Share on WhatsApp", "aria-label": "Share on WhatsApp", onclick: () => shareWhatsApp(i) }, icon("chat")) : null,
        h("button", { onclick: () => openEditor(i.kind, i) }, icon("edit"), "Edit"),
        h("button", { class: "danger", onclick: () => remove(i) }, icon("trash"), "Delete")));
  });
  main.replaceChildren(
    h("div", { class: "head" }, h("h1", null, v.title),
      h("div", { class: "row" },
        view === "ticker" && isAdmin() ? tickerStyle() : null,
        v.importKind ? h("button", { onclick: () => openImport(v.importKind) }, icon("upload"), "Import from Excel / CSV") : null,
        v.add.length > 1 ? newMenu(v.add)
          : v.add.map(([k, label]) => h("button", { class: "primary", onclick: () => openEditor(k) }, icon("plus"), label)))),
    rows.length ? h("div", { class: "list" }, rows) : h("div", { class: "empty" }, v.empty));
}

// How the updates bar shows its messages: one moving line, or one message at a time standing still.
function tickerStyle() {
  const sel = h("select", { "aria-label": "How updates are shown" },
    [["scroll", "Scrolling line"], ["static", "One at a time, standing still"]].map(([v, l]) =>
      h("option", { value: v, selected: (settings.ticker_style || "scroll") === v }, l)));
  sel.onchange = async () => {
    try { await api("PUT", "settings", { ticker_style: sel.value }); settings.ticker_style = sel.value; toast("Saved. The screens change within a few seconds."); }
    catch (e) { toast(e.message); sel.value = settings.ticker_style || "scroll"; }
  };
  return h("label", { class: "inline" }, "Show as", sel);
}

// One "+ New" button that asks what kind of item, instead of a row of buttons.
const NEW_HINT = { card: "A letter or notification as key facts: who, what to do, last date", notice: "Title and text, in English or Urdu", media: "Upload an image, a PDF or a short video",
  gallery: "Many photos of an event, shown one after another",
  countdown: "\"12 days to go\" until a date" };
function newMenu(kinds) {
  const menu = h("details", { class: "new-menu" },
    h("summary", { class: "btn primary" }, icon("plus"), "New"),
    h("div", { class: "menu", role: "menu" }, kinds.map(([k, label]) =>
      h("button", { role: "menuitem", onclick: () => { menu.open = false; openEditor(k); } },
        icon(KIND_ICON[k]), h("span", null, h("strong", null, label), h("small", null, NEW_HINT[k] || ""))))));
  menu.addEventListener("keydown", (e) => { if (e.key === "Escape" && menu.open) { menu.open = false; menu.querySelector("summary").focus(); } });
  return menu;
}
document.addEventListener("click", (e) => document.querySelectorAll("details.new-menu[open]").forEach((m) => { if (!m.contains(e.target)) m.open = false; }));

async function move(i, dir) {
  try { await api("POST", `items/${i.id}/move`, { dir }); await load(); } catch (e) { toast(e.message); }
}

// Phone notifications (push.py): only items showing now, and not by editors while their changes need approval.
const canPush = (i, st) => disk.push && disk.push.on && st === "live" && shareText(i) && !(i.programmes || []).length && (isAdmin() || settings.require_approval !== "1"); // programme notices are only for those students' card taps: the server refuses them
async function sendToPhones(i) {
  const n = disk.push.subscribers;
  if (!n) return toast("No phone has signed up yet. The sign-up address is under Settings, Phone notifications.");
  const again = i.pushed_at ? `\n\nIt was already sent on ${showDate(i.pushed_at.replace(" ", "T"))} to ${i.pushed_n} phones. Send it again?` : "";
  if (!confirm(`Send "${i.title || "this item"}" to ${n} phone${n === 1 ? "" : "s"} now?${again}`)) return;
  try {
    await api("POST", `items/${i.id}/push`);
    toast("Sending to phones. The count shows here in a minute.");
    setTimeout(load, 8000);
  } catch (e) { toast(e.message); }
}

// WhatsApp opens with the text filled in; staff pick the college's channel, community or group and press send.
function shareText(i) {
  if (i.kind === "counsel" || i.kind === "helpline") return ""; // not news: no WhatsApp or phone button
  if (i.kind === "blood") return [`Blood needed: ${i.category}`, i.title, "Hospital: " + i.location, "Contact: " + i.body].filter(Boolean).join("\n"); // as push.py item_text
  if (i.kind === "classchange") return [`${CC_TYPES[i.category]}: ${i.title}`, [showDate(i.event_date), i.location].filter(Boolean).join(", "), i.body].filter(Boolean).join("\n");
  const when = i.kind === "event" || i.kind === "calendar" || i.kind === "countdown" ? showDate(i.event_date) : "";
  const f = i.facts || {}, last = (i.kind === "notice" || i.kind === "media") && i.event_date ? "Last date: " + showDate(i.event_date) : "";
  const facts = [f.who && "For: " + f.who, ...(f.points || []).map((p) => "• " + p), f.action && "What to do: " + f.action, last,
    f.contact && "Contact: " + f.contact].filter(Boolean).join("\n"); // as push.py item_text, for phones
  return [i.title, [when, i.location].filter(Boolean).join(", "), facts, (i.body || "").replace(/\*\*/g, "*"), i.link].filter(Boolean).join("\n\n");
}
function shareWhatsApp(i) {
  window.open("https://wa.me/?text=" + encodeURIComponent(shareText(i)), "_blank", "noopener");
}

async function approve(i) {
  try { await api("POST", `items/${i.id}/approve`); toast("Approved. It shows on the display within a few seconds."); await load(); } catch (e) { toast(e.message); }
}

// Pause: off every screen, kept with its settings, back with Resume.
async function togglePause(i, st) {
  const on = st !== "paused";
  try {
    await api("POST", `items/${i.id}/pause`, { on });
    toast(on ? "Paused. It leaves the screens within a few seconds." : "Resumed. It shows again within a few seconds (if inside its dates).");
    await load();
  } catch (e) { toast(e.message); }
}

// Emergency event: the main area shows only this item, nothing rotates.
const ROTATION_KINDS = ["notice", "media", "gallery", "countdown"];
async function toggleEmergency(i) {
  const on = !i.pinned;
  if (on && !confirm(`Make "${i.title || "this item"}" an emergency event?\n\nIt turns red and the screens show only it, nothing else rotates, ` +
    (i.ends_at ? `until ${showDate(i.ends_at)} or until you press Stop emergency.` : "until the end of today. Then it is removed from the screen.") +
    (items.some((x) => x.pinned && x.id !== i.id && x.status === "published") ? "\n\nAnother emergency event is on: the newest one shows." : ""))) return;
  try {
    await api("POST", `items/${i.id}/emergency`, { on });
    toast(on ? "Emergency event on. The screens change within a few seconds." : "Emergency ended. Normal rotation is back within a few seconds.");
    await load();
  } catch (e) { toast(e.message); }
}

async function remove(i) {
  if (!confirm(`Delete "${i.title || "this item"}"? This cannot be undone.`)) return;
  try { await api("DELETE", "items/" + i.id); toast("Deleted"); await load(); } catch (e) { toast(e.message); }
}

// Lost & found: the owner has it back (or the lost thing turned up), so it leaves the screen and this list.
async function markReturned(i) {
  const q = i.category === "lost" ? `"${i.title}" has been found?` : `"${i.title}" is back with its owner?`;
  if (!confirm(q + "\n\nIt is removed from the screen and from this list.")) return;
  try { await api("DELETE", "items/" + i.id); toast("Removed"); await load(); } catch (e) { toast(e.message); }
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
    accent: h("input", { type: "color", value: settings.accent || "#29166f" }),
    sleepFrom: h("input", { type: "time", value: settings.sleep_from || "" }),
    sleepUntil: h("input", { type: "time", value: settings.sleep_until || "" }),
    holiday: h("input", { type: "checkbox", checked: settings.holiday_off === "1" }),
    language: h("select", null, [["en", "English"], ["ur", "اردو (Urdu)"], ["both", "English and Urdu headings"]].map(([v, l]) =>
      h("option", { value: v, selected: settings.language === v }, l))),
    motion: h("select", null, [["calm", "Calm (slides fade, nothing else moves)"], ["lively", "Lively (more movement, the Pi runs hotter)"], ["off", "Off (only the ticker and the progress dot move)"]].map(([v, l]) =>
      h("option", { value: v, selected: (settings.motion || "calm") === v }, l))),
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
  const offDays = (settings.off_days || "").split(",");
  const days = [["mon", "Mon"], ["tue", "Tue"], ["wed", "Wed"], ["thu", "Thu"], ["fri", "Fri"], ["sat", "Sat"], ["sun", "Sun"]]
    .map(([v, l]) => [v, h("input", { type: "checkbox", checked: offDays.includes(v) }), l]);
  const saveGeneral = () => {
    if (!f.sleepFrom.value !== !f.sleepUntil.value) return toast("Set both sleep times, or clear both");
    saveSettings({ name: f.name.value, subtitle: f.subtitle.value, slide_seconds: f.slide.value, accent: f.accent.value, logo: logo || "",
      sleep_from: f.sleepFrom.value, sleep_until: f.sleepUntil.value, language: f.language.value, motion: f.motion.value,
      off_days: days.filter(([, c]) => c.checked).map(([v]) => v).join(","), holiday_off: f.holiday.checked ? "1" : "0" });
  };

  // Prayer times
  const p = {
    show: h("input", { type: "checkbox", checked: settings.prayers === "1" }),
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
  const savePrayers = () => saveSettings({ prayers: p.show.checked ? "1" : "0", prayer_lat: p.lat.value.trim(), prayer_lon: p.lon.value.trim(), prayer_asr: p.asr.value,
    ...Object.fromEntries(PRAYERS.map(([k]) => ["jamaat_" + k, jam[k].value])) });

  // Islamic date and weather
  const hj = { on: h("input", { type: "checkbox", checked: settings.hijri === "1" }),
    offset: h("select", null, ["-2", "-1", "0", "1", "2"].map((v) => h("option", { value: v, selected: (settings.hijri_offset || "0") === v },
      v === "0" ? "No correction" : (v > 0 ? "+" : "") + v + (Math.abs(v) === 1 ? " day" : " days")))),
    today: h("strong") };
  const showHijri = () => {
    try {
      const d = new Date();
      d.setDate(d.getDate() + parseInt(hj.offset.value, 10));
      const f = new Intl.DateTimeFormat("en-u-ca-islamic-umalqura-nu-latn", { day: "numeric", month: "long", year: "numeric" });
      hj.today.textContent = f.resolvedOptions().calendar === "islamic-umalqura" ? f.format(d) : "(this browser can't show Islamic dates)";
    } catch (e) { hj.today.textContent = "(this browser can't show Islamic dates)"; }
  };
  hj.offset.addEventListener("change", showHijri);
  showHijri();
  const wx = h("input", { type: "checkbox", checked: settings.weather === "1" });
  const wxStatus = disk.weather || {};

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
      h("p", { class: "muted" }, "Every night between these times the screen turns off. Leave both empty to keep it on at night."),
      h("div", { class: "days" }, h("span", { class: "lbl" }, "Screen off all day on"),
        days.map(([, c, l]) => h("label", { class: "check" }, c, l))),
      h("label", { class: "check" }, f.holiday, "Screen off on holidays: Academic calendar entries of type Holiday"),
      h("p", { class: "muted" }, "Add holidays under Academic calendar (one day or a range, like winter vacations). The screen always comes on for an emergency alert."),
      h("div", { class: "row end" }, h("button", { class: "primary", onclick: saveGeneral }, "Save"))),
    card("Prayer times",
      h("label", { class: "check" }, p.show, "Show prayer times on the screens"),
      h("p", { class: "muted" }, "Times are calculated on the board for the location below (Karachi method), so no internet is needed. A jamaat time, if you set one, is shown instead of the calculated start time."),
      h("div", { class: "row" }, h("label", null, "City", p.city), h("label", null, "Latitude", p.lat), h("label", null, "Longitude", p.lon), h("label", null, "Asr", p.asr)),
      h("div", { class: "row jamaat" }, PRAYERS.map(([k, n]) => h("label", null, n + " jamaat ", h("span", { class: "hint" }, "(optional)"), jam[k]))),
      h("div", { class: "row end" }, h("button", { class: "primary", onclick: savePrayers }, "Save"))),
    card("Islamic date and Ramadan",
      h("label", { class: "check" }, hj.on, "Show the Islamic date under the clock, and in Ramadan a sehri and iftar slide"),
      h("div", { class: "row" }, h("label", null, "Correction for Pakistan's moon sighting", hj.offset), h("p", null, "Today shows as: ", hj.today)),
      h("p", { class: "muted" }, "The date is calculated (Umm al-Qura calendar), so it can be a day off from Pakistan's moon sighting. Compare it with a Pakistani calendar, " +
        "and check again when Ruet-e-Hilal announces Ramadan, Eid and Muharram. Sehri ends at the start of Fajr and iftar is at Maghrib, calculated for the prayer times location above " +
        "(never the jamaat times); students should still follow their local mosque's timetable."),
      h("div", { class: "row end" }, h("button", { class: "primary", onclick: () => saveSettings({ hijri: hj.on.checked ? "1" : "0", hijri_offset: hj.offset.value }) }, "Save"))),
    card("Weather and air quality",
      h("label", { class: "check" }, wx, "Show the temperature and air quality in the screens' header"),
      h("p", { class: "muted" }, "Fetched from Open-Meteo every 30 minutes for the prayer times location (needs internet; hidden when the board is offline for 3 hours). " +
        "The air quality is a model estimate, not a measuring station. When it is unhealthy (AQI above 150), or the day reaches 40 °C, a slide with advice joins the rotation."),
      h("p", { class: "muted" }, wxStatus.error ? "Last try failed: " + wxStatus.error : wxStatus.at ? "Last updated " + new Date(wxStatus.at * 1000).toLocaleString() + "." : "Not fetched yet since the server started."),
      h("div", { class: "row end" }, h("button", { class: "primary", onclick: () => saveSettings({ weather: wx.checked ? "1" : "0" }) }, "Save"))),
    pushCard(),
    h("details", { class: "advanced" }, h("summary", null, "Advanced: several screens, approval of editors' changes"),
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
      h("div", { class: "row end" }, h("button", { class: "primary", onclick: () => saveSettings({ require_approval: approval.checked ? "1" : "0" }) }, "Save")))),
    passwordCard(),
    card("Backup",
      h("p", { class: "muted" }, "The board keeps its own daily copy of the database. To be safe if the SD card fails, also download a full backup (content, files and accounts) after big changes and keep it on another computer."),
      h("p", { class: "muted" }, usbText(disk.usb_backup)),
      h("p", { class: "muted" }, laptopText(disk.laptop_backup)),
      h("p", { class: "muted" }, pcText(disk.pc_backup)),
      pcAddress(disk.pc_backup),
      h("p", { class: "muted" }, cloudText(disk.cloud_backup)),
      h("div", { class: "row end" }, restoreInput, restoreProg,
        disk.laptop_backup?.on ? h("button", { onclick: laptopOff }, "Turn off laptop backup") : null,
        disk.pc_backup?.on ? h("button", { onclick: pcOff }, "Turn off office PC backup") : null,
        h("button", { onclick: pcSetup }, "Set up office PC backup…"),
        h("button", { onclick: laptopSetup }, "Set up laptop backup…"),
        h("button", { onclick: () => restoreInput.click() }, "Restore from backup…"),
        h("a", { class: "btn", href: "/api/backup", download: "" }, "Download backup"))),
    h("p", { class: "muted" }, `Storage: ${gb(disk.disk_free)} free of ${gb(disk.disk_total)}.`),
  ];
}

// ---------- Quran and Hadees: the slides of the day (daily.py), admins only like Settings ----------
const DAILY = [["quran", "Quran verse of the day", 20], ["hadith", "Hadees of the day", 20], ["code", "Coding challenge of the day", 12]];
async function renderDailyPage() {
  const d = await api("GET", "daily");
  const skip = new Set(d.skip), today = d.today || {};
  const saveSkip = (refs, msg) => saveSettings({ daily_skip: [...refs].join("\n") }, msg);
  const slides = DAILY.map(([k, title, def]) => {
    const on = settings["daily_" + k] === "1", t = today[k] && !skip.has(today[k].ref) ? today[k] : null;
    const secs = h("input", { type: "number", min: 5, max: 120, value: settings["daily_" + k + "_s"] || "", placeholder: def, "aria-label": "Seconds on screen" });
    const text = h("div", { class: "daily-text" });
    if (!t) text.append(h("p", { class: "muted" }, k === "code" ? "Not fetched yet: it needs internet, and the board tries every 10 minutes." : "Nothing picked for today yet."));
    else if (k === "code") text.append(h("p", null, h("b", null, t.title), ` · ${t.difficulty} · `, h("a", { href: t.link, target: "_blank", rel: "noopener" }, "Open on LeetCode")));
    else {
      if (t.ar) text.append(h("p", { class: "ar", dir: "rtl", lang: "ar" }, t.ar));
      text.append(h("p", { class: "ur", dir: "rtl", lang: "ur" }, t.ur || t.en), h("p", { class: "muted" }, t.ref));
    }
    return h("div", { class: "card", style: "margin-top:16px" },
      h("h3", null, h("span", { class: "pill " + (on ? "live" : "paused") }, on ? "On screen" : "Paused"), title),
      text,
      h("div", { class: "row daily-actions" },
        h("button", { onclick: () => saveSettings({ ["daily_" + k]: on ? "0" : "1" }, on ? "Paused: it leaves the screens now" : "Resumed: it is back in the rotation") },
          icon(on ? "pause" : "play"), on ? "Pause" : "Resume"),
        k !== "code" && t ? h("button", { onclick: async () => {
          try { const r = await api("POST", "daily/next", { kind: k }); toast("Today it shows " + r.ref + " instead"); await load(); } catch (e) { toast(e.message); }
        } }, icon("undo"), "Show a different one today") : null,
        k !== "code" && t ? h("button", { class: "danger", onclick: () => saveSkip([...skip, t.ref], t.ref + " is left out from now on") }, icon("trash"), "Never show this one") : null,
        h("span", { class: "spacer" }),
        h("label", { class: "inline" }, "Seconds on screen", secs),
        h("button", { onclick: () => saveSettings({ ["daily_" + k + "_s"]: secs.value }, "Saved") }, "Save")));
  });
  // Every verse and hadees with a tick box: untick to leave it out
  const lists = [["quran", "All Quran verses"], ["hadith", "All hadees"]].map(([k, title]) => {
    const rows = d.texts[k].map((t) => ({ t, c: h("input", { type: "checkbox", checked: !skip.has(t.ref) }) }));
    const shown = rows.filter((r) => r.c.checked).length;
    return h("details", { class: "card daily-list", style: "margin-top:16px" },
      h("summary", null, h("b", null, title), ` (${rows.length}, ${shown} shown)`),
      h("p", { class: "muted" }, "One a day, in a fixed order, all of them before any repeats. Untick one to leave it out, then press Save."),
      rows.map(({ t, c }) => h("label", { class: "check" }, c, h("span", null, h("b", null, t.ref), " ", h("span", { class: "muted" }, (t.en || "").slice(0, 160) + ((t.en || "").length > 160 ? "…" : ""))))),
      h("div", { class: "row end" }, h("button", { class: "primary", onclick: () =>
        saveSkip([...[...skip].filter((r) => !d.texts[k].some((x) => x.ref === r)), ...rows.filter((r) => !r.c.checked).map((r) => r.t.ref)], "Saved") }, "Save")));
  });
  return [
    h("div", { class: "head" }, h("h1", null, "Quran and Hadees")),
    h("p", { class: "muted" }, "Slides shown after the notices in the rotation, a new one each day. The verses and hadees (Sahih al-Bukhari and Sahih Muslim) come from a hand-picked list kept on the board (daily-texts.json), so they need no internet; the coding challenge does."
      + (d.status.error ? " Last problem (it retries every 10 minutes): " + d.status.error : "")),
    ...slides, ...lists,
  ];
}

function pushCard() {
  const p = disk.push || {};
  if (!p.on) return card("Phone notifications",
    h("p", { class: "muted" }, "Not set up. Students can get urgent notices on their phones for free, with no app. It needs a public web address for the sign-up page: see \"Phone notifications\" in docs/control-panel.md."));
  return card("Phone notifications",
    h("p", { class: "muted" }, `${p.subscribers} phone${p.subscribers === 1 ? "" : "s"} signed up. Students open this address, or scan the code, and tap "Turn on notifications":`),
    h("p", null, h("a", { href: p.url, target: "_blank", rel: "noopener" }, p.url)),
    h("img", { class: "qr", src: "/api/qr?text=" + encodeURIComponent(p.url), alt: "QR code of the sign-up address", width: 160, height: 160 }),
    h("p", { class: "muted" }, "To put the code on the screens, add a notice and paste this address in its link field. To send a notice, use the phone button next to it under Notices, Events or Calendar."),
    p.status && p.status.at ? h("p", { class: "muted" }, `Last send (${p.status.at}): ${p.status.running ? "still sending, " : ""}${p.status.sent} sent, ${p.status.failed} failed, ${p.status.gone} had unsubscribed.`) : null);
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
    setTimeout(() => URL.revokeObjectURL(a.href), 1000); // the script holds a key: release it once the download has started
    toast("Saved notice-board-laptop-backup.ps1: right-click it, Run with PowerShell");
    await load();
  } catch (e) { toast(e.message); }
}

async function laptopOff() {
  if (!confirm("Turn off laptop backup? The laptop's key stops working; copies already on it are kept.")) return;
  try { await api("DELETE", "laptop-backup"); toast("Laptop backup turned off"); await load(); } catch (e) { toast(e.message); }
}

function pcText(l) {
  if (!l) return "";
  if (!l.on) return "Office PC backup: an Ubuntu PC (the office NUC) can keep a full copy every day, keys included, encrypted with a password. recover.sh rebuilds the whole board from one copy and the password.";
  const where = l.allow ? ` Its key works only from ${l.allow}.` : "";
  return (l.last ? `Office PC backup: newest copy taken ${l.last}.` : "Office PC backup: set up, but the PC has not taken a copy yet.") + where;
}

// Optional: the office PC's address. The PC finds the board by itself; this only stops its key working elsewhere.
function pcAddress(l) {
  if (!l || !l.on) return null;
  const ip = h("input", { value: l.allow || "", placeholder: "any address", style: "max-width:12em" });
  const save = async () => {
    try { await api("PUT", "pc-backup", { allow: ip.value.trim() }); toast(ip.value.trim() ? "Saved: the key works only from that address" : "Saved: the key works from any address"); await load(); }
    catch (e) { toast(e.message); }
  };
  return h("div", { class: "row" },
    h("label", null, "Office PC address ", h("span", { class: "hint" }, "(optional; the newest copy shows the address it came from)"), ip),
    h("button", { onclick: save }, "Save address"));
}

async function pcSetup() {
  if (!confirm("Download the office PC setup script?\n\nCopy it to the Ubuntu PC that should keep the copies, open a terminal there and run:\n  bash notice-board-pc-setup.sh\n\nThe file holds a key that downloads the encrypted copies, so keep it on that PC only. Making a new one stops any PC set up before.")) return;
  try {
    const { script, password } = await api("POST", "pc-backup");
    const a = h("a", { href: URL.createObjectURL(new Blob([script], { type: "text/plain" })), download: "notice-board-pc-setup.sh" });
    document.body.append(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000); // the script holds a key: release it once the download has started
    if (password) {
      prompt("The office PC copies are encrypted with this password. Write it down now and keep it off the board, for example in the college safe. It is shown again only until the PC has taken its first copy. To rebuild the board, recover.sh asks for it.", password);
    }
    toast(password ? "Saved notice-board-pc-setup.sh" : "Saved notice-board-pc-setup.sh. The password is the one shown at the first setup.");
    await load();
  } catch (e) { toast(e.message); }
}

async function pcOff() {
  if (!confirm("Turn off office PC backup? The PC's key stops working; copies already on it are kept, and the password stays the same.")) return;
  try { await api("DELETE", "pc-backup"); toast("Office PC backup turned off"); await load(); } catch (e) { toast(e.message); }
}

function usbText(u) {
  if (!u) return "";
  if (u.error) return "USB backup failed: " + u.error;
  if (!u.folder) return "USB backup: plug in a USB drive with a folder named notice-board-backups at the top, and the board copies a full backup to it every night (it keeps the newest 3).";
  return u.last ? `USB backup: newest copy is ${u.last} on ${u.folder}.` : `USB backup: drive found at ${u.folder}; the first copy is made within the hour.`;
}

function cloudText(c) {
  if (!c) return "";
  if (!c.on) return "Google Drive backup: off. Set it up on the Pi with deploy/setup-cloud-backup.sh (docs/backups.md, \"Google Drive backup\").";
  if (c.error) return "Google Drive backup failed: " + c.error;
  const [day, file, fault] = (c.check || "").split("|");
  const check = !day ? "" : fault ? ` The copy ${file.slice(20, 30)} failed the restore check on ${day}: ${fault}` : ` On ${day} the board downloaded the copy ${file.slice(20, 30)} and checked it: it can be restored.`;
  return (c.last ? `Google Drive backup: newest copy is ${c.last} (encrypted, the newest 7 are kept).` : "Google Drive backup: on; the first copy is made within the hour.") + check;
}

// ---------- student cards (admin): three pages under "Student cards" in the side menu ----------
const CARD_STATUS = { ok: "Active", "wrong-password": "CMS password changed: enrol again", "re-enrol": "Enrol again" };
const CARD_PAGES = { "cards-enrol": "Enrol a student", "cards-students": "Students", "cards-return": "Card handed back", "cards-settings": "Card settings" };
function iconCard(ic, title, ...kids) {
  return h("div", { class: "card", style: "margin-top:16px" }, h("h3", { class: "with-ic" }, h("span", { class: "kind-ic" }, icon(ic)), title), ...kids);
}
const goCards = (page) => h("button", { onclick: () => (location.hash = page) }, icon(NAV_ICON[page]), CARD_PAGES[page]);
// While the only reader is plugged into the board: the next card tapped there within a minute fills `input`
// (then `then` runs). A reader plugged into this computer types into the field by itself and needs no button.
function boardReaderButton(input, then) {
  const LABEL = "Use the board's reader", text = h("span", null, LABEL);
  const btn = h("button", { type: "button", style: "flex:none", title: "For a reader plugged into the board: tap the card there within a minute." }, icon("card"), text);
  btn.addEventListener("click", async () => {
    btn.disabled = true;
    text.textContent = "Tap the card at the board…";
    try {
      const { id } = await api("POST", "cms/capture", {});
      for (const end = Date.now() + 60000; Date.now() < end && btn.isConnected;) {
        await new Promise((r) => setTimeout(r, 1000));
        const { code } = await api("GET", "cms/capture/" + id);
        if (code === null) break; // the minute ran out, or another computer is now waiting for a card
        if (code) { input.value = code; toast("Card read on the board's reader"); if (then) then(); return; }
      }
      if (btn.isConnected) toast("No card was tapped on the board's reader. Press the button and try again.");
    } catch (err) { toast(err.message); }
    finally { btn.disabled = false; text.textContent = LABEL; }
  });
  return btn;
}

async function renderCards(view) {
  const res = await api("GET", "cms/students"), { available, students } = res;
  const notes = [];
  if (!available) notes.push(h("div", { class: "banner" }, h("p", null, "Student cards need python3-cryptography on the board: sudo apt-get install python3-cryptography, then restart the board.")));
  if (settings.cms_enabled !== "1") notes.push(h("div", { class: "banner" }, h("p", null, "Taps are switched off: the board ignores cards and roll numbers for now. Use the board's reader still works for enrolling."),
    view === "cards-settings" ? null : goCards("cards-settings")));
  const body = view === "cards-enrol" ? cardsEnrol() : view === "cards-students" ? cardsStudents(students, res)
    : view === "cards-return" ? cardsReturn() : cardsSettings();
  return [h("div", { class: "head" }, h("h1", { class: "with-ic" }, h("span", { class: "kind-ic" }, icon(NAV_ICON[view])), CARD_PAGES[view])), ...notes, ...body];
}

function cardsEnrol() {
  const e = {
    reg: h("input", { type: "text", autocomplete: "off", placeholder: "e.g. BSSE-210123" }),
    // Masked text, not type=password: Chrome offers to save a password field, and the student's must not stay
    // in the staff browser.
    pw: h("input", { type: "text", class: "masked", autocomplete: "off", autocapitalize: "off", spellcheck: "false" }),
    card: h("input", { type: "text", autocomplete: "off", placeholder: "tap it on the reader, or type the number on it" }),
    grades: h("input", { type: "checkbox", checked: true }),
    consent: h("input", { type: "checkbox" }),
  };
  const enrol = async (ev) => {
    const btn = ev.currentTarget;
    btn.disabled = true;
    try {
      await api("POST", "cms/students", { reg_no: e.reg.value.trim(), password: e.pw.value, card: e.card.value.trim(), show_grades: e.grades.checked, consent: e.consent.checked });
      toast("Enrolled " + e.reg.value.trim() + ". Ready for the next student.");
      render(); // empty form for the next student
    } catch (err) { toast(err.message); btn.disabled = false; }
    e.pw.value = ""; // never left in the page
  };
  return [
    h("p", { class: "muted" }, "Hand the keyboard to the student. Steps 1 and 3 are theirs to fill in; staff never see the password."),
    iconCard("lock", "1. Student signs in with their CMS account",
      h("div", { class: "row" }, h("label", null, "Roll number", e.reg), h("label", null, "CMS password", e.pw)),
      h("p", { class: "muted" }, "The board checks these with the CMS and keeps the password encrypted; nobody can see it again. If the student changes their CMS password later, they enrol again here.")),
    iconCard("card", "2. Their card (optional)",
      h("div", { class: "row" }, h("label", null, "Card number", e.card), boardReaderButton(e.card)),
      h("p", { class: "muted" }, "Tap the card on a USB reader at this computer, or press Use the board's reader and tap it at the board, or type the number printed on it. No card yet? Leave it empty: their roll number works at the board until you link a card under Students.")),
    iconCard("check", "3. Student agrees",
      h("label", { class: "check" }, e.grades, "Show my CGPA, SGPA and courses to repeat on the screen"),
      h("label", { class: "check" }, e.consent, "I agree that the board stores my CMS password (encrypted) and shows my summary on the screen when I tap my card. I can ask the office to remove it at any time."),
      h("div", { class: "row end" }, h("button", { class: "primary", onclick: enrol }, icon("userPlus"), "Enrol"))),
  ];
}

// Taps of the last 30 days, without names: how often the summary showed, and why it didn't.
function cardsUsage(usage) {
  const day = (n) => { const d = new Date(Date.now() - n * 86400000); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`; };
  const sum = (since, ok) => usage.filter((u) => u.day >= day(since) && (u.outcome === "ok") === ok).reduce((a, u) => a + u.n, 0);
  const why = {};
  for (const u of usage) if (u.outcome !== "ok") why[u.outcome] = (why[u.outcome] || 0) + u.n;
  const WHY = { "CMS down": "CMS not answering", "not enrolled": "card or roll number not enrolled", "enrol again": "must enrol again",
    "lost card": "lost card tapped", typed: "card number typed instead of tapped", busy: "board busy", limit: "student over the tap limit", removed: "removed at the board (no longer possible)" };
  const tile = (count, label, cls) => h("div", { class: "tile " + (cls || "") }, h("b", null, count), h("span", null, label));
  return iconCard("activity", "Taps",
    h("div", { class: "tiles" }, tile(sum(0, true), "summaries today"), tile(sum(6, true), "last 7 days"), tile(sum(29, true), "last 30 days"),
      tile(sum(29, false), "didn't work (30 days)", why["CMS down"] ? "warn" : "")),
    h("p", { class: "muted" }, Object.keys(why).length
      ? "Not shown, last 30 days: " + Object.entries(why).map(([k, n]) => `${n} ${WHY[k] || k}`).join(" · ") + "."
      : "No failed taps in the last 30 days."));
}

// Show board taps here: the board's own page in a frame, which shows each card tapped at the board as the board does.
// The board only passes taps on while this frame asks (every second), so closing the page stops it too.
let watchingTaps = false;
function cardsWatch() {
  const box = h("div"), btn = h("button", { type: "button" });
  const draw = () => {
    btn.className = watchingTaps ? "" : "primary";
    btn.replaceChildren(icon("monitor"), watchingTaps ? "Stop showing board taps" : "Show board taps here");
    box.replaceChildren(...(watchingTaps ? [h("iframe", { class: "watch-frame", src: "/display?preview=1&watch=1", title: "The board, with the cards tapped on it" })] : []));
  };
  btn.addEventListener("click", async () => {
    btn.disabled = true;
    try { await api(watchingTaps ? "DELETE" : "POST", "cms/watch"); watchingTaps = !watchingTaps; draw(); } catch (err) { toast(err.message); }
    btn.disabled = false;
  });
  draw();
  return iconCard("monitor", "Board taps on this computer",
    h("p", { class: "muted" }, "For testing: while this is on, each card tapped at the board also shows here, and the board tells the student that staff can see it. Each one is in the activity log."),
    h("div", { class: "row" }, btn), box);
}

// The college's programmes: the roll number letters each starts with, and its name. Same list as cms.PROGRAMMES
// (test 33 checks); the server decides each student's programme (MS-CS-... and MSCS-... are both MSCS).
const PROGRAMMES = [["BSCS", "BSCS"], ["BSSE", "BSSE"], ["BSAI", "BSAI"], ["MSCS", "MS CS"], ["PHD", "PhD"]];
const progName = (key) => (PROGRAMMES.find(([k]) => k === key) || [key, key])[1];

// A graduating batch leaves: remove every student of one programme who joined in the same year.
function cardsBatch() {
  const prog = h("select", null, PROGRAMMES.map(([k, name]) => h("option", { value: k }, name)), h("option", { value: "" }, "Other: type the start of the roll numbers"));
  const year = h("input", { type: "text", inputmode: "numeric", maxlength: 2, autocomplete: "off", placeholder: "e.g. 21" });
  const prefix = h("input", { type: "text", autocomplete: "off", placeholder: "e.g. MPHIL-21" });
  const yearBox = h("label", null, "Joined in (2 digits of the year)", year), prefixBox = h("label", { hidden: true }, "Roll numbers starting with", prefix);
  prog.addEventListener("change", () => { yearBox.hidden = !prog.value; prefixBox.hidden = !!prog.value; out.replaceChildren(); });
  const which = () => (prog.value ? { programme: prog.value, batch: year.value.trim() } : { prefix: prefix.value.trim() });
  const out = h("div");
  const find = async () => {
    try {
      const { reg_nos } = await api("POST", "cms/remove-batch", which());
      if (!reg_nos.length) return out.replaceChildren(h("p", { class: "muted" }, "No enrolled student matches."));
      const go = async (ev) => {
        const btn = ev.currentTarget;
        if (!confirm(`Remove all ${reg_nos.length} students? Their stored CMS passwords are deleted and their cards stop working. Collect the cards so they can go to new students.`)) return;
        btn.disabled = true;
        try {
          const r = await api("POST", "cms/remove-batch", { ...which(), count: reg_nos.length });
          toast(`Removed ${r.removed} students`);
          render();
        } catch (err) { toast(err.message); btn.disabled = false; }
      };
      out.replaceChildren(h("p", null, `${reg_nos.length} student${reg_nos.length === 1 ? "" : "s"}: ` + reg_nos.slice(0, 30).join(", ") + (reg_nos.length > 30 ? ", …" : "")),
        h("div", { class: "row end" }, h("button", { class: "danger solid", onclick: go }, icon("trash"), `Remove ${reg_nos.length}`)));
    } catch (err) { toast(err.message); }
  };
  for (const i of [year, prefix]) i.addEventListener("keydown", (ev) => { if (ev.key === "Enter") find(); });
  return iconCard("users", "A batch graduates",
    h("div", { class: "row" }, h("label", null, "Programme", prog), yearBox, prefixBox, h("button", { style: "flex:none", onclick: find }, icon("search"), "Find")),
    h("p", { class: "muted" }, "You see the list before anything is removed. Without this, they are removed anyway once their cards are unused for the days set in Card settings."),
    out);
}

function cardsStudents(students, res) {
  let linkForm = null;
  const linkCard = (s, row) => {
    if (linkForm) linkForm.remove();
    const code = h("input", { type: "text", autocomplete: "off", placeholder: "tap it on the reader, or type the number on it" });
    const save = async () => {
      if (!code.value.trim()) return code.focus();
      try { await api("PUT", "cms/students/" + encodeURIComponent(s.reg_no), { card: code.value.trim() }); toast("Card linked to " + s.reg_no); render(); } catch (err) { toast(err.message); }
    };
    code.addEventListener("keydown", (ev) => { if (ev.key === "Enter") save(); }); // a desk reader ends with Enter
    linkForm = iconCard("link", "Card for " + s.reg_no,
      h("div", { class: "row" }, h("label", null, "Card number", code), boardReaderButton(code, save)),
      h("p", { class: "muted" }, "Tap it on a USB reader at this computer, or press Use the board's reader and tap it at the board, or type the number printed on it. From then on only the card works, not the roll number."),
      h("div", { class: "row end" }, h("button", { onclick: () => { linkForm.remove(); linkForm = null; } }, "Cancel"),
        h("button", { class: "primary", onclick: save }, icon("link"), "Link card")));
    row.after(linkForm);
    code.focus();
  };
  const remove = async (s) => {
    if (!confirm(`Remove ${s.reg_no}? Their stored CMS password is deleted, and their card stops working.`)) return;
    try { await api("DELETE", "cms/students/" + encodeURIComponent(s.reg_no)); toast("Removed " + s.reg_no); render(); } catch (err) { toast(err.message); }
  };
  if (!students.length) return [h("div", { class: "empty" }, h("p", null, "Nobody enrolled yet."), goCards("cards-enrol")), cardsWatch(), cardsUsage(res.usage)];
  const n = (f) => students.filter(f).length;
  const tile = (ic, count, label, cls) => h("div", { class: "tile " + (cls || "") }, h("span", { class: "kind-ic" }, icon(ic)), h("b", null, count), h("span", null, label));
  const lost = async (s) => {
    if (!confirm(`Block ${s.reg_no}'s card as lost or stolen?

It stops working at once, and the Activity log records every tap with it. ${s.reg_no} stays enrolled: link a new card when they get one.`)) return;
    try { await api("POST", "cms/students/" + encodeURIComponent(s.reg_no) + "/lost", {}); toast("Card blocked"); render(); } catch (err) { toast(err.message); }
  };
  const noCard = n((s) => !s.card);
  // Free cards: bought minus linked minus lost. A student removed without handing their card back may still hold one.
  const bought = Number(settings.cms_cards_bought) || 0, free = bought - n((s) => s.card === 1) - res.lost_cards;
  const lostCount = n((s) => s.card === 2);
  // card: 0 roll number, 1 card linked, 2 card reported lost
  const CARD_IC = ["hash", "card", "lock"];
  const cardText = (s) => [`roll number (no card yet)`, s.card_no ? "card " + s.card_no : "card linked (number shown after its next tap)", `card reported lost ${s.lost_at ? fDate.format(utc(s.lost_at)) : ""}: link a new card`][s.card];
  const known = new Set(PROGRAMMES.map(([k]) => k));
  const rows = students.map((s) => h("div", { class: "item", "data-reg": (s.reg_no + " " + (s.card_no || "")).toLowerCase(), "data-prog": s.programme },
    h("div", { class: "kind-ic", title: cardText(s) }, icon(CARD_IC[s.card] || "hash")),
    h("div", { class: "info" }, h("div", { class: "t" }, s.reg_no),
      h("div", { class: "s" }, h("span", { class: "pill " + (s.status === "ok" ? "live" : "urgent") }, CARD_STATUS[s.status] || s.status),
        s.card === 2 ? h("span", { class: "pill urgent" }, "Card lost") : null,
        [known.has(s.programme) ? progName(s.programme) : "no programme", cardText(s), "enrolled " + fDate.format(utc(s.enrolled_at)),
          s.last_ok_at ? "last used " + fDate.format(utc(s.last_ok_at)) : "not used yet",
          s.show_grades ? "grades shown" : "grades hidden"].join(" · "))),
    h("div", { class: "actions" },
      h("button", { class: s.card === 1 ? "" : "primary", onclick: (ev) => linkCard(s, ev.currentTarget.closest(".item")) }, icon("link"), ["Link card", "New card", "Link new card"][s.card]),
      s.card === 1 ? h("button", { onclick: () => lost(s) }, icon("lock"), "Lost / stolen") : null,
      h("button", { class: "danger", onclick: () => remove(s) }, icon("trash"), "Remove"))));
  const list = h("div", { class: "list" }, rows);
  const search = h("input", { type: "search", placeholder: "Find a roll number or card number", autocomplete: "off" });
  const unknown = students.filter((s) => !known.has(s.programme));
  const progFilter = h("select", { "aria-label": "Programme" }, h("option", { value: "" }, `All programmes (${students.length})`),
    PROGRAMMES.map(([k, name]) => h("option", { value: k }, `${name} (${n((s) => s.programme === k)})`)),
    unknown.length ? h("option", { value: "?" }, `No programme (${unknown.length})`) : null);
  const filter = () => {
    const q = search.value.trim().toLowerCase(), p = progFilter.value;
    for (const r of rows) r.hidden = !r.dataset.reg.includes(q) || (p === "?" ? known.has(r.dataset.prog) : p && r.dataset.prog !== p);
  };
  search.addEventListener("input", filter);
  progFilter.addEventListener("change", filter);
  return [
    h("div", { class: "tiles" },
      tile("users", students.length, "enrolled"),
      tile("card", n((s) => s.card === 1), "with a card"),
      tile("hash", noCard, "roll number only", noCard ? "warn" : ""),
      lostCount ? tile("lock", lostCount, "card lost", "warn") : null,
      tile("alert", n((s) => s.status !== "ok"), "must enrol again", n((s) => s.status !== "ok") ? "warn" : ""),
      bought ? h("div", { title: "Bought, minus linked and lost cards. A student removed without handing their card back may still hold one." },
        tile("card", Math.max(0, free), `free of ${bought} cards`, free < 5 ? "warn" : "")) : null),
    ...(noCard ? [h("p", { class: "muted" }, "Anyone who knows a roll number can type it at the board and see that student's summary, so link a card to each student as soon as cards arrive.")] : []),
    ...(unknown.length ? [h("p", { class: "note" }, `${unknown.length} student${unknown.length === 1 ? "'s roll number matches" : "s' roll numbers match"} no programme (${unknown.slice(0, 5).map((s) => s.reg_no).join(", ")}${unknown.length > 5 ? ", …" : ""}). They see no credit hours and no notices meant for a programme. Tell the developer how these roll numbers are written.`)] : []),
    cardsWatch(),
    h("div", { class: "row" }, h("label", { class: "search" }, icon("search"), search), h("label", { style: "flex:none" }, progFilter),
      h("a", { class: "btn", style: "flex:none", href: "/api/cms/students.csv", download: "", title: "Who enrolled and agreed when, for the college's records. No passwords or card numbers." },
        icon("book"), "Download list (CSV)")),
    list,
    cardsUsage(res.usage),
    cardsBatch(),
    cardsRemoveList(),
  ];
}

// Students named in a list leave (struck off, transferred): an Excel or CSV file, or roll numbers pasted from one.
function cardsRemoveList() {
  const file = h("input", { type: "file", accept: ".xlsx,.csv,text/csv,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" });
  const paste = h("textarea", { rows: 3, dir: "ltr", placeholder: "or paste roll numbers, e.g. a column copied from Excel" });
  const out = h("div");
  // A paste goes to the server as a one-column CSV, so both take the same path.
  const body = () => (file.files[0] ? file.files[0] : paste.value.trim() ? new File([paste.value.trim().split(/[\r\n\t,;]+/).join("\n")], "pasted-list.csv", { type: "text/csv" }) : null);
  const ask = (f, count) => send(f, "/api/cms/remove-list?" + new URLSearchParams({ name: f.name, ...(count === undefined ? {} : { count }) }), () => {});
  const find = async () => {
    const f = body();
    if (!f) return toast("Choose a file or paste roll numbers first");
    try {
      const { reg_nos, not_enrolled } = await ask(f);
      const none = not_enrolled.length ? h("p", { class: "muted" }, `Not enrolled (nothing to do): ${not_enrolled.slice(0, 30).join(", ")}${not_enrolled.length > 30 ? ", …" : ""}`) : null;
      if (!reg_nos.length) return out.replaceChildren(h("p", { class: "muted" }, "No enrolled student is in this list."), none);
      const go = async (ev) => {
        const btn = ev.currentTarget;
        if (!confirm(`Remove all ${reg_nos.length} students? Their stored CMS passwords are deleted and their cards stop working. Collect the cards so they can go to new students.`)) return;
        btn.disabled = true;
        try {
          const r = await ask(f, reg_nos.length);
          toast(`Removed ${r.removed} students`);
          render();
        } catch (err) { toast(err.message); btn.disabled = false; }
      };
      out.replaceChildren(h("p", null, `${reg_nos.length} enrolled student${reg_nos.length === 1 ? "" : "s"}: ` + reg_nos.slice(0, 30).join(", ") + (reg_nos.length > 30 ? ", …" : "")), none,
        h("div", { class: "row end" }, h("button", { class: "danger solid", onclick: go }, icon("trash"), `Remove ${reg_nos.length}`)));
    } catch (err) { toast(err.message); }
  };
  for (const i of [file, paste]) i.addEventListener("input", () => out.replaceChildren());
  return iconCard("users", "Remove students from a list",
    h("p", { class: "muted" }, "For students who were struck off or transferred. Choose an Excel (.xlsx) or CSV file with their roll numbers in any column, or paste them, one per line. Up to 500 rows."),
    h("label", null, "File", file), paste,
    h("div", { class: "row end" }, h("button", { style: "flex:none", onclick: find }, icon("search"), "Find")),
    h("p", { class: "muted" }, "You see the list before anything is removed."),
    out);
}

// A leaver hands their card back: find whose it is, then deregister it so it can go to another student.
function cardsReturn() {
  const code = h("input", { type: "text", autocomplete: "off", placeholder: "tap it on the reader, or type the number on it" });
  const out = h("div");
  const find = async () => {
    const card = code.value.trim();
    if (!card) return code.focus();
    try {
      const r = await api("POST", "cms/handover", { card });
      const reset = () => { code.value = ""; out.replaceChildren(); code.focus(); }; // ready for the next card
      if (r.lost_by != null) {
        const free = async (ev) => {
          const btn = ev.currentTarget;
          btn.disabled = true;
          try { await api("POST", "cms/handover", { card, found: true }); toast("Card unblocked. It is free for any student."); reset(); }
          catch (err) { toast(err.message); btn.disabled = false; }
        };
        out.replaceChildren(iconCard("lock", "This card was reported lost",
          h("div", { class: "item" }, h("div", { class: "kind-ic" }, icon("lock")),
            h("div", { class: "info" }, h("div", { class: "t" }, r.lost_by || "A former student"), h("div", { class: "s" }, "reported lost " + fDate.format(utc(r.lost_at))))),
          h("p", { class: "muted" }, r.lost_by ? `It is blocked at the board. If it turned up, give it back to ${r.lost_by} with Link card under Students, or free it here so any student can have it.`
            : "It is blocked at the board. Its student has since left: free it here so any student can have it."),
          h("div", { class: "row end" }, h("button", { onclick: reset }, "Cancel"), h("button", { class: "primary", onclick: free }, icon("check"), "Free this card"))));
        return;
      }
      if (!r.reg_no) {
        out.replaceChildren(iconCard("check", "This card is free",
          h("p", { class: "muted" }, "It isn't linked to any student, so you can give it to someone new: fill it in under Enrol a student, or use Link card under Students."),
          h("div", { class: "row end" }, goCards("cards-enrol"))));
        return;
      }
      const deregister = async (ev) => {
        const btn = ev.currentTarget;
        btn.disabled = true;
        try {
          await api("POST", "cms/handover", { card, reg_no: r.reg_no });
          toast(`Card deregistered. ${r.reg_no} is removed and the card is free.`);
          code.value = "";
          out.replaceChildren();
          code.focus(); // ready for the next returned card
        } catch (err) { toast(err.message); btn.disabled = false; }
      };
      out.replaceChildren(iconCard("undo", "2. Deregister it",
        h("div", { class: "item" }, h("div", { class: "kind-ic" }, icon("card")),
          h("div", { class: "info" }, h("div", { class: "t" }, r.reg_no),
            h("div", { class: "s" }, ["enrolled " + fDate.format(utc(r.enrolled_at)),
              r.last_ok_at ? "last used " + fDate.format(utc(r.last_ok_at)) : "not used yet"].join(" · ")))),
        h("p", { class: "muted" }, `This card belongs to ${r.reg_no}. Deregistering removes them from student cards: their stored CMS password is deleted and the card is free for another student.`),
        h("div", { class: "row end" }, h("button", { onclick: () => { code.value = ""; out.replaceChildren(); code.focus(); } }, "Cancel"),
          h("button", { class: "danger solid", onclick: deregister }, icon("undo"), "Deregister card"))));
    } catch (err) { toast(err.message); }
  };
  code.addEventListener("keydown", (ev) => { if (ev.key === "Enter") find(); }); // a desk reader ends with Enter
  setTimeout(() => code.focus());
  return [
    h("p", { class: "muted" }, "When a student leaves and hands their card back, deregister it here so it can go to another student. A card reported lost that turns up is unblocked here too."),
    iconCard("card", "1. Tap the returned card",
      h("div", { class: "row" }, h("label", null, "Card number", code), boardReaderButton(code, find), h("button", { class: "primary", style: "flex:none", onclick: find }, icon("search"), "Find")),
      h("p", { class: "muted" }, "Tap it on the USB reader at this computer, or press Use the board's reader and tap it at the board, or type the number printed on it. Leaving without a card? Use Remove under Students.")),
    out,
  ];
}

function cardsSettings() {
  const creditsTable = Object.fromEntries((settings.cms_credits || "").split(",").map(p => p.split("=").map(s => s.trim().toUpperCase())).filter(p => p.length === 2));
  const f = {
    on: h("input", { type: "checkbox", checked: settings.cms_enabled === "1" }),
    secs: h("input", { type: "number", min: 5, max: 60, value: settings.cms_seconds || "15" }),
    prob: h("input", { type: "text", inputmode: "decimal", value: settings.cms_probation, placeholder: "e.g. 2.00" }),
    // One box per programme; stored as "BSCS=133, BSSE=136, ...". A box left empty shows no credit hours line.
    credits: PROGRAMMES.map(([key, name]) => h("label", null, name,
      h("input", { type: "number", min: 1, max: 400, step: 1, "data-key": key, value: creditsTable[key] ?? creditsTable["*"] ?? "" }))),
    forget: h("input", { type: "number", min: 0, max: 3650, value: settings.cms_forget_days ?? "180" }),
    bought: h("input", { type: "number", min: 0, value: settings.cms_cards_bought ?? "0" }),
    reader: h("input", { type: "number", min: 0, max: 1000, value: settings.cms_reader_ms ?? "80" }),
    perHour: h("input", { type: "number", min: 0, max: 1000, value: settings.cms_per_hour ?? "6" }),
    perDay: h("input", { type: "number", min: 0, max: 1000, value: settings.cms_per_day ?? "20" }),
    keep: h("input", { type: "number", min: 0, max: 24, value: settings.cms_keep_hours ?? "3" }),
  };
  const save = () => saveSettings({ cms_enabled: f.on.checked ? "1" : "0", cms_seconds: f.secs.value, cms_probation: f.prob.value.trim(),
    cms_credits: f.credits.map(l => l.querySelector("input")).filter(i => i.value.trim()).map(i => `${i.dataset.key}=${i.value.trim()}`).join(", "), cms_forget_days: f.forget.value, cms_cards_bought: f.bought.value, cms_reader_ms: f.reader.value,
    cms_per_hour: f.perHour.value, cms_per_day: f.perDay.value, cms_keep_hours: f.keep.value });
  return [
    h("p", { class: "muted" }, "A student taps their card at the board and sees their CMS summary (CGPA, credit hours, fee and registration status, requests) for a few seconds."),
    iconCard("monitor", "At the board",
      h("label", { class: "check" }, f.on, "Students can tap their card at the board"),
      h("div", { class: "row" }, h("label", null, "Seconds the summary stays on screen", f.secs)),
      h("div", { class: "row" }, h("label", null, "Most taps per student in an hour ", h("span", { class: "hint" }, "(0 = no limit)"), f.perHour),
        h("label", null, "Most taps per student in a day ", h("span", { class: "hint" }, "(0 = no limit)"), f.perDay)),
      h("div", { class: "row" }, h("label", null, "Hours the board keeps a student's summary ", h("span", { class: "hint" }, "(0 = not kept)"), f.keep)),
      h("p", { class: "muted" }, "A tap asks the college CMS for the student's pages, which takes 3 to 5 seconds. Within the hours set above, a tap shows the kept summary at once, says when it was read from the CMS, and does not count. A change in the CMS, such as today's attendance, shows after those hours. A student over a limit is told when to try again.")),
    iconCard("notice", "What the summary shows",
      h("div", { class: "row" }, h("label", null, "Probation warning below CGPA", f.prob)),
      h("p", { style: "margin:12px 0 4px" }, "Total credit hours of each degree ", h("span", { class: "hint" }, "(empty = no credit hours line for that programme)")),
      h("div", { class: "row" }, ...f.credits)),
    iconCard("card", "Cards and reader",
      h("div", { class: "row" }, h("label", null, "Cards the college has bought ", h("span", { class: "hint" }, "(for the free cards count)"), f.bought),
        h("label", null, "Reader speed, ms between keys ", h("span", { class: "hint" }, "(0 = also accept typed card numbers)"), f.reader)),
      h("p", { class: "muted" }, "Anyone can read a card's number with an NFC phone, so the board accepts a linked card only when the reader types it: no two keys more than this far apart. People type far slower. If real taps are refused with \u201cPlease tap your card on the reader\u201d, raise this number.")),
    iconCard("clock", "Leavers",
      h("div", { class: "row" }, h("label", null, "Remove students whose card is unused for (days) ", h("span", { class: "hint" }, "(0 = never)"), f.forget)),
      h("p", { class: "muted" }, "Checked every hour while taps are on. Each removal is in the Activity log.")),
    h("div", { class: "row end", style: "margin-top:16px" }, h("button", { class: "primary", onclick: save }, "Save")),
  ];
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

// ---------- board control (server.py "system", boardctl.py) ----------
const BOARD_ACTIONS = [
  ["screen", "Restart the screen", "Closes the screen's browser; it opens again in about 5 seconds. Try this first when the screen looks stuck or slow.",
    "Restart the screen's browser now?"],
  ["screen-test", "Test the screen's sleep", "Switches the screen off as at night (TV signal off, TV to standby), then on again. It goes off within a minute and comes back about 3 to 4 minutes after you press. Watch the TV. Screens on other Pis that follow this board switch off too.",
    "Switch the screen off for about 3 minutes to test the night sleep?"],
  ["check", "Run the board check", "Checks power, temperature, storage, clock, network, screen and updates, and shows the report below. Takes up to a minute.", null],
  ["update", "Check for updates now", "Asks GitHub for a new version now, instead of within 5 minutes. A new version installs by itself, and Activity says so.", null],
  ["os-update", "Update Pi OS", "Installs every Pi OS update (Chromium, the system, kernel and firmware), then checks GitHub for a new notice board version. It says yes to every question and keeps the board's settings files. Needs internet and takes 2 to 30 minutes; the screen keeps running. Reboot the board when it is done. Once a month is enough.",
    "Update Pi OS now?\n\nIt takes 2 to 30 minutes. Do it when the power is steady: a power cut halfway can leave the Pi unable to start until someone repairs it.\n\nDon't unplug or reboot the board until this page says it is done."],
  ["app", "Restart the app", "Restarts the notice board program on the board. The screens carry on after a few seconds.",
    "Restart the app now?\n\nThe control panel and the screens pause for a few seconds."],
  ["reboot", "Reboot the board", "Restarts the whole Pi. The screen is dark for about a minute. At most 3 times an hour.",
    "Reboot the board now?\n\nThe screen is dark for about a minute, and nobody can use the control panel meanwhile."],
];
let boardReport = null;
const boardDone = {};  // the last answer per button, kept on the page (a toast is gone in 3 s)

// A report in colour by each line's mark: check-pi.sh's OK / WARN / FAIL, "== " sections and its last line
// "n FAIL, n WARN"; apt's "E:" and "W:". The words stay, so it reads the same without colour.
function logView(text, counts) {
  const n = { ok: 0, warn: 0, fail: 0 };
  const kind = (l) => {
    const sum = l.match(/^(\d+) FAIL, (\d+) WARN$/);
    if (sum) return +sum[1] ? "fail sum" : +sum[2] ? "warn sum" : "ok sum";
    return /^\s*OK\b/.test(l) ? "ok" : /^\s*(WARN\b|W:)/.test(l) ? "warn" : /^\s*(FAIL\b|E:)/.test(l) ? "fail" : /^==/.test(l) ? "sec" : "";
  };
  const rows = text.replace(/\s+$/, "").split("\n").map((l) => {
    const k = kind(l);
    if (k in n) n[k]++;
    return h("span", { class: "ln " + k }, l + "\n");
  });
  return [
    counts ? h("div", { class: "counts" }, ["fail", "warn", "ok"].map((k) => h("span", { class: "count " + k }, `${n[k]} ${k.toUpperCase()}`))) : null,
    h("pre", { class: "report" }, rows),
  ];
}

// Refresh the page to follow a screen test or a Pi OS update: one timer, or every render would add one more.
function followBoard(ms) {
  clearTimeout(followBoard.t);
  followBoard.t = setTimeout(() => currentView() === "board" && render().catch(() => followBoard(ms)), ms); // the app may be restarting: try again
}

// The Pi OS update: it runs as its own service, so its state and output come from the board each time.
function osUpdateView(os) {
  if (!os) return null;
  if (os.running) followBoard(10000);
  const state = os.running ? h("p", { class: "ln warn" }, `Updating since ${os.started}… Don't unplug or reboot the board.`)
    : !os.started ? null
    : os.result === "success" ? h("p", { class: "ln ok" }, `Done at ${os.finished}. Reboot the board to use the new versions.`)
    : h("p", { class: "ln fail" }, `Stopped with an error at ${os.finished}. Read the end of the log, then press Update Pi OS again.`);
  return [state, os.log ? h("details", { open: os.running || os.result !== "success" }, h("summary", null, "Log of the last update"), logView(os.log)) : null];
}

async function renderBoard() {
  const { actions, screen_test: t, os_update: os } = await api("GET", "system");
  const fT = new Intl.DateTimeFormat("en-GB", { hour: "2-digit", minute: "2-digit", second: "2-digit" });
  const at = (s) => fT.format(new Date(s * 1000));
  let test = "";
  if (t.until) {
    test = t.off ? `The screen was told to switch off at ${at(t.off)}. ` : t.until > t.now ? "Waiting for the screen to switch off (within a minute). " : "The screen did not ask during the test: is it running? ";
    if (t.on) test += `It was told to switch on again at ${at(t.on)}.`;
    else if (t.off) test += `It switches on again within a minute after ${at(t.until)}.`;
    if (!t.on && t.now - t.until < 120) followBoard(15000);
  }
  return [
    h("div", { class: "head" }, h("h1", null, "Board control")),
    h("p", { class: "muted" }, "Buttons that act on the board (the Pi) itself. Each press is in Activity. To switch the board off, unplug it: it is built for that."),
    ...BOARD_ACTIONS.map(([key, label, about, ask]) => card(label,
      h("p", { class: "muted" }, about),
      key === "screen-test" && test ? h("p", null, test) : null,
      key === "os-update" ? osUpdateView(os) : null,
      boardDone[key] && key !== "os-update" ? h("p", null, boardDone[key]) : null,
      actions[key] ? h("p", { class: "why" }, "Not available: " + actions[key]) : null,
      h("div", { class: "row end" }, h("button", { class: key === "reboot" ? "danger" : "primary", disabled: !!actions[key],
        onclick: (e) => boardAction(key, ask, e.currentTarget) }, label)))),
    boardReport != null ? card("Board check report", logView(boardReport, true)) : null,
  ].filter(Boolean);
}

async function boardAction(key, ask, btn) {
  if (ask && !confirm(ask)) return;
  let before = null;  // a restart or reboot: wait until a new server answers ("started" changes)
  if (key === "app" || key === "reboot") {
    try { before = (await (await fetch("/api/health", { cache: "no-store" })).json()).started; } catch (e) {}
  }
  btn.disabled = true;
  if (key === "check") toast("Running the board check…");
  try {
    const r = await api("POST", "system/" + key);
    if (r.report != null) boardReport = r.report;
    boardDone[key] = `${new Date().toLocaleTimeString("en-GB")}: ${r.message}`;
    toast(r.message);
  } catch (e) { btn.disabled = false; return toast(e.message); }
  if (!before) return render();
  for (const end = Date.now() + 5 * 60000; Date.now() < end;) {
    await new Promise((ok) => setTimeout(ok, 3000));
    try {
      const now = (await (await fetch("/api/health", { cache: "no-store" })).json()).started;
      if (now && now !== before) { toast("The board is back."); return render(); }
    } catch (e) {}  // down while it restarts
  }
  toast("The board has not come back for 5 minutes. Check it in person.");
}

// ---------- editor ----------
const KIND_TITLE = { card: "Notice card", notice: "Text notice", media: "Poster / PDF / Video", gallery: "Photo gallery", countdown: "Countdown", event: "Event", calendar: "Calendar entry", ticker: "Ticker message", lostfound: "Lost or found item", counsel: "Teacher's counselling hours",
  classchange: "Class change", helpline: "Help contact", blood: "Blood request", achievement: "Achievement" };
let editing = null; // { kind, item, media, F }

// Notice card types (server.py CARD_TYPES); the screen shows them in its own language.
const CARD_TYPES = { general: "Notice", scholarship: "Scholarship", internship: "Internship", jobs: "Jobs / hiring", training: "Training",
  admission: "Admissions", exam: "Exams", event: "Event" };
const isCard = (i) => i.kind === "notice" && !!(i.facts && (i.facts.type || i.facts.who || (i.facts.points || []).length));

// draft: values for a new item (a card turned into an event)
function openEditor(kind, item, draft) {
  const card = kind === "card" || (!!item && isCard(item));
  if (kind === "card") kind = "notice";
  const it = item || { kind, title: "", body: "", media: [], priority: "normal", screens: [], ...draft };
  editing = { kind, card, item, media: [...(it.media || [])], fp: it.fp || "" };
  $("editor-title").textContent = (item ? "Edit " : "New ") + KIND_TITLE[card ? "card" : kind].toLowerCase();
  $("editor-err").textContent = "";
  $("editor-save").disabled = false; // an upload left running in the last editor no longer holds Save
  const F = {};
  const fields = [];
  const text = (name, label, value, extra) => (F[name] = h("input", { type: "text", value: value || "", dir: "auto", ...extra }), h("label", null, label, F[name]));
  const facts = it.facts || {};
  const factText = (name, label, extra) => text("f_" + name, label, facts[name], { maxlength: 200, ...extra });
  // Last date of a card or poster: it leaves the screens after that day (Show until follows it, unless changed by hand)
  const lastDate = () => {
    F.date = h("input", { type: "date", value: (it.event_date || "").slice(0, 10) });
    let was = F.date.value;
    F.date.addEventListener("change", () => {
      if (!F.ends.value || F.ends.value === was + "T23:59") F.ends.value = F.date.value ? F.date.value + "T23:59" : "";
      was = F.date.value;
    });
    return h("label", null, "Last date ", h("span", { class: "hint" }, "(optional: counts down \"8 days left\"; it leaves the screens after this day)"), F.date);
  };
  const keyPoints = () => {
    F.points = [0, 1, 2].map((n) => h("input", { type: "text", dir: "auto", maxlength: 200, value: (facts.points || [])[n] || "", "aria-label": `Key point ${n + 1}`,
      placeholder: ["e.g. Semesters 3 to 6, CGPA 2.5 or more", "e.g. Stipend and air ticket paid", "(optional)"][n] }));
    return h("div", { class: "points" }, h("label", null, "Key points ", h("span", { class: "hint" }, "(up to 3, one short line each)")), ...F.points);
  };

  if (card) {
    F.type = h("select", null, Object.entries(CARD_TYPES).map(([v, l]) => h("option", { value: v, selected: (facts.type || "general") === v }, l)));
    const toEvent = () => {
      const d = collect();
      $("editor").close();
      openEditor("event", null, { title: d.title, event_date: d.event_date || "", location: d.facts.contact || "" });
    };
    const eventNote = h("p", { class: "note" }, "An event with a date, time and place shows best under Upcoming events, and leaves by itself after the day. ",
      h("button", { type: "button", class: "link", onclick: toEvent }, "Add it as an event instead"));
    const syncType = () => (eventNote.hidden = F.type.value !== "event");
    F.type.addEventListener("change", syncType);
    syncType();
    fields.push(h("p", { class: "muted" }, "Write what students need to know in a few words: the letter itself is not shown. Keep its reference under Issued by."),
      h("label", null, "Type", F.type), eventNote,
      text("title", "Headline", it.title, { maxlength: 120, required: true, placeholder: "e.g. ISPR Winter Internship 2027" }),
      factText("who", "Who it is for", { placeholder: "e.g. Students of all departments" }),
      keyPoints(),
      factText("action", "What to do", { maxlength: 300, placeholder: "e.g. Give your name to your department office" }),
      h("div", { class: "row" }, lastDate(), factText("contact", "Contact", { placeholder: "e.g. Students Affairs office, Room 4" })),
      text("link", "Link (optional): shown as a big QR code", it.link, { maxlength: 100, dir: "ltr", type: "url", placeholder: "https://… (short links scan best)" }),
      factText("source", "Issued by", { placeholder: "e.g. Directorate of Students Affairs · No 356/DSA/ICP · 2 Dec 2026" }));
  }
  if (kind === "notice" && !card) {
    fields.push(text("title", "Title", it.title, { maxlength: 200 }));
    F.body = h("textarea", { dir: "auto", maxlength: 3000 }, it.body || "");
    fields.push(h("label", null, "Text ", h("span", { class: "hint" }, "(Urdu and English both work. Put ** before and after words to make them bold, like **Monday**. Start a line with - to make a bullet point.)"), F.body));
    fields.push(uploader("Image (optional)", "image/png,image/jpeg,image/webp,image/gif", true));
  }
  if (kind === "media") {
    fields.push(uploader("File: image, PDF (each page becomes a slide, max 10) or MP4 video (H.264, up to 1080p)",
      "image/png,image/jpeg,image/webp,image/gif,application/pdf,video/mp4,video/webm", false));
    fields.push(text("title", "Caption (optional)", it.title, { maxlength: 200 }));
    fields.push(lastDate());
    F.type = h("select", null, [["", "(none)"], ...Object.entries(CARD_TYPES).filter(([v]) => v !== "general")].map(([v, l]) =>
      h("option", { value: v, selected: (facts.type || "") === v }, l)));
    fields.push(h("details", { class: "more", open: !!(facts.type || (facts.points || []).length) },
      h("summary", null, "Key facts beside the poster ", h("span", { class: "hint" }, "(optional: for a poster full of small text)")),
      h("p", { class: "muted" }, "With a last date, a type or key points, the poster shows on the left and these on the right, large enough to read from the corridor, " +
        "with the last date and the link's QR code."),
      h("label", null, "Type", F.type), keyPoints()));
  }
  if (kind === "gallery") {
    fields.push(text("title", "Event name ", it.title, { maxlength: 200, placeholder: "e.g. Annual Sports Gala 2026" }));
    fields.push(galleryUploader());
  }
  const more = []; // rarely needed: under "More options", open when one of them is in use
  if ((kind === "notice" && !card) || kind === "media") {
    more.push(text("link", "Link (optional): shown as a QR code students can scan", it.link,
      { maxlength: 100, dir: "ltr", type: "url", placeholder: "https://… (short links scan best, max 100 characters)" }));
  }
  if (kind === "countdown") {
    fields.push(text("title", "Counting down to", it.title, { maxlength: 200, required: true, placeholder: "e.g. Final examinations" }));
    F.date = h("input", { type: "date", value: (it.event_date || "").slice(0, 10), required: true });
    F.time = h("input", { type: "time", value: (it.event_date || "").slice(11, 16) });
    fields.push(h("div", { class: "row" }, h("label", null, "Date", F.date), h("label", null, "Time ", h("span", { class: "hint" }, "(optional: counts hours on the last day)"), F.time)));
    fields.push(h("p", { class: "muted" }, "Shown in the rotation as \"12 days to go\" and removed by itself once the date has passed."));
  }
  if (kind === "notice" || kind === "media" || kind === "gallery" || kind === "countdown") {
    F.urgent = h("input", { type: "checkbox", checked: it.priority === "urgent" });
    F.duration = h("input", { type: "number", min: 3, max: 600, value: it.duration_s || "", placeholder: kind === "gallery" ? GALLERY_SECONDS : settings.slide_seconds });
    F.attention = h("input", { type: "checkbox", checked: !!it.attention });
    const flash = h("label", { class: "check" }, F.attention, "Flash to grab attention ", h("span", { class: "hint" }, "(shakes in, red border pulses)"));
    flash.hidden = !F.urgent.checked;
    F.urgent.addEventListener("change", () => (flash.hidden = !F.urgent.checked));
    F.pinned = h("input", { type: "checkbox", checked: !!it.pinned });
    // An emergency event is red and lasts the day unless Show until (under More options) says otherwise.
    F.pinned.addEventListener("change", () => {
      if (!F.pinned.checked) return;
      F.urgent.checked = true;
      flash.hidden = false;
      if (!F.ends.value) F.ends.value = daysFromNow(0);
    });
    F.urgent.addEventListener("change", () => { if (!F.urgent.checked) F.pinned.checked = false; });
    fields.push(h("div", null, h("label", { class: "check" }, F.urgent, "Urgent (shown first, red)"), flash,
      h("label", { class: "check" }, F.pinned, "Emergency event: show only this, nothing else rotates ",
        h("span", { class: "hint" }, "(until the end of today; change Show until under More options)"))));
    more.push(kind === "gallery"
      ? h("label", null, "Seconds per photo ", h("span", { class: "hint" }, `(empty: ${GALLERY_SECONDS})`), F.duration)
      : h("label", null, "Seconds on screen ", h("span", { class: "hint" }, kind === "notice"
        ? "(empty: a new notice gets a time from its length, a short one the usual time)" : "(empty: the usual time; videos play to the end)"), F.duration));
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
  if (kind === "lostfound") {
    F.category = h("select", null, [["found", "Found: waiting for its owner"], ["lost", "Lost: someone is looking for it"]].map(([v, l]) =>
      h("option", { value: v, selected: (it.category || "found") === v }, l)));
    fields.push(h("label", null, "Lost or found", F.category));
    fields.push(text("title", "What", it.title, { maxlength: 120, required: true, placeholder: "e.g. Black wallet with a student card" }));
    fields.push(text("location", "Where ", it.location, { maxlength: 120, placeholder: "e.g. Library reading room, Tuesday" }));
    fields.push(text("body", "Collect from / contact ", it.body, { maxlength: 200, placeholder: "e.g. Student Affairs office" }));
    fields.push(uploader("Photo (optional)", "image/png,image/jpeg,image/webp,image/gif", true));
    F.duration = h("input", { type: "number", min: 3, max: 600, value: it.duration_s || "", placeholder: 8 });
    fields.push(h("label", null, "Seconds on screen ", h("span", { class: "hint" }, "(empty: 8; give an important one longer)"), F.duration));
    F.urgent = h("input", { type: "checkbox", checked: it.priority === "urgent" });
    fields.push(h("label", { class: "check" }, F.urgent, "Urgent: also give it a full red slide in the rotation ",
      h("span", { class: "hint" }, "(e.g. a lost student card or medicine)")));
  }
  if (kind === "counsel") {
    fields.push(text("title", "Teacher", it.title, { maxlength: 120, required: true, placeholder: "e.g. Dr. Ayesha Khan" }));
    fields.push(text("location", "Where ", it.location, { maxlength: 120, placeholder: "e.g. Room 12, CS Department" }));
    const list = h("div", { class: "slots" });
    const addSlot = (s) => {
      const day = h("select", { "aria-label": "Day" }, [1, 2, 3, 4, 5, 6, 0].map((d) => h("option", { value: d, selected: s.d === d }, WEEKDAYS[d])));
      const from = h("input", { type: "time", value: s.from || "", required: true, "aria-label": "From" });
      const to = h("input", { type: "time", value: s.to || "", required: true, "aria-label": "To" });
      const row = h("div", { class: "row slot" }, day, from, h("span", null, "to"), to,
        h("button", { type: "button", class: "icon", title: "Remove", "aria-label": "Remove", onclick: () => { row.remove(); schedulePreview(); } }, icon("trash")));
      row.read = () => ({ d: +day.value, from: from.value, to: to.value });
      list.append(row);
    };
    (it.slots && it.slots.length ? it.slots : [{ d: 1 }]).forEach(addSlot);
    F.slots = list;
    fields.push(h("fieldset", { class: "screens" }, h("legend", null, "Days and times"), list,
      h("button", { type: "button", onclick: () => { const rows = list.querySelectorAll(".slot"); const last = rows.length ? rows[rows.length - 1].read() : { d: 0 };
        addSlot({ d: (last.d + 1) % 7 || 1, from: last.from, to: last.to }); } }, icon("plus"), "Add a day")));
    fields.push(h("p", { class: "muted" }, "On each of these days the teacher, the time and the place are on the screen's Counselling hours slide until the time is over."));
  }
  if (kind === "classchange") {
    F.category = h("select", null, Object.entries(CC_TYPES).map(([v, l]) => h("option", { value: v, selected: (it.category || "cancelled") === v }, l)));
    F.date = h("input", { type: "date", value: (it.event_date || "").slice(0, 10) || daysFromNow(0).slice(0, 10), required: true });
    fields.push(h("div", { class: "row" }, h("label", null, "What changed", F.category), h("label", null, "Day", F.date)));
    fields.push(text("title", "Class", it.title, { maxlength: 120, required: true, placeholder: "e.g. BS CS 3rd · Data Structures" }));
    fields.push(text("location", "Department ", it.location, { maxlength: 80, placeholder: "e.g. Computer Science" }));
    fields.push(text("body", "Details ", it.body, { maxlength: 200, placeholder: "e.g. Now in Room 14 at 11:00 · Dr. Khan is on leave until Thursday" }));
    fields.push(h("p", { class: "muted" }, "Shown on the Class changes slide on this day (and the day before, marked Tomorrow), then removed by itself."));
  }
  if (kind === "helpline") {
    F.category = h("select", null, [["committee", "Harassment inquiry committee member"], ["helpline", "Helpline"]].map(([v, l]) =>
      h("option", { value: v, selected: (it.category || "committee") === v }, l)));
    fields.push(h("label", null, "Type", F.category));
    fields.push(text("title", "Name", it.title, { maxlength: 120, required: true, placeholder: "e.g. Dr. Sadia Khan · or · Rescue" }));
    fields.push(text("location", "Role or office ", it.location, { maxlength: 120, placeholder: "e.g. Convener, Room 5 Admin Block · or · Ambulance and fire" }));
    fields.push(text("body", "Phone or contact", it.body, { maxlength: 60, required: true, dir: "ltr", placeholder: "e.g. 091-9216701 ext 220 · or · 1122" }));
    fields.push(h("p", { class: "muted" }, "Check each number before saving: students will call it. Committee members come first on the slide; use the arrows in the list to set the order."));
  }
  if (kind === "blood") {
    F.category = h("select", null, ["A+", "A-", "B+", "B-", "AB+", "AB-", "O+", "O-"].map((g) => h("option", { value: g, selected: (it.category || "O+") === g }, g)));
    fields.push(h("label", null, "Blood group", F.category));
    fields.push(text("location", "Hospital", it.location, { maxlength: 120, required: true, placeholder: "e.g. Lady Reading Hospital, Peshawar" }));
    fields.push(text("body", "Contact", it.body, { maxlength: 80, required: true, dir: "auto", placeholder: "e.g. 0300-1234567 (Ahmad, brother)" }));
    fields.push(text("title", "Note (optional)", it.title, { maxlength: 120, placeholder: "e.g. 2 bags needed today" }));
    fields.push(h("p", { class: "note" }, "Do not write the patient's name or illness: the screen is public. Shown in red before other notices until Show until (two days)."));
  }
  if (kind === "achievement") {
    fields.push(text("title", "Student's name", it.title, { maxlength: 120, required: true, placeholder: "e.g. Ayesha Bibi" }));
    fields.push(text("location", "Programme ", it.location, { maxlength: 120, placeholder: "e.g. BS Physics, 8th semester" }));
    F.body = h("textarea", { dir: "auto", maxlength: 400, required: true, placeholder: "e.g. First position in the university, BS Physics 2026" }, it.body || "");
    fields.push(h("label", null, "What they achieved", F.body));
    fields.push(uploader("Photo (optional: only with the student's permission)", "image/png,image/jpeg,image/webp", true));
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
    more.push(h("fieldset", { class: "screens" }, h("legend", null, "Show on"),
      h("label", { class: "check" }, F.allScreens, "All screens"),
      F.screens.map((c) => h("label", { class: "check" }, c, c.value))));
  }

  if (kind === "notice" && (settings.cms_enabled === "1" || (it.programmes || []).length)) {
    // An older notice may name letters outside the list: they stay as extra ticked boxes, so editing keeps them.
    const saved = it.programmes || [], keys = [...PROGRAMMES.map(([k]) => k), ...saved.filter((p) => !PROGRAMMES.some(([k]) => k === p))];
    F.programmes = keys.map((k) => h("input", { type: "checkbox", value: k, checked: saved.includes(k) }));
    more.push(h("fieldset", { class: "screens" }, h("legend", null, "Only for students of"),
      F.programmes.map((c) => h("label", { class: "check" }, c, progName(c.value)))),
      h("p", { class: "muted" }, "None ticked: everyone. With programmes ticked, the notice leaves the screens and shows only when one of their students taps a card."));
  }

  F.starts = h("input", { type: "datetime-local", value: dtValue(it.starts_at) });
  // A new gallery promotes a recent event: it ends by itself after a week unless changed.
  F.ends = h("input", { type: "datetime-local", value: !item && kind === "gallery" ? weekFromNow()
    : !item && (kind === "lostfound" || kind === "achievement") ? daysFromNow(14) : !item && kind === "blood" ? daysFromNow(2) : dtValue(it.ends_at, true) });
  const schedule = h("div", { class: "row" }, h("label", null, "Show from", F.starts), h("label", null, "Show until", F.ends));
  if (kind === "gallery") fields.push(h("p", { class: "muted" }, "Shown between these times. An empty Show from means now."), schedule);
  else if (kind === "lostfound") fields.push(h("p", { class: "muted" }, "Leaves the screen by itself after Show until. Press Returned (or Found) in the list once the owner has it."), schedule);
  else if (kind === "blood" || kind === "achievement") fields.push(h("p", { class: "muted" }, "Leaves the screen by itself after Show until."), schedule);
  else more.push(h("p", { class: "muted" }, "Schedule: show only between these times (empty: from now, until deleted)"), schedule);
  if (more.length) fields.push(h("details", { class: "more", open: !!((kind !== "gallery" && (it.starts_at || it.ends_at)) || it.link || it.duration_s || (it.screens || []).length || (it.programmes || []).length) },
    h("summary", null, "More options ", h("span", { class: "hint" },
      kind === "notice" || kind === "media" ? "(QR code link, seconds on screen, schedule)" : kind === "gallery" ? "(seconds per photo)" : "(schedule)")), more));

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
  const twice = h("p", { class: "note", hidden: true });
  const draw = () => {
    previews.replaceChildren(...editing.media.map((m) => thumb(m)));
    if (optional && editing.media.length) previews.append(h("button", { type: "button", class: "link", onclick: () => { editing.media = []; twice.hidden = true; draw(); schedulePreview(); } }, "Remove image"));
  };
  input.addEventListener("change", async (ev) => {
    ev.stopPropagation(); // not a form edit: the preview updates once the upload is done
    const file = input.files[0];
    if (!file) return;
    $("editor-err").textContent = "";
    $("editor-save").disabled = true;
    prog.hidden = false;
    prog.value = 0;
    const ed = editing;
    try {
      const r = await uploadChecked(file, (p) => (prog.value = p), { id: ed.item ? ed.item.id : "" });
      if (editing !== ed) return; // another item's editor is open now: the upload is not for it
      const names = r.files;
      ed.fp = r.fp;
      const state = (d) => d.ends_at && parseDate(d.ends_at, true) < new Date() ? "ended" // ends_at is local time, like status()
        : { published: "on the screens", pending: "waiting for approval", paused: "paused" }[d.status] || d.status;
      twice.replaceChildren(`This looks like the same ${kindOf(file) === "pdf" ? "file" : "picture"} as `,
        ...r.duplicates.flatMap((d, n) => [n ? ", " : "", h("b", { dir: "auto" }, d.title), ` (${state(d)})`]),
        ". Check it is not going up twice; if it is new, carry on.");
      twice.hidden = !r.duplicates.length;
      ed.media = optional ? names.slice(0, 1) : names;
      draw();
      schedulePreview();
    } catch (e) {
      if (editing === ed) $("editor-err").textContent = e.message;
    } finally {
      input.value = "";
      prog.hidden = true;
      if (editing === ed) $("editor-save").disabled = false; // an old upload must not free Save in another item's editor
    }
  });
  setTimeout(draw);
  return h("div", { class: "upload" }, h("label", null, label, input), prog, previews, twice);
}

const GALLERY_MAX = 60, GALLERY_SECONDS = 6; // same as server.py and display.js
const daysFromNow = (n) => new Date(Date.now() + n * 86400000).toLocaleDateString("en-CA") + "T23:59";
const weekFromNow = () => daysFromNow(7);

// Many photos at once: each is shrunk and uploaded in turn; one bad file doesn't stop the rest.
function galleryUploader() {
  const input = h("input", { type: "file", accept: "image/png,image/jpeg,image/webp,image/gif", multiple: true });
  const prog = h("progress", { max: 1, hidden: true });
  const note = h("p", { class: "muted" });
  const previews = h("div", { class: "previews" });
  const draw = () => {
    previews.replaceChildren(...editing.media.map((m, n) => h("div", { class: "gthumb" }, thumb(m),
      h("button", { type: "button", class: "icon", title: "Remove this photo", "aria-label": `Remove photo ${n + 1}`,
        onclick: () => { editing.media.splice(n, 1); draw(); schedulePreview(); } }, icon("trash")))));
    const secs = (editing.F && editing.F.duration && +editing.F.duration.value) || GALLERY_SECONDS;
    const total = editing.media.length * secs;
    note.textContent = editing.media.length
      ? `${editing.media.length} of ${GALLERY_MAX} photos. All of them show each time the gallery comes up: about ${total < 90 ? total + " seconds" : Math.round(total / 60) + " minutes"}.`
      : `Choose up to ${GALLERY_MAX} photos at once (hold Ctrl, or select several on a phone). Big photos are made smaller first.`;
  };
  input.addEventListener("change", async (ev) => {
    ev.stopPropagation();
    const files = [...input.files];
    input.value = "";
    if (!files.length) return;
    const room = GALLERY_MAX - editing.media.length;
    const errors = files.length > room ? [`Only ${room} more photo${room === 1 ? "" : "s"} fit: the rest were skipped.`] : [];
    const todo = files.slice(0, Math.max(room, 0));
    $("editor-err").textContent = "";
    $("editor-save").disabled = true;
    prog.hidden = false;
    const ed = editing;
    for (let n = 0; n < todo.length && editing === ed; n++) { // stop if another item's editor is opened meanwhile
      note.textContent = `Uploading photo ${n + 1} of ${todo.length}…`;
      try {
        const names = await upload(todo[n], (p) => (prog.value = (n + p) / todo.length));
        if (editing !== ed) break;
        ed.media.push(...names);
        draw();
      } catch (e) { errors.push(`${todo[n].name}: ${e.message}`); }
    }
    prog.hidden = true;
    if (editing !== ed) return; // an old upload must not free Save in another item's editor
    $("editor-save").disabled = false;
    draw();
    schedulePreview();
    $("editor-err").textContent = errors.join(" ");
  });
  setTimeout(draw);
  return h("div", { class: "upload" }, h("label", null, "Photos", input), prog, note, previews);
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
    attention: !!(F.urgent && F.urgent.checked && F.attention && F.attention.checked),
    pinned: !!(F.pinned && F.pinned.checked),
    duration_s: F.duration ? F.duration.value || null : null,
    category: F.category ? F.category.value : "",
    event_date: F.date ? F.date.value + (F.time && F.time.value ? "T" + F.time.value : "") : null,
    end_date: F.end ? F.end.value || null : null,
    starts_at: F.starts.value || null,
    ends_at: F.ends.value || null,
    screens: F.screens && !F.allScreens.checked ? F.screens.filter((c) => c.checked).map((c) => c.value) : [],
    slots: F.slots ? [...F.slots.querySelectorAll(".slot")].map((r) => r.read()) : [],
    programmes: F.programmes ? F.programmes.filter((c) => c.checked).map((c) => c.value) : editing.item ? editing.item.programmes || [] : [],
    facts: editing.card || kind === "media" ? factsOf(F) : {},
    fp: editing.media.length ? editing.fp : "",
  };
}

// The key facts typed into a notice card or a poster's side panel; empty ones left out.
function factsOf(F) {
  const v = (x) => (x ? x.value.trim() : "");
  const f = { type: v(F.type), who: v(F.f_who), action: v(F.f_action), contact: v(F.f_contact), source: v(F.f_source),
    points: (F.points || []).map(v).filter(Boolean) };
  return Object.fromEntries(Object.entries(f).filter(([, x]) => x.length));
}

async function saveEditor(ev) {
  ev.preventDefault();
  const { item } = editing;
  const d = collect();
  if ((d.kind === "notice" || d.kind === "media") && d.event_date && d.event_date < new Date().toLocaleDateString("en-CA") &&
      !confirm(`The last date, ${showDate(d.event_date)}, has already passed. Students can't act on it any more, and it won't show on the screens.\n\nSave it anyway?`)) return;
  $("editor-save").disabled = true;
  try {
    const r = await api(item ? "PUT" : "POST", item ? "items/" + item.id : "items", d);
    $("editor").close();
    toast(r.status === "pending" ? "Saved. It shows once an admin approves it." : "Saved. The display updates within a few seconds.");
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
// Per kind: dialog title, help, and the preview table's columns [heading, value of an item].
const IMPORTS = {
  calendar: ["Import the academic calendar",
    "Upload an Excel (.xlsx) or CSV file. First row: Title, Start date, End date, Type (Exam, Holiday, Registration, Event or Other). Dates like 15/12/2026 (day first) or 2026-12-15.",
    [["Title", (i) => i.title], ["Start", (i) => showDate(i.event_date)], ["End", (i) => (i.end_date ? showDate(i.end_date) : "")], ["Type", (i) => i.category]]],
  event: ["Import events",
    "Upload an Excel (.xlsx) or CSV file. First row: Title, Date, Time, Location. Dates like 15/12/2026 (day first); times like 14:30 or 2:30 PM.",
    [["Title", (i) => i.title], ["Date", (i) => showDate(i.event_date)], ["Location", (i) => i.location]]],
  counsel: ["Import counselling hours",
    "Upload an Excel (.xlsx) or CSV file. First row: Teacher, Room, Day, From, To. One row for each day and time; a teacher's rows become one entry. " +
    "Days like Monday or Mon; times like 11:00 or 2:30 PM. A teacher already in the list gets these times instead of the old ones (and this room, if one is given).",
    [["Teacher", (i) => i.title], ["Where", (i) => i.location], ["Days and times", (i) => slotsText(i.slots)], ["", (i) => (importing.updates.includes(i.title) ? "Replaces the old times" : "New")]]],
  achievement: ["Import achievements",
    "Upload an Excel (.xlsx) or CSV file. First row: Name, Programme, Achievement. Each shows for two weeks. " +
    "Add a photo afterwards in the editor, only with the student's permission.",
    [["Name", (i) => i.title], ["Programme", (i) => i.location], ["Achievement", (i) => i.body]]],
};
function openImport(kind) {
  importing = { kind, file: null, updates: [] };
  [$("import-title").textContent, $("import-help").textContent] = IMPORTS[kind];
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
    importing.updates = r.updates || [];
    const cols = IMPORTS[importing.kind][2];
    $("import-result").replaceChildren(
      r.errors.length ? h("div", { class: "errors" }, h("strong", null, "Fix these rows in the file, then choose it again:"), h("ul", null, r.errors.map((e) => h("li", { dir: "auto" }, e)))) : null,
      r.items.length ? h("div", { class: "table-wrap" }, h("table", { class: "log" },
        h("thead", null, h("tr", null, cols.map(([th]) => h("th", null, th)))),
        h("tbody", null, r.items.map((i) => h("tr", null, cols.map(([, v]) => h("td", { dir: "auto" }, v(i)))))))) : null);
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
window.addEventListener("hashchange", () => render().catch((e) => toast(e.message)));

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

// ---------- exam date sheets ----------
// A PDF is read into a proposal (examsheet.py); staff check every cell next to the PDF, then publish. On exam days
// the screens show today's papers with their rooms.
let sheetDraft = null; // { id, title, papers, pdf (object URL of the uploaded file) } while one is being checked
const SHEET_STATUS = { draft: "Draft, not on the screens", pending: "Waiting for approval", published: "Published" };

async function renderDateSheets() {
  if (sheetDraft) return renderSheetReview();
  const { sheets } = await api("GET", "datesheets");
  const file = h("input", { type: "file", accept: ".pdf,application/pdf", hidden: true });
  file.onchange = async () => {
    const f = file.files[0];
    if (!f) return;
    toast("Reading the date sheet...");
    try {
      const r = await send(f, "/api/datesheets/parse", () => {});
      sheetDraft = { id: null, title: r.title || f.name.replace(/\.pdf$/i, ""), papers: r.papers, pdf: URL.createObjectURL(f) };
      render();
    } catch (e) { toast(e.message); }
  };
  const range = (s) => s.first ? showDate(s.first) + (s.last !== s.first ? " – " + showDate(s.last) : "") : "";
  const rows = sheets.map((s) => h("div", { class: "item" },
    h("div", { class: "kind-ic" }, icon("calendar")),
    h("div", { class: "info" },
      h("div", { class: "t", dir: "auto" }, s.title),
      h("div", { class: "s" }, h("span", { class: "pill " + (s.status === "published" ? "live" : s.status === "pending" ? "pending" : "expired") }, SHEET_STATUS[s.status]),
        [range(s), `${s.papers.length} papers`, s.created_by && "by " + s.created_by].filter(Boolean).join(" · "))),
    h("div", { class: "actions" },
      s.status === "pending" && isAdmin() ? h("button", { class: "primary", onclick: () => saveSheet({ ...s, pdf: null }, true) }, icon("check"), "Approve") : null,
      h("button", { onclick: () => { sheetDraft = { id: s.id, title: s.title, papers: s.papers.map((p) => ({ ...p })), pdf: null }; render(); } }, icon("edit"), "Check / edit"),
      h("button", { class: "danger", onclick: async () => {
        if (!confirm(`Delete "${s.title}"? Its papers leave the screens. This cannot be undone.`)) return;
        try { await api("DELETE", "datesheets/" + s.id); toast("Deleted"); render(); } catch (e) { toast(e.message); }
      } }, icon("trash"), "Delete"))));
  return [
    h("div", { class: "head" }, h("h1", null, "Exam date sheets"),
      h("div", { class: "row" }, file, h("button", { class: "primary", onclick: () => file.click() }, icon("upload"), "New from PDF"))),
    h("p", { class: "muted" }, "Upload the date sheet PDF you receive before the mid or final term. The board reads its tables; check them against the PDF and publish. " +
      "On each exam day the screens show that day's papers with their rooms, grouped by time slot, until each paper ends. The exam period also shows in the Academic calendar."),
    isAdmin() ? h("div", { class: "row" }, examPapersSetting()) : null,
    rows.length ? h("div", { class: "list" }, rows) : h("div", { class: "empty" }, "No date sheets yet."),
  ];
}

// Admins: how many papers fit on one Today's papers slide; a busier day goes on to more slides.
function examPapersSetting() {
  const sel = h("select", { "aria-label": "Papers on one slide" },
    [6, 8, 10, 12, 15].map((n) => h("option", { value: n, selected: String(settings.exam_papers || 10) === String(n) }, String(n))));
  sel.onchange = async () => {
    try { await api("PUT", "settings", { exam_papers: sel.value }); settings.exam_papers = sel.value; toast("Saved. The screens change within a few seconds."); }
    catch (e) { toast(e.message); sel.value = settings.exam_papers || 10; }
  };
  return h("label", { class: "inline" }, "Papers on one slide", sel, h("span", { class: "hint" }, " (more papers: smaller text)"));
}

function renderSheetReview() {
  const d = sheetDraft;
  d.papers.sort((a, b) => (a.date || "9").localeCompare(b.date || "9") || (a.start || "").localeCompare(b.start || ""));
  const title = h("input", { type: "text", value: d.title, dir: "auto", oninput: (e) => (d.title = e.target.value) });
  const cell = (p, k, type) => h("td", null, h("input", { type, value: p[k] || "", "aria-label": k, oninput: (e) => (p[k] = e.target.value) }));
  const summary = h("p", { class: "muted" });
  const count = () => {
    const days = [...new Set(d.papers.map((p) => p.date).filter(Boolean))].sort(), flagged = d.papers.filter((p) => p.flag).length;
    summary.textContent = `${d.papers.length} papers` + (days.length ? `, ${showDate(days[0])} – ${showDate(days[days.length - 1])}` : "") + ". " +
      (flagged ? `${flagged} rows in yellow need a look (point at one to see why); press the tick when a row is right. ` : "") +
      "Compare every row with the PDF: a wrong room sends students to the wrong place.";
  };
  // Rows change in place: a full redraw would reload the PDF and lose the place in both.
  const row = (p) => {
    const ok = p.flag ? h("button", { type: "button", class: "icon", title: "Checked, it is right", "aria-label": "Checked, it is right",
      onclick: () => { p.flag = ""; tr.classList.remove("flag"); tr.title = ""; ok.remove(); count(); } }, icon("check")) : null;
    const tr = h("tr", { class: p.flag ? "flag" : "", title: p.flag || "" },
      cell(p, "date", "date"), cell(p, "start", "time"), cell(p, "end", "time"), cell(p, "class", "text"), cell(p, "room", "text"), cell(p, "paper", "text"),
      h("td", null, ok, h("button", { type: "button", class: "icon", title: "Remove this paper", "aria-label": "Remove this paper",
        onclick: () => { d.papers.splice(d.papers.indexOf(p), 1); tr.remove(); count(); } }, icon("trash"))));
    return tr;
  };
  const body = h("tbody", null, d.papers.map(row));
  count();
  const editorNeedsOk = !isAdmin() && settings.require_approval === "1";
  return [
    h("div", { class: "head" }, h("h1", null, d.id ? "Check the date sheet" : "Check the new date sheet"),
      h("div", { class: "row" },
        h("button", { onclick: () => { if (confirm("Leave without saving?")) { if (d.pdf) URL.revokeObjectURL(d.pdf); sheetDraft = null; render(); } } }, "Cancel"),
        h("button", { onclick: () => saveSheet(d, false) }, "Save draft"),
        h("button", { class: "primary", onclick: () => saveSheet(d, true) }, icon("check"), editorNeedsOk ? "Send for approval" : "Publish"))),
    summary,
    d.pdf ? null : h("label", null, "Open the PDF beside the rows, to compare (it is not uploaded again) ",
      h("input", { type: "file", accept: ".pdf,application/pdf", onchange: (e) => { if (e.target.files[0]) { d.pdf = URL.createObjectURL(e.target.files[0]); render(); } } })),
    h("div", { class: "sheet-review" + (d.pdf ? "" : " no-pdf") },
      d.pdf ? h("iframe", { class: "sheet-pdf", src: d.pdf + "#navpanes=0&view=FitH", title: "The uploaded date sheet" }) : null,
      h("div", null,
        h("label", null, "Title", title),
        h("div", { class: "table-wrap sheet-grid" }, h("table", { class: "log" },
          h("thead", null, h("tr", null, ["Date", "Start", "End", "Class", "Room", "Paper", ""].map((x) => h("th", null, x)))), body)),
        h("div", { class: "row", style: "margin-top:8px" }, h("button", { type: "button", onclick: () => {
          const last = d.papers[d.papers.length - 1] || {};
          const p = { date: last.date || "", start: last.start || "", end: last.end || "", class: "", room: "", paper: "", flag: "" };
          d.papers.push(p);
          const tr = row(p);
          body.append(tr);
          count();
          tr.scrollIntoView({ block: "nearest" });
          tr.querySelectorAll("input")[3].focus();
        } }, icon("plus"), "Add a paper")))),
  ];
}

async function saveSheet(d, publish) {
  if (saveSheet.busy) return; // a double click would add the same sheet twice
  if (publish && d.papers.some((p) => p.flag) && !confirm("Some rows in yellow are not ticked as checked. Publish anyway?")) return;
  const body = { title: d.title, papers: d.papers, publish };
  saveSheet.busy = true;
  try {
    // A corrected sheet for the same exams: the old one must leave the screens, or each class shows two rooms.
    let older = [];
    if (publish) {
      const days = d.papers.map((p) => p.date).filter(Boolean).sort();
      older = (await api("GET", "datesheets")).sheets.filter((s) => s.id !== d.id && s.status === "published" && s.first <= days[days.length - 1] && s.last >= days[0]);
      if (older.length && !confirm(`Also published for these dates: ${older.map((s) => s.title).join(", ")}.\n\nOK takes it off the screens (back to draft). Cancel keeps both on the screens.`)) older = [];
    }
    const r = d.id ? await api("PUT", "datesheets/" + d.id, body) : await api("POST", "datesheets", body);
    if (!d.id && r.id) d.id = r.id; // if a step below fails, pressing again updates this sheet instead of adding another
    for (const s of older) await api("PUT", "datesheets/" + s.id, { title: s.title, papers: s.papers, publish: false });
    if (d.pdf) URL.revokeObjectURL(d.pdf);
    sheetDraft = null;
    toast(r.status === "published" ? "Published. On exam days the screens show the day's papers." : r.status === "pending" ? "Sent: an admin approves it" : "Saved as a draft");
    render();
  } catch (e) { toast(e.message); }
  finally { saveSheet.busy = false; }
}

start();
