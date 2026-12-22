#!/usr/bin/env python3
"""Finalise the curated seed image set.

Reads the reviewed candidates from scripts/_candidates, crops/resizes/compresses them
and writes the final files to public/images/items and public/images/editorial.
Also writes scripts/_candidates/final_manifest.json with source + licence metadata.

Run:  python scripts/finalize_assets.py
"""
from __future__ import annotations

import json
import os
import shutil
import urllib.request
from PIL import Image, ImageOps

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CAND = os.path.join(ROOT, "scripts", "_candidates")
ITEMS_DIR = os.path.join(ROOT, "public", "images", "items")
EDIT_DIR = os.path.join(ROOT, "public", "images", "editorial")
UA = "ShijiRUC-CourseProject/1.0 (student course project; seed asset curation)"

# output file -> (candidate file, candidate key, candidate index)
ITEMS: dict[str, tuple[str, str, int]] = {
    "books-communication.jpg": ("books-communication__2.jpg", "books-communication", 2),
    "books-kaoyan-english.jpg": ("books-kaoyan-english__1.jpg", "books-kaoyan-english", 1),
    "books-economics.jpg": ("books-economics__1.jpg", "books-economics", 1),
    "books-philosophy.jpg": ("books-philosophy__2.jpg", "books-philosophy", 2),
    "books-law.jpg": ("books-law__1.jpg", "books-law", 1),
    "books-journalism.jpg": ("books-journalism__2.jpg", "books-journalism", 2),
    "books-algorithms.jpg": ("books-algorithms__1.jpg", "books-algorithms", 1),
    "digital-headphones-sony.jpg": ("digital-headphones__1.jpg", "digital-headphones", 1),
    "digital-keyboard-mxkeys.jpg": ("digital-keyboard__1.jpg", "digital-keyboard", 1),
    "digital-kindle.jpg": ("gap-digital-kindle-1.jpg", "digital-kindle", 1),
    "digital-charger-anker.jpg": ("digital-charger__1.jpg", "digital-charger", 1),
    "digital-smartband.jpg": ("digital-smartband__1.jpg", "digital-smartband", 1),
    "digital-earbuds-airpods.jpg": ("digital-earbuds__1.jpg", "digital-earbuds", 1),
    "digital-camera-fuji.jpg": ("digital-camera-fuji__3.jpg", "digital-camera-fuji", 3),
    "digital-instant-camera.jpg": ("digital-instant-camera__1.jpg", "digital-instant-camera", 1),
    "digital-macbook.jpg": ("digital-macbook__2.jpg", "digital-macbook", 2),
    "digital-iphone.jpg": ("digital-iphone__1.jpg", "digital-iphone", 1),
    "transport-giant-bike.jpg": ("transport-giant-bike__2.jpg", "transport-giant-bike", 2),
    "transport-folding-bike.jpg": ("gap-transport-folding-bike-0.jpg", "transport-folding-bike", 0),
    "dorm-desk-lamp.jpg": ("dorm-desk-lamp__1.jpg", "dorm-desk-lamp", 1),
    "dorm-humidifier.jpg": ("gap-dorm-humidifier-9.jpg", "dorm-humidifier", 9),
    "dorm-bed-desk.jpg": ("dorm-bed-desk__3.jpg", "dorm-bed-desk", 3),
    "dorm-wardrobe.jpg": ("dorm-storage-set__4.jpg", "dorm-storage-set", 4),
    "fashion-down-jacket.jpg": ("fashion-down-jacket__4.jpg", "fashion-down-jacket", 4),
    "fashion-sneakers.jpg": ("fashion-sneakers__2.jpg", "fashion-sneakers", 2),
    "fashion-backpack.jpg": ("fashion-backpack__3.jpg", "fashion-backpack", 3),
    "fashion-clothes-bundle.jpg": ("fashion-clothes-bundle__3.jpg", "fashion-clothes-bundle", 3),
    "sports-badminton.jpg": ("sports-badminton__4.jpg", "sports-badminton", 4),
    "sports-dumbbells.jpg": ("sports-dumbbells__3.jpg", "sports-dumbbells", 3),
    "sports-camping.jpg": ("sports-camping__2.jpg", "sports-camping", 2),
    "hobbies-speaker.jpg": ("hobbies-speaker__1.jpg", "hobbies-speaker", 1),
    "hobbies-guitar.jpg": ("hobbies-guitar__2.jpg", "hobbies-guitar", 2),
    "hobbies-vinyl.jpg": ("hobbies-vinyl__4.jpg", "hobbies-vinyl", 4),
    "other-suitcase.jpg": ("other-suitcase__2.jpg", "other-suitcase", 2),
    "other-skincare.jpg": ("other-skincare__4.jpg", "other-skincare", 4),
    "digital-online-course.jpg": ("digital-online-course__1.jpg", "digital-online-course", 1),
}

