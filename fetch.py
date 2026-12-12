#!/usr/bin/env python3
"""Trenniradar: collects public data and writes data/latest.json.

Sources: Open-Meteo forecast and archive (API), Terviseamet weekly report (PDF),
jooks.ee fee tables, shop prices from hinnavaatlus.ee and varuste.net (scraped pages),
curated race list in config.json (official pages checked daily). Runs hourly in GitHub Actions.

  python fetch.py                      live run
  python fetch.py --offline            use fixtures/ (preview, marked as sample)
  python fetch.py --now 2026-12-08T12:00
"""
import datetime as dt
import html as htmlmod
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
FIX = ROOT / "fixtures"
CFG = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
TZ = ZoneInfo(CFG["home"]["tz"])
RULES = CFG["rules"]
OFFLINE = "--offline" in sys.argv
UA = "Trenniradar/1.0 (AI Dads OSINT dashboard; github.com/laruut/trenniradar)"
WD = ["E", "T", "K", "N", "R", "L", "P"]


def now_local():
    if "--now" in sys.argv:
        return dt.datetime.fromisoformat(sys.argv[sys.argv.index("--now") + 1]).replace(tzinfo=TZ)
    return dt.datetime.now(TZ)


NOW = now_local()
TODAY = NOW.date()
SOURCES = {}


def mark(name, kind, ok, note=""):
    SOURCES[name] = {"name": name, "type": kind, "ok": ok, "at": NOW.strftime("%Y-%m-%dT%H:%M"), "note": note}


def http(url, binary=False, timeout=30):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        body = r.read()
        return body if binary else body.decode("utf-8", "replace")


def get_json(url, fixture):
    if OFFLINE:
        return json.loads((FIX / fixture).read_text(encoding="utf-8"))
    return json.loads(http(url))


def load(path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def save(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=1), encoding="utf-8")


def hm(h):
    """10.5 -> '10:30', 9 -> '09:00' (HH:MM)."""
    total = int(round(h * 60))
    return f"{total // 60:02d}:{total % 60:02d}"


def num(x, dec=0):
    """Estonian number: comma decimals, real minus sign."""
    s = f"{abs(x):.{dec}f}".replace(".", ",")
    return ("−" if x < 0 and float(s.replace(",", ".")) != 0 else "") + s


def day_label(d):
    if d == TODAY:
        return "täna"
    if d == TODAY + dt.timedelta(days=1):
        return "homme"
    return f"{WD[d.weekday()]} {d.day}.{d.month:02d}"


