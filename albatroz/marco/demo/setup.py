"""Loads the public demo photos (photos.json: CC-licensed, credited) into a running Marco, for screenshots and the
demo video. Never the JunctionX panoramas: those are not for public distribution.

    MARCO_HOME=/tmp/marco-demo python marco/server.py &
    python marco/demo/setup.py [--investigate]          # --investigate: run Claude on each (your own login)
"""
import json
import sys
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import geo  # noqa: E402
import photo  # noqa: E402

BASE = "http://127.0.0.1:8768"
UA = {"User-Agent": "Marco/1.0 (photo locator app; github.com/DmcpEI)"}


def call(path, body=None, raw=None, headers=None):
    data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
    h = {"X-Marco": "1", **({"Content-Type": "application/json"} if body is not None else {}), **(headers or {})}
    with urllib.request.urlopen(urllib.request.Request(BASE + path, data=data, headers=h, method="POST" if data is not None else "GET"), timeout=600) as r:
        return json.load(r)


def main():
    ids = {}
    for p in json.loads((Path(__file__).parent / "photos.json").read_text()):
        with urllib.request.urlopen(urllib.request.Request(p["url"], headers=UA), timeout=60, context=geo.SSL) as r:
            data = r.read()
        if p.get("gps"):  # a deliberately wrong location, for the metadata check
            tmp = Path("/tmp") / p["name"]
            tmp.write_bytes(data)
            data = photo.geotag(tmp, *p["gps"])
        ids[p["key"]] = call("/api/cases", raw=data, headers={"X-Name": p["name"]})["id"]
        print(p["key"], "->", ids[p["key"]])
    if "--investigate" in sys.argv:
        jobs = {k: call(f"/api/cases/{i}/agent", {"ask": False})["job"] for k, i in ids.items()}
        while jobs:
            time.sleep(5)
            for k, j in list(jobs.items()):
                state = call(f"/api/jobs/{j}")
                if state["state"] != "running":
                    print(k, state["state"], state.get("error", ""))
                    del jobs[k]
    (Path("/tmp") / "marco-demo-ids.json").write_text(json.dumps(ids))


if __name__ == "__main__":
    main()
