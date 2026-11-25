"""Rasura — local document redaction and a privacy gateway for AI assistants. Nothing leaves this computer:
the server listens on 127.0.0.1 only and the model runs in Ollama on the same machine.

    python rasura/server.py            # then open http://127.0.0.1:8765

Endpoints (JSON unless said):
  GET  /api/status                      Ollama reachable? installed models
  GET  /api/sample[?lang=en]            the NOS example document, or an English one (both fictitious), for demos
  POST /api/analyze   raw file body     headers X-Filename, X-Model ("rules" = no model) -> {job}
  GET  /api/jobs/<id>                   stage / progress; when done: lines, pages, pieces
  POST /api/jobs/<id>/cancel
  POST /api/export    {doc, pieces, format: file|txt|log}  -> redacted original / masked text / audit log (file)
  POST /api/zip       {docs: [{doc, pieces}]}              -> ZIP: redacted files, report.csv, audit logs (batch)
  POST /api/protect   {text, model, lang} -> text with placeholders ([PESSOA_1] or [PERSON_1]...) + mapping (kept by the browser)
"""
import csv
import hashlib
import io
import json
import sys
import threading
import time
import urllib.parse
import urllib.request
import uuid
import zipfile
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))
from anonymize import detect, masked_text, pieces, warm  # noqa: E402
import documents  # noqa: E402

BUNDLE = Path(getattr(sys, "_MEIPASS", HERE))  # inside the packaged Mac app, files live in the bundle
STATIC = BUNDLE / "static"
SAMPLE = BUNDLE / "data" / "document.pdf" if hasattr(sys, "_MEIPASS") else HERE.parent / "data" / "document.pdf"
OLLAMA = "http://localhost:11434"
MAX_BYTES = 40_000_000
DOCS, JOBS = {}, {}  # in memory only: gone when the app closes
MODEL_LOCK = threading.Lock()  # one analysis at a time, so the computer stays usable
LABELS = {"person name": "PESSOA", "date of birth": "DATA_NASCIMENTO", "street or door number": "MORADA", "street": "MORADA",
          "postal code": "CODIGO_POSTAL", "phone": "TELEFONE", "email": "EMAIL", "iban": "IBAN", "ip address": "IP",
          "id or account number": "NUMERO", "id number": "NUMERO", "long number": "NUMERO", "citizen card": "CC",
          "card": "CARTAO", "card number, expiry or cvv": "CARTAO", "card expiry": "CARTAO", "cvv": "CARTAO",
          "insurance policy number": "APOLICE", "biometric id": "BIOMETRIA", "licence number": "CEDULA",
          "record or reference number": "REFERENCIA", "code": "REFERENCIA", "employer or school": "ORGANIZACAO",
          "vehicle plate": "MATRICULA", "online handle or ip address": "UTILIZADOR", "manual": "DADO"}


# the same placeholders in English, for the English interface
LABELS_EN = {"PESSOA": "PERSON", "DATA_NASCIMENTO": "DATE_OF_BIRTH", "MORADA": "ADDRESS", "CODIGO_POSTAL": "POSTCODE",
             "TELEFONE": "PHONE", "EMAIL": "EMAIL", "IBAN": "IBAN", "IP": "IP", "NUMERO": "NUMBER", "CC": "ID_CARD",
             "CARTAO": "CARD", "APOLICE": "POLICY", "BIOMETRIA": "BIOMETRIC", "CEDULA": "LICENCE", "REFERENCIA": "REFERENCE",
             "ORGANIZACAO": "ORGANISATION", "MATRICULA": "PLATE", "UTILIZADOR": "USERNAME", "DADO": "DATA"}


class Cancelled(Exception):
    pass


