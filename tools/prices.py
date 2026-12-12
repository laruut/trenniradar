"""Poodide hinnad automaatselt: hinnavaatlus.ee (hinnavõrdlus) ja varuste.net (pood).

hv_offers(url)  -> [(pood, hind, rida)] hinnavaatluse tootelehelt, odavaim ees
varuste(url)    -> (hind, tavahind) varuste.net tootelehelt
"""
import html as htmlmod
import re
import sys
import urllib.request

UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36 Trenniradar"


def _get(url, timeout=25):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "et,en;q=0.8"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")


def _txt(s):
    return htmlmod.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", s))).strip()


def _num(s):
    return float(s.replace(" ", "").replace(" ", "").replace(",", "."))


def hv_offers(url, body=None):
    b = body if body is not None else _get(url)
    out = []
    for row in re.split(r'<tr class="offer', b)[1:]:
        row = row.split("</tr>")[0]
        name = re.search(r'class="name subtitle-main[^"]*">([^<]+)<', row)
        t = _txt("<x " + row)
        pr = re.search(r"(\d[\d\s ]*[.,]\d{2})\s?€", t)
        if name and pr:
            out.append((htmlmod.unescape(name.group(1)).strip(), _num(pr.group(1)), t[:160]))
    return sorted(out, key=lambda o: o[1])


def varuste(url, body=None):
    b = body if body is not None else _get(url)
    m = re.search(r'itemprop="price" content="([\d.]+)"', b)
    if not m:
        raise ValueError("varuste: hind puudub")
    t = _txt(b)
    reg = re.search(r"(?:Tavahind|Normal price)\s+(\d[\d\s]*[.,]\d{2})\s?€", t)
    sold = bool(re.search(r"Välja müüdud|Not available|Ei ole saadaval", t[:20000]))
    return float(m.group(1)), (_num(reg.group(1)) if reg else None), sold


if __name__ == "__main__":
    for u in sys.argv[1:]:
        try:
            if "hinnavaatlus" in u:
                print("==", u)
                for o in hv_offers(u)[:8]:
                    print("   ", o)
            else:
                print("==", u, varuste(u))
        except Exception as e:
            print("== ERR", u, e)
