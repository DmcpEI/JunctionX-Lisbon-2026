"""SAM 3 teacher: instance masks per crop for the product's English name and generic produce prompts.
Runs once (Apple MPS ~3 s per crop); its masks are the pseudo-labels the small YOLO student learns from.

    python teacher.py work/validation --model ~/models/sam3

Writes <split>/sam3/<id>.npz: for each prompt p, p_scores (n,), p_boxes (n, 4) xyxy and p_masks (n, h, w) bit-packed.
Resumable: crops with an existing .npz are skipped.
"""
import argparse
import json
import time
from pathlib import Path

import numpy as np
import torch
from PIL import Image
from transformers import Sam3Model, Sam3Processor

GENERIC = ("fruit", "vegetable", "bag")
NAMES = json.loads((Path(__file__).with_name("data") / "products-en.json").read_text())
THRESHOLD = 0.3


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("split", type=Path)
    parser.add_argument("--model", type=Path, default=Path("~/models/sam3").expanduser())
    parser.add_argument("--device", default="mps")
    args = parser.parse_args()
    out = args.split / "sam3"
    out.mkdir(exist_ok=True)
    proc = Sam3Processor.from_pretrained(args.model)
    model = Sam3Model.from_pretrained(args.model, dtype=torch.float16).to(args.device).eval()
    todo = [s for s in json.loads((args.split / "index.json").read_text()) if not (out / f"{s['id']}.npz").exists()]
    started = time.perf_counter()
    for n, sample in enumerate(todo, 1):
        image = Image.open(args.split / "crops" / f"{sample['id']}.png").convert("RGB")
        prompts = dict(specific=NAMES.get(sample["product_name"], "produce"), **{g: g for g in GENERIC})
        pixels = proc(images=image, return_tensors="pt").to(args.device)
        size = pixels["original_sizes"].tolist()
        with torch.inference_mode():
            vision = model.get_vision_features(pixel_values=pixels["pixel_values"].to(torch.float16))
            saved = {}
            for key, text in prompts.items():
                tokens = proc(text=text, return_tensors="pt").to(args.device)
                result = model(vision_embeds=vision, **tokens)
                r = proc.post_process_instance_segmentation(result, threshold=THRESHOLD, mask_threshold=0.5, target_sizes=size)[0]
                masks = r["masks"].cpu().numpy().astype(bool) if len(r["masks"]) else np.zeros((0, *size[0]), bool)
                saved[f"{key}_scores"] = r["scores"].float().cpu().numpy()
                saved[f"{key}_boxes"] = r["boxes"].float().cpu().numpy().reshape(-1, 4)
                saved[f"{key}_masks"] = np.packbits(masks, axis=-1)
        np.savez_compressed(out / f"{sample['id']}.npz", shape=np.array(size[0]), **saved)
        if n % 25 == 0 or n == len(todo):
            print(f"{n}/{len(todo)} {(time.perf_counter() - started) / n:.2f} s/crop", flush=True)


if __name__ == "__main__":
    main()
