"""Marco: the local app around the Albatroz solver. Listens on 127.0.0.1 only; panoramas and everything read from them
stay in a folder on this computer. The only things that leave it: map look-ups (Photon, OpenStreetMap, satellite
tiles) and, when you press "Ask Claude", the views of that one panorama, sent to Claude through your own `claude` login.

    python marco/server.py            # then open http://127.0.0.1:8768

Endpoints (JSON unless said; every POST/DELETE needs the header X-Marco: 1, which other websites cannot send):
  GET    /api/status
  GET    /api/cases                          the library (no evidence)
  POST   /api/cases            raw jpg body  header X-Name: file name             -> {id}
  POST   /api/import/junctionx                the organisers' sets and answer key, if this is the repo
  GET    /api/cases/<id>                     evidence, candidates, answer, help used, agent steps
  GET    /api/cases/<id>/pano.jpg | thumb.jpg | file?path=   (file: images the agent looked at)
  POST   /api/cases/<id>   {urban, special, choice}                               settings, picked answer
  POST   /api/cases/<id>/analyse                                                  -> {job}  text, scene, look-alikes
  POST   /api/cases/<id>/agent  {ask}                                             -> {job}  Claude, sandboxed
  POST   /api/cases/<id>/reply  {answer} | {cue}                                  -> {job}  x0.95 | x0.8
  POST   /api/cases/<id>/pin    {lat, lon, name}                                  a human-placed point, x0.5
  DELETE /api/cases/<id>/pin
  GET    /api/cases/<id>/log.json            every interaction, as the challenge asks
  DELETE /api/cases/<id>
  GET    /api/jobs/<job>
  GET    /api/geocode?q=                     place search (Portugal, Spain, France)
  GET    /api/twins                          far-apart places that look alike (the brief's "after the challenge")
  GET    /api/export.csv                     every answer, 10 ranked points each
"""
import csv
import io
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import urllib.parse
import urllib.request
import uuid
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import numpy as np
from PIL import Image

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent  # the solver (albatroz/)
BUNDLE = Path(getattr(sys, "_MEIPASS", HERE))  # inside the packaged Mac app, files live in the bundle
HOME = Path(os.environ.get("MARCO_HOME") or (Path.home() / ("Library/Application Support/Marco" if sys.platform == "darwin" else ".marco")))
if getattr(sys, "frozen", False):  # the agent's zooms and satellite tiles go to the library, not into the bundle
    os.environ.setdefault("MARCO_FILES", str(HOME / "agent_files"))
sys.path.insert(0, str(ROOT))
import agent  # noqa: E402
import geo  # noqa: E402
from retrieve import YAWS, distance as print_distance, feature_print  # noqa: E402
from score import MAX_ENTRY_SUM, haversine, panorama_score, theta  # noqa: E402
from scene import read_scene  # noqa: E402
from solve import agent_candidates, pick, priors, weigh  # noqa: E402
from views import load, perspective, read_all  # noqa: E402

STATIC = BUNDLE / "static"
CASES = HOME / "cases"
if not (ROOT / "work").is_dir():  # from the repo, share the solver's map cache; elsewhere keep it with the library
    geo.CACHE = HOME / "cache"
OLLAMA = "http://localhost:11434"
SCENE_MODEL = "gemma4:e4b"
MAX_UPLOAD = 100_000_000
JOBS, BUSY = {}, {}
LOCK = threading.RLock()
STAMP = re.compile(r"(20\d{6})[_-]?(\d{6})")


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


def captured(name):
    m = STAMP.search(name)
    if not m:
        return None
    d, t = m.groups()
    return f"{d[:4]}-{d[4:6]}-{d[6:]} {t[:2]}:{t[2:4]}:{t[4:]}"


def thumbnail(src, dest):
    img = Image.open(src)
    img.draft("RGB", (1280, 640))  # decode a smaller JPEG directly: much faster for 6080x3040
    img.convert("RGB").resize((640, 320)).save(dest, quality=82)


def new_case(name, path, urban=True, **extra):
    stem = re.sub(r"[^\w.-]+", "-", Path(name).stem).strip("-") or "panorama"
    cid, n = stem, 1
    while (CASES / cid).exists():
        n += 1
        cid = f"{stem}-{n}"
    f = CASES / cid
    f.mkdir(parents=True)
    thumbnail(path, f / "thumb.jpg")
    w, h = Image.open(path).size
    case = {"id": cid, "name": name, "path": str(path), "added": now(), "captured": captured(name), "size": [w, h],
            "urban": urban, "special": False, "truth": None, "known": False, "sets": [], "choice": None, "pin": None,
            "help": {"cues": [], "questions": []}, "log": [], **extra}
    event(case, "human", "added", file=name)
    write(case)
    return case