# ---------------------------------------------------------------- weather
def weather():
    h = CFG["home"]
    q = {
        "latitude": h["lat"], "longitude": h["lon"], "timezone": h["tz"], "wind_speed_unit": "ms",
        "hourly": "temperature_2m,apparent_temperature,precipitation,wind_speed_10m,is_day,soil_temperature_0cm,relative_humidity_2m",
        "daily": "sunrise,sunset", "past_days": 1, "forecast_days": 8,
    }
    raw = get_json("https://api.open-meteo.com/v1/forecast?" + urllib.parse.urlencode(q), "forecast.json")
    H = raw["hourly"]
    hours = []
    for i, t in enumerate(H["time"]):
        hours.append({
            "t": dt.datetime.fromisoformat(t).replace(tzinfo=TZ),
            "temp": H["temperature_2m"][i], "feels": H["apparent_temperature"][i],
            "rain": H["precipitation"][i] or 0.0, "wind": H["wind_speed_10m"][i],
            "day": bool(H["is_day"][i]), "surf": H["soil_temperature_0cm"][i], "rh": H["relative_humidity_2m"][i],
        })
    # ice: surface at or below threshold and wet in the last few hours (rain, or a thaw then refreeze)
    lb = RULES["ice_wet_lookback_h"]
    for i, x in enumerate(hours):
        prev = hours[max(0, i - lb):i + 1]
        wet = sum(p["rain"] for p in prev) >= 0.1 or (any(p["temp"] > 0 for p in prev) and x["temp"] <= 0 and x["rh"] >= 85)
        x["ice"] = x["surf"] is not None and x["surf"] <= RULES["ice_surface_max_c"] and wet
        x["good"] = (x["day"] and x["rain"] <= RULES["run_rain_max_mm"] and x["feels"] >= RULES["run_feels_min"]
                     and x["wind"] <= RULES["run_wind_max_ms"] and not x["ice"])

    def on(d):
        return [x for x in hours if x["t"].date() == d]

    def windows(day_hours):
        runs, cur = [], []
        for x in day_hours:
            if x["good"]:
                cur.append(x)
            elif cur:
                runs.append(cur); cur = []
        if cur:
            runs.append(cur)
        return runs

    daily = raw["daily"]
    sunset = {dt.date.fromisoformat(daily["time"][i]): dt.datetime.fromisoformat(v) for i, v in enumerate(daily["sunset"])}

    def best_window(d, after=None):
        runs = windows(on(d))
        if after is not None:
            runs = [r for r in runs if r[-1]["t"].hour + 1 > after]
        if not runs:
            return None
        r = max(runs, key=len)
        a = r[0]["t"].hour if after is None else max(r[0]["t"].hour, int(after))
        b = r[-1]["t"].hour + 1
        if d in sunset:
            b = min(b, round(sunset[d].hour + sunset[d].minute / 60, 2))
        return {"from": a, "to": b, "minutes": int(round((b - a) * 60)),
                "feels": round(min(x["feels"] for x in r)), "dry": all(x["rain"] == 0 for x in r)}

    today = best_window(TODAY)
    ahead = best_window(TODAY, after=NOW.hour + NOW.minute / 60)
    yest = best_window(TODAY - dt.timedelta(days=1))

    def ice_day(d, h0=6, h1=23):
        ice = [x for x in on(d) if x["ice"] and h0 <= x["t"].hour <= h1]
        lvl = "kõrge" if len(ice) >= 3 else "keskmine" if ice else "madal"
        return {"level": lvl, "hours": len(ice), "first": ice[0]["t"].hour if ice else None}

    ice_today, ice_yest = ice_day(TODAY), ice_day(TODAY - dt.timedelta(days=1))
    ice_tomorrow_am = ice_day(TODAY + dt.timedelta(days=1), 6, 10)

    # long run: best block of N daylight hours in the next 7 days
    n = RULES["longrun_hours"]
    days = []
    for k in range(0, 7):
        d = TODAY + dt.timedelta(days=k)
        hs = [x for x in on(d) if x["day"] and (k > 0 or x["t"] > NOW)]
        best = None
        for i in range(len(hs) - n + 1):
            blk = hs[i:i + n]
            if blk[-1]["t"] - blk[0]["t"] != dt.timedelta(hours=n - 1):
                continue
            pen = sum(x["rain"] * 8 + max(0, -x["feels"] - 2) * 0.8 + max(0, x["wind"] - 5) * 0.6 + (6 if x["ice"] else 0) for x in blk)
            if best is None or pen < best["pen"]:
                end = blk[-1]["t"].hour + 1
                if d in sunset:
                    end = min(end, round(sunset[d].hour + sunset[d].minute / 60, 2))
                best = {"pen": round(pen, 2), "from": blk[0]["t"].hour, "to": end,
                        "feels": round(sum(x["feels"] for x in blk) / n), "rain": round(sum(x["rain"] for x in blk), 1),
                        "ice": any(x["ice"] for x in blk)}
        days.append({"date": d.isoformat(), "label": day_label(d), **(best or {"pen": None})})
    ranked = sorted([x for x in days if x["pen"] is not None], key=lambda x: x["pen"])
    for x in days:
        p = x["pen"]
        x["score"] = None if p is None else max(0, round(100 - p * 6))

    def daylen(i):
        a = dt.datetime.fromisoformat(daily["sunrise"][i]); b = dt.datetime.fromisoformat(daily["sunset"][i])
        return round((b - a).total_seconds() / 60)
    ti = daily["time"].index(TODAY.isoformat())
    chart = [{"h": x["t"].hour, "feels": x["feels"], "rain": x["rain"], "ice": x["ice"], "good": x["good"]} for x in on(TODAY) if 6 <= x["t"].hour <= 23]
    sr = dt.datetime.fromisoformat(daily["sunrise"][ti]); ss = dt.datetime.fromisoformat(daily["sunset"][ti])
    mark("Open-Meteo prognoos", "API", True)
    return {
        "today": today, "ahead": ahead, "yesterday": yest,
        "ice": ice_today, "ice_yesterday": ice_yest, "ice_tomorrow_am": ice_tomorrow_am,
        "daylight": {"minutes": daylen(ti), "change": daylen(ti) - daylen(ti - 1),
                     "sunrise": sr.hour + sr.minute / 60, "sunset": ss.hour + ss.minute / 60},
        "chart": chart,
        "longrun": {"best": ranked[0] if ranked else None, "second": ranked[1] if len(ranked) > 1 else None, "days": days},
    }


# ---------------------------------------------------------------- race-day climate
def climate():
    cache = load(DATA / "climate.json", {})
    fresh = cache.get("built") and (TODAY - dt.date.fromisoformat(cache["built"])).days < 7
    ids = ["v2"] + [s["id"] + s["date"] for s in CFG["starts"]]
    if fresh and cache.get("ids") == ids and not OFFLINE:
        mark("Open-Meteo arhiiv", "API", True, "vahemälust")
        return cache["starts"]
    years, win = RULES["climate_years"], RULES["climate_window_days"]
    y1 = TODAY.year - 1
    out, failed = [], []
    for s in CFG["starts"]:
        race = dt.date.fromisoformat(s["date"])
        y1 = TODAY.year if race.replace(year=TODAY.year) + dt.timedelta(days=win + 6) < TODAY else TODAY.year - 1  # „mullu“ = viimane toimunud kord
        try:
            D = archive_windows(s, race, y1 - years + 1, y1, win)
        except Exception as e:
            print(e, file=sys.stderr)
            old = next((c for c in cache.get("starts", []) if c["id"] == s["id"]), None)
            if old:
                out.append(old)
            failed.append(s["id"])
            continue
        pick, last = [], None
        for i, t in enumerate(D["time"]):
            d = dt.date.fromisoformat(t)
            try:
                same = race.replace(year=d.year)
            except ValueError:
                continue
            if abs((d - same).days) <= win and D["temperature_2m_max"][i] is not None:
                pick.append(i)
                if d == same and d.year == y1:
                    last = i
        if not pick:
            continue
        mx = [D["temperature_2m_max"][i] for i in pick]; mn = [D["temperature_2m_min"][i] for i in pick]
        pr = [D["precipitation_sum"][i] or 0 for i in pick]; wd = [D["wind_speed_10m_max"][i] or 0 for i in pick]
        c = {"id": s["id"], "tmax": round(sum(mx) / len(mx), 1), "tmin": round(sum(mn) / len(mn), 1),
             "wet_pct": round(100 * sum(1 for p in pr if p >= 1) / len(pr)), "wind": round(sum(wd) / len(wd), 1),
             "years": years, "last": None}
        if last is not None:
            c["last"] = {"year": y1, "tmax": D["temperature_2m_max"][last], "rain": D["precipitation_sum"][last]}
        c["hint"] = gear_hint(s, c)
        out.append(c)
    if failed and len(failed) == len(CFG["starts"]):
        raise RuntimeError("arhiiv ei vastanud")
    if not failed:
        save(DATA / "climate.json", {"built": TODAY.isoformat(), "ids": ids, "starts": out})
    mark("Open-Meteo arhiiv", "API", True, ("osaliselt: " + ", ".join(failed)) if failed else "")
    return out


