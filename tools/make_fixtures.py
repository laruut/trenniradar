#!/usr/bin/env python3
"""Builds sample fixtures in Open-Meteo's response format for offline preview runs.
Everything here is synthetic and the page marks it as sample data."""
import datetime as dt
import json
import math
import random
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FIX = ROOT / "fixtures"
FIX.mkdir(exist_ok=True)
cfg = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
rnd = random.Random(7)

# forecast: 7.12 (past day) to 15.12, Tallinn
start = dt.datetime(2026, 12, 7)
times, temp, feels, rain, wind, isday, surf, rh = [], [], [], [], [], [], [], []
day_base = {7: -3, 8: -2, 9: 1, 10: 2, 11: -1, 12: -4, 13: -6, 14: -5, 15: -2}
day_rain = {7: (14, 18, 0.0), 8: (16, 20, 0.7), 9: (6, 15, 0.9), 10: (10, 13, 0.3), 11: (0, 0, 0), 12: (0, 0, 0), 13: (18, 22, 0.4), 14: (0, 0, 0), 15: (8, 14, 0.5)}
for k in range(9 * 24):
    t = start + dt.timedelta(hours=k)
    d, h = t.day, t.hour
    b = day_base[d]
    tt = b + 2.2 * math.sin((h - 8) / 24 * 2 * math.pi) + (2.6 if d == 8 and 16 <= h <= 20 else 0) + rnd.uniform(-0.3, 0.3)
    w = 3 + 2 * math.sin(h / 5) + (3 if d in (9, 10) else 0)
    r0, r1, amt = day_rain[d]
    r = round(amt * rnd.uniform(0.6, 1.2), 1) if r0 <= h < r1 else 0.0
    times.append(t.strftime("%Y-%m-%dT%H:%M"))
    temp.append(round(tt, 1)); feels.append(round(tt - 2.5 - w * 0.35, 1)); rain.append(r)
    wind.append(round(w, 1)); isday.append(1 if 9 <= h <= 15 else 0)
    surf.append(round(tt - (1.2 if h < 9 or h > 16 else -0.4), 1)); rh.append(92 if r or h > 17 else 80)
days = [(start + dt.timedelta(days=i)).date() for i in range(9)]
daily = {"time": [d.isoformat() for d in days],
         "sunrise": [f"{d.isoformat()}T09:{8 + i // 3:02d}" for i, d in enumerate(days)],
         "sunset": [f"{d.isoformat()}T15:{19 - i // 4:02d}" for i, d in enumerate(days)]}
(FIX / "forecast.json").write_text(json.dumps({"hourly": {"time": times, "temperature_2m": temp, "apparent_temperature": feels,
    "precipitation": rain, "wind_speed_10m": wind, "is_day": isday, "soil_temperature_0cm": surf, "relative_humidity_2m": rh},
    "daily": daily}), encoding="utf-8")

# archive: 20 years of daily values per start (synthetic seasonal curve)
for s in cfg["starts"]:
    t, mx, mn, pr, wd = [], [], [], [], []
    d = dt.date(2006, 1, 1)
    while d <= dt.date(2025, 12, 31):
        doy = d.timetuple().tm_yday
        base = 6 + 14 * math.sin((doy - 110) / 365 * 2 * math.pi) - (s["lat"] - 59) * 0.6
        hi = base + 4 + rnd.uniform(-4, 4)
        t.append(d.isoformat()); mx.append(round(hi, 1)); mn.append(round(hi - 7 - rnd.uniform(0, 3), 1))
        pr.append(round(max(0, rnd.gauss(0.6, 3)), 1)); wd.append(round(4 + rnd.uniform(0, 5), 1))
        d += dt.timedelta(days=1)
    (FIX / f"archive_{s['id']}.json").write_text(json.dumps({"daily": {"time": t, "temperature_2m_max": mx,
        "temperature_2m_min": mn, "precipitation_sum": pr, "wind_speed_10m_max": wd}}), encoding="utf-8")

(FIX / "flu.txt").write_text(
    "Respiratoorsete viirusnakkuste ülevaade (seisuga 08.12.2026)\n"
    "Gripp: Haigestumine\n49. nädalal registreeriti 640 gripijuhtu, neist 51% olid kuni 14-aastased lapsed. "
    "Haigestunute arv kasvas eelmise nädalaga võrreldes 42%.\n", encoding="utf-8")
print("fixtures ok")
