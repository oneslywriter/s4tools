#!/bin/sh
# Installs s4tools threshold REC on the S-4 as a Launcher package (run as root on the S-4, from this folder, with
# s4-thresh built into it: README.md). Nothing restarts. It needs MIDI feedback (device/midi-bridge) 1.1.0 or later
# to do anything. An OS update removes it.
set -e
cd "$(dirname "$0")"
if [ ! -x /opt/launcher/bin/launcher-pkg ]; then
  echo "s4-thresh needs the Launcher: https://github.com/desolationjones/s4launcher" >&2
  exit 1
fi
exec /opt/launcher/bin/launcher-pkg install "$(pwd)"
