"use strict";
// TV display. Keeps showing the last good content if the server cannot be reached.
// URL options: ?screen=<name> shows content for that screen; ?preview=1 is the control panel's live preview;
// ?preview=1&edit=1 is the visual editor's board (/admin/visual.html drives it, nothing runs by itself).

const POLL_MS = 30000;
const MAX_VIDEO_MS = 10 * 60 * 1000;
const $ = (id) => document.getElementById(id);
const params = new URLSearchParams(location.search);
const SCREEN = /^[a-z0-9][a-z0-9-]{0,29}$/.test(params.get("screen") || "") ? params.get("screen") : "";
const PREVIEW = params.has("preview");
const EDIT = PREVIEW && params.get("edit") === "1";
const CACHE_KEY = "nb-display-cache" + (SCREEN ? ":" + SCREEN : "");
const ROTATION = ["notice", "media", "countdown"];

let data = { settings: {}, items: [] };
let serverData = data;
let previewItem = null; // preview mode: the item being edited, shown on its own
let slideIdx = -1;
let slideTimer = null;
let currentKey = null;
let tickerText = null;
const startedAt = Date.now();
// Screens follow the main board's clock: staff can set that one from the control panel, and an extra
// screen's Pi may have no network time after a power cut. Differences under a minute are ignored.
let clockOffset = 0;
const nowMs = () => Date.now() + clockOffset;
let serverStarted = "";
async function syncClock(signal) {
  try {
    const t0 = Date.now();
    const r = await fetch("/api/health", { cache: "no-store", signal });
    const j = await r.json();
    const off = j.now * 1000 - (t0 + Date.now()) / 2;
    clockOffset = Math.abs(off) > 60000 ? off : 0;
    // The server restarted (push.sh does, after an update): reload so the screen runs the new page too.
    if (!PREVIEW && j.started && serverStarted && j.started !== serverStarted) location.reload();
    serverStarted = j.started || serverStarted;
  } catch (e) { /* offline: keep the last offset */ }
}

// ---------- labels (English / Urdu) ----------
const LABELS = {
  en: {
    events: "Upcoming events", calendar: "Academic calendar", updates: "Updates", prayers: "Prayer times",
    alert: "Important alert", scan: "Scan for details", noEvents: "No upcoming events", noCal: "Nothing scheduled",
    noNotices: "No new notices", urgent: "Urgent", now: "Now", today: "Today", tomorrow: "Tomorrow",
    days: "days to go", hours: "hours to go", hour: "hour to go",
    exam: "Exam", holiday: "Holiday", registration: "Registration", event: "Event",
    fajr: "Fajr", zuhr: "Zuhr", jumuah: "Jumu'ah", asr: "Asr", maghrib: "Maghrib", isha: "Isha",
  },
  ur: {
    events: "آنے والی تقریبات", calendar: "تعلیمی کیلنڈر", updates: "تازہ ترین", prayers: "اوقاتِ نماز",
    alert: "اہم اطلاع", scan: "تفصیلات کے لیے اسکین کریں", noEvents: "کوئی آنے والی تقریب نہیں", noCal: "کچھ شیڈول نہیں",
    noNotices: "کوئی نیا نوٹس نہیں", urgent: "فوری", now: "جاری", today: "آج", tomorrow: "کل",
    days: "دن باقی", hours: "گھنٹے باقی", hour: "گھنٹہ باقی",
    exam: "امتحان", holiday: "چھٹی", registration: "رجسٹریشن", event: "تقریب",
    fajr: "فجر", zuhr: "ظہر", jumuah: "جمعہ", asr: "عصر", maghrib: "مغرب", isha: "عشاء",
  },
};
const HEADINGS = new Set(["events", "calendar", "updates", "prayers", "alert", "scan"]);
const lang = () => (["en", "ur", "both"].includes(data.settings.language) ? data.settings.language : "en");
function t(key) {
  const l = lang();
  if (l === "both") return HEADINGS.has(key) ? LABELS.en[key] + " · " + LABELS.ur[key] : LABELS.en[key];
  return LABELS[l][key];
}

