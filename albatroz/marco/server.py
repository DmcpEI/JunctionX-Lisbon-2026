"""Marco: where was this photo taken? The local app around the Albatroz solver and the Claude agent. Listens on
127.0.0.1 only; photos and everything read from them stay in a folder on this computer. What leaves it: map look-ups
(OpenStreetMap services, satellite tiles), a link you paste, and, when you press "Investigate", one photo's views,
sent to Claude through your own `claude` login.

    python marco/server.py            # then open http://127.0.0.1:8768

Two modes per case: "open" (any photo, anywhere: the default) and "challenge" (the JunctionX 2026 panoramas, with the
challenge's Portugal fallback, scoring and correction factors).

Endpoints (JSON unless said; every POST/DELETE needs the header X-Marco: 1, which other websites cannot send):
  GET    /api/status
  GET    /api/settings | POST {watch, auto_read}    a watched folder: new photos there are added by themselves
  GET    /api/cases                                  the library (no evidence)
  POST   /api/cases            raw image body, header X-Name: file name (JPEG, PNG, HEIC, WebP, TIFF)  -> {id}
  POST   /api/import/url       {url}                 an image link, or a web page's preview image      -> {id}
  POST   /api/import/paths     {paths}               files on this computer (the Mac app's file picker) -> {ids}
  POST   /api/import/junctionx                       the organisers' sets and answer key, if this is the repo
  GET    /api/cases/<id>                             evidence, candidates, answer, agent steps
  GET    /api/cases/<id>/image.jpg | thumb.jpg | file?path=   (file: images the agent produced)
  POST   /api/cases/<id>   {urban, special, choice}  labels, a picked answer
  POST   /api/cases/<id>/analyse                     -> {job}  text, scene, look-alikes (on this Mac)
  POST   /api/cases/<id>/agent  {ask}                -> {job}  Claude, sandboxed
  POST   /api/cases/<id>/reply  {answer} | {cue}     -> {job}  answering its question | a hint (challenge: x0.95 | x0.8)
  POST   /api/cases/<id>/pin    {lat, lon, name}     a human-placed point (challenge: x0.5);  DELETE to remove
  POST   /api/cases/<id>/confirm {lat?, lon?}        the location is known: confirmed;        DELETE to undo
  GET    /api/cases/<id>/report.html | geojson | geotagged.jpg | log.json
  DELETE /api/cases/<id>
  GET    /api/jobs/<job>
  GET    /api/geocode?q=                             place search
  GET    /api/twins                                  far-apart places that look alike
  GET    /api/export.csv                             challenge answers, 10 ranked points each
"""
import base64
import csv
import html
import io
import ipaddress
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent  # the solver (albatroz/)
BUNDLE = Path(getattr(sys, "_MEIPASS", HERE))  # inside the packaged Mac app, files live in the bundle
HOME = Path(os.environ.get("MARCO_HOME") or (Path.home() / ("Library/Application Support/Marco" if sys.platform == "darwin" else ".marco")))
if getattr(sys, "frozen", False):  # the agent's zooms and satellite tiles go to the library, not into the bundle
    os.environ.setdefault("MARCO_FILES", str(HOME / "agent_files"))
sys.path.insert(0, str(ROOT))
import agent  # noqa: E402
import geo  # noqa: E402
import photo  # noqa: E402
from retrieve import YAWS, distance as print_distance, feature_print  # noqa: E402
from score import MAX_ENTRY_SUM, haversine, panorama_score, theta  # noqa: E402
from scene import read_scene  # noqa: E402
from solve import agent_candidates, pick, priors, weigh  # noqa: E402
from tools import tile  # noqa: E402
from views import load, perspective, read_all, read_text  # noqa: E402

STATIC = BUNDLE / "static"
CASES = HOME / "cases"
SETTINGS = HOME / "settings.json"
if not (ROOT / "work").is_dir():  # from the repo, share the solver's map cache; elsewhere keep it with the library
    geo.CACHE = HOME / "cache"
OLLAMA = "http://localhost:11434"
SCENE_MODEL = "gemma4:e4b"
MAX_UPLOAD = 100_000_000
JOBS, BUSY = {}, {}
LOCK = threading.RLock()
AGREE_M = 1000  # metadata and investigation "agree" within this distance


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# ---------------------------------------------------------------- the library

def folder(cid):
    if not re.fullmatch(r"[\w.-]+", cid or ""):
        raise FileNotFoundError(cid)
    return CASES / cid


def read(cid):
    return json.loads((folder(cid) / "case.json").read_text())


def write(case):
    with LOCK:
        path = folder(case["id"]) / "case.json"
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(case, ensure_ascii=False, indent=1))
        tmp.replace(path)


def update(cid, fn):
    """Read, change and save a case under the lock (jobs and requests write the same file)."""
    with LOCK:
        case = read(cid)
        fn(case)
        write(case)
        return case


def event(case, actor, kind, **data):
    case.setdefault("log", []).append({"t": now(), "actor": actor, "kind": kind, **data})


def thumbnail(src, dest):
    img = Image.open(src)
    img.draft("RGB", (1280, 1280))  # decode a smaller JPEG directly: much faster for big photos
    img = img.convert("RGB")
    img.thumbnail((640, 640))
    img.save(dest, quality=82)


def sniff(data):
    """The image format from its first bytes (the name's extension is not trusted)."""
    if data[:3] == b"\xff\xd8\xff":
        return ".jpg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return ".png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return ".webp"
    if data[4:8] == b"ftyp" and data[8:12] in (b"heic", b"heix", b"mif1", b"msf1", b"hevc", b"heim", b"heis"):
        return ".heic"
    if data[:4] in (b"II*\x00", b"MM\x00*"):
        return ".tif"
    return None


