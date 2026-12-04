"use strict";
// Uploads, shared by the control panel (admin.js) and the visual editor (visual.js).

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
