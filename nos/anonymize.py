"""Anonymise a document fully on this machine: no text leaves the laptop.

    python anonymize.py data/document.pdf --model gemma4:e4b --out out/gemma4  # .pdf or .txt

1. Text from the PDF (PyMuPDF), empty lines removed.
2. Fixed-format identifiers by rules (email, phone, IDs, card numbers, dates of birth, codes with digits).
3. A local LLM (Ollama) reads the numbered lines and returns, as JSON, the exact pieces of text that identify or
   contact a person (names, street, employer, policy numbers...). It never rewrites the document.
4. Code masks every word of each piece with one `*`, keeping punctuation, so the layout cannot drift.
Writes <out>/submission.txt and <out>/report.json (every masked piece with its source: rule or llm, and why).
"""
import argparse
import json
import re
import time
import urllib.request
from pathlib import Path

POLICY = """Mask anything that identifies or contacts a specific person: names of people (patient, family, friends,
doctors), date of birth, street name, door and apartment number, phone numbers, emails, tax/ID/social-security
numbers, passport, IBAN and account numbers, card numbers with expiry and CVV, insurance policy numbers, licence
plates, biometric IDs, professional licence numbers, record/reference/case numbers, usernames and IP addresses, the
employer or school a person works or studies at.
Keep everything else, so the document keeps its meaning: health information (diagnoses, medication, history),
age, sex, marital status, religion, occupation title, city and region, hospital/clinic names, document dates,
amounts, measurements, section titles and field labels."""

PROMPT = """You are anonymising a Portuguese document. {policy}
An organisation a person works for or studies at (a company with Lda. or S.A., a school, a faculty, or a hospital
when it is someone's workplace) is "employer or school"; mask its full name.

Return JSON: {{"mask": [{{"line": <line number>, "text": "<exact text copied from that line>", "why": "<category>"}}]}}.
Copy "text" exactly as it appears: only the identifying words themselves (a name, a street, a number), never a field
label, a whole sentence or surrounding words. One entry per piece; include every occurrence.

Document:
{lines}"""

CATEGORIES = ["person name", "date of birth", "street or door number", "phone", "email", "id or account number",
              "card number, expiry or cvv", "insurance policy number", "biometric id", "licence number",
              "record or reference number", "employer or school", "vehicle plate", "online handle or ip address"]
SCHEMA = {"type": "object", "required": ["mask"], "properties": {"mask": {"type": "array", "items": {
    "type": "object", "required": ["line", "text", "why"], "properties": {
        "line": {"type": "integer"}, "text": {"type": "string"}, "why": {"type": "string", "enum": CATEGORIES}}}}}}
CHECKS = {  # cheap sanity checks per category, so a confused model cannot mask ordinary words
    "person name": lambda t: all(w[:1].isupper() or w in ("de", "da", "das", "do", "dos", "e") for w in t.split()),
    "date of birth": lambda t: bool(re.search(r"\d{1,2}[/.-]\d{1,2}[/.-]\d{2,4}|\d{1,2} de [a-zç]+ de \d{4}", t)),
}
MAX_WORDS = 8  # an identifier is short; longer pieces are sentences the model should not have returned

