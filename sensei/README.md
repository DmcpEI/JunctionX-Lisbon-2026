# Sensei rematch — lightweight stock + planogram check

Goal: beat ShelfCue (374/578 on validation) with something that runs on a laptop CPU, no GPU server.
Reference: the winner (527/578) reportedly distilled SAM 3 into YOLO and set empty/half/full with thresholds outside the
model. Their public repo (Fast---Fresh) only shows an unscored SAM 3 area-coverage pipeline with default thresholds.

## Status (paused 12 Oct 2026)
- `data/`: planogram, brief, train ZIP (181 images), validation ZIP + Sensei's `validation-annotations.json` (289 areas),
  our 344 stock labels and 435 strict product labels, English product names for prompts.
- `crops.py`: done; `work/train` (1,962 crops) and `work/validation` (304) are cut.
- `score.py`: Sensei's scoring.
- `teacher.py`: SAM 3 (weights in `~/models/sam3`, transformers format) on Apple MPS, 2.7 s per crop with 4 prompts
  (product name, fruit, vegetable, bag). Validation: 125 / 304 crops done; resumable.
- `features.py` (mask coverage / count / unit size) and `fit.py` (leave-one-camera-out fit on Sensei's labels): written, not yet run.

## Facts that set the plan
- Validation: 145 full / 108 half / 36 empty; only 4 of 289 areas non-compliant, so always-compliant already gives 277
  identification points. The winner's 527 implies ~240 / 289 stock points; ShelfCue got ~97.
- Our 3 MB YOLO-cls alone scores 61 stock points on validation (90 with thresholds tuned on validation itself).
- Sensei calls "full" more generously than our labels (see ShelfCue `docs/RESULTS.md`), so the thresholds must match
  Sensei's definition; evaluate honestly with leave-one-camera-out.

## Next
1. `python teacher.py work/validation` (finish), `python features.py work/validation`, `python fit.py work/validation`
   -> does mask coverage predict Sensei's levels?
2. If yes: `python teacher.py work/train` (~90 min), distil into YOLO11n-seg on the SAM 3 masks, same features from
   the student, thresholds fitted outside the model, CPU timing.
