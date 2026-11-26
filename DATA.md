# Data

The challenges were set by companies at JunctionX Lisbon 2026, and most of their material was shared with the
participants only. The public repository keeps the code, the results measured on that material, the test sets we
wrote ourselves, and the organisers' files that are synthetic or openly licensed. Everything else stays out; to
re-run the measurements you need your own copy, placed at the paths below.

| Challenge | In the public repository | Not included (participants' material) |
| --- | --- | --- |
| Sensei (`sensei/`) | our labels (`data/*-labels.json`, `data/calibration-ids.json`), English product names (`data/products-en.json`) | the store's camera images (`data/train.zip`, `data/validation.zip`), the planogram (`data/planogram.json`), Sensei's validation labels (`data/validation-annotations.json`), the brief |
| NOS (`nos/`) | the challenge task and example document from NOS's template (`data/problem_and_eval.md`, `data/document.pdf`, MIT licence); our reference answer and three held-out sets (`data/reference.txt`, `data/heldout*/`); a fictitious English example (`data/example-en.pdf`) | the CodingBros team's submission, used for the comparison (`data/codingbros-submission.txt`) |
| QuantumTrace (`quantumtrace/`) | the organisers' synthetic samples (`data/samples/`: code, AWS exports, a network capture), our answer keys and held-out set (`data/key/`, `data/heldout/`) | the brief (`data/brief.pdf`) |
| Albatroz (`albatroz/`) | the public demo photos for Marco (`marco/demo/photos.json`: Panoramax and Wikimedia Commons, CC BY-SA, credited) | the panoramas (`data/panoramas/`), the organisers' answer key (`data/key/`), the index of which team got which panorama (`data/panoramas.json`), the briefs and the organisers' letter (`brief/`) |

What works without the participants' material:
- **Marco** in full (any photo); its challenge mode appears only when the JunctionX panoramas and key are present.
- **Rasura** in full, with both example documents.
- **Cifra** in full, including "Try the JunctionX challenge data" (the synthetic samples).
- **Banca** opens on a set-up screen and works with any planogram and camera images in Sensei's format; the 3 MB
  model ships with the Mac app.

The demo videos in `media/` show only public or fictitious material, except Banca's, which shows Sensei's store images
with everything outside the shelves blurred, so no shopper or member of staff can be recognised.