const fmtCache = {};
function fmt(opts) {
  const locale = lang() === "ur" ? "ur-PK" : opts.hour ? "en-US" : "en-GB";
  const k = locale + JSON.stringify(opts);
  return (fmtCache[k] = fmtCache[k] || new Intl.DateTimeFormat(locale, opts));
}
const fDay = (d) => fmt({ day: "numeric" }).format(d);
const fMon = (d) => fmt({ month: "short" }).format(d);
const fDayMon = (d) => fmt({ day: "numeric", month: "short" }).format(d);
const fTime = (d) => fmt({ hour: "numeric", minute: "2-digit" }).format(d);
const fWeekday = (d) => fmt({ weekday: "short" }).format(d);
const fLong = (d) => fmt({ weekday: "long", day: "numeric", month: "long", year: "numeric" }).format(d);

// ---------- dates ----------
// Pi has no battery clock: after a power cut without network the time can be far in the past,
// or a stale-but-plausible saved time. Content can't have been created in the future, so use it as a floor.
function clockOk() {
  const now = nowMs();
  if (new Date(now).getFullYear() < 2025) return false;
  let newest = 0;
  for (const i of data.items) {
    const ts = Date.parse((i.created_at || "").replace(" ", "T") + "Z"); // SQLite UTC "YYYY-MM-DD HH:MM:SS"
    if (ts > newest) newest = ts;
  }
  return now >= newest - 5 * 60 * 1000;
}

function parseDate(s, endOfDay) {
  if (!s) return null;
  if (s.length === 10) s += endOfDay ? "T23:59:59" : "T00:00:00"; // local time, not UTC
  const d = new Date(s);
  return isNaN(d) ? null : d;
}

function isLive(item) {
  if (PREVIEW && item === previewItem) return true; // the preview shows the draft whatever its schedule
  if (!clockOk()) return true; // wrong clock: better to show everything than nothing
  const now = new Date(nowMs());
  const from = parseDate(item.starts_at, false);
  const until = parseDate(item.ends_at, true);
  return (!from || from <= now) && (!until || until >= now);
}

function startOfToday() {
  const d = new Date(nowMs());
  d.setHours(0, 0, 0, 0);
  return d;
}

// ---------- helpers ----------
function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text != null) { e.textContent = text; e.dir = "auto"; }
  return e;
}

const isVideo = (name) => /\.(mp4|webm)$/i.test(name);
const mediaUrl = (name) => "/media/" + name;

// Shrink text until it fits its box. Sizes inside .text are in em, so its font-size scales them all.
function fit(box) {
  let scale = 1;
  box.style.fontSize = "";
  while (box.scrollHeight > box.clientHeight + 2 && scale > 0.45) {
    scale *= 0.9;
    box.style.fontSize = scale + "rem";
  }
}

// Notice text: **bold**, and lines starting with "- " or "• " become a bullet list. Built from text nodes, never HTML.
function richText(text) {
  const box = el("div", "body");
  let list = null;
  for (const line of text.split("\n")) {
    const m = line.match(/^\s*[-•*]\s+(.*)$/);
    if (m) {
      if (!list) box.append((list = el("ul")));
      list.append(inline(el("li"), m[1]));
    } else {
      list = null;
      box.append(line.trim() ? inline(el("p"), line) : el("p", "gap"));
    }
  }
  return box;
}

function inline(node, s) {
  node.dir = "auto";
  s.split(/\*\*(.+?)\*\*/).forEach((part, i) => part && node.append(i % 2 ? el("strong", null, part) : part));
  return node;
}

function qrBox(link) {
  const box = el("div", "qr");
  const img = el("img");
  img.alt = "";
  img.src = "/api/qr?text=" + encodeURIComponent(link);
  img.addEventListener("error", () => box.remove()); // server down and not cached: no broken image
  box.append(img, el("span", null, t("scan")));
  return box;
}

// ---------- slides ----------
function countdownLive(item) {
  const target = parseDate(item.event_date, false);
  if (!target || !clockOk()) return false;
  return item.event_date.length > 10 ? target > new Date(nowMs()) : target >= startOfToday();
}

function buildSlides() {
  let items = data.items.filter((i) => ROTATION.includes(i.kind) && isLive(i) && (i.kind !== "countdown" || countdownLive(i)));
  if (PREVIEW && previewItem && ROTATION.includes(previewItem.kind)) items = [previewItem];
  items.sort((a, b) => (a.priority === "urgent" ? 0 : 1) - (b.priority === "urgent" ? 0 : 1) || a.sort - b.sort || a.id - b.id);
  const slides = [];
  for (const item of items) {
    if (item.kind === "media") {
      item.media.forEach((file, page) => slides.push({ item, file, key: item.id + ":" + file + ":" + page }));
    } else {
      slides.push({ item, file: null, key: item.id + ":" + item.kind + ":" + (item.media[0] || "") });
    }
  }
  return slides;
}