def archive_windows(s, race, y0, y1, win):
    """Ainult võistluse ümbruse päevad igal aastal: 20 väikest päringut ühe 20-aastase asemel (Open-Meteo kaalub päringuid mahu järgi)."""
    daily = "temperature_2m_max,temperature_2m_min,precipitation_sum,wind_speed_10m_max"
    base = {"latitude": s["lat"], "longitude": s["lon"], "timezone": "auto", "wind_speed_unit": "ms", "daily": daily}
    if OFFLINE:
        q = dict(base, start_date=f"{y0}-01-01", end_date=f"{y1}-12-31")
        return get_json("https://archive-api.open-meteo.com/v1/archive?" + urllib.parse.urlencode(q), f"archive_{s['id']}.json")["daily"]
    out = {k: [] for k in ["time"] + daily.split(",")}
    for y in range(y0, y1 + 1):
        try:
            mid = race.replace(year=y)
        except ValueError:
            continue
        q = dict(base, start_date=(mid - dt.timedelta(days=win)).isoformat(), end_date=(mid + dt.timedelta(days=win)).isoformat())
        url = "https://archive-api.open-meteo.com/v1/archive?" + urllib.parse.urlencode(q)
        D = None
        for attempt in range(3):
            try:
                D = get_json(url, None)["daily"]
                break
            except Exception as e:  # 429 või võrgutõrge: oota ja proovi uuesti, siis jäta see aasta vahele
                print(f"arhiiv {s['id']} {y}: {e}", file=sys.stderr)
                time.sleep(10 * (attempt + 1) if "429" in str(e) else 3)
        if D:
            for k in out:
                out[k].extend(D[k])
        time.sleep(0.3)
    if len(out["time"]) < (y1 - y0 + 1) * (2 * win + 1) // 2:
        raise RuntimeError(f"arhiiv: liiga vähe aastaid ({s['id']})")
    return out


def gear_hint(s, c):
    if s.get("indoor"):
        return "Siseüritus: ilm mõjutab ainult reisi ja soojendust."
    if c["tmax"] < 10:
        return "Külm stardiala: pikad püksid ja kindad soojenduseks."
    if c["wet_pct"] >= 40:
        if s.get("terrain") == "road":
            return "Märg asfalt on tõenäoline: Pegasus sobib, võta vahetusriided."
        return "Märg rada on tõenäoline: Pegasus libiseb, vaja haardega jalatsit."
    if c["tmax"] >= 22:
        return "Soe: joogiplaan ja sool enne starti."
    return "Tavaline jooksuilm: võistlusriided, õhuke kiht stardiks."


# ---------------------------------------------------------------- flu (Terviseamet)
FLU_SEED = {"2025-W43": 57, "2025-W46": 125, "2025-W49": 800, "2026-W01": 1679, "2026-W03": 1570, "2026-W07": 978, "2026-W08": 723}
TA = "https://www.terviseamet.ee"
LIST = TA + "/nakkushaigused/statistika/ulemiste-hingamisteede-viirusnakkused"


def flu():
    hist = load(DATA / "flu.json", {})
    for k, v in FLU_SEED.items():
        hist.setdefault(k, v)
    try:
        if OFFLINE:
            text, url = (FIX / "flu.txt").read_text(encoding="utf-8"), "fixture"
        else:
            url = find_flu_pdf()
            m = re.search(r"(\d{4}) nädal (\d+)", urllib.parse.unquote(url))
            if m:
                age = (TODAY - dt.date.fromisocalendar(int(m.group(1)), int(m.group(2)), 1)).days
                if age > 21:  # hooaja vahel on viimane ülevaade kuude vanune: ära näita seda tänase numbrina
                    mark("Terviseamet nädalaülevaade", "PDF", True, f"uut ülevaadet pole, viimane {m.group(1)} nädal {m.group(2)}")
                    return {"pending": True, "last": f"{m.group(2)}. nädal {m.group(1)}"}
            pdf = http(url, binary=True)
            with tempfile.NamedTemporaryFile(suffix=".pdf") as f:
                f.write(pdf); f.flush()
                text = subprocess.run(["pdftotext", "-q", f.name, "-"], capture_output=True, text=True).stdout
        rep = parse_flu(text)
    except Exception as e:  # keep last good value
        mark("Terviseamet nädalaülevaade", "PDF", False, str(e)[:80])
        prev = load(DATA / "latest.json", {}).get("flu")
        return prev
    key = f"{rep['year']}-W{rep['week']:02d}"
    hist[key] = rep["cases"]
    save(DATA / "flu.json", dict(sorted(hist.items())))
    pk = iso_shift(rep["year"], rep["week"], -1)
    if rep["change"] is None and pk in hist:
        rep["change"] = round(100 * (rep["cases"] / hist[pk] - 1), 1)
    ly = f"{rep['year'] - 1}-W{rep['week']:02d}"
    rep["last_season"] = {"key": ly, "cases": hist.get(ly)}
    ch = rep["change"] or 0
    rep["trend"] = "tõus" if ch >= RULES["flu_rise_pct"] else "langus" if ch <= -10 else "stabiilne"
    rep["series"] = [[k, v] for k, v in sorted(hist.items()) if k <= key][-8:]
    rep["url"] = url
    mark("Terviseamet nädalaülevaade", "PDF", True)
    return rep


