#!/usr/bin/env python3
"""Final gap-filling Openverse searches (rate-limited: only a few queries)."""
from __future__ import annotations

import json
import os
import sys
import time
import urllib.parse
import urllib.request

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_candidates", "openverse_gap.json")
UA = "ShijiRUC-CourseProject/1.0 (student course project; seed asset curation)"

QUERIES = [
    ("digital-kindle", "kindle e-reader"),
    ("dorm-humidifier", "humidifier"),
    ("transport-folding-bike", "folding bicycle"),
    ("dorm-storage-set", "storage boxes"),
]

def get(url: str):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=40) as r:
        return json.loads(r.read().decode("utf-8")), dict(r.headers)

def main():
    out = {}
    for key, q in QUERIES:
        url = "https://api.openverse.org/v1/images/?" + urllib.parse.urlencode({
            "q": q, "license_type": "commercial", "page_size": 15, "size": "large",
        })
        try:
            data, headers = get(url)
        except Exception as e:  # noqa: BLE001
            print("ERR", key, e)
            time.sleep(3)
            continue
        rows = []
        print(f"=== {key} :: {q} :: total {data.get('result_count')} remaining_search={headers.get('x-ratelimit-available-anon_search')}")
        for i, r in enumerate(data.get("results", [])):
            row = {
                "i": i, "title": r.get("title"), "creator": r.get("creator"), "source": r.get("source"),
                "license": r.get("license"), "license_version": r.get("license_version"),
                "width": r.get("width"), "height": r.get("height"), "url": r.get("url"),
                "thumbnail": r.get("thumbnail"), "foreign_landing_url": r.get("foreign_landing_url"),
            }
            rows.append(row)
            if i < 15:
                print(f"{i:2d} {row['width']}x{row['height']} {row['license']:6s} {row['source']:9s} {str(row['title'])[:52]} | {row['url'][:110]}")
        out[key] = rows
        time.sleep(2)
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    print("saved", OUT)

if __name__ == "__main__":
    main()