function renderCountdown(item) {
  const box = el("div", "slide countdown");
  const target = parseDate(item.event_date, false);
  const now = new Date(nowMs());
  const timed = item.event_date.length > 10;
  const day0 = new Date(target);
  day0.setHours(0, 0, 0, 0);
  const days = Math.round((day0 - startOfToday()) / 86400000); // calendar days, safe across DST
  let big, unit = "";
  if (timed && target > now && target - now < 86400000) {
    const h = Math.max(1, Math.ceil((target - now) / 3600000));
    big = String(h);
    unit = h === 1 ? t("hour") : t("hours");
  } else if (days > 1) { big = String(days); unit = t("days"); }
  else if (days === 1) big = t("tomorrow");
  else big = t("today");
  box.append(el("div", "cd-num", big));
  if (unit) box.append(el("div", "cd-unit", unit));
  box.append(el("div", "cd-title", item.title));
  if (target) {
    const when = el("div", "cd-date");
    when.append(el("bdi", null, fLong(target)), ...(timed ? [" · ", el("bdi", null, fTime(target))] : []));
    box.append(when);
  }
  return box;
}

function renderSlide(s) {
  const { item, file } = s;
  let box;
  if (item.kind === "countdown") {
    box = renderCountdown(item);
  } else if (item.kind === "notice") {
    box = el("div", "slide notice tone" + (Math.abs(item.id || 0) % 5) + (item.priority === "urgent" ? " urgent" : "") +
      (item.link && !item.media[0] ? " has-qr" : ""));
    const text = el("div", "text");
    if (item.priority === "urgent") text.append(el("span", "badge", t("urgent")));
    if (item.title) text.append(el("h2", null, item.title));
    if (item.body) text.append(richText(item.body));
    box.append(text);
    if (item.media[0]) {
      const img = el("img", "side");
      img.src = mediaUrl(item.media[0]);
      box.append(img);
    }
  } else {
    box = el("div", "slide media");
    let m;
    if (isVideo(file)) {
      m = el("video");
      m.muted = true;
      m.autoplay = true;
      m.playsInline = true;
      m.preload = "auto";
      m.src = mediaUrl(file);
    } else {
      m = el("img");
      m.src = mediaUrl(file);
    }
    box.append(m);
    if (item.priority === "urgent") box.append(el("span", "badge", t("urgent")));
    if (item.title) box.append(el("div", "caption", item.title));
  }
  if (item.link) box.append(qrBox(item.link));
  box.dataset.id = item.id;
  if (item.priority === "urgent" && item.attention) {
    box.classList.add("attention"); // shakes in and its red frame pulses, unless animations are off (display.css)
    box.append(el("i", "alert-frame"));
  }
  return box;
}

function nextSlide() {
  clearTimeout(slideTimer);
  if (!$("emergency").hidden || !$("sleep").hidden) {
    slideTimer = setTimeout(nextSlide, 5000);
    return;
  }
  const slides = buildSlides();
  const stage = $("stage");

  if (!slides.length) {
    if (currentKey !== "empty") {
      const e = el("div", "slide empty");
      e.append(el("div", null, t("noNotices")));
      swapIn(stage, e);
      currentKey = "empty";
    }
    renderDots(0, -1);
    slideTimer = setTimeout(nextSlide, 5000);
    return;
  }

  slideIdx = (slideIdx + 1) % slides.length;
  const s = slides[slideIdx];
  renderDots(slides.length, slideIdx);
  const seconds = s.item.duration_s || parseInt(data.settings.slide_seconds, 10) || 10;
  $("dots").style.setProperty("--dur", isVideo(s.file || "") ? "0s" : seconds + "s"); // progress fill (display.css)

  if (s.key === currentKey && slides.length === 1 && !isVideo(s.file || "") && s.item.kind !== "countdown") {
    slideTimer = setTimeout(nextSlide, seconds * 1000); // single static slide: no need to re-render
    return;
  }

  const node = renderSlide(s);
  swapIn(stage, node);
  currentKey = s.key;
  const textBox = node.querySelector(".text");
  if (textBox) requestAnimationFrame(() => fit(textBox));

  const video = node.querySelector("video");
  if (video) {
    let done = false;
    const finish = (delay) => { if (!done) { done = true; clearTimeout(slideTimer); slideTimer = setTimeout(nextSlide, delay); } };
    video.addEventListener("ended", () => finish(0));
    video.addEventListener("error", () => finish(1000));
    video.play().catch(() => finish(1000));
    slideTimer = setTimeout(nextSlide, MAX_VIDEO_MS); // safety net if the video stalls
  } else {
    const img = node.querySelector(".media img");
    if (img) img.addEventListener("error", () => { clearTimeout(slideTimer); slideTimer = setTimeout(nextSlide, 500); });
    slideTimer = setTimeout(nextSlide, seconds * 1000);
  }
}