def iso_shift(y, w, k):
    d = dt.date.fromisocalendar(y, w, 1) + dt.timedelta(weeks=k)
    iy, iw, _ = d.isocalendar()
    return f"{iy}-W{iw:02d}"


def find_flu_pdf():
    html = http(LIST)
    best = None
    for href in re.findall(r'href="([^"]+\.pdf)"', html):
        name = urllib.parse.unquote(href)
        m = re.search(r"(\d{4}) nädal (\d+)", name)
        if m and "levaade" in name:
            k = (int(m.group(1)), int(m.group(2)))
            if best is None or k > best[0]:
                best = (k, href if href.startswith("http") else TA + href)
    # the list page can lag: also probe this and the last 3 ISO weeks directly
    y, w, _ = TODAY.isocalendar()
    for back in range(0, 4):
        d = dt.date.fromisocalendar(y, w, 1) - dt.timedelta(weeks=back)
        yy, ww, _ = d.isocalendar()
        if best and (yy, ww) <= best[0]:
            break
        for month in {(d + dt.timedelta(days=8)).strftime("%Y-%m"), (d + dt.timedelta(days=1)).strftime("%Y-%m")}:
            for suffix in ("", "_0"):
                u = f"{TA}/sites/default/files/documents/{month}/" + urllib.parse.quote(f"Epiidülevaade {yy} nädal {ww}{suffix}.pdf")
                try:
                    req = urllib.request.Request(u, headers={"User-Agent": UA}, method="HEAD")
                    with urllib.request.urlopen(req, timeout=15) as r:
                        if r.status == 200:
                            return u
                except Exception:
                    pass
    if not best:
        raise RuntimeError("nädalaülevaadet ei leitud")
    return best[1]


def parse_flu(text):
    t = re.sub(r"[ \t\u00a0\u202f]+", " ", text)
    m = re.search(r"(\d{1,2})\.\s*nädalal\s+registreeriti\s+([\d ]+?)\s*gripijuhtu", t)  # 2025/26 vorm
    week = int(m.group(1)) if m else None
    if not m:  # 2026/27 vorm: "Nädala jooksul registreeriti 529 gripijuhtu, mida on 80,0% võrra rohkem ..."
        m = re.search(r"registreeriti\s+([\d ]+?)\s*gripijuhtu", t)
        if not m:
            raise ValueError("gripijuhtude rida puudub")
    cases = int(m.groups()[-1].replace(" ", ""))
    tail = t[m.end():m.end() + 400]
    change = None
    c = re.search(r"(\d+(?:[,.]\d+)?)\s*%\s*võrra\s+(rohkem|vähem)", tail)
    if c:
        v = float(c.group(1).replace(",", "."))
        change = -v if c.group(2) == "vähem" else v
    else:
        c = re.search(r"(juurdekasv|kasvas|suurenes|vähenes|langes)[^%]{0,80}?(\d+(?:[,.]\d+)?)\s*%", tail)
        if c:
            v = float(c.group(2).replace(",", "."))
            change = -v if c.group(1) in ("vähenes", "langes") else v
    per = re.search(r"perioodi:?\s*(\d{2})\.(\d{2})\.(\d{4})", t)
    d = re.search(r"seisuga (\d{2})\.(\d{2})\.(\d{4})", t)
    if per:
        y, w, _ = dt.date(int(per.group(3)), int(per.group(2)), int(per.group(1))).isocalendar()
        week, year = week or w, y
    else:
        year = int(d.group(3)) if d else TODAY.year
        if d and week and week >= 40 and int(d.group(2)) <= 2:
            year -= 1
    if not week:
        raise ValueError("nädal puudub")
    return {"year": year, "week": week, "cases": cases, "change": round(change, 1) if change is not None else None,
            "date": f"{d.group(1)}.{d.group(2)}.{d.group(3)}" if d else None}


# ---------------------------------------------------------------- race entry fees (jooks.ee)
def parse_fees(html):
    """Osalustasude tabel jooks.ee lehelt: kuupäevavahemike lõpud ja eurosummad samas järjekorras."""
    t = htmlmod.unescape(re.sub(r"<[^>]+>", " ", html)).replace("\u00a0", " ")
    t = re.sub(r"\s+", " ", t)
    m = re.search(r"(ENTRY FEES?|PARTICIPATION FEES?|OSAVÕTUTASU|OSALUSTASU)", t, re.I)
    if not m:
        raise ValueError("tasude tabel puudub")
    sec = t[m.end():m.end() + 900]
    stop = re.search(r"(discount|soodus|allahindl)", sec, re.I)
    if stop:
        sec = sec[:stop.start()]
    ends = re.findall(r"\d{1,2}\.\s?\d{1,2}\.?(?:\s?\d{4})?\s*[-–]\s*(\d{1,2})\.\s?(\d{1,2})\.\s?(\d{4})", sec)
    amounts = [int(a or b) for a, b in re.findall(r"(\d{2,3})\s*€|€\s*(\d{2,3})", sec)]
    if not ends or len(amounts) < len(ends):
        raise ValueError(f"tabel ei klapi ({len(ends)} vahemikku, {len(amounts)} summat)")
    return [[f"{y}-{int(mo):02d}-{int(d):02d}", a] for (d, mo, y), a in zip(ends, amounts)]