def new_case(name, src, mode="open", convert=True, urban=True, **extra):
    """A case for one image. convert: keep a JPEG copy in the case folder (anything added by the user); otherwise
    the original is referenced where it is (the JunctionX import)."""
    ascii_ = unicodedata.normalize("NFKD", Path(name).stem).encode("ascii", "ignore").decode()
    stem = re.sub(r"[^A-Za-z0-9_.-]+", "-", ascii_).strip("-.")[:80] or "photo"
    with LOCK:
        cid, n = stem, 1
        while (CASES / cid).exists():
            n += 1
            cid = f"{stem}-{n}"
        f = CASES / cid
        f.mkdir(parents=True)
    try:
        path = photo.to_jpeg(src, f / "image.jpg") if convert else Path(src)
        info = photo.meta(path)
        thumbnail(path, f / "thumb.jpg")
    except Exception:
        shutil.rmtree(f, ignore_errors=True)
        raise
    w, h = info["size"]
    case = {"id": cid, "name": name, "path": str(path), "added": now(), "captured": info["captured"], "size": [w, h],
            "kind": "pano" if abs(w / h - 2) < 0.05 else "photo", "mode": mode,
            "meta": {k: info[k] for k in ("gps", "heading", "camera", "offset")},
            "urban": urban, "special": False, "truth": None, "known": False, "sets": [], "choice": None, "pin": None,
            "help": {"cues": [], "questions": []}, "log": [], **extra}
    event(case, "human", "added", file=name, source=extra.get("source", "file"))
    write(case)
    return case


def add_bytes(data, name, **extra):
    suffix = sniff(data)
    if not suffix:
        raise ValueError("not an image Marco can read (JPEG, PNG, HEIC, WebP or TIFF)")
    CASES.mkdir(parents=True, exist_ok=True)
    tmp = CASES / f".in-{uuid.uuid4().hex}{suffix}"
    tmp.write_bytes(data)
    try:
        return new_case(name if Path(name).suffix else name + suffix, tmp, **extra)
    finally:
        tmp.unlink(missing_ok=True)


def cases():
    out = []
    for p in sorted(CASES.glob("*/case.json")) if CASES.exists() else []:
        try:
            c = json.loads(p.read_text())
        except (OSError, ValueError):
            continue
        c.setdefault("mode", "challenge")  # libraries from before open mode
        c.setdefault("kind", "pano")
        c.setdefault("meta", {})
        out.append(c)
    return out


def load_case(cid):
    c = read(cid)
    c.setdefault("mode", "challenge")
    c.setdefault("kind", "pano")
    c.setdefault("meta", {})
    return c


def references(exclude=None):
    """Located images the solver may learn from: their positions are the fallback, their looks the look-alikes."""
    return [c for c in cases() if c["known"] and c["truth"] and c["id"] != exclude]


_PRINTS = {}


def prints(case):
    p = folder(case["id"]) / "prints.npy"
    if not p.exists():
        return None
    if p not in _PRINTS:
        _PRINTS[p] = np.load(p)
    return _PRINTS[p]


def neighbours(case, refs, k=3):
    q = prints(case)
    if q is None:
        return []
    scored = []
    for r in refs:
        v = prints(r)
        if v is not None:
            scored.append((print_distance(q, v), {"file": r["id"], "lat": r["truth"]["lat"], "lon": r["truth"]["lon"],
                                                  "urban": r["urban"], "notes": r["truth"].get("notes") or r["name"]}))
    return sorted(scored, key=lambda x: x[0])[:k]


def evidence(case):
    f = folder(case["id"])
    get = lambda name: json.loads((f / name).read_text()) if (f / name).exists() else None  # noqa: E731
    return get("ocr.json"), get("scene.json"), agent_candidates(None, f / "agent" / "answer.json")


def factor(case):
    if case["mode"] != "challenge":
        return 1.0
    h = case["help"]
    return 0.8 ** len(h["cues"]) * 0.95 ** len(h["questions"]) * (0.5 if case.get("pin") else 1.0)


def solved(case, refs=None):
    """Candidates and the chosen point. Challenge: with the expected score, and the real one when the truth is
    known. Open: Claude's candidates only (no fallback guess), checked against the photo's own GPS when it has one."""
    if case["mode"] == "open":
        return solved_open(case)
    refs = references(case["id"]) if refs is None else [r for r in refs if r["id"] != case["id"]]
    base = priors("habits", case["urban"], [{"lat": r["truth"]["lat"], "lon": r["truth"]["lon"], "urban": r["urban"]} for r in refs])
    ocr, scene, agent_c = evidence(case)
    near = neighbours(case, refs)
    cands = weigh(case["urban"], base, ocr, scene, near, agent_c)
    best, exp_theta = pick(cands, case["urban"])
    source = "solver"
    if case.get("pin"):
        best, source = (case["pin"]["lat"], case["pin"]["lon"]), "your pin"
    elif case.get("choice"):
        best, source = tuple(case["choice"]), "your choice"
    if source != "solver":
        exp_theta = sum(w * theta(haversine(best, q), case["urban"]) for q, w, _ in cands)
    radius = 100 if case["urban"] else 10000
    out = {"candidates": [{"lat": p[0], "lon": p[1], "p": round(w, 4), "why": why, "kind": kind_of(why)} for p, w, why in cands],
           "answer": {"lat": best[0], "lon": best[1], "source": source},
           "confidence": round(sum(w for p, w, _ in cands if haversine(p, best) <= radius), 3), "radius": radius,
           "factor": factor(case), "prior": "your located panoramas" if refs else "generic (Lisbon / central Portugal)",
           "expected": round(MAX_ENTRY_SUM * exp_theta * factor(case) * (3 if case["special"] else 1))}
    if case["truth"]:
        t = (case["truth"]["lat"], case["truth"]["lon"])
        out["score"] = round(panorama_score([best] * 10, t, case["urban"], len(case["help"]["cues"]),
                                            len(case["help"]["questions"]), bool(case.get("pin")), case["special"]))
        out["error_m"] = round(haversine(best, t))
    return out


