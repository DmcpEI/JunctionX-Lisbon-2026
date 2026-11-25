#!/bin/sh
# Builds dist/Marco.app (double-click to open; no Python needed on the target Mac). Reading text and comparing
# places use macOS frameworks; the scene model (Ollama + gemma4:e4b) and Claude Code are optional and found at runtime.
# Needs:  uv pip install --python ../.venv/bin/python pywebview pyinstaller   (run in albatroz/marco/)
set -e
cd "$(dirname "$0")"
A="$PWD/.."
"$A/.venv/bin/pyinstaller" --noconfirm --clean --windowed --argv-emulation --name Marco --icon "$PWD/icon.icns" \
  --osx-bundle-identifier pt.marco.app \
  --paths "$A" --paths "$PWD" \
  --hidden-import server --hidden-import agent --hidden-import tools --hidden-import geo --hidden-import solve \
  --hidden-import retrieve --hidden-import scene --hidden-import views --hidden-import score --hidden-import photo \
  --hidden-import Vision --hidden-import Foundation \
  --add-data "$PWD/static:static" \
  --distpath dist --workpath build --specpath build \
  app.py
# "Open With > Marco" in Finder and Photos, and photos dropped on the Dock icon
P="dist/Marco.app/Contents/Info.plist"
/usr/libexec/PlistBuddy -c "Delete :CFBundleDocumentTypes" "$P" 2>/dev/null || true
/usr/libexec/PlistBuddy -c "Add :CFBundleDocumentTypes array" \
  -c "Add :CFBundleDocumentTypes:0 dict" \
  -c "Add :CFBundleDocumentTypes:0:CFBundleTypeName string Photo" \
  -c "Add :CFBundleDocumentTypes:0:CFBundleTypeRole string Viewer" \
  -c "Add :CFBundleDocumentTypes:0:LSHandlerRank string Alternate" \
  -c "Add :CFBundleDocumentTypes:0:LSItemContentTypes array" \
  -c "Add :CFBundleDocumentTypes:0:LSItemContentTypes:0 string public.jpeg" \
  -c "Add :CFBundleDocumentTypes:0:LSItemContentTypes:1 string public.heic" \
  -c "Add :CFBundleDocumentTypes:0:LSItemContentTypes:2 string public.png" \
  -c "Add :CFBundleDocumentTypes:0:LSItemContentTypes:3 string org.webmproject.webp" \
  -c "Add :CFBundleDocumentTypes:0:LSItemContentTypes:4 string public.tiff" "$P"
codesign --force --deep --sign - dist/Marco.app 2>/dev/null || true
echo "Ready: $(pwd)/dist/Marco.app"
