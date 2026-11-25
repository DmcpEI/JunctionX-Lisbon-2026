"""Cifra: the local app around the scanner. Listens on 127.0.0.1 only; scans are kept in a folder on this computer.

    python cifra/server.py            # then open http://127.0.0.1:8766

Endpoints (JSON unless said; every POST/DELETE needs the header X-Cifra: 1, which other websites cannot send):
  GET    /api/status
  POST   /api/uploads                         -> {upload}            a fresh upload folder
  POST   /api/uploads/<upload>   raw body     header X-Path: relative path (zips are unpacked)
  POST   /api/scan   {upload, name} | {github} | {sample} | {path}   -> {job}
  POST   /api/probe  {targets: [...]}                                -> {job}
  GET    /api/jobs/<job>                      progress; when done: {scan}
  GET    /api/scans                           history (no findings)
  GET    /api/scans/<id>                      findings, score, summary
  GET    /api/scans/<id>/plan?crqc=2035&secret=10
  GET    /api/scans/<id>/export/<cbom|sarif|html|csv|json>   file download
  DELETE /api/scans/<id>
  GET    /api/diff?a=<id>&b=<id>              new and fixed findings
  POST   /api/explain {scan, id}              a local model (Ollama) explains one finding, if installed
"""
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import urllib.parse
import urllib.request
import uuid
import zipfile
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
BUNDLE = Path(getattr(sys, "_MEIPASS", HERE))  # inside the packaged Mac app, files live in the bundle
sys.path.insert(0, str(BUNDLE if hasattr(sys, "_MEIPASS") else HERE.parent))
from cbom import cbom  # noqa: E402
from plan import harvest_risk, label, plan, to_csv  # noqa: E402
from probe import merge as merge_probe, probe  # noqa: E402
from report import html as html_report  # noqa: E402
from sarif import sarif  # noqa: E402
from scan import ORDER, score, scan  # noqa: E402

STATIC = BUNDLE / "static"
SAMPLES = (BUNDLE / "data" / "samples") if hasattr(sys, "_MEIPASS") else HERE.parent / "data" / "samples"
HOME = Path(os.environ.get("CIFRA_HOME") or (Path.home() / ("Library/Application Support/Cifra" if sys.platform == "darwin" else ".cifra")))
SCANS = HOME / "scans"
OLLAMA = "http://localhost:11434"
MAX_UPLOAD = 2_000_000_000
JOBS, UPLOADS = {}, {}
CODE = (".py", ".java", ".go")
GITHUB = re.compile(r"https://github\.com/[\w.-]+/[\w.-]+?(\.git)?/?")


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def summary(findings):
    used = [f for f in findings if not f.get("offered") and f["tier"] != "info"]
    tiers = {t: sum(f["tier"] == t for f in used) for t in ("critical", "medium", "safe", "none")}
    kinds = {}
    for f in used:
        k = source_kind(f["file"], f.get("where"))
        kinds[k] = kinds.get(k, 0) + 1
    return {"findings": len(used), "offered": sum(bool(f.get("offered")) for f in findings), **tiers,
            "broken": sum(f["broken"] for f in used), "harvest": sum(harvest_risk(f) for f in used),
            "libraries": sum(f["tier"] == "info" for f in findings),
            "places": len({(f["file"], f.get("where")) for f in used}), "kinds": kinds}


def source_kind(file, where=None):
    f = file.lower()
    if f == "probe":
        return "live servers"
    if f.endswith(CODE):
        return "code"
    if f.endswith((".pcap", ".pcapng", ".cap")):
        return "network"
    if f.endswith(".json") and where:
        return "cloud"
    if f.endswith((".pem", ".crt", ".cer", ".der", ".csr", ".key", ".pub")) or "authorized_keys" in f:
        return "certificates"
    if f.endswith((".jar", ".class", ".war")) or "." not in f.rsplit("/", 1)[-1]:
        return "builds"
    if f.rsplit("/", 1)[-1] in ("requirements.txt", "go.mod", "pom.xml", "package.json", "pyproject.toml") or "gradle" in f:
        return "dependencies"
    return "configs"


