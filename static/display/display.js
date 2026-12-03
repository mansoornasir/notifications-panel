"use strict";
// TV display. Keeps showing the last good content if the server cannot be reached.

const POLL_MS = 30000;
const CACHE_KEY = "nb-display-cache";
const MAX_VIDEO_MS = 10 * 60 * 1000;
const $ = (id) => document.getElementById(id);

let data = { settings: {}, items: [] };
let slideIdx = -1;
let slideTimer = null;
let currentKey = null;
let tickerText = null;
const startedAt = Date.now();

// ---------- dates ----------
// Pi has no battery clock: after a power cut without network the time can be far in the past,
// or a stale-but-plausible saved time. Content can't have been created in the future, so use it as a floor.
function clockOk() {
  const now = Date.now();
  if (new Date(now).getFullYear() < 2025) return false;
  let newest = 0;
  for (const i of data.items) {
    const t = Date.parse((i.created_at || "").replace(" ", "T") + "Z"); // SQLite UTC "YYYY-MM-DD HH:MM:SS"
    if (t > newest) newest = t;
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
  if (!clockOk()) return true; // wrong clock: better to show everything than nothing
  const now = new Date();
  const from = parseDate(item.starts_at, false);
  const until = parseDate(item.ends_at, true);
  return (!from || from <= now) && (!until || until >= now);
}

function startOfToday() {
  const d = new Date();
  d.setHours(0, 0, 0, 0);
  return d;
}

const fmt = (opts) => new Intl.DateTimeFormat("en-GB", opts);
const fDay = fmt({ day: "numeric" });
const fMon = fmt({ month: "short" });
const fDayMon = fmt({ day: "numeric", month: "short" });
const fTime = new Intl.DateTimeFormat("en-US", { hour: "numeric", minute: "2-digit" });
const fWeekday = fmt({ weekday: "short" });

// ---------- helpers ----------
function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text != null) { e.textContent = text; e.dir = "auto"; }
  return e;
}

const isVideo = (name) => /\.(mp4|webm)$/i.test(name);
const mediaUrl = (name) => "/media/" + name;

// Shrink text until it fits its box.
function fit(box) {
  let scale = 1;
  box.style.fontSize = "";
  while (box.scrollHeight > box.clientHeight + 2 && scale > 0.45) {
    scale *= 0.9;
    box.style.fontSize = scale + "em";
  }
}

// ---------- slides ----------
function buildSlides() {
  const items = data.items
    .filter((i) => (i.kind === "notice" || i.kind === "media") && isLive(i))
    .sort((a, b) => (a.priority === "urgent" ? 0 : 1) - (b.priority === "urgent" ? 0 : 1) || a.sort - b.sort || a.id - b.id);
  const slides = [];
  for (const item of items) {
    if (item.kind === "media") {
      item.media.forEach((file, page) => slides.push({ item, file, key: item.id + ":" + file + ":" + page }));
    } else {
      slides.push({ item, file: null, key: item.id + ":notice:" + (item.media[0] || "") });
    }
  }
  return slides;
}

function renderSlide(s) {
  const { item, file } = s;
  if (item.kind === "notice") {
    const box = el("div", "slide notice" + (item.priority === "urgent" ? " urgent" : ""));
    const text = el("div", "text");
    if (item.priority === "urgent") text.append(el("span", "badge", "Urgent"));
    if (item.title) text.append(el("h2", null, item.title));
    if (item.body) text.append(el("p", null, item.body));
    box.append(text);
    if (item.media[0]) {
      const img = el("img");
      img.src = mediaUrl(item.media[0]);
      box.append(img);
    }
    return box;
  }
  const box = el("div", "slide media");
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
  if (item.priority === "urgent") box.append(el("span", "badge", "Urgent"));
  if (item.title) box.append(el("div", "caption", item.title));
  return box;
}

