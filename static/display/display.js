"use strict";
// TV display. Keeps showing the last good content if the server cannot be reached.
// URL options: ?screen=<name> shows content for that screen; ?preview=1 is the control panel's live preview;
// ?preview=1&edit=1 is the visual editor's board (/admin/visual.html drives it, nothing runs by itself);
// ?preview=1&watch=1 is the panel's "Show board taps here": it shows the cards tapped at the board.

const POLL_MS = 30000;
const MAX_VIDEO_MS = 10 * 60 * 1000;
const $ = (id) => document.getElementById(id);
const params = new URLSearchParams(location.search);
const SCREEN = /^[a-z0-9][a-z0-9-]{0,29}$/.test(params.get("screen") || "") ? params.get("screen") : "";
const PREVIEW = params.has("preview");
const EDIT = PREVIEW && params.get("edit") === "1";
const WATCH = PREVIEW && params.get("watch") === "1";
const CACHE_KEY = "nb-display-cache" + (SCREEN ? ":" + SCREEN : "");
const ROTATION = ["notice", "media", "gallery", "countdown"];
const GALLERY_SECONDS = 6; // per photo, unless the gallery sets its own

let data = { settings: {}, items: [] };
let serverData = data;
let previewItem = null; // preview mode: the item being edited, shown on its own
let slideIdx = -1;
let slideTimer = null;
let currentKey = null;
let drawnWith = ""; // the settings the slide on screen was drawn with: language or labels changed means draw it again
let tickerText = null;
let tickerTimer = 0;
const TICKER_STATIC_SECONDS = 8; // standing-still updates: how long each message stays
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
    alert: "Important alert", scan: "Scan for details", noEvents: "No upcoming events", noCal: "Nothing scheduled", more: "more", lostFound: "Lost & found", lost: "Lost", found: "Found",
    lfFoundAt: "Found at", lfLostAt: "Last seen", lfCollect: "Collect from", lfContact: "If found, contact",
    counsel: "Counselling hours today", counsel_head: "Meet your teachers",
    noNotices: "No new notices", gallery: "Photo gallery", urgent: "Urgent", now: "Now", today: "Today", tomorrow: "Tomorrow",
    days: "days to go", hours: "hours to go", hour: "hour to go",
    exam: "Exam", holiday: "Holiday", registration: "Registration", event: "Event",
    fajr: "Fajr", zuhr: "Zuhr", jumuah: "Jumu'ah", asr: "Asr", maghrib: "Maghrib", isha: "Isha",
    daily_hadith: "Hadees of the day", daily_quran: "Quran verse of the day", daily_code: "Coding challenge of the day", exams_today: "Today's papers",
    Easy: "Easy", Medium: "Medium", Hard: "Hard",
    lastDate: "Last date", daysLeft: "days left", lastDayToday: "Last day: today", lastDayTomorrow: "Last day: tomorrow",
    forWho: "For", toDo: "What to do", contact: "Contact",
    ct_general: "Notice", ct_scholarship: "Scholarship", ct_internship: "Internship", ct_jobs: "Jobs", ct_training: "Training",
    ct_admission: "Admissions", ct_exam: "Exams", ct_event: "Event",
    cc: "Class changes", cc_cancelled: "Cancelled", cc_room: "Room changed", cc_leave: "Teacher on leave", cc_extra: "Extra class",
    help: "Help & complaints", help_head: "Need help? Talk to us in confidence", help_committee: "Harassment inquiry committee", help_helpline: "Helplines",
    blood: "Blood needed", bloodAt: "Hospital", proud: "Proud of you",
    ramadan: "Ramadan Mubarak", ramadanSoon: "Ramadan begins tomorrow", sehri0: "Sehri ends today", sehri1: "Sehri ends tomorrow",
    iftar0: "Iftar today", iftar1: "Iftar tomorrow",
    air: "Air", aqi0: "Good", aqi1: "Moderate", aqi2: "Unhealthy for some", aqi3: "Unhealthy", aqi4: "Very unhealthy", aqi5: "Hazardous",
    wx_clear: "Clear", wx_partly: "Partly cloudy", wx_cloudy: "Cloudy", wx_fog: "Fog", wx_drizzle: "Drizzle", wx_rain: "Rain", wx_snow: "Snow", wx_storm: "Thunderstorm",
    airHead: "The air is unhealthy today", airTips: ["Wear a mask outdoors", "Avoid sports and running outside", "Asthma? Keep your inhaler with you"],
    heatHead: "Very hot today", heatTips: ["Drink plenty of water", "Stay in the shade", "Avoid the midday sun"],
    maxTemp: "Highest today", wxSource: "Estimate from Open-Meteo",
    hijri: ["Muharram", "Safar", "Rabi al-Awwal", "Rabi al-Thani", "Jumada al-Ula", "Jumada al-Thani", "Rajab", "Sha'ban", "Ramadan", "Shawwal", "Dhu al-Qadah", "Dhu al-Hijjah"],
  },
  ur: {
    events: "آنے والی تقریبات", calendar: "تعلیمی کیلنڈر", updates: "تازہ ترین", prayers: "اوقاتِ نماز",
    alert: "اہم اطلاع", scan: "تفصیلات کے لیے اسکین کریں", noEvents: "کوئی آنے والی تقریب نہیں", noCal: "کچھ شیڈول نہیں", more: "مزید", lostFound: "گمشدہ و یافتہ", lost: "گمشدہ", found: "ملا ہے",
    lfFoundAt: "کہاں ملا", lfLostAt: "کہاں گم ہوا", lfCollect: "یہاں سے لیں", lfContact: "ملے تو رابطہ کریں",
    counsel: "آج کے مشاورتی اوقات", counsel_head: "اپنے اساتذہ سے ملیں",
    noNotices: "کوئی نیا نوٹس نہیں", gallery: "تصویری جھلکیاں", urgent: "فوری", now: "جاری", today: "آج", tomorrow: "کل",
    days: "دن باقی", hours: "گھنٹے باقی", hour: "گھنٹہ باقی",
    exam: "امتحان", holiday: "چھٹی", registration: "رجسٹریشن", event: "تقریب",
    fajr: "فجر", zuhr: "ظہر", jumuah: "جمعہ", asr: "عصر", maghrib: "مغرب", isha: "عشاء",
    daily_hadith: "آج کی حدیث", daily_quran: "آج کی آیت", daily_code: "آج کا کوڈنگ چیلنج", exams_today: "آج کے پرچے",
    Easy: "آسان", Medium: "درمیانہ", Hard: "مشکل",
    lastDate: "آخری تاریخ", daysLeft: "دن باقی", lastDayToday: "آج آخری دن", lastDayTomorrow: "کل آخری دن",
    forWho: "کس کے لیے", toDo: "کیا کریں", contact: "رابطہ",
    ct_general: "اطلاع", ct_scholarship: "اسکالرشپ", ct_internship: "انٹرن شپ", ct_jobs: "ملازمتیں", ct_training: "تربیت",
    ct_admission: "داخلے", ct_exam: "امتحانات", ct_event: "تقریب",
    cc: "کلاسوں میں تبدیلی", cc_cancelled: "منسوخ", cc_room: "کمرہ تبدیل", cc_leave: "استاد رخصت پر", cc_extra: "اضافی کلاس",
    help: "مدد اور شکایات", help_head: "مدد چاہیے؟ رازداری سے بات کریں", help_committee: "ہراسانی کی انکوائری کمیٹی", help_helpline: "ہیلپ لائنز",
    blood: "خون کی ضرورت ہے", bloodAt: "ہسپتال", proud: "ہمیں آپ پر فخر ہے",
    ramadan: "رمضان مبارک", ramadanSoon: "رمضان کل سے شروع", sehri0: "آج سحری کا اختتام", sehri1: "کل سحری کا اختتام",
    iftar0: "آج افطار", iftar1: "کل افطار",
    air: "ہوا", aqi0: "اچھی", aqi1: "معتدل", aqi2: "بعض کے لیے مضر", aqi3: "مضرِ صحت", aqi4: "انتہائی مضر", aqi5: "خطرناک",
    wx_clear: "صاف", wx_partly: "جزوی ابر آلود", wx_cloudy: "ابر آلود", wx_fog: "دھند", wx_drizzle: "بوندا باندی", wx_rain: "بارش", wx_snow: "برف باری", wx_storm: "گرج چمک کے ساتھ بارش",
    airHead: "آج ہوا مضرِ صحت ہے", airTips: ["باہر ماسک پہنیں", "باہر کھیل اور دوڑ سے گریز کریں", "دمہ ہو تو انہیلر ساتھ رکھیں"],
    heatHead: "آج شدید گرمی ہے", heatTips: ["زیادہ پانی پئیں", "سائے میں رہیں", "دوپہر کی دھوپ سے بچیں"],
    maxTemp: "آج زیادہ سے زیادہ", wxSource: "Estimate from Open-Meteo",
    hijri: ["محرم", "صفر", "ربیع الاول", "ربیع الثانی", "جمادی الاول", "جمادی الثانی", "رجب", "شعبان", "رمضان", "شوال", "ذوالقعدہ", "ذوالحجہ"],
  },
};
const HEADINGS = new Set(["events", "calendar", "updates", "prayers", "alert", "scan", "daily_hadith", "daily_quran", "daily_code", "exams_today", "counsel", "counsel_head",
  "cc", "help", "help_head", "help_committee", "help_helpline", "blood", "proud", "ramadan", "airHead", "heatHead",
  "lastDate", "ct_general", "ct_scholarship", "ct_internship", "ct_jobs", "ct_training", "ct_admission", "ct_exam", "ct_event"]);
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
const ymd = (d) => d.toLocaleDateString("en-CA"); // YYYY-MM-DD in local time

