#!/bin/sh
# Builds dist/Cifra.app (double-click to open; no Python needed on the target Mac).
# Needs:  uv venv .venv && uv pip install pywebview pyinstaller   (run in quantumtrace/)
set -e
cd "$(dirname "$0")"
Q="$PWD/.."
"$Q/.venv/bin/pyinstaller" --noconfirm --clean --windowed --name Cifra --icon "$PWD/icon.icns" \
  --osx-bundle-identifier pt.cifra.app \
  --paths "$Q" --paths "$PWD" \
  --hidden-import server --hidden-import scan --hidden-import plan --hidden-import probe --hidden-import cbom \
  --hidden-import sarif --hidden-import report --hidden-import fixes --hidden-import claude_fix \
  --add-data "$PWD/static:static" --add-data "$Q/aws_elb_policies.json:." --add-data "$Q/data/samples:data/samples" \
  --distpath dist --workpath build --specpath build \
  app.py
echo "Ready: $(pwd)/dist/Cifra.app"