RULES = [
    ("email", r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+"),
    ("iban", r"\b[A-Z]{2}\d{2}(?:\s?[\dA-Z]{4}){3,7}(?:\s?[\dA-Z]{1,4})?\b"),
    ("ip address", r"\b\d{1,3}(?:\.\d{1,3}){3}\b"),
    ("phone", r"\+?351[\s]?\d{3}[\s]?\d{3}[\s]?\d{3}|\b9\d{2}\s?\d{3}\s?\d{3}\b|\b2\d{2}\s?\d{3}\s?\d{3}\b"),
    ("card", r"\b\d{4}(?:[\s-]\d{4}){3}\b"),
    ("citizen card", r"\b\d{8}[-\s]?\d[A-Z]{2}\d\b"),
    ("date of birth", r"\b\d{2}/\d{2}/\d{4}\b"),
    ("card expiry", r"(?<=validade )\d{2}/\d{2}\b"),
    ("cvv", r"(?<=CVV )\d{3,4}\b"),
    ("id number", r"(?<=NIF: )\d{9}\b|(?<=Social: )\d{11}\b|(?<=nº )\d{6,}\b"),
    ("code", r"\b[A-Z]{2,}(?:-[A-Z0-9]+)*-\d[\w-]*\b|\b\d{4,}-[A-Z]{2}\b"),
    ("postal code", r"\b\d{4}-\d{3}\b"),
    ("street", r"\b(?:Rua|Avenida|Av\.|Travessa|Largo|Praça|Estrada|Alameda|Calçada|Beco|Urbanização|Bairro)"
               r"(?:\s+(?:d[aoe]s?|de|[A-ZÁÉÍÓÚÂÊÔÃÕÇ][\w.]*))+(?:,\s*\d+[A-Za-z]?\b)?"),
    ("long number", r"(?<![\w/.,-])\d{6,}(?![\w/,-])|\b\d{3}(?:\s\d{3}){2}\b"),  # IDs; amounts and years are shorter
]
TITLES = {"Dr", "Dra", "Sr", "Sra", "D", "Eng", "Prof"}


def extract(pdf):
    if pdf.suffix == ".txt":
        text = pdf.read_text()
    else:
        import fitz  # PyMuPDF
        text = "\n".join(page.get_text() for page in fitz.open(pdf))
    return [line.strip() for line in text.splitlines() if line.strip()]


def ask(model, lines, host="http://localhost:11434"):
    numbered = "\n".join(f"{i + 1}: {line}" for i, line in enumerate(lines))
    body = dict(model=model, stream=False, think=False, format=SCHEMA, options=dict(temperature=0, num_ctx=8192),
                messages=[dict(role="user", content=PROMPT.format(policy=POLICY, lines=numbered))])
    request = urllib.request.Request(f"{host}/api/chat", json.dumps(body).encode(), {"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=600) as response:
        content = json.loads(response.read())["message"]["content"]
    return json.loads(content).get("mask", [])  # a list of dicts, per SCHEMA


def spans(line, pieces):
    """Character spans of each piece in the line (all occurrences)."""
    out = []
    for piece in pieces:
        piece = piece.strip(" ,.;:()")
        if piece:
            out += [(m.start(), m.end()) for m in re.finditer(re.escape(piece), line)]
    return out


def mask(line, ranges):
    """Every word touching a masked range becomes one `*`; punctuation around the word is kept."""
    words = []
    for m in re.finditer(r"\S+", line):
        word, start = m.group(), m.start()
        lead, body, tail = re.fullmatch(r"([(\[<\"'#]*)(.*?)([),.;:!?\]>\"']*)", word).groups()  # always matches
        a, b = start + len(lead), start + len(lead) + len(body)
        hit = body and any(s < b and a < e for s, e in ranges)
        words.append(f"{lead}*{tail}" if hit else word)
    return " ".join(words)


CHUNK = 60  # lines per model call; long documents are read in parts (the NOS document is one part)


def detect(lines, model=None, progress=None):
    """Pieces to hide: [{line (1-based), text, why, source}] from rules, the local model (if given) and the consistency
    pass. The model only lists pieces; nothing is rewritten. progress(stage, done, total) is called between steps and
    may raise to cancel."""
    progress = progress or (lambda *a: None)
    progress("rules", 0, 1)
    found = [dict(line=i + 1, text=m.group(), why=name, source="rule")
             for i, line in enumerate(lines) for name, rx in RULES for m in re.finditer(rx, line)]
    parts = range(0, len(lines), CHUNK) if model else []
    items = []
    for k, start in enumerate(parts):
        progress("model", k, len(parts))
        items += [{**item, "line": int(item.get("line", 0)) + start} for item in ask(model, lines[start:start + CHUNK])]
    progress("review", 0, 1)
    for item in items:
        n = int(item.get("line", 0))
        text = str(item.get("text", "")).strip()
        if (1 <= n <= len(lines) and text and ":" not in text and len(text.split()) <= MAX_WORDS
                and item.get("why") in CATEGORIES and CHECKS.get(item["why"], bool)(text) and spans(lines[n - 1], [text])):
            found.append(dict(line=n, text=text, why=item["why"], source="llm"))
    # consistency: a surname masked once is masked wherever it appears alone later ("O Sr. Branco")
    names = {w.strip(".,;:()") for f in found if f["why"] == "person name" for w in f["text"].split()}
    names = {w for w in names if len(w) >= 3 and w[0].isupper() and w not in TITLES}
    for i, line in enumerate(lines):
        for name in names:
            found += [dict(line=i + 1, text=name, why="person name", source="consistency")
                      for _ in re.finditer(rf"(?<!\w){re.escape(name)}(?!\w)", line)]
    return found


def pieces(lines, found):
    """Each occurrence as a character range: [{id, line, start, end, text, why, source}], overlaps merged."""
    by_line = {}
    for f in found:
        for a, b in spans(lines[f["line"] - 1], [f["text"]]):
            by_line.setdefault(f["line"], []).append([a, b, f["why"], f["source"]])
    out = []
    for n in sorted(by_line):
        merged = []
        generic = ("long number", "code")  # when two findings overlap, the more specific category names the piece
        for a, b, why, source in sorted(by_line[n], key=lambda x: (x[0], -x[1], x[2] in generic)):
            if merged and a <= merged[-1][1]:
                merged[-1][1] = max(merged[-1][1], b)
            else:
                merged.append([a, b, why, source])
        out += [dict(id=len(out) + k, line=n, start=a, end=b, text=lines[n - 1][a:b], why=why, source=source)
                for k, (a, b, why, source) in enumerate(merged)]
    return out


def masked_text(lines, chosen):
    """NOS output format: every word of a chosen piece becomes one `*`, punctuation kept."""
    return "\n".join(mask(line, [(c["start"], c["end"]) for c in chosen if c["line"] == i + 1])
                     for i, line in enumerate(lines)) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("pdf", type=Path)
    parser.add_argument("--model", default="gemma4:e4b")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--no-llm", action="store_true", help="rules only")
    args = parser.parse_args()
    lines = extract(args.pdf)
    started = time.perf_counter()
    found = detect(lines, None if args.no_llm else args.model)
    seconds = round(time.perf_counter() - started, 1)
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "submission.txt").write_text(masked_text(lines, pieces(lines, found)))
    (args.out / "report.json").write_text(json.dumps(dict(model=None if args.no_llm else args.model, seconds=seconds,
                                                          masked=found), ensure_ascii=False, indent=1) + "\n")
    print(f"{len(found)} pieces masked ({sum(f['source'] == 'llm' for f in found)} from the LLM, {seconds}s) -> {args.out}")


if __name__ == "__main__":
    main()