// Islamic date of a day: { d, m (1-12), y } by the Umm al-Qura calendar, moved by Settings' correction (hijri_offset)
// to match Pakistan's moon sighting. null when switched off or the browser can't (then nothing Islamic-dated shows).
let hijriFmt;
function hijri(date) {
  if (data.settings.hijri !== "1") return null;
  try {
    const d = new Date(date);
    d.setDate(d.getDate() + (parseInt(data.settings.hijri_offset, 10) || 0));
    hijriFmt = hijriFmt || new Intl.DateTimeFormat("en-u-ca-islamic-umalqura-nu-latn", { day: "numeric", month: "numeric", year: "numeric" });
    // A browser without this calendar quietly falls back to the Gregorian one: September would count as Ramadan
    if (hijriFmt.resolvedOptions().calendar !== "islamic-umalqura") return null;
    const parts = hijriFmt.formatToParts(d);
    const n = (type) => parseInt((parts.find((p) => p.type === type) || {}).value, 10);
    const h = { d: n("day"), m: n("month"), y: n("year") };
    return h.d >= 1 && h.d <= 30 && h.m >= 1 && h.m <= 12 && h.y > 1400 && h.y < 1600 ? h : null;
  } catch (e) { return null; }
}
const hijriText = (h) => (lang() === "ur" ? `${h.d} ${LABELS.ur.hijri[h.m - 1]} ${h.y}ھ` : `${h.d} ${LABELS.en.hijri[h.m - 1]} ${h.y} AH`);

// Weather and air quality (weather.py): only while fresh, by the screen's own clock too (the cache outlives the network)
function wxNow() {
  const w = data.weather, age = w ? nowMs() - w.at * 1000 : -1;
  return data.settings.weather === "1" && w && clockOk() && age > -600000 && age < 3 * 3600000 ? w : null;
}
const aqiBand = (a) => (a <= 50 ? 0 : a <= 100 ? 1 : a <= 150 ? 2 : a <= 200 ? 3 : a <= 300 ? 4 : 5); // US EPA bands
const WX = [[[0], "clear"], [[1, 2], "partly"], [[3], "cloudy"], [[45, 48], "fog"], [[51, 53, 55, 56, 57], "drizzle"],
  [[61, 63, 65, 66, 67, 80, 81, 82], "rain"], [[71, 73, 75, 77, 85, 86], "snow"], [[95, 96, 99], "storm"]]; // WMO weather codes
const wxWord = (code) => { const m = WX.find(([codes]) => codes.includes(code)); return m ? t("wx_" + m[1]) : ""; };
const HEAT_C = 40; // an advice slide from this day's highest temperature up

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