# output file -> (candidate file, key, index, mode, target size)
EDITORIAL: dict[str, tuple[str, str, int, str, tuple[int, int]]] = {
    "hero-1.jpg": ("_hero1_source.jpg", "editorial-hero-1", 1, "cover", (1200, 1500)),
    "hero-2.jpg": ("editorial-hero-2__4.jpg", "editorial-hero-2", 4, "cover", (1200, 800)),
    "hero-3.jpg": ("editorial-hero-2__3.jpg", "editorial-hero-2", 3, "cover", (1200, 800)),
    "campus-1.jpg": ("editorial-campus-1__4.jpg", "editorial-campus-1", 4, "cover", (1200, 800)),
    "campus-2.jpg": ("editorial-campus-1__1.jpg", "editorial-campus-1", 1, "cover", (1200, 800)),
    "books-1.jpg": ("editorial-books-1__3.jpg", "editorial-books-1", 3, "cover", (1200, 800)),
}

MAX_BYTES = 300 * 1024


def save_compressed(im: Image.Image, dest: str, max_bytes: int = MAX_BYTES) -> tuple[int, int, int]:
    """Save RGB JPEG at the highest quality that stays under max_bytes (min quality 60)."""
    im = im.convert("RGB")
    for q in (84, 80, 76, 72, 68, 64, 60):
        im.save(dest, "JPEG", quality=q, optimize=True, progressive=True, subsampling=1)
        size = os.path.getsize(dest)
        if size <= max_bytes:
            return im.width, im.height, size
    # last resort: shrink slightly while keeping width >= 800
    for w in (1100, 1000, 900, 800):
        h = round(im.height * w / im.width)
        out = im.resize((w, h), Image.LANCZOS)
        out.save(dest, "JPEG", quality=70, optimize=True, progressive=True)
        size = os.path.getsize(dest)
        if size <= max_bytes:
            return w, h, size
    return im.width, im.height, os.path.getsize(dest)


def cover_crop(im: Image.Image, tw: int, th: int) -> Image.Image:
    """Center-crop to the target aspect ratio then resize to (tw, th)."""
    sw, sh = im.size
    target_ar = tw / th
    src_ar = sw / sh
    if src_ar > target_ar:
        nw = round(sh * target_ar)
        x = (sw - nw) // 2
        im = im.crop((x, 0, x + nw, sh))
    else:
        nh = round(sw / target_ar)
        y = (sh - nh) // 2
        im = im.crop((0, y, sw, y + nh))
    return im.resize((tw, th), Image.LANCZOS)


def fit_width(im: Image.Image, tw: int = 1200) -> Image.Image:
    if im.width <= tw:
        return im
    h = round(im.height * tw / im.width)
    return im.resize((tw, h), Image.LANCZOS)


