"""Tools for the Claude agent, as a command line (the agent runs them through Bash; images come back as files it reads).

    python tools.py view  PANO yaw pitch fov            -> a 1280x960 perspective view, path printed
    python tools.py zoom  PHOTO x y width               -> a crop of an ordinary photo (fractions 0-1), path printed
    python tools.py geocode "text"                       -> places in Portugal/Spain/France
    python tools.py find  "text"                         -> places anywhere in the world
    python tools.py near  lat lon [radius_m]             -> what OpenStreetMap has around a point
    python tools.py sat   lat lon [zoom]                 -> satellite image (Esri World Imagery) centred on the point
    python tools.py sun   PANO lat lon                   -> sun position at capture time and the panorama's heading

PANO is the panorama's file path; yaw 0 is the image centre, positive to the right; pitch 0 is the horizon.
"""
import datetime as dt
import io
import json
import math
import os
import re
import sys
import urllib.request
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from geo import SSL, UA, nominatim, photon, surroundings, world
from photo import meta, utc
from views import load, perspective

STAMP = re.compile(r"(20\d{6})[_-]?(\d{6})")
OUT = Path(os.environ.get("MARCO_FILES") or Path(__file__).parent / "work" / "agent_files")


def save(img, name):
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / name
    img.save(path, quality=88)
    return str(path)


def view(pano, yaw, pitch, fov):
    arr = perspective(load(pano), float(yaw), float(pitch), float(fov), 1280, 960)
    return save(Image.fromarray(arr), f"{Path(pano).stem}_y{float(yaw):.0f}_p{float(pitch):.0f}_f{float(fov):.0f}.jpg")


def zoom(photo, x, y, w):
    """The part of an ordinary photo centred on (x, y), w wide (all fractions of the photo), 4:3, 1280 px wide."""
    img = Image.open(photo).convert("RGB")
    W, H = img.size
    x, y, w = float(x), float(y), min(1.0, max(0.02, float(w)))
    cw, ch = w * W, min(H, w * W * 0.75)
    left = min(max(0, x * W - cw / 2), W - cw)
    top = min(max(0, y * H - ch / 2), H - ch)
    crop = img.crop((round(left), round(top), round(left + cw), round(top + ch))).resize((1280, round(1280 * ch / cw)))
    return save(crop, f"{Path(photo).stem}_x{x:.2f}_y{y:.2f}_w{w:.2f}.jpg")


def tile(z, x, y):
    url = f"https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}"
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=30, context=SSL) as r:
        return Image.open(io.BytesIO(r.read())).convert("RGB")


