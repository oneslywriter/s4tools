#!/bin/sh
# s4-backup.sh: copies everything on the S-4's eMMC to this computer over SSH, and checks the copies.
#
#   sh device/backup/s4-backup.sh root@S4_IP [folder]
#
# S4_IP is the S-4's address on your network. Needs key login to the S-4 (see docs/S4-DEVICE-MAP.md §2).
# Writes to FOLDER (default ~/S4-backup/<date>):
#   partitions.txt      the partition table as text, sizes, mounts and autoboot.txt
#   partition-table.hex the raw MBR and EBR sectors ("LBA hex" per line), so the table itself can be rewritten
#   pN.img.gz           partitions 1, 2, 3, 5, 6, 7 (persistent, boot A/B, rootfs A/B, factory) and the two
#                       eMMC boot areas, gzip'd; each is checked against a SHA-256 taken on the S-4
#   rootfs-files.tar.gz the files of the running root filesystem (consistent, unlike the raw image of a mounted one)
#   data.tar            the files on /data (projects, samples, recordings, settings), checked by name and size
#   SHA256SUMS          the S-4's checksums of the raw partitions
#
# The partition in use as root (/) and /data can change while they are read; their copies are still usable,
# and the script says so if a checksum differs. Nothing on the S-4 is changed.
#
# The backup holds secrets: the Wi-Fi password (/persistent/wpa_supplicant.conf, in p1), and in the rootfs images
# and files Torso's update key (/etc/update.key) and the S-4's SSH host keys. Keep it private; never share it.
set -u
if [ -z "${1:-}" ]; then
  echo "usage: sh $0 root@S4_IP [folder]   (S4_IP: the S-4's address on your network)" >&2
  exit 2
fi
HERE=$(cd "$(dirname "$0")" && pwd)
HOST=$1
DEST=${2:-$HOME/S4-backup/$(date +%Y-%m-%d)}
SSH="ssh -o BatchMode=yes -o ServerAliveInterval=15 $HOST"
mkdir -p "$DEST" || exit 1
cd "$DEST" || exit 1
say() { echo "$(date +%H:%M:%S) $*" | tee -a backup.log; }

say "backing up $HOST to $DEST"
$SSH 'cat /proc/partitions; sfdisk -d /dev/mmcblk0 2>/dev/null || fdisk -l /dev/mmcblk0; mount; cat /persistent/autoboot.txt' >partitions.txt
$SSH 'cat /etc/os-release; ls -l /usr/bin/S4' >>partitions.txt
$SSH 'python3 -' <"$HERE/ptdump.py" >partition-table.hex || say "  could not read the raw partition table"

ok=0; bad=0
for p in mmcblk0p1 mmcblk0p2 mmcblk0p3 mmcblk0p5 mmcblk0p6 mmcblk0p7 mmcblk0boot0 mmcblk0boot1; do
  say "reading $p"
  $SSH "dd if=/dev/$p bs=1M 2>/dev/null | gzip -1" >"$p.img.gz" || { say "  FAILED to read $p"; bad=$((bad + 1)); continue; }
  remote=$($SSH "sha256sum /dev/$p" | cut -d' ' -f1)
  echo "$remote  $p.img" >>SHA256SUMS
  local_sum=$(gzip -dc "$p.img.gz" | sha256sum | cut -d' ' -f1)
  if [ "$remote" = "$local_sum" ]; then
    say "  $p OK ($(du -h "$p.img.gz" | cut -f1))"; ok=$((ok + 1))
  else
    # (the root filesystem shows as /dev/root in /proc/mounts; /proc/cmdline names its partition)
    case "$($SSH "grep -w /dev/$p /proc/mounts | cut -d' ' -f2,4; grep -q 'root=/dev/$p ' /proc/cmdline && echo / rw")" in
      *rw*) say "  $p copied, but it is mounted read-write and changed while being read (normal for / and /data)" ;;
      *) say "  $p CHECKSUM MISMATCH"; bad=$((bad + 1)) ;;
    esac
  fi
done

say "reading / (files of the running system, a consistent copy of what the raw image of the root partition can't freeze)"
$SSH 'set -o pipefail; cd / && tar -cf - $(ls -A / | grep -vxE "proc|sys|dev|tmp|run|data|persistent|factory|mnt|media|boot_a|boot_b|lost\+found") | gzip -1' >rootfs-files.tar.gz &&
  gzip -t rootfs-files.tar.gz && say "  / OK ($(du -h rootfs-files.tar.gz | cut -f1))" || { say "  FAILED to read /"; bad=$((bad + 1)); }

say "reading /data (files)"
$SSH 'cd /data && tar -cf - .' >data.tar || { say "  FAILED to read /data"; bad=$((bad + 1)); }
$SSH 'cd /data && find . -type f -exec ls -ln {} +' |
  awk '{ size = $5; for (i = 1; i <= 8; i++) $i = ""; sub(/^ +/, ""); print size " " $0 }' | sort -k2 >data-files-s4.txt
tar -tvf data.tar 2>/dev/null | awk '$1 !~ /^d/ { size = $3; $1 = $2 = $3 = $4 = $5 = ""; sub(/^ +/, ""); print size " " $0 }' | sort -k2 >data-files-tar.txt
if cmp -s data-files-s4.txt data-files-tar.txt; then
  say "  /data OK ($(wc -l <data-files-s4.txt) files, $(du -h data.tar | cut -f1))"
else
  say "  /data differs from the S-4's listing: see data-files-*.txt (files changed while copying?)"
  diff data-files-s4.txt data-files-tar.txt | head -20 | tee -a backup.log
fi

say "done: $ok partitions verified, $bad problems"
say "this backup holds the S-4's Wi-Fi password, Torso's update key and its SSH host keys: keep it private"
