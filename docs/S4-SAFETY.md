# Keeping the S-4 safe

What could break, what is backed up, and how to get back to a working S-4. Details of the device are in [S4-DEVICE-MAP.md](S4-DEVICE-MAP.md).

## The short version

- **The services s4tools installs on the S-4 are added files, with an uninstall script and an off switch.** None of them touches the boot partitions, `autoboot.txt` or the app. On `/data` s4tools only adds files: plugins, test projects and the experimental-mode file; deleting them is the undo ([below](#what-s4tools-has-changed-on-this-s-4)).
- **Every one of those services starts after the S-4's recovery check**, and skips itself when CTRL is held at power-on. So recovery mode can't be blocked by them.
- **A full copy of the eMMC is on the PC** (see [Backups](#backups)). Keep it private, because it holds Torso's update key.
- **Keep the official OS zip on the PC.** With it, CTRL-at-power-on recovery can reinstall the S-4 OS even when the installed system is broken.

## What s4tools has changed on this S-4

| What | Files | Off switch (then reboot) | Remove |
|---|---|---|---|
| SSH key | `/root/.ssh/authorized_keys`, `/persistent/authorized_keys` | delete the key line | – |
| MIDI bridge (`device/midi-bridge`), Launcher package `s4-midi-bridge` | `/opt/launcher/apps/s4-midi-bridge/`, `/bin/amidi`, `/etc/init.d/S29midi-bridge` | `/persistent/s4-midi-bridge.off` | Launcher › Options › Installed libraries, or `/opt/launcher/bin/launcher-pkg remove s4-midi-bridge` |
| USB-stick auto-backup (`device/autobackup`), Launcher package `s4-autobackup` | `/opt/launcher/apps/s4-autobackup/`, `/etc/init.d/S35s4-autobackup` | `/persistent/s4-autobackup.off` | Launcher › Options › Installed libraries, or `/opt/launcher/bin/launcher-pkg remove s4-autobackup` |
| The Launcher (third-party, installed from its USB stick) | `/opt/launcher/`, its own `S30s4`, `S29zaudio-routing` | – | `/opt/launcher/uninstall.sh` (Launcher > Options > Restore factory boot) |

All of these live on the root filesystem. **An S-4 OS update removes them all**, apart from the SSH key in `/persistent` and the off-switch files.

On `/data` there is more. An OS update keeps these; deleting them is the undo.

| What | Files | Remove |
|---|---|---|
| Experimental mode (s4tools' Plugins view writes it; on here since 2026-12-05) | `/data/__torso_experimental_mode__` | delete it, then restart the S-4. USER plugins, MODES and BLEND stop working |
| The plugin pack and the test plugins | `/data/PLUGINS/S4T_*.torsoplugin/` | delete the folders |
| Test projects: the nine from [device/user-plugins](../device/user-plugins/README.md#test-plugins-and-projects) (copied 2026-12-05), S4T THRESH and THRESH4 ([device/thresh](../device/thresh/README.md)), S4T TIMING, and the S4T TEST, CAL and VERIFY projects from the earlier hardware tests ([S4-TODO.md](../S4-TODO.md), [VERIFY.md](../VERIFY.md)) | every `/data/PROJECTS/S4T *.s4project` | delete them |

Which of the older test projects are still on the S-4 isn't recorded. S4T CAL4 and THRESH4 were, on 2026-12-06. Drum machine mode (`/data/__torso_drum_machine_mode__`) isn't listed: it was tried on 2026-12-07 and put back ([S4-TODO.md](../S4-TODO.md)).

The panel shim lives in `/tmp` and leaves nothing behind. The stick test makes one empty folder in `/data/PROJECTS` (`STICKTEST.s4project` by default) and mounts the stick's copy on it. `stick-test.sh down` unmounts it and removes the folder only if it is empty: if the app wrote files into it on the S-4's own drive, `down` says so and leaves them. After a restart without `down`, the empty folder stays until `down` is run or it is deleted. On this unit `down` ran on 2026-12-05 and left nothing.

How each one avoids trouble:

- **The MIDI bridge** only takes over the app's MIDI ports while it runs. `/bin/amidi` hands the app the real ports as soon as the bridge isn't running (it checks the process, not just a pid file). If the bridge dies, the app's next restart (`echo s4_app > /tmp/s4_service`) or a reboot gives the app its normal MIDI back. It reads the app's memory, never writes it.
- **The auto-backup** only writes to sticks that have an `S4-BACKUP` folder. It never deletes on the stick, and it only reads `/data`.
- **Both start after `S25recovery`** (S29 and S35) and do nothing in recovery mode or with CTRL held.

## Getting back to a working S-4

From the gentlest to the most drastic:

0. **SSH times out but ping answers:** the S-4 is out of memory (907 MB, no swap; the app uses about half). On 2026-12-06 a test tool holding about 200 MB did this: SSH stopped answering for almost 2 hours, and the kernel killed the app three times (S4-service restarts it). Once the tool was killed it recovered by itself, except `alsa_out` (USB audio to a computer), which had quit. Switching the S-4 off and on fixes all of it. Only `/tmp` and unsaved work are lost.
1. **A service misbehaves:** create its off file in `/persistent` over SSH or with the Launcher's Terminal app (USB storage mode shows only `/data`), then reboot. Or run its `uninstall.sh`.
2. **The app won't start, SSH still works:** `ls /etc/init.d`, check `/var/log/messages`, and remove what was added. The stock `S30s4` is saved as `/opt/launcher/S30s4.factory`.
3. **The S-4 boots to a broken state and SSH doesn't work: CTRL recovery.**
   1. Hold **CTRL** while switching on.
   2. `S25recovery` runs `S4-recovery`, which puts the S-4 in USB storage mode.
   3. Copy the official `S-4-OS-*.zip` onto the drive, then eject it.
   4. It installs the zip into the other slot, then tries it.

   This works as long as the kernel and the root filesystem up to `S25recovery` are intact. Nothing s4tools adds runs before it.

   The zip comes from `https://torsoelectronics.com/downloads/s-4/images/S-4-OS-latest.zip` (Torso's site). **Keep a copy on the PC.** `/data` and `/persistent` are kept.
4. **The other slot:** slot A (`p2` + `p5`) holds an older stock S-4 OS (no Launcher, no s4tools). `rebootp '0 tryboot'` gives it a trial boot. **Once slot A gets as far as `S21init`, it most likely stays the default:** on slot B, `verify-update` in `S21init` makes a slot that came up from a trial boot permanent (§5 of the map), and slot A's OS probably does the same (its scripts weren't read). `S21init` runs early, before recovery mode, the app and SSH (§6 of the map). So if slot A's app or SSH then fails, slot A is most likely the default already, and switching off and on brings it up again. Switching off and on returns to slot B only if slot A stops before `verify-update`, for example when its kernel doesn't start. There are two likely ways back to B, and neither is checked: another trial boot, this time from A, which needs SSH to work on slot A; or CTRL recovery (step 3), if slot A's OS has the same recovery mode, which would install the zip into B without the Launcher and s4tools. If neither works, step 5 is what's left. Don't try it casually.

   **Caution:** the older app may not read projects saved by OS 2.2.0 (project format v14). Slot A's version isn't recorded. A 1.x OS expects the 1.x `/data` (an ext4 partition holding `usbdisk.img`, §7 of the map), and what it does with the FAT32 one isn't known. Back up `/data` first; it is backed up already.
5. **Nothing boots: reflash the eMMC from the PC.** The S-4 is a Raspberry Pi CM4.

   The rough steps:
   - put the CM4 in USB boot mode (`nRPIBOOT` pulled low; on the S-4 that means opening it, and the pin's location is not known yet);
   - run Raspberry Pi's `rpiboot` so the eMMC shows up on the PC as a drive;
   - write the images from the backup back with `dd`, including the partition table from `partition-table.hex`.

   This is the last resort and has **not been tried** on an S-4. Torso support is the other route.

## Backups

`device/backup/s4-backup.sh` copies the whole eMMC to the PC over SSH and checks each piece. It changes nothing on the S-4. Run it from Git Bash:

```powershell
sh device/backup/s4-backup.sh root@192.168.1.55
```

It writes to `~/S4-backup/<date>/`:

| File | What |
|---|---|
| `partitions.txt` | Partition table as text, mounts, `autoboot.txt`, OS version |
| `partition-table.hex` | The raw MBR and EBR sectors (`LBA hex` per line) |
| `mmcblk0p1.img.gz` … `p7` | `/persistent`, boot A and B, root A and B, `/factory` |
| `mmcblk0boot0/1.img.gz` | The eMMC's two boot areas (empty on the S-4, kept for completeness) |
| `data.tar` | Every file on `/data`: projects, samples, settings |
| `SHA256SUMS`, `backup.log` | The S-4's own checksums and what matched |

Partitions mounted read-write (`/`, `/persistent`, `/factory`) can change while being read. The log says so when a checksum differs; such a copy is still usable.

**First full backup:** 2026-11-30, in `C:\Users\a\S4-backup\2026-11-30` (outside the repository; never commit it).

Day to day, projects are covered by:
- the USB-stick auto-backup;
- s4tools on the PC, which can read projects in USB storage mode;
- `data.tar` from the backup script.

## Rules for anything new on the S-4

- Add files; don't edit stock files. Where a stock file must change, save the original next to it (as the Launcher does with `msd.factory`).
- Every service gets an off file in `/persistent`, an `uninstall.sh`, and a number after `S25`. It must skip itself when `S4-recovery` runs or `ctrl-button-check` succeeds.
- Don't touch `autoboot.txt`, `config.txt`, the boot partitions or the partition table.
- Keep memory small: write recordings to files and analyse them on the PC, and never hold audio as per-sample Python lists (32 bytes a sample).
- Never write `/data` while it is in USB storage mode.
- `sync` after writing to `/` or `/persistent`, since the S-4 is often switched off at the power switch.
- Test in `/tmp` (RAM) first, with small files. A mistake there disappears at the next reboot.
- Keep RAM use small. The S-4 has about 900 MB and no swap. A RAM disk filled with a copy of `PROJECTS` (2.2 GB here) froze SSH for minutes on 2026-11-30.
- Ship it as a Launcher package (`app.sh` with a header; see the Launcher's `docs/app-format.md`), so the Launcher lists it and can remove it. Undo every change outside the app folder in `uninstall:`.
