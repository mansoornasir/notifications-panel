"use strict";
// Uploads, shared by the control panel (admin.js) and the visual editor (visual.js).
// Loaded before both, so it also holds the small helpers they share: h(), parseDate() and status().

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

// A date-only value ("2026-12-10") is local midnight, or the end of that day with endOfDay.
function parseDate(s, endOfDay) {
  if (!s) return null;
  if (s.length === 10) s += endOfDay ? "T23:59:59" : "T00:00:00";
  return new Date(s);
}

// live, scheduled, expired, pending or paused: one copy, so the panel and the visual editor agree
function status(i) {
  if (i.status === "pending") return "pending";
  if (i.status === "paused") return "paused";
  const now = new Date();
  const from = parseDate(i.starts_at), until = parseDate(i.ends_at, true);
  if (until && until < now) return "expired";
  // Events and calendar entries stay on the TV all day, even with a time (display.js renderEvents); a timed countdown ends at its time
  const end = i.end_date || i.event_date || "";
  if ((i.kind === "event" || i.kind === "calendar" || i.kind === "countdown") && parseDate(i.kind === "countdown" ? end : end.slice(0, 10), true) < now) return "expired";
  if (from && from > now) return "scheduled";
  return "live";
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
  const c = document.createElement("canvas");
  c.width = Math.round(bmp.width * scale);
  c.height = Math.round(bmp.height * scale);
  c.getContext("2d").drawImage(bmp, 0, 0, c.width, c.height);
  const type = ext === "png" ? "image/png" : ext === "webp" ? "image/webp" : "image/jpeg";
  const blob = await new Promise((res) => c.toBlob(res, type, 0.85));
  // Keep the original if it isn't smaller, or if the browser can't write this format (Safari gives PNG for WebP).
  if (!blob || blob.type !== type || blob.size >= file.size) return file;
  return new File([blob], file.name, { type });
}

// For the "already on the board" warning (server.py same_upload): a picture's 256-bit difference hash, which stays
// nearly the same when the poster is re-sized or re-saved (forwarded on WhatsApp), or a PDF's SHA-256.
// "" when this browser can't make one (no warning then, never an error).
async function fingerprint(file) {
  try {
    const k = kindOf(file);
    if (k === "image") {
      const bmp = await createImageBitmap(file);
      const c = document.createElement("canvas");
      c.width = 136; c.height = 128; // 17 x 16 blocks of 8 x 8 pixels, averaged below
      const g = c.getContext("2d", { willReadFrequently: true });
      g.imageSmoothingQuality = "high";
      g.fillStyle = "#fff";
      g.fillRect(0, 0, 136, 128); // transparent parts count as white
      g.drawImage(bmp, 0, 0, 136, 128);
      const px = g.getImageData(0, 0, 136, 128).data, grey = new Array(17 * 16).fill(0);
      for (let y = 0; y < 128; y++) for (let x = 0; x < 136; x++) {
        const i = (y * 136 + x) * 4;
        grey[(y >> 3) * 17 + (x >> 3)] += px[i] * 299 + px[i + 1] * 587 + px[i + 2] * 114;
      }
      // A bit per pair of neighbouring blocks: is the left one brighter? The mask marks the pairs that differ clearly
      // (by 4 of 255 on average): flat areas flip at random when a picture is re-saved, so they don't count.
      let bits = "", mask = "";
      for (let y = 0; y < 16; y++) for (let x = 0; x < 16; x++) {
        const l = grey[y * 17 + x], r = grey[y * 17 + x + 1];
        bits += l > r ? "1" : "0";
        mask += Math.abs(l - r) > 4 * 1000 * 64 ? "1" : "0";
      }
      const hex = (b) => BigInt("0b" + b).toString(16).padStart(64, "0");
      return "d:" + hex(bits) + hex(mask);
    }
    if (k === "pdf" && window.crypto && crypto.subtle) {
      const h = new Uint8Array(await crypto.subtle.digest("SHA-256", await file.arrayBuffer()));
      return "s:" + [...h].map((x) => x.toString(16).padStart(2, "0")).join("");
    }
  } catch (e) {}
  return "";
}

// Upload one file. With check (a poster or notice image): also its fingerprint, and the items that already have
// the same picture or PDF (not item check.id). Resolves with { files, fp, duplicates }.
async function uploadChecked(file, onProgress, check) {
  const k = kindOf(file);
  if (!k) throw new Error("Allowed: JPG, PNG, WEBP, GIF, PDF, MP4, WEBM");
  const fp = check ? await fingerprint(file) : "";
  if (k === "image") file = await shrink(file);
  if (file.size > LIMITS[k] * 1024 * 1024) throw new Error(`File too large (max ${LIMITS[k]} MB for ${k})`);
  const q = "/api/upload?name=" + encodeURIComponent(file.name) + (fp ? "&fp=" + fp + "&item=" + (check.id || "") : "");
  const r = await send(file, q, onProgress);
  return { files: r.files, fp, duplicates: r.duplicates || [] };
}
async function upload(file, onProgress) {
  return (await uploadChecked(file, onProgress)).files;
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
