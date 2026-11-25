"""The Claude agent: one panorama per fresh, headless Claude Code session, sandboxed. It runs on whatever `claude` is
logged into (here the claude.ai subscription, so no API billing; the cost in the log is notional).

The session runs in its own folder holding only the views of this panorama (and a copy of it for zooming), so it
cannot read the answer key. It may run only the toolbox (tools.py), search the web and read images. Its whole
conversation is kept as JSON (the challenge requires the logs), and it must write its candidates to answer.json.
With `ask`, it may instead stop with one multiple-choice question; resume() carries on with the human's answer or a cue.

    python agent.py IMG_20260911_125512_00_749.jpg          # one panorama
    python agent.py --stage 1 --limit 5                      # several
"""
import argparse
import json
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

from PIL import Image

from tools import OUT as FILES
from photo import without_gps
from views import load, perspective

HERE = Path(__file__).resolve().parent
if getattr(sys, "frozen", False):  # the packaged app runs the toolbox itself: Marco --tools <command> ...
    PY, TOOLS = Path(sys.executable), "--tools"
else:
    PY, TOOLS = HERE / ".venv/bin/python", HERE / "tools.py"
WORK = HERE / "work" / "agent"
_KEY = HERE / "data/key/locations.json"
KEY = {k["file"]: k for k in json.loads(_KEY.read_text())} if _KEY.exists() else {}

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

OPEN = """You are locating where a photo was taken: {what}. It could be anywhere in the world. {when}{camera}
Files in this folder:
{files}Text read automatically (may contain errors): {ocr}

Toolbox (run with Bash exactly like this):
{zoom_line}
  {py} {tools} find "<name>"                       places anywhere in the world (OpenStreetMap)
  {py} {tools} near <lat> <lon> [radius_m]         what OpenStreetMap has around a point (roads, surfaces, names)
  {py} {tools} sat <lat> <lon> [zoom 16-19]        satellite image centred on the point (north up)
  {py} {tools} sun {name} <lat> <lon>            sun position at capture time{sun_extra}
Run each command on its own, exactly as above: no cd, no variables, no chaining with ; or &&.
Web search and web fetch are allowed.

Method:
1. Look at everything, including the background and small details: signs, plates, shop names, language, road
   markings, bollards, poles, architecture, vegetation, terrain, the sun. Zoom into anything that could name the
   place. Narrow down country, then region, then the spot.
2. Build candidate places, then VERIFY each against the map: compare the satellite image and OpenStreetMap around
   it with what you see (roads, buildings, water, open fields). Drop candidates whose layout does not match,
   however well the name fits. Common things (a kind of tree, a generic lamp post) do not identify a place alone.
3. Precision matters: aim for the exact spot the photo was taken from, not just the town.
4. Be honest about uncertainty: probabilities must reflect how sure you are.

When done (at most about {minutes} minutes of work), write {answer} with the Write tool, and also end your final
message with the same JSON:
{{"candidates": [{{"lat": 0.0, "lon": 0.0, "probability": 0.0, "evidence": "..."}}], "place": "...", "summary": "..."}}
with up to 10 candidates, probabilities summing to at most 1, and "place" a short name for your best candidate as
a person would say it (e.g. "Praça de Carlos Alberto, Porto"). Write the evidence and summary for a reader who
will check your work: say what you saw and how the map confirmed it."""

ASK = """

A human is available. Before you finish, if your best candidate is below about 90% likely, ask them ONE
multiple-choice question: the one whose answer would most change your list (a feature they can check in the image,
a zone, which of your candidate regions). Each question costs 5% of this panorama's score, which pays off whenever
it can settle a real doubt; do not ask when you are already sure.
To ask, write {answer} with your current candidates plus the question, and stop:
{{"question": {{"text": "...", "options": ["...", "..."]}}, "candidates": [...], "summary": "..."}}
(2 to 4 short options). The answer will come back in this conversation."""


def safe(name):
    """The file name as the agent sees it: plain characters only, so it is safe inside the allowed commands."""
    return re.sub(r"[^\w.-]+", "_", Path(name).name)


