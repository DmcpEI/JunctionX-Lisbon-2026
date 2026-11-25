"""The Albatroz scoring rules (brief, "The scoring rules"), and what they imply for choosing answers.

Per panorama: score = sum over the (up to) 10 entries of 1000 * 0.95**(rank-1) * theta(d) * help, where
    theta_U  = 2 / (1 + d / 100)      (urban)        d in metres, haversine; d < 10 m counts as 0
    theta_NU = 2 / (1 + d / 10000)    (non-urban)
    help     = 0.8 per human cue, 0.95 per multiple-choice question the agent asked, 0.5 if a human turned a
               place name into coordinates; applied to every entry after it. The "Special One" counts x3.

    python score.py          # self-check and the decision thresholds
"""
import math

RANKS = [0.95 ** r for r in range(10)]
MAX_ENTRY_SUM = 1000 * sum(RANKS)  # 8025.7: the panorama's score is this times theta when one point fills all slots


def haversine(a, b):
    la1, lo1, la2, lo2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 2 * 6371008.8 * math.asin(math.sqrt(min(1.0, h)))


def theta(d, urban):
    d = 0.0 if d < 10 else d
    return 2 / (1 + d / (100 if urban else 10000))


def panorama_score(guesses, truth, urban, cues=0, questions=0, text_location=False, special=False):
    help_ = 0.8 ** cues * 0.95 ** questions * (0.5 if text_location else 1.0)
    total = sum(1000 * RANKS[r] * theta(haversine(g, truth), urban) for r, g in enumerate(guesses[:10]))
    return total * help_ * (3 if special else 1)


def best_point(candidates, urban):
    """candidates: [((lat, lon), probability)]. The score is a sum over entries, each slot is scored on its own,
    so the best list repeats the single point with the highest expected theta. Searching over the candidates
    themselves is enough in practice (theta peaks at each candidate). -> (point, expected theta)"""
    best = None
    for p, _ in candidates:
        e = sum(w * theta(haversine(p, q), urban) for q, w in candidates)
        if best is None or e > best[1]:
            best = (p, e)
    return best


def worth_asking(p_best, factor=0.95):
    """A question that would settle the choice raises expected theta from p_best*theta to ~1*theta, and costs
    `factor` on everything: ask when p_best < factor (0.95 for a multiple-choice question, 0.8 for a cue)."""
    return p_best < factor


if __name__ == "__main__":
    lisbon, porto = (38.7075, -9.1365), (41.1496, -8.6109)
    assert theta(5, True) == 2 and abs(theta(100, True) - 1) < 1e-12 and abs(theta(10000, False) - 1) < 1e-12
    full = panorama_score([lisbon] * 10, lisbon, True)
    assert abs(full - 2 * MAX_ENTRY_SUM) < 1e-6, full
    # repeating the best point beats spreading two candidates when one is more likely
    cands = [(lisbon, 0.6), (porto, 0.4)]
    point, e = best_point(cands, True)
    spread = sum(w * panorama_score([lisbon, porto] * 5, q, True) for q, w in cands)
    repeat = sum(w * panorama_score([point] * 10, q, True) for q, w in cands)
    assert repeat > spread, (repeat, spread)
    print(f"maximum per panorama {2 * MAX_ENTRY_SUM:.0f} (x3 for the Special One)")
    print("urban:  d =", ", ".join(f"{d} m -> {theta(d, True) * MAX_ENTRY_SUM:.0f}" for d in (0, 50, 100, 300, 1000, 10000)))
    print("rural:  d =", ", ".join(f"{d / 1000:g} km -> {theta(d, False) * MAX_ENTRY_SUM:.0f}" for d in (0, 2000, 10000, 50000, 200000)))
    print(f"two candidates 60/40, far apart: repeat {repeat:.0f} vs alternate {spread:.0f}")
    print("ask a multiple-choice question when P(best candidate) < 0.95; give a cue only when it lifts P by 25%+")