let fxCount = 0;
function swapIn(stage, node) {
  const old = [...stage.children];
  node.classList.add("fx" + (fxCount++ % 8)); // a different entrance each time (display.css)
  old.forEach((o) => o.classList.add("out"));
  stage.append(node);
  requestAnimationFrame(() => requestAnimationFrame(() => node.classList.add("in")));
  setTimeout(() => old.forEach((o) => {
    o.querySelectorAll("video").forEach((v) => { v.pause(); v.removeAttribute("src"); v.load(); }); // free decoder memory
    o.remove();
  }), 900);
}

function renderDots(n, on) {
  const dots = $("dots");
  const max = Math.min(n, 24);
  if (dots.children.length !== max) dots.replaceChildren(...Array.from({ length: max }, () => el("span")));
  [...dots.children].forEach((d, i) => d.classList.toggle("on", i === on % 24));
}

// ---------- sidebar ----------
function dateChip(d) {
  const w = el("div", "when");
  w.append(el("div", "d", fDay(d)), el("div", "m", fMon(d)));
  return w;
}

function renderEvents() {
  $("h-events").textContent = t("events");
  const today = startOfToday();
  const list = data.items
    .filter((i) => i.kind === "event" && isLive(i))
    .map((i) => ({ i, d: parseDate(i.event_date, false) }))
    .filter((x) => x.d && (!clockOk() || x.d >= today || x.i === previewItem))
    .sort((a, b) => a.d - b.d)
    .slice(0, 6);
  const ul = $("events");
  if (!list.length) return ul.replaceChildren(el("li", "none", t("noEvents")));
  ul.replaceChildren(...list.map(({ i, d }) => {
    const li = el("li", i === previewItem ? "preview" : null);
    li.dataset.id = i.id;
    const what = el("div", "what");
    what.append(el("div", "t", i.title));
    const sub = [fWeekday(d)];
    if (i.event_date.length > 10) sub.push(fTime(d));
    if (i.location) sub.push(i.location);
    // Each part in its own <bdi>, so an Urdu weekday doesn't reorder "10:00 AM" and the location around it.
    const s = el("div", "s");
    sub.forEach((p, n) => s.append(...(n ? [" · "] : []), el("bdi", null, p)));
    what.append(s);
    li.append(dateChip(d), what);
    return li;
  }));
}

function renderCalendar() {
  $("h-calendar").textContent = t("calendar");
  const today = startOfToday();
  const now = new Date(nowMs());
  const list = data.items
    .filter((i) => i.kind === "calendar" && isLive(i))
    .map((i) => ({ i, d: parseDate(i.event_date, false), e: parseDate(i.end_date || i.event_date, true) }))
    .filter((x) => x.d && (!clockOk() || x.e >= today || x.i === previewItem))
    .sort((a, b) => a.d - b.d)
    .slice(0, 6);
  const ul = $("calendar");
  if (!list.length) return ul.replaceChildren(el("li", "none", t("noCal")));
  ul.replaceChildren(...list.map(({ i, d, e }) => {
    const li = el("li", i === previewItem ? "preview" : null);
    li.dataset.id = i.id;
    const what = el("div", "what");
    what.append(el("div", "t", i.title));
    const s = el("div", "s");
    if (clockOk() && d <= now && e >= now) s.append(el("span", "tag now", t("now")));
    if (i.category && i.category !== "other") s.append(el("span", "tag " + i.category, t(i.category)));
    const multi = i.end_date && i.end_date.slice(0, 10) !== i.event_date.slice(0, 10);
    s.append(el("bdi", null, multi ? fDayMon(d) + " – " + fDayMon(e) : fDayMon(d)));
    what.append(s);
    li.append(dateChip(d), what);
    return li;
  }));
}

