"""Banca: the shelf monitor for the fruit and vegetable section. Listens on 127.0.0.1 only. The stock of every shelf
area comes from the 3 MB classifier (banca/model.py) on this computer; camera images are shown with everything
outside the shelves blurred, so nobody in the aisles can be recognised.

    python banca/day.py                  # once: process a day of images (Sensei's challenge data)
    python banca/server.py               # then open http://127.0.0.1:8769

Endpoints (JSON unless said; POST needs the header X-Banca: 1, which other websites cannot send):
  GET  /api/day                         cameras, shelf areas, every image of the day with the level of each area
  GET  /api/model                       the classifier's check on Sensei's labelled validation images
  GET  /images/<camera>/<ts>.jpg        an image of the day, aisles blurred
  GET  /api/crop/<camera>/<ts>/<area>   one shelf area, straightened (JPEG)
  GET  /api/actions | POST {area_id, ts, kind}   what staff marked as done
  POST /api/planogram raw JSON        the store's planogram (Sensei's planogram.json), needed before images
  POST /api/import   raw .zip body     more camera images (<camera>/<unix time>.jpg) -> {added}
"""
import io
import json
import os
import re
import sys
import threading
import urllib.parse
import zipfile
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from PIL import Image

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
BUNDLE = Path(getattr(sys, "_MEIPASS", HERE))
sys.path[:0] = [str(ROOT), str(HERE)]
import day as daymod  # noqa: E402
from crops import CORNERS, crop_area, images, load_planogram  # noqa: E402

STATIC = BUNDLE / "static"
HOME = Path(os.environ.get("BANCA_HOME") or (Path.home() / ("Library/Application Support/Banca" if sys.platform == "darwin" else ".banca")))
# the day read so far, its images and the planogram: in the repo's work/ when run from source, in the app's folder
DATA = Path(os.environ.get("BANCA_DATA") or (HOME / "day" if hasattr(sys, "_MEIPASS") else ROOT / "work" / "banca"))
LOCK = threading.Lock()
_MODEL = {}


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def planogram():
    """The store's planogram (Sensei's planogram.json): which product each shelf area holds, and where it is."""
    for path in (DATA / "planogram.json", ROOT / "data" / "planogram.json"):
        if path.exists():
            return load_planogram(path)
    raise FileNotFoundError("planogram.json")


def load_day():
    path = DATA / "day.json"
    if path.exists():
        return json.loads(path.read_text())
    try:  # a planogram but no images yet: the gondolas, empty
        return daymod.empty_day(planogram())
    except FileNotFoundError:
        return {"cameras": {}, "planogram": False}


def actions():
    path = HOME / "actions.json"
    return json.loads(path.read_text()) if path.exists() else []


def model_check():
    """The classifier on Sensei's 28 labelled validation images: the challenge's score and the per-level agreement."""
    if "value" in _MODEL:
        return _MODEL["value"]
    day = load_day()
    truth_pairs, levels = [], ("empty", "half", "full")
    for cam in day["cameras"].values():
        for img in cam["images"]:
            for a in img["areas"].values():
                if "truth" in a:
                    truth_pairs.append((a["truth"], a["level"]))
    if not truth_pairs:
        return {"areas": 0}
    from score import score
    truth = json.loads(daymod.LABELS.read_text())
    submission = {}
    for cam_id, cam in day["cameras"].items():
        for img in cam["images"]:
            if img.get("validation"):
                submission.setdefault(cam_id, {})[f"{img['ts']}.jpg"] = {
                    k: {"planogram_compliant": True, "stock_level": a["level"], "stock_value": a["value"]} for k, a in img["areas"].items()}
    value = {**score(truth, submission), "confusion": {t: {p: sum(1 for x, y in truth_pairs if x == t and y == p) for p in levels} for t in levels}}
    _MODEL["value"] = value
    return value


def import_zip(data):
    """Adds the camera images of a ZIP (<camera>/<unix time>.jpg, cameras of the planogram) to the day."""
    cameras = planogram()
    day = load_day()
    have = {(c, i["ts"]) for c, cam in day["cameras"].items() for i in cam["images"]}
    added = 0
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        for camera, stamp, filename, info in images(archive):
            if camera not in cameras or not stamp.isdigit() or (camera, int(stamp)) in have:
                continue
            image = Image.open(io.BytesIO(archive.read(info))).convert("RGB")
            areas = cameras[camera]["products"]
            levels = daymod.process(image, camera, areas)
            (DATA / camera).mkdir(parents=True, exist_ok=True)
            daymod.shelves_only(image, [[a["image_coordinates"][k] for k in CORNERS] for a in areas]).save(DATA / camera / f"{stamp}.jpg", quality=84)
            when = datetime.fromtimestamp(int(stamp), daymod.LISBON)
            day["cameras"][camera]["images"].append({"ts": int(stamp), "time": when.strftime("%H:%M"), "file": f"{camera}/{stamp}.jpg",
                                                     "validation": False, "areas": levels})
            added += 1
    for c in day["cameras"].values():
        c["images"].sort(key=lambda i: i["ts"])
    (DATA / "day.json").write_text(json.dumps(day, ensure_ascii=False))
    return added


