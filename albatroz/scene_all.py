"""Runs the local scene reader (Gemma 4 via Ollama) on every panorama of the given stages; results are cached."""
import json
import sys
import time
from pathlib import Path

from scene import read_scene
from views import load

HERE = Path(__file__).parent
stages = {int(a) for a in sys.argv[1:]} or {1, 2}
for i, k in enumerate(k for k in json.loads((HERE / "data/key/locations.json").read_text()) if k["stage"] in stages):
    if not (HERE / "data/panoramas" / k["file"]).exists():
        continue
    t = time.time()
    r = read_scene(load(HERE / "data/panoramas" / k["file"]), k["captured"], k["urban"], name=k["file"][:-4])
    print(f"{i + 1} {k['file']} {time.time() - t:.0f}s {r['country']}", flush=True)