def main() -> None:
    os.makedirs(ITEMS_DIR, exist_ok=True)
    os.makedirs(EDIT_DIR, exist_ok=True)
    cand_meta = json.load(open(os.path.join(CAND, "candidates.json"), encoding="utf-8"))["candidates"]
    gap_meta = json.load(open(os.path.join(CAND, "openverse_gap.json"), encoding="utf-8"))
    ruc_meta = json.load(open(os.path.join(CAND, "ruc_meta.json"), encoding="utf-8"))
    ruc_by_title = {r["title"]: r for r in ruc_meta}

    # hero-1: fetch a larger copy of the chosen library photo for a clean 4:5 crop
    hero1_src = os.path.join(CAND, "_hero1_source.jpg")
    if not os.path.exists(hero1_src) or os.path.getsize(hero1_src) < 150_000:
        u = "https://images.unsplash.com/photo-1524995997946-a1c2e315a42f?fm=jpg&w=2400&q=88"
        try:
            req = urllib.request.Request(u, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=60) as r:
                open(hero1_src, "wb").write(r.read())
            print("hero-1 source fetched", os.path.getsize(hero1_src))
        except Exception as e:  # noqa: BLE001
            print("hero-1 fetch failed, falling back to 1400w candidate:", e)
            shutil.copyfile(os.path.join(CAND, "editorial-hero-1__1.jpg"), hero1_src)

    manifest = {"items": [], "editorial": []}
    print(f"{'file':38s} {'dims':12s} {'KB':>6s}  source")
    for out_name, (cand_file, key, idx) in ITEMS.items():
        src = os.path.join(CAND, cand_file)
        im = Image.open(src).convert("RGB")
        im = fit_width(im, 1200)
        dest = os.path.join(ITEMS_DIR, out_name)
        w, h, size = save_compressed(im, dest)
        # metadata
        rec = {"file": out_name, "width": w, "height": h, "bytes": size, "key": key, "candidate": cand_file}
        if cand_file.startswith("gap-"):
            m = gap_meta[key][idx] if key in gap_meta and idx < len(gap_meta[key]) else {}
            rec.update({"source": m.get("source"), "license": f"{m.get('license')} {m.get('license_version') or ''}".strip(),
                        "creator": m.get("creator"), "landing": m.get("foreign_landing_url"), "original": m.get("url")})
        elif key == "editorial-campus-1":
            m = ruc_by_title.get("File:Mingde Complex.JPG") if idx == 1 else None
            rec.update({"source": "wikimedia", "license": m["license"] if m else "", "creator": m["artist"] if m else "",
                        "landing": m["page"] if m else ""})
        else:
            m = next((x for x in cand_meta if x["key"] == key and x["idx"] == idx), {})
            rec.update({"source": "unsplash", "license": "Unsplash License", "creator": "Unsplash contributor",
                        "landing": f"https://images.unsplash.com/{m.get('pid', '')}", "original": m.get("url")})
        manifest["items"].append(rec)
        print(f"{out_name:38s} {w}x{h:<8d} {size / 1024:5.0f}  {rec.get('source')} {rec.get('creator') or ''}")

    for out_name, (cand_file, key, idx, mode, (tw, th)) in EDITORIAL.items():
        src = os.path.join(CAND, cand_file)
        im = Image.open(src).convert("RGB")
        if mode == "cover":
            im = ImageOps.exif_transpose(im)
            im = cover_crop(im, tw, th)
        dest = os.path.join(EDIT_DIR, out_name)
        w, h, size = save_compressed(im, dest)
        if out_name.startswith("campus-"):
            title = "File:20210601 IMG 9807.jpg" if out_name == "campus-1.jpg" else "File:Mingde Complex.JPG"
            r = ruc_by_title.get(title, {})
            rec = {"file": out_name, "width": w, "height": h, "bytes": size, "source": "wikimedia",
                   "license": r.get("license"), "creator": r.get("artist"), "landing": r.get("page")}
        elif out_name == "hero-1.jpg":
            rec = {"file": out_name, "width": w, "height": h, "bytes": size,
                   "source": "unsplash", "license": "Unsplash License", "creator": "Unsplash contributor",
                   "landing": "https://images.unsplash.com/photo-1524995997946-a1c2e315a42f",
                   "original": "https://images.unsplash.com/photo-1524995997946-a1c2e315a42f"}
        else:
            m = next((x for x in cand_meta if x["key"] == key and x["idx"] == idx), {})
            rec = {"file": out_name, "width": w, "height": h, "bytes": size, "source": "unsplash",
                   "license": "Unsplash License", "creator": "Unsplash contributor",
                   "landing": f"https://images.unsplash.com/{m.get('pid', '')}", "original": m.get("url")}
        manifest["editorial"].append(rec)
        print(f"{out_name:38s} {w}x{h:<8d} {size / 1024:5.0f}  {rec.get('source')} {rec.get('creator') or ''}")

    with open(os.path.join(CAND, "final_manifest.json"), "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)
    print("manifest saved; items:", len(manifest["items"]), "editorial:", len(manifest["editorial"]))


if __name__ == "__main__":
    main()
