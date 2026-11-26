# JunctionX Lisbon 2026, redone

The four challenges of JunctionX Lisbon 2026, redone after the event: each one measured honestly against the
challenge's own scoring and the event winners, then turned into an app a person would use. Local first; where a
cloud model helps (Claude, for locating photos and rewriting code), it runs on the user's own Claude Code login and only
when asked.

| | Challenge | App | Result |
| --- | --- | --- | --- |
| [`albatroz/`](albatroz/README.md) | **Albatroz**: where was this 360º panorama taken? | **Marco**: Claude investigates any photo live (the camera turns where it looks, the map flies where it searches) and checks the answer against the photo's own GPS | Claude agent 55 200 points per team on the scoring run, 4× the local solver; urban median error 21 m |
| [`quantumtrace/`](quantumtrace/README.md) | **QuantumTrace**: find the cryptography a quantum computer will break | **Cifra**: a live scan of code, network captures, configs and AWS exports, a migration plan, and Claude rewriting files to post-quantum | recall 1.000 on the answer key vs the winner's 0.87; standard library only |
| [`nos/`](nos/README.md) | **NOS**: remove the personal data from documents | **Rasura**: redaction by a local model, shown as it happens; batches; a safe gateway to AI chats; English and Portuguese | 0 of 170 personal words leaked on our held-out set, fully offline |
| [`sensei/`](sensei/README.md) | **Sensei**: shelf stock from a store's ceiling cameras | **Banca**: every gondola by stock, a ranked to-do list for the shift, the day replayed; a 3 MB model on the CPU | 353 of 578 on Sensei's labels (winner 527, our hackathon entry 311) |

## Demo videos

| Marco | Cifra |
| --- | --- |
| [![Marco](media/marco-poster.jpg)](media/marco.mp4) | [![Cifra](media/cifra-poster.jpg)](media/cifra.mp4) |
| **Rasura** | **Banca** |
| [![Rasura](media/rasura-poster.jpg)](media/rasura.mp4) | [![Banca](media/banca-poster.jpg)](media/banca.mp4) |

Recorded from the running apps by [`media/recorder.mjs`](media/recorder.mjs): headless Chrome, a scripted cursor and
captions, encoded with ffmpeg; one script per video next to it. The investigations, scans and fixes shown are real
runs, replayed at the pace they happened.

## Run them

Mac apps (unsigned; the first time, right-click → Open): see **Releases**. From source, each app is a small local web
server (127.0.0.1 only) with an optional native window:

```sh
# Marco: Python 3.12, Apple Vision (macOS); Claude Code logged in for investigations
cd albatroz && uv venv .venv && uv pip install --python .venv/bin/python numpy pillow pyobjc-framework-Vision certifi pywebview
.venv/bin/python marco/app.py

# Cifra: Python standard library only (pywebview for the window)
cd quantumtrace && python3 cifra/server.py                      # http://127.0.0.1:8766

# Rasura: see nos/requirements.txt; Ollama with gemma4:e4b for the Strict mode
cd nos && uv venv .venv && uv pip install --python .venv/bin/python -r requirements.txt && .venv/bin/python rasura/app.py

# Banca: onnxruntime; the model comes from sensei/train_cls.py + banca/export_onnx.py, or with the Mac app
cd sensei && uv venv .venv && uv pip install --python .venv/bin/python pillow numpy onnxruntime pywebview && .venv/bin/python banca/app.py
```

Every app has a headless-Chrome smoke test (`*/tests/smoke.mjs`), and each engine its own checks and evaluation
scripts; the folder READMEs say how.

## Layout

```
albatroz/        geolocation solver, Claude agent, evaluation          marco/  the app
quantumtrace/    scanner (code, network, configs, cloud), plan, probe  cifra/  the app   (+ GitHub Action, pre-commit hook)
nos/             anonymiser (rules + local models), benchmark          rasura/ the app
sensei/          stock classifier, SAM 3 experiments, scoring          banca/  the app
media/           demo videos, their recording scripts, posters
```

How the measurements were kept honest, in every folder: answer keys and held-out sets written before the code that
is scored on them, settings frozen before a test set is run, and the winners' tools run (never copied) for comparison.

## Data and licence

The organisers' material was shared with participants only and is not in this repository, apart from synthetic or
openly licensed files; [DATA.md](DATA.md) lists what is here, what is not, and what works without it. The code is
MIT-licensed ([LICENSE](LICENSE)).
