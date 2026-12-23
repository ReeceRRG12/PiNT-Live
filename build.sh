#!/bin/sh
# Native macOS build. Install the application and PyInstaller first:
#   python3 -m pip install -c scripts/build-constraints.txt . pyinstaller
set -eu
cd "$(dirname "$0")"
if [ "$#" -ne 1 ]; then
    echo "Usage: sh build.sh v0.9.2" >&2
    exit 2
fi
exec python3 scripts/build_release.py --tag "$1"
