"""Builds our labelled test set: real 360º panoramas with known GPS from Panoramax (open, CC-BY-SA), mostly
Portugal with some Spain and France, like the challenge.

    python make_testset.py survey      # sweep a grid of cells, keep daylight 360º pictures -> work/candidates.json
    python make_testset.py pick        # one picture per place, label urban/rural from OpenStreetMap, split dev/test
    python make_testset.py download    # full-resolution images -> work/images/ (not committed: CC-BY-SA, large)

Written before any solver code; data/testset.json (ids, coordinates, date, label, licence, author) is committed.
"""
import json
import ssl
import math
import random
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

HERE = Path(__file__).parent
WORK = HERE / "work"
API = "https://api.panoramax.xyz/api"
OVERPASS = "https://overpass-api.de/api/interpreter"
try:  # python.org builds ship without root certificates
    import certifi
    SSL = ssl.create_default_context(cafile=certifi.where())
except ImportError:
    SSL = ssl.create_default_context()
UA = {"User-Agent": "albatroz-rematch/0.1 (research test set; contact via github.com/DmcpEI)"}
REGIONS = {  # (west, south, east, north, cell size in degrees)
    "PT": (-9.6, 36.9, -6.1, 42.2, 0.25),
    "ES-Galicia": (-9.3, 41.8, -7.0, 43.8, 0.5),
    "ES-Andalucia": (-7.5, 36.0, -1.6, 38.7, 0.5),
    "FR-South": (-1.8, 42.4, 7.5, 45.0, 0.75),
}


def get(url, data=None, tries=3):
    for k in range(tries):
        try:
            req = urllib.request.Request(url, data=data, headers=UA)
            with urllib.request.urlopen(req, timeout=60, context=SSL) as r:
                return json.load(r)
        except (OSError, ValueError):
            time.sleep(2 + 3 * k)
    return None


def survey():
    found = {}
    for region, (w, s, e, n, step) in REGIONS.items():
        cells = [(x, y) for x in frange(w, e, step) for y in frange(s, n, step)]
        for i, (x, y) in enumerate(cells):
            q = urllib.parse.urlencode({"bbox": f"{x},{y},{x + step},{y + step}", "limit": 100, "filter": "field_of_view=360"})
            d = get(f"{API}/search?{q}") or {}
            for f in d.get("features", []):
                p = f["properties"]
                hour = int(p.get("datetimetz", p["datetime"])[11:13])
                local = (hour + round(f["geometry"]["coordinates"][0] / 15)) % 24
                if not 8 <= local <= 19:
                    continue  # the challenge uses daylight panoramas
                found[f["id"]] = {"id": f["id"], "collection": f.get("collection"), "region": region,
                                  "lon": f["geometry"]["coordinates"][0], "lat": f["geometry"]["coordinates"][1],
                                  "datetime": p.get("datetimetz") or p["datetime"],
                                  "size": p.get("pers:interior_orientation", {}).get("sensor_array_dimensions"),
                                  "hd": f["assets"]["hd"]["href"], "license": p.get("license"),
                                  "producer": p.get("geovisio:producer")}
            print(f"\r{region} {i + 1}/{len(cells)}: {len(found)} pictures", end="", flush=True)
            time.sleep(0.3)
        print()
    WORK.mkdir(exist_ok=True)
    (WORK / "candidates.json").write_text(json.dumps(list(found.values())))


def frange(a, b, step):
    x = a
    while x < b:
        yield round(x, 4)
        x += step


def dist(a, b):
    la1, lo1, la2, lo2 = map(math.radians, (a["lat"], a["lon"], b["lat"], b["lon"]))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 2 * 6371000 * math.asin(math.sqrt(h))


def urban(p):
    """Urban when OpenStreetMap has at least 25 buildings within 150 m (a village core counts; a farmhouse does not)."""
    q = f"[out:json][timeout:25];way(around:150,{p['lat']},{p['lon']})[building];out count;"
    d = get(OVERPASS, urllib.parse.urlencode({"data": q}).encode())
    n = int(d["elements"][0]["tags"]["ways"]) if d and d.get("elements") else -1
    return n, n >= 25


def pick(per_place_m=2000, seed=7):
    cands = json.loads((WORK / "candidates.json").read_text())
    random.Random(seed).shuffle(cands)
    chosen = []
    for c in cands:  # one picture per collection and per 2 km, so no two test items show the same street
        if any(c["collection"] == o["collection"] or dist(c, o) < per_place_m for o in chosen):
            continue
        chosen.append(c)
    for i, c in enumerate(chosen):
        c["buildings_150m"], c["urban"] = urban(c)
        print(f"\r{i + 1}/{len(chosen)} labelled", end="", flush=True)
        time.sleep(1.0)
    print()
    chosen = [c for c in chosen if c["buildings_150m"] >= 0]
    rng = random.Random(seed)
    for c in chosen:
        c["split"] = "test" if rng.random() < 0.5 else "dev"
    (HERE / "data" / "testset.json").write_text(json.dumps(chosen, indent=1))
    by = {}
    for c in chosen:
        k = (c["split"], c["region"][:2], "urban" if c["urban"] else "rural")
        by[k] = by.get(k, 0) + 1
    for k in sorted(by):
        print(k, by[k])


def download():
    items = json.loads((HERE / "data" / "testset.json").read_text())
    out = WORK / "images"
    out.mkdir(parents=True, exist_ok=True)
    for i, c in enumerate(items):
        path = out / f"{c['id']}.jpg"
        if not path.exists():
            req = urllib.request.Request(c["hd"], headers=UA)
            with urllib.request.urlopen(req, timeout=120, context=SSL) as r:
                path.write_bytes(r.read())
            time.sleep(0.3)
        print(f"\r{i + 1}/{len(items)} images", end="", flush=True)
    print()


if __name__ == "__main__":
    {"survey": survey, "pick": pick, "download": download}[sys.argv[1]]()
