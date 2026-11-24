"""Reading and redacting documents: PDF with text, scanned PDF (OCR with Apple Vision, on device), Word (.docx) and
plain text. Every reader returns the lines the engine sees plus what is needed to redact the original file.
"""
import io
import re
from pathlib import Path

import pymupdf

BLOCK = "█"


class Document:
    def __init__(self, name, data, kind, lines, locate=None):
        self.name, self.data, self.kind, self.lines, self.locate = name, data, kind, lines, locate or []


def read(name, data):
    suffix = Path(name).suffix.lower()
    if suffix == ".pdf":
        return read_pdf(name, data)
    if suffix == ".docx":
        return read_docx(name, data)
    if suffix in (".txt", ".md", ".csv", ""):
        text = data.decode("utf-8", errors="replace")
        return Document(name, data, "txt", [l.strip() for l in text.splitlines() if l.strip()])
    raise ValueError(f"Formato não suportado: {suffix} (use PDF, Word .docx ou texto)")


# ---- PDF (text layer, or OCR for pages that are only an image) -------------------------------------------------
def read_pdf(name, data):
    lines, locate, scanned = [], [], 0
    with pymupdf.open(stream=data, filetype="pdf") as doc:
        for number, page in enumerate(doc):
            found = [(text, ("text", number, tuple(line["bbox"])))
                     for block in page.get_text("dict")["blocks"] for line in block.get("lines", [])
                     if (text := "".join(span["text"] for span in line["spans"]).strip())]
            if not found:  # no text layer: a scan or a photo of a page
                found = [(text, ("ocr", number, candidate)) for text, candidate in ocr_page(page)]
                scanned += bool(found)
            for text, where in found:
                lines.append(text)
                locate.append(where)
    return Document(name, data, "scan" if scanned else "pdf", lines, locate)


def ocr_page(page, dpi=200):
    """Lines of text on a page image with Apple Vision (runs on this Mac, no network). Returns (text, candidate);
    the candidate gives exact boxes for any character range later."""
    try:
        import Vision
        from Foundation import NSData
    except ImportError:  # not a Mac / pyobjc missing
        return []
    png = page.get_pixmap(dpi=dpi).tobytes("png")
    handler = Vision.VNImageRequestHandler.alloc().initWithData_options_(NSData.dataWithBytes_length_(png, len(png)), None)
    request = Vision.VNRecognizeTextRequest.alloc().init()
    request.setRecognitionLevel_(Vision.VNRequestTextRecognitionLevelAccurate)
    request.setRecognitionLanguages_(["pt-PT", "pt-BR", "en-US"])
    request.setUsesLanguageCorrection_(True)
    handler.performRequests_error_([request], None)
    found = []
    for observation in request.results() or []:
        candidate = observation.topCandidates_(1)[0]
        box = observation.boundingBox()  # normalised, origin bottom-left
        found.append((-box.origin.y - box.size.height, box.origin.x, str(candidate.string()).strip(), candidate))
    found.sort(key=lambda f: (round(f[0], 2), f[1]))  # top to bottom, then left to right
    return [(text, candidate) for _, _, text, candidate in found if text]


def ocr_box(page, candidate, start, end):
    from Foundation import NSMakeRange
    observation, _ = candidate.boundingBoxForRange_error_(NSMakeRange(start, end - start), None)
    box, width, height = observation.boundingBox(), page.rect.width, page.rect.height
    return pymupdf.Rect(box.origin.x * width, (1 - box.origin.y - box.size.height) * height,
                        (box.origin.x + box.size.width) * width, (1 - box.origin.y) * height)


def redact_pdf(document, chosen):
    """True redaction: text (and, on scans, the image pixels) under each box is removed. Metadata is cleared."""
    doc = pymupdf.open(stream=document.data, filetype="pdf")
    for c in chosen:
        kind, number, where = document.locate[c["line"] - 1]
        page = doc[number]
        if kind == "ocr":
            rects = [ocr_box(page, where, c["start"], c["end"]) + (-2, -2, 2, 2)]
        else:
            hits = page.search_for(c["text"], clip=pymupdf.Rect(where) + (-1, -1, 1, 1))
            nth = document.lines[c["line"] - 1][:c["start"]].count(c["text"])
            rects = [hits[nth]] if nth < len(hits) else hits
        for rect in rects:
            page.add_redact_annot(rect, fill=(0, 0, 0))
    for page in doc:
        page.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_PIXELS)  # blank the scanned pixels under the boxes
    doc.set_metadata({})
    doc.del_xml_metadata()
    data = doc.tobytes(garbage=4, deflate=True)
    doc.close()
    return data


# ---- Word -------------------------------------------------------------------------------------------------------
def paragraphs(doc):
    """Every paragraph with text: body, tables (also nested), headers and footers."""
    def walk(container):
        for paragraph in container.paragraphs:
            yield paragraph
        for table in getattr(container, "tables", []):
            for row in table.rows:
                for cell in row.cells:
                    yield from walk(cell)
    yield from walk(doc)
    for section in doc.sections:
        for part in (section.header, section.footer, section.first_page_header, section.first_page_footer):
            yield from walk(part)


def read_docx(name, data):
    import docx
    doc = docx.Document(io.BytesIO(data))
    lines, locate, seen = [], [], {}
    for index, paragraph in enumerate(paragraphs(doc)):
        if id(paragraph._p) in seen:  # merged table cells repeat the same paragraph
            continue
        seen[id(paragraph._p)] = paragraph._p  # keep the element alive so its id is not reused
        text = paragraph.text
        if text.strip():
            lead = len(text) - len(text.lstrip())
            lines.append(text.strip())
            locate.append((index, lead))
    return Document(name, data, "docx", lines, locate)


def redact_docx(document, chosen):
    """Hidden characters become █ inside their own runs, so fonts and layout stay; author metadata and comments go."""
    import docx
    doc = docx.Document(io.BytesIO(document.data))
    all_paragraphs = list(paragraphs(doc))
    ranges = {}
    for c in chosen:
        index, lead = document.locate[c["line"] - 1]
        ranges.setdefault(index, []).append((c["start"] + lead, c["end"] + lead))
    for index, spans in ranges.items():
        at = 0
        for run in all_paragraphs[index].runs:
            text = run.text
            if any(a < at + len(text) and at < b for a, b in spans):
                run.text = "".join(BLOCK if any(a <= at + k < b for a, b in spans) and not ch.isspace() else ch
                                   for k, ch in enumerate(text))
            at += len(text)
    properties = doc.core_properties
    for field in ("author", "last_modified_by", "title", "subject", "keywords", "comments", "category"):
        setattr(properties, field, "")
    comments = [rel for rel in doc.part.rels.values() if rel.reltype.endswith("/comments")]
    for rel in comments:
        rel.target_part._element.clear() if hasattr(rel.target_part, "_element") else None
    out = io.BytesIO()
    doc.save(out)
    return out.getvalue()


# ---- export ------------------------------------------------------------------------------------------------------
def redacted_file(document, chosen, masked_text):
    """(file name, bytes, mime) of the redacted original."""
    stem = re.sub(r"[^\w.-]", "_", Path(document.name).stem)
    if document.kind in ("pdf", "scan"):
        return f"{stem}-rasurado.pdf", redact_pdf(document, chosen), "application/pdf"
    if document.kind == "docx":
        return (f"{stem}-rasurado.docx", redact_docx(document, chosen),
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document")
    return f"{stem}-rasurado.txt", masked_text(document.lines, chosen).encode(), "text/plain; charset=utf-8"
