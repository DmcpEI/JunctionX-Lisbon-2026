"""Local solver: evidence from the panorama -> weighted candidate points -> the point with the best expected score,
repeated in all 10 slots (score.py explains why).

Evidence, all computed on this Mac except the map look-ups:
  text    words read by Apple Vision, searched on the map (Photon); a hit counts only if its name matches the text
          almost exactly (one wrong letter allowed), so OCR noise does not become a location
  scene   Gemma 4 (Ollama, local): country probabilities (its named places hurt on the development set)
  prior   where panoramas tend to be when nothing else is known (see PRIORS)

    python solve.py dev            # score on stages 1-2
    python solve.py dev --prior generic
"""
import argparse
import json
import math
import re
import unicodedata
from difflib import SequenceMatcher
from pathlib import Path

from geo import photon
from score import haversine, panorama_score, theta

HERE = Path(__file__).parent
_KEY = HERE / "data/key/locations.json"
KEY = json.loads(_KEY.read_text()) if _KEY.exists() else []  # absent in the packaged app
STOP = {"museu", "museum", "cafe", "café", "rua", "avenida", "praça", "largo", "farmacia", "farmácia", "hotel",
        "restaurante", "bar", "igreja", "escola", "banco", "entrada", "saida", "saída", "stop", "parking",
        "proibido", "excepto", "aberto", "open", "closed", "coffee", "shop", "cafetaria", "beer", "cerveja", "gestão",
        "investimento", "massage", "thai", "modern", "timeless", "yours", "perigo"}
COUNTRY_OF = {"Portugal": "PT", "España": "ES", "Spain": "ES", "France": "FR"}


def fold(s):
    return "".join(c for c in unicodedata.normalize("NFKD", s.lower()) if not unicodedata.combining(c))


def priors(kind, urban, known=None):
    """Fallback candidates [(point, weight)].
    habits: where the development panoramas were (stages 1-2), the photographer's habits; a team could only learn
            these by solving its training set, so results with it are reported separately.
    generic: what anyone knows beforehand: urban -> Lisbon centre, rural -> the middle of mainland Portugal."""
    if kind == "habits":
        known = known if known is not None else [k for k in KEY if k["stage"] in (1, 2)]
        pts = [((k["lat"], k["lon"]), 1.0) for k in known if k["urban"] == urban]
        return pts or priors("generic", urban)
    return [((38.7223, -9.1393), 1.0)] if urban else [((39.5, -8.0), 1.0)]


def plausibility(point, base, sigma_km=25):
    """How plausible a location is under the prior: near some prior point -> 1, far from all -> 0.05."""
    near = max(math.exp(-(haversine(point, p) / 1000 / sigma_km) ** 2 / 2) for p, _ in base)
    return max(0.05, near)


def text_candidates(ocr):
    out = []
    words = []
    for t in ocr["texts"]:
        if t["conf"] < 0.5:
            continue
        for w in re.findall(r"[A-Za-zÀ-ÿ]{5,}", t["text"]):
            if fold(w) not in STOP:
                words.append(w)
    seen = set()
    for w in words:
        if fold(w) in seen:
            continue
        seen.add(fold(w))
        for lat, lon, label, value, key in photon(w, limit=8, kinds=True):
            if key != "place" and value not in ("square", "pedestrian"):
                continue  # shops and companies repeat across towns; only places pin a location
            name = fold(label.split(",")[0])
            if SequenceMatcher(None, fold(w), name).ratio() >= 0.85 or fold(w) in name.split():
                out.append(((lat, lon), 3.0, f"text '{w}' -> {label} ({value})"))
                break
    return out


def scene_candidates(scene):
    out = []
    for c in scene.get("candidates", [])[:5]:
        place = re.sub(r"\(.*?\)", "", c["place"]).strip()
        if not place or len(place.split()) > 6 or re.search(r"\b(area|region|village|town|rural|small|interior)\b", place, re.I):
            continue  # a description, not a place a map can find
        hits = photon(place, limit=1)
        if hits:
            lat, lon, label = hits[0]
            out.append(((lat, lon), float(c["probability"]) * 2.0, f"scene '{place}' -> {label}"))
    return out


def country_weight(point, scene):
    """Down-weights prior points in countries the scene says are unlikely."""
    lat, lon = point
    c = "FR" if lat > 42.8 or lon > 3.3 else "ES" if lon > -6.2 or (lat > 41.9 and lon > -8.2) else "PT"
    probs = scene.get("country") or {}
    return max(0.05, float(probs.get(c, 0.33))) if probs else 1.0


def agent_candidates(stem, path=None):
    """The Claude agent's answer (agent.py), if it ran: [(point, probability, evidence)]."""
    path = path or HERE / "work/agent" / stem / "answer.json"
    if not path.exists():
        return None
    out = []
    for c in json.loads(path.read_text()).get("candidates", [])[:10]:
        try:
            out.append(((float(c["lat"]), float(c["lon"])), max(0.0, float(c.get("probability", 0))), "agent: " + str(c.get("evidence", ""))[:80]))
        except (KeyError, TypeError, ValueError):
            continue
    return out


