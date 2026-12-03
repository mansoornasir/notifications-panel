"use strict";
// Prayer start times, calculated offline (no internet needed).
// Method: University of Islamic Sciences, Karachi (Fajr and Isha at 18 degrees); Asr Hanafi or standard.
// Astronomy follows the public PrayTimes.org algorithm (sun declination and equation of time).

const prayerTimes = (() => {
  const rad = Math.PI / 180;
  const sin = (d) => Math.sin(d * rad), cos = (d) => Math.cos(d * rad), tan = (d) => Math.tan(d * rad);
  const asin = (x) => Math.asin(x) / rad, acos = (x) => Math.acos(x) / rad, atan2 = (y, x) => Math.atan2(y, x) / rad;
  const acot = (x) => Math.atan(1 / x) / rad;
  const fix = (a, b) => { a -= b * Math.floor(a / b); return a < 0 ? a + b : a; };

  function julian(y, m, d) {
    if (m <= 2) { y -= 1; m += 12; }
    const A = Math.floor(y / 100), B = 2 - A + Math.floor(A / 4);
    return Math.floor(365.25 * (y + 4716)) + Math.floor(30.6001 * (m + 1)) + d + B - 1524.5;
  }

  function sun(jd) {
    const D = jd - 2451545.0;
    const g = fix(357.529 + 0.98560028 * D, 360);
    const q = fix(280.459 + 0.98564736 * D, 360);
    const L = fix(q + 1.915 * sin(g) + 0.020 * sin(2 * g), 360);
    const e = 23.439 - 0.00000036 * D;
    const ra = atan2(cos(e) * sin(L), cos(L)) / 15;
    return { decl: asin(sin(e) * sin(L)), eqt: q / 15 - fix(ra, 24) };
  }

  // date: a Date (its local calendar day is used); lat/lon in degrees; asr: "hanafi" | "standard".
  // Returns { fajr, sunrise, zuhr, asr, maghrib, isha } as Date objects in local time (null if not computable).
  return function (date, lat, lon, asr) {
    const y = date.getFullYear(), m = date.getMonth() + 1, d = date.getDate();
    const jd = julian(y, m, d) - lon / (15 * 24);
    const tz = -new Date(y, m - 1, d, 12).getTimezoneOffset() / 60;
    const noon = (t) => fix(12 - sun(jd + t / 24).eqt, 24);
    const angleTime = (angle, t, before) => {
      const decl = sun(jd + t / 24).decl;
      const T = acos((-sin(angle) - sin(decl) * sin(lat)) / (cos(decl) * cos(lat))) / 15;
      return noon(t) + (before ? -T : T);
    };
    const asrTime = (factor, t) => {
      const decl = sun(jd + t / 24).decl;
      return angleTime(-acot(factor + tan(Math.abs(lat - decl))), t);
    };
    const hours = {
      fajr: angleTime(18, 5, true),
      sunrise: angleTime(0.833, 6, true),
      zuhr: noon(12),
      asr: asrTime(asr === "standard" ? 1 : 2, 13),
      maghrib: angleTime(0.833, 18),
      isha: angleTime(18, 18),
    };
    const out = {};
    for (const [k, h] of Object.entries(hours)) {
      const local = h + tz - lon / 15;
      out[k] = isNaN(local) ? null : new Date(y, m - 1, d, 0, Math.round(local * 60));
    }
    return out;
  };
})();

if (typeof module !== "undefined") module.exports = prayerTimes;