def prepare(src, name, folder, pano=True):
    folder.mkdir(parents=True, exist_ok=True)
    if not pano:  # an ordinary photo: one overview, and the original (without its GPS) for zooming
        img = Image.open(src).convert("RGB")
        img.thumbnail((2000, 2000))
        img.save(folder / "overview.jpg", quality=88)
        without_gps(src, folder / name)
        return
    pano = load(src)
    Image.fromarray(pano).resize((2400, 1200)).save(folder / "overview.jpg", quality=85)
    for yaw in range(-180, 180, 45):
        Image.fromarray(perspective(pano, yaw, 0, 90, 1024, 768)).save(folder / f"view_{yaw}.jpg", quality=85)
    shutil.copy(src, folder / name)


def ocr_hint(ocr):
    if not ocr:
        return "(none)"
    texts = [f"{t['text']} (yaw {t['yaw']:.0f})" if "yaw" in t else f"{t['text']} ({t['x']:.0%} across, {t['y']:.0%} down)"
             for t in ocr["texts"] if t["conf"] >= 0.5]
    return "; ".join(texts[:40]) or "(none)"


def from_log(folder):
    """The answer from the session's final message, when the file was not written."""
    for line in reversed((folder / "log.jsonl").read_text().splitlines()):
        if '"type":"result"' not in line:
            continue
        text = json.loads(line).get("result") or ""
        start = text.find('{"candidates"')
        if start < 0:
            start = text.find('{"question"')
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


def claude(folder, prompt, minutes, model=None, resume=None):
    # Edit(//absolute path) is the rule that allows the Write tool there; Write(/path) is read as relative and denied,
    # which is why the evaluation's answers came from the final message (from_log)
    tools = f"Bash({PY} {TOOLS}:*),Read,Edit(/{folder / 'answer.json'}),WebSearch,WebFetch"
    cmd = ["claude", "-p", prompt, "--output-format", "stream-json", "--verbose", "--allowedTools", tools,
           "--setting-sources", "project", "--strict-mcp-config",  # no personal hooks, plugins or MCP servers
           "--add-dir", str(FILES.resolve())] + (["--model", model] if model else []) + (["--resume", resume] if resume else [])
    with open(folder / "log.jsonl", "a") as log:
        try:
            subprocess.run(cmd, cwd=folder, stdout=log, stderr=subprocess.STDOUT, timeout=minutes * 60 + 300)
        except subprocess.TimeoutExpired:
            pass


def finish(folder, started, name, previous=None):
    (folder / name).unlink(missing_ok=True)  # keep only the views and the log
    answer = json.loads((folder / "answer.json").read_text()) if (folder / "answer.json").exists() else from_log(folder)
    if not answer.get("candidates") and not answer.get("question"):  # usage limit, timeout or crash: run it again
        (folder / "answer.json").unlink(missing_ok=True)
        if previous:
            (folder / "answer.json").write_text(previous)
        return {"candidates": [], "failed": True}
    answer["seconds"] = round(time.time() - started)
    (folder / "answer.json").write_text(json.dumps(answer, ensure_ascii=False, indent=1))
    return answer


def open_prompt(folder, name, pano, captured, info, ocr, minutes):
    """The prompt for any photo, anywhere (the app's default); the challenge keeps PROMPT, unchanged."""
    if pano:
        files = ("- overview.jpg: the whole equirectangular panorama (yaw -180 at the left edge, 0 in the centre, +180 at "
                 "the right)\n- view_<yaw>.jpg: eight 90-degree views around the horizon\n"
                 f"- {name}: the full-resolution original, for zooming only through the toolbox\n")
        zoom_line = f"  {PY} {TOOLS} view {name} <yaw> <pitch> <fov>   look anywhere: small fov (10-30) reads distant signs"
    else:
        files = f"- overview.jpg: the whole photo\n- {name}: the full-resolution original, for zooming only through the toolbox\n"
        zoom_line = (f"  {PY} {TOOLS} zoom {name} <x> <y> <width>      a close-up centred on x, y (0-1 from the left and top),"
                     " width a fraction of the photo (0.05-0.5)")
    date, time_ = captured.split(" ") if captured else (None, None)
    when = f"Taken {date} at {time_[:5]} (camera clock{', UTC' + info['offset'] if info.get('offset') else ''}). " if date else ""
    camera = f"Camera: {info['camera']}." if info.get("camera") else ""
    if info.get("heading") is not None:
        camera += f" The camera recorded facing {info['heading']:.0f}° (compass)."
    return OPEN.format(what="a 360-degree panorama" if pano else "an ordinary photo", when=when, camera=camera + "\n" if camera else "\n",
                       files=files, ocr=ocr_hint(ocr), zoom_line=zoom_line, py=PY, tools=TOOLS, name=name,
                       sun_extra=" and the compass heading of yaw 0" if pano else "", minutes=minutes,
                       answer=folder / "answer.json")


