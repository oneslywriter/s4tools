#!/bin/sh
# === LAUNCHER APP ===
# id: s4-autobackup
# name: s4tools USB stick backup
# version: 1.0.1
# type: library
# description: Copies projects to any USB stick with an S4-BACKUP folder, in the background.
# requires: launcher>=1.0.0
# services: S35s4-autobackup
# install: sh app.sh install
# === END ===
# A background service with no screen of its own, so it is a library: Options > Installed libraries and
# Options > Boot services list it, and it can be removed there. It changes nothing outside its folder apart
# from the service, which launcher-pkg adds and removes. Backups already on sticks stay when it is removed.
# Off without removing: create /persistent/s4-autobackup.off, then reboot. Holding CTRL at power-on starts Torso's
# recovery mode, which doesn't start it.
case "$1" in
  install)
    # an older copy installed by install.sh (/opt/s4tools/autobackup): remove it first, or launcher-pkg
    # would refuse to replace its /etc/init.d/S35s4-autobackup
    if [ -d /opt/s4tools/autobackup ]; then
      [ -x /etc/init.d/S35s4-autobackup ] && /etc/init.d/S35s4-autobackup stop
      rm -rf /opt/s4tools/autobackup /etc/init.d/S35s4-autobackup
      rmdir /opt/s4tools 2>/dev/null
      echo "s4-autobackup: removed the copy in /opt/s4tools"
    fi
    ;;
esac
exit 0
