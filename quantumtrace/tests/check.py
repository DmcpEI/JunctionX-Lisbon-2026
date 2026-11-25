"""Every check in one run: python tests/check.py   (exits non-zero on the first failure)."""
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

from evaluate import SETS, compare  # noqa: E402
from plan import plan  # noqa: E402
from scan import scan  # noqa: E402


def score(name):
    root, keys = SETS[name]
    key = [e for k in keys for e in json.loads((HERE / "data/key" / k).read_text())]
    stats, misses, false_alarms, wrong = compare([f for f in scan(HERE / root) if f["asset"] != "library"], key)
    return misses, false_alarms, wrong


for name in ("samples", "heldout"):
    misses, false_alarms, wrong = score(name)
    assert not misses and not false_alarms and not wrong, (name, misses[:3], false_alarms[:3], wrong[:3])
print("answer keys: samples and heldout all found, no false alarms")

items = plan(scan(HERE / "data/samples"))
assert items[0]["wave"] == "now" and all(i["broken"] for i in items if i["wave"] == "now")
assert any(len(i.get("endpoints", [])) > 1 for i in items), "identical servers are grouped"
print(f"plan: {len(items)} items, broken first, identical servers grouped")

with tempfile.TemporaryDirectory() as tmp:
    env = dict(os.environ, CIFRA_AWS=str(HERE / "tests/fake_aws.py"))
    subprocess.run([sys.executable, str(HERE / "collect_aws.py"), "--region", "eu-west-1", "--out", tmp], check=True,
                   env=env, capture_output=True)
    collected = {(f["where"], f["asset"], f.get("param")) for f in scan(Path(tmp))}
    direct = {(f["where"], f["asset"], f.get("param")) for f in scan(HERE / "data/samples/cloud-posture")}
    assert collected == direct, (collected ^ direct)
print("aws collector: same findings as the exports it replays")

javac = "/opt/homebrew/opt/openjdk/bin/javac"  # macOS's /usr/bin/javac is a stub without a JDK
if Path(javac).exists():
    with tempfile.TemporaryDirectory() as tmp:
        subprocess.run([javac, "-d", tmp, *map(str, (HERE / "data/samples/sample-repos/java").glob("*.java"))], check=True)
        subprocess.run([str(Path(javac).with_name("jar")), "cf", f"{tmp}/app.jar", "-C", tmp, "."], check=True)
        found = {f["asset"] for f in scan(Path(f"{tmp}/app.jar"))}
        assert {"AES", "ECB", "MD5", "SHA-1", "RSA", "Ed25519", "PBKDF2", "SHA-384"} <= found, found
        assert not {"CONSTANTS", "MAKECONCAT"} & found, found  # string-concatenation helpers are not algorithms
    print("builds: a JAR of the Java samples gives the same primitives as the source")

go = shutil.which("go") or "/opt/homebrew/bin/go"
if Path(go).exists():
    with tempfile.TemporaryDirectory() as tmp:
        src = HERE / "data/samples/sample-repos/go"
        for name, expect in (("invoice-service", {"RSA", "SHA-1"}), ("member-directory", {"MD5"}),
                             ("telemetry-relay", {"AES"})):
            subprocess.run([go, "build", "-o", f"{tmp}/{name}", f"./{name}"], cwd=src, check=True,
                           env=dict(os.environ, GOFLAGS="-mod=mod", GOTOOLCHAIN="local"))
            found = {f["asset"] for f in scan(Path(f"{tmp}/{name}"))}
            assert expect <= found, (name, found)
    print("builds: Go binaries show the primitives they link in")

openssl = "/opt/homebrew/bin/openssl"
if Path(openssl).exists():
    from probe import merge, probe
    with tempfile.TemporaryDirectory() as tmp:
        subprocess.run([openssl, "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1", "-subj", "/CN=t",
                        "-keyout", f"{tmp}/k", "-out", f"{tmp}/c"], check=True, capture_output=True)
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        server = subprocess.Popen([openssl, "s_server", "-accept", str(port), "-cert", f"{tmp}/c", "-key", f"{tmp}/k",
                                   "-quiet", "-groups", "X25519MLKEM768:X25519"], stdin=subprocess.PIPE,
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        time.sleep(0.6)
        try:
            found, summary = probe(f"127.0.0.1:{port}")
        finally:
            server.kill()
        used = {f["asset"] for f in merge(found) if not f.get("offered")}
        assert "X25519MLKEM768" in used and "TLS 1.0" not in used, (summary, used)
    print("probe: a local OpenSSL server with ML-KEM is seen as post-quantum, TLS 1.0 refused")
with tempfile.TemporaryDirectory() as home:
    os.environ["CIFRA_HOME"] = home
    sys.path.insert(0, str(HERE / "cifra"))
    import importlib
    import threading
    import urllib.request
    server = importlib.import_module("server")
    httpd = server.serve(0)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}"

    def call(path, body=None, headers=None):
        req = urllib.request.Request(base + path, data=json.dumps(body).encode() if body is not None else None,
                                     headers={"X-Cifra": "1", **(headers or {})})
        with urllib.request.urlopen(req) as r:
            return json.loads(r.read()) if "json" in r.headers.get("Content-Type", "") else r.read()

    job = call("/api/scan", {"sample": True})["job"]
    for _ in range(100):
        j = call(f"/api/jobs/{job}")
        if j["state"] != "running":
            break
        time.sleep(0.1)
    assert j["state"] == "done", j
    record = call(f"/api/scans/{j['scan']}")
    assert record["summary"]["critical"] > 100 and "sources" not in record
    assert call(f"/api/scans/{j['scan']}/plan")[0]["wave"] == "now"
    for fmt in ("cbom", "sarif", "html", "csv", "json"):
        with urllib.request.urlopen(f"{base}/api/scans/{j['scan']}/export/{fmt}") as r:
            assert len(r.read()) > 1000 and "attachment" in r.headers["Content-Disposition"], fmt
    try:
        urllib.request.urlopen(urllib.request.Request(base + "/api/scan", data=b'{"sample": true}'))
        raise AssertionError("a POST without X-Cifra must be refused")
    except urllib.error.HTTPError as e:
        assert e.code == 403
    httpd.shutdown()
print("app server: scan, plan, every export; requests from other sites refused")
print("all checks passed")