class Handler(BaseHTTPRequestHandler):
    server_version = "Banca"

    def log_message(self, *args):
        pass

    def send(self, status, body=b"", kind="application/json", cache="no-store"):
        if not isinstance(body, bytes):
            body = json.dumps(body, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def error(self, status, message):
        self.send(status, {"error": message})

    def local_host(self):
        return (self.headers.get("Host") or "").rsplit(":", 1)[0] in ("127.0.0.1", "localhost")

    def do_GET(self):  # noqa: N802
        if not self.local_host():
            return self.error(403, "local only")
        path = urllib.parse.urlparse(self.path).path
        parts = [p for p in path.split("/") if p]
        try:
            if path == "/api/day":
                return self.send(200, load_day())
            if path == "/api/model":
                return self.send(200, model_check())
            if path == "/api/actions":
                return self.send(200, actions())
            if parts[:1] == ["images"] and len(parts) == 3 and re.fullmatch(r"\d+", parts[1]) and re.fullmatch(r"\d+\.jpg", parts[2]):
                return self.send(200, (DATA / parts[1] / parts[2]).read_bytes(), "image/jpeg", "max-age=3600")
            if parts[:2] == ["api", "crop"] and len(parts) == 5 and parts[2].isdigit() and parts[3].isdigit():
                cam = planogram()[parts[2]]
                area = next(a for a in cam["products"] if a["area_id"] == parts[4])
                crop, _ = crop_area(Image.open(DATA / parts[2] / f"{parts[3]}.jpg").convert("RGB"), area["image_coordinates"])
                buf = io.BytesIO()
                crop.save(buf, "JPEG", quality=88)
                return self.send(200, buf.getvalue(), "image/jpeg", "max-age=3600")
            if path.startswith("/api/"):
                return self.error(404, "not found")
            return self.static(path)
        except (FileNotFoundError, KeyError, StopIteration):
            return self.error(404, "not found")

    def static(self, path):
        path = "/index.html" if path in ("/", "") else path
        target = (STATIC / path.lstrip("/")).resolve()
        if not str(target).startswith(str(STATIC.resolve())) or not target.is_file():
            return self.error(404, "not found")
        kind = {".html": "text/html", ".css": "text/css", ".js": "text/javascript", ".svg": "image/svg+xml", ".png": "image/png"}.get(target.suffix, "application/octet-stream")
        return self.send(200, target.read_bytes(), kind + ("; charset=utf-8" if kind.startswith("text") else ""))

    def do_POST(self):  # noqa: N802
        if not self.local_host() or self.headers.get("X-Banca") != "1":
            return self.error(403, "local app only")
        path = urllib.parse.urlparse(self.path).path
        n = int(self.headers.get("Content-Length") or 0)
        if n > 500_000_000:
            return self.error(413, "too large")
        body = self.rfile.read(n)
        try:
            if path == "/api/actions":
                data = json.loads(body or b"{}")
                entry = {"t": now(), "area_id": str(data["area_id"])[:40], "ts": int(data["ts"]), "kind": str(data.get("kind", "done"))[:20]}
                with LOCK:
                    HOME.mkdir(parents=True, exist_ok=True)
                    log = actions() + [entry]
                    (HOME / "actions.json").write_text(json.dumps(log, indent=1))
                return self.send(200, entry)
            if path == "/api/planogram":
                plan = json.loads(body)
                if not plan.get("Frutas e Legumes", {}).get("cameras"):
                    return self.error(400, "not a planogram: expected {\"Frutas e Legumes\": {\"cameras\": ...}}")
                DATA.mkdir(parents=True, exist_ok=True)
                (DATA / "planogram.json").write_text(json.dumps(plan, ensure_ascii=False))
                return self.send(200, {"cameras": len(plan["Frutas e Legumes"]["cameras"])})
            if path == "/api/import":
                with LOCK:
                    added = import_zip(body)
                _MODEL.clear()
                return self.send(200, {"added": added})
            return self.error(404, "not found")
        except (ValueError, KeyError, zipfile.BadZipFile) as e:
            return self.error(400, str(e) or "bad request")


def serve(port):
    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8769
    print(f"Banca on http://127.0.0.1:{port}  (day from {DATA})")
    serve(port).serve_forever()