def session(folder, src, name, captured, urban, ocr=None, ask=False, minutes=10, model=None, mode="challenge",
            pano=True, info=None):
    """A fresh session on one image. src: the image; name: its original file name (the toolbox reads the capture
    time from it or from the metadata). mode "challenge" keeps the evaluated prompt; "open" is for any photo
    anywhere. -> the answer: candidates, summary, and a question when `ask` allowed one."""
    folder, name = Path(folder), safe(name)
    if mode == "open":
        name = Path(name).stem + ".jpg"  # the working copy is always a JPEG
    prepare(src, name, folder, pano)
    date, time_ = captured.split(" ") if captured else ("on an unknown date", "an unknown time")
    scale = ("theta = 2/(1 + d/100 m): 100 m off halves the score" if urban
             else "theta = 2/(1 + d/10 km): 10 km off halves the score")
    prompt = PROMPT.format(date=date, time=time_[:5], label="Urban" if urban else "non-Urban", ocr=ocr_hint(ocr),
                           py=PY, tools=TOOLS, scale=scale, minutes=minutes, name=name,
                           answer=folder / "answer.json") if mode == "challenge" else \
        open_prompt(folder, name, pano, captured, info or {}, ocr, minutes)
    if ask:
        prompt += ASK.format(answer=folder / "answer.json")
    started = time.time()
    claude(folder, prompt, minutes, model)
    return finish(folder, started, name)


def resume(folder, src, name, message, ask=False, minutes=6, model=None, mode="challenge"):
    """Carries the same session on with the human's answer to its question, or a cue."""
    folder, name = Path(folder), safe(name)
    if mode == "open":
        name = Path(name).stem + ".jpg"
    sid = next((json.loads(line).get("session_id") for line in (folder / "log.jsonl").read_text().splitlines()
                if '"subtype":"init"' in line), None)
    if not sid:
        raise ValueError("no Claude session to continue")
    without_gps(src, folder / name)
    previous = (folder / "answer.json").read_text() if (folder / "answer.json").exists() else None
    (folder / "answer.json").unlink(missing_ok=True)
    with open(folder / "log.jsonl", "a") as log:
        log.write(json.dumps({"type": "human", "text": message, "t": time.time()}, ensure_ascii=False) + "\n")
    prompt = (f"{message}\n\nCarry on, then write {folder / 'answer.json'} again with your updated candidates, as before."
              + ("" if ask else " Do not ask further questions."))
    started = time.time()
    claude(folder, prompt, minutes, model, resume=sid)
    return finish(folder, started, name, previous)


def _text(content):
    if isinstance(content, str):
        return content
    return "\n".join(c.get("text", "") for c in content or [] if isinstance(c, dict) and c.get("type") == "text")


def steps(folder):
    """What the agent did, readable: [{kind, text, image?}] from log.jsonl."""
    path = Path(folder) / "log.jsonl"
    if not path.exists():
        return []
    lines = []
    for line in path.read_text().splitlines():
        try:
            lines.append(json.loads(line))
        except ValueError:
            continue
    results = {c["tool_use_id"]: _text(c.get("content")) for m in lines if m.get("type") == "user"
               for c in (m.get("message") or {}).get("content") or [] if isinstance(c, dict) and c.get("type") == "tool_result"}
    out, shown = [], set()
    for m in lines:
        if m.get("type") == "human":
            out.append({"kind": "human", "text": m["text"]})
        if m.get("type") != "assistant":
            continue
        for c in m["message"].get("content") or []:
            if c.get("type") == "text" and c["text"].strip():
                text = re.sub(r"```(?:json)?\s*\{.*?```", "", c["text"], flags=re.S)  # the answer JSON is shown elsewhere
                text = re.sub(r'\{\s*"(?:candidates|question)".*$', "", text, flags=re.S).strip()
                if text:
                    out.append({"kind": "note", "text": text[:1500]})
            elif c.get("type") == "tool_use":
                step = describe(c["name"], c.get("input") or {}, results.get(c["id"], ""))
                if step.get("image") in shown:
                    continue
                if step.get("image"):
                    shown.add(step["image"])
                out.append(step)
    return out