// Size text to fill its box: a short notice grows up to FIT_MAX times, a long one shrinks to fit.
// Sizes inside .text are in em, so its font-size scales them all.
const FIT_MAX = 2;
function fit(box) {
  let scale = FIT_MAX;
  box.style.fontSize = scale + "rem";
  while (box.scrollHeight > box.clientHeight + 2 && scale > 0.45) {
    scale *= 0.92;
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
  if (PREVIEW && previewItem && previewItem.kind === "counsel") return counselSlides();
  if (PREVIEW && previewItem && previewItem.kind === "classchange") return classSlides();
  if (PREVIEW && previewItem && previewItem.kind === "helpline") return helpSlides();
  // An urgent lost & found item (a lost ID card, medicine) also gets a full slide, besides the small box
  const inRotation = (i) => ROTATION.includes(i.kind) || i.kind === "blood" || i.kind === "achievement" || (i.kind === "lostfound" && i.priority === "urgent");
  const first = (i) => (i.priority === "urgent" || i.kind === "blood" ? 0 : 1); // a blood request goes with the urgent notices
  let items = data.items.filter((i) => inRotation(i) && isLive(i) && (i.kind !== "countdown" || countdownLive(i)));
  if (PREVIEW && previewItem && inRotation(previewItem)) items = [previewItem];
  // Emergency event: only the newest pinned item shows, nothing rotates (until its Show until, usually end of day)
  const pinned = items.filter((i) => i.pinned).sort((a, b) => b.id - a.id);
  if (pinned.length) items = [{ ...pinned[0], priority: "urgent" }]; // always red, whatever its saved priority
  items.sort((a, b) => first(a) - first(b) || a.sort - b.sort || a.id - b.id);
  // Exam day: today's papers first, one slide per time slot that has not ended yet; then class changes and air or heat advice
  const slides = PREVIEW && previewItem || pinned.length ? [] : [...examSlides(), ...classSlides(), ...adviceSlides()];
  for (const item of items) {
    if (item.kind === "media" || item.kind === "gallery") { // each PDF page or gallery photo is its own slide
      item.media.forEach((file, page) => slides.push({ item, file, page, key: item.id + ":" + file + ":" + page }));
    } else {
      slides.push({ item, file: null, key: item.id + ":" + item.kind + ":" + (item.media[0] || "") });
    }
  }
  // Counselling hours and the slides of the day (daily.py) after the notices; not in the editor's preview, which shows one item.
  if (!(PREVIEW && previewItem) && !pinned.length) {
    slides.push(...counselSlides(), ...helpSlides(), ...ramadanSlides());
    for (const [k, secs] of [["quran", 20], ["hadith", 20], ["code", 12]]) {
      const d = (data.daily || {})[k];
      if (d) slides.push({ item: { id: "daily-" + k, kind: "daily", daily: k, d, media: [], link: d.link || "",
        duration_s: parseInt(data.settings["daily_" + k + "_s"], 10) || secs }, // seconds set in the panel (Quran and Hadees)
        file: null, key: "daily:" + k + ":" + (d.ref || d.link) });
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

// Exam date sheets (examsheet.py): today's papers not over yet, under a heading per time slot, a row per class with
// its room. At most EXAM_PAPERS papers (and EXAM_PAPERS + 2 lines with the headings) a slide; a busy day goes on to
// more slides. A time slot stays on one slide when it fits; one bigger than a slide is split.
function examSlides() {
  if (!clockOk() || !data.exams) return [];
  const EXAM_PAPERS = Math.min(15, Math.max(4, parseInt(data.settings.exam_papers, 10) || 10)), EXAM_LINES = EXAM_PAPERS + 2;
  const now = new Date(nowMs());
  const day = now.toLocaleDateString("en-CA"), hm = now.toTimeString().slice(0, 5);
  const papers = data.exams.filter((p) => p.date === day && p.end > hm)
    .sort((a, b) => a.start.localeCompare(b.start) || a.end.localeCompare(b.end) || a.class.localeCompare(b.class));
  const slots = [];
  for (const p of papers) {
    const last = slots[slots.length - 1];
    if (last && last[0].start === p.start && last[0].end === p.end) last.push(p); else slots.push([p]);
  }
  const pages = [];
  let page = [], lines = 0;
  for (const slot of slots) {
    for (let i = 0; i < slot.length; i += EXAM_PAPERS) {
      const part = slot.slice(i, i + EXAM_PAPERS);
      if (page.length && (page.length + part.length > EXAM_PAPERS || lines + part.length + 1 > EXAM_LINES)) { pages.push(page); page = []; lines = 0; }
      page.push(...part);
      lines += part.length + 1;
    }
  }
  if (page.length) pages.push(page);
  return pages.map((pg, n) => ({ file: null, key: "exams:" + day + ":" + n + ":" + JSON.stringify(pg.map((p) => [p.start, p.end, p.class, p.paper, p.room, p.title, p.start <= hm])),
    item: { id: "exams-" + n, kind: "exams", papers: pg, media: [], link: "", duration_s: Math.min(40, 12 + pg.length * 2) } }));
}

// Counselling hours (panel: Counselling hours): today's teachers whose time is not over, earliest first,
// up to 8 a slide. slot.d is the weekday as getDay() counts it, 0 = Sunday (server.py clean_slots).
const COUNSEL_ROWS = 8;
function counselSlides() {
  if (!clockOk() && !PREVIEW) return [];
  const now = new Date(nowMs()), hm = now.toTimeString().slice(0, 5);
  const draft = PREVIEW && previewItem && previewItem.kind === "counsel" ? previewItem : null;
  const rows = (draft ? [draft] : data.items.filter((i) => i.kind === "counsel" && isLive(i))).flatMap((i) => (i.slots || [])
    .filter((s) => s.from && s.to && (draft || (s.d === now.getDay() && s.to > hm))).map((s) => ({ i, from: s.from, to: s.to })))
    .sort((a, b) => a.from.localeCompare(b.from) || a.i.title.localeCompare(b.i.title));
  const slides = [];
  for (let n = 0; n < rows.length; n += COUNSEL_ROWS) {
    const page = rows.slice(n, n + COUNSEL_ROWS);
    slides.push({ file: null, key: "counsel:" + now.getDay() + ":" + n + ":" + JSON.stringify(page.map((r) => [r.i.id, r.i.title, r.i.location, r.from, r.to, r.from <= hm])),
      item: { id: "counsel-" + n, kind: "counsel", rows: page, media: [], link: "", duration_s: Math.min(25, 10 + page.length * 2) } });
  }
  return slides;
}

// Class changes (panel: Class changes): today's and tomorrow's, under a heading per department, CC_LINES lines a slide.
const CC_LINES = 10;
function classSlides() {
  if (!clockOk() && !PREVIEW) return [];
  const now = new Date(nowMs()), tmr = new Date(now);
  tmr.setDate(tmr.getDate() + 1);
  const days = [ymd(now), ymd(tmr)];
  const draft = PREVIEW && previewItem && previewItem.kind === "classchange" ? previewItem : null;
  const list = (draft ? [draft] : data.items.filter((i) => i.kind === "classchange" && isLive(i) && days.includes((i.event_date || "").slice(0, 10))))
    .sort((a, b) => (a.event_date || "").localeCompare(b.event_date || "") || (a.location || "").localeCompare(b.location || "") || a.title.localeCompare(b.title));
  return pageRows(list, (i) => i.location || "", CC_LINES).map((pg, n) => ({ file: null,
    key: "cc:" + days[0] + ":" + n + ":" + JSON.stringify(pg.map((i) => [i.id, i.title, i.body, i.location, i.category, i.event_date])),
    item: { id: "cc-" + n, kind: "classchange", rows: pg, tomorrow: days[1], media: [], link: "", duration_s: Math.min(30, 10 + pg.length * 2) } }));
}

// Rows cut into slides of at most `lines` lines, counting a heading line each time the group changes.
function pageRows(rows, group, lines) {
  const out = [];
  let page = [], used = 0;
  for (const r of rows) {
    const cost = page.length && group(r) === group(page[page.length - 1]) ? 1 : 2;
    if (page.length && used + cost > lines) { out.push(page); page = []; used = 0; }
    used += page.length ? cost : 2;
    page.push(r);
  }
  if (page.length) out.push(page);
  return out;
}

// A table with a heading row whenever the group changes (class changes by department, help contacts by committee/helpline)
function groupTable(rows, group, heading, cells) {
  const table = el("table", "x-table");
  let last = null;
  for (const r of rows) {
    if (group(r) !== last) {
      last = group(r);
      if (last || heading(r)) {
        const tr = el("tr", "x-slot"), td = el("td", null, heading(r));
        td.colSpan = 3;
        td.dir = "auto";
        tr.append(td);
        table.append(tr);
      }
    }
    const tr = el("tr");
    tr.append(...cells(r));
    table.append(tr);
  }
  return table;
}

function renderClassChanges(item) {
  const box = el("div", "slide notice daily exams cc tone3");
  const text = el("div", "text");
  text.append(el("span", "d-chip", t("cc")));
  text.append(groupTable(item.rows, (i) => i.location || "", (i) => i.location, (i) => {
    const what = el("td", "x-what");
    what.append(el("span", "tag cc-" + i.category, t("cc_" + i.category)));
    if ((i.event_date || "").slice(0, 10) === item.tomorrow) what.append(el("span", "tag", t("tomorrow")));
    const cls = el("td", "x-class", i.title), note = el("td", "x-paper", i.body);
    cls.dir = note.dir = "auto";
    return [what, cls, note];
  }));
  box.append(text);
  return box;
}

// Help & complaints (panel: Help & complaints): the harassment inquiry committee first (HEC policy: its members'
// contacts must be on notice boards), then helplines. Always in the rotation.
const HELP_LINES = 10;
function helpSlides() {
  const draft = PREVIEW && previewItem && previewItem.kind === "helpline" ? previewItem : null;
  const order = { committee: 0, helpline: 1 };
  const list = (draft ? [draft] : data.items.filter((i) => i.kind === "helpline" && isLive(i)))
    .sort((a, b) => order[a.category] - order[b.category] || a.sort - b.sort || a.id - b.id);
  return pageRows(list, (i) => i.category, HELP_LINES).map((pg, n) => ({ file: null,
    key: "help:" + n + ":" + JSON.stringify(pg.map((i) => [i.id, i.title, i.location, i.body, i.category])),
    item: { id: "help-" + n, kind: "helpline", rows: pg, media: [], link: "", duration_s: Math.min(25, 10 + pg.length * 2) } }));
}

function renderHelp(item) {
  const box = el("div", "slide notice daily exams help tone2");
  const text = el("div", "text");
  text.append(el("span", "d-chip", t("help")), el("h2", null, t("help_head")));
  text.append(groupTable(item.rows, (i) => i.category, (i) => t("help_" + i.category), (i) => {
    const who = el("td", "x-class", i.title), role = el("td", "x-paper", i.location), phone = el("td", "x-room");
    who.dir = role.dir = "auto";
    phone.append(el("bdi", null, i.body));
    return [who, role, phone];
  }));
  box.append(text);
  return box;
}

// Ramadan: the next sehri (ends at the start of Fajr, never the jamaat time) and iftar (Maghrib), each only when
// that day is in Ramadan by the Islamic date. Needs the prayer location, not the prayer times panel.
function ramadanSlides() {
  const s = data.settings, lat = parseFloat(s.prayer_lat), lon = parseFloat(s.prayer_lon);
  if (!isFinite(lat) || !isFinite(lon) || !clockOk() || typeof prayerTimes !== "function") return [];
  const now = new Date(nowMs()), rows = [];
  for (const [k, label] of [["fajr", "sehri"], ["maghrib", "iftar"]]) {
    for (const add of [0, 1]) {
      const day = new Date(now);
      day.setDate(day.getDate() + add);
      day.setHours(12, 0, 0, 0);
      const when = prayerTimes(day, lat, lon, s.prayer_asr)[k];
      if (!when || when <= now) continue;
      const h = hijri(day);
      if (h && h.m === 9) rows.push({ label: label + add, when });
      break;
    }
  }
  if (!rows.length) return [];
  rows.sort((a, b) => a.when - b.when);
  const today = hijri(now);
  const head = today && today.m === 9 ? hijriText(today) : t("ramadanSoon");
  return [{ file: null, key: "ramadan:" + head + ":" + rows.map((r) => r.label + fTime(r.when)).join(","),
    item: { id: "ramadan", kind: "ramadan", head, rows, media: [], link: "", duration_s: 12 } }];
}

function renderRamadan(item) {
  const box = el("div", "slide notice daily ramadan tone1");
  const text = el("div", "text");
  text.append(el("span", "d-chip", t("ramadan")), el("h2", null, item.head));
  const grid = el("div", "rm-times");
  for (const r of item.rows) {
    const cell = el("div", "rm-cell");
    cell.append(el("div", "rm-l", t(r.label)), el("bdi", "rm-t", fTime(r.when)));
    grid.append(cell);
  }
  text.append(grid);
  box.append(text);
  return box;
}

// Air or heat advice: a slide while the air is unhealthy (US AQI above 150) or today reaches HEAT_C.
function adviceSlides() {
  const w = wxNow();
  if (!w) return [];
  const out = [];
  if (w.aqi != null && w.aqi > 150) out.push({ kind: "air", head: "airHead", tips: "airTips", value: `${t("air")} ${w.aqi} · ${t("aqi" + aqiBand(w.aqi))}`, level: aqiBand(w.aqi) });
  if (w.max >= HEAT_C) out.push({ kind: "heat", head: "heatHead", tips: "heatTips", value: `${t("maxTemp")} ${w.max}°C`, level: 5 });
  return out.map((a) => ({ file: null, key: "advice:" + a.kind + ":" + a.value,
    item: { id: "advice-" + a.kind, kind: "advice", a, media: [], link: "", duration_s: 12 } }));
}

function renderAdvice(a) {
  const box = el("div", "slide notice advice urgent");
  const text = el("div", "text");
  text.append(el("span", "badge aqi" + a.level, a.value), el("h2", null, t(a.head)));
  const ul = el("ul", "nc-points");
  for (const tip of LABELS[lang() === "ur" ? "ur" : "en"][a.tips]) ul.append(el("li", null, tip));
  const src = el("p", "nc-src", t("wxSource"));
  src.dir = "ltr";
  text.append(ul, src);
  box.append(text);
  return box;
}

function renderCounsel(rows) {
  const box = el("div", "slide notice daily exams counsel tone4");
  const text = el("div", "text");
  const hm = new Date(nowMs()).toTimeString().slice(0, 5), at = (x) => { const d = startOfToday(); d.setHours(+x.slice(0, 2), +x.slice(3, 5)); return fTime(d); };
  text.append(el("span", "d-chip", t("counsel")), el("h2", null, t("counsel_head")));
  const table = el("table", "x-table");
  for (const r of rows) {
    const tr = el("tr"), time = el("td", "x-time");
    time.append(el("bdi", null, at(r.from) + " – " + at(r.to)));
    if (r.from <= hm && !PREVIEW) time.append(el("span", "tag now", t("now")));
    const who = el("td", "x-teacher", r.i.title), where = el("td", "x-room", r.i.location);
    who.dir = where.dir = "auto";
    tr.append(time, who, where);
    table.append(tr);
  }
  text.append(table);
  box.append(text);
  return box;
}

function renderExams(papers) {
  const box = el("div", "slide notice daily exams tone2");
  const text = el("div", "text");
  const hm = new Date(nowMs()).toTimeString().slice(0, 5), at = (p, x) => fTime(new Date(p.date + "T" + x));
  text.append(el("span", "d-chip", t("exams_today")));
  const table = el("table", "x-table");
  table.dir = "ltr"; // class and paper names are in English
  let slot = "";
  for (const p of papers) {
    if (p.start + "-" + p.end !== slot) { // a heading row for each time slot
      slot = p.start + "-" + p.end;
      const tr = el("tr", "x-slot"), td = el("td");
      td.colSpan = 3;
      td.append(el("bdi", null, at(p, p.start) + " – " + at(p, p.end)));
      if (p.start <= hm) td.append(el("span", "tag now", t("now")));
      tr.append(td);
      table.append(tr);
    }
    const tr = el("tr");
    tr.append(el("td", "x-class", p.class), el("td", "x-paper", p.paper), el("td", "x-room", p.room));
    table.append(tr);
  }
  const lines = table.rows.length;
  if (lines > 12) table.style.fontSize = (1.6 * 12 / lines).toFixed(2) + "em"; // more papers a slide (Exam date sheets setting): smaller rows
  const ref = el("p", "d-ref", [...new Set(papers.map((p) => p.title).filter(Boolean))].join(" · "));
  ref.dir = "ltr";
  text.append(table, ref);
  box.append(text);
  return box;
}

// Hadith or verse: the text exactly as fetched, in the screen's language(s), with its reference. Coding: title,
// difficulty and topics; the QR code (item.link) opens the problem.
function renderDaily(k, d) {
  const box = el("div", "slide notice daily daily-" + k + " tone" + { quran: 1, hadith: 3, code: 4 }[k] + (k === "code" ? " has-qr" : ""));
  const text = el("div", "text");
  text.append(el("span", "d-chip", t("daily_" + k)));
  if (k === "code") {
    text.append(el("h2", null, d.title));
    const meta = el("div", "d-meta");
    meta.append(el("span", "d-level " + d.difficulty.toLowerCase(), t(d.difficulty)), ...d.tags.map((x) => el("span", "d-tag", x)));
    text.append(meta);
  } else {
    if (d.ar) { const ar = el("p", "d-ar", d.ar); ar.dir = "rtl"; ar.lang = "ar"; text.append(ar); }
    // Urdu translation in every display language (easier for the students); English only if Urdu is missing
    // a no-break space keeps an Urdu full stop or comma from wrapping onto a line of its own
    if (d.ur) { const ur = el("p", "d-ur", d.ur.replace(/ ([۔،؟!])/g, "\u00a0$1")); ur.dir = "rtl"; ur.lang = "ur"; text.append(ur); }
    else text.append(el("p", "d-en", d.en));
    const who = k === "quran" ? (d.ur ? "Jalandhry" : "Sahih International") : "";
    const ref = el("p", "d-ref", [d.ref, who].filter(Boolean).join(" · "));
    ref.dir = "ltr";
    text.append(ref);
  }
  box.append(text);
  return box;
}

// Notice cards and posters with key facts (panel: Notice card, poster "Key facts"): item.facts, deadline in event_date.
const hasFacts = (i) => !!(i.facts && (i.facts.type || i.facts.who || (i.facts.points || []).length));

// "Last date Mon 14 Dec · 8 days left". The count only with a trusted clock: a wrong one would say "-300 days".
function deadline(item) {
  if (!item.event_date) return null;
  const d = parseDate(item.event_date.slice(0, 10), false);
  const box = el("div", "dl");
  box.append(el("span", "dl-l", t("lastDate")), el("bdi", "dl-d", fmt({ weekday: "short", day: "numeric", month: "short" }).format(d)));
  if (clockOk()) {
    const days = Math.round((d - startOfToday()) / 86400000);
    if (days >= 0) box.append(el("span", "dl-n" + (days <= 3 ? " soon" : ""),
      days === 0 ? t("lastDayToday") : days === 1 ? t("lastDayTomorrow") : days + " " + t("daysLeft")));
  }
  return box;
}

function factRow(cls, label, value) {
  const p = el("p", cls);
  p.append(el("b", null, t(label)), el("bdi", null, value));
  return p;
}

function points(list) {
  const ul = el("ul", "nc-points");
  for (const x of list) ul.append(inline(el("li"), x));
  return ul;
}

// A letter turned into a card: type, headline, who, up to 3 points, what to do, last date, contact, issued by.
function renderCard(item) {
  const f = item.facts || {};
  const box = el("div", "slide notice ncard tone" + (Math.abs(item.id || 0) % 5) + (item.priority === "urgent" ? " urgent" : "") + (item.link ? " has-qr" : ""));
  const text = el("div", "text");
  const top = el("div", "nc-top");
  top.append(el("span", "nc-type", t("ct_" + (f.type || "general"))));
  if (item.priority === "urgent") top.append(el("span", "badge", t(item.pinned ? "alert" : "urgent")));
  const dl = deadline(item);
  if (dl) top.append(dl);
  text.append(top);
  if (item.title) text.append(el("h2", null, item.title));
  if (f.who) text.append(factRow("nc-who", "forWho", f.who));
  if ((f.points || []).length) text.append(points(f.points));
  if (f.action) text.append(factRow("nc-do", "toDo", f.action));
  if (f.contact) text.append(factRow("nc-contact", "contact", f.contact));
  if (f.source) { const p = el("p", "nc-src", f.source); p.dir = "auto"; text.append(p); }
  box.append(text);
  return box;
}

// A poster full of small text: the poster on the left, its type, last date, key points and QR code large on the right.
function renderPosterFacts(item, file) {
  const f = item.facts || {};
  const box = el("div", "slide media pfacts tone" + (Math.abs(item.id || 0) % 5));
  const img = el("img", "pf-img");
  img.src = mediaUrl(file);
  const side = el("div", "pf-side");
  if (f.type) side.append(el("span", "nc-type", t("ct_" + f.type)));
  if (item.priority === "urgent") side.append(el("span", "badge", t("urgent")));
  if (item.title) side.append(el("h3", null, item.title));
  const dl = deadline(item);
  if (dl) side.append(dl);
  if ((f.points || []).length) side.append(points(f.points));
  if (item.link) side.append(qrBox(item.link));
  box.append(img, side);
  return box;
}

function renderSlide(s) {
  const { item, file } = s;
  let box;
  if (item.kind === "countdown") {
    box = renderCountdown(item);
  } else if (item.kind === "daily") {
    box = renderDaily(item.daily, item.d);
  } else if (item.kind === "exams") {
    box = renderExams(item.papers);
  } else if (item.kind === "counsel") {
    box = renderCounsel(item.rows);
  } else if (item.kind === "classchange") {
    box = renderClassChanges(item);
  } else if (item.kind === "helpline") {
    box = renderHelp(item);
  } else if (item.kind === "ramadan") {
    box = renderRamadan(item);
  } else if (item.kind === "advice") {
    box = renderAdvice(item.a);
  } else if (item.kind === "blood") { // a request for blood donors: red, with the group large
    box = el("div", "slide notice urgent lf-slide blood-slide");
    const text = el("div", "text");
    text.append(el("span", "badge", t("blood")));
    if (item.title) text.append(el("h2", null, item.title));
    for (const [label, value] of [["bloodAt", item.location], ["contact", item.body]]) {
      const row = el("p", "lf-row");
      if (lang() === "ur") row.dir = "rtl"; // Urdu label first, on the right (dir=auto would not see it: el() gives every child its own dir)
      row.append(el("b", null, t(label)), el("bdi", null, value));
      text.append(row);
    }
    const drop = el("div", "blood-drop side"), g = el("bdi", null, item.category.replace("-", "\u2212"));
    g.dir = "ltr";
    drop.append(g);
    box.append(text, drop);
  } else if (item.kind === "achievement") { // "Proud of you": the photo is optional (many students prefer none)
    box = el("div", "slide notice daily proud tone" + (Math.abs(item.id || 0) % 5));
    const text = el("div", "text");
    text.append(el("span", "d-chip", t("proud")), el("h2", null, item.title));
    if (item.location) { const who = el("p", "p-who", item.location); who.dir = "auto"; text.append(who); }
    text.append(richText(item.body));
    box.append(text);
    if (item.media[0]) { const img = el("img", "p-photo side"); img.src = mediaUrl(item.media[0]); box.append(img); }
    else { const ic = el("div", "p-icon side"); ic.append(tapIcon("award")); box.append(ic); }
  } else if (item.kind === "lostfound") { // urgent only: the box's item as a full red slide
    box = el("div", "slide notice urgent lf-slide");
    const text = el("div", "text"), lost = item.category === "lost";
    text.append(el("span", "badge", t("lostFound") + " · " + t(item.category)), el("h2", null, item.title));
    for (const [label, value] of [[lost ? "lfLostAt" : "lfFoundAt", item.location], [lost ? "lfContact" : "lfCollect", item.body]]) {
      if (!value) continue;
      const row = el("p", "lf-row");
      if (lang() === "ur") row.dir = "rtl"; // Urdu label first, on the right (dir=auto would not see it: el() gives every child its own dir)
      row.append(el("b", null, t(label)), el("bdi", null, value));
      text.append(row);
    }
    box.append(text);
    if (item.media[0]) { const img = el("img", "side"); img.src = mediaUrl(item.media[0]); box.append(img); }
    else { const ic = el("div", "lf-icon side " + item.category); ic.append(tapIcon(lost ? "search" : "box")); box.append(ic); }
  } else if (item.kind === "notice" && hasFacts(item)) {
    box = renderCard(item);
  } else if (item.kind === "media" && file && !isVideo(file) && (hasFacts(item) || item.event_date)) {
    box = renderPosterFacts(item, file);
  } else if (item.kind === "notice") {
    box = el("div", "slide notice tone" + (Math.abs(item.id || 0) % 5) + (item.priority === "urgent" ? " urgent" : "") +
      (item.link && !item.media[0] ? " has-qr" : ""));
    const text = el("div", "text");
    if (item.priority === "urgent") text.append(el("span", "badge", t(item.pinned ? "alert" : "urgent")));
    if (item.title) text.append(el("h2", null, item.title));
    if (item.body) text.append(richText(item.body));
    box.append(text);
    if (item.media[0]) {
      const img = el("img", "side");
      img.src = mediaUrl(item.media[0]);
      box.append(img);
    }
  } else if (item.kind === "gallery") {
    // The whole photo over a blurred copy of itself (no black bars), with the event's name and "3 / 24".
    box = el("div", "slide media gallery");
    const bg = el("img", "bg");
    bg.src = mediaUrl(file);
    bg.alt = "";
    const photo = el("img", "photo");
    photo.src = mediaUrl(file);
    box.append(bg, photo, el("span", "g-chip", t("gallery")));
    if (item.priority === "urgent") box.append(el("span", "badge", t("urgent")));
    const cap = el("div", "caption");
    if (item.title) cap.append(el("span", "g-title", item.title));
    cap.append(el("span", "g-count", `${s.page + 1} / ${item.media.length}`));
    box.append(cap);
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
  if (item.link && !box.classList.contains("pfacts")) box.append(qrBox(item.link)); // a poster with facts has it in its side panel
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
    if (currentKey !== "empty" || drawnWith !== JSON.stringify(data.settings)) {
      const e = el("div", "slide empty");
      e.append(el("div", null, t("noNotices")));
      swapIn(stage, e);
      currentKey = "empty";
      drawnWith = JSON.stringify(data.settings);
    }
    renderDots(0, -1);
    slideTimer = setTimeout(nextSlide, 5000);
    return;
  }

  slideIdx = (slideIdx + 1) % slides.length;
  const s = slides[slideIdx];
  renderDots(slides.length, slideIdx);
  const seconds = s.item.duration_s || (s.item.kind === "gallery" ? GALLERY_SECONDS : parseInt(data.settings.slide_seconds, 10) || 10);
  $("dots").style.setProperty("--dur", isVideo(s.file || "") ? "0s" : seconds + "s"); // progress fill (display.css)

  if (s.key === currentKey && drawnWith === JSON.stringify(data.settings) && slides.length === 1 && !isVideo(s.file || "") && s.item.kind !== "countdown") {
    slideTimer = setTimeout(nextSlide, seconds * 1000); // single static slide: no need to re-render
    return;
  }

  let node;
  try { node = renderSlide(s); } catch (e) { // one bad item must not stop the rotation
    slideTimer = setTimeout(nextSlide, 1000);
    return;
  }
  swapIn(stage, node);
  currentKey = s.key;
  drawnWith = JSON.stringify(data.settings);
  const textBox = node.querySelector(".text");
  if (textBox) requestAnimationFrame(() => fit(textBox));

  const video = node.querySelector("video");
  if (video) {
    let done = false;
    // A replaced slide (swapIn marks it "out") must not move on the slide that replaced it, e.g. its play() rejects on pause
    const finish = (delay) => { if (!done && !node.classList.contains("out")) { done = true; clearTimeout(slideTimer); slideTimer = setTimeout(nextSlide, delay); } };
    video.addEventListener("ended", () => finish(0));
    video.addEventListener("error", () => finish(1000));
    video.play().catch(() => finish(1000));
    slideTimer = setTimeout(nextSlide, MAX_VIDEO_MS); // safety net if the video stalls
    // Once the length is known, the safety net is the clip's length plus 15 s: a short clip that hangs doesn't hold the screen 10 minutes
    video.addEventListener("loadedmetadata", () => {
      if (!done && !node.classList.contains("out") && isFinite(video.duration)) {
        clearTimeout(slideTimer);
        slideTimer = setTimeout(nextSlide, Math.min(MAX_VIDEO_MS, video.duration * 1000 + 15000));
      }
    });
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
  // The old slide fades out first (0.3 s, display.css), so the two never show on top of each other
  const wait = old.length && document.documentElement.dataset.motion !== "off" ? 300 : 0;
  setTimeout(() => requestAnimationFrame(() => requestAnimationFrame(() => node.classList.add("in"))), wait);
  setTimeout(() => old.forEach((o) => {
    o.querySelectorAll("video").forEach((v) => { v.pause(); v.removeAttribute("src"); v.load(); }); // free decoder memory
    o.remove();
  }), wait + 100);
}

function renderDots(n, on) {
  const dots = $("dots");
  const max = Math.min(n, 24);
  if (dots.children.length !== max) dots.replaceChildren(...Array.from({ length: max }, () => el("span")));
  [...dots.children].forEach((d, i) => d.classList.remove("on"));
  void dots.offsetWidth; // the same dot again (one slide, or 24+): restart its fill
  if (on >= 0 && dots.children[on % 24]) dots.children[on % 24].classList.add("on");
}

// ---------- sidebar ----------
function dateChip(d) {
  const w = el("div", "when");
  w.append(el("div", "d", fDay(d)), el("div", "m", fMon(d)));
  return w;
}

const listStart = {}; // per sidebar list: the first row shown, to page through rows that don't fit
const LIST_PAGE_SECONDS = 20;

// Show the rows that fit in their box from listStart on, and say how many others there are.
function fitList(ul, head) {
  const rows = [...ul.children];
  const box = ul.closest("section");
  const fit = (start) => {
    rows.forEach((li, k) => (li.hidden = k < start));
    const bottom = box.getBoundingClientRect().bottom - parseFloat(getComputedStyle(box).paddingBottom);
    let last = rows.length - 1;
    for (; last > start && rows[last].getBoundingClientRect().bottom > bottom + 1; last--) rows[last].hidden = true;
    return last;
  };
  let start = listStart[ul.id] < rows.length ? listStart[ul.id] : 0;
  let last = fit(start);
  const p = rows.findIndex((li) => li.classList.contains("preview"));
  if (p >= 0 && (p < start || p > last)) last = fit((start = p)); // the item being edited is always on screen
  listStart[ul.id] = start;
  ul.dataset.last = last;
  const others = rows.length - (last - start + 1);
  head.dataset.more = others ? `+${others} ${t("more")}` : "";
}

// Events and calendar share the sidebar: a short list keeps the room it needs and the other gets the rest.
function fitAside() {
  const lists = [$("events"), $("calendar")];
  const secs = lists.map((ul) => ul.closest("section"));
  lists.forEach((ul) => [...ul.children].forEach((li) => (li.hidden = false)));
  secs.forEach((s) => (s.style.flex = ""));
  if (getComputedStyle(secs[0].parentElement).display === "flex") { // stacked (landscape); portrait puts them side by side
    const room = secs[0].offsetHeight + secs[1].offsetHeight;
    const need = secs.map((s, k) => lists[k].lastElementChild.getBoundingClientRect().bottom - s.getBoundingClientRect().top
      + parseFloat(getComputedStyle(s).paddingBottom));
    const small = need[0] <= need[1] ? 0 : 1;
    if (need[0] + need[1] > room && need[small] < room / 2) secs[small].style.flex = `0 0 ${Math.ceil(need[small])}px`;
  }
  fitList(lists[0], $("h-events"));
  fitList(lists[1], $("h-calendar"));
}

function pageLists() {
  for (const ul of [$("events"), $("calendar")]) {
    const next = +ul.dataset.last + 1;
    listStart[ul.id] = next < ul.children.length ? next : 0;
  }
  fitAside();
}

function renderEvents() {
  $("h-events").textContent = t("events");
  const today = startOfToday();
  const list = data.items
    .filter((i) => i.kind === "event" && isLive(i))
    .map((i) => ({ i, d: parseDate(i.event_date, false) }))
    .filter((x) => x.d && (!clockOk() || x.d >= today || x.i === previewItem))
    .sort((a, b) => a.d - b.d)
    .filter((x, k) => k < 6 || x.i === previewItem); // the item being edited shows even if it is 7th or later
  const ul = $("events");
  $("h-events").dataset.more = "";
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
    .filter((x, k) => k < 6 || x.i === previewItem); // the item being edited shows even if it is 7th or later
  const ul = $("calendar");
  $("h-calendar").dataset.more = "";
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

// Lost & found: a small box at the bottom of the sidebar while there is something, one item at a time.
let lfKey = null, lfTimer = 0;
const LF_SECONDS = 8;
function renderLostFound() {
  // In the order set in the panel; each item stays for its own seconds (empty: LF_SECONDS)
  const items = data.items.filter((i) => i.kind === "lostfound" && isLive(i)).sort((a, b) => (a.sort ?? 1e9) - (b.sort ?? 1e9) || a.id - b.id);
  const box = $("lf-box");
  $("h-lf").textContent = t("lostFound");
  const key = lang() + JSON.stringify(items.map((i) => [i.id, i.title, i.category, i.location, i.body, i.media[0], i.duration_s]));
  box.hidden = !items.length;
  if (key === lfKey) return; // unchanged: keep the rotation going
  lfKey = key;
  clearTimeout(lfTimer);
  const cards = items.map((i) => {
    const c = el("div", "lf-item");
    if (i.media[0]) { const img = document.createElement("img"); img.src = mediaUrl(i.media[0]); img.alt = ""; c.append(img); }
    else { const ic = el("div", "lf-icon " + i.category); ic.append(tapIcon(i.category === "lost" ? "search" : "box")); c.append(ic); } // no photo: a picture of what it is
    const what = el("div", "what");
    const tl = el("div", "t");
    tl.append(el("span", "tag " + i.category, t(i.category)), el("bdi", null, i.title));
    what.append(tl);
    const lost = i.category === "lost";
    for (const [label, value] of [[lost ? "lfLostAt" : "lfFoundAt", i.location], [lost ? "lfContact" : "lfCollect", i.body]]) {
      if (!value) continue;
      const row = el("div", "s lf-row");
      row.append(el("b", null, t(label)), el("bdi", null, value));
      what.append(row);
    }
    c.append(what);
    return c;
  });
  $("lf").replaceChildren(...cards);
  let n = Math.max(0, items.indexOf(previewItem)); // the item being edited shows first
  const show = () => {
    cards.forEach((c, k) => c.classList.toggle("on", k === n));
    $("h-lf").dataset.more = cards.length > 1 ? `${n + 1} / ${cards.length}` : "";
    if (cards.length > 1) lfTimer = setTimeout(() => { n = (n + 1) % cards.length; show(); }, (items[n].duration_s || LF_SECONDS) * 1000);
  };
  if (cards.length) show();
}

// Prayer times for the configured location; a fixed jamaat time replaces the calculated start time.
function renderPrayers() {
  const s = data.settings;
  const lat = parseFloat(s.prayer_lat), lon = parseFloat(s.prayer_lon);
  const box = $("prayers-box");
  box.hidden = !(s.prayers === "1" && isFinite(lat) && isFinite(lon) && clockOk());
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
  const still = data.settings.ticker_style === "static";
  const text = (still ? "static" : "scroll") + "\u0000" + items.map((i) => i.title).join("\u0000");
  if (text === tickerText) return; // unchanged: don't restart the scroll
  tickerText = text;
  $("ticker").hidden = !items.length;
  const track = $("ticker-track");
  track.replaceChildren();
  clearTimeout(tickerTimer);
  track.classList.toggle("static", still);
  items.forEach((i, n) => {
    if (n && !still) track.append(el("span", "sep", "✦"));
    let line = el("span", null, i.title);
    if (still) { // the text in its own box, so a long message can slide inside the line
      line = document.createElement("span");
      line.dir = "auto";
      const txt = document.createElement("span");
      txt.className = "tk-txt";
      txt.textContent = i.title;
      line.append(txt);
    }
    line.dataset.id = i.id;
    track.append(line);
  });
  if (still) {
    // One message at a time, standing still, the next one every few seconds. One too long for the bar
    // slides through at the scrolling speed and stays up longer.
    const lines = [...track.children];
    const show = (n) => {
      const line = lines[n];
      if (!line) return;
      line.classList.remove("long");
      line.classList.add("on");
      const over = line.firstChild.offsetWidth - line.clientWidth;
      let secs = TICKER_STATIC_SECONDS;
      if (over > 0) {
        const remPx = parseFloat(getComputedStyle(document.documentElement).fontSize);
        secs = Math.max(secs, over / (remPx * 9) + 4);
        line.style.setProperty("--shift", (getComputedStyle(line).direction === "rtl" ? over : -over) + "px");
        line.style.setProperty("--slide", secs + "s");
        void line.offsetWidth; // restart the slide when the same message shows again
        line.classList.add("long");
      }
      if (lines.length > 1 || over > 0) tickerTimer = setTimeout(() => {
        line.classList.remove("on", "long");
        show((n + 1) % lines.length);
      }, secs * 1000);
    };
    show(0);
    return;
  }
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
  document.documentElement.dataset.motion = ["lively", "off"].includes(s.motion) ? s.motion : "calm";
}

function renderEmergency() {
  const msg = (data.settings.emergency || "").trim();
  const box = $("emergency");
  const wasHidden = box.hidden;
  $("em-label").textContent = t("alert");
  $("em-text").textContent = msg;
  box.hidden = !msg;
  // Pause only: nextSlide below starts the slide again when the alert clears (playing here every poll restarted ended videos)
  if (msg) $("stage").querySelectorAll("video").forEach((v) => v.pause());
  if (wasHidden !== box.hidden && !msg) nextSlide();
}

// Nightly sleep hours from Settings. Never with an emergency alert, a doubtful clock, or in the preview.
const WEEKDAYS = ["sun", "mon", "tue", "wed", "thu", "fri", "sat"]; // getDay() order

// An Academic calendar holiday covers today (server.py holiday_today applies the same rule)
function holidayToday(d) {
  const day = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
  return data.items.some((i) => i.kind === "calendar" && i.category === "holiday" && isLive(i)
    && i.event_date.slice(0, 10) <= day && day <= (i.end_date || i.event_date).slice(0, 10));
}

// Dark at night, on weekly off days and on calendar holidays (the Pi also switches the HDMI signal off: server.py screen_awake)
function asleep() {
  const s = data.settings;
  if (PREVIEW || (s.emergency || "").trim() || !clockOk()) return false;
  const d = new Date(nowMs());
  if ((s.off_days || "").split(",").includes(WEEKDAYS[d.getDay()])) return true;
  if (s.holiday_off === "1" && holidayToday(d)) return true;
  const from = s.sleep_from, until = s.sleep_until;
  if (!from || !until || from === until) return false;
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
    const h = hijri(now);
    const day = fLong(now) + (h ? hijriText(h) : "");
    if ($("date").dataset.d !== day) {
      $("date").dataset.d = day;
      const hs = h ? el("span", "hijri", " · ") : null; // each date isolated, so Urdu and English parts keep their order
      if (hs) hs.append(el("bdi", null, hijriText(h)));
      $("date").replaceChildren(el("bdi", null, fLong(now)), ...(hs ? [hs] : []));
    }
  }
  renderWeather();
}

function renderWeather() {
  const w = wxNow(), box = $("wx");
  box.hidden = !w;
  if (!w) return;
  const temp = `${w.temp}° ${wxWord(w.code)}`, air = w.aqi == null ? "" : `${t("air")} ${w.aqi} · ${t("aqi" + aqiBand(w.aqi))}`;
  if (box.dataset.v === temp + air) return;
  box.dataset.v = temp + air;
  $("wx-t").textContent = temp;
  $("wx-a").textContent = air;
  $("wx-a").className = w.aqi == null ? "" : "aqi" + aqiBand(w.aqi);
  $("wx-a").hidden = !air;
}

function renderAll() {
  document.documentElement.lang = lang() === "ur" ? "ur" : "en";
  renderHeader();
  renderEvents();
  renderCalendar();
  renderPrayers();
  renderLostFound();
  fitAside();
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
  const old = new Map(data.items.map((i) => [i.id, JSON.stringify(i)]));
  try {
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), 10000);
    const q = new URLSearchParams();
    if (SCREEN) q.set("screen", SCREEN);
    if (PREVIEW) q.set("preview", "1");
    // no-cache: the browser asks every time but gets a short 304 when nothing changed (ETag)
    await syncClock(ctrl.signal);
    const r = await fetch("/api/display?" + q, { cache: "no-cache", signal: ctrl.signal });
    if (!r.ok) throw new Error("HTTP " + r.status);
    serverData = await r.json();
    clearTimeout(timer); // only now: a reply that stalls halfway is cut off too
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
  else showChanged(old);
}

// An item just added or edited in the control panel shows at once, instead of waiting for its turn; a slide that
// was removed, paused or replaced goes away at once.
function showChanged(old) {
  if (!old.size) return; // first load
  const changed = new Set(data.items.filter((i) => old.get(i.id) !== JSON.stringify(i)).map((i) => i.id));
  const slides = buildSlides();
  const i = slides.findIndex((s) => changed.has(s.item.id));
  if (i >= 0) {
    slideIdx = i - 1;
    currentKey = null; // a lone slide keeps its key when edited: draw it again
    nextSlide();
  } else if (currentKey && !slides.some((s) => s.key === currentKey)) {
    nextSlide();
  }
}

// The server answers /api/changes when something was saved (or after 25 s): then fetch the new content at once.
async function watchChanges() {
  let v = "";
  for (;;) {
    try {
      const ctrl = new AbortController();
      const timer = setTimeout(() => ctrl.abort(), 40000);
      const r = await fetch("/api/changes?since=" + encodeURIComponent(v), { cache: "no-store", signal: ctrl.signal });
      if (!r.ok) throw new Error("HTTP " + r.status);
      const next = (await r.json()).v;
      clearTimeout(timer); // after the body: a reply that stalls halfway must not hang here until the 3 AM reload
      if (v && next !== v) await poll();
      v = next;
      await new Promise((res) => setTimeout(res, 1000)); // many saves in a row: at most one fetch a second
    } catch (e) {
      await new Promise((res) => setTimeout(res, 10000)); // server down: the 30 s poll keeps going meanwhile
    }
  }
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
function reloadSoon() {
  if (reloadScheduled || PREVIEW) return;
  reloadScheduled = true;
  setTimeout(async () => {
    try { if ((await fetch("/display", { method: "HEAD", cache: "no-store" })).ok) location.reload(); } catch (e) {}
    reloadScheduled = false;
  }, 60000);
}
window.addEventListener("error", reloadSoon);
window.addEventListener("unhandledrejection", reloadSoon); // an error inside async poll() lands here, not in "error"

// ---------- student card ----------
// A card reader types the card's code followed by Enter, like a keyboard (until there is one: a roll number
// typed on a keyboard). The summary lives only in this overlay, never in localStorage, and is cleared on hide.
let tapKeys = [], tapTimer = 0, tapBusy = false;
// Same card again: tap 2 closes the summary. A tap never removes a student: only staff do, at the desk.
let tapState = "", tapCode = "", tapAt = 0; // tapState: "" | summary | closed
function tapHide() {
  clearTimeout(tapTimer);
  $("tap").hidden = true;
  $("tap").replaceChildren();
  tapState = "";
}
function tapShow(nodes, seconds, state = "") {
  const box = el("div", "tap-card"), body = el("div", "tap-body");
  body.append(...nodes);
  box.append(body);
  $("tap").replaceChildren(box);
  $("tap").hidden = false;
  const fit = box.clientHeight / body.offsetHeight; // the rare very long summary shrinks to fit the notices area
  if (fit < 1) body.style.zoom = fit;
  tapState = state;
  clearTimeout(tapTimer);
  tapTimer = setTimeout(tapHide, seconds * 1000);
}
// Feather icons (MIT), as in the control panel; constant markup only, never text from the CMS.
const TAP_ICONS = {
  good: '<path d="M22 11.08V12a10 10 0 1 1-5.93-9.14"/><path d="M22 4 12 14.01l-3-3"/>',
  watch: '<path d="M10.29 3.86 1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z"/><path d="M12 9v4M12 17h.01"/>',
  bad: '<circle cx="12" cy="12" r="10"/><path d="m15 9-6 6M9 9l6 6"/>',
  none: '<circle cx="12" cy="12" r="10"/><path d="M12 6v6l4 2"/>',
  up: '<path d="m23 6-9.5 9.5-5-5L1 18"/><path d="M17 6h6v6"/>',
  down: '<path d="m23 18-9.5-9.5-5 5L1 6"/><path d="M17 18h6v-6"/>',
  award: '<circle cx="12" cy="8" r="7"/><path d="M8.21 13.89 7 23l5-3 5 3-1.21-9.12"/>',
  book: '<path d="M4 19.5A2.5 2.5 0 0 1 6.5 17H20"/><path d="M6.5 2H20v20H6.5A2.5 2.5 0 0 1 4 19.5v-15A2.5 2.5 0 0 1 6.5 2z"/>',
  card: '<rect x="1" y="4" width="22" height="16" rx="2"/><path d="M1 10h22"/>',
  repeat: '<path d="M1 4v6h6"/><path d="M3.51 15a9 9 0 1 0 2.13-9.36L1 10"/>',
  lock: '<rect x="3" y="11" width="18" height="11" rx="2"/><path d="M7 11V7a5 5 0 0 1 10 0v4"/>',
  calendar: '<rect x="3" y="4" width="18" height="18" rx="2"/><path d="M16 2v4M8 2v4M3 10h18"/>',
  file: '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><path d="M14 2v6h6M16 13H8M16 17H8M10 9H8"/>',
  bell: '<path d="M18 8A6 6 0 0 0 6 8c0 7-3 9-3 9h18s-3-2-3-9"/><path d="M13.73 21a2 2 0 0 1-3.46 0"/>',
  message: '<path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/>',
  chart: '<path d="M18 20V10M12 20V4M6 20v-6"/>',
  search: '<circle cx="11" cy="11" r="8"/><path d="m21 21-4.35-4.35"/>',
  box: '<path d="M21 16V8a2 2 0 0 0-1-1.73l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8a2 2 0 0 0 1 1.73l7 4a2 2 0 0 0 2 0l7-4A2 2 0 0 0 21 16z"/><path d="M3.27 6.96 12 12.01l8.73-5.05M12 22.08V12"/>',
};
function tapIcon(name) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("class", "tap-i");
  svg.setAttribute("aria-hidden", "true");
  svg.innerHTML = TAP_ICONS[name];
  return svg;
}
// Status colours: good (green), watch (amber: close to a limit), bad (red: below it).
function tapRow(label, ic, value, level) {
  const r = el("div", "tap-row" + (level ? " " + level : ""));
  const l = el("span", "tap-label");
  l.append(tapIcon(ic), label);
  r.append(l, el("div", "tap-value", value));
  return r;
}
// Left column: every current course (a student may have eight), or why attendance is missing.
function tapAttendance(list) {
  const col = el("div", "tap-att");
  const h = el("span", "tap-label");
  h.append(tapIcon("chart"), "Attendance");
  col.append(h);
  if (!list) col.append(tapRow("", "watch", "The CMS didn't send it this time.", "bad"));
  for (const a of list || []) {
    const level = a.percent == null ? "none" : a.need ? "bad" : a.percent < 85 || a.absent ? "watch" : "good";
    const c = el("div", "tap-course " + level), txt = el("div");
    const line = el("b");
    if (a.percent == null) line.textContent = "not marked yet";
    // No "can miss N more": the board must not read as permission to skip classes (developer's call, 2026-12-08).
    else line.append(el("em", null, a.percent + "%"), [a.need ? `below 75%: attend the next ${a.need}` : "",
      a.absent ? `absent the last ${a.absent} classes` : ""].filter(Boolean).join(" · "));
    txt.append(el("span", null, a.course), line);
    if (a.percent != null) { // bar with the 75% line on it
      const bar = el("div", "tap-abar"), fill = el("i");
      fill.style.width = Math.min(100, a.percent) + "%";
      bar.append(fill);
      txt.append(bar);
    }
    c.append(tapIcon(level), txt);
    col.append(c);
  }
  return col;
}
function tapSummary(d) {
  const head = el("div", "tap-head");
  head.append(el("div", "tap-name", d.name || d.reg_no), el("div", "tap-reg", d.reg_no));
  const rows = [];
  const add = (...a) => rows.push(tapRow(...a));
  // CGPA, SGPA and degree progress as tiles in one line; the other facts as rows below.
  const tiles = el("div", "tap-tiles");
  const tile = (label, ic, value, small, level) => {
    const t = el("div", "tap-tile" + (level ? " " + level : ""));
    const l = el("span", "tap-label");
    l.append(label, tapIcon(ic));
    t.append(l, el("b", null, value), el("small", null, small));
    tiles.append(t);
    return t;
  };
  // high: 3.5 and up; low: under 2.5; below: under the college minimum (probation)
  const gpa = (v) => (v >= 3.5 ? ["good", "award"] : v < 2.5 ? ["watch", "watch"] : ["", "chart"]);
  const g = d.grades;
  if (g) {
    if (g.cgpa != null) {
      const [lv, ic] = g.probation ? ["bad", "bad"] : gpa(g.cgpa);
      tile("CGPA", ic, g.cgpa.toFixed(2), g.probation ? "below the minimum" : lv === "good" ? "excellent" : lv ? "low" : "overall", lv);
    }
    if (g.sgpa != null) {
      const [lv] = gpa(g.sgpa);
      tile("SGPA", g.trend === "up" || g.trend === "down" ? g.trend : gpa(g.sgpa)[1], g.sgpa.toFixed(2),
        g.term, g.trend === "down" && lv !== "good" ? "watch" : lv);
    }
  }
  if (d.credits) {
    const { earned, total } = d.credits, left = Math.max(0, total - earned);
    const t = tile("Degree", "book", `${earned} / ${total}`, "credit hours" + (left ? ` · ${left} to go` : " · complete"), "deg" + (left ? "" : " good"));
    const bar = el("div", "tap-bar"), fill = el("i");
    fill.style.width = Math.min(100, (100 * earned) / total) + "%";
    bar.append(fill);
    t.append(bar);
  }
  if (tiles.childNodes.length) rows.push(tiles);
  if (g && g.probation) add("Probation", "bad", "Your CGPA is below the minimum. Please see your advisor.", "bad");
  if (d.repeat.length) add("To repeat", "repeat", d.repeat.join(", "), "bad");
  if (d.term_credits) add("This term", "book", `${d.term_credits} credit hours`);
  // Yes or no only: the amount is never shown, and the column does not say whether it is paid.
  const fined = (d.attendance || []).filter((a) => a.fine).map((a) => a.course);
  if (fined.length) add("Fine", "watch", `Attendance fine on record: ${fined.join(", ")}. Check it on the CMS.`, "watch");
  if (d.fee) {
    if (d.fee.clear) add("Fee", "good", "No dues", "good");
    else {
      const days = Math.round((new Date(d.fee.due + "T00:00") - startOfToday()) / 86400000);
      add("Fee", d.fee.overdue ? "bad" : "card", d.fee.overdue ? `Overdue since ${fDayMon(new Date(d.fee.due + "T00:00"))}`
        : `Challan due ${fDayMon(new Date(d.fee.due + "T00:00"))}` + (days === 0 ? " (today)" : ` (${days} day${days === 1 ? "" : "s"})`),
      d.fee.overdue ? "bad" : days <= 3 ? "watch" : "");
    }
  }
  if (d.scholarship) add("Scholarship", "award", d.scholarship + "%", "good");
  if (d.registration) {
    const blocked = /denied|blocked|not allowed/i.test(d.registration);
    add("Registration", blocked ? "lock" : "calendar", d.registration, blocked ? "bad" : "");
  }
  for (const q of d.requests) add("Request", "file", `${q.what}: ${q.status}`, /approv|complet|done/i.test(q.status) ? "good" : /reject|declin/i.test(q.status) ? "bad" : "");
  if (d.notifications) add("CMS", "bell", `${d.notifications} new notification${d.notifications === 1 ? "" : "s"}`);
  for (const n of d.notices || []) {
    const text = [n.title, n.body].filter(Boolean).join(": ");
    add("For you", "message", text.length > 160 ? text.slice(0, 159) + "…" : text, "info");
  }
  const att = d.attendance === null || (d.attendance && d.attendance.length);
  if (!rows.length && !att) rows.push(el("p", "tap-msg", "Nothing needs your attention."));
  const cols = el("div", "tap-cols"), right = el("div", "tap-rows");
  right.append(...rows);
  if (att) cols.append(tapAttendance(d.attendance));
  cols.append(right);
  // A summary can be kept for hours (Card settings), so say how old it is. With a wrong clock the time would mislead.
  const read = d.checked && clockOk() ? `From the CMS at ${fTime(new Date(d.checked * 1000))}. ` : "";
  const foot = el("p", "tap-foot", read + "Tap your card again to close." + (d.watched ? " Staff are viewing this on a computer for testing." : ""));
  return [head, cols, foot];
}
async function tap(code, gap) {
  if (tapBusy) return;
  tapBusy = true;
  // Taps off: the card still goes to the server, in case staff are enrolling with this reader; nothing else shows.
  const on = data.settings.cms_enabled === "1";
  if (on) tapShow([el("p", "tap-msg", "Reading your card…")], 40);
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), 35000); // the server gives up on the CMS well before this
  let nodes, state = "", secs = Math.min(60, Math.max(5, Number(data.settings.cms_seconds) || 15));
  try {
    const r = await fetch("/api/tap", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ code, gap_ms: gap }), cache: "no-store", signal: ctrl.signal });
    const j = await r.json();
    if (r.ok && j.captured) { nodes = [el("p", "tap-msg", "Card read for the office. Carry on at the computer.")]; secs = 5; }
    else if (!on) nodes = null;
    else if (r.ok) { nodes = tapSummary(j); state = "summary"; }
    else { nodes = [el("p", "tap-msg err", j.error || "Something went wrong. Please try again.")]; secs = 7; }
  } catch (e) {
    nodes = on ? [el("p", "tap-msg err", "Something went wrong. Please try again.")] : null;
    secs = 7;
  }
  clearTimeout(timer);
  tapBusy = false;
  if (nodes) tapShow(nodes, secs, state);
}
function onCard(code, gap) {
  const now = Date.now(), same = code.toUpperCase() === tapCode.toUpperCase(), since = now - tapAt;
  tapAt = now;
  // shortcut: 1 s guess; some readers repeat a card left on them. The board's reader gave no repeat reads for a
  // card left lying on it (2026-12-08), but the interval of repeats while a card is held was not timed.
  if (same && since < 1000) return;
  tapCode = code;
  if (same && tapState === "summary") {
    tapHide();
    tapState = "closed";
  } else tap(code, gap);
}
if (!PREVIEW) {
  addEventListener("keydown", (e) => {
    if (asleep()) return; // screen dark: nobody would see the answer (taps off: see tap())
    const now = e.timeStamp; // when the key arrived, not when this handler ran: a busy page must not look like slow typing
    // Keys up to 10 s apart join one code, for typing a roll number by hand.
    if (tapKeys.length && now - tapKeys[tapKeys.length - 1][1] > 10000) tapKeys = [];
    if (e.key === "Enter") {
      const keys = tapKeys, ms = Number(data.settings.cms_reader_ms) || 80;
      tapKeys = [];
      // A reader types the whole number in one burst. Keep only that burst (8 keys or more: a card number),
      // so a stray key pressed a few seconds earlier is not glued to the front of it.
      let i = keys.length, t = now;
      while (i > 0 && t - keys[i - 1][1] <= ms) t = keys[--i][1];
      const start = keys.length - i >= 8 ? i : 0;
      let gap = keys.length ? now - keys[keys.length - 1][1] : 0; // the longest pause, sent so the server can tell
      for (let j = start + 1; j < keys.length; j++) gap = Math.max(gap, keys[j][1] - keys[j - 1][1]);
      const code = keys.slice(start).map((k) => k[0]).join("").trim();
      if (code.length >= 3) onCard(code, Math.round(gap));
    } else if (e.key === "Escape") {
      tapKeys = [];
      tapHide();
    } else if (e.key.length === 1 && tapKeys.length < 40) tapKeys.push([e.key, now]);
  });
}

