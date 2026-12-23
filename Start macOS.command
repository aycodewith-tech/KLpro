#!/bin/bash
# KeyLevels Pro - macOS launcher. One folder runs on macOS and Windows alike;
# this file just hands over to launcher.py, which detects the system and starts the app.
set -e
cd -- "$(dirname -- "$0")"
py="$(command -v python3 || command -v python || true)"
if [ -z "$py" ]; then
  printf 'Python 3 was not found. Install it from python.org, then run this again.\n' >&2
  exit 1
fi
exec "$py" launcher.py "$@"