def cases():
    out = []
    for p in sorted(CASES.glob("*/case.json")) if CASES.exists() else []:
        try:
            out.append(json.loads(p.read_text()))
        except (OSError, ValueError):
            continue
    return out


def references(exclude=None):
    """Located panoramas the solver may learn from: their positions are the fallback, their looks the look-alikes."""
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
    h = case["help"]
    return 0.8 ** len(h["cues"]) * 0.95 ** len(h["questions"]) * (0.5 if case.get("pin") else 1.0)


def solved(case, refs=None):
    """Candidates, the chosen point and what it is expected to score; the real score when the truth is known."""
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
           "confidence": round(sum(w for p, w, _ in cands if haversine(p, best) <= radius), 3),
           "factor": factor(case), "prior": "your located panoramas" if refs else "generic (Lisbon / central Portugal)",
           "expected": round(MAX_ENTRY_SUM * exp_theta * factor(case) * (3 if case["special"] else 1))}
    if case["truth"]:
        t = (case["truth"]["lat"], case["truth"]["lon"])
        out["score"] = round(panorama_score([best] * 10, t, case["urban"], len(case["help"]["cues"]),
                                            len(case["help"]["questions"]), bool(case.get("pin")), case["special"]))
        out["error_m"] = round(haversine(best, t))
    return out


def kind_of(why):
    return ("agent" if why.startswith("agent") else "text" if why.startswith("text") else
            "similar" if why.startswith("looks like") else "prior")


def summary(case, refs):
    s = solved(case, refs)
    f = folder(case["id"])
    return {**{k: case[k] for k in ("id", "name", "captured", "urban", "special", "known", "sets", "truth")},
            "expected": s["expected"], "score": s.get("score"), "error_m": s.get("error_m"), "answer": s["answer"],
            "has": {"text": (f / "ocr.json").exists(), "scene": (f / "scene.json").exists(),
                    "prints": (f / "prints.npy").exists(), "agent": (f / "agent" / "answer.json").exists()},
            "busy": BUSY.get(case["id"])}


# ---------------------------------------------------------------- jobs

def job(cid, target, *args):
    if BUSY.get(cid):
        raise ValueError("this panorama is already being worked on")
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
    case = read(cid)
    f = folder(cid)
    pano = load(case["path"])
    if not (f / "ocr.json").exists():
        state["stage"] = "text"
        texts = read_all(pano)
        (f / "ocr.json").write_text(json.dumps({"texts": [{"text": t, "conf": round(c, 2), "yaw": y, "pitch": p}
                                                          for t, c, y, p in texts]}, ensure_ascii=False))
    if not (f / "scene.json").exists() and case["captured"] and SCENE_MODEL in ollama_models():
        state["stage"] = "scene"
        scene = read_scene(pano, case["captured"], case["urban"], SCENE_MODEL)
        if "error" not in scene:  # a cut-off answer is not kept, so the next read tries again
            (f / "scene.json").write_text(json.dumps(scene, ensure_ascii=False))
    if not (f / "prints.npy").exists():
        state["stage"] = "prints"
        np.save(f / "prints.npy", np.stack([feature_print(perspective(pano, yaw, 0, 90, 512, 384)) for yaw in YAWS]))
    state["stage"] = "candidates"
    s = solved(read(cid))  # geocodes the text once, so the map look-ups are cached before the page asks
    update(cid, lambda c: event(c, "local", "analysed", answer=s["answer"], expected=s["expected"]))


def run_agent(state, cid, ask, message=None):
    case = read(cid)
    work = folder(cid) / "agent"
    state["stage"] = "agent"
    ocr, _, _ = evidence(case)
    if message is None:
        shutil.rmtree(work, ignore_errors=True)
        answer = agent.session(work, case["path"], case["name"], case["captured"], case["urban"], ocr, ask=ask)
    else:
        answer = agent.resume(work, case["path"], case["name"], message, ask=ask)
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


