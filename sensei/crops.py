"""Cut every planogram area out of every image of a ZIP: straightened crop + mask of pixels inside the camera view.

    python crops.py data/train.zip work/train
    python crops.py data/validation.zip work/validation

Writes <out>/crops/<id>.png, <out>/masks/<id>.png and <out>/index.json; id = <camera>_<timestamp>_<area_id>,
the same ids as data/our-stock-labels.json.
"""
import argparse
import io
import json
import math
import zipfile
from pathlib import Path, PurePosixPath

from PIL import Image

CORNERS = ("top_left", "top_right", "bottom_right", "bottom_left")
PLANOGRAM = Path(__file__).with_name("data") / "planogram.json"


def load_planogram(path=PLANOGRAM):
    return json.loads(path.read_text())["Frutas e Legumes"]["cameras"]


def crop_area(image, coordinates):
    tl, tr, br, bl = [coordinates[k] for k in CORNERS]
    width = math.ceil(max(math.dist(tl, tr), math.dist(bl, br)))
    height = math.ceil(max(math.dist(tl, bl), math.dist(tr, br)))
    # Pillow QUAD maps TL, BL, BR, TR into a rectangle; the validity mask is sampled the same way.
    quad = tuple(v for p in (tl, bl, br, tr) for v in p)
    crop = image.transform((width, height), Image.Transform.QUAD, quad, resample=Image.Resampling.BICUBIC, fillcolor=(0, 0, 0))
    valid = Image.new("L", image.size, 255).transform((width, height), Image.Transform.QUAD, quad,
                                                       resample=Image.Resampling.NEAREST, fillcolor=0)
    return crop, valid


def images(archive):
    for info in archive.infolist():
        path = PurePosixPath(info.filename)
        if not info.is_dir() and "__MACOSX" not in path.parts and path.suffix.lower() in (".jpg", ".jpeg", ".png"):
            yield path.parent.name, path.stem, path.name, info


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("zip", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    cameras = load_planogram()
    (args.out / "crops").mkdir(parents=True, exist_ok=True)
    (args.out / "masks").mkdir(exist_ok=True)
    index = []
    with zipfile.ZipFile(args.zip) as archive:
        for camera, stamp, filename, info in images(archive):
            if camera not in cameras:
                raise ValueError(f"Unknown camera folder: {info.filename}")
            image = Image.open(io.BytesIO(archive.read(info))).convert("RGB")
            for area in cameras[camera]["products"]:
                sample = f"{camera}_{stamp}_{area['area_id']}"
                crop, valid = crop_area(image, area["image_coordinates"])
                crop.save(args.out / "crops" / f"{sample}.png")
                valid.save(args.out / "masks" / f"{sample}.png")
                index.append(dict(id=sample, camera=camera, image=filename, timestamp=int(stamp), area_id=area["area_id"],
                                  product_id=area["product_id"], product_name=area["product_name"]))
    (args.out / "index.json").write_text(json.dumps(index, ensure_ascii=False, indent=1) + "\n")
    print(f"{len(index)} crops from {len({(i['camera'], i['image']) for i in index})} images -> {args.out}")


if __name__ == "__main__":
    main()
