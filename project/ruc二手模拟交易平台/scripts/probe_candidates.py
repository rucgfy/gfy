#!/usr/bin/env python3
"""Download candidate stock photos for the Shiji RUC seed catalogue.

This is a curation helper only: candidates are downloaded into scripts/_candidates,
reviewed via contact sheets, then the chosen set is written to public/images by
scripts/finalize_assets.py. Source/licence metadata is recorded in
scripts/_candidates/candidates.json.
"""
from __future__ import annotations

import json
import os
import sys
import urllib.request
import urllib.error
from concurrent.futures import ThreadPoolExecutor, as_completed

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CAND_DIR = os.path.join(ROOT, "scripts", "_candidates")
USER_AGENT = "ShijiRUC-CourseProject/1.0 (educational seed asset curation)"

# key -> list of (source, photo_id_or_url, extra)
# Unsplash photo ids are passed to images.unsplash.com; Pexels ids to images.pexels.com.
CANDIDATES: dict[str, list[tuple[str, str]]] = {
    "books-communication": [
        ("unsplash", "photo-1512820790803-83ca734da794"),
        ("unsplash", "photo-1497633762265-9d179a990aa6"),
        ("unsplash", "photo-1544947950-fa07a98d237f"),
        ("unsplash", "photo-1544716278-ca5e3f4abd8c"),
    ],
    "books-kaoyan-english": [
        ("unsplash", "photo-1434030216411-0b793f4b4173"),
        ("unsplash", "photo-1456513080510-7bf3a84b82f8"),
        ("unsplash", "photo-1501504905252-473c47e087f8"),
        ("unsplash", "photo-1491841550275-ad7854e35ca6"),
    ],
    "books-economics": [
        ("unsplash", "photo-1544716278-ca5e3f4abd8c"),
        ("unsplash", "photo-1589998059171-988d887df646"),
        ("unsplash", "photo-1519682337058-a94d519337bc"),
        ("unsplash", "photo-1495446815901-a7297e633e8d"),
    ],
    "books-philosophy": [
        ("unsplash", "photo-1481627834876-b7833e8f5570"),
        ("unsplash", "photo-1507842217343-583bb7270b66"),
        ("unsplash", "photo-1524995997946-a1c2e315a42f"),
        ("unsplash", "photo-1495446815901-a7297e633e8d"),
    ],
    "books-law": [
        ("unsplash", "photo-1589829545856-d10d557cf95f"),
        ("unsplash", "photo-1505664194779-8beaceb93744"),
        ("unsplash", "photo-1450101499163-c8848c66ca85"),
        ("unsplash", "photo-1521587760476-6c12a4b040da"),
    ],
    "books-journalism": [
        ("unsplash", "photo-1504711434969-e33886168f5c"),
        ("unsplash", "photo-1495020689067-958852a7765e"),
        ("unsplash", "photo-1506880018603-83d5b814b5a6"),
        ("unsplash", "photo-1519682337058-a94d519337bc"),
    ],
    "books-algorithms": [
        ("unsplash", "photo-1461749280684-dccba630e2f6"),
        ("unsplash", "photo-1515879218367-8466d910aaa4"),
        ("unsplash", "photo-1555066931-4365d14bab8c"),
        ("unsplash", "photo-1532012197267-da84d127e765"),
    ],
    "digital-headphones": [
        ("unsplash", "photo-1505740420928-5e560c06d30e"),
        ("unsplash", "photo-1583394838336-acd977736f90"),
        ("unsplash", "photo-1546435770-a3e426bf472b"),
        ("unsplash", "photo-1484704849700-f032a568e944"),
    ],
    "digital-keyboard": [
        ("unsplash", "photo-1587829741301-dc798b83add3"),
        ("unsplash", "photo-1618384887929-16ec33fab9ef"),
        ("unsplash", "photo-1595225476474-87563907a212"),
        ("unsplash", "photo-1595044426077-d36d9236d54a"),
    ],
    "digital-kindle": [
        ("unsplash", "photo-1592496001020-d31bd830651f"),
        ("unsplash", "photo-1524578271613-d550eacf6090"),
        ("unsplash", "photo-1544244015-0df4b3ffc6b0"),
        ("unsplash", "photo-1519682337058-a94d519337bc"),
    ],
    "digital-charger": [
        ("unsplash", "photo-1583863788434-e58a36330cf0"),
        ("unsplash", "photo-1618424181497-157f25b6ddd5"),
        ("unsplash", "photo-1601524909162-ae8725290836"),
        ("unsplash", "photo-1591290619762-c0e3e9c0d5f7"),
    ],
    "digital-smartband": [
        ("unsplash", "photo-1575311373937-040b8e1fd5b6"),
        ("unsplash", "photo-1544117519-31a4b719223d"),
        ("unsplash", "photo-1557935728-e6d1eaabe558"),
        ("unsplash", "photo-1523275335684-37898b6baf30"),
    ],
    "digital-earbuds": [
        ("unsplash", "photo-1600294037681-c80b4cb5b434"),
        ("unsplash", "photo-1588423771073-b8903fbb85b5"),
        ("unsplash", "photo-1606220945770-b5b6c2c55bf1"),
        ("unsplash", "photo-1572569511254-d8f925fe2cbb"),
    ],
    "digital-camera-fuji": [
        ("unsplash", "photo-1516035069371-29a1b244cc32"),
        ("unsplash", "photo-1502920917128-1aa500764cbd"),
        ("unsplash", "photo-1510127034890-ba27508e9f1c"),
        ("unsplash", "photo-1495121605193-b116b5b9c5fe"),
    ],
    "digital-instant-camera": [
        ("unsplash", "photo-1526170375885-4d8ecf77b99f"),
        ("unsplash", "photo-1495707902641-75cac588d2e9"),
        ("unsplash", "photo-1516961642265-531546e84af2"),
        ("unsplash", "photo-1524008279394-3aed4643b30b"),
    ],
    "digital-macbook": [
        ("unsplash", "photo-1517336714731-489689fd1ca8"),
        ("unsplash", "photo-1611186871348-b1ce696e52c9"),
        ("unsplash", "photo-1496181133206-80ce9b88a853"),
        ("unsplash", "photo-1531297484001-80022131f5a1"),
    ],
    "digital-iphone": [
        ("unsplash", "photo-1592750475338-74b7b21085ab"),
        ("unsplash", "photo-1695048133142-1a20484d2569"),
        ("unsplash", "photo-1511707171634-5f897ff02aa9"),
        ("unsplash", "photo-1580910051074-3eb694886505"),
    ],
    "transport-giant-bike": [
        ("unsplash", "photo-1485965120184-e220f721d03e"),
        ("unsplash", "photo-1507035895480-2b3156c31fc8"),
        ("unsplash", "photo-1553978297-833d09932d31"),
        ("unsplash", "photo-1532298229144-0ec0c57515c7"),
    ],
    "transport-folding-bike": [
        ("unsplash", "photo-1502744688674-c619d1586c9e"),
        ("unsplash", "photo-1511994298241-608e28f14fde"),
        ("unsplash", "photo-1571068316344-75bc76f77890"),
        ("unsplash", "photo-1529422643029-d4585747aaf2"),
    ],
    "dorm-desk-lamp": [
        ("unsplash", "photo-1507473885765-e6ed057f782c"),
        ("unsplash", "photo-1524484485831-a92ffc0de03f"),
        ("unsplash", "photo-1540932239986-30128078f3c5"),
        ("unsplash", "photo-1513506003901-1e6a229e2d15"),
    ],
    "dorm-humidifier": [
        ("unsplash", "photo-1608571423902-eed4a5ad8108"),
        ("unsplash", "photo-1600612253971-422e7f7faeb6"),
        ("unsplash", "photo-1585232004423-244e0e6904e3"),
        ("unsplash", "photo-1543248939-4296e1fea89b"),
    ],
    "dorm-bed-desk": [
        ("unsplash", "photo-1533090161767-e6ffed986c88"),
        ("unsplash", "photo-1486946255434-2466348c2166"),
        ("unsplash", "photo-1518455027359-f3f8164ba6bd"),
        ("unsplash", "photo-1549497538-303791108f95"),
    ],
    "dorm-storage-set": [
        ("unsplash", "photo-1600518464441-9154a4dea21b"),
        ("unsplash", "photo-1595079676339-1534801ad6cf"),
        ("unsplash", "photo-1586023492125-27b2c045efd7"),
        ("unsplash", "photo-1558997519-83ea9252edf8"),
    ],
    "fashion-down-jacket": [
        ("unsplash", "photo-1551028719-00167b16eac5"),
        ("unsplash", "photo-1544923246-77307dd654cb"),
        ("unsplash", "photo-1539533018447-63fcce2678e3"),
        ("unsplash", "photo-1548624313-0396c75e4b1a"),
    ],
    "fashion-sneakers": [
        ("unsplash", "photo-1542291026-7eec264c27ff"),
        ("unsplash", "photo-1549298916-b41d501d3772"),
        ("unsplash", "photo-1600185365483-26d7a4cc7519"),
        ("unsplash", "photo-1595950653106-6c9ebd614d3a"),
    ],
    "fashion-backpack": [
        ("unsplash", "photo-1553062407-98eeb64c6a62"),
        ("unsplash", "photo-1581605405669-fcdf81165afa"),
        ("unsplash", "photo-1546938576-6e6a64f317cc"),
        ("unsplash", "photo-1622560480605-d83c853bc5c3"),
    ],
    "sports-badminton": [
        ("unsplash", "photo-1626224583764-f87db24ac4ea"),
        ("unsplash", "photo-1613918431703-aa50889e3be9"),
        ("unsplash", "photo-1508609349937-5ec4ae374ebf"),
        ("unsplash", "photo-1521537634581-0dced2fee2ef"),
    ],
    "sports-dumbbells": [
        ("unsplash", "photo-1583454110551-21f2fa2afe61"),
        ("unsplash", "photo-1586401100295-7a8096fd231a"),
        ("unsplash", "photo-1638536532686-d610adfc8e5c"),
        ("unsplash", "photo-1517836357463-d25dfeac3438"),
    ],
    "sports-camping": [
        ("unsplash", "photo-1504280390367-361c6d9f38f4"),
        ("unsplash", "photo-1478131143081-80f7f84ca84d"),
        ("unsplash", "photo-1504851149312-7a075b496cc7"),
        ("unsplash", "photo-1471115853179-bb1d604434e0"),
    ],
    "hobbies-speaker": [
        ("unsplash", "photo-1608043152269-423dbba4e7e1"),
        ("unsplash", "photo-1545454675-3531b543be5d"),
        ("unsplash", "photo-1589003077984-894e133dabab"),
        ("unsplash", "photo-1608156639585-b3a032efea9e"),
    ],
    "hobbies-guitar": [
        ("unsplash", "photo-1510915361894-db8b60106cb1"),
        ("unsplash", "photo-1525201548942-d8732f6617a0"),
        ("unsplash", "photo-1556449895-a33c9dba33dd"),
        ("unsplash", "photo-1516924962500-2b4b3b99ea02"),
    ],
    "hobbies-vinyl": [
        ("unsplash", "photo-1461360228754-6e81c478b882"),
        ("unsplash", "photo-1539375665275-f9de415ef9ac"),
        ("unsplash", "photo-1483412033650-1015ddeb83d1"),
        ("unsplash", "photo-1603048588665-791ca8aea617"),
    ],
    "other-suitcase": [
        ("unsplash", "photo-1547949003-9792a18a2601"),
        ("unsplash", "photo-1565026057447-bc90a3dceb87"),
        ("unsplash", "photo-1553531384-cc64ac80f931"),
        ("unsplash", "photo-1591088398332-8a7791972843"),
    ],
    "other-skincare": [
        ("unsplash", "photo-1620916566398-39f1143ab7be"),
        ("unsplash", "photo-1556228578-8c89e6adf883"),
        ("unsplash", "photo-1608248543803-ba4f8c70ae0b"),
        ("unsplash", "photo-1571781926291-c477ebfd024b"),
    ],
    "digital-online-course": [
        ("unsplash", "photo-1501504905252-473c47e087f8"),
        ("unsplash", "photo-1516321318423-f06f85e504b3"),
        ("unsplash", "photo-1434030216411-0b793f4b4173"),
        ("unsplash", "photo-1522202176988-66273c2fd55f"),
    ],
    "fashion-clothes-bundle": [
        ("unsplash", "photo-1489987707025-afc232f7ea0f"),
        ("unsplash", "photo-1445205170230-053b83016050"),
        ("unsplash", "photo-1523381210434-271e8be1f52b"),
        ("unsplash", "photo-1558769132-cb1aea458c5e"),
    ],
    # editorial
    "editorial-hero-1": [
        ("unsplash", "photo-1524995997946-a1c2e315a42f"),
        ("unsplash", "photo-1507842217343-583bb7270b66"),
        ("unsplash", "photo-1481627834876-b7833e8f5570"),
        ("unsplash", "photo-1521587760476-6c12a4b040da"),
        ("unsplash", "photo-1512820790803-83ca734da794"),
    ],
    "editorial-hero-2": [
        ("unsplash", "photo-1523050854058-8df90110c9f1"),
        ("unsplash", "photo-1523580494863-6f3031224c94"),
        ("unsplash", "photo-1523240795612-9a054b0db644"),
        ("unsplash", "photo-1541339907198-e08756dedf3f"),
    ],
    "editorial-hero-3": [
        ("unsplash", "photo-1495446815901-a7297e633e8d"),
        ("unsplash", "photo-1497633762265-9d179a990aa6"),
        ("unsplash", "photo-1456513080510-7bf3a84b82f8"),
        ("unsplash", "photo-1512820790803-83ca734da794"),
    ],
    "editorial-books-1": [
        ("unsplash", "photo-1507842217343-583bb7270b66"),
        ("unsplash", "photo-1524995997946-a1c2e315a42f"),
        ("unsplash", "photo-1481627834876-b7833e8f5570"),
        ("unsplash", "photo-1495446815901-a7297e633e8d"),
    ],
    "editorial-campus-1": [],
}

