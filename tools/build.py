#!/usr/bin/env python3
"""Assembles index.html: shared head + body, with data/latest.json embedded as a fallback seed."""
import json
from pathlib import Path
R = Path(__file__).resolve().parent.parent
head = (R / "tools" / "head.html").read_text(encoding="utf-8")
body = (R / "tools" / "body.html").read_text(encoding="utf-8")
seed = json.dumps(json.loads((R / "data" / "latest.json").read_text(encoding="utf-8")), ensure_ascii=False).replace("</", "<\\/")
(R / "index.html").write_text(head + body.replace("__SEED__", seed), encoding="utf-8")
print("index.html", len(head) + len(body) + len(seed))
