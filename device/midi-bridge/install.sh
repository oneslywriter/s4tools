#!/bin/sh
# Installs the s4tools MIDI bridge on the S-4 (run as root on the S-4, from this folder), then restarts the
# S-4 app so it opens the bridge's ports. An OS update removes it (it lives on the root filesystem).
set -e
cd "$(dirname "$0")"
DIR=/opt/s4tools/midi-bridge
mkdir -p "$DIR"
cp s4-midi-bridge.py s4mem.py s4cc-bridge.json README.md uninstall.sh "$DIR/"
cp amidi /bin/amidi
cp S29midi-bridge /etc/init.d/S29midi-bridge
chmod 755 /bin/amidi /etc/init.d/S29midi-bridge "$DIR/uninstall.sh"
sync
/etc/init.d/S29midi-bridge stop
# virtual ports loaded some other way (fewer than four) and held by the app: let the app go back to the real
# ports first, so the module can be reloaded with four
c=$(sed -n 's/^ *\([0-9]*\) \[VirMIDI *\].*/\1/p' /proc/asound/cards | head -n 1)
if [ -n "$c" ] && [ ! -e "/dev/snd/midiC${c}D3" ] && [ -p /tmp/s4_service ] && pidof S4 >/dev/null; then
  echo s4_app >/tmp/s4_service
  sleep 12
fi
/etc/init.d/S29midi-bridge start
if [ -p /tmp/s4_service ] && pidof S4 >/dev/null; then
  echo s4_app >/tmp/s4_service  # the app picks its MIDI ports when it starts
  echo "restarted the S-4 app"
fi
echo "installed"