def fees():
    F = CFG.get("fees")
    if not F:
        return None
    live, parts = 0, []
    for part in F["parts"]:
        tiers = part["tiers"]
        if not OFFLINE:
            try:
                got = parse_fees(http(part["url"]))
                if got and got[-1][0] >= TODAY.isoformat():
                    tiers, live = got, live + 1
            except Exception as e:
                print("tasud", part["id"], e, file=sys.stderr)
        now = next(((d, a) for d, a in tiers if d >= TODAY.isoformat()), None)
        nxt = next(((d, a) for d, a in tiers if now and d > now[0]), None)
        parts.append({"id": part["id"], "label": part["label"], "now": now[1] if now else None,
                      "until": now[0] if now else None, "next": nxt[1] if nxt else None})
    if any(p["now"] is None for p in parts):
        mark("jooks.ee osalustasud", "kraabitud", False, "registreerimine läbi")
        return None
    until = min(p["until"] for p in parts)
    total = sum(p["now"] for p in parts)
    nxt_total = sum(p["next"] if p["until"] == until and p["next"] else p["now"] for p in parts)
    mark("jooks.ee osalustasud", "kraabitud leht", live == len(F["parts"]) or OFFLINE,
         "" if live == len(F["parts"]) else f"{len(F['parts']) - live} lehte vahemälust")
    return {"name": F["name"], "note": F["note"], "total": total, "until": until, "next_total": nxt_total,
            "days_left": (dt.date.fromisoformat(until) - TODAY).days, "parts": parts}


