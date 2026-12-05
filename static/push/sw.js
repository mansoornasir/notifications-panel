"use strict";
// Service worker: shows the notices the board sends, even when the page is closed.

self.addEventListener("push", (e) => {
  let d;
  try { d = e.data.json(); } catch (err) { d = { title: "Notice", body: e.data ? e.data.text() : "" }; }
  e.waitUntil(self.registration.showNotification(d.title || "Notice", {
    body: d.body || "", tag: d.tag, icon: "/push/icon", dir: "auto", data: { url: d.url || "/push/" },
  }));
});

self.addEventListener("notificationclick", (e) => {
  e.notification.close();
  e.waitUntil(clients.matchAll({ type: "window", includeUncontrolled: true }).then((wins) => {
    for (const w of wins) if (new URL(w.url).pathname.startsWith("/push/")) return w.focus();
    return clients.openWindow(e.notification.data.url);
  }));
});

// The push service replaced this phone's subscription (Firefox does this): sign up again with the new one.
self.addEventListener("pushsubscriptionchange", (e) => {
  e.waitUntil((async () => {
    const info = await (await fetch("/push/api/info")).json();
    const sub = await self.registration.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: key(info.key) });
    await fetch("/push/api/subscribe", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(sub.toJSON()) });
  })());
});

function key(s) {
  const b = atob(s.replace(/-/g, "+").replace(/_/g, "/") + "=".repeat((4 - (s.length % 4)) % 4));
  return Uint8Array.from(b, (c) => c.charCodeAt(0));
}
