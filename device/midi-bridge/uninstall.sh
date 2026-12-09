#!/bin/sh
# Removes the s4tools MIDI bridge from the S-4 and restarts the S-4 app on the real MIDI ports (an unsaved
# project is lost).
if [ -f /opt/launcher/apps/s4-midi-bridge/app.sh ]; then
  exec /opt/launcher/bin/launcher-pkg remove s4-midi-bridge
fi
[ -x /etc/init.d/S29midi-bridge ] && /etc/init.d/S29midi-bridge stop
# audio routing: put the S-4 app's own connections back for the channels in the table (the table goes below)
if [ -f /opt/s4tools/midi-bridge/routing.conf ]; then
  /usr/bin/python3 /opt/s4tools/midi-bridge/s4-routing.py --restore --conf /opt/s4tools/midi-bridge/routing.conf ||
    echo "couldn't put the audio connections back; restarting the S-4 does"
fi
rm -f /etc/init.d/S29midi-bridge
grep -q "s4tools MIDI bridge" /bin/amidi 2>/dev/null && rm -f /bin/amidi
if [ -p /tmp/s4_service ] && pidof S4 >/dev/null; then
  echo s4_app >/tmp/s4_service
  sleep 12
fi
rmmod snd_virmidi 2>/dev/null
rm -rf /opt/s4tools/midi-bridge
rmdir /opt/s4tools 2>/dev/null
sync
echo "removed"