// Prayer times for the configured location; a fixed jamaat time replaces the calculated start time.
function renderPrayers() {
  const s = data.settings;
  const lat = parseFloat(s.prayer_lat), lon = parseFloat(s.prayer_lon);
  const box = $("prayers-box");
  box.hidden = !(isFinite(lat) && isFinite(lon) && clockOk());
  if (box.hidden) return;
  $("h-prayers").textContent = t("prayers");
  const now = new Date(nowMs());
  const calc = prayerTimes(now, lat, lon, s.prayer_asr);
  const rows = ["fajr", "zuhr", "asr", "maghrib", "isha"].map((k) => {
    let when = calc[k];
    const fixed = s["jamaat_" + k];
    if (/^\d\d:\d\d$/.test(fixed || "")) {
      when = new Date(now);
      when.setHours(+fixed.slice(0, 2), +fixed.slice(3), 0, 0);
    }
    return { k, when };
  });
  const next = rows.find((r) => r.when && r.when > now) || rows[0];
  const hm = (d) => (d ? ((d.getHours() % 12) || 12) + ":" + String(d.getMinutes()).padStart(2, "0") : "–");
  $("prayers").replaceChildren(...rows.map((r) => {
    const cell = el("div", "p" + (r === next ? " next" : ""));
    cell.append(el("div", "n", t(r.k === "zuhr" && now.getDay() === 5 ? "jumuah" : r.k)), el("div", "tm", hm(r.when)));
    return cell;
  }));
}

// ---------- ticker / header / emergency / sleep ----------
function renderTicker() {
  $("h-updates").textContent = t("updates");
  const items = data.items.filter((i) => i.kind === "ticker" && isLive(i)).sort((a, b) => a.sort - b.sort);
  const text = items.map((i) => i.title).join("\u0000");
  if (text === tickerText) return; // unchanged: don't restart the scroll
  tickerText = text;
  $("ticker").hidden = !items.length;
  const track = $("ticker-track");
  track.replaceChildren();
  items.forEach((i, n) => {
    if (n) track.append(el("span", "sep", "✦"));
    const line = el("span", null, i.title);
    line.dataset.id = i.id;
    track.append(line);
  });
  track.style.animation = "none";
  requestAnimationFrame(() => {
    const remPx = parseFloat(getComputedStyle(document.documentElement).fontSize);
    track.style.animation = "";
    track.style.animationDuration = Math.max(10, track.scrollWidth / (remPx * 9)) + "s";
  });
}

