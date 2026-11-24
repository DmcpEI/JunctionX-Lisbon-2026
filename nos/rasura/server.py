"""Rasura — local document redaction and a privacy gateway for AI assistants. Nothing leaves this computer:
the server listens on 127.0.0.1 only and the model runs in Ollama on the same machine.

    python rasura/server.py            # then open http://127.0.0.1:8765

Endpoints (JSON unless said):
  GET  /api/status                      Ollama reachable? installed models
  GET  /api/sample                      the NOS example document (fictitious), for demos
  POST /api/analyze   raw file body     headers X-Filename, X-Model ("rules" = no model) -> lines + pieces
  POST /api/export    {doc, pieces, format: pdf|txt|log}  -> redacted PDF / masked text / audit log (file)
  POST /api/protect   {text, model}     -> text with placeholders ([PESSOA_1]...) + mapping (kept by the browser)
"""
import hashlib
import json
import re
import sys
import time
import urllib.parse
import urllib.request
import uuid
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from anonymize import detect, masked_text, pieces  # noqa: E402

STATIC = Path(__file__).with_name("static")
OLLAMA = "http://localhost:11434"
MAX_BYTES = 20_000_000
DOCS = {}  # doc id -> original bytes, kind, lines, layout; in memory only, gone when the server stops
LABELS = {"person name": "PESSOA", "date of birth": "DATA_NASCIMENTO", "street or door number": "MORADA", "street": "MORADA",
          "postal code": "CODIGO_POSTAL", "phone": "TELEFONE", "email": "EMAIL", "iban": "IBAN", "ip address": "IP",
          "id or account number": "NUMERO", "id number": "NUMERO", "long number": "NUMERO", "citizen card": "CC",
          "card": "CARTAO", "card number, expiry or cvv": "CARTAO", "card expiry": "CARTAO", "cvv": "CARTAO",
          "insurance policy number": "APOLICE", "biometric id": "BIOMETRIA", "licence number": "CEDULA",
          "record or reference number": "REFERENCIA", "code": "REFERENCIA", "employer or school": "ORGANIZACAO",
          "vehicle plate": "MATRICULA", "online handle or ip address": "UTILIZADOR", "manual": "DADO"}


def read_document(name, data):
    """Lines (as the engine sees them) and, for PDFs, the page and box of each line for redaction."""
    if name.lower().endswith(".pdf"):
        import fitz
        lines, layout = [], []
        with fitz.open(stream=data, filetype="pdf") as doc:
            for number, page in enumerate(doc):
                for block in page.get_text("dict")["blocks"]:
                    for line in block.get("lines", []):
                        text = "".join(span["text"] for span in line["spans"]).strip()
                        if text:
                            lines.append(text)
                            layout.append((number, tuple(line["bbox"])))
        return "pdf", lines, layout
    text = data.decode("utf-8", errors="replace")
    return "txt", [l.strip() for l in text.splitlines() if l.strip()], []


def redact_pdf(entry, chosen):
    """True redaction: the text under each box is removed from the PDF, not just covered. Metadata is cleared."""
    import fitz
    doc = fitz.open(stream=entry["data"], filetype="pdf")
    for c in chosen:
        number, box = entry["layout"][c["line"] - 1]
        page = doc[number]
        clip = fitz.Rect(box) + (-1, -1, 1, 1)
        hits = page.search_for(c["text"], clip=clip)
        nth = entry["lines"][c["line"] - 1][:c["start"]].count(c["text"])
        for rect in [hits[nth]] if nth < len(hits) else hits:
            page.add_redact_annot(rect, fill=(0, 0, 0))
    for page in doc:
        page.apply_redactions(images=fitz.PDF_REDACT_IMAGE_NONE)
    doc.set_metadata({})
    doc.del_xml_metadata()
    data = doc.tobytes(garbage=4, deflate=True)
    doc.close()
    return data


def audit_log(entry, chosen, rejected):
    """What was hidden and why, without the hidden text itself (only its length and a short fingerprint)."""
    def row(c, decision):
        return dict(line=c["line"], category=c["why"], source=c["source"], decision=decision, characters=c["end"] - c["start"],
                    fingerprint=hashlib.sha256(c["text"].encode()).hexdigest()[:10])
    return dict(file=entry["name"], sha256=hashlib.sha256(entry["data"]).hexdigest(), model=entry["model"],
                analysed_seconds=entry["seconds"], exported_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                hidden=[row(c, "hidden") for c in chosen], kept_after_review=[row(c, "kept") for c in rejected])