// Nightly sleep hours from Settings. Never with an emergency alert or a doubtful clock.
function asleep() {
  const s = data.settings;
  const from = s.sleep_from, until = s.sleep_until;
  if (!from || !until || from === until || (s.emergency || "").trim() || !clockOk()) return false;
  const d = new Date();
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
      swapIn(stage, (() => {
        const e = el("div", "slide empty");
        e.append(el("div", null, "No new notices"));
        return e;
      })());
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

  if (s.key === currentKey && slides.length === 1 && !isVideo(s.file || "")) {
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

function swapIn(stage, node) {
  const old = [...stage.children];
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
  w.append(el("div", "d", fDay.format(d)), el("div", "m", fMon.format(d)));
  return w;
}

function renderEvents() {
  const today = startOfToday();
  const list = data.items
    .filter((i) => i.kind === "event" && isLive(i))
    .map((i) => ({ i, d: parseDate(i.event_date, false) }))
    .filter((x) => x.d && (!clockOk() || x.d >= today))
    .sort((a, b) => a.d - b.d)
    .slice(0, 6);
  const ul = $("events");
  if (!list.length) return ul.replaceChildren(el("li", "none", "No upcoming events"));
  ul.replaceChildren(...list.map(({ i, d }) => {
    const li = el("li");
    const what = el("div", "what");
    what.append(el("div", "t", i.title));
    const sub = [fWeekday.format(d)];
    if (i.event_date.length > 10) sub.push(fTime.format(d));
    if (i.location) sub.push(i.location);
    what.append(el("div", "s", sub.join(" · ")));
    li.append(dateChip(d), what);
    return li;
  }));
}

function renderCalendar() {
  const today = startOfToday();
  const now = new Date();
  const list = data.items
    .filter((i) => i.kind === "calendar" && isLive(i))
    .map((i) => ({ i, d: parseDate(i.event_date, false), e: parseDate(i.end_date || i.event_date, true) }))
    .filter((x) => x.d && (!clockOk() || x.e >= today))
    .sort((a, b) => a.d - b.d)
    .slice(0, 6);
  const ul = $("calendar");
  if (!list.length) return ul.replaceChildren(el("li", "none", "Nothing scheduled"));
  ul.replaceChildren(...list.map(({ i, d, e }) => {
    const li = el("li");
    const what = el("div", "what");
    what.append(el("div", "t", i.title));
    const s = el("div", "s");
    if (clockOk() && d <= now && e >= now) s.append(el("span", "tag now", "Now"));
    if (i.category && i.category !== "other") s.append(el("span", "tag " + i.category, i.category));
    const multi = i.end_date && i.end_date.slice(0, 10) !== i.event_date.slice(0, 10);
    s.append(document.createTextNode(multi ? fDayMon.format(d) + " – " + fDayMon.format(e) : fDayMon.format(d)));
    what.append(s);
    li.append(dateChip(d), what);
    return li;
  }));
}

// ---------- ticker / header / emergency ----------
function renderTicker() {
  const items = data.items.filter((i) => i.kind === "ticker" && isLive(i)).sort((a, b) => a.sort - b.sort);
  const text = items.map((i) => i.title).join("\u0000");
  if (text === tickerText) return; // unchanged: don't restart the scroll
  tickerText = text;
  $("ticker").hidden = !items.length;
  const track = $("ticker-track");
  track.replaceChildren();
  items.forEach((i, n) => {
    if (n) track.append(el("span", "sep", "•"));
    track.append(el("span", null, i.title));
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
}

function renderEmergency() {
  const msg = (data.settings.emergency || "").trim();
  const box = $("emergency");
  const wasHidden = box.hidden;
  $("em-text").textContent = msg;
  box.hidden = !msg;
  $("stage").querySelectorAll("video").forEach((v) => (msg ? v.pause() : v.play().catch(() => {})));
  if (wasHidden !== box.hidden && !msg) nextSlide();
}

function tickClock() {
  renderSleep();
  const ok = clockOk();
  $("clock").hidden = !ok;
  if (ok) {
    const now = new Date();
    $("time").textContent = fTime.format(now);
    $("date").textContent = fmt({ weekday: "long", day: "numeric", month: "long", year: "numeric" }).format(now);
  }
}

function renderAll() {
  renderHeader();
  renderEvents();
  renderCalendar();
  renderTicker();
  renderEmergency();
}

// ---------- data ----------
async function poll() {
  try {
    const ctrl = new AbortController();
    const t = setTimeout(() => ctrl.abort(), 10000);
    const r = await fetch("/api/display", { cache: "no-store", signal: ctrl.signal });
    clearTimeout(t);
    if (!r.ok) throw new Error("HTTP " + r.status);
    const fresh = await r.json();
    data = fresh;
    try { localStorage.setItem(CACHE_KEY, JSON.stringify(fresh)); } catch (e) { /* storage full: not fatal */ }
    $("offline").hidden = true;
  } catch (e) {
    $("offline").hidden = false; // keep showing what we have
  }
  renderAll();
  if (currentKey === "empty" && buildSlides().length) nextSlide(); // content arrived: don't wait for the timer
}

// Reload once a night (clears browser memory growth), but only if the server answers.
async function maybeReload() {
  const now = new Date();
  if (clockOk() && now.getHours() === 3 && Date.now() - startedAt > 3600 * 1000) {
    try {
      const r = await fetch("/display", { method: "HEAD", cache: "no-store" });
      if (r.ok) location.reload();
    } catch (e) { /* server down: keep running */ }
  }
}

let reloadScheduled = false;
window.addEventListener("error", () => {
  if (reloadScheduled) return;
  reloadScheduled = true;
  setTimeout(async () => {
    try { if ((await fetch("/display", { method: "HEAD", cache: "no-store" })).ok) location.reload(); } catch (e) {}
    reloadScheduled = false;
  }, 60000);
});

try { data = JSON.parse(localStorage.getItem(CACHE_KEY)) || data; } catch (e) {}
renderAll();
tickClock();
nextSlide();
poll();
setInterval(poll, POLL_MS);
setInterval(tickClock, 1000);
setInterval(maybeReload, 60000);
setInterval(() => { renderEvents(); renderCalendar(); }, 60000); // roll dates over at midnight