# ---- analysis jobs ----------------------------------------------------------------------------------------------
def run_job(job, name, data, model):
    state = JOBS[job]

    def progress(stage, done, total):
        if state["cancel"]:
            raise Cancelled()
        state.update(stage=stage, done=done, total=total)

    try:
        progress("read", 0, 1)
        document = documents.read(name, data)
        if not document.lines:
            raise ValueError("Não foi possível ler texto neste ficheiro. Se for uma digitalização, experimente uma "
                             "imagem com melhor resolução.")
        pages = [where[1] + 1 for where in document.locate] if document.kind in ("pdf", "scan") else []
        state.update(lines=document.lines, pages=pages, kind=document.kind)  # the page shows the document while it is analysed
        with MODEL_LOCK:
            started = time.perf_counter()
            found = detect(document.lines, model, progress, lambda so_far: state.update(partial=pieces(document.lines, so_far)))
            seconds = round(time.perf_counter() - started, 1)
        doc = uuid.uuid4().hex
        DOCS[doc] = dict(document=document, model=model or "regras", seconds=seconds)
        state.update(state="done", result=dict(doc=doc, name=name, kind=document.kind, lines=document.lines, pages=pages,
                                               pieces=pieces(document.lines, found), model=model or "regras",
                                               seconds=seconds, size=len(data)))
    except Cancelled:
        state.update(state="cancelled")
    except ValueError as error:
        state.update(state="error", error=str(error))
    except OSError as error:
        state.update(state="error", error=f"O modelo local não respondeu ({error}). O Ollama está a correr?")
    except Exception as error:  # a broken file must not kill the app
        state.update(state="error", error=f"Não foi possível ler este ficheiro ({type(error).__name__}). "
                                          "Experimente exportá-lo como PDF.")


# ---- outputs ----------------------------------------------------------------------------------------------------
def audit_log(entry, chosen, rejected):
    """What was hidden and why, without the hidden text itself (only its length and a short fingerprint)."""
    document = entry["document"]

    def row(c, decision):
        return dict(line=c["line"], category=c["why"], source=c["source"], decision=decision,
                    characters=c["end"] - c["start"], fingerprint=hashlib.sha256(c["text"].encode()).hexdigest()[:10])
    return dict(file=document.name, kind=document.kind, sha256=hashlib.sha256(document.data).hexdigest(),
                model=entry["model"], analysed_seconds=entry["seconds"],
                exported_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                hidden=[row(c, "hidden") for c in chosen], kept_after_review=[row(c, "kept") for c in rejected])


def split(request_pieces):
    return ([c for c in request_pieces if c.get("hidden", True)], [c for c in request_pieces if not c.get("hidden", True)])


def batch_zip(items):
    buffer, report = io.BytesIO(), io.StringIO()
    table = csv.writer(report)
    table.writerow(["ficheiro", "ficheiro_rasurado", "tipo", "dados_ocultados", "mantidos_visiveis", "modelo", "segundos"])
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for item in items:
            entry = DOCS[item["doc"]]
            chosen, rejected = split(item["pieces"])
            name, data, _ = documents.redacted_file(entry["document"], chosen, masked_text)
            archive.writestr(f"rasurados/{name}", data)
            log = audit_log(entry, chosen, rejected)
            archive.writestr(f"registos/{Path(name).stem}-registo.json", json.dumps(log, ensure_ascii=False, indent=1))
            table.writerow([entry["document"].name, name, entry["document"].kind, len(chosen), len(rejected),
                            entry["model"], entry["seconds"]])
        archive.writestr("relatorio.csv", "﻿" + report.getvalue())  # BOM so Excel reads the accents
    return buffer.getvalue()


def protect(text, model, lang="pt"):
    """Replace personal data with consistent placeholders ([PESSOA_1], or [PERSON_1] in English); the mapping goes
    back to the browser only."""
    label_of = (lambda why: LABELS_EN[LABELS.get(why, "DADO")]) if lang == "en" else (lambda why: LABELS.get(why, "DADO"))
    raw = text.split("\n")
    found = detect([l if l.strip() else "-" for l in raw], model)
    found_pieces, names, counts, out = pieces(raw, found), {}, {}, list(raw)
    for p in found_pieces:  # number placeholders in reading order; the same text gets the same placeholder
        label = label_of(p["why"])
        if (label, p["text"]) not in names:
            counts[label] = counts.get(label, 0) + 1
            names[label, p["text"]] = f"[{label}_{counts[label]}]"
    for p in sorted(found_pieces, key=lambda p: (p["line"], -p["start"])):  # right to left keeps offsets valid
        line = out[p["line"] - 1]
        out[p["line"] - 1] = line[:p["start"]] + names[label_of(p["why"]), p["text"]] + line[p["end"]:]
    return "\n".join(out), {placeholder: text for (_, text), placeholder in names.items()}


def light_detector():
    """The 12 MB multilingual name detector (spaCy) ships with the app; report whether it loads."""
    try:
        import xx_ent_wiki_sm  # noqa: F401
        return True
    except ImportError:
        return False


def ollama_models():
    try:
        with urllib.request.urlopen(f"{OLLAMA}/api/tags", timeout=2) as r:
            return [m["name"] for m in json.loads(r.read())["models"] if "embed" not in m["name"]]
    except OSError:
        return None


