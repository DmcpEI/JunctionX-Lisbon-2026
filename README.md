# JunctionXLisbon2026-Rematch

The JunctionX Lisbon 2026 challenges, redone after the event to see how a lighter approach compares with the
winners, then each turned into an app a person would use.

| Folder | Challenge | App | What it is |
| --- | --- | --- | --- |
| [`sensei/`](sensei/README.md) | Shelf stock from store ceiling cameras | **Banca** | a shelf monitor: every gondola by stock, a ranked to-do list, the day replayed; a 3 MB model on the CPU |
| [`nos/`](nos/README.md) | Personal data out of documents | **Rasura** | redaction with a local model, shown live; batches; a safe gateway to AI chats; Portuguese and English |
| [`quantumtrace/`](quantumtrace/README.md) | Quantum-vulnerable cryptography | **Cifra** | a live scan of code, captures, configs and clouds; a migration plan; Claude rewrites files to post-quantum |
| [`albatroz/`](albatroz/README.md) | Locating 360º panoramas | **Marco** | where was this photo taken: Claude investigates any photo live, checked against its own GPS |

Each folder's README has the measured results against the challenge's own scoring and the event winners.

## Demo videos

Recorded from the running apps by `media/recorder.mjs` (headless Chrome, a scripted cursor and captions, ffmpeg):
- [Marco](media/marco.mp4) — where was this photo taken? Claude investigates live (70 s)
- [Rasura](media/rasura.mp4) — personal data out of documents with a local model, shown live; a safe gateway to AI chats (68 s)
- [Cifra](media/cifra.mp4) — quantum-vulnerable cryptography: a live scan, a Claude fix, a live server check (78 s)
- [Banca](media/banca.mp4) — the shelf monitor: a shift, the day replayed, a camera, the model's honest score (60 s)
