#!/bin/sh
# Show one project folder from a USB stick in the S-4's project list, log what the app does with it, and take
# it away again. For testing whether projects can live on a stick (README.md).
#
#   sh stick-test.sh up     [STICK_PROJECT]   mount it into /data/PROJECTS and start logging
#   sh stick-test.sh down   [STICK_PROJECT]   stop logging, unmount, show what happened
#   sh stick-test.sh status [STICK_PROJECT]
#
# STICK_PROJECT defaults to /mnt/sda1/S4-STICK-TEST/STICKTEST.s4project. Nothing is copied or deleted: "up"
# makes one empty folder on /data and mounts the stick's folder on it, "down" unmounts it and removes that
# folder only if it is still empty. Leave nothing mounted under /data: the S-4's storage mode (msd) unmounts
# /data without checking that it worked (docs/S4-DEVICE-MAP.md).
set -u
SRC=${2:-/mnt/sda1/S4-STICK-TEST/STICKTEST.s4project}
PH=/data/PROJECTS/$(basename "$SRC")
HERE=$(cd "$(dirname "$0")" && pwd)
LOG=/tmp/stick-test.log
PIDF=/tmp/stick-test.pid
APPLOG=/tmp/torso/latest/torso.log
MARK=/tmp/stick-test.applog-lines

die() { echo "stick-test: $*" >&2; exit 1; }
sums() { (cd "$1" && find . -type f -exec md5sum {} + | sort -k 2); }

case "${1:-}" in
up)
  [ -d "$SRC" ] || die "no folder $SRC"
  case "$SRC" in /mnt/sd*) ;; *) die "$SRC is not on a USB stick (/mnt/sd*)" ;; esac
  mountpoint -q "$PH" && die "$PH is already mounted"
  [ -e "$PH" ] && die "$PH already exists on the S-4: give the stick copy another name"
  mkdir "$PH" || die "can't make $PH"
  if ! mount --bind "$SRC" "$PH"; then rmdir "$PH"; die "mount failed"; fi
  : > "$LOG"
  { echo "== up: $SRC on $PH"; sums "$PH"; } >> "$LOG"
  wc -l < "$APPLOG" > "$MARK" 2>/dev/null || echo 0 > "$MARK"
  python3 "$HERE/watch.py" -o "$LOG" /data/PROJECTS "$PH" "$(dirname "$SRC")" > /dev/null 2>&1 &
  echo $! > "$PIDF"
  echo "Mounted. $(basename "$PH" .s4project) is in the S-4's project list now. Logging to $LOG."
  ;;
down)
  if [ -f "$PIDF" ]; then kill "$(cat "$PIDF")" 2>/dev/null; rm -f "$PIDF"; sleep 1; fi
  if mountpoint -q "$PH"; then
    echo "== down: files on the stick now" >> "$LOG"; sums "$PH" >> "$LOG"
    umount "$PH" || umount -l "$PH" || die "can't unmount $PH"
  fi
  if [ -d "$PH" ]; then
    if [ -z "$(ls -A "$PH")" ]; then rmdir "$PH"
    else echo "NOTE: $PH has files on the S-4's own drive (the app wrote there, not to the stick). Left as it is." | tee -a "$LOG"; fi
  fi
  grep -q " $PH " /proc/mounts && die "$PH is still mounted"
  cat "$LOG"
  echo "== the app's log since up"
  tail -n +"$(( $(cat "$MARK" 2>/dev/null || echo 0) + 1 ))" "$APPLOG" 2>/dev/null \
    | grep -i -E "project|disc|rename|copy|fail|error|save|load|tape|granular" | cut -c1-220
  ;;
status)
  grep -E " $PH |/mnt/sd" /proc/mounts
  [ -f "$PIDF" ] && kill -0 "$(cat "$PIDF")" 2>/dev/null && echo "logging (pid $(cat "$PIDF"))" || echo "not logging"
  [ -f "$LOG" ] && tail -n 15 "$LOG"
  ;;
*) sed -n '2,12p' "$0"; exit 2 ;;
esac
