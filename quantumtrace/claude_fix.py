"""Fix with Claude: one source file rewritten to quantum-safe cryptography by a sandboxed Claude Code session on the
user's own `claude` login (a subscription bills nothing per use). The session runs in an empty folder holding only a
copy of that file; it may edit that copy and write its notes, read, and search the web for library APIs. Nothing
else: no shell, no other files, no personal settings, hooks or MCP servers.

    python claude_fix.py path/to/file.py        # fixes a copy, prints the diff and the notes
"""
import difflib
import json
import re
import subprocess
import sys
import time
from pathlib import Path

LANGUAGE = {".py": "Python", ".java": "Java", ".go": "Go", ".js": "JavaScript", ".ts": "TypeScript", ".c": "C", ".rs": "Rust"}

PROMPT = """You are migrating one source file to post-quantum-safe cryptography.
File: {path} ({language}). A scanner found these uses of cryptography in it:
{findings}

Edit {path} in place with the Edit tool so that:
- key exchange and encryption to a public key (RSA, DH, ECDH, X25519) move to ML-KEM (FIPS 203), hybrid with X25519
  where the library supports it;
- signatures (RSA, ECDSA, Ed25519, DSA) move to ML-DSA (FIPS 204), or SLH-DSA (FIPS 205) where it fits better;
- symmetric ciphers and hashes get 256-bit strength (AES-256, SHA-384 or SHA-512); broken ones (MD5, SHA-1 for
  security, DES, 3DES, RC4) go entirely;
- you use APIs that exist today for this language (for example Python cryptography 47+ or liboqs-python, Go 1.24
  crypto/mlkem, Java JDK 24 ML-KEM/ML-DSA or BouncyCastle 1.79+). If unsure an API exists, check with a web search;
- behaviour, public functions and style stay the same; change as little as possible; leave unrelated code alone.
Where a change cannot be made safely in this file alone (a protocol peer or stored keys must change too), make the
safe part and add a short comment saying what else must change.

Then write {notes} with exactly this JSON:
{{"summary": "one or two sentences", "changes": ["..."], "caveats": ["..."], "dependencies": ["package>=version"]}}
Work briefly: read the file, make the edits, write the notes."""


def findings_text(findings):
    rows = []
    for f in findings:
        alg = f["asset"] + (f"-{f['param']}" if f.get("param") else "")
        lines = ", ".join(str(x) for x in (f.get("lines") or [f.get("line")]) if x)
        rows.append(f"- {alg} ({f['tier']}{', broken today' if f.get('broken') else ''}) line {lines or '?'}: {f.get('evidence', '')[:160]}")
    return "\n".join(rows) or "- (none listed)"


def run(workdir, rel, source, findings, minutes=8, model=None):
    """-> {"diff", "notes", "seconds"} or {"failed": True, "error"}; the conversation is kept in workdir/log.jsonl."""
    workdir = Path(workdir).resolve()
    files = workdir / "files"
    target = (files / rel).resolve()
    if not str(target).startswith(str(files) + "/"):
        raise ValueError("bad file path")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(source)
    notes = workdir / "notes.json"
    notes.unlink(missing_ok=True)
    prompt = PROMPT.format(path=rel, language=LANGUAGE.get(target.suffix, "source code"), findings=findings_text(findings), notes=notes)
    # Edit(//absolute path) is the rule that lets the Write and Edit tools touch exactly that file
    tools = f"Read,Edit(/{target}),Edit(/{notes}),WebSearch,WebFetch"
    cmd = ["claude", "-p", prompt, "--output-format", "stream-json", "--verbose", "--allowedTools", tools,
           "--setting-sources", "project", "--strict-mcp-config"] + (["--model", model] if model else [])
    started = time.time()
    with open(workdir / "log.jsonl", "w") as log:
        try:
            subprocess.run(cmd, cwd=files, stdout=log, stderr=subprocess.STDOUT, timeout=minutes * 60 + 120)
        except subprocess.TimeoutExpired:
            pass
    new = target.read_text()
    if new == source:
        return {"failed": True, "error": "Claude did not change the file (usage limit, timeout, or nothing it could change safely)"}
    diff = "".join(difflib.unified_diff(source.splitlines(True), new.splitlines(True), f"a/{rel}", f"b/{rel}"))
    try:
        note = json.loads(notes.read_text())
    except (OSError, ValueError):
        note = {}
    return {"diff": diff, "notes": note, "seconds": round(time.time() - started), "file": rel}


def steps(workdir):
    """What the session did, readable: [{kind, text}] from its log (reading, searching, each edit, its remarks)."""
    path = Path(workdir) / "log.jsonl"
    out = []
    if not path.exists():
        return out
    for line in path.read_text().splitlines():
        try:
            m = json.loads(line)
        except ValueError:
            continue
        if m.get("type") != "assistant":
            continue
        for c in m["message"].get("content") or []:
            if c.get("type") == "text" and c["text"].strip():
                text = re.sub(r"```.*?```", "", c["text"], flags=re.S).strip()
                if text:
                    out.append({"kind": "note", "text": text[:800]})
            elif c.get("type") == "tool_use":
                a, name = c.get("input") or {}, c["name"]
                if name == "Read":
                    out.append({"kind": "read", "text": f"Reading {Path(a.get('file_path', '')).name}"})
                elif name in ("Edit", "MultiEdit") and not str(a.get("file_path", "")).endswith("notes.json"):
                    out.append({"kind": "edit", "text": "Editing", "old": str(a.get("old_string", ""))[:400], "new": str(a.get("new_string", ""))[:400]})
                elif name == "Write":
                    out.append({"kind": "write", "text": "Writing its notes" if str(a.get("file_path", "")).endswith("notes.json") else "Writing the file"})
                elif name == "WebSearch":
                    out.append({"kind": "search", "text": f"Web search: {a.get('query', '')}"})
                elif name == "WebFetch":
                    out.append({"kind": "fetch", "text": f"Reading {a.get('url', '')}"})
    return out


if __name__ == "__main__":
    src = Path(sys.argv[1])
    work = Path("/tmp") / f"claude-fix-{int(time.time())}"
    sys.path.insert(0, str(Path(__file__).parent))
    from scan import scan
    found = [f for f in scan(src) if f["tier"] not in ("safe", "info")]
    result = run(work, src.name, src.read_text(), found)
    print(result.get("diff") or result)
    print(json.dumps(result.get("notes", {}), indent=1))