def protect(text, model):
    """Replace personal data with consistent placeholders; the mapping goes back to the browser only."""
    raw = text.split("\n")
    found = detect([l if l.strip() else "-" for l in raw], model)
    found_pieces, names, counts, out = pieces(raw, found), {}, {}, list(raw)
    for p in found_pieces:  # number placeholders in reading order; the same text gets the same placeholder
        label = LABELS.get(p["why"], "DADO")
        if (label, p["text"]) not in names:
            counts[label] = counts.get(label, 0) + 1
            names[label, p["text"]] = f"[{label}_{counts[label]}]"
    for p in sorted(found_pieces, key=lambda p: (p["line"], -p["start"])):  # right to left keeps offsets valid
        line = out[p["line"] - 1]
        out[p["line"] - 1] = line[:p["start"]] + names[LABELS.get(p["why"], "DADO"), p["text"]] + line[p["end"]:]
    return "\n".join(out), {placeholder: text for (_, text), placeholder in names.items()}


def ollama_models():
    try:
        with urllib.request.urlopen(f"{OLLAMA}/api/tags", timeout=2) as r:
            return [m["name"] for m in json.loads(r.read())["models"] if "embed" not in m["name"]]
    except OSError:
        return None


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
            self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
        self.end_headers()
        self.wfile.write(data)

    def body(self):
        size = int(self.headers.get("Content-Length", 0))
        if size > MAX_BYTES:
            raise ValueError("Ficheiro demasiado grande (máximo 20 MB)")
        return self.rfile.read(size)

    def do_GET(self):
        if self.path == "/api/sample":  # the NOS challenge document (fictitious), for demos
            return self.send(200, (STATIC.parent.parent / "data" / "document.pdf").read_bytes(), "application/pdf")
        if self.path == "/api/status":
            models = ollama_models()
            return self.send(200, dict(ollama=models is not None, models=models or []))
        name = "index.html" if self.path in ("/", "") else self.path.lstrip("/")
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
                model = None if model == "rules" else model
                data = self.body()
                kind, lines, layout = read_document(name, data)
                if not lines:
                    raise ValueError("Não encontrei texto. É um PDF digitalizado? (OCR ainda não suportado)")
                started = time.perf_counter()
                found = detect(lines, model)
                doc = uuid.uuid4().hex
                DOCS[doc] = dict(name=name, data=data, kind=kind, lines=lines, layout=layout, model=model or "regras",
                                 seconds=round(time.perf_counter() - started, 1))
                return self.send(200, dict(doc=doc, name=name, kind=kind, lines=lines, pieces=pieces(lines, found),
                                           model=model or "regras", seconds=DOCS[doc]["seconds"]))
            request = json.loads(self.body() or b"{}")
            if self.path == "/api/export":
                entry = DOCS[request["doc"]]
                chosen = [c for c in request["pieces"] if c.get("hidden", True)]
                rejected = [c for c in request["pieces"] if not c.get("hidden", True)]
                stem = re.sub(r"[^\w.-]", "_", Path(entry["name"]).stem)
                if request["format"] == "pdf" and entry["kind"] == "pdf":
                    return self.send(200, redact_pdf(entry, chosen), "application/pdf", f"{stem}-rasurado.pdf")
                if request["format"] == "txt":
                    return self.send(200, masked_text(entry["lines"], chosen).encode(), "text/plain; charset=utf-8",
                                     f"{stem}-rasurado.txt")
                if request["format"] == "log":
                    return self.send(200, json.dumps(audit_log(entry, chosen, rejected), ensure_ascii=False, indent=1).encode(),
                                     "application/json", f"{stem}-registo.json")
                raise ValueError("Formato desconhecido")
            if self.path == "/api/protect":
                model = request.get("model")
                text, mapping = protect(request.get("text", ""), None if model == "rules" else model)
                return self.send(200, dict(text=text, mapping=mapping))
            self.send(404, dict(error="not found"))
        except (ValueError, KeyError) as error:
            self.send(400, dict(error=str(error)))
        except OSError as error:  # Ollama down or timed out
            self.send(503, dict(error=f"O modelo local não respondeu ({error}). O Ollama está a correr?"))


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8765
    print(f"Rasura em http://127.0.0.1:{port} (só neste computador)")
    ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()
