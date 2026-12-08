#!/bin/sh
# === LAUNCHER APP ===
# id: s4-midi-bridge
# name: s4tools MIDI bridge
# version: 1.0.3
# type: library
# description: Sits between the S-4 app and its MIDI ports, so s4tools and TRS controllers see the S-4's values.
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
# Off for good without removing: create /persistent/s4-midi-bridge.off. Off for one boot: hold CTRL at power-on.
ours() { grep -q "s4tools MIDI bridge" "$1" 2>/dev/null; }
case "$1" in
  install)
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
