"""Redact a whole folder without review: every file in, a redacted copy + an audit log out, and a CSV report.

    python rasura/batch.py ~/Documentos/para-partilhar ~/Documentos/rasurados --model gemma4:e4b

Supports PDF (also scanned), Word .docx and text. Files are analysed one at a time on this computer.
"""
import argparse
import sys
import zipfile
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parent.parent)]
import server  # noqa: E402  (same outputs as the app: redacted file, audit log, report)

SUPPORTED = {".pdf", ".docx", ".txt", ".md"}


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("inbox", type=Path)
    parser.add_argument("outbox", type=Path)
    parser.add_argument("--model", default="gemma4:e4b", help='Ollama model, or "rules"')
    args = parser.parse_args()
    files = sorted(p for p in args.inbox.rglob("*") if p.suffix.lower() in SUPPORTED and not p.name.startswith("."))
    items = []
    for n, path in enumerate(files, 1):
        job = f"cli-{n}"
        server.JOBS[job] = dict(state="running", cancel=False)
        server.run_job(job, path.name, path.read_bytes(), None if args.model == "rules" else args.model)
        state = server.JOBS[job]
        if state["state"] != "done":
            print(f"[{n}/{len(files)}] {path.name}: {state.get('error', state['state'])}")
            continue
        result = state["result"]
        items.append(dict(doc=result["doc"], pieces=result["pieces"]))
        print(f"[{n}/{len(files)}] {path.name}: {len(result['pieces'])} dados ocultados ({result['seconds']} s)")
    if not items:
        sys.exit("Nenhum ficheiro rasurado.")
    args.outbox.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(__import__("io").BytesIO(server.batch_zip(items))) as archive:
        archive.extractall(args.outbox)
    print(f"Pronto: {args.outbox} (rasurados/, registos/, relatorio.csv)")


if __name__ == "__main__":
    main()