def twins(limit=24):
    """Pairs of located panoramas that look alike to the feature prints but lie far apart."""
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
        case = new_case(file, src, k["urban"], special=any(x["special"] for x in ks), known=k["stage"] in (1, 2),
                        truth={"lat": k["lat"], "lon": k["lon"], "notes": k["notes"]}, sets=sets)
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
    """Everything that happened on this panorama: human actions, local readings, and every message of every Claude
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
    return {"panorama": case["name"], "captured": case["captured"], "label": "Urban" if case["urban"] else "non-Urban",
            "special": case["special"], "answer": [[s["answer"]["lat"], s["answer"]["lon"]]] * 10,
            "correction_factor": s["factor"], "cues": case["help"]["cues"], "questions": case["help"]["questions"],
            "text_location": case.get("pin"), "events": case.get("log", []), "agent_messages": sessions}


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
        self.send_header("Cache-Control", "no-store" if kind.startswith("application/json") else "max-age=300")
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

    def do_GET(self):  # noqa: N802
        if not self.local_host():
            return self.error(403, "local only")
        url = urllib.parse.urlparse(self.path)
        q = dict(urllib.parse.parse_qsl(url.query))
        parts = [p for p in url.path.split("/") if p]
        try:
            if url.path == "/api/status":
                models = ollama_models()
                return self.send(200, {"home": str(HOME), "cases": len(cases()), "claude": claude_status(),
                                       "scene_model": SCENE_MODEL if SCENE_MODEL in models else None,
                                       "ollama": bool(models), "junctionx": (ROOT / "data/key/locations.json").exists()
                                       and (ROOT / "data/panoramas").is_dir()})
            if url.path == "/api/cases":
                all_ = cases()
                refs = [c for c in all_ if c["known"] and c["truth"]]
                return self.send(200, [summary(c, refs) for c in all_])
            if url.path == "/api/twins":
                return self.send(200, twins())
            if url.path == "/api/geocode":
                hits = geo.photon(q.get("q", "")[:200], limit=8) or []
                return self.send(200, [{"lat": a, "lon": b, "name": n} for a, b, n in hits])
            if url.path == "/api/export.csv":
                return self.export()
            if parts[:2] == ["api", "jobs"] and len(parts) == 3:
                j = JOBS.get(parts[2])
                return self.send(200, j) if j else self.error(404, "no such job")
            if parts[:2] == ["api", "cases"] and len(parts) >= 3:
                case = read(parts[2])
                if len(parts) == 3:
                    f = folder(case["id"])
                    ocr, scene, _ = evidence(case)
                    near = neighbours(case, references(case["id"]), 6)
                    answer = (f / "agent" / "answer.json")
                    busy = BUSY.get(case["id"])
                    return self.send(200, {**case, **solved(case), "texts": (ocr or {}).get("texts", []),
                                           "scene": scene, "busy": busy, "stage": JOBS.get(busy, {}).get("stage"),
                                           "has": {"text": (f / "ocr.json").exists(), "prints": (f / "prints.npy").exists()},
                                           "near": [{"id": o["file"], "distance": round(d, 3), "notes": o["notes"]} for d, o in near],
                                           "agent": {"steps": agent.steps(f / "agent"),
                                                     "answer": json.loads(answer.read_text()) if answer.exists() else None}})
                if parts[3] == "pano.jpg":
                    return self.file(case["path"])
                if parts[3] == "thumb.jpg":
                    return self.file(folder(case["id"]) / "thumb.jpg")
                if parts[3] == "file":
                    target = Path(q.get("path", "")).resolve()
                    allowed = [agent.FILES.resolve(), (folder(case["id"]) / "agent").resolve()]
                    if target.suffix.lower() not in (".jpg", ".jpeg", ".png") or not target.is_file() or \
                            not any(str(target).startswith(str(a) + os.sep) for a in allowed):
                        return self.error(404, "not found")
                    return self.file(target, "image/png" if target.suffix == ".png" else "image/jpeg")
                if parts[3] == "log.json":
                    return self.send(200, json.dumps(interaction_log(case), ensure_ascii=False, indent=1).encode(),
                                     "application/json; charset=utf-8",
                                     {"Content-Disposition": f'attachment; filename="{case["id"]}-log.json"'})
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
            if c["known"]:
                continue
            s = solved(c)
            for r in range(10):
                w.writerow([c["name"], "Urban" if c["urban"] else "non-Urban", c["special"], r + 1,
                            f"{s['answer']['lat']:.6f}", f"{s['answer']['lon']:.6f}", round(s["factor"], 4)])
        return self.send(200, out.getvalue().encode(), "text/csv; charset=utf-8",
                         {"Content-Disposition": 'attachment; filename="marco-answers.csv"'})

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
        parts = [p for p in urllib.parse.urlparse(self.path).path.split("/") if p]
        try:
            if parts == ["api", "cases"]:
                name = Path(urllib.parse.unquote(self.headers.get("X-Name") or "panorama.jpg")).name
                data = self.body()
                if data[:3] != b"\xff\xd8\xff":
                    return self.error(400, "not a JPEG panorama")
                tmp = CASES / f".upload-{uuid.uuid4().hex}.jpg"
                CASES.mkdir(parents=True, exist_ok=True)
                tmp.write_bytes(data)
                try:
                    w, h = Image.open(tmp).size
                    if abs(w / h - 2) > 0.05:
                        return self.error(400, f"{w}x{h} is not an equirectangular 360º panorama (2:1)")
                    case = new_case(name, tmp)
                    dest = folder(case["id"]) / "pano.jpg"
                    shutil.move(tmp, dest)
                    update(case["id"], lambda c: c.update(path=str(dest)))
                finally:
                    tmp.unlink(missing_ok=True)
                return self.send(200, {"id": case["id"]})
            if parts == ["api", "import", "junctionx"]:
                return self.send(200, {"added": import_junctionx()})
            data = json.loads(self.body() or b"{}")
            if parts[:2] != ["api", "cases"] or len(parts) not in (3, 4):
                return self.error(404, "not found")
            cid = read(parts[2])["id"]
            action = parts[3] if len(parts) == 4 else None
            if action is None:
                def settings(c):
                    for k in ("urban", "special"):
                        if isinstance(data.get(k), bool) and data[k] != c[k]:
                            c[k] = data[k]
                            event(c, "human", "label", **{k: data[k]})
                    if "choice" in data:
                        ch = data["choice"]
                        c["choice"] = [float(ch[0]), float(ch[1])] if ch else None
                        event(c, "human", "choice", point=c["choice"])
                update(cid, settings)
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
                case = read(cid)
                pending = ((folder(cid) / "agent" / "answer.json").exists() and
                           json.loads((folder(cid) / "agent" / "answer.json").read_text()).get("question"))
                if data.get("answer") is not None:
                    if not pending:
                        return self.error(400, "the agent has not asked anything")
                    choice = str(data["answer"])
                    if choice not in pending["options"]:
                        return self.error(400, "pick one of the agent's options")
                    update(cid, lambda c: (c["help"]["questions"].append({"t": now(), **pending, "answer": choice}),
                                           event(c, "human", "answer", question=pending["text"], answer=choice)))
                    message = f"The human answered your question \"{pending['text']}\": {choice}"
                elif data.get("cue"):
                    cue = str(data["cue"]).strip()
                    if len(cue) > 1000:
                        return self.error(400, "a cue is at most 1000 characters")
                    update(cid, lambda c: (c["help"]["cues"].append({"t": now(), "text": cue}), event(c, "human", "cue", text=cue)))
                    message = f"A cue from the human (no place names allowed): {cue}"
                else:
                    return self.error(400, "give an answer or a cue")
                return self.send(200, {"job": job(cid, run_agent, bool(case.get("ask")), message)})
            if action == "pin":
                lat, lon = float(data["lat"]), float(data["lon"])
                if not (-90 <= lat <= 90 and -180 <= lon <= 180):
                    return self.error(400, "bad coordinates")
                pin = {"lat": lat, "lon": lon, "name": str(data.get("name") or "")[:200]}
                update(cid, lambda c: (c.update(pin=pin), event(c, "human", "text_location", **pin)))
                return self.send(200, {"ok": True})
            return self.error(404, "not found")
        except (ValueError, KeyError, TypeError) as e:
            return self.error(400, str(e) or "bad request")
        except FileNotFoundError:
            return self.error(404, "not found")

    def do_DELETE(self):  # noqa: N802
        if not self.writable():
            return self.error(403, "local app only")
        parts = [p for p in urllib.parse.urlparse(self.path).path.split("/") if p]
        try:
            if parts[:2] == ["api", "cases"] and len(parts) == 4 and parts[3] == "pin":
                update(parts[2], lambda c: (c.update(pin=None), event(c, "human", "text_location_removed")))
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
    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8768
    print(f"Marco on http://127.0.0.1:{port}  (library in {CASES})")
    serve(port).serve_forever()
