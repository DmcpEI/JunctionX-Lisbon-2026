"""The Claude agent: one panorama per fresh, headless Claude Code session, sandboxed. It runs on whatever `claude` is
logged into (here the claude.ai subscription, so no API billing; the cost in the log is notional).

The session runs in its own folder holding only the views of this panorama (and a copy of it for zooming), so it
cannot read the answer key. It may run only the toolbox (tools.py), search the web and read images. Its whole
conversation is kept as JSON (the challenge requires the logs), and it must write its candidates to answer.json.

    python agent.py IMG_20260911_125512_00_749.jpg          # one panorama
    python agent.py --stage 1 --limit 5                      # several
"""
import argparse
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

from PIL import Image

from views import load, perspective

HERE = Path(__file__).resolve().parent
PY = HERE / ".venv/bin/python"
WORK = HERE / "work" / "agent"
KEY = {k["file"]: k for k in json.loads((HERE / "data/key/locations.json").read_text())}

PROMPT = """You are locating a 360-degree panorama for a geolocation challenge. Mostly mainland Portugal (often the
Lisbon area and the Tejo valley), sometimes Spain or France. Ground level, daylight, taken {date} at {time}
(camera local time). The organisers label it {label}.

Files in this folder:
- overview.jpg: the whole equirectangular panorama (yaw -180 at the left edge, 0 in the centre, +180 at the right)
- view_<yaw>.jpg: eight 90-degree views around the horizon
- {name}: the full-resolution original (6080x3040), for zooming only through the toolbox
Text read automatically (may contain errors): {ocr}

Toolbox (run with Bash exactly like this):
  {py} {tools} view {name} <yaw> <pitch> <fov>   zoom anywhere: small fov (10-30) reads distant signs and plates
  {py} {tools} geocode "<name>"                    places in Portugal/Spain/France
  {py} {tools} near <lat> <lon> [radius_m]         what OpenStreetMap has around a point (roads, surfaces, names)
  {py} {tools} sat <lat> <lon> [zoom 16-19]        satellite image centred on the point (north up)
  {py} {tools} sun {name} <lat> <lon>            sun position at capture time and the compass heading of yaw 0
Run each command on its own, exactly as above: no cd, no variables, no chaining with ; or &&.
Web search and web fetch are allowed.

Method:
1. Look at every view, including the background and small details: signs, plates, shop names, church towers,
   hills on the horizon, vegetation, poles, lamps, paving. Zoom into anything that could name the place.
2. Build candidate places, then VERIFY each against the map: compare the satellite image and OpenStreetMap around
   it with the layout you see (roads, buildings, water, open fields), using the sun to orient yourself. Drop
   candidates whose layout does not match, however well the name fits. Repeated, generic things (cork oaks,
   eucalyptus, poles, lamps) do not identify a place on their own.
3. Scoring: distance d to the truth gives {scale}. Precision matters: for urban scenes aim for the exact spot.
4. Be honest about uncertainty: probabilities must reflect how sure you are.

When done (at most about {minutes} minutes of work), write {answer} with the Write tool, and also end your final
message with the same JSON:
{{"candidates": [{{"lat": 0.0, "lon": 0.0, "probability": 0.0, "evidence": "..."}}], "summary": "..."}}
with up to 10 candidates, probabilities summing to at most 1."""


def prepare(file, folder):
    folder.mkdir(parents=True, exist_ok=True)
    pano = load(HERE / "data/panoramas" / file)
    Image.fromarray(pano).resize((2400, 1200)).save(folder / "overview.jpg", quality=85)
    for yaw in range(-180, 180, 45):
        Image.fromarray(perspective(pano, yaw, 0, 90, 1024, 768)).save(folder / f"view_{yaw}.jpg", quality=85)
    shutil.copy(HERE / "data/panoramas" / file, folder / file)


def ocr_hint(file):
    path = HERE / "work/ocr" / f"{Path(file).stem}.json"
    if not path.exists():
        return "(none)"
    texts = [f"{t['text']} (yaw {t['yaw']:.0f})" for t in json.loads(path.read_text())["texts"] if t["conf"] >= 0.5]
    return "; ".join(texts[:40]) or "(none)"


def from_log(folder):
    """The answer from the session's final message, when the file was not written."""
    for line in reversed((folder / "log.jsonl").read_text().splitlines()):
        if '"type":"result"' not in line:
            continue
        text = json.loads(line).get("result") or ""
        start = text.find('{"candidates"')
        if start < 0:
            break
        depth = 0
        for i, ch in enumerate(text[start:], start):
            depth += ch == "{"
            depth -= ch == "}"
            if depth == 0:
                try:
                    return json.loads(text[start:i + 1])
                except ValueError:
                    break
        break
    return {"candidates": []}


def run(file, model=None, minutes=10):
    k = KEY[file]
    folder = WORK / Path(file).stem
    if (folder / "answer.json").exists():
        return json.loads((folder / "answer.json").read_text())
    prepare(file, folder)
    date, time_ = k["captured"].split(" ")
    scale = ("theta = 2/(1 + d/100 m): 100 m off halves the score" if k["urban"]
             else "theta = 2/(1 + d/10 km): 10 km off halves the score")
    prompt = PROMPT.format(date=date, time=time_[:5], label="Urban" if k["urban"] else "non-Urban", ocr=ocr_hint(file),
                           py=PY, tools=HERE / "tools.py", scale=scale, minutes=minutes, name=file,
                           answer=folder / "answer.json")
    tools = f"Bash({PY} {HERE / 'tools.py'}:*),Read,Write({folder / 'answer.json'}),WebSearch,WebFetch"
    cmd = ["claude", "-p", prompt, "--output-format", "stream-json", "--verbose", "--allowedTools", tools,
           "--setting-sources", "project", "--strict-mcp-config",  # no personal hooks, plugins or MCP servers
           "--add-dir", str(HERE / "work/agent_files")] + (["--model", model] if model else [])
    started = time.time()
    with open(folder / "log.jsonl", "w") as log:
        try:
            subprocess.run(cmd, cwd=folder, stdout=log, stderr=subprocess.STDOUT, timeout=minutes * 60 + 300)
        except subprocess.TimeoutExpired:
            pass
    (folder / file).unlink(missing_ok=True)  # keep only the views and the log
    answer = json.loads((folder / "answer.json").read_text()) if (folder / "answer.json").exists() else from_log(folder)
    if not answer.get("candidates"):  # usage limit, timeout or crash: keep the log, leave it to be run again
        (folder / "answer.json").unlink(missing_ok=True)
        return {"candidates": [], "failed": True}
    answer["seconds"] = round(time.time() - started)
    (folder / "answer.json").write_text(json.dumps(answer, ensure_ascii=False, indent=1))
    return answer


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("files", nargs="*")
    parser.add_argument("--stage", type=int)
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--model")
    parser.add_argument("--minutes", type=int, default=10)
    args = parser.parse_args()
    files = args.files or [f for f, k in KEY.items() if k["stage"] == args.stage and (HERE / "data/panoramas" / f).exists()]
    for f in files[:args.limit or None]:
        a = run(f, args.model, args.minutes)
        print(f, a.get("seconds"), json.dumps(a.get("candidates", [])[:2], ensure_ascii=False)[:200], flush=True)
    sys.exit(0)
