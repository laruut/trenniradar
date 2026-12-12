import re, json, sys, urllib.request, html
URLS = sys.argv[1:]
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36"
for u in URLS:
    print("=====", u)
    try:
        req = urllib.request.Request(u, headers={"User-Agent": UA, "Accept-Language": "et,en;q=0.8"})
        with urllib.request.urlopen(req, timeout=25) as r:
            b = r.read().decode("utf-8", "replace"); print("status", r.status, "len", len(b))
    except Exception as e:
        print("ERR", e); continue
    for m in re.finditer(r'<script[^>]+ld\+json[^>]*>(.*?)</script>', b, re.S):
        t = m.group(1)
        for k in re.finditer(r'"(price|lowPrice|highPrice|priceCurrency|availability|name)"\s*:\s*"?([^",}]{0,80})', t):
            print("  LD", k.group(1), k.group(2))
    for m in re.finditer(r'<meta[^>]+(?:product:price:amount|og:price:amount|itemprop="price")[^>]*>', b):
        print("  META", m.group(0)[:200])
    for m in re.finditer(r'itemprop="price"[^>]{0,120}', b):
        print("  ITEMPROP", m.group(0)[:160])
    txt = re.sub(r'<[^>]+>', ' ', b); txt = html.unescape(re.sub(r'\s+', ' ', txt))
    for i, m in enumerate(re.finditer(r'.{0,60}\d+[.,]\d{2}\s?€.{0,30}', txt)):
        if i >= 8: break
        print("  TXT", m.group(0))