function renderHeader() {
  const s = data.settings;
  $("name").textContent = s.name || "";
  $("subtitle").textContent = s.subtitle || "";
  $("subtitle").hidden = !s.subtitle;
  const logo = $("logo");
  if (s.logo) { if (logo.getAttribute("src") !== mediaUrl(s.logo)) logo.src = mediaUrl(s.logo); logo.hidden = false; }
  else logo.hidden = true;
  if (/^#[0-9a-f]{6}$/i.test(s.accent || "")) document.documentElement.style.setProperty("--accent", s.accent);
  document.title = s.name || "Notice Board";
  document.documentElement.dataset.motion = ["calm", "off"].includes(s.motion) ? s.motion : "lively";
}

function renderEmergency() {
  const msg = (data.settings.emergency || "").trim();
  const box = $("emergency");
  const wasHidden = box.hidden;
  $("em-label").textContent = t("alert");
  $("em-text").textContent = msg;
  box.hidden = !msg;
  $("stage").querySelectorAll("video").forEach((v) => (msg ? v.pause() : v.play().catch(() => {})));
  if (wasHidden !== box.hidden && !msg) nextSlide();
}

// Nightly sleep hours from Settings. Never with an emergency alert, a doubtful clock, or in the preview.
function asleep() {
  const s = data.settings;
  const from = s.sleep_from, until = s.sleep_until;
  if (PREVIEW || !from || !until || from === until || (s.emergency || "").trim() || !clockOk()) return false;
  const d = new Date(nowMs());
  const now = String(d.getHours()).padStart(2, "0") + ":" + String(d.getMinutes()).padStart(2, "0");
  return from < until ? from <= now && now < until : now >= from || now < until;
}

function renderSleep() {
  const box = $("sleep");
  const sleeping = asleep();
  if (box.hidden !== sleeping) return;
  box.hidden = !sleeping;
  if (sleeping) $("stage").querySelectorAll("video").forEach((v) => v.pause());
  else nextSlide();
}

function tickClock() {
  renderSleep();
  const ok = clockOk();
  $("clock").hidden = !ok;
  if (ok) {
    const now = new Date(nowMs());
    const time = fTime(now), box = $("time"), c = time.indexOf(":");
    if (box.dataset.t !== time) { // only on change, so the colon's blink (display.css) keeps its rhythm
      box.dataset.t = time;
      if (c < 0) box.textContent = time;
      else box.replaceChildren(time.slice(0, c), el("span", "colon", ":"), time.slice(c + 1));
    }
    $("date").textContent = fLong(now);
  }
}

function renderAll() {
  document.documentElement.lang = lang() === "ur" ? "ur" : "en";
  renderHeader();
  renderEvents();
  renderCalendar();
  renderPrayers();
  renderTicker();
  renderEmergency();
}

// ---------- data ----------
function merge() {
  if (!previewItem) {
    data = serverData;
    return;
  }
  data = { ...serverData, items: [...serverData.items.filter((i) => i.id !== previewItem.id), previewItem] };
}

async function poll() {
  try {
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), 10000);
    const q = new URLSearchParams();
    if (SCREEN) q.set("screen", SCREEN);
    if (PREVIEW) q.set("preview", "1");
    // no-cache: the browser asks every time but gets a short 304 when nothing changed (ETag)
    await syncClock(ctrl.signal);
    const r = await fetch("/api/display?" + q, { cache: "no-cache", signal: ctrl.signal });
    clearTimeout(timer);
    if (!r.ok) throw new Error("HTTP " + r.status);
    serverData = await r.json();
    merge();
    if (!PREVIEW) {
      try { localStorage.setItem(CACHE_KEY, JSON.stringify(serverData)); } catch (e) { /* storage full: not fatal */ }
    }
    $("offline").hidden = true;
  } catch (e) {
    $("offline").hidden = false; // keep showing what we have
  }
  renderAll();
  if (currentKey === "empty" && buildSlides().length) nextSlide(); // content arrived: don't wait for the timer
}

// Reload once a night (clears browser memory growth), but only if the server answers.
async function maybeReload() {
  const now = new Date(nowMs());
  if (!PREVIEW && clockOk() && now.getHours() === 3 && Date.now() - startedAt > 3600 * 1000) {
    try {
      const r = await fetch("/display", { method: "HEAD", cache: "no-store" });
      if (r.ok) location.reload();
    } catch (e) { /* server down: keep running */ }
  }
}

let reloadScheduled = false;
window.addEventListener("error", () => {
  if (reloadScheduled || PREVIEW) return;
  reloadScheduled = true;
  setTimeout(async () => {
    try { if ((await fetch("/display", { method: "HEAD", cache: "no-store" })).ok) location.reload(); } catch (e) {}
    reloadScheduled = false;
  }, 60000);
});

// Preview: the control panel posts the draft item; show it straight away.
if (PREVIEW && !EDIT) {
  window.addEventListener("message", (e) => {
    if (e.origin !== location.origin || !e.data || !("item" in e.data)) return;
    const d = e.data.item;
    previewItem = d ? { sort: -1, priority: "normal", media: [], screens: [], ...d, id: d.id || -1 } : null;
    merge();
    tickerText = null;
    renderAll();
    currentKey = null;
    slideIdx = -1;
    nextSlide();
  });
}

if (!PREVIEW) {
  try { serverData = data = JSON.parse(localStorage.getItem(CACHE_KEY)) || data; } catch (e) {}
}
renderAll();
tickClock();
setInterval(tickClock, 1000);
if (!EDIT) { // the visual editor supplies the content and picks the slide itself
  nextSlide();
  poll();
  setInterval(poll, POLL_MS);
  setInterval(maybeReload, 60000);
  setInterval(() => { renderEvents(); renderCalendar(); renderPrayers(); }, 60000); // roll dates over at midnight
}