def save(name, source, findings, root=None):
    sid = datetime.now().strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6]
    sources = {}
    if root:  # code lines are kept so the plan can show diffs later; nothing else from the files is stored
        for f in findings:
            if f["file"].endswith(CODE) and f["file"] not in sources:
                p = Path(root) / f["file"] if Path(root).is_dir() else Path(root)
                try:
                    sources[f["file"]] = p.read_text(errors="replace")[:200_000]
                except OSError:
                    pass
    for f in findings:
        if f.get("where"):
            f["label"] = label(f)
    value, grade = score(findings)
    findings.sort(key=lambda f: (ORDER[f["tier"]], not f["broken"], f["file"], f.get("where") or ""))
    record = {"id": sid, "name": name, "source": source, "created": now(), "score": value, "grade": grade,
              "summary": summary(findings), "findings": findings, "sources": sources}
    SCANS.mkdir(parents=True, exist_ok=True)
    (SCANS / f"{sid}.json").write_text(json.dumps(record))
    return sid


def load(sid):
    if not re.fullmatch(r"[\w-]+", sid):
        raise FileNotFoundError(sid)
    return json.loads((SCANS / f"{sid}.json").read_text())


def history():
    out = []
    for p in sorted(SCANS.glob("*.json"), reverse=True) if SCANS.exists() else []:
        try:
            r = json.loads(p.read_text())
        except (OSError, ValueError):
            continue
        out.append({k: r[k] for k in ("id", "name", "source", "created", "score", "grade", "summary")})
    return out


# ---------------------------------------------------------------- jobs

def job(target, *args):
    jid = uuid.uuid4().hex
    JOBS[jid] = {"state": "running", "stage": "start", "done": 0, "total": 0, "file": ""}

    def run():
        try:
            target(JOBS[jid], *args)
        except Exception as error:  # noqa: BLE001  a broken input must not kill the app
            JOBS[jid].update(state="error", error=f"{type(error).__name__}: {error}")
    threading.Thread(target=run, daemon=True).start()
    return jid


def run_scan(state, root, name, source, cleanup=None):
    def progress(done, total, path):
        state.update(stage="scan", done=done, total=total, file=path)
    try:
        findings = scan(root, progress)
        state.update(stage="plan", done=1, total=1, file="")
        state.update(state="done", scan=save(name, source, findings, root))
    finally:
        if cleanup:
            shutil.rmtree(cleanup, ignore_errors=True)


def run_github(state, url):
    tmp = tempfile.mkdtemp(prefix="cifra-")
    state.update(stage="clone", file=url)
    r = subprocess.run(["git", "clone", "--depth", "1", "--quiet", url, f"{tmp}/repo"], capture_output=True, text=True,
                       timeout=300, env=dict(os.environ, GIT_TERMINAL_PROMPT="0"))
    if r.returncode:
        shutil.rmtree(tmp, ignore_errors=True)
        raise ValueError(f"could not clone {url}: {r.stderr.strip()[:200]}")
    run_scan(state, f"{tmp}/repo", url.removeprefix("https://github.com/").removesuffix(".git").strip("/"),
             {"kind": "github", "label": url}, cleanup=tmp)


def run_probe(state, targets):
    findings = []
    for n, t in enumerate(targets):
        state.update(stage="probe", done=n, total=len(targets), file=t)
        found, status = probe(t)
        for f in merge_probe(found):
            f["probe_status"] = status
            findings.append(f)
        if not found:
            findings.append({"file": "probe", "where": t, "asset": "unreachable", "param": None, "tier": "info",
                             "broken": False, "offered": False, "evidence": status, "id": f"unreachable-{n}", "lines": []})
    state.update(stage="plan", done=1, total=1, file="")
    name = targets[0] if len(targets) == 1 else f"{len(targets)} servers"
    state.update(state="done", scan=save(name, {"kind": "probe", "label": ", ".join(targets)}, findings))


def unpack(folder):
    """Unpacks uploaded zip files in place, refusing paths that would leave the folder."""
    for z in list(Path(folder).rglob("*.zip")):
        dest = z.with_suffix("")
        with zipfile.ZipFile(z) as archive:
            for member in archive.infolist():
                target = (dest / member.filename).resolve()
                if not str(target).startswith(str(Path(folder).resolve())) or member.is_dir():
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(member) as src, open(target, "wb") as out:
                    shutil.copyfileobj(src, out)
        z.unlink()


# ---------------------------------------------------------------- explain (optional local model)

def ollama_models():
    try:
        with urllib.request.urlopen(f"{OLLAMA}/api/tags", timeout=1.5) as r:
            return [m["name"] for m in json.load(r).get("models", [])]
    except OSError:
        return []


