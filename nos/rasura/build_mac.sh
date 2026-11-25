#!/bin/sh
# Builds dist/Rasura.app (double-click to open; no Python needed on the target Mac).
# Needs the project environment:  uv venv .venv && uv pip install -r requirements.txt pyinstaller   (run in nos/)
# Ollama is still installed separately (ollama.com); without it the app runs in rules-only mode.
set -e
cd "$(dirname "$0")"
../.venv/bin/pyinstaller --noconfirm --clean --windowed --name Rasura --icon "$PWD/icon.icns" \
  --osx-bundle-identifier pt.rasura.app \
  --paths "$PWD/.." --paths "$PWD" --hidden-import anonymize --hidden-import documents --hidden-import server \
  --add-data "$PWD/static:static" --add-data "$PWD/../data/document.pdf:data" --add-data "$PWD/../data/example-en.pdf:data" \
  --collect-all spacy --collect-all xx_ent_wiki_sm --collect-all thinc --collect-all srsly \
  --distpath dist --workpath build --specpath build \
  app.py
echo "Pronto: $(pwd)/dist/Rasura.app"
