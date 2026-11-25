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
