#!/bin/sh
# Builds dist/Marco.app (double-click to open; no Python needed on the target Mac). Reading text and comparing
# places use macOS frameworks; the scene model (Ollama + gemma4:e4b) and Claude Code are optional and found at runtime.
# Needs:  uv pip install --python ../.venv/bin/python pywebview pyinstaller   (run in albatroz/marco/)
set -e
cd "$(dirname "$0")"
A="$PWD/.."
"$A/.venv/bin/pyinstaller" --noconfirm --clean --windowed --name Marco --icon "$PWD/icon.icns" \
  --osx-bundle-identifier pt.marco.app \
  --paths "$A" --paths "$PWD" \
  --hidden-import server --hidden-import agent --hidden-import tools --hidden-import geo --hidden-import solve \
  --hidden-import retrieve --hidden-import scene --hidden-import views --hidden-import score \
  --hidden-import Vision --hidden-import Foundation \
  --add-data "$PWD/static:static" \
  --distpath dist --workpath build --specpath build \
  app.py
echo "Ready: $(pwd)/dist/Marco.app"
