#!/bin/sh
# === LAUNCHER APP ===
# id: s4-thresh
# name: s4tools threshold REC
# version: 1.0.0
# type: library
# description: Presses REC from inside the S-4 when sound arrives at its inputs, armed from s4tools through MIDI feedback. Untested on the S-4.
# requires: launcher>=1.0.0
# install: sh app.sh install
# uninstall: sh app.sh uninstall
# === END ===
# A program with no screen and no service, so it is a library: Options > Installed libraries lists it, and it can
# be removed there. It has no boot script and nothing of it runs until s4tools arms threshold REC: MIDI feedback
# (s4-midi-bridge 1.1.0 or later) then starts s4-thresh for one take and stops it with SIGTERM. Untested on the S-4.
# It changes nothing outside its folder. s4-thresh is built on a computer (README.md); the folder holds the test
# tools too.
# Off without removing: create /persistent/s4-thresh.off. MIDI feedback reads it at each arm, so no reboot.
case "$1" in
  install)
    [ -f "$APP_DIR/s4-thresh" ] || {
      echo "s4-thresh: build s4-thresh for the S-4 first (README.md); not installing" >&2
      exit 1
    }
    chmod 755 "$APP_DIR/s4-thresh"
    # a build for another computer, or a broken copy, stops the install here rather than at the first arm
    "$APP_DIR/s4-thresh" --version >/dev/null 2>&1 || {
      echo "s4-thresh: $APP_DIR/s4-thresh doesn't run here (not built for the S-4?); not installing" >&2
      exit 1
    }
    [ -f /opt/launcher/apps/s4-midi-bridge/threshctl.py ] ||
      echo "s4-thresh: installed; it does nothing until MIDI feedback 1.1.0 or later is installed"
    sync
    ;;
  uninstall)
    # a run in progress: SIGTERM, so it puts the track's input back and ends a take it started
    pids=$(pidof s4-thresh) && kill $pids
    n=0
    while pidof s4-thresh >/dev/null && [ $n -lt 30 ]; do sleep 0.1; n=$((n + 1)); done
    sync
    ;;
esac
exit 0