def solved_open(case):
    _, _, agent_c = evidence(case)
    cands = [(p, w, why) for p, w, why in agent_c or [] if w > 0]
    out = {"candidates": [{"lat": p[0], "lon": p[1], "p": round(w, 4), "why": why[len("agent: "):], "kind": "agent"} for p, w, why in cands],
           "answer": None, "confidence": None, "radius": AGREE_M, "factor": 1.0}
    best, source = None, None
    if case.get("known") and case.get("truth"):
        best, source = (case["truth"]["lat"], case["truth"]["lon"]), "confirmed"
    elif case.get("pin"):
        best, source = (case["pin"]["lat"], case["pin"]["lon"]), "your pin"
    elif case.get("choice"):
        best, source = tuple(case["choice"]), "your choice"
    elif cands:
        best, source = max(cands, key=lambda c: sum(w for q, w, _ in cands if haversine(c[0], q) <= AGREE_M))[0], "Claude"
    elif case["meta"].get("gps"):
        best, source = tuple(case["meta"]["gps"]), "photo metadata"
    if best:
        out["answer"] = {"lat": best[0], "lon": best[1], "source": source}
        if cands:
            out["confidence"] = round(min(1.0, sum(w for q, w, _ in cands if haversine(best, q) <= AGREE_M)), 3)
    gps = case["meta"].get("gps")
    if gps and cands:  # the verification: does the photo's own location match what the investigation found?
        top = max(cands, key=lambda c: sum(w for q, w, _ in cands if haversine(c[0], q) <= AGREE_M))[0]
        d = haversine(tuple(gps), top)
        out["check"] = {"distance_m": round(d), "verdict": "agrees" if d <= AGREE_M else "close" if d <= 25000 else "disagrees"}
    return out


def kind_of(why):
    return ("agent" if why.startswith("agent") else "text" if why.startswith("text") else
            "similar" if why.startswith("looks like") else "prior")


def summary(case, refs):
    s = solved(case, refs)
    f = folder(case["id"])
    return {**{k: case[k] for k in ("id", "name", "captured", "urban", "special", "known", "sets", "truth", "mode", "kind", "added")},
            "gps": bool(case["meta"].get("gps")), "expected": s.get("expected"), "score": s.get("score"),
            "error_m": s.get("error_m"), "answer": s["answer"], "confidence": s.get("confidence"), "check": s.get("check"),
            "place": agent_place(case) or case.get("place", {}).get("name"),
            "has": {"text": (f / "ocr.json").exists(), "scene": (f / "scene.json").exists(),
                    "prints": (f / "prints.npy").exists(), "agent": (f / "agent" / "answer.json").exists()},
            "busy": BUSY.get(case["id"])}


def agent_place(case):
    path = folder(case["id"]) / "agent" / "answer.json"
    if case["mode"] != "open" or case.get("known") or case.get("pin") or case.get("choice") or not path.exists():
        return None
    return json.loads(path.read_text()).get("place")


def place_name(case, answer):
    """The answer's place name: Claude's own name for it when the answer is Claude's, else looked up (OpenStreetMap)
    once per point and kept with the case."""
    if not answer:
        return None
    path = folder(case["id"]) / "agent" / "answer.json"
    if answer["source"] == "Claude" and path.exists():
        named = json.loads(path.read_text()).get("place")
        if named:
            return str(named)[:120]
    at = [round(answer["lat"], 5), round(answer["lon"], 5)]
    if case.get("place", {}).get("at") == at:
        return case["place"]["name"]
    name = geo.reverse(*at)
    update(case["id"], lambda c: c.update(place={"at": at, "name": name}))
    return name


# ---------------------------------------------------------------- jobs

def job(cid, target, *args):
    with LOCK:
        if BUSY.get(cid):
            raise ValueError("this photo is already being worked on")
        jid = uuid.uuid4().hex
        JOBS[jid] = {"state": "running", "stage": "start", "case": cid}
        BUSY[cid] = jid

    def run():
        try:
            target(JOBS[jid], cid, *args)
            JOBS[jid]["state"] = "done"
        except Exception as error:  # noqa: BLE001  a broken input must not kill the app
            JOBS[jid].update(state="error", error=f"{type(error).__name__}: {error}")
        finally:
            BUSY.pop(cid, None)
    threading.Thread(target=run, daemon=True).start()
    return jid


def run_analyse(state, cid):
    case = load_case(cid)
    f = folder(cid)
    img = load(case["path"])
    pano = case["kind"] == "pano"
    if not (f / "ocr.json").exists():
        state["stage"] = "text"
        if pano:
            texts = [{"text": t, "conf": round(c, 2), "yaw": y, "pitch": p} for t, c, y, p in read_all(img)]
        else:
            h, w = img.shape[:2]
            texts = [{"text": t, "conf": round(c, 2), "x": round((x + bw / 2) / w, 4), "y": round((y + bh / 2) / h, 4)}
                     for t, c, x, y, bw, bh in read_text(img)]
        (f / "ocr.json").write_text(json.dumps({"texts": texts}, ensure_ascii=False))
    if case["mode"] == "challenge" and not (f / "scene.json").exists() and case["captured"] and SCENE_MODEL in ollama_models():
        state["stage"] = "scene"
        scene = read_scene(img, case["captured"], case["urban"], SCENE_MODEL)
        if "error" not in scene:  # a cut-off answer is not kept, so the next read tries again
            (f / "scene.json").write_text(json.dumps(scene, ensure_ascii=False))
    if not (f / "prints.npy").exists():
        state["stage"] = "prints"
        views = [perspective(img, yaw, 0, 90, 512, 384) for yaw in YAWS] if pano else [img]
        np.save(f / "prints.npy", np.stack([feature_print(v) for v in views]))
    state["stage"] = "candidates"
    s = solved(load_case(cid))  # geocodes the text once, so the map look-ups are cached before the page asks
    update(cid, lambda c: event(c, "local", "analysed", answer=s["answer"], expected=s.get("expected")))


