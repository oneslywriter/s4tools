#!/bin/sh
# === LAUNCHER APP ===
# id: s4-midi-bridge
# name: s4tools MIDI feedback
# version: 1.2.0
# type: library
# description: MIDI feedback for the S-4, which sends out what changes on it, so s4tools and controllers keep up. Also arms threshold REC on the S-4 for s4tools, and keeps the audio routing s4tools sets for the USB channels (experimental, ported from Audio Routing in s4launcher by desolationjones). Version 1.2.0 is untested on the S-4.
# requires: launcher>=1.0.0
# services: S29midi-bridge
# install: sh app.sh install
# uninstall: sh app.sh uninstall
# === END ===
# A background service with no screen of its own, so it is a library: Options > Installed libraries and
# Options > Boot services list it, and it can be removed there. launcher-pkg copies init.d/S29midi-bridge to
# /etc/init.d and starts it after "install"; the service restarts the S-4 app onto the bridge's ports, and
# "uninstall" restarts it on the real ones. Either restart loses an unsaved project.
# Outside the app folder this adds /bin/amidi (see the amidi file), which "uninstall" removes.
# The user-facing name is MIDI feedback. The package id, the folder, the service, the log and the off file keep the
# bridge's names, so a 1.0.x install can update in place (not tried yet); amidi and S29midi-bridge keep the
# "s4tools MIDI bridge" marker that ours() and S29midi-bridge look for, so a /bin/amidi from an older version still
# counts as ours.
# Off without removing: create /persistent/s4-midi-bridge.off, then reboot. Holding CTRL at power-on starts Torso's
# recovery mode, which doesn't start it. Threshold REC on the S-4 (package s4-thresh) stops with it.
# Audio routing (experimental, untested on the S-4; ported from Audio Routing in s4launcher by desolationjones, MIT
# License, LICENSE-s4launcher.txt): the table s4tools sets lives in $APP_DATA/routing.conf, which the Launcher keeps
# across updates. Its helper, s4-routing.py (a JACK client without audio ports), runs only while a routing is set.
# /persistent/s4-routing.off switches routing alone off, within 2 s and without a reboot; it stops with the rest too.
# "uninstall" puts the S-4 app's own connections back for the channels in the table, then removes the table.
ours() { grep -q "s4tools MIDI bridge" "$1" 2>/dev/null; }
case "$1" in
  install)
    # an older copy installed by install.sh (/opt/s4tools/midi-bridge): remove it first, or launcher-pkg
    # would refuse to replace its /etc/init.d/S29midi-bridge
    if [ -d /opt/s4tools/midi-bridge ]; then
      [ -x /etc/init.d/S29midi-bridge ] && /etc/init.d/S29midi-bridge stop
      # its audio routing (1.2.0 and later) leaves its connections when it stops: put the S-4 app's own ones back
      # before its table goes, with this package's helper
      if [ -f /opt/s4tools/midi-bridge/routing.conf ] && [ -f "$APP_DIR/s4-routing.py" ]; then
        /usr/bin/python3 "$APP_DIR/s4-routing.py" --restore --conf /opt/s4tools/midi-bridge/routing.conf ||
          echo "s4-midi-bridge: couldn't put the audio connections back; restarting the S-4 does"
      fi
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
    # launcher-pkg has stopped the service already (its routing helper with it, leaving the connections as they are):
    # put the S-4 app's own audio connections back and remove the table
    DATA=${APP_DATA:-/opt/launcher/data/s4-midi-bridge}
    if [ -f "$DATA/routing.conf" ] && [ -f "$APP_DIR/s4-routing.py" ]; then
      /usr/bin/python3 "$APP_DIR/s4-routing.py" --restore --conf "$DATA/routing.conf" ||
        echo "s4-midi-bridge: couldn't put the audio connections back; restarting the S-4 does"
    fi
    rm -f "$DATA/routing.conf" "$DATA/routing.conf.tmp"
    rmdir "$DATA" 2>/dev/null
    # then put the app back on the real ports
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