# ---------------------------------------------------------------- training phase
def phase():
    starts = sorted([s for s in CFG["starts"] if not s.get("candidate")], key=lambda s: s["date"])
    last = max(dt.date.fromisoformat(s.get("end", s["date"])) for s in starts)

    goal = next((s for s in starts if s.get("goal")), starts[-1])
    gdate = dt.date.fromisoformat(goal["date"])

    def label(d):
        # Peaeesmärk juhib faase; B-võistlused saavad ainult lühikese kergenduse ja taastumise.
        for s in starts:
            a, b = dt.date.fromisoformat(s["date"]), dt.date.fromisoformat(s.get("end", s["date"]))
            if a <= d <= b:
                return "Start"
            if b < d <= b + dt.timedelta(days=7 if s is goal else 5):
                return "Taastumine"
            if s is not goal and 0 < (a - d).days <= 5:
                return "Kergendus"
        if d > gdate:
            return "Puhkus"
        k = (gdate - d).days
        return "Kergendus" if k <= 14 else "Tipp" if k <= 56 else "Arendus" if k <= 140 else "Baas"

    segs, d = [], TODAY
    while d <= last:
        lb = label(d)
        if segs and segs[-1]["phase"] == lb:
            segs[-1]["to"] = d.isoformat()
        else:
            segs.append({"phase": lb, "from": d.isoformat(), "to": d.isoformat()})
        d += dt.timedelta(days=1)
    cur = segs[0]
    nxt = next((x for x in segs[1:] if x["phase"] != cur["phase"] and x["phase"] in ("Arendus", "Tipp", "Kergendus")
                and (dt.date.fromisoformat(x["to"]) - dt.date.fromisoformat(x["from"])).days > 6), segs[1] if len(segs) > 1 else None)
    ns = next(s for s in starts if dt.date.fromisoformat(s.get("end", s["date"])) >= TODAY)
    days_to = (dt.date.fromisoformat(ns["date"]) - TODAY).days
    g = next((s for s in starts if s.get("goal")), ns)
    gd = (dt.date.fromisoformat(g["date"]) - TODAY).days
    return {
        "goal": {"id": g["id"], "name": g["name"], "date": g["date"], "end": g.get("end"), "days": gd, "weeks": gd // 7,
                 "note": g.get("note"), "approx": g.get("approx", False)},
        "current": cur["phase"], "until": cur["to"],
        "next": nxt and {"phase": nxt["phase"], "from": nxt["from"], "in_days": (dt.date.fromisoformat(nxt["from"]) - TODAY).days},
        "next_start": {"id": ns["id"], "name": ns["name"], "date": ns["date"], "days": days_to, "weeks": days_to // 7},
        "segments": segs,
        "starts": [{"id": s["id"], "name": s["name"], "date": s["date"], "weeks": (dt.date.fromisoformat(s["date"]) - TODAY).days // 7,
                    "days": (dt.date.fromisoformat(s["date"]) - TODAY).days, "place": s["place"], "note": s.get("note"),
                    "candidate": s.get("candidate", False), "approx": s.get("approx", False)} for s in CFG["starts"]],
    }


# ---------------------------------------------------------------- races and gear
MONTHS = [
    ["jan", "veebr", "märts", "apr", "mai", "juuni", "juuli", "aug", "sept", "okt", "nov", "dets"],
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"],
    ["tammi", "helmi", "maalis", "huhti", "touko", "kesä", "heinä", "elo", "syys", "loka", "marras", "joulu"],
    ["jan", "feb", "mars", "apr", "maj", "juni", "juli", "aug", "sep", "okt", "nov", "dec"],
]


def date_on_page(text, iso):
    d = dt.date.fromisoformat(iso)
    t = text.lower()
    pats = [rf"\b0?{d.day}\.\s?0?{d.month}\.(\s?{d.year}|\s?{d.year % 100}\b)?", rf"\b{d.year}-{d.month:02d}-{d.day:02d}\b"]
    for lang in MONTHS:
        m = re.escape(lang[d.month - 1])
        pats += [rf"\b0?{d.day}\.?(\s*[–-]\s*\d{{1,2}}\.?)?\s+{m}", rf"{m}[a-zäöõü]*\.?\s+0?{d.day}\b"]
    return any(re.search(p, t) for p in pats)


def check_event_pages(ev):
    """Korra päevas: kas ürituse ametlik leht vastab ja kas kuupäev on lehel kirjas."""
    st = load(DATA / "event_pages.json", {})
    if st.get("date") != TODAY.isoformat() and not OFFLINE:
        res = {}
        for e in ev:
            if not e.get("url"):
                continue
            try:
                body = http(e["url"], timeout=20)
                text = htmlmod.unescape(re.sub(r"<[^>]+>", " ", body))
                res[e["id"]] = {"ok": True, "seen": date_on_page(text, e["d"])}
            except Exception as ex:
                print(f"üritus {e['id']}: {ex}", file=sys.stderr)
                res[e["id"]] = {"ok": False, "seen": False}
        st = {"date": TODAY.isoformat(), "at": NOW.strftime("%Y-%m-%dT%H:%M"), "res": res}
        save(DATA / "event_pages.json", st)
    res = st.get("res", {})
    for e in ev:
        r = res.get(e["id"])
        if r:
            e["page_ok"] = r["ok"]
            if r["seen"] and e.get("st") == "chk":
                e["st"] = "ok"
    n, ok, seen = len(res), sum(r["ok"] for r in res.values()), sum(r["seen"] for r in res.values())
    SOURCES["Võistluste ametlikud lehed"] = {"name": "Võistluste ametlikud lehed", "type": "kraabitud leht", "ok": ok > 0,
                                             "at": st.get("at", NOW.strftime("%Y-%m-%dT%H:%M")), "note": f"{ok}/{n} lehte vastas, kuupäev leitud {seen}"}


def events():
    ev = [dict(e) for e in CFG["events"] if e.get("e", e["d"]) >= TODAY.isoformat() or e.get("approx")]
    mine = [(dt.date.fromisoformat(e["d"]), dt.date.fromisoformat(e.get("e", e["d"]))) for e in ev if e.get("mine")]
    for e in ev:  # kattuvus arvutatakse praeguste startide pealt, mitte käsitsi
        if not e.get("mine") and e.get("approx") != "kuupäev puudub":
            a, b = dt.date.fromisoformat(e["d"]), dt.date.fromisoformat(e.get("e", e["d"]))
            e["clash"] = any(a <= m1 + dt.timedelta(days=2) and b >= m0 - dt.timedelta(days=2) for m0, m1 in mine)
    check_event_pages(ev)
    alts = [e for e in ev if not e.get("mine")]
    return {"list": ev, "alts": len(alts), "clashes": sum(1 for e in ev if e.get("clash")), "tips": sum(1 for e in ev if e.get("tip"))}


def _eur(x):
    return f"{x:.2f}".replace(".", ",") + " €"


def gear():
    """Hinnad kraabitakse igal käivitusel: hinnavaatlus.ee (odavaim pakkuja) ja varuste.net.
    Kui leht ei vasta, kasutatakse kuni 3 päeva vana vahemälu (märgitud)."""
    sys.path.insert(0, str(ROOT / "tools"))
    import prices
    cache = load(DATA / "gear_cache.json", {})
    cnt = {"hv": [0, 0], "varuste": [0, 0]}
    rows = []
    for g in CFG["gear"]:
        r = {k: v for k, v in g.items() if k != "sources"}
        qty = g.get("qty", 1)
        cands = []
        for s in g.get("sources", []):
            u, kind = s["url"], s["kind"]
            cnt[kind][1] += 1
            try:
                if OFFLINE:
                    raise RuntimeError("offline")
                if kind == "hv":
                    offers = prices.hv_offers(u)
                    if not offers:
                        raise ValueError("pakkumisi pole")
                    c = {"unit": offers[0][1], "shop": offers[0][0], "via": "hinnavaatlus.ee", "next": offers[1][1] if len(offers) > 1 else None, "regular": None, "n": len(offers)}
                else:
                    p, reg, sold = prices.varuste(u)
                    if sold:
                        cnt[kind][0] += 1
                        continue
                    c = {"unit": p, "shop": "Varuste.net", "via": None, "next": None, "regular": reg if reg and reg > p else None, "n": 1}
                cnt[kind][0] += 1
                c.update(url=u, label=s["label"], at=TODAY.isoformat())
                cache[u] = c
            except Exception as e:
                print(f"hind: {u}: {e}", file=sys.stderr)
                c = cache.get(u)
                if not c or (TODAY - dt.date.fromisoformat(c["at"])).days > 3:
                    continue
                c = dict(c, stale=True)
            cands.append(c)
        if cands:
            b = min(cands, key=lambda c: c["unit"])
            r.update(price=round(b["unit"] * qty, 2), shop=b["shop"], url=b["url"], product=b["label"], stale=bool(b.get("stale")),
                     regular=round(b["regular"] * qty, 2) if b.get("regular") else None,
                     alt=round(b["next"] * qty, 2) if b.get("next") else None)
            how = f"{qty} × {_eur(b['unit'])}, " if qty > 1 else ""
            src = f"hinnavaatlus.ee odavaim {b['n']} poest" if b.get("via") else "poe leht"
            r["sub"] = f"{b['label']}, {how}{src}" + (", vahemälust" if b.get("stale") else "") + f". {g.get('sub', '')}".rstrip(". ")
        else:
            r["price"] = None
        rows.append(r)
    save(DATA / "gear_cache.json", cache)
    for name, kind, (ok, n) in (("hinnavaatlus.ee (hinnavõrdlus)", "kraabitud leht", cnt["hv"]), ("varuste.net (pood)", "kraabitud leht", cnt["varuste"])):
        mark(name, kind, ok > 0, "" if ok == n else f"{n - ok}/{n} lehte vahemälust")
    priced = [r for r in rows if r.get("price") is not None and not r.get("skip")]
    hist = {d: v for d, v in load(DATA / "prices.json", {}).items() if d >= "2026-12-12"}  # varasemad olid käsitsi
    hist[TODAY.isoformat()] = {r["id"]: r["price"] for r in priced}
    hist = dict(sorted(hist.items())[-60:])
    save(DATA / "prices.json", hist)
    wk = hist.get((TODAY - dt.timedelta(days=7)).isoformat())
    yd = hist.get((TODAY - dt.timedelta(days=1)).isoformat())
    for r in priced:
        r["week_change"] = round(r["price"] - wk[r["id"]], 2) if wk and r["id"] in wk else None
    total = round(sum(r["price"] for r in priced), 2)
    alt = round(sum(r.get("regular") or r.get("alt") or r["price"] for r in priced), 2)
    sum_of = lambda h: round(sum(h[r["id"]] for r in priced), 2) if h and all(r["id"] in h for r in priced) else None
    return {"rows": rows, "scraped": True, "owned": CFG.get("owned", []), "not_buying": CFG.get("not_buying", []), "basket": total, "basket_regular": alt,
            "basket_yday": sum_of(yd), "basket_week": sum_of(wk), "history_days": len(hist),
            "unpriced": sum(1 for r in rows if r.get("price") is None and not r.get("skip")),
            "ship_missing": sum(1 for r in priced if not r.get("ship_included"))}


# ---------------------------------------------------------------- changes since yesterday
def changes(cur, prev):
    if not prev:
        return []
    out = []
    cf, pf = cur.get("fees") or {}, prev.get("fees") or {}
    if cf and pf and cf.get("total") != pf.get("total"):
        out.append({"cat": "start", "text": f"{cf['name']}: osalustasu {pf['total']} € → {cf['total']} €"})
    elif cf and cf.get("days_left") in (14, 7, 3, 1) and cf["next_total"] > cf["total"]:
        out.append({"cat": "start", "text": f"{cf['name']}: {cf['total']} € veel {cf['days_left']} päeva, siis {cf['next_total']} €"})
    pe = {e["id"]: e for e in prev.get("events", {}).get("list", [])}
    ce = {e["id"]: e for e in cur["events"]["list"]}
    for k, e in ce.items():
        if k not in pe:
            out.append({"cat": "start", "text": f"Uus võistlus kaardil: {e['n']}, {e['d'][8:10]}.{e['d'][5:7]}"})
        else:
            p = pe[k]
            dd = lambda x: f"{x[8:10]}.{x[5:7]}"
            if p.get("d") != e.get("d"):
                out.append({"cat": "start", "text": f"{e['n']}: kuupäev muutus {dd(p.get('d', ''))} → {dd(e['d'])}"})
            elif p.get("st") == "chk" and e.get("st") == "ok":
                out.append({"cat": "start", "text": f"{e['n']}: kuupäev kinnitatud ({dd(e['d'])})"})
            elif p.get("rel") != e.get("rel") and e.get("mine"):
                out.append({"cat": "start", "text": f"{e['n']}: info uuendatud"})
    for k, e in pe.items():
        if k not in ce and e.get("d", "") >= TODAY.isoformat():
            out.append({"cat": "start", "text": f"{e['n']} eemaldati kaardilt"})
    f, pf = cur.get("flu") or {}, prev.get("flu") or {}
    if f.get("week") and (f.get("week"), f.get("year")) != (pf.get("week"), pf.get("year")):
        ch = f.get("change")
        out.append({"cat": "ilm", "text": f"Terviseamet: {f['week']}. nädalal {f['cases']} gripijuhtu" + (f" ({ch:+.0f} %)".replace(".", ",") if ch is not None else "")})
    lr, plr = (cur["weather"]["longrun"] or {}).get("best"), (prev.get("weather", {}).get("longrun") or {}).get("best")
    if lr and plr and lr["date"] != plr["date"]:
        out.append({"cat": "ilm", "text": f"Pika jooksu parim aeg nihkus: {lr['label']} {hm(lr['from'])}–{hm(lr['to'])}"})
    it = cur["weather"]["ice_tomorrow_am"]
    if it["level"] != "madal" and (prev.get("weather", {}).get("ice_tomorrow_am") or {}).get("level") == "madal":
        out.append({"cat": "ilm", "text": "Homme hommikul on kõnniteed libedad"})
    g, pg = cur["gear"], prev.get("gear") or {}
    if pg.get("basket") and pg.get("scraped") and abs(g["basket"] - pg["basket"]) >= 1:  # käsitsi hindadega võrrelda pole aus
        d = g["basket"] - pg["basket"]
        out.append({"cat": "raha", "text": f"Ostukorv {'odavnes' if d < 0 else 'kallines'} {abs(d):.0f} €".replace(".", ",")})
    if cur["phase"]["current"] != (prev.get("phase") or {}).get("current"):
        out.append({"cat": "start", "text": f"Treeningfaas vahetus: {cur['phase']['current']}"})
    return out[:6]


# ---------------------------------------------------------------- hero sentence
def hero(cur):
    w = cur["weather"]
    a, t, ice = w["ahead"], w["today"], w["ice"]
    late_ice = ice["first"] is not None and ice["first"] >= 15
    if a:
        started = a["from"] <= NOW.hour + NOW.minute / 60
        span = f"kuni kell {hm(a['to'])}" if started else f"kell {hm(a['from'])}–{hm(a['to'])}"
        h1 = f"Täna jookse õues {span}" + (", õhtul lindil" if late_ice else "")
        lead = [f"Siis on {'kuiv' if a['dry'] else 'peaaegu kuiv'} ja valge, tuulekülm {num(a['feels'])} °C."]
    elif t:
        h1 = "Tänane jooksuaken on möödas, jookse lindil"
        lead = [f"Õues oli hea joosta vahemikus {hm(t['from'])}–{hm(t['to'])}."]
    else:
        h1 = "Täna jookse lindil"
        lead = ["Valgel ajal pole kuiva ja ohutut tundi."]
    if ice["first"] is not None:
        lead.append("Kõnniteed on terve päeva libedad." if ice.get("hours", 0) >= 17 else f"Kõnniteed lähevad libedaks kell {hm(ice['first'])}.")
    lr = w["longrun"]["best"]
    if lr:
        lead.append(f"Pikaks jooksuks on nädala parim aeg {lr['label']} kell {hm(lr['from'])}–{hm(lr['to'])}.")
    f = cur.get("flu")
    ns = cur["phase"]["next_start"]
    if f and f.get("trend") == "tõus" and ns["days"] <= 21:
        lead.append(f"Gripp on tõusus ja {ns['name']} on {ns['days']} päeva pärast: hoia distantsi.")
    return {"h1": h1, "lead": " ".join(lead)}


# ---------------------------------------------------------------- main
def main():
    DATA.mkdir(exist_ok=True)
    prev_latest = load(DATA / "latest.json", {})
    cur = {"generated": NOW.strftime("%Y-%m-%dT%H:%M"), "sample": OFFLINE}
    try:
        cur["weather"] = weather()
    except Exception as e:
        mark("Open-Meteo prognoos", "API", False, str(e)[:80])
        cur["weather"] = prev_latest.get("weather")
    try:
        cur["climate"] = climate()
    except Exception as e:
        mark("Open-Meteo arhiiv", "API", False, str(e)[:80])
        cur["climate"] = prev_latest.get("climate", [])
    cur["flu"] = flu()
    cur["phase"] = phase()
    cur["events"] = events()
    cur["gear"] = gear()
    cur["fees"] = fees()
    hist_dir = DATA / "history"
    yday = sorted([p for p in hist_dir.glob("*.json") if p.stem < TODAY.isoformat()]) if hist_dir.exists() else []
    base = load(yday[-1], {}) if yday else {}
    cur["changes"] = changes(cur, base)
    cur["changes_base"] = base.get("generated")
    cur["hero"] = hero(cur)
    cur["telegram_channel"] = CFG.get("telegram_channel")
    cur["sources"] = list(SOURCES.values())
    save(DATA / "latest.json", cur)
    save(hist_dir / f"{TODAY.isoformat()}.json", cur)
    alert(cur, prev_latest)
    print(json.dumps({"hero": cur["hero"], "changes": cur["changes"], "sources": cur["sources"]}, ensure_ascii=False, indent=1))


PAGE = "https://laruut.github.io/trenniradar/"
DAYS = ["E", "T", "K", "N", "R", "L", "P"]


def tg_send(msg):
    """Saadab Lauri vestlusesse ja (kui TELEGRAM_CHANNEL on seatud) avalikku kanalisse."""
    tok = os.environ.get("TELEGRAM_BOT_TOKEN")
    chats = [c for c in (os.environ.get("TELEGRAM_CHAT_ID"), os.environ.get("TELEGRAM_CHANNEL")) if c]
    ok = False
    for chat in chats:
        data = urllib.parse.urlencode({"chat_id": chat.strip(), "text": msg, "disable_web_page_preview": "true"}).encode()
        try:
            urllib.request.urlopen(urllib.request.Request(f"https://api.telegram.org/bot{tok}/sendMessage", data=data), timeout=15)
            ok = True
        except Exception as e:
            print("telegram:", chat[:4], e, file=sys.stderr)
    return ok


def digest(cur, new):
    """Hommikune kokkuvõte: tänane otsus, libedus, peaeesmärk ja muutused eilsest."""
    w, ph = cur.get("weather") or {}, cur.get("phase") or {}
    lines = [f"☀️ Trenniradar · {DAYS[TODAY.weekday()]} {TODAY.day:02d}.{TODAY.month:02d}", "", cur["hero"]["h1"], cur["hero"]["lead"]]
    ice = (w.get("ice_tomorrow_am") or {}).get("level")
    if ice and ice != "madal":
        lines.append(f"Homme hommikul libedus: {ice}.")
    g = ph.get("goal")
    if g:
        lines.append(f"{g['name']}: {g['days']} päeva. Faas: {ph.get('current', '')}.")
    fe = cur.get("fees")
    if fe and fe["next_total"] > fe["total"] and fe["days_left"] <= 30:
        lines.append(f"Registreeru: {fe['note']} maksavad {fe['total']} € veel {fe['days_left']} päeva, siis {fe['next_total']} €.")
    if new:
        lines += ["", "Mis muutus eilsest:"] + ["• " + t for t in new]
    return "\n".join(lines + ["", PAGE])


def alert(cur, prev):
    if not os.environ.get("TELEGRAM_BOT_TOKEN") or not os.environ.get("TELEGRAM_CHAT_ID") or OFFLINE:
        return
    state = load(DATA / "state.json", {})
    test = os.environ.get("TELEGRAM_TEST", "").lower() == "true"
    seen = {c["text"] for c in prev.get("changes", [])}
    # hinnad kõiguvad tunni jooksul: need lähevad ainult hommikusse kokkuvõttesse, mitte kohe
    new = [c["text"] for c in cur["changes"] if c["text"] not in seen and c.get("cat") != "raha"]
    due = state.get("digest") != TODAY.isoformat() and NOW.hour >= 5
    if due or test or not prev:
        if tg_send(digest(cur, [c["text"] for c in cur["changes"]] if due else new)):
            state["digest"] = TODAY.isoformat()
    elif new:
        tg_send("Trenniradar\n" + "\n".join("• " + t for t in new) + "\n\n" + PAGE)
    save(DATA / "state.json", state)


if __name__ == "__main__":
    main()
