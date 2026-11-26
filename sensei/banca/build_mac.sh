#!/bin/sh
# Builds dist/Banca.app (double-click to open; no Python needed on the target Mac). The app carries the 3 MB model and
# no store data: on first launch it asks for the planogram and the camera images, and keeps them in its own folder.
# Needs:  uv pip install --python ../.venv/bin/python pywebview pyinstaller, and work/cls-sensei-rule/best.onnx
set -e
cd "$(dirname "$0")"
S="$PWD/.."
"$S/.venv/bin/pyinstaller" --noconfirm --clean --windowed --name Banca --icon "$PWD/icon.icns" \
  --osx-bundle-identifier pt.banca.app \
  --paths "$S" --paths "$PWD" \
  --hidden-import server --hidden-import day --hidden-import model --hidden-import crops --hidden-import score \
  --hidden-import onnxruntime \
  --add-data "$PWD/static:static" --add-data "$S/work/cls-sensei-rule/best.onnx:." --add-data "$S/data/products-en.json:." \
  --distpath dist --workpath build --specpath build \
  app.py
echo "Ready: $(pwd)/dist/Banca.app"
