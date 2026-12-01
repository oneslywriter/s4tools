#!/bin/sh
# Removes the s4tools auto-backup from the S-4. Backups already on sticks stay.
if [ -f /opt/launcher/apps/s4-autobackup/app.sh ]; then
  exec /opt/launcher/bin/launcher-pkg remove s4-autobackup
fi
[ -x /etc/init.d/S35s4-autobackup ] && /etc/init.d/S35s4-autobackup stop
rm -f /etc/init.d/S35s4-autobackup
rm -rf /opt/s4tools/autobackup
rmdir /opt/s4tools 2>/dev/null
sync
echo "removed"
