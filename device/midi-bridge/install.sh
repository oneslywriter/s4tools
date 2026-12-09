#!/bin/sh
# Installs MIDI feedback (the s4tools MIDI bridge) on the S-4 (run as root on the S-4, from this folder).
# With the Launcher (/opt/launcher) it installs as a Launcher package; otherwise into /opt/s4tools/midi-bridge.
# Either way the S-4 app restarts onto the bridge's ports, which loses an unsaved project. An OS update removes it.
set -e
cd "$(dirname "$0")"
if [ -x /opt/launcher/bin/launcher-pkg ]; then
  exec /opt/launcher/bin/launcher-pkg install "$(pwd)"
fi
DIR=/opt/s4tools/midi-bridge
mkdir -p "$DIR"
cp s4-midi-bridge.py s4mem.py threshctl.py routectl.py s4-routing.py s4cc-bridge.json LICENSE-s4launcher.txt \
  README.md uninstall.sh "$DIR/"
cp amidi /bin/amidi
cp init.d/S29midi-bridge /etc/init.d/S29midi-bridge
chmod 755 /bin/amidi /etc/init.d/S29midi-bridge "$DIR/uninstall.sh"
sync
/etc/init.d/S29midi-bridge restart
echo "installed"
