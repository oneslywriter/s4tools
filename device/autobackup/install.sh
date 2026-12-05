#!/bin/sh
# Installs the s4tools auto-backup on the S-4 (run as root on the S-4, from this folder).
# With the Launcher (/opt/launcher) it installs as a Launcher package; otherwise into /opt/s4tools/autobackup.
# An OS update removes it.
set -e
cd "$(dirname "$0")"
if [ -x /opt/launcher/bin/launcher-pkg ]; then
  exec /opt/launcher/bin/launcher-pkg install "$(pwd)"
fi
DIR=/opt/s4tools/autobackup
mkdir -p "$DIR"
cp s4-autobackup.sh README.md uninstall.sh "$DIR/"
cp init.d/S35s4-autobackup /etc/init.d/S35s4-autobackup
chmod 755 "$DIR/s4-autobackup.sh" "$DIR/uninstall.sh" /etc/init.d/S35s4-autobackup
sync
/etc/init.d/S35s4-autobackup restart
echo "installed"
