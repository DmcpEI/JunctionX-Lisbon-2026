"""Map look-ups for the solver: OpenStreetMap features by name (Overpass), place search (Photon, Nominatim) and
Portuguese postcodes (GeoAPI.pt). Every answer is cached on disk, and each service is called at most once a second,
as their usage policies ask.
"""
import hashlib
import json
import ssl
import math
import re
import threading
import time
import urllib.parse
import urllib.request
from pathlib import Path

CACHE = Path(__file__).parent / "work" / "cache"
try:  # python.org builds ship without root certificates
    import certifi
    SSL = ssl.create_default_context(cafile=certifi.where())
except ImportError:
    SSL = ssl.create_default_context()
UA = {"User-Agent": "albatroz-rematch/0.1 (research; github.com/DmcpEI)"}
COUNTRIES = "pt,es,fr"
BOX = (-10.0, 35.8, 8.3, 51.2)  # Portugal, Spain and France (w, s, e, n)
_lock, _last = threading.Lock(), {}


def fetch(url, data=None, service=None, timeout=60):
    key = hashlib.sha1((url + (data.decode() if data else "")).encode()).hexdigest()
    path = CACHE / f"{key}.json"
    if path.exists():
        return json.loads(path.read_text())
    service = service or urllib.parse.urlparse(url).netloc
    with _lock:  # one request per second per service
        wait = 1.0 - (time.time() - _last.get(service, 0))
        if wait > 0:
            time.sleep(wait)
        _last[service] = time.time()
    for attempt in range(3):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, data=data, headers=UA), timeout=timeout, context=SSL) as r:
                result = json.load(r)
            break
        except (OSError, ValueError):
            time.sleep(2 + 4 * attempt)
    else:
        return None
    CACHE.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(result))
    return result


def distance(a, b):
    """Metres between (lat, lon) points."""
    la1, lo1, la2, lo2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 2 * 6371000 * math.asin(math.sqrt(min(1.0, h)))


def photon(text, limit=10, near=None, kinds=False):
    """Free-text place search (komoot Photon, OSM data), Portugal, Spain and France only.
    -> [(lat, lon, label)], or with kinds=True [(lat, lon, label, osm_value, osm_key)]."""
    q = {"q": text, "limit": limit}
    if near:
        q.update(lat=near[0], lon=near[1])
    d = fetch(f"https://photon.komoot.io/api/?{urllib.parse.urlencode(q)}") or {}
    out = []
    for f in d.get("features", []):
        lon, lat = f["geometry"]["coordinates"]
        p = f["properties"]
        if BOX[0] <= lon <= BOX[2] and BOX[1] <= lat <= BOX[3] and p.get("countrycode", "").upper() in ("PT", "ES", "FR"):
            label = ", ".join(str(p[k]) for k in ("name", "street", "city", "county", "country") if p.get(k))
            out.append((lat, lon, label) if not kinds else (lat, lon, label, p.get("osm_value", ""), p.get("osm_key", "")))
    return out


def world(text, limit=8):
    """Place search anywhere (Photon) -> [(lat, lon, label, osm_value)]."""
    d = fetch(f"https://photon.komoot.io/api/?{urllib.parse.urlencode({'q': text, 'limit': limit})}") or {}
    out = []
    for f in d.get("features", []):
        lon, lat = f["geometry"]["coordinates"]
        p = f["properties"]
        label = ", ".join(str(p[k]) for k in ("name", "street", "city", "state", "country") if p.get(k))
        out.append((lat, lon, label, p.get("osm_value", "")))
    return out


def reverse(lat, lon):
    """A short human name for a point ("Rua X, Lisboa, Portugal"), or None."""
    q = urllib.parse.urlencode({"lat": f"{lat:.5f}", "lon": f"{lon:.5f}", "format": "jsonv2", "zoom": 18})
    d = fetch(f"https://nominatim.openstreetmap.org/reverse?{q}") or {}
    a = d.get("address") or {}
    parts = [d.get("name") or a.get("road"), a.get("village") or a.get("town") or a.get("city") or a.get("municipality"),
             a.get("state") or a.get("county"), a.get("country")]
    seen = []
    for x in parts:
        if x and x not in seen:
            seen.append(x)
    return ", ".join(seen) or None


def nominatim(text, limit=10):
    q = urllib.parse.urlencode({"q": text, "format": "jsonv2", "limit": limit, "countrycodes": COUNTRIES})
    d = fetch(f"https://nominatim.openstreetmap.org/search?{q}") or []
    return [(float(x["lat"]), float(x["lon"]), x.get("display_name", "")) for x in d]


def postcode(code):
    """Portuguese postcode (1234-567 or 1234) -> (lat, lon, label) from GeoAPI.pt, or None."""
    m = re.fullmatch(r"(\d{4})(?:-(\d{3}))?", code.strip())
    if not m:
        return None
    d = fetch(f"https://json.geoapi.pt/cp/{m.group(1)}" + (f"-{m.group(2)}" if m.group(2) else ""))
    if not d:
        return None
    pts = d.get("pontos") or []
    if pts:
        lat = sum(p["coordenadas"][0] for p in pts) / len(pts)
        lon = sum(p["coordenadas"][1] for p in pts) / len(pts)
        return lat, lon, f"CP {code} {d.get('Localidade', '')}"
    c = d.get("centro") or d.get("centroide")
    return (c[0], c[1], f"CP {code} {d.get('Localidade', '')}") if c else None


def overpass(query, timeout=60):
    data = urllib.parse.urlencode({"data": f"[out:json][timeout:{timeout}];{query}"}).encode()
    return (fetch("https://overpass-api.de/api/interpreter", data, "overpass", timeout + 15) or {}).get("elements", [])


def named(name, around, radius=20000):
    """OSM features whose name contains `name` (case-insensitive) within `radius` m of (lat, lon).
    Country-wide searches go through photon()/nominatim(): a regex over a whole country is too heavy for Overpass.
    -> [(lat, lon, tags)]"""
    rx = re.escape(name).replace("\\ ", "[ ]+").replace('"', '\\"')
    els = overpass(f'nwr["name"~"{rx}",i](around:{radius},{around[0]},{around[1]});out center 200;')
    out = []
    for e in els:
        lat = e.get("lat") or e.get("center", {}).get("lat")
        lon = e.get("lon") or e.get("center", {}).get("lon")
        if lat is not None:
            out.append((lat, lon, e.get("tags", {})))
    return out


def surroundings(lat, lon, radius=120):
    """What OSM knows near a point, to check a candidate against the scene: road surfaces, building count,
    shops/amenities by name, landuse. -> dict"""
    els = overpass(f"(way(around:{radius},{lat},{lon})[highway];way(around:{radius},{lat},{lon})[building];"
                   f"nwr(around:{radius},{lat},{lon})[name];way(around:{radius * 3},{lat},{lon})[landuse];);out tags center;")
    roads = [e["tags"] for e in els if "highway" in e.get("tags", {})]
    return {"buildings": sum("building" in e.get("tags", {}) for e in els),
            "surfaces": sorted({r.get("surface", "?") for r in roads}),
            "road_types": sorted({r["highway"] for r in roads}),
            "names": sorted({e["tags"]["name"] for e in els if "name" in e.get("tags", {})})[:80],
            "landuse": sorted({e["tags"]["landuse"] for e in els if "landuse" in e.get("tags", {})})}
