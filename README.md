# JunctionXLisbon2026-Rematch

The JunctionX Lisbon 2026 challenges, redone after the event to see how a lighter approach compares with the
winners.

| Folder | Challenge | Approach |
| --- | --- | --- |
| [`sensei/`](sensei/README.md) | Shelf stock levels from store camera crops | small YOLO classifier, no server GPU |
| [`nos/`](nos/README.md) | Anonymising personal data in documents | local models instead of a cloud API; Rasura app |
| [`quantumtrace/`](quantumtrace/README.md) | Quantum-vulnerable cryptography inventory | standard-library scanner scored against an answer key; Cifra app |
| [`albatroz/`](albatroz/README.md) | Locating 360º panoramas | on-device reading plus a Claude Code agent on a subscription; Marco app |

## Demo videos

Recorded from the running apps by `media/recorder.mjs` (headless Chrome, a scripted cursor and captions, ffmpeg):
- [Marco](media/marco.mp4) — where was this photo taken? Claude investigates live (70 s)
- [Cifra](media/cifra.mp4) — quantum-vulnerable cryptography: a live scan, a Claude fix, a live server check (78 s)
