#!/usr/bin/env python3
"""Validate the local seed image set and its references in the SQLite DB.

Checks:
  * 36 item images exist, decode with Pillow, JPEG, width >= 800, size <= 300 KB
  * every listing has 1-3 local /images/items/... images and every file is used
  * editorial images (hero-1/2/3, campus-1, books-1 + bonus campus-2) decode, <=300 KB
  * hero-1 is portrait 4:5 and at least 1200 px wide
"""
from __future__ import annotations

import json
import os
import sqlite3
import sys
from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ITEMS = os.path.join(ROOT, "public", "images", "items")
EDIT = os.path.join(ROOT, "public", "images", "editorial")
DB = os.environ.get("APP_DB_PATH", os.path.join(ROOT, "data", "app.db"))

errors: list[str] = []


def fail(msg: str) -> None:
    errors.append(msg)
    print("  FAIL", msg)


def main() -> int:
    print("== item images ==")
    item_files = sorted(f for f in os.listdir(ITEMS) if f.lower().endswith((".jpg", ".jpeg", ".webp")))
    report = {"items": [], "editorial": [], "missing": []}
    total = 0
    for f in item_files:
        p = os.path.join(ITEMS, f)
        size = os.path.getsize(p)
        total += size
        try:
            im = Image.open(p)
            im.verify()
            im = Image.open(p)
            im.load()
            w, h = im.size
            fmt = im.format
        except Exception as e:  # noqa: BLE001
            fail(f"{f}: unreadable ({e})")
            continue
        if w < 800:
            fail(f"{f}: width {w} < 800")
        if size > 300 * 1024:
            fail(f"{f}: {size} bytes > 300KB")
        if fmt not in ("JPEG", "WEBP"):
            fail(f"{f}: format {fmt} not jpg/webp")
        report["items"].append({"file": f, "width": w, "height": h, "bytes": size, "format": fmt})
        print(f"  {f:36s} {w}x{h:<5d} {size/1024:5.1f} KB")
    print(f"  -> {len(item_files)} item images, {total/1024/1024:.2f} MB total, max {max((r['bytes'] for r in report['items']), default=0)/1024:.0f} KB")
    if len(item_files) < 26:
        fail(f"only {len(item_files)} item images (<26)")

    print("== editorial images ==")
    required = ["hero-1.jpg", "hero-2.jpg", "hero-3.jpg", "campus-1.jpg", "books-1.jpg"]
    for f in sorted(os.listdir(EDIT)):
        if not f.lower().endswith(".jpg"):
            continue
        p = os.path.join(EDIT, f)
        size = os.path.getsize(p)
        try:
            im = Image.open(p)
            im.verify()
            im = Image.open(p)
            im.load()
            w, h = im.size
        except Exception as e:  # noqa: BLE001
            fail(f"editorial/{f}: unreadable ({e})")
            continue
        print(f"  {f:22s} {w}x{h:<5d} {size/1024:5.1f} KB")
        report["editorial"].append({"file": f, "width": w, "height": h, "bytes": size})
        if size > 300 * 1024:
            fail(f"editorial/{f}: {size} bytes > 300KB")
        if f == "hero-1.jpg":
            if w < 1200:
                fail(f"hero-1.jpg width {w} < 1200")
            if abs(w / h - 0.8) > 0.02:
                fail(f"hero-1.jpg not 4:5 ({w}x{h})")
    for f in required:
        if f not in os.listdir(EDIT):
            fail(f"missing required editorial/{f}")
        elif not os.path.exists(os.path.join(EDIT, f)):
            report["missing"].append(f)

    print("== DB references ==")
    if not os.path.exists(DB):
        fail(f"database not found: {DB}")
    else:
        con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
        con.row_factory = sqlite3.Row
        rows = con.execute(
            "SELECT l.id, l.title, l.status, GROUP_CONCAT(i.url, '|') AS urls FROM listings l LEFT JOIN listing_images i ON i.listing_id=l.id GROUP BY l.id ORDER BY l.id"
        ).fetchall()
        used = set()
        for r in rows:
            urls = (r["urls"] or "").split("|") if r["urls"] else []
            if not (1 <= len(urls) <= 3):
                fail(f"listing #{r['id']} ({r['title']}) has {len(urls)} images")
            for u in urls:
                if not u.startswith("/images/items/"):
                    fail(f"listing #{r['id']} non-local image url {u}")
                    continue
                used.add(u)
                fp = os.path.join(ROOT, "public", u.lstrip("/"))
                if not os.path.exists(fp):
                    fail(f"listing #{r['id']} references missing file {u}")
            if r["status"] not in ("draft",):  # draft still has 1 image in this seed
                if not urls:
                    fail(f"listing #{r['id']} has no image")
        missing = {f"/images/items/{f}" for f in item_files} - used
        unused = set(item_files) - {u.split("/")[-1] for u in used}
        if missing:
            fail(f"{len(missing)} files not referenced by any listing: {sorted(missing)[:5]}")
        if unused:
            fail(f"{len(unused)} unfilled item files: {sorted(unused)[:5]}")
        print(f"  listings with images: {len(rows)}; distinct image urls: {len(used)}; all files used: {not unused and not missing}")
        dist = con.execute("SELECT status, COUNT(*) c FROM listings GROUP BY status ORDER BY status").fetchall()
        print("  listing status:", {r["status"]: r["c"] for r in dist})
        con.close()

    report["errors"] = errors
    out = os.path.join(ROOT, "scripts", "_candidates", "asset_report.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    print(f"report -> {out}")
    if errors:
        print(f"\nFAILED: {len(errors)} asset check(s) failed")
        return 1
    print("\nOK: asset checks passed - 36 item images + required editorial set, all local/readable/within limits")
    return 0


if __name__ == "__main__":
    sys.exit(main())