def _num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def describe(name, args, result):
    """One tool call as a step the app can show and animate: kind, text, and where it points (yaw/pitch/fov in
    the panorama, a region of the photo, or a place on the map), plus the image it produced."""
    if name == "Bash":
        m = re.search(r"(?:tools\.py|--tools)\s+(\w+)\s*(.*)", args.get("command", ""))
        if not m:
            return {"kind": "note", "text": args.get("command", "")[:200]}
        sub, raw = m.group(1), m.group(2)
        rest = re.findall(r'"[^"]*"|\S+', raw)
        n = [_num(x) for x in rest]
        image = result.strip().splitlines()[-1] if sub in ("view", "zoom", "sat") and result.strip() else None
        step = {"kind": sub if sub in ("view", "zoom", "geocode", "find", "near", "sat", "sun") else "note"}
        if image and image.endswith(".jpg"):
            step["image"] = image
        if sub == "view" and len(n) > 3 and None not in n[1:4]:
            step.update(text=f"Looking at yaw {n[1]:.0f}°, pitch {n[2]:.0f}°, field of view {n[3]:.0f}°", yaw=n[1], pitch=n[2], fov=n[3])
        elif sub == "zoom" and len(n) > 3 and None not in n[1:4]:
            step.update(text=f"Zooming in at {n[1]:.0%} across, {n[2]:.0%} down", x=n[1], y=n[2], w=n[3])
        elif sub in ("geocode", "find"):
            query = " ".join(rest).strip('"')
            step["text"] = f"Map search: {query}"
            try:
                hits = json.loads(result)
                if hits:
                    step.update(lat=hits[0]["lat"], lon=hits[0]["lon"], found=hits[0]["name"], hits=len(hits))
                else:
                    step["text"] += " (nothing found)"
            except (ValueError, KeyError, TypeError):
                pass
        elif sub in ("near", "sat", "sun") and len(n) > (2 if sub == "sun" else 1):
            lat, lon = (n[1], n[2]) if sub == "sun" else (n[0], n[1])
            if lat is not None and lon is not None:
                step.update(lat=lat, lon=lon)
                step["text"] = {"near": f"Checking OpenStreetMap around {lat:.4f}, {lon:.4f}",
                                "sat": f"Satellite view at {lat:.4f}, {lon:.4f}",
                                "sun": f"Checking the sun's position at {lat:.3f}, {lon:.3f}"}[sub]
        step.setdefault("text", sub)
        return step
    if name == "Read":
        p = args.get("file_path", "")
        return {"kind": "look", "text": f"Looked at {Path(p).name}", **({"image": p} if p.endswith(".jpg") else {})}
    if name == "WebSearch":
        return {"kind": "search", "text": f"Web search: {args.get('query', '')}"}
    if name == "WebFetch":
        return {"kind": "fetch", "text": f"Reading {args.get('url', '')}"}
    if name == "Write":
        return {"kind": "write", "text": "Wrote its answer"}
    return {"kind": "note", "text": name}


def run(file, model=None, minutes=10):
    """The evaluation: one panorama of the organisers' sets, no human help."""
    k = KEY[file]
    folder = WORK / Path(file).stem
    if (folder / "answer.json").exists():
        return json.loads((folder / "answer.json").read_text())
    ocr_path = HERE / "work/ocr" / f"{Path(file).stem}.json"
    ocr = json.loads(ocr_path.read_text()) if ocr_path.exists() else None
    (folder / "log.jsonl").unlink(missing_ok=True)
    return session(folder, HERE / "data/panoramas" / file, file, k["captured"], k["urban"], ocr, False, minutes, model)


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