def run_agent(state, cid, ask, message=None):
    case = load_case(cid)
    if not (folder(cid) / "ocr.json").exists():  # the text read on this Mac goes into the prompt: read it first
        state["stage"] = "text"
        run_analyse(state, cid)
    case = load_case(cid)
    work = folder(cid) / "agent"
    state["stage"] = "agent"
    ocr, _, _ = evidence(case)
    if message is None:
        shutil.rmtree(work, ignore_errors=True)
        answer = agent.session(work, case["path"], case["name"], case["captured"], case["urban"], ocr, ask=ask,
                               mode=case["mode"], pano=case["kind"] == "pano", info=case["meta"])
    else:
        answer = agent.resume(work, case["path"], case["name"], message, ask=ask, mode=case["mode"])
    if answer.get("failed"):
        raise RuntimeError("Claude did not finish (usage limit, timeout or no answer); try again later")

    def record(c):
        event(c, "agent", "answer", candidates=answer.get("candidates", [])[:10], summary=answer.get("summary"),
              question=answer.get("question"))
    update(cid, record)


# ---------------------------------------------------------------- outside tools

def ollama_models():
    try:
        with urllib.request.urlopen(f"{OLLAMA}/api/tags", timeout=1.5) as r:
            return [m["name"] for m in json.load(r).get("models", [])]
    except OSError:
        return []


_CLAUDE = {}


def claude_status():
    """Whether the `claude` command is installed and logged in, and how (a subscription costs nothing extra)."""
    if "at" in _CLAUDE and (datetime.now() - _CLAUDE["at"]).seconds < 300:
        return _CLAUDE["value"]
    value = {"installed": bool(shutil.which("claude")), "logged_in": False, "method": None}
    if value["installed"]:
        try:
            r = subprocess.run(["claude", "auth", "status"], capture_output=True, text=True, timeout=20)
            info = json.loads(r.stdout)
            value.update(logged_in=bool(info.get("loggedIn")), method=info.get("authMethod"))
        except (OSError, ValueError, subprocess.TimeoutExpired):
            pass
    _CLAUDE.update(at=datetime.now(), value=value)
    return value


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def public_url(url):
    """Refuses anything but http(s) to a public address (a pasted link must not reach this computer's network)."""
    u = urllib.parse.urlparse(url)
    if u.scheme not in ("http", "https") or not u.hostname:
        raise ValueError("paste an http(s) link")
    for info in socket.getaddrinfo(u.hostname, u.port or (443 if u.scheme == "https" else 80)):
        ip = ipaddress.ip_address(info[4][0])
        if not ip.is_global:
            raise ValueError("that link points inside your network")
    return url