def retrieval_candidates(near):
    """Known panoramas that look like this one (retrieve.neighbours: [(distance, known item)]), weighted by how sure
    the match is. On the development set a feature-print distance under ~0.36 always meant the same place (shots
    minutes apart); with those hidden, even 0.37-0.42 matches were mostly look-alike scenery elsewhere, so the
    confidence drops steeply past 0.37."""
    out = []
    for d, o in near:
        p = 1 / (1 + math.exp((d - 0.37) / 0.015))  # same moment and place below ~0.36; generic look-alikes above
        out.append(((o["lat"], o["lon"]), 6.0 * p, f"looks like '{o.get('notes') or o['file']}' (distance {d:.2f}, p {p:.2f})"))
    return out


def known_set(k, known=None):
    """What the solver may treat as known: by default the development panoramas (stages 1-2), never the one being
    solved."""
    known = known if known is not None else [o for o in KEY if o["stage"] in (1, 2)]
    return [o for o in known if o["file"] != k["file"] and (HERE / "work/prints" / f"{o['file'][:-4]}.npy").exists()]


def weigh(urban, base, ocr=None, scene=None, near=(), agent=None):
    """Every piece of evidence as weighted candidates [(point, probability, why)], probabilities summing to 1.
    base: the fallback prior (priors()); ocr, scene: cached readings; near: look-alike known panoramas;
    agent: the Claude agent's candidates, which then replace the text, scene and look-alikes."""
    if agent:  # the agent's probabilities, the rest of the mass on the prior
        mass = max(0.0, 1.0 - sum(w for _, w, _ in agent))
        cands = agent + [(p, mass * w / sum(x for _, x in base), "prior") for p, w in base]
    else:
        # Gemma's named places lowered the development score in every setting (they pull towards Lisbon, Porto,
        # Seville...); only its country probabilities are kept (country_weight).
        cands = retrieval_candidates(near) + [(p, w * plausibility(p, base), why) for p, w, why in
                                              text_candidates(ocr or {"texts": []})
                                              if plausibility(p, base) >= 0.3]  # a lone far-off hit is mostly OCR noise
        total_prior = sum(w for _, w in base)
        cands += [(p, w / total_prior * country_weight(p, scene or {}), "prior") for p, w in base]
    cands = [c for c in cands if c[1] > 0]
    z = sum(w for _, w, _ in cands)
    return [(p, w / z, why) for p, w, why in cands]


def pick(cands, urban):
    """The candidate with the highest expected theta (score.best_point) -> (point, expected theta)."""
    best = max(cands, key=lambda c: sum(w * theta(haversine(c[0], q), urban) for q, w, _ in cands))[0]
    return best, sum(w * theta(haversine(best, q), urban) for q, w, _ in cands)


def solve(k, prior="habits", use_scene=True, use_agent=False, use_retrieval=False, known=None):
    stem = k["file"][:-4]
    base = priors(prior, k["urban"], known)
    agent = agent_candidates(stem) if use_agent else None
    if agent:
        best, _ = pick(weigh(k["urban"], base, agent=agent), k["urban"])
        return best, [c[2] for c in agent[:2]]
    ocr_path = HERE / "work/ocr" / f"{stem}.json"
    ocr = json.loads(ocr_path.read_text()) if ocr_path.exists() else None
    scene_path = HERE / "work/scene" / f"{stem}.gemma4_e4b.json"
    scene = json.loads(scene_path.read_text()) if use_scene and scene_path.exists() else None
    near = []
    if use_retrieval:
        from retrieve import neighbours
        near = neighbours(k["file"], known_set(k, known), 3)
    cands = weigh(k["urban"], base, ocr, scene, near)
    best, _ = pick(cands, k["urban"])
    return best, [c[2] for c in cands if c[2] != "prior"]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("set", choices=["dev", "run"])
    parser.add_argument("--prior", choices=["habits", "generic"], default="habits")
    parser.add_argument("--no-scene", action="store_true")
    parser.add_argument("--agent", action="store_true", help="use the Claude agent's answers where they exist")
    parser.add_argument("--retrieve", action="store_true", help="recognise sites seen in the development set")
    parser.add_argument("--only-agent", action="store_true", help="score only panoramas the agent has answered")
    parser.add_argument("-v", action="store_true")
    args = parser.parse_args()
    stages = (1, 2) if args.set == "dev" else (3,)
    items = [k for k in KEY if k["stage"] in stages and (HERE / "data/panoramas" / k["file"]).exists()]
    if args.only_agent:
        items = [k for k in items if (HERE / "work/agent" / k["file"][:-4] / "answer.json").exists()]
    scores = []
    for k in items:
        guess, why = solve(k, args.prior, not args.no_scene, args.agent, args.retrieve)
        d = haversine(guess, (k["lat"], k["lon"]))
        s = panorama_score([guess] * 10, (k["lat"], k["lon"]), k["urban"], special=k["special"])
        scores.append(s)
        if args.v:
            print(f"{s:6.0f} {d / 1000:7.1f} km {'U' if k['urban'] else 'R'} {k['notes'][:30]:30} {'; '.join(why)[:110]}")
    print(f"{args.set} ({len(items)} panoramas, prior={args.prior}, scene={'off' if args.no_scene else 'on'}, "
          f"agent={'on' if args.agent else 'off'}, retrieval={'on' if args.retrieve else 'off'}): "
          f"{sum(scores) / len(scores):.0f} per panorama")


if __name__ == "__main__":
    main()