UNSPLASH_PARAMS = "fm=jpg&fit=crop&w=1400&q=80"
PEXELS_PARAMS = "auto=compress&cs=tinysrgb&w=1400"


def url_for(source: str, pid: str, key: str) -> str:
    if source == "unsplash":
        return f"https://images.unsplash.com/{pid}?{UNSPLASH_PARAMS}"
    if source == "pexels":
        return f"https://images.pexels.com/photos/{pid}/pexels-photo-{pid}.jpeg?{PEXELS_PARAMS}"
    return pid


def fetch(url: str, dest: str) -> tuple[int, int]:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "image/*,*/*;q=0.8"})
    try:
        with urllib.request.urlopen(req, timeout=40) as r:
            data = r.read()
            ctype = r.headers.get("Content-Type", "")
            if not ctype.startswith("image/"):
                return 0, len(data)
            with open(dest, "wb") as f:
                f.write(data)
            return r.status, len(data)
    except urllib.error.HTTPError as e:
        return e.code, 0
    except Exception:
        return -1, 0


def main() -> None:
    os.makedirs(CAND_DIR, exist_ok=True)
    # campus candidates come from the saved Wikimedia category response
    wm_path = os.path.join(os.environ.get("TEMP", "/tmp"), "ruc_wm.json")
    if os.path.exists(wm_path):
        try:
            with open(wm_path, "r", encoding="utf-8") as f:
                raw = f.read().lstrip("\ufeff")
            wm = json.loads(raw)
            names = [
                "File:Mingde Complex.JPG",
                "File:Arts Building of RUC,2017.jpg",
                "File:20210601 IMG 9802.jpg",
                "File:20210601 IMG 9807.jpg",
                "File:20210601 IMG 9804.jpg",
                "File:Café at Renmin University of China.JPG",
                "File:Huixian Building (20161114141613).jpg",
            ]
            for i, title in enumerate(names):
                row = next((x for x in wm if x["title"] == title), None)
                if row:
                    CANDIDATES["editorial-campus-1"].append((f"wikimedia:{row['page']}", row["thumb"]))
        except Exception as e:  # noqa: BLE001
            print("wikimedia list parse failed:", e)

    jobs = []
    for key, cand_list in CANDIDATES.items():
        for i, (source, pid) in enumerate(cand_list):
            url = url_for(source, pid, key)
            dest = os.path.join(CAND_DIR, f"{key}__{i + 1}.jpg")
            jobs.append((key, i + 1, source, pid, url, dest))

    meta = []
    results: dict[str, list[dict]] = {}
    with ThreadPoolExecutor(max_workers=12) as ex:
        futs = {ex.submit(fetch, url, dest): (key, idx, source, pid, url, dest) for key, idx, source, pid, url, dest in jobs}
        for fut in as_completed(futs):
            key, idx, source, pid, url, dest = futs[fut]
            status, size = fut.result()
            ok = status == 200 and size > 8000
            results.setdefault(key, []).append({"idx": idx, "source": source, "pid": pid, "url": url, "file": os.path.basename(dest), "status": status, "size": size, "ok": ok})
            meta.append({"key": key, "idx": idx, "source": source, "pid": pid, "url": url, "status": status, "size": size, "ok": ok})
            print(f"{'OK ' if ok else 'BAD'} {key} #{idx} {source} {status} {size}")
    with open(os.path.join(CAND_DIR, "candidates.json"), "w", encoding="utf-8") as f:
        json.dump({"generatedAt": "seed-asset-curation", "candidates": meta}, f, ensure_ascii=False, indent=2)
    print("done", sum(1 for m in meta if m["ok"]), "/", len(meta))


if __name__ == "__main__":
    main()
