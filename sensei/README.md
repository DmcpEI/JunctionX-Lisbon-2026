# Sensei rematch — lightweight stock + planogram check

## Banca: the app

[![Banca demo video (60 s): the start of a shift, the day replayed, a camera, the model against Sensei's labels](../media/banca-poster.jpg)](../media/banca.mp4)

**Banca** (a market stall) is the shelf monitor a fruit-and-vegetable team would open at the start of a shift: every
gondola of the 14 cameras with each shelf area coloured by stock, a ranked to-do list (restock the empty ones first,
then top up what has been low longest), what changed since the shift began, and the whole day replayed as a
time-lapse: shelves run low, empty and get restocked while the list updates. It runs on a laptop CPU: the evaluated
3 MB classifier, exported to ONNX (no PyTorch at run time), reads all 209 images of the day (2 266 shelf areas) in
15 seconds.

    uv venv .venv && uv pip install pillow numpy onnxruntime pywebview      # once
    python banca/export_onnx.py        # once, with a Python that has ultralytics: the model as ONNX
    .venv/bin/python banca/model.py    # check: same probabilities as PyTorch, same decisions, 353/578
    .venv/bin/python banca/day.py      # read the day (Sensei's train + validation images)
    .venv/bin/python banca/server.py   # http://127.0.0.1:8769   (or banca/app.py: a native window)
    node banca/tests/smoke.mjs         # 11 checks in headless Chrome

- **Store**: the latest image of each camera at the chosen minute, shelf areas outlined in red (empty), amber (low)
  or green (full), counts, and the to-do list with a thumbnail of each shelf; "done" logs it (kept on this computer)
  and the CSV button exports the list for the round.
- **A camera**: the image large, every area with its product (English and the store's own name), the
  classifier's probabilities, the area's whole day as a strip, and Sensei's own label where the image is one of the
  labelled validation images.
- **The day**: hours of empty shelf, restocks seen, the areas empty for longest, and a heatmap of every area by hour.
- **Model**: the challenge score on Sensei's validation labels (353 of 578: winner 527, our hackathon entry 311),
  the confusion matrix, why the decision leans to "low" (the cost table), and what is not checked (whether the
  right product is in each area: the always-compliant answer scored better than anything we built).
- **Privacy**: everything outside the shelf areas is blurred and dimmed in every image Banca shows, so shoppers and
  staff in the aisles cannot be recognised; the originals are not kept. Sensei's images, the processed day and the
  model weights (trained on Sensei's data) stay out of git (`work/`).


Goal: beat ShelfCue (374/578 on validation) with something that runs on a laptop CPU, no GPU server.
Reference: the winner (527/578) reportedly distilled SAM 3 into YOLO and set empty/half/full with thresholds outside the
model. Their public repo (Fast---Fresh) only shows an unscored SAM 3 area-coverage pipeline with default thresholds.

## Result so far (24 Nov 2026): 353 / 578, honest, CPU only

| Approach (nothing tuned on Sensei's validation labels unless said) | Stock pts / 289 | Total / 578 |
|---|---|---|
| ShelfCue at the hackathon (27B VLM + YOLO, frozen) | 34 | 311 |
| SAM 3 mask coverage, thresholds fitted leave-one-camera-out on validation | -34 | 243 |
| SAM 3 coverage relative to each area's own "full" (90th pct over the training day), same CV | 45 | 322 |
| Classifier on all SAM 3 mask features + "room for one more item", same CV | 54 / 60 | ~334 |
| Old 3 MB YOLO recalibrated on validation, same CV | 95 | 372 |
| **3 MB YOLO11n-cls trained on 600 crops relabelled with Sensei's rule, uniform prior + cost-aware decision** | **76** | **353** |
| Same YOLO trained on our old 344 labels | 47 | 324 |

Identification: always compliant (only 4 of 289 areas are non-compliant) = 277.

### What Sensei's labels mean (from the crop sheets)
- **empty** = nothing left at all; one melon / one bag left is still **half**.
- **full** = the tray floor is covered; small gaps between round items are fine (4 melons in a tray = full).
- **half** = visible free floor, empty slots in the egg tray or bare cardboard where at least one more item fits.
- Our hackathon labels called visible gaps "half" and a few items "empty", so the model under-called full.

### Labels
- `data/sensei-rule-labels.json`: 600 training crops (our 344 + 256 more, 235 of them evening), labelled with the rule
  above. Blind check on 60 validation crops: 49/60 agree with Sensei (82%); these 60 are listed in
  `data/calibration-ids.json` and the score on the other 229 is the same per area (60 pts / 229).
- Sensei's own labels flip between the two evening shots of the same area in 36 of 137 cases (19:00 vs 20:00),
  so ~95% agreement (what 527 needs) looks out of reach for any honest method.

### Run
    python crops.py data/train.zip work/train && python crops.py data/validation.zip work/validation
    python train_cls.py data/sensei-rule-labels.json --name sensei-rule      # ~5 min on a laptop CPU
SAM 3 experiments: `teacher.py` (weights in `~/models/sam3`, 2.7 s/crop on Apple MPS), `features.py`, `room.py`, `fit.py`.
