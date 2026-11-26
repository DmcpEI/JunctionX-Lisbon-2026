"""Processes a day of camera images for Banca: every planogram area of every image classified (empty / half / full)
by the evaluated model, and a display copy of each image with everything outside the shelf areas blurred and
dimmed, so shoppers and staff in the aisles cannot be recognised. The originals are not kept by the app.

    python banca/day.py data/train.zip data/validation.zip      # -> work/banca/day.json + work/banca/<camera>/<ts>.jpg

Sensei's images are not for publication: work/ is not in git.
"""
import io
import json
import shutil
import sys
import time
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(HERE))
from crops import CORNERS, PLANOGRAM, crop_area, images, load_planogram  # noqa: E402
from model import decide, probabilities  # noqa: E402

OUT = ROOT / "work" / "banca"
LISBON = timezone(timedelta(hours=1))  # the day is in June: Portugal is UTC+1
_NAMES = Path(getattr(sys, "_MEIPASS", ROOT / "data")) / "products-en.json"
NAMES = json.loads(_NAMES.read_text()) if _NAMES.exists() else {}
LABELS = ROOT / "data/validation-annotations.json"  # Sensei's labels, where available


def shelves_only(image, polygons):
    """The image with everything outside the shelf areas blurred and dimmed."""
    mask = Image.new("L", image.size, 0)
    draw = ImageDraw.Draw(mask)
    for poly in polygons:
        draw.polygon([tuple(p) for p in poly], fill=255)
    mask = mask.filter(ImageFilter.GaussianBlur(3))
    hidden = ImageEnhance.Brightness(image.filter(ImageFilter.GaussianBlur(18))).enhance(0.55)
    return Image.composite(image, hidden, mask)


def process(image, camera, areas):
    """-> {area_id: {level, value, p}} for one camera image."""
    crops = [crop_area(image, a["image_coordinates"])[0] for a in areas]
    out = {}
    for a, p in zip(areas, probabilities(crops)):
        level, value = decide(p)
        out[a["area_id"]] = {"level": level, "value": value, "p": [round(float(x), 3) for x in p]}
    return out


def empty_day(cameras):
    day = {"cameras": {}, "made": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    for cam, spec in cameras.items():
        day["cameras"][cam] = {"areas": [{"area_id": a["area_id"], "product_id": a["product_id"], "product": a["product_name"],
                                          "name": NAMES.get(a["product_name"], a["product_name"].lower()),
                                          "polygon": [a["image_coordinates"][k] for k in CORNERS]} for a in spec["products"]],
                               "images": []}
    return day


def main(zips):
    cameras = load_planogram()
    truth = json.loads(LABELS.read_text()) if LABELS.exists() else {}
    day = empty_day(cameras)
    OUT.mkdir(parents=True, exist_ok=True)
    shutil.copy(PLANOGRAM, OUT / "planogram.json")  # the day keeps the planogram it was read with
    started, n = time.time(), 0
    for path in zips:
        with zipfile.ZipFile(path) as archive:
            for camera, stamp, filename, info in images(archive):
                image = Image.open(io.BytesIO(archive.read(info))).convert("RGB")
                areas = cameras[camera]["products"]
                levels = process(image, camera, areas)
                for area_id, t in truth.get(camera, {}).get(filename, {}).items():  # Sensei's own labels, where they exist
                    if area_id in levels:
                        levels[area_id]["truth"] = t["stock_level"]
                folder = OUT / camera
                folder.mkdir(parents=True, exist_ok=True)
                shelves_only(image, [[a["image_coordinates"][k] for k in CORNERS] for a in areas]).save(folder / f"{stamp}.jpg", quality=84)
                when = datetime.fromtimestamp(int(stamp), LISBON)
                day["cameras"][camera]["images"].append({"ts": int(stamp), "time": when.strftime("%H:%M"), "file": f"{camera}/{stamp}.jpg",
                                                         "validation": filename in truth.get(camera, {}), "areas": levels})
                n += 1
                print(f"\r{n} images", end="", flush=True)
    for c in day["cameras"].values():
        c["images"].sort(key=lambda i: i["ts"])
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "day.json").write_text(json.dumps(day, ensure_ascii=False))
    print(f"\n{n} images, {sum(len(c['areas']) for c in day['cameras'].values())} areas, {time.time() - started:.0f} s -> {OUT}")


if __name__ == "__main__":
    main([Path(p) for p in sys.argv[1:]] or [ROOT / "data/train.zip", ROOT / "data/validation.zip"])