def download(url, depth=0):
    """-> (bytes, name). An image link, or a page whose preview image (og:image) is taken instead."""
    opener = urllib.request.build_opener(_NoRedirect, urllib.request.HTTPSHandler(context=geo.SSL))
    for _ in range(4):  # follow redirects by hand, checking each hop
        req = urllib.request.Request(public_url(url), headers={"User-Agent": "Marco/1.0 (photo locator app; github.com/DmcpEI)"})
        try:
            r = opener.open(req, timeout=30)
        except urllib.error.HTTPError as e:
            if e.code in (301, 302, 303, 307, 308) and e.headers.get("Location"):
                url = urllib.parse.urljoin(url, e.headers["Location"])
                continue
            raise ValueError(f"the link answered {e.code}")
        with r:
            data = r.read(MAX_UPLOAD + 1)
            kind = r.headers.get("Content-Type", "")
        if len(data) > MAX_UPLOAD:
            raise ValueError("too large")
        if sniff(data):
            name = Path(urllib.parse.urlparse(url).path).name or "image"
            return data, urllib.parse.unquote(name)[:80]
        if "html" in kind and depth == 0:
            text = data[:2_000_000].decode("utf-8", "replace")
            m = (re.search(r'<meta[^>]+(?:property|name)=["\'](?:og:image|twitter:image)(?::src)?["\'][^>]+content=["\']([^"\']+)', text, re.I)
                 or re.search(r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+(?:property|name)=["\'](?:og:image|twitter:image)', text, re.I))
            if m:
                return download(urllib.parse.urljoin(url, html.unescape(m.group(1))), 1)
            raise ValueError("no image on that page")
        raise ValueError("that link is not an image")
    raise ValueError("too many redirects")


def twins(limit=24):
    """Pairs of located images that look alike to the feature prints but lie far apart."""
    located = [c for c in cases() if c["truth"] and (folder(c["id"]) / "prints.npy").exists()]
    vecs = [prints(c) for c in located]
    pairs = []
    for i in range(len(located)):
        for j in range(i + 1, len(located)):
            a, b = located[i], located[j]
            km = haversine((a["truth"]["lat"], a["truth"]["lon"]), (b["truth"]["lat"], b["truth"]["lon"])) / 1000
            if km >= 20:
                pairs.append((print_distance(vecs[i], vecs[j]), km, a, b))
    pairs.sort(key=lambda x: x[0])
    side = lambda c: {"id": c["id"], "name": c["name"], "notes": c["truth"].get("notes"), "lat": c["truth"]["lat"],  # noqa: E731
                      "lon": c["truth"]["lon"], "urban": c["urban"]}
    return [{"distance": round(d, 3), "km": round(km, 1), "a": side(a), "b": side(b)} for d, km, a, b in pairs[:limit]]


def import_junctionx():
    """The organisers' panoramas (referenced, not copied), with the answer key: the warm-up and second training sets
    become located references, the scoring run stays to be solved (its truth is kept only to score your answers)."""
    by_file = {}
    for k in json.loads((ROOT / "data/key/locations.json").read_text()):
        by_file.setdefault(k["file"], []).append(k)  # four images were handed out both for training and in the run
    have = {c["path"] for c in cases()}
    added = 0
    for file, ks in by_file.items():
        src = ROOT / "data/panoramas" / file
        if not src.exists() or str(src) in have:
            continue
        k = min(ks, key=lambda x: x["stage"])
        sets = sorted({s for x in ks for s in [{1: "warm-up", 2: "training", 3: "scoring run"}.get(x["stage"], "live")] + x.get("sets", [])})
        case = new_case(file, src, "challenge", False, k["urban"], special=any(x["special"] for x in ks),
                        known=k["stage"] in (1, 2), truth={"lat": k["lat"], "lon": k["lon"], "notes": k["notes"]},
                        sets=sets, source="JunctionX 2026")
        f, stem = folder(case["id"]), k["file"][:-4]
        for src_, dest in ((ROOT / "work/ocr" / f"{stem}.json", "ocr.json"), (ROOT / "work/scene" / f"{stem}.gemma4_e4b.json", "scene.json"),
                           (ROOT / "work/prints" / f"{stem}.npy", "prints.npy")):
            if src_.exists():
                shutil.copy(src_, f / dest)
        if (ROOT / "work/agent" / stem / "answer.json").exists():  # the evaluation's Claude runs, with their logs
            shutil.copytree(ROOT / "work/agent" / stem, f / "agent")
        added += 1
    return added


def interaction_log(case):
    """Everything that happened on this image: human actions, local readings, and every message of every Claude
    session (stream-json, verbatim)."""
    log_path = folder(case["id"]) / "agent" / "log.jsonl"
    sessions = []
    if log_path.exists():
        for line in log_path.read_text().splitlines():
            try:
                sessions.append(json.loads(line))
            except ValueError:
                continue
    s = solved(case)
    a = [s["answer"]["lat"], s["answer"]["lon"]] if s["answer"] else None
    out = {"image": case["name"], "captured": case["captured"], "answer": [a] * 10 if a else [],
           "cues": case["help"]["cues"], "questions": case["help"]["questions"], "text_location": case.get("pin"),
           "events": case.get("log", []), "agent_messages": sessions}
    if case["mode"] == "challenge":
        out.update(label="Urban" if case["urban"] else "non-Urban", special=case["special"], correction_factor=s["factor"])
    return out


# ---------------------------------------------------------------- exports

def static_map(lat, lon, zoom=15, size=3):
    """A small satellite map around the point, the point marked: PNG bytes (Esri World Imagery tiles)."""
    import math
    n = 2 ** zoom
    fx = (lon + 180) / 360 * n
    fy = (1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * n
    cx, cy, half = int(fx), int(fy), size // 2
    img = Image.new("RGB", (256 * size, 256 * size))
    for dx in range(-half, half + 1):
        for dy in range(-half, half + 1):
            img.paste(tile(zoom, cx + dx, cy + dy), ((dx + half) * 256, (dy + half) * 256))
    px, py = (fx - cx + half) * 256, (fy - cy + half) * 256
    d = ImageDraw.Draw(img)
    d.ellipse((px - 9, py - 9, px + 9, py + 9), outline="white", width=4)
    d.ellipse((px - 6, py - 6, px + 6, py + 6), fill="#0e7c74")
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


def data_uri(path_or_bytes, size=900):
    if isinstance(path_or_bytes, bytes):
        return "data:image/png;base64," + base64.b64encode(path_or_bytes).decode()
    img = Image.open(path_or_bytes)
    img.draft("RGB", (size * 2, size * 2))
    img = img.convert("RGB")
    img.thumbnail((size, size))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=80)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()


def report(case):
    """A self-contained, printable page: the photo, where it was taken, how sure, and the evidence trail."""
    s = solved(case)
    a = s["answer"]
    esc = html.escape
    steps = agent.steps(folder(case["id"]) / "agent")
    answer_json = folder(case["id"]) / "agent" / "answer.json"
    summary_ = json.loads(answer_json.read_text()).get("summary", "") if answer_json.exists() else ""
    place = place_name(case, a) if a else None
    try:
        smap = data_uri(static_map(a["lat"], a["lon"], 17)) if a else ""
    except OSError:
        smap = ""
    check = s.get("check")
    rows = []
    shown = 0
    for st in steps:
        if st["kind"] in ("look", "write"):
            continue
        img = ""
        if st.get("image") and shown < 12 and Path(st["image"]).exists():
            img, shown = f'<img src="{data_uri(st["image"], 420)}" alt="">', shown + 1
        rows.append(f'<li class="{esc(st["kind"])}"><span>{esc(st["text"])}</span>{img}</li>')
    cands = "".join(f'<tr><td>{c["p"] * 100:.0f}%</td><td>{c["lat"]:.5f}, {c["lon"]:.5f}</td><td>{esc(c["why"])}</td></tr>'
                    for c in sorted(s["candidates"], key=lambda c: -c["p"])[:10] if c["kind"] != "prior")
    verdict = ""
    if check:
        verdict = {"agrees": "The photo's own GPS agrees with the investigation",
                   "close": "The photo's own GPS is close to the investigation's answer",
                   "disagrees": "The photo's own GPS does NOT match the investigation"}[check["verdict"]] + \
                  (f" ({check['distance_m']} m apart)." if check["distance_m"] < 1000 else f" ({check['distance_m'] / 1000:.1f} km apart).")
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Where was {esc(case['name'])} taken?</title><style>
body{{font:15px/1.55 system-ui,-apple-system,sans-serif;color:#15232a;max-width:860px;margin:32px auto;padding:0 16px}}
h1{{font-size:24px;margin:0 0 4px}} .sub{{color:#62747b;font-size:13px}} .grid{{display:grid;grid-template-columns:1fr 1fr;gap:16px;margin:20px 0}}
img{{max-width:100%;border-radius:8px;display:block}} .card{{border:1px solid #dfe6e5;border-radius:10px;padding:16px}}
.big{{font-size:20px;font-weight:650}} table{{border-collapse:collapse;width:100%;font-size:13px}} td{{border-top:1px solid #e6ecec;padding:6px 8px;vertical-align:top}}
ol{{padding-left:20px;font-size:13px}} li{{margin:6px 0}} li img{{max-width:320px;margin-top:4px}} .note span{{white-space:pre-wrap}}
.warn{{color:#b3261e;font-weight:600}} .ok{{color:#2b7a4b;font-weight:600}} @media print{{body{{margin:0}}}}
</style></head><body>
<h1>{esc(place or (f"{a['lat']:.5f}, {a['lon']:.5f}" if a else "Not located yet"))}</h1>
<div class="sub">{esc(case['name'])}{' · taken ' + esc(case['captured']) if case['captured'] else ''}{' · ' + esc(case['meta'].get('camera') or '') if case['meta'].get('camera') else ''} · report made by Marco {esc(now()[:10])}</div>
<div class="grid"><img src="{data_uri(case['path'])}" alt="the photo">{f'<img src="{smap}" alt="satellite map of the answer">' if smap else ''}</div>
<div class="card">{f'<div class="big">{a["lat"]:.6f}, {a["lon"]:.6f}</div><div class="sub">answer from {esc(a["source"])}' + (f' · confidence {s["confidence"] * 100:.0f}% within {AGREE_M // 1000} km' if s.get("confidence") is not None and case["mode"] == "open" else "") + '</div>' if a else 'No answer yet.'}
{f'<p class="{"ok" if check["verdict"] == "agrees" else "warn"}">{esc(verdict)}</p>' if check else ''}
{f'<p>{esc(summary_)}</p>' if summary_ else ''}</div>
{f'<h2>Candidates</h2><table>{cands}</table>' if cands else ''}
{f'<h2>How it was found</h2><ol>{"".join(rows)}</ol>' if rows else ''}
<p class="sub">Investigation by Claude (Anthropic) through Claude Code, with OpenStreetMap data and Esri World Imagery. Check the evidence before relying on it.</p>
</body></html>"""


def geojson(case):
    s = solved(case)
    feats = []
    if s["answer"]:
        feats.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": [s["answer"]["lon"], s["answer"]["lat"]]},
                      "properties": {"role": "answer", "source": s["answer"]["source"], "image": case["name"],
                                     "captured": case["captured"], "place": case.get("place", {}).get("name")}})
    for c in s["candidates"]:
        if c["kind"] != "prior":
            feats.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": [c["lon"], c["lat"]]},
                          "properties": {"role": "candidate", "probability": c["p"], "evidence": c["why"]}})
    if case["meta"].get("gps"):
        g = case["meta"]["gps"]
        feats.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": [g[1], g[0]]}, "properties": {"role": "photo metadata"}})
    return {"type": "FeatureCollection", "features": feats}


# ---------------------------------------------------------------- settings and the watched folder

def settings():
    try:
        return {"watch": None, "auto_read": True, **json.loads(SETTINGS.read_text())}
    except (OSError, ValueError):
        return {"watch": None, "auto_read": True}


def watcher():
    """Adds photos that appear in the watched folder (only new ones: what was there when watching began is left)."""
    seen, watching = set(), None
    while True:
        time.sleep(4)
        try:
            s = settings()
            w = Path(s["watch"]).expanduser() if s.get("watch") else None
            if not w or not w.is_dir():
                watching = None
                continue
            files = {p for p in w.iterdir() if p.suffix.lower() in photo.FORMATS and p.is_file()}
            if w != watching:
                seen, watching = files, w
                continue
            for p in sorted(files - seen):
                if time.time() - p.stat().st_mtime < 2:  # still being written
                    continue
                seen.add(p)
                case = new_case(p.name, p, source="watched folder")
                if s.get("auto_read"):
                    job(case["id"], run_analyse)
        except Exception:  # noqa: BLE001  a bad file must not stop watching
            continue


# ---------------------------------------------------------------- HTTP

class Handler(BaseHTTPRequestHandler):
    server_version = "Marco"

    def log_message(self, *args):
        pass

    def send(self, status, body=b"", kind="application/json", headers=None):
        if not isinstance(body, bytes):
            body = json.dumps(body, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store" if kind.startswith(("application/json", "text/html")) else "max-age=300")
        self.send_header("X-Content-Type-Options", "nosniff")
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def error(self, status, message):
        self.send(status, {"error": message})

    def local_host(self):
        return (self.headers.get("Host") or "").rsplit(":", 1)[0] in ("127.0.0.1", "localhost")

    def writable(self):
        return self.local_host() and self.headers.get("X-Marco") == "1"

    def body(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n > MAX_UPLOAD:
            raise ValueError("too large")
        return self.rfile.read(n)

    def file(self, path, kind="image/jpeg"):
        return self.send(200, Path(path).read_bytes(), kind)

    def attachment(self, data, name, kind):
        return self.send(200, data, kind, {"Content-Disposition": f"attachment; filename=\"{name}\""})

    def do_GET(self):  # noqa: N802
        if not self.local_host():
            return self.error(403, "local only")
        url = urllib.parse.urlparse(self.path)
        q = dict(urllib.parse.parse_qsl(url.query))
        parts = [urllib.parse.unquote(p) for p in url.path.split("/") if p]
        try:
            if url.path == "/api/status":
                models = ollama_models()
                return self.send(200, {"home": str(HOME), "cases": len(cases()), "claude": claude_status(),
                                       "scene_model": SCENE_MODEL if SCENE_MODEL in models else None,
                                       "ollama": bool(models), "app": bool(getattr(sys, "frozen", False)),
                                       "junctionx": (ROOT / "data/key/locations.json").exists() and (ROOT / "data/panoramas").is_dir()})
            if url.path == "/api/settings":
                return self.send(200, settings())
            if url.path == "/api/cases":
                all_ = cases()
                refs = [c for c in all_ if c["known"] and c["truth"]]
                return self.send(200, [summary(c, refs) for c in all_])
            if url.path == "/api/twins":
                return self.send(200, twins())
            if url.path == "/api/geocode":
                hits = geo.world(q.get("q", "")[:200], 8) or []
                return self.send(200, [{"lat": a, "lon": b, "name": n} for a, b, n, _ in hits])
            if url.path == "/api/export.csv":
                return self.export()
            if parts[:2] == ["api", "jobs"] and len(parts) == 3:
                j = JOBS.get(parts[2])
                return self.send(200, j) if j else self.error(404, "no such job")
            if parts[:2] == ["api", "cases"] and len(parts) >= 3:
                case = load_case(parts[2])
                f = folder(case["id"])
                base = re.sub(r"[^\w.-]+", "-", Path(case["name"]).stem)[:60] or "photo"
                if len(parts) == 3:
                    ocr, scene, _ = evidence(case)
                    s = solved(case)
                    near = neighbours(case, references(case["id"]), 6) if case["mode"] == "challenge" else []
                    answer = f / "agent" / "answer.json"
                    busy = BUSY.get(case["id"])
                    try:
                        place = place_name(case, s["answer"]) if not busy else case.get("place", {}).get("name")
                    except OSError:
                        place = None
                    return self.send(200, {**case, **s, "place": place, "texts": (ocr or {}).get("texts", []),
                                           "scene": scene, "busy": busy, "stage": JOBS.get(busy, {}).get("stage"),
                                           "has": {"text": (f / "ocr.json").exists(), "prints": (f / "prints.npy").exists()},
                                           "near": [{"id": o["file"], "distance": round(d, 3), "notes": o["notes"]} for d, o in near],
                                           "agent": {"steps": agent.steps(f / "agent"),
                                                     "answer": json.loads(answer.read_text()) if answer.exists() else None}})
                what = parts[3]
                if what in ("image.jpg", "pano.jpg"):
                    return self.file(case["path"])
                if what == "thumb.jpg":
                    return self.file(f / "thumb.jpg")
                if what == "file":
                    target = Path(q.get("path", "")).resolve()
                    allowed = [agent.FILES.resolve(), (f / "agent").resolve()]
                    if target.suffix.lower() not in (".jpg", ".jpeg", ".png") or not target.is_file() or \
                            not any(str(target).startswith(str(a) + os.sep) for a in allowed):
                        return self.error(404, "not found")
                    return self.file(target, "image/png" if target.suffix == ".png" else "image/jpeg")
                if what == "log.json":
                    return self.attachment(json.dumps(interaction_log(case), ensure_ascii=False, indent=1).encode(),
                                           f"{base}-log.json", "application/json; charset=utf-8")
                if what == "report.html":
                    data = report(case).encode()
                    if q.get("download"):
                        return self.attachment(data, f"{base}-location-report.html", "text/html; charset=utf-8")
                    return self.send(200, data, "text/html; charset=utf-8")
                if what == "geojson":
                    return self.attachment(json.dumps(geojson(case), ensure_ascii=False, indent=1).encode(),
                                           f"{base}.geojson", "application/geo+json")
                if what == "geotagged.jpg":
                    s = solved(case)
                    if not s["answer"]:
                        return self.error(400, "no location to write yet")
                    return self.attachment(photo.geotag(case["path"], s["answer"]["lat"], s["answer"]["lon"]),
                                           f"{base}-geotagged.jpg", "image/jpeg")
            if url.path.startswith("/api/"):
                return self.error(404, "not found")
            return self.static(url.path)
        except (FileNotFoundError, KeyError):
            return self.error(404, "not found")

    def export(self):
        out = io.StringIO()
        w = csv.writer(out)
        w.writerow(["panorama", "label", "special", "rank", "lat", "lon", "correction_factor"])
        for c in cases():
            if c["known"] or c["mode"] != "challenge":
                continue
            s = solved(c)
            for r in range(10):
                w.writerow([c["name"], "Urban" if c["urban"] else "non-Urban", c["special"], r + 1,
                            f"{s['answer']['lat']:.6f}", f"{s['answer']['lon']:.6f}", round(s["factor"], 4)])
        return self.attachment(out.getvalue().encode(), "marco-answers.csv", "text/csv; charset=utf-8")

    def static(self, path):
        path = "/index.html" if path in ("/", "") else path
        target = (STATIC / path.lstrip("/")).resolve()
        if not str(target).startswith(str(STATIC.resolve())) or not target.is_file():
            return self.error(404, "not found")
        kind = {".html": "text/html", ".css": "text/css", ".js": "text/javascript", ".svg": "image/svg+xml",
                ".png": "image/png"}.get(target.suffix, "application/octet-stream")
        return self.send(200, target.read_bytes(), kind + ("; charset=utf-8" if kind.startswith("text") else ""))

    def do_POST(self):  # noqa: N802
        if not self.writable():
            return self.error(403, "local app only")
        parts = [urllib.parse.unquote(p) for p in urllib.parse.urlparse(self.path).path.split("/") if p]
        try:
            if parts == ["api", "cases"]:
                name = Path(urllib.parse.unquote(self.headers.get("X-Name") or "photo")).name
                return self.send(200, {"id": add_bytes(self.body(), name, source="file")["id"]})
            if parts == ["api", "import", "junctionx"]:
                return self.send(200, {"added": import_junctionx()})
            data = json.loads(self.body() or b"{}")
            if parts == ["api", "import", "url"]:
                raw, name = download(str(data.get("url", "")).strip())
                return self.send(200, {"id": add_bytes(raw, name, source=str(data["url"])[:500])["id"]})
            if parts == ["api", "import", "paths"]:
                ids = []
                for p in data.get("paths", [])[:200]:
                    p = Path(p).expanduser()
                    if p.is_file() and p.suffix.lower() in photo.FORMATS:
                        ids.append(new_case(p.name, p, source="file")["id"])
                return self.send(200, {"ids": ids})
            if parts == ["api", "settings"]:
                s = settings()
                if "watch" in data:
                    w = data["watch"]
                    if w and not Path(w).expanduser().is_dir():
                        return self.error(400, "that folder does not exist")
                    s["watch"] = str(Path(w).expanduser()) if w else None
                if "auto_read" in data:
                    s["auto_read"] = bool(data["auto_read"])
                HOME.mkdir(parents=True, exist_ok=True)
                SETTINGS.write_text(json.dumps(s))
                return self.send(200, s)
            if parts[:2] != ["api", "cases"] or len(parts) not in (3, 4):
                return self.error(404, "not found")
            case = load_case(parts[2])
            cid = case["id"]
            action = parts[3] if len(parts) == 4 else None
            if action is None:
                def change(c):
                    for k in ("urban", "special"):
                        if isinstance(data.get(k), bool) and data[k] != c[k]:
                            c[k] = data[k]
                            event(c, "human", "label", **{k: data[k]})
                    if "choice" in data:
                        ch = data["choice"]
                        c["choice"] = [float(ch[0]), float(ch[1])] if ch else None
                        event(c, "human", "choice", point=c["choice"])
                update(cid, change)
                return self.send(200, {"ok": True})
            if action == "analyse":
                return self.send(200, {"job": job(cid, run_analyse)})
            if action == "agent":
                if not claude_status()["logged_in"]:
                    return self.error(503, "Claude Code is not logged in: run `claude` once in a terminal")
                ask = bool(data.get("ask"))
                update(cid, lambda c: (c.update(ask=ask), event(c, "human", "agent", ask_questions=ask)))
                return self.send(200, {"job": job(cid, run_agent, ask)})
            if action == "reply":
                answer_path = folder(cid) / "agent" / "answer.json"
                pending = answer_path.exists() and json.loads(answer_path.read_text()).get("question")
                if data.get("answer") is not None:
                    if not pending:
                        return self.error(400, "Claude has not asked anything")
                    choice = str(data["answer"])
                    if choice not in pending["options"]:
                        return self.error(400, "pick one of Claude's options")
                    update(cid, lambda c: (c["help"]["questions"].append({"t": now(), **pending, "answer": choice}),
                                           event(c, "human", "answer", question=pending["text"], answer=choice)))
                    message = f"The human answered your question \"{pending['text']}\": {choice}"
                elif data.get("cue"):
                    cue = str(data["cue"]).strip()
                    if len(cue) > 1000:
                        return self.error(400, "a hint is at most 1000 characters")
                    update(cid, lambda c: (c["help"]["cues"].append({"t": now(), "text": cue}), event(c, "human", "cue", text=cue)))
                    message = (f"A cue from the human (no place names allowed): {cue}" if case["mode"] == "challenge"
                               else f"A hint from the person who asked: {cue}")
                else:
                    return self.error(400, "give an answer or a hint")
                return self.send(200, {"job": job(cid, run_agent, bool(case.get("ask")), message)})
            if action in ("pin", "confirm"):
                if action == "confirm" and "lat" not in data:
                    a = solved(case)["answer"]
                    if not a:
                        return self.error(400, "no location to confirm yet")
                    data = {"lat": a["lat"], "lon": a["lon"], "name": case.get("place", {}).get("name")}
                lat, lon = float(data["lat"]), float(data["lon"])
                if not (-90 <= lat <= 90 and -180 <= lon <= 180):
                    return self.error(400, "bad coordinates")
                point = {"lat": lat, "lon": lon, "name": str(data.get("name") or "")[:200]}
                if action == "pin":
                    update(cid, lambda c: (c.update(pin=point), event(c, "human", "text_location", **point)))
                else:
                    if case["mode"] == "challenge":
                        return self.error(400, "challenge panoramas have their own answer key")
                    update(cid, lambda c: (c.update(known=True, truth={"lat": lat, "lon": lon, "notes": point["name"]}),
                                           event(c, "human", "confirmed", **point)))
                return self.send(200, {"ok": True})
            return self.error(404, "not found")
        except (ValueError, KeyError, TypeError, OSError, subprocess.CalledProcessError) as e:
            return self.error(400, str(e) or "bad request")

    def do_DELETE(self):  # noqa: N802
        if not self.writable():
            return self.error(403, "local app only")
        parts = [urllib.parse.unquote(p) for p in urllib.parse.urlparse(self.path).path.split("/") if p]
        try:
            if parts[:2] == ["api", "cases"] and len(parts) == 4 and parts[3] == "pin":
                update(parts[2], lambda c: (c.update(pin=None), event(c, "human", "text_location_removed")))
                return self.send(200, {"ok": True})
            if parts[:2] == ["api", "cases"] and len(parts) == 4 and parts[3] == "confirm":
                case = load_case(parts[2])
                if case["mode"] == "challenge":
                    return self.error(400, "challenge panoramas have their own answer key")
                update(parts[2], lambda c: (c.update(known=False, truth=None), event(c, "human", "unconfirmed")))
                return self.send(200, {"ok": True})
            if parts[:2] == ["api", "cases"] and len(parts) == 3:
                if BUSY.get(parts[2]):
                    return self.error(409, "still working on it")
                _PRINTS.clear()
                shutil.rmtree(folder(parts[2]))  # the case folder only; an imported original stays where it was
                return self.send(200, {"ok": True})
        except FileNotFoundError:
            return self.error(404, "not found")
        return self.error(404, "not found")


def serve(port):
    CASES.mkdir(parents=True, exist_ok=True)
    threading.Thread(target=watcher, daemon=True).start()
    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8768
    print(f"Marco on http://127.0.0.1:{port}  (library in {CASES})")
    serve(port).serve_forever()
