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

- `data/warmup/`: the 20 warm-up panoramas (not in git, 161 MB; `data/warmup.json` lists names, capture times and
  checksums). No metadata survives: no camera model, no GPS. File names are Insta360 style
  `IMG_YYYYMMDD_HHMMSS_00_NNN`.
- The panoramas come in outings: several share a day and are minutes apart (e.g. 2025-01-25 14:23 → 15:10, 2026-08-13
  11:22 → 11:50). Walking speed bounds the distance between them, so one solved panorama anchors the rest of
  its outing.
- `make_testset.py`: our own labelled test set from Panoramax (real 360º panoramas with GPS, CC-BY-SA), because the
  organisers give no locations.

The companion text ("Praying for Portugal") is a cautionary tale: chatbots named one confident street after another
for a photo, and each was wrong when checked on the map. Candidates must be checked against the map, not just
named.
