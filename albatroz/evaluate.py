"""The scoring run (stage 3), scored once with settings frozen on the development set.

    python evaluate.py           # every variant, per team and overall
    python evaluate.py -v        # and every panorama

Variants (what each may know besides the panorama itself):
  A  any team: generic fallback (Lisbon centre / middle of Portugal), on-device text reading, Gemma 4 scene
  B  A + the photographer's habits: fallback learned from where the development panoramas were
  C  B + its own training set as known sites: for each team, the warm-up and that team's second training set
     (what a team had in hand, had it located its training panoramas before the run)
  D  B + every team's training set as known sites (no single team had this; an upper bound)
No human help (cues, questions) anywhere: help factor 1.0.
"""
import json
import sys
from pathlib import Path

from score import haversine, panorama_score
from solve import KEY, solve

HERE = Path(__file__).parent
MAN = {x["file"]: x for x in json.loads((HERE / "data/panoramas.json").read_text())}
RUN = [k for k in KEY if k["stage"] == 3]
TEAMS = sorted({s.split(":", 1)[1] for k in RUN for s in MAN[k["file"]]["sets"] if s.startswith("run:")})


def team_known(team):
    return [k for k in KEY if k["stage"] == 1 or (k["stage"] == 2 and f"T2:{team}" in MAN[k["file"]]["sets"])]


def variant(name, k, team):
    if name == "A":
        return solve(k, "generic", True, False, False)
    if name == "B":
        return solve(k, "habits", True, False, False)
    if name == "C":
        known = team_known(team)
        return solve(k, "habits", True, False, True, known)
    return solve(k, "habits", True, False, True)


def main():
    verbose = "-v" in sys.argv
    results = {}
    for v in "ABCD":
        per_team = {}
        for team in TEAMS:
            total = 0.0
            for k in [k for k in RUN if f"run:{team}" in MAN[k["file"]]["sets"]]:
                guess, why = variant(v, k, team)
                s = panorama_score([guess] * 10, (k["lat"], k["lon"]), k["urban"], special=k["special"])
                total += s
                if verbose:
                    d = haversine(guess, (k["lat"], k["lon"]))
                    print(f"{v} {team[:14]:14} {s:7.0f} {d / 1000:7.2f} km {'U' if k['urban'] else 'R'}"
                          f"{'*' if k['special'] else ' '} {k['notes'][:28]:28} {'; '.join(why)[:70]}")
            per_team[team] = total
        results[v] = per_team
    print(f"{'team':20}" + "".join(f"{v:>10}" for v in "ABCD"))
    for team in TEAMS:
        print(f"{team:20}" + "".join(f"{results[v][team]:10.0f}" for v in "ABCD"))
    print(f"{'mean per team':20}" + "".join(f"{sum(results[v].values()) / len(TEAMS):10.0f}" for v in "ABCD"))
    print("(each team: 5 panoramas + the Special One x3; maximum 16 051 per panorama, 128 408 per team)")
    (HERE / "work" / "run_results.json").write_text(json.dumps(results, indent=1))


if __name__ == "__main__":
    main()
