# Albatroz rematch: where in the world is this panorama?

Given one 360º panorama (6080×3040, capture date and time, an Urban / non-Urban label), return up to 10
coordinates. Mostly Portugal, some Spain and France. The brief is in `brief/`.

## Scoring (brief, "The scoring rules"; implemented in `score.py`)

Per panorama: the sum over the entries of `1000 × 0.95^(rank−1) × θ(d) × help`, where

- θ urban = 2 / (1 + d/100), θ non-urban = 2 / (1 + d/10 000); d in metres (haversine), under 10 m counts as 0;
- help = 0.8 per human cue (≤ 1000 characters, no direct or indirect place references), 0.95 per multiple-choice
  question the agent asks (≤ 4 options), 0.5 if a human turns a named place into coordinates; each applies to
  every later entry;
- the "Special One" panorama counts ×3; the scoring run is 5 panoramas + the Special One in 60 minutes, then one
  panorama live.

What this means:

| | |
| --- | --- |
| Maximum per panorama | 16 051 (one exact point in all 10 slots) |
| Urban, error 50 m / 100 m / 1 km | 10 700 / 8 025 / 1 459 |
| Non-urban, error 2 km / 10 km / 50 km | 13 375 / 8 025 / 2 675 |

- **Repeat the best point in every slot.** The score is a sum, each slot is scored on its own, so the list that
  maximises the expected score repeats the point with the highest expected θ (`best_point`).
- **Asking is cheap.** A multiple-choice question costs 5% of the panorama. If it settles a choice between
  far-apart candidates, it pays whenever the best candidate is below 95% likely. A cue (20%) pays only when it lifts
  that probability by a quarter or more.
- The event winner reports 9 801 per panorama on their own test set (about 65 m average urban error) and asked no
  questions in the final run.

## Data

`data/panoramas/` holds every panorama the organisers handed out, deduplicated: 106 unique images (868 MB, not in
git; the original archive is kept in `work/`). `data/panoramas.json` lists each one with its capture time,
checksum and which sets it was in:

| Set | Panoramas | Notes |
| --- | --- | --- |
| warm-up | 20 | the same for every team |
| T2 (second training set, Saturday 19:00) | 11 per team, 58 unique | teams share many; one image is in all six |
| run (scoring run, Sunday) | 6 per team, 32 unique | each team has a Special (x3); each Special went to two teams |

Teams: Don't know yet, Erasmus Team, IEEEXperts, Ironclad Enjoyers, Replay III, The winning team. Four run
panoramas were in another team's T2. The archive has no answers or agent logs; the true locations came later (below).

No metadata survives in the images (no camera, no GPS). File names are Insta360 style
`IMG_YYYYMMDD_HHMMSS_00_NNN`, so the capture time is known to the second.

**The panoramas come in outings.** Sorted by time they form 24 outings; 27 of the 32 run panoramas were taken on
the same outing as some training or warm-up panorama, several in the same minute. Within a single team's own sets
the link is weaker but real: Replay III could anchor 3 of its 6 run panoramas within 15 minutes of one of its own
training panoramas, Don't know yet 2. Most others are 16-50 minutes from one, a few km at walking pace. One solved
panorama therefore narrows the rest of its outing.

What the run set looks like: mostly rural or village scenes with little text (dry plains, cork oak tracks, eucalyptus,
river banks, Alentejo-style white and yellow houses), a few distinctive landmarks (a striped brick dome in a park,
a city viewpoint with a crane, a steel truss bridge, a ruined stone house) and occasional signs ("PÃO E BOLOS").

## The answer key

