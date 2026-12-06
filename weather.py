"""Weather and air quality for the screen's header, from Open-Meteo (free, no key; CC BY 4.0, credited on screen).

The air quality is Open-Meteo's model estimate (US AQI), not a measuring station's reading. The server fetches both
every 30 minutes into weather.json; /api/display passes it on with its time, and both the server and the screen
drop it once it is 3 hours old, so a board without internet never shows stale air.
"""
import time
import urllib.parse

import config
import daily

FILE = config.DATA_DIR / "weather.json"
MAX_AGE = 3 * 3600
STATUS = {"error": "", "at": 0}  # for the control panel (Settings, Weather)
FORECAST = "https://api.open-meteo.com/v1/forecast"
AIR = "https://air-quality-api.open-meteo.com/v1/air-quality"


def parse(fc, air):
    """The two answers as {"temp", "code", "max", "min", "aqi"}; aqi None when the air answer is missing or odd."""
    cur, day = fc["current"], fc["daily"]
    out = {"temp": round(float(cur["temperature_2m"])), "code": int(cur["weather_code"]),
           "max": round(float(day["temperature_2m_max"][0])), "min": round(float(day["temperature_2m_min"][0])), "aqi": None}
    try:
        aqi = air["current"]["us_aqi"]
        out["aqi"] = int(aqi) if aqi is not None and 0 <= int(aqi) <= 999 else None
    except (KeyError, TypeError, ValueError):
        pass
    return out


def refresh(lat, lon):
    q = {"latitude": lat, "longitude": lon, "timezone": "auto"}
    try:
        fc = daily.get(FORECAST + "?" + urllib.parse.urlencode({**q, "current": "temperature_2m,weather_code",
                                                                "daily": "temperature_2m_max,temperature_2m_min", "forecast_days": 1}))
        try:
            air = daily.get(AIR + "?" + urllib.parse.urlencode({**q, "current": "us_aqi"}))
        except Exception:
            air = {}
        out = {**parse(fc, air), "at": int(time.time())}
    except Exception as e:
        STATUS["error"] = f"{type(e).__name__}: {e}"[:200]
        return
    daily.write_json(FILE, out)
    STATUS.update(error="", at=out["at"])


def current():
    """The last answer if it is less than 3 hours old, else None."""
    d = daily.read_json(FILE)
    return d if d and 0 <= time.time() - d.get("at", 0) < MAX_AGE else None
