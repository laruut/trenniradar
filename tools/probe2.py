import re, sys, urllib.request, html
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36"
def get(u):
    req = urllib.request.Request(u, headers={"User-Agent": UA, "Accept-Language": "et"})
    return urllib.request.urlopen(req, timeout=25).read().decode("utf-8", "replace")
for q in sys.argv[1:]:
    if q.startswith("http"):
        b = get(q); print("===== PRODUCT", q, len(b))
        i = b.find("Pakkuja")
        print(b[i:i+6000] if i >= 0 else "no Pakkuja")
        for m in re.finditer(r'<script[^>]+ld\+json[^>]*>(.*?)</script>', b, re.S): print("LD", m.group(1)[:1500])
        continue
    u = "https://www.hinnavaatlus.ee/search/?query=" + q.replace(" ", "+")
    b = get(u); print("===== SEARCH", q)
    seen = set()
    for m in re.finditer(r'href="(?:https://www\.hinnavaatlus\.ee)?(/\d{5,}/[^"#?]+)"', b):
        p = m.group(1)
        if p in seen: continue
        seen.add(p)
        tail = re.sub(r'<[^>]+>', ' ', b[m.end():m.end()+4000]); tail = html.unescape(re.sub(r'\s+', ' ', tail))
        pr = re.search(r'(\d+[.,]\d{2})\s?€', tail)
        print(" ", p, "|", pr.group(1) if pr else "-")
