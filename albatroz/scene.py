"""Scene reading with a local vision model (Ollama): four views around the panorama -> where it could be.

The model answers in a fixed JSON shape: a short description of what it sees, the country and region, and
candidate places with probabilities. Place names are turned into coordinates by geo.py, never by the model.
"""
import base64
import json
import urllib.request
from pathlib import Path

from views import jpeg, perspective

OLLAMA = "http://localhost:11434"
SCHEMA = {
    "type": "object",
    "properties": {
        "observations": {"type": "array", "items": {"type": "string"}},
        "country": {"type": "object", "properties": {"PT": {"type": "number"}, "ES": {"type": "number"},
                                                     "FR": {"type": "number"}}, "required": ["PT", "ES", "FR"]},
        "candidates": {"type": "array", "items": {"type": "object", "properties": {
            "place": {"type": "string"}, "region": {"type": "string"}, "country": {"type": "string"},
            "probability": {"type": "number"}, "why": {"type": "string"}},
            "required": ["place", "region", "country", "probability", "why"]}},
    },
    "required": ["observations", "country", "candidates"],
}
PROMPT = """These are four views (front, right, back, left) cut from one 360-degree panorama taken at ground level
on {date} at {time} local time. The place is labelled {label}. It is in mainland Portugal (most likely), Spain or
France.

Work like a GeoGuessr expert. First list up to 12 short observations (under 15 words each) from ALL four views, including the background and
small things: vegetation (cork oak, olive, eucalyptus, pine, vineyards), terrain, building style and materials,
roof tiles, road markings and surface (asphalt, cobbles, calçada), signs and text, poles and street lamps, landmarks,
water, the sun's position. Then give the probability of each country and up to 5 candidate places (a town, village,
neighbourhood or landmark that a map search can find), most likely first, with probabilities that reflect real
uncertainty. If you cannot tell, say so with low probabilities; do not invent precise places."""


def views(pano, size=768):
    return [perspective(pano, yaw, 0, 100, size, int(size * 0.75)) for yaw in (0, 90, 180, 270)]


CACHE = Path(__file__).parent / "work" / "scene"


def read_scene(pano, captured, urban, model="gemma4:e4b", name=None):
    path = CACHE / f"{name}.{model.replace(':', '_')}.json" if name else None
    if path and path.exists():
        return json.loads(path.read_text())
    try:
        result = _ask(pano, captured, urban, model)
    except ValueError:  # the answer ran past the length cap: ask again for a shorter one
        try:
            result = _ask(pano, captured, urban, model, short=True)
        except ValueError as e:
            result = {"observations": [], "country": {}, "candidates": [], "error": str(e)[:200]}
    if path:
        CACHE.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(result, ensure_ascii=False))
    return result


def _ask(pano, captured, urban, model, short=False):
    date, time_ = captured.split(" ")
    images = [base64.b64encode(jpeg(v, 85)).decode() for v in views(pano)]
    body = {"model": model, "stream": False, "format": SCHEMA, "keep_alive": "30m", "think": False,
            "options": {"temperature": 0, "num_ctx": 8192, "num_predict": 1400 if short else 900},
            "messages": [{"role": "user", "images": images,
                          "content": PROMPT.format(date=date, time=time_[:5], label="Urban" if urban else "non-Urban")
                          + ("\nKeep it short: at most 6 observations and 3 candidates." if short else "")}]}
    req = urllib.request.Request(f"{OLLAMA}/api/chat", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=600) as r:
        return json.loads(json.load(r)["message"]["content"])