# ---- HTTP -------------------------------------------------------------------------------------------------------
class Handler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):  # no request logs: file names can be personal too
        pass

    def send(self, status, body, kind="application/json", filename=None):
        data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        if filename:
            self.send_header("Content-Disposition", f"attachment; filename*=UTF-8''{urllib.parse.quote(filename)}")
        self.end_headers()
        self.wfile.write(data)

    def body(self):
        size = int(self.headers.get("Content-Length", 0))
        if size > MAX_BYTES:
            raise ValueError("Ficheiro demasiado grande (máximo 40 MB)")
        return self.rfile.read(size)

    def do_GET(self):
        if self.path == "/api/status":
            models = ollama_models()
            return self.send(200, dict(ollama=models is not None, models=models or [], light=light_detector(), host="127.0.0.1"))
        if self.path in ("/api/sample", "/api/sample?lang=en"):  # the English one: a fictitious UK discharge summary
            sample = SAMPLE.with_name("example-en.pdf") if self.path.endswith("en") else SAMPLE
            return self.send(200, sample.read_bytes(), "application/pdf")
        if self.path.startswith("/api/jobs/"):
            state = JOBS.get(self.path.rsplit("/", 1)[1])
            if not state:
                return self.send(404, dict(error="Análise desconhecida"))
            return self.send(200, {k: v for k, v in state.items() if k != "cancel"})
        name = self.path.split("?")[0].split("#")[0].lstrip("/") or "index.html"
        path = (STATIC / name).resolve()
        if STATIC.resolve() not in path.parents or not path.is_file():
            return self.send(404, dict(error="not found"))
        kinds = {".html": "text/html; charset=utf-8", ".js": "text/javascript", ".css": "text/css", ".svg": "image/svg+xml"}
        self.send(200, path.read_bytes(), kinds.get(path.suffix, "application/octet-stream"))

    def do_POST(self):
        try:
            if self.path == "/api/analyze":
                name = Path(urllib.parse.unquote(self.headers.get("X-Filename", "documento.txt"))).name
                model = self.headers.get("X-Model") or None
                data = self.body()
                job = uuid.uuid4().hex
                JOBS[job] = dict(state="running", stage="queued", done=0, total=1, cancel=False)
                threading.Thread(target=run_job, args=(job, name, data, None if model == "rules" else model),
                                 daemon=True).start()
                return self.send(200, dict(job=job))
            if self.path.startswith("/api/jobs/") and self.path.endswith("/cancel"):
                JOBS[self.path.split("/")[3]]["cancel"] = True
                return self.send(200, dict(ok=True))
            request = json.loads(self.body() or b"{}")
            if self.path == "/api/export":
                entry = DOCS[request["doc"]]
                chosen, rejected = split(request["pieces"])
                stem = Path(entry["document"].name).stem
                if request["format"] == "file":
                    name, data, mime = documents.redacted_file(entry["document"], chosen, masked_text)
                    return self.send(200, data, mime, name)
                if request["format"] == "txt":
                    return self.send(200, masked_text(entry["document"].lines, chosen).encode(),
                                     "text/plain; charset=utf-8", f"{stem}-rasurado.txt")
                if request["format"] == "log":
                    return self.send(200, json.dumps(audit_log(entry, chosen, rejected), ensure_ascii=False, indent=1).encode(),
                                     "application/json", f"{stem}-registo.json")
                raise ValueError("Formato desconhecido")
            if self.path == "/api/zip":
                stamp = datetime.now().strftime("%Y-%m-%d_%H%M")
                return self.send(200, batch_zip(request["docs"]), "application/zip", f"rasura-lote-{stamp}.zip")
            if self.path == "/api/warm":  # load the chosen detector now, so the first document is not slower
                threading.Thread(target=lambda: warm(None if request.get("model") == "rules" else request.get("model")),
                                 daemon=True).start()
                return self.send(200, dict(ok=True))
            if self.path == "/api/protect":
                model = request.get("model")
                text, mapping = protect(request.get("text", ""), None if model == "rules" else model, request.get("lang", "pt"))
                return self.send(200, dict(text=text, mapping=mapping))
            self.send(404, dict(error="not found"))
        except (ValueError, KeyError) as error:
            self.send(400, dict(error=str(error)))
        except OSError as error:  # Ollama down or timed out
            self.send(503, dict(error=f"O modelo local não respondeu ({error}). O Ollama está a correr?"))


def serve(port=8765):
    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8765
    print(f"Rasura em http://127.0.0.1:{port} (só neste computador)")
    serve(port).serve_forever()
