#!/usr/bin/env python3
"""Build labelled contact sheets from scripts/_candidates for visual review."""
from __future__ import annotations

import json
import os
from PIL import Image, ImageDraw, ImageFont

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CAND = os.path.join(ROOT, "scripts", "_candidates")

ORDER = [
    # books
    "books-communication", "books-kaoyan-english", "books-economics", "books-philosophy",
    "books-law", "books-journalism", "books-algorithms",
    # digital
    "digital-headphones", "digital-keyboard", "digital-kindle", "digital-charger",
    "digital-smartband", "digital-earbuds", "digital-camera-fuji", "digital-instant-camera",
    "digital-macbook", "digital-iphone",
    # transport
    "transport-giant-bike", "transport-folding-bike",
    # dorm
    "dorm-desk-lamp", "dorm-humidifier", "dorm-bed-desk", "dorm-storage-set",
    # fashion
    "fashion-down-jacket", "fashion-sneakers", "fashion-backpack", "fashion-clothes-bundle",
    # sports
    "sports-badminton", "sports-dumbbells", "sports-camping",
    # hobbies
    "hobbies-speaker", "hobbies-guitar", "hobbies-vinyl",
    # other
    "other-suitcase", "other-skincare", "digital-online-course",
    # editorial
    "editorial-hero-1", "editorial-hero-2", "editorial-hero-3", "editorial-books-1", "editorial-campus-1",
]


def font(size: int):
    for p in [r"C:\Windows\Fonts\msyh.ttc", r"C:\Windows\Fonts\segoeui.ttf", r"C:\Windows\Fonts\arial.ttf"]:
        try:
            return ImageFont.truetype(p, size)
        except Exception:
            pass
    return ImageFont.load_default()


def main() -> None:
    with open(os.path.join(CAND, "candidates.json"), "r", encoding="utf-8") as f:
        meta = json.load(f)["candidates"]
    avail: dict[str, set[int]] = {}
    for m in meta:
        if m["ok"]:
            avail.setdefault(m["key"], set()).add(m["idx"])
    size = (300, 220)
    label_h = 38
    cols = 4
    per_sheet = 8  # keys per sheet -> 4 images each
    sheets = [ORDER[i:i + per_sheet] for i in range(0, len(ORDER), per_sheet)]
    f1 = font(15)
    f2 = font(18)
    for si, keys in enumerate(sheets):
        rows = len(keys)
        W = cols * size[0] + 20
        H = 56 + rows * (size[1] + label_h + 8)
        sheet = Image.new("RGB", (W, H), "#f4f1ea")
        d = ImageDraw.Draw(sheet)
        d.text((12, 12), f"拾集 RUC candidate sheet {si + 1}/{len(sheets)}  (key -> #1 #2 #3 #4)", fill="#2b2b2b", font=f2)
        for ri, key in enumerate(keys):
            y = 56 + ri * (size[1] + label_h + 8)
            d.text((12, y), key, fill="#7a1f2b", font=f2)
            for ci in range(4):
                x = 12 + ci * size[0]
                yy = y + 26
                imgpath = os.path.join(CAND, f"{key}__{ci + 1}.jpg")
                if ci + 1 in avail.get(key, set()) and os.path.exists(imgpath):
                    try:
                        im = Image.open(imgpath).convert("RGB")
                        im.thumbnail(size)
                        canvas = Image.new("RGB", size, "#ddd8cc")
                        canvas.paste(im, ((size[0] - im.width) // 2, (size[1] - im.height) // 2))
                        sheet.paste(canvas, (x, yy))
                    except Exception:
                        d.rectangle([x, yy, x + size[0] - 2, yy + size[1] - 2], outline="#aa5555")
                else:
                    d.rectangle([x, yy, x + size[0] - 2, yy + size[1] - 2], fill="#3a3a3a")
                    d.text((x + 12, yy + 90), "missing", fill="#ffffff", font=f2)
                d.text((x + 6, yy + size[1] + 2), f"#{ci + 1}", fill="#333333", font=f1)
        out = os.path.join(CAND, f"sheet-{si + 1}.jpg")
        sheet.save(out, quality=78)
        print("wrote", out, sheet.size)


if __name__ == "__main__":
    main()
