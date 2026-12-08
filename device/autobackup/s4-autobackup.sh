#!/bin/sh
# s4-autobackup: copies the S-4's projects to a USB stick whenever one with an S4-BACKUP folder is plugged in.
#
# The S-4 mounts USB sticks itself (/etc/mdev/mount.sh, at /mnt/sdXN). This loop watches for them and, on a
# stick that has a folder named S4-BACKUP at its root (so a stick of samples is never written to unasked):
#   - copies /data/PROJECTS to S4-BACKUP/PROJECTS, only the files that changed (rsync)
#   - keeps every file it replaces in S4-BACKUP/REPLACED/<n>/, so older versions of a project stay
#   - never deletes anything on the stick
#   - copies settings.json, and SAMPLES too when S4-BACKUP/options.txt has a line "samples"
#   - writes S4-BACKUP/backup.log
# Each stick is backed up once per plug-in. The S-4 has no clock, so backups are numbered, not dated.
export PATH=/usr/sbin:/usr/bin:/sbin:/bin
DATA=${S4AB_DATA:-/data}  # another folder only for testing
LOG=/tmp/s4-autobackup.log
DONE=/tmp/s4-autobackup.done

say() { echo "$(cut -d' ' -f1 /proc/uptime)s $*" >>"$LOG"; }

backup() {  # backup MOUNTPOINT
  dst=$1/S4-BACKUP
  # one more than .count, or than the highest REPLACED/<n> if that is higher: a .count that is lost, cut
  # short or garbled (a stick pulled before the sync) must not reuse a REPLACED/<n> and overwrite what it keeps
  n=0
  for c in "$(cat "$dst/.count" 2>/dev/null)" "$dst"/REPLACED/*/; do
    c=${c%/}; c=${c##*/}
    c=${c#"${c%%[!0]*}"}  # no leading zeros: the shell would read them as octal
    case $c in '' | *[!0-9]*) continue ;; esac
    [ "$c" -gt "$n" ] && n=$c
  done
  n=$((n + 1))
  echo "$n" >"$dst/.count"
  say "backup $n to $dst"
  rc=  # stays empty if backup.log can't be opened, as then nothing below runs
  {
    echo "=== backup $n (S-4 uptime $(cut -d' ' -f1 /proc/uptime) s)"
    rc=0
    nice -n 19 rsync -rt --modify-window=2 --backup --backup-dir="$dst/REPLACED/$n" \
      "$DATA"/PROJECTS/ "$dst/PROJECTS/" || rc=$?
    # rsync, not cp: a failed copy leaves the stick's last settings.json whole, and the one it replaces is
    # kept. -c, as the clock starts at 1970 at every boot, so a changed file can have the old size and time
    [ ! -f "$DATA"/settings.json ] || rsync -tc --backup --backup-dir="$dst/REPLACED/$n" \
      "$DATA"/settings.json "$dst/settings.json" || rc=$?
    if grep -qix samples "$dst/options.txt" 2>/dev/null; then
      nice -n 19 rsync -rt --modify-window=2 --backup --backup-dir="$dst/REPLACED/$n/SAMPLES" \
        "$DATA"/SAMPLES/ "$dst/SAMPLES/" || rc=$?
    fi
    sync
    if [ $rc = 0 ]; then echo "=== backup $n done"; else echo "=== backup $n FAILED (rsync $rc)"; fi
  } >>"$dst/backup.log" 2>&1
  sync  # the "done" line too, so "finished" below means the stick can be pulled
  if [ "$rc" = 0 ]; then say "backup $n finished: done"
  else say "backup $n finished: FAILED (rsync ${rc:-not run})"; fi
}

# exFAT and NTFS sticks: the S-4 mounts without naming a type, which only finds types already loaded
modprobe exfat 2>/dev/null
modprobe ntfs3 2>/dev/null

: >"$DONE"
say "started"
while true; do
  mounts=$(awk '$2 ~ /^\/mnt\/sd/ { print $2 }' /proc/mounts)
  # forget sticks that were pulled out
  for m in $(cat "$DONE"); do
    echo "$mounts" | grep -qx "$m" || { grep -vx "$m" "$DONE" >"$DONE.tmp"; mv "$DONE.tmp" "$DONE"; }
  done
  for m in $mounts; do
    grep -qx "$m" "$DONE" && continue
    echo "$m" >>"$DONE"
    if [ -d "$m/S4-BACKUP" ] && [ -d "$DATA"/PROJECTS ]; then
      sleep 2  # let the S-4 finish its own look at the stick
      backup "$m"
    fi
  done
  sleep 3
done
