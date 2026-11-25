"""Ordinary photos: what their metadata says (capture time, GPS, camera), turning any common format into a JPEG,
and writing a location back into a copy (geotagging).

    python photo.py some.jpg          # print its metadata
"""
import io
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta
from pathlib import Path

from PIL import Image, ImageOps

Image.MAX_IMAGE_PIXELS = 400_000_000
FORMATS = (".jpg", ".jpeg", ".png", ".heic", ".heif", ".webp", ".tif", ".tiff")
EXIF_IFD, GPS_IFD = 0x8769, 0x8825
STAMP = re.compile(r"(20\d{6})[_-]?(\d{6})")


def _deg(v, ref):
    d, m, s = (float(x) for x in v)
    deg = d + m / 60 + s / 3600
    return -deg if ref in ("S", "W") else deg


def meta(path):
    """{captured 'YYYY-MM-DD HH:MM:SS' (camera clock) | None, offset '+01:00' | None, gps (lat, lon) | None,
    heading degrees | None, camera 'Make Model' | None, size (w, h)} from EXIF, else the file name's time stamp."""
    img = Image.open(path)
    out = {"captured": None, "offset": None, "gps": None, "heading": None, "camera": None, "size": list(img.size)}
    exif = img.getexif()
    sub, gps = exif.get_ifd(EXIF_IFD), exif.get_ifd(GPS_IFD)
    when = sub.get(0x9003) or exif.get(0x0132)
    if when:
        try:
            out["captured"] = datetime.strptime(str(when).strip("\x00 ")[:19], "%Y:%m:%d %H:%M:%S").strftime("%Y-%m-%d %H:%M:%S")
        except ValueError:
            pass
    if sub.get(0x9011):
        out["offset"] = str(sub[0x9011]).strip("\x00 ")
    try:
        if gps.get(2) and gps.get(4):
            lat, lon = _deg(gps[2], gps.get(1, "N")), _deg(gps[4], gps.get(3, "E"))
            if (lat, lon) != (0.0, 0.0):
                out["gps"] = [round(lat, 7), round(lon, 7)]
        if gps.get(17) is not None:
            out["heading"] = round(float(gps[17]), 1)
    except (TypeError, ValueError, ZeroDivisionError):
        pass
    camera = " ".join(str(exif.get(t, "")).strip("\x00 ") for t in (0x010F, 0x0110)).strip()
    out["camera"] = camera or None
    if not out["captured"]:
        m = STAMP.search(Path(path).stem)
        if m:
            d, t = m.groups()
            out["captured"] = f"{d[:4]}-{d[4:6]}-{d[6:]} {t[:2]}:{t[2:4]}:{t[4:]}"
    return out


def utc(captured, offset):
    """The capture time in UTC when the camera recorded its time zone, else None."""
    m = re.fullmatch(r"([+-])(\d\d):?(\d\d)", offset or "")
    if not captured or not m:
        return None
    delta = timedelta(hours=int(m.group(2)), minutes=int(m.group(3))) * (1 if m.group(1) == "+" else -1)
    return datetime.strptime(captured, "%Y-%m-%d %H:%M:%S") - delta


def to_jpeg(src, dest):
    """Any supported image -> a JPEG at dest, metadata kept, pixels upright. HEIC goes through macOS `sips`."""
    src, dest = Path(src), Path(dest)
    if src.suffix.lower() in (".heic", ".heif"):
        subprocess.run(["sips", "-s", "format", "jpeg", "-s", "formatOptions", "92", str(src), "--out", str(dest)],
                       check=True, capture_output=True, timeout=120)
        src = dest  # sips keeps the rotation flag: straighten below like any other photo
    img = Image.open(src)
    if img.format == "JPEG" and img.getexif().get(0x0112, 1) == 1:
        if Path(src) != dest:
            shutil.copy(src, dest)  # already a plain, upright JPEG: keep the original bytes
        return dest
    upright = ImageOps.exif_transpose(img).convert("RGB")  # reads the rotation flag: before it is dropped below
    exif = img.getexif()
    exif.pop(0x0112, None)  # applied above, so it must not be applied twice
    upright.save(dest, "JPEG", quality=92, exif=exif.tobytes())
    return dest


def _same_quality(img):
    """Save options that keep a JPEG's compression; other images (an iPhone's MPO, PNG...) are re-encoded finely."""
    return {"quality": "keep", "subsampling": "keep"} if img.format == "JPEG" else {"quality": 95}


def without_gps(src, dest):
    """A copy with the GPS block removed (what the agent gets, so it investigates instead of reading the answer)."""
    img = Image.open(src)
    exif = img.getexif()
    if not exif.get_ifd(GPS_IFD):
        shutil.copy(src, dest)
        return dest
    del exif[GPS_IFD]
    img.save(dest, "JPEG", exif=exif.tobytes(), **_same_quality(img))
    return dest


def _rational(deg):
    deg = abs(deg)
    d = int(deg)
    m = int((deg - d) * 60)
    s = round(((deg - d) * 60 - m) * 60 * 10000)
    from PIL.TiffImagePlugin import IFDRational
    return (IFDRational(d, 1), IFDRational(m, 1), IFDRational(s, 10000))


def geotag(src, lat, lon):
    """JPEG bytes of src with lat/lon written into its EXIF GPS block; the picture itself is not re-compressed."""
    img = Image.open(src)
    exif = img.getexif()
    gps = exif.get_ifd(GPS_IFD)
    gps.clear()
    gps.update({0: b"\x02\x03\x00\x00", 1: "N" if lat >= 0 else "S", 2: _rational(lat), 3: "E" if lon >= 0 else "W",
                4: _rational(lon)})
    buf = io.BytesIO()
    img.save(buf, "JPEG", exif=exif.tobytes(), **_same_quality(img))
    return buf.getvalue()


if __name__ == "__main__":
    if len(sys.argv) > 1:
        print(meta(sys.argv[1]))
    else:  # self-check: write a location, read it back
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "a.jpg"
            Image.new("RGB", (64, 48), "teal").save(p)
            (Path(tmp) / "b.jpg").write_bytes(geotag(p, 38.7223, -9.1393))
            m = meta(Path(tmp) / "b.jpg")
            assert abs(m["gps"][0] - 38.7223) < 1e-5 and abs(m["gps"][1] + 9.1393) < 1e-5, m
            without_gps(Path(tmp) / "b.jpg", Path(tmp) / "c.jpg")
            assert meta(Path(tmp) / "c.jpg")["gps"] is None
            assert utc("2026-05-10 12:00:00", "+01:00") == datetime(2026, 5, 10, 11, 0)
            side = Image.new("RGB", (64, 48), "teal")  # a portrait photo stored sideways with a rotation flag
            ex = side.getexif()
            ex[0x0112] = 6
            side.save(Path(tmp) / "d.png", exif=ex.tobytes())
            to_jpeg(Path(tmp) / "d.png", Path(tmp) / "e.jpg")
            e = Image.open(Path(tmp) / "e.jpg")
            assert e.size == (48, 64) and e.getexif().get(0x0112) is None, (e.size, e.getexif().get(0x0112))
        print("ok")
