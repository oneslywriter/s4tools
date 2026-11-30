#!/bin/sh
# Installs the s4tools auto-backup on the S-4 (run as root on the S-4, from this folder).
# An OS update removes it (it lives on the root filesystem).
set -e
cd "$(dirname "$0")"
DIR=/opt/s4tools/autobackup
mkdir -p "$DIR"
cp s4-autobackup.sh README.md uninstall.sh "$DIR/"
cp S35s4-autobackup /etc/init.d/S35s4-autobackup
chmod 755 "$DIR/s4-autobackup.sh" "$DIR/uninstall.sh" /etc/init.d/S35s4-autobackup
sync
/etc/init.d/S35s4-autobackup restart
echo "installed"