def explain(finding, model):
    prompt = ("You are helping an engineer migrate to post-quantum cryptography. In at most 120 words, plain English, "
              "explain why this finding matters and the concrete next step. No preamble.\n\n"
              f"Algorithm: {finding['asset']} {finding.get('param') or ''}\nTier: {finding['tier']}"
              f"{' (already broken today)' if finding['broken'] else ''}\nWhere: {finding['file']} {finding.get('where') or ''}\n"
              f"Evidence: {finding.get('evidence', '')}\nSuggested replacement: {finding.get('fix', '')}")
    body = json.dumps({"model": model, "prompt": prompt, "stream": False, "options": {"temperature": 0.2},
                       "keep_alive": "10m"}).encode()
    req = urllib.request.Request(f"{OLLAMA}/api/generate", data=body, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=120) as r:
        return json.load(r)["response"].strip()


def pick_model(models):
    for m in ("gemma4:e4b", "gemma4:e2b", "qwen3.5:4b", "qwen3:4b", "llama3.1:8b"):
        if m in models:
            return m
    return models[0] if models else None


# ---------------------------------------------------------------- HTTP

class Handler(BaseHTTPRequestHandler):
    server_version = "Cifra"

    def log_message(self, *args):
        pass

    def send(self, status, body=b"", kind="application/json", headers=None):
        if not isinstance(body, bytes):
            body = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def error(self, status, message):
        self.send(status, {"error": message})

    def local_host(self):
        host = (self.headers.get("Host") or "").rsplit(":", 1)[0]
        return host in ("127.0.0.1", "localhost")

    def body(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n > MAX_UPLOAD:
            raise ValueError("too large")
        return self.rfile.read(n)

    def do_GET(self):  # noqa: N802
        if not self.local_host():
            return self.error(403, "local only")
        url = urllib.parse.urlparse(self.path)
        q = dict(urllib.parse.parse_qsl(url.query))
        parts = [p for p in url.path.split("/") if p]
        try:
            if url.path == "/api/status":
                models = ollama_models()
                return self.send(200, {"version": "1.0", "home": str(HOME), "scans": len(history()),
                                       "explain_model": pick_model(models), "git": bool(shutil.which("git")),
                                       "samples": SAMPLES.exists()})
            if url.path == "/api/scans":
                return self.send(200, history())
            if parts[:2] == ["api", "jobs"] and len(parts) == 3:
                j = JOBS.get(parts[2])
                return self.send(200, j) if j else self.error(404, "no such job")
            if url.path == "/api/diff":
                a, b = load(q["a"]), load(q["b"])
                ia, ib = {f["id"]: f for f in a["findings"]}, {f["id"]: f for f in b["findings"]}
                live = lambda f: not f.get("offered") and f["tier"] in ("critical", "medium", "none")  # noqa: E731
                return self.send(200, {"new": [f for k, f in ib.items() if k not in ia and live(f)],
                                       "fixed": [f for k, f in ia.items() if k not in ib and live(f)],
                                       "a": {k: a[k] for k in ("id", "name", "created", "score")},
                                       "b": {k: b[k] for k in ("id", "name", "created", "score")}})
            if parts[:2] == ["api", "scans"] and len(parts) >= 3:
                record = load(parts[2])
                if len(parts) == 3:
                    record.pop("sources", None)
                    return self.send(200, record)
                if parts[3] == "plan":
                    items = plan(record["findings"], int(q.get("crqc", 2035)), int(q.get("secret", 10)), record["sources"])
                    return self.send(200, items)
                if parts[3] == "export" and len(parts) == 5:
                    return self.export(record, parts[4], q)
            if url.path.startswith("/api/"):
                return self.error(404, "not found")
            return self.static(url.path)
        except (FileNotFoundError, KeyError):
            return self.error(404, "not found")

    def export(self, record, fmt, q):
        base = re.sub(r"[^\w.-]+", "-", record["name"]).strip("-")[:60] or "scan"
        findings = record["findings"]
        if fmt == "cbom":
            data, name, kind = json.dumps(cbom(findings, record["name"]), indent=1), f"{base}.cdx.json", "application/json"
        elif fmt == "sarif":
            data, name, kind = json.dumps(sarif(findings), indent=1), f"{base}.sarif", "application/json"
        elif fmt == "html":
            data, name, kind = html_report(findings, record["name"], record["score"], record["grade"]), f"{base}-report.html", "text/html"
        elif fmt == "csv":
            items = plan(findings, int(q.get("crqc", 2035)), int(q.get("secret", 10)), record["sources"])
            data, name, kind = to_csv(items), f"{base}-plan.csv", "text/csv"
        elif fmt == "json":
            data, name, kind = json.dumps(findings, indent=1), f"{base}-findings.json", "application/json"
        else:
            return self.error(404, "unknown format")
        return self.send(200, data.encode(), kind + "; charset=utf-8",
                         {"Content-Disposition": f'attachment; filename="{name}"'})

    def static(self, path):
        path = "/index.html" if path in ("/", "") else path
        target = (STATIC / path.lstrip("/")).resolve()
        if not str(target).startswith(str(STATIC.resolve())) or not target.is_file():
            return self.error(404, "not found")
        kind = {".html": "text/html", ".css": "text/css", ".js": "text/javascript", ".svg": "image/svg+xml",
                ".png": "image/png"}.get(target.suffix, "application/octet-stream")
        return self.send(200, target.read_bytes(), kind + ("; charset=utf-8" if kind.startswith("text") else ""))

    def do_POST(self):  # noqa: N802
        if not self.local_host() or self.headers.get("X-Cifra") != "1":
            return self.error(403, "local app only")
        parts = [p for p in urllib.parse.urlparse(self.path).path.split("/") if p]
        try:
            if parts == ["api", "uploads"]:
                uid = uuid.uuid4().hex
                UPLOADS[uid] = tempfile.mkdtemp(prefix="cifra-up-")
                return self.send(200, {"upload": uid})
            if parts[:2] == ["api", "uploads"] and len(parts) == 3:
                folder = UPLOADS.get(parts[2])
                rel = urllib.parse.unquote(self.headers.get("X-Path") or "")
                target = (Path(folder) / rel).resolve() if folder and rel else None
                if not target or not str(target).startswith(str(Path(folder).resolve()) + os.sep):
                    return self.error(400, "bad path")
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(self.body())
                return self.send(200, {"ok": True})
            data = json.loads(self.body() or b"{}")
            if parts == ["api", "scan"]:
                if data.get("upload") in UPLOADS:
                    folder = UPLOADS.pop(data["upload"])
                    unpack(folder)
                    return self.send(200, {"job": job(run_scan, folder, data.get("name") or "Upload",
                                                      {"kind": "upload", "label": data.get("name") or ""}, folder)})
                if data.get("github"):
                    url = data["github"].strip()
                    if not GITHUB.fullmatch(url):
                        return self.error(400, "use a public https://github.com/owner/repo link")
                    return self.send(200, {"job": job(run_github, url)})
                if data.get("sample"):
                    return self.send(200, {"job": job(run_scan, SAMPLES, "JunctionX challenge data",
                                                      {"kind": "sample", "label": "organisers' samples"})})
                if data.get("path") and Path(data["path"]).exists():
                    p = Path(data["path"]).expanduser()
                    return self.send(200, {"job": job(run_scan, p, p.name, {"kind": "folder", "label": str(p)})})
                return self.error(400, "nothing to scan")
            if parts == ["api", "probe"]:
                targets = [t.strip() for t in data.get("targets", []) if re.fullmatch(r"[\w.\-\[\]:]+", t.strip())][:50]
                if not targets:
                    return self.error(400, "give host names, host:port or IP addresses")
                return self.send(200, {"job": job(run_probe, targets)})
            if parts == ["api", "explain"]:
                record = load(data["scan"])
                f = next(f for f in record["findings"] if f["id"] == data["id"])
                model = pick_model(ollama_models())
                if not model:
                    return self.error(503, "no local model: install Ollama and a model such as gemma4:e4b")
                return self.send(200, {"text": explain(f, model), "model": model})
            return self.error(404, "not found")
        except (ValueError, KeyError, StopIteration, FileNotFoundError) as e:
            return self.error(400, str(e) or "bad request")
        except OSError as e:
            return self.error(503, f"local model did not answer ({e})")

    def do_DELETE(self):  # noqa: N802
        parts = [p for p in self.path.split("/") if p]
        if not self.local_host() or self.headers.get("X-Cifra") != "1" or parts[:2] != ["api", "scans"] or len(parts) != 3:
            return self.error(403, "not allowed")
        if not re.fullmatch(r"[\w-]+", parts[2]):
            return self.error(400, "bad id")
        (SCANS / f"{parts[2]}.json").unlink(missing_ok=True)
        return self.send(200, {"ok": True})


def serve(port):
    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8766
    print(f"Cifra on http://127.0.0.1:{port}  (scans in {SCANS})")
    serve(port).serve_forever()