// Show board taps here (control panel): ask every second for the newest tap at the board and show it the same way.
if (WATCH) {
  let seq = -1; // -1: start from now, not with a tap from before
  (async function watchTaps() {
    try {
      const r = await fetch("/api/cms/watch?after=" + seq, { cache: "no-store" });
      const j = await r.json();
      if (r.ok) {
        if (j.result && j.status === 200) tapShow(tapSummary(j.result), Math.min(60, Math.max(5, Number(data.settings.cms_seconds) || 15)), "summary");
        else if (j.result) tapShow([el("p", "tap-msg err", j.result.error || "Something went wrong.")], 7);
        seq = j.seq;
      }
    } catch (e) { /* the board is restarting: try again */ }
    setTimeout(watchTaps, 1000);
  })();
}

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
try { renderAll(); } catch (e) {} // bad cached data must not stop poll() below from replacing it
tickClock();
setInterval(tickClock, 1000);
if (!EDIT) { // the visual editor supplies the content and picks the slide itself
  nextSlide();
  poll();
  setInterval(poll, POLL_MS);
  watchChanges();
  setInterval(maybeReload, 60000);
  // Row heights change once the fonts arrive and when the window resizes: fit the lists again
  document.fonts.ready.then(fitAside);
  addEventListener("resize", fitAside);
  setInterval(() => { renderEvents(); renderCalendar(); renderPrayers(); fitAside(); }, 60000); // roll dates over at midnight
  setInterval(pageLists, LIST_PAGE_SECONDS * 1000);
}
