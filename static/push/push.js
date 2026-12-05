"use strict";
// Students' sign-up page for phone notifications. Plain JS, no build step.

const $ = (id) => document.getElementById(id);
let reg = null, info = null;

function key(s) {
  const b = atob(s.replace(/-/g, "+").replace(/_/g, "/") + "=".repeat((4 - (s.length % 4)) % 4));
  return Uint8Array.from(b, (c) => c.charCodeAt(0));
}
const sameKey = (a, b) => a && b && a.byteLength === b.byteLength && new Uint8Array(a).every((v, i) => v === b[i]);

async function post(path, body) {
  const r = await fetch("/push/api/" + path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  const d = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(d.error || "Please try again (" + r.status + ")");
}

function show(on, msg) {
  const b = $("toggle");
  b.disabled = false;
  b.textContent = on ? "Turn off notifications" : "Turn on notifications";
  b.className = on ? "off" : "";
  $("state").textContent = msg || (on ? "Notifications are on for this phone." : "");
  $("state").className = "state" + (on ? " on" : "");
}

async function current() {
  const sub = await reg.pushManager.getSubscription();
  // Signed up with an older key of the board (e.g. after a rebuild): that subscription no longer works.
  if (sub && !sameKey(sub.options.applicationServerKey, key(info.key))) { await sub.unsubscribe(); return null; }
  return sub;
}

async function toggle() {
  $("toggle").disabled = true;
  try {
    let sub = await current();
    if (sub) {
      await post("unsubscribe", { endpoint: sub.endpoint });
      await sub.unsubscribe();
      return show(false, "Notifications are off.");
    }
    if (await Notification.requestPermission() !== "granted") {
      $("blocked").hidden = false;
      return show(false);
    }
    sub = await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: key(info.key) });
    await post("subscribe", sub.toJSON());
    show(true, "Done. Important notices will now appear on this phone.");
  } catch (e) {
    show(!!(await current().catch(() => null)), e.message);
  }
}

async function recent() {
  const box = $("recent");
  try {
    const d = await (await fetch("/push/api/recent", { cache: "no-store" })).json();
    box.replaceChildren(...d.items.map((i) => {
      const el = document.createElement("div");
      el.className = "notice" + (i.priority === "urgent" ? " urgent" : "");
      const h = document.createElement("h3"), p = document.createElement("p"), s = document.createElement("small");
      h.textContent = i.title;
      h.dir = p.dir = "auto";
      p.textContent = [i.event_date && i.event_date.replace("T", " "), i.location, i.body.replace(/\*\*/g, "")].filter(Boolean).join("\n");
      s.textContent = "Sent " + i.sent;
      el.append(h, p, s);
      return el;
    }));
    if (!d.items.length) box.innerHTML = '<p class="hint">Nothing at the moment.</p>';
  } catch (e) {
    box.innerHTML = '<p class="hint">Could not load notices. Check your internet connection.</p>';
  }
}

async function start() {
  recent();
  try { info = await (await fetch("/push/api/info")).json(); } catch (e) { return show(false, "Could not reach the college. Check your internet connection."); }
  $("name").textContent = info.name || "Notices";
  $("subtitle").textContent = info.subtitle || "";
  if (info.logo) { $("logo").src = "/push/icon"; $("logo").hidden = false; }
  document.title = (info.name ? info.name + ": " : "") + "notices on your phone";

  const ios = /iPhone|iPad|iPod/.test(navigator.userAgent) || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
  const standalone = navigator.standalone || matchMedia("(display-mode: standalone)").matches;
  if (!("serviceWorker" in navigator) || !("PushManager" in window) || !("Notification" in window)) {
    $(ios && !standalone ? "ios" : "unsupported").hidden = false;
    return;
  }
  if (Notification.permission === "denied") $("blocked").hidden = false;
  reg = await navigator.serviceWorker.register("/push/sw.js", { scope: "/push/" });
  await navigator.serviceWorker.ready;
  const sub = await current();
  if (sub) await post("subscribe", sub.toJSON()).catch(() => {}); // the board may have dropped it; harmless if known
  show(!!sub);
  $("toggle").onclick = toggle;
}

start();