def sat(lat, lon, zoom=18):
    lat, lon, zoom = float(lat), float(lon), int(zoom)
    n = 2 ** zoom
    fx = (lon + 180) / 360 * n
    fy = (1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * n
    cx, cy = int(fx), int(fy)
    img = Image.new("RGB", (768, 768))
    for dx in (-1, 0, 1):
        for dy in (-1, 0, 1):
            img.paste(tile(zoom, cx + dx, cy + dy), ((dx + 1) * 256, (dy + 1) * 256))
    px, py = (fx - cx + 1) * 256, (fy - cy + 1) * 256
    d = ImageDraw.Draw(img)
    d.ellipse((px - 7, py - 7, px + 7, py + 7), outline="red", width=3)
    metres = 156543.03 * math.cos(math.radians(lat)) / n * 768
    d.text((8, 8), f"N up, {metres:.0f} m across, red = {lat:.6f},{lon:.6f}", fill="yellow")
    return save(img, f"sat_{lat:.5f}_{lon:.5f}_z{zoom}.jpg")


def sun_position(lat, lon, when_utc):
    """Solar azimuth (degrees from north, clockwise) and elevation (NOAA approximation)."""
    doy = when_utc.timetuple().tm_yday
    hour = when_utc.hour + when_utc.minute / 60 + when_utc.second / 3600
    g = 2 * math.pi / 365 * (doy - 1 + (hour - 12) / 24)
    eqt = 229.18 * (0.000075 + 0.001868 * math.cos(g) - 0.032077 * math.sin(g) - 0.014615 * math.cos(2 * g)
                    - 0.040849 * math.sin(2 * g))
    decl = (0.006918 - 0.399912 * math.cos(g) + 0.070257 * math.sin(g) - 0.006758 * math.cos(2 * g)
            + 0.000907 * math.sin(2 * g) - 0.002697 * math.cos(3 * g) + 0.00148 * math.sin(3 * g))
    tst = hour * 60 + eqt + 4 * lon
    ha = math.radians(tst / 4 - 180)
    phi = math.radians(lat)
    cosz = math.sin(phi) * math.sin(decl) + math.cos(phi) * math.cos(decl) * math.cos(ha)
    zen = math.acos(max(-1, min(1, cosz)))
    az = math.degrees(math.atan2(math.sin(ha), math.cos(ha) * math.sin(phi) - math.tan(decl) * math.cos(phi))) + 180
    return az % 360, 90 - math.degrees(zen)


def sun_in_pano(pano):
    """Yaw and pitch of the brightest blob above the horizon (the sun, when it is in view), or None."""
    img = Image.open(pano).convert("L").resize((720, 360))
    a = np.asarray(img, dtype=float)[10:175]  # from near the zenith down to just above the horizon
    if a.max() < 250:
        return None
    ys, xs = np.nonzero(a >= 250)
    if len(xs) > 0.08 * a.size:
        return None  # an overexposed sky, not a sun
    ang = xs / 720 * 2 * np.pi
    x = math.degrees(math.atan2(np.sin(ang).mean(), np.cos(ang).mean())) % 360
    return x - 180, 90 - (ys.mean() + 10) / 2


def sun(pano, lat, lon):
    info = meta(pano)
    if not info["captured"]:
        return "the photo carries no capture time, so the sun cannot be placed; use shadows"
    lat, lon = float(lat), float(lon)
    local = dt.datetime.strptime(info["captured"], "%Y-%m-%d %H:%M:%S")
    exact = utc(info["captured"], info["offset"])
    out = []
    if exact:
        az, el = sun_position(lat, lon, exact)
        out.append(f"camera clock UTC{info['offset']} (recorded): sun azimuth {az:.0f}°, elevation {el:.0f}°")
    elif STAMP.search(Path(pano).stem) and abs(info["size"][0] / info["size"][1] - 2) < 0.05:  # a challenge panorama
        for zone, label in ((0, "Portugal winter"), (1, "Portugal summer / Spain-France winter"), (2, "Spain-France summer")):
            az, el = sun_position(lat, lon, local - dt.timedelta(hours=zone))
            out.append(f"if the camera clock was UTC+{zone} ({label}): sun azimuth {az:.0f}°, elevation {el:.0f}°")
    else:
        base = round(lon / 15)
        for zone in (base, base + 1):
            az, el = sun_position(lat, lon, local - dt.timedelta(hours=zone))
            out.append(f"if the camera clock was UTC{zone:+d} (time zone unknown): sun azimuth {az:.0f}°, elevation {el:.0f}°")
    if abs(info["size"][0] / info["size"][1] - 2) > 0.05:
        if info["heading"] is not None:
            out.append(f"the camera recorded a compass heading of {info['heading']:.0f}° (direction it faced)")
        return "\n".join(out + ["an ordinary photo: compare these with the shadows and the lit sides of things"])
    seen = sun_in_pano(pano)
    if seen:
        out.append(f"the brightest blob above the horizon (likely the sun) is at yaw {seen[0]:.0f}°, pitch {seen[1]:.0f}°."
                   " Heading of yaw 0 = sun azimuth - sun yaw (pick the clock that makes the elevation match).")
    else:
        out.append("no sun disc found in the panorama; use shadows instead")
    return "\n".join(out)


def main(argv):
    if not argv:
        sys.exit(__doc__)
    cmd, *a = argv
    if cmd == "view":
        print(view(*a))
    elif cmd == "zoom":
        print(zoom(*a))
    elif cmd == "find":
        print(json.dumps([{"lat": h[0], "lon": h[1], "name": h[2], "type": h[3]} for h in world(a[0])], ensure_ascii=False, indent=1))
    elif cmd == "geocode":
        hits = photon(a[0], limit=8, kinds=True) or [(lat, lon, label, "", "") for lat, lon, label in nominatim(a[0], 8)]
        print(json.dumps([{"lat": h[0], "lon": h[1], "name": h[2], "type": h[3]} for h in hits], ensure_ascii=False, indent=1))
    elif cmd == "near":
        print(json.dumps(surroundings(float(a[0]), float(a[1]), int(a[2]) if len(a) > 2 else 150), ensure_ascii=False))
    elif cmd == "sat":
        print(sat(*a))
    elif cmd == "sun":
        print(sun(*a))
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
