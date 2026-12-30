#!/usr/bin/env bash
# Each step starts in its own checkout with an unmodified, verified interpreter.
set -euo pipefail
case "$REPRO_PASS" in
  A|B) ;;
  *) exit 1 ;;
esac
runtime="$RUNNER_TEMP/pint-runtime"
if [[ "$RUNNER_OS" == "Windows" ]]; then
  runtime="$(cygpath -u "$runtime")"
fi
dest="$runtime/$REPRO_PASS"
mkdir "$dest"
tar -xzf "$runtime/runtime.tar.gz" -C "$dest"
if [[ "$RUNNER_OS" == "Windows" ]]; then
  binary="$dest/python/python.exe"
else
  binary="$dest/python/bin/python"
fi
test -x "$binary"
export PATH="$(dirname "$binary"):$PATH"
export PYTHONNOUSERSITE=1
"$binary" ../trial/scripts/trial_capture.py