On 13 October the organiser released the true locations of all 111 panoramas
(`data/key/PanoramaChallenge2026_locations.xlsx`, normalised in `data/key/locations.json`: file, stage, Urban /
non-Urban, lat, lng, a short description). The letter is in `brief/`. It asks that the photos are **not
distributed publicly** (they show the organiser's family and friends): the images stay out of git and no
screenshots of them are published.

| Stage | Set | Panoramas |
| --- | --- | --- |
| 1 | warm-up | 20 |
| 2 | second training set | 58 |
| 3 | scoring run | 32 (3 Specials) |
| 4 | live presentation | 1 (image not in the archive) |

60 urban, 51 non-urban; 97 in Portugal (mostly Lisbon and the Tejo valley), 9 in France, 5 in Spain.

Distance between consecutive panoramas of one day, by time gap: under 1 minute, median 0 m (max 145 m); 1-5 minutes,
55 m (max 389 m); 5-15 minutes, 414 m (max 3.4 km); 15-60 minutes, 1.4 km (max 24 km). The organiser's letter
says teams "should not associate panoramas" this way; the scoring rules do not forbid it. Results with and without it
are reported separately.

Reference points on the scoring run: answering "Lisbon centre" for everything scores 2 059 per panorama; exact
answers everywhere score 19 060 (Specials count ×3).

**Evaluation protocol for the rematch:** stages 1-2 (78 panoramas) are the development set, as they were for the
teams; stage 3 (the 32 run panoramas) is the test set, run once at the end.

`make_testset.py` builds a labelled test set from Panoramax (real 360º panoramas with GPS, CC-BY-SA), because the
organisers give no locations. Its Portuguese coverage is thin (16 distinct places), France's is large.

The companion text ("Praying for Portugal") is a cautionary tale: chatbots named one confident street after another
for a photo, and each was wrong when checked on the map. Candidates must be checked against the map, not just
named.

## Rematch: local only

The user chose a local-only solver (no cloud model). Everything below runs on a Mac: Apple Vision reads text and
computes image feature prints, Gemma 4 e4b (Ollama) reads the scene, OpenStreetMap services (Photon) turn names into
coordinates, and `score.py` picks the point with the best expected score and repeats it in all 10 slots. No human
help: help factor 1.0 everywhere.

Settings were chosen on the development set (stages 1-2, 78 panoramas) and frozen (commit `a8706c9`) before the
scoring run was scored once (`evaluate.py`, output in `work/run_evaluation.txt`).

Development set, per panorama (maximum 16 051):

| Setup | Score |
| --- | --- |
| Generic fallback (Lisbon centre / middle of Portugal) | 1 271 |
| + on-device text, Gemma's country read | 1 271 |
| Fallback learned from where the development panoramas were (the photographer's habits) | 3 716 |
| + site recognition, leave-one-out | 10 684 |
| + site recognition, the panorama's whole outing hidden | 3 691 |

What did and did not help, on the development set:
- **Text** is scarce and noisy: about a third of the panoramas have usable text, often misread. Matches are kept
  only for places (not shops) within ~40 km of a plausible area; then they help a little (Marvila from "MARYILA").
- **Gemma 4's named places hurt** in every setting (they pull towards Lisbon, Porto, Seville); only its country
  probabilities are kept, and they are close to neutral.
- **Site recognition** (Apple Vision feature prints, best pair of views) recognises the same place at the same
  moment almost perfectly (distance under 0.36: 40 of 40 within 140 m), but not the same site on another visit:
  with same-outing panoramas hidden, even close matches are mostly look-alike scenery elsewhere. Its confidence is
  therefore cut off steeply past 0.37.

Scoring run, per team (5 panoramas + the Special One x3; maximum 128 408):

| Team's run | A: any team | B: + habits | C: + own training set | D: + all training sets |
| --- | --- | --- | --- | --- |
| Don't know yet | 20 672 | 21 510 | 10 731 | 56 978 |
| Erasmus Team | 9 796 | 33 743 | 13 527 | 60 204 |
| IEEEXperts | 12 421 | 18 528 | 16 386 | 81 297 |
| Ironclad Enjoyers | 19 494 | 34 153 | 30 881 | 62 188 |
| Replay III | 13 247 | 10 412 | 6 709 | 46 352 |
| The winning team | 8 165 | 20 541 | 8 603 | 51 123 |
| **Mean** | **13 966** | **23 148** | **14 473** | **59 690** |

- **A** is what any team could have done locally: about 1 750 per panorama-equivalent.
- **B** adds the photographer's habits, learned from the located development set (a team could only have guessed
  these at the event): about 2 900.
- **C** is the realistic version of "learn from your training set": each team's own warm-up and second training set
  as known sites and as the fallback. It is lower than B because one team's 31 panoramas are a thinner fallback than
  all 78, and because the organiser seems to have avoided giving a team the same moment in its training and run
  sets, so site recognition rarely fires.
- **D** knows every team's training set. It reaches 59 690 (about 7 500 per panorama-equivalent) because the
  organiser gave different teams panoramas taken the same minute at the same spot, and four run images (Vitoria,
  Roncesvalles, Limoges, Mouraria) were handed out, identical, in another team's second training set. No single team
  had all of that, so it is an upper bound, not a result.

## Rematch: with the Claude agent

The cloud step was first skipped to avoid paying for it. `claude` here is logged in with a claude.ai subscription,
not an API key, so the agent costs nothing per use (the dollar figure in its logs is notional); the 32 runs used
about 2% of the five-hour and 14% of the weekly allowance. Variants E and F were added and committed (`abb1f59`)
before the agent saw any scoring-run panorama, then `agent.py` ran once on each of the 32 (one fresh, sandboxed
Claude Code session per panorama, Opus 5.5, 10-minute budget, no human help; median 96 s, at most 269 s). The
scores come from `evaluate.py` (output in `work/run_evaluation_agent.txt`).

| Team's run | A: any team | E: A + Claude agent | F: B + Claude agent |
| --- | --- | --- | --- |
| Don't know yet | 20 672 | 81 774 | 87 706 |
| Erasmus Team | 9 796 | 22 943 | 37 707 |
| IEEEXperts | 12 421 | 50 232 | 55 427 |
| Ironclad Enjoyers | 19 494 | 65 129 | 71 823 |
| Replay III | 13 247 | 58 938 | 61 071 |
| The winning team | 8 165 | 52 181 | 61 985 |
| **Mean** | **13 966** | **55 200** | **62 620** |

- **E** is what any team could have done with the agent and no help: about 6 900 per panorama-equivalent, four times
  the local solver, and above D (every team's training set) without knowing any location.
- Urban: the agent's first candidate was within 100 m on 7 of 13 panoramas (median error 21 m): Jardim do Torel,
  Mouraria, Charneca, Rua Bempostinha, Marvila, Vitoria. Rural: within 1 km on 7 of 19 (Almourol, Roncesvalles,
  the Santa Margarida army camp, the Vila Franca bridge, a Chalcolithic dig), but over 25 km on most of the rest:
  flat Tejo farmland and cork-oak montado stay hard.
- The Special One (Santa Margarida, x3) was solved within 110 m twice; the Oeiras windmill (x3) was 15 km off.
- A permission slip, found afterwards: the rule meant to let the agent write `answer.json` was written as
  `Write(/abs/path)`, which Claude Code reads as a relative path, so 31 of 32 writes were refused and the answer was
  taken from the session's final message (the fallback in `from_log`, designed for this). The scores are unaffected;
  the app uses `Edit(//abs/path)`, which works.

For reference, the event winner reported 9 801 per panorama on its own 20-panorama test set (Claude agents with web
search and map verification, about 65 m average urban error). That test set is not this scoring run, and the actual
team scores were never shared, so the comparison is only indicative: on the real run, the same kind of agent here
reaches about 6 900 per panorama with no human help and about 7 800 with the photographer's habits.

## Marco: the app

`marco/` is the product around all of this: a Mac app (or a local web page) to locate 360º panoramas with the
solver and Claude, with a human in the loop under the challenge's rules.

    uv pip install --python .venv/bin/python pywebview      # once
    .venv/bin/python marco/app.py                            # the Mac app
    .venv/bin/python marco/server.py                         # or http://127.0.0.1:8768 in a browser
    sh marco/build_mac.sh                                    # dist/Marco.app

- **Library**: drop panoramas in, or load the JunctionX sets with the answer key (training panoramas become located
  references, the scoring run stays to be solved). Expected score per panorama and in total; the answer-key score
  only when switched on in Settings. Answers export as CSV (10 ranked points each, with the help factor).
- **Solve**: a WebGL 360º viewer with the text read on the Mac pinned where it was found (click a word to look at
  it), and a map of the candidates coloured by source (Claude, text, look-alike, fallback), the chosen answer and,
  when the key is on, the truth.
  - *Read the panorama*: Apple Vision text all around, Gemma 4 scene (if Ollama runs), feature prints compared with
    every located panorama.
  - *Ask Claude*: the evaluated agent, on the user's own Claude Code login, with every step shown (zooms, satellite
    views, searches) as it works. With questions on, it may stop and ask a multiple-choice question (x0.95); the
    user can also send a cue (x0.8, at most 1000 characters, no place names) or pin a place themselves (x0.5). Each
    continues the same Claude session.
  - Any candidate can be chosen as the answer instead of the solver's pick.
  - *Interaction log*: the whole history of a panorama as JSON, Claude's messages verbatim, as the brief requires.
- **Look-alikes**: located panoramas that the image comparison finds most alike but that lie 20 km or more apart,
  the "far apart but quite similar" places the brief's "After the challenge" asks for.
- Local first: the server listens on 127.0.0.1 only and refuses writes without its `X-Marco` header; panoramas stay
  in `~/Library/Application Support/Marco` (imported JunctionX images are referenced, not copied). Map searches go
  to OpenStreetMap services, and only *Ask Claude* sends one panorama's views to Claude.
- On the JunctionX run, Marco's expected score for the 28 run panoramas not also in a training set (259 106) was
  close to what the answer key gives (266 570): its confidence is roughly calibrated.
- `marco/tests/smoke.mjs` drives headless Chrome through the main flows (15 checks). There are no screenshots in
  the repo: they would show the organisers' photos, which are not for public distribution.
