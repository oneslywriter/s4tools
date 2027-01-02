#!/bin/sh
# === LAUNCHER APP ===
# id: s4-midi-bridge
# name: s4tools MIDI feedback
# version: 1.5.1
# type: library
# description: MIDI feedback for the S-4, which sends out what changes on it, so s4tools and controllers keep up. Also arms threshold REC on the S-4 for s4tools (that part is untested on the S-4).
# requires: launcher>=1.0.0
# services: S29midi-bridge
# install: sh app.sh install
# uninstall: sh app.sh uninstall
# === END ===
# A background service with no screen of its own, so it is a library: Options > Installed libraries and
# Options > Boot services list it, and it can be removed there. launcher-pkg copies init.d/S29midi-bridge to
# /etc/init.d and starts it after "install"; the service restarts the S-4 app onto the bridge's ports unless it is on
# them already (an update), and "uninstall" restarts it on the real ones. Either restart loses an unsaved project.
# Outside the app folder this adds /bin/amidi (see the amidi file), which "uninstall" removes.
# The user-facing name is MIDI feedback. The package id, the folder, the service, the log and the off file keep the
# bridge's names, so an older version updates in place (1.0.2 did, 2026-12-25); amidi and S29midi-bridge keep the
# "s4tools MIDI bridge" marker that ours() and S29midi-bridge look for, so a /bin/amidi from an older version still
# counts as ours.
# Off without removing: create /persistent/s4-midi-bridge.off, then reboot. Holding CTRL at power-on starts Torso's
# recovery mode, which doesn't start it. Threshold REC on the S-4 (package s4-thresh) stops with it.
# 1.2.0 had audio routing, kept in a table (routing.conf); 1.3.0 removed it. "install" deletes its files and table
# if they were left behind, and a restart of the S-4 clears the connections a routing made.
ours() { grep -q "s4tools MIDI bridge" "$1" 2>/dev/null; }
case "$1" in
  install)
    # 1.2.0's audio routing (removed in 1.3.0: nothing runs or reads these): its files, if an update left them
    # in the app folder, and its table, if there is one
    [ -n "$APP_DIR" ] && rm -f "$APP_DIR/routectl.py" "$APP_DIR/s4-routing.py" "$APP_DIR/LICENSE-s4launcher.txt"
    old=
    for f in "${APP_DATA:-/opt/launcher/data/s4-midi-bridge}/routing.conf" /opt/s4tools/midi-bridge/routing.conf; do
      [ -f "$f" ] && old=1
      rm -f "$f" "$f.tmp"
    done
    [ -n "$old" ] && echo "s4-midi-bridge: removed the audio routing table of 1.2.0. Restarting the S-4 fully clears a routing applied with 1.2.0."
    # an older copy installed by install.sh (/opt/s4tools/midi-bridge): remove it first, or launcher-pkg
    # would refuse to replace its /etc/init.d/S29midi-bridge
    if [ -d /opt/s4tools/midi-bridge ]; then
      [ -x /etc/init.d/S29midi-bridge ] && /etc/init.d/S29midi-bridge stop
      rm -rf /opt/s4tools/midi-bridge /etc/init.d/S29midi-bridge
      rmdir /opt/s4tools 2>/dev/null
      echo "s4-midi-bridge: removed the copy in /opt/s4tools"
    fi
    if [ -e /bin/amidi ] && ! ours /bin/amidi; then
      echo "s4-midi-bridge: /bin/amidi exists and isn't ours; not installing" >&2
      exit 1
    fi
    # a failed copy stops the install (S29midi-bridge wouldn't start without /bin/amidi either)
    cp "$APP_DIR/amidi" /bin/amidi.new && chmod 755 /bin/amidi.new && mv /bin/amidi.new /bin/amidi || {
      rm -f /bin/amidi.new
      echo "s4-midi-bridge: couldn't write /bin/amidi; not installing" >&2
      exit 1
    }
    sync
    ;;
  uninstall)
    # launcher-pkg has stopped the service already: put the app back on the real ports
    ours /bin/amidi && rm -f /bin/amidi
    if [ -p /tmp/s4_service ] && pidof S4 >/dev/null; then
      echo s4_app >/tmp/s4_service
      sleep 12
    fi
    rmmod snd_virmidi 2>/dev/null
    sync
    ;;
esac
exit 0
