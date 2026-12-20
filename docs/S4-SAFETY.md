# Keeping the S-4 safe

What could break, what is backed up, and how to get back to a working S-4. Details of the device are in [S4-DEVICE-MAP.md](S4-DEVICE-MAP.md).

## The short version

- **The services s4tools installs on the S-4 are added files, with an uninstall script and an off switch.** None of them touches the boot partitions, `autoboot.txt` or the app. On `/data` s4tools only adds files: plugins, test projects and the experimental-mode file; deleting them is the undo ([below](#what-s4tools-has-changed-on-this-s-4)).
- **Every one of those services starts after the S-4's recovery check**, and skips itself when CTRL is held at power-on. So recovery mode can't be blocked by them.
- **A full copy of the eMMC is on the PC** (see [Backups](#backups)). Keep it private: it holds the Wi-Fi password, Torso's update key and the S-4's SSH host keys.
- **Keep the official OS zip on the PC.** With it, CTRL-at-power-on recovery can reinstall the S-4 OS even when the installed system is broken.
- **On Wi-Fi, root password login is open to anyone on that network.** Use a key and turn password login off ([SSH and Wi-Fi](#ssh-and-wi-fi)).

## SSH and Wi-Fi

The tools in `device/` work over SSH, as root. The S-4's own `sshd` allows root login with a password (`PermitRootLogin yes`), and every S-4 announces itself on the network as `buildroot.local` ([S4-DEVICE-MAP.md](S4-DEVICE-MAP.md#11-network), §11). That password comes with the OS image (an update puts it back), so it is most likely the same on every S-4. So an S-4 on Wi-Fi is open to anyone on that network who knows it, and root can read, change or delete everything on it. Join only networks you trust, and switch to a key. In the commands, `S4_IP` stands for the S-4's address on your network.

1. Make a key on the computer if you have none (`ssh-keygen -t ed25519`), and add its public half to `/persistent/authorized_keys`. At every boot `S21init` copies that file over `/root/.ssh/authorized_keys`, and `/persistent` survives OS updates ([§2 of the map](S4-DEVICE-MAP.md#2-getting-in)).

   ```powershell
   scp $HOME/.ssh/id_ed25519.pub root@S4_IP:/tmp/key.pub
   ```

   ```powershell
   ssh root@S4_IP "cat /tmp/key.pub >> /persistent/authorized_keys && mkdir -p /root/.ssh && cp /persistent/authorized_keys /root/.ssh/authorized_keys && sync"
   ```

2. Check that `ssh root@S4_IP` now logs in without asking for the password.
3. Turn root password login off and restart `sshd`. The original is saved as `sshd_config.factory` first, and `sshd -t` checks the changed file before the restart:

   ```powershell
   ssh root@S4_IP "[ -e /etc/ssh/sshd_config.factory ] || cp /etc/ssh/sshd_config /etc/ssh/sshd_config.factory; sed -i 's/^PermitRootLogin yes/PermitRootLogin prohibit-password/' /etc/ssh/sshd_config && sync && /usr/sbin/sshd -t && /etc/init.d/S50sshd restart"
   ```

   Then `ssh -o PubkeyAuthentication=no root@S4_IP` should be refused. This step hasn't been tried on this S-4 yet. If `sshd -t` reports an error, or to undo the step, copy `sshd_config.factory` back over `sshd_config`, `sync` and restart `sshd`.

`/etc` is on the root filesystem, so an OS update brings back the stock `sshd_config` with password login: do step 3 again after one. The key in `/persistent` stays. Until step 3 is done, give root a strong password with `passwd` (an update puts the stock one back too).

## What s4tools has changed on this S-4

| What | Files | Off switch (then reboot) | Remove |
|---|---|---|---|
| SSH key | `/root/.ssh/authorized_keys`, `/persistent/authorized_keys` | delete the key line | – |
| MIDI feedback, the MIDI bridge (`device/midi-bridge`), Launcher package `s4-midi-bridge` | `/opt/launcher/apps/s4-midi-bridge/`, `/bin/amidi`, `/etc/init.d/S29midi-bridge`; `/opt/launcher/data/s4-midi-bridge/routing.conf` once an audio routing is applied, and while one is set, the helper process `s4-routing.py`, a JACK client without audio ports (untested on the S-4) | `/persistent/s4-midi-bridge.off`; `/persistent/s4-routing.off` for audio routing only (read every 2 s, no reboot) | Launcher › Options › Installed libraries, or `/opt/launcher/bin/launcher-pkg remove s4-midi-bridge`. It puts back the S-4 app's own audio connections |
| Threshold REC on the S-4 (`device/thresh`), Launcher package `s4-thresh`; not on this S-4 yet | `/opt/launcher/apps/s4-thresh/`; while armed, the JACK client `s4-thresh` with the target track's input through it | `/persistent/s4-thresh.off` (read at each arm, no reboot) | Launcher › Options › Installed libraries, or `/opt/launcher/bin/launcher-pkg remove s4-thresh` |
| USB-stick auto-backup (`device/autobackup`), Launcher package `s4-autobackup` | `/opt/launcher/apps/s4-autobackup/`, `/etc/init.d/S35s4-autobackup` | `/persistent/s4-autobackup.off` | Launcher › Options › Installed libraries, or `/opt/launcher/bin/launcher-pkg remove s4-autobackup` |
| The Launcher (third-party: [its project](https://github.com/desolationjones/s4launcher)) | `/opt/launcher/`, its own `S30s4`, `S29zaudio-routing` | – | `/opt/launcher/uninstall.sh` (Launcher > Options > Restore factory boot) |

All of these live on the root filesystem. **An S-4 OS update removes them all**, apart from the SSH key in `/persistent` and the off-switch files.

On `/data` there is more. An OS update keeps these; deleting them is the undo.

| What | Files | Remove |
|---|---|---|
| Experimental mode (s4tools' Plugins view writes it; on here since 2026-12-05) | `/data/__torso_experimental_mode__` | delete it, then restart the S-4. USER plugins, MODES and BLEND stop working |
| The plugin pack (the test plugins were taken off on 2026-12-19) | `/data/PLUGINS/S4T_*.torsoplugin/` | delete the folders |
| Test projects: the nine from [device/user-plugins](../device/user-plugins/README.md#test-plugins-and-projects) (copied 2026-12-05), S4T THRESH and THRESH4 ([device/thresh](../device/thresh/README.md)), S4T TIMING, and the S4T TEST, CAL and VERIFY projects from the earlier hardware tests ([S4-TODO.md](../S4-TODO.md), [VERIFY.md](../VERIFY.md)) | every `/data/PROJECTS/S4T *.s4project` | delete them |

Which of the older test projects are still on the S-4 isn't recorded. S4T CAL4 and THRESH4 were, on 2026-12-06. Drum machine mode (`/data/__torso_drum_machine_mode__`) isn't listed: it was tried on 2026-12-07 and put back ([S4-TODO.md](../S4-TODO.md)).

The panel shim lives in `/tmp` and leaves nothing behind. The stick test makes one empty folder in `/data/PROJECTS` (`STICKTEST.s4project` by default) and mounts the stick's copy on it. `stick-test.sh down` unmounts it and removes the folder only if it is empty: if the app wrote files into it on the S-4's own drive, `down` says so and leaves them. After a restart without `down`, the empty folder stays until `down` is run or it is deleted. On this unit `down` ran on 2026-12-05 and left nothing.

How each one avoids trouble:

- **MIDI feedback** (the MIDI bridge) only takes over the app's MIDI ports while it runs. `/bin/amidi` hands the app the real ports as soon as the bridge isn't running (it checks the process, not just a pid file). If the bridge dies, the app's next restart (`echo s4_app > /tmp/s4_service`) or a reboot gives the app its normal MIDI back. It reads the app's memory, never writes it. From USB it keeps the two CCs s4tools arms threshold REC and sets audio routing with (channel 14, CC 3 and 9) and passes everything else.
- **Audio routing in MIDI feedback** (untested on the S-4) touches only the connections of the USB channels s4tools gave it; every other connection stays as the S-4 app makes it. Its helper, `s4-routing.py`, has no audio ports and no process callback, so JACK keeps it out of the audio cycle, and it runs in its own process at normal priority, only while a routing is set. It applies nothing while the Launcher's own Audio Routing service runs; when it finds that service, it puts the channels it set back as the S-4 app connects them, once. When another program keeps changing the same connections (more than 300 changes in 10 s), it backs off for 5 s. The off file (`/persistent/s4-routing.off`) and removing MIDI feedback put back the S-4 app's own connections, and a restart starts JACK afresh with them. Audio routing is ported from Audio Routing in [s4launcher](https://github.com/desolationjones/s4launcher) by desolationjones (MIT License).
- **Threshold REC on the S-4** has no boot script and runs only while armed: MIDI feedback starts it for one take and stops it with SIGTERM (SIGKILL if it is still there 10 s later). It then puts the track's input back and sends REC to end a take it started. MIDI feedback stops it that way when s4tools stops it, when s4tools goes quiet for 90 s, when the USB connection goes, after a 10-minute take, and when MIDI feedback itself stops; if MIDI feedback is killed, a parent-death signal stops it. When the S-4 app restarts it is killed at once, and nothing is put back or ended: the track's ports and the take went with the old app, and the new app connects its own inputs. If it dies without cleaning up while the app still runs, MIDI feedback ends the take and reconnects the input; if it can't reconnect it, its log (`/tmp/s4-midi-bridge.log`) gives the `jack_connect` line that does. If both die hard, the track's input stays disconnected until that line is run or the S-4 restarts (reloading the project should also do it: not tried). Untested on the S-4.
- **The auto-backup** only writes to sticks that have an `S4-BACKUP` folder. It never deletes on the stick, and it only reads `/data`.
- **MIDI feedback and the auto-backup start after `S25recovery`** (S29 and S35) and do nothing in recovery mode or with CTRL held. Threshold REC on the S-4 and the audio routing helper have no boot script: only MIDI feedback starts them.

## Getting back to a working S-4

From the gentlest to the most drastic:

0. **SSH times out but ping answers:** the S-4 is out of memory (907 MB, no swap; the app uses about half). On 2026-12-06 a test tool holding about 200 MB did this: SSH stopped answering for almost 2 hours, and the kernel killed the app three times (S4-service restarts it). Once the tool was killed it recovered by itself, except `alsa_out` (USB audio to a computer), which had quit. Switching the S-4 off and on fixes all of it. Only `/tmp` and unsaved work are lost.
1. **A service misbehaves:** create its off file in `/persistent` over SSH or with the Launcher's Terminal app (USB storage mode shows only `/data`), then reboot. Or run its `uninstall.sh`. A track that hears no input after threshold REC on the S-4 stopped badly gets it back with the `jack_connect` line in `/tmp/s4-midi-bridge.log`, or when the S-4 is switched off and on (reloading the project should also do it: not tried). A USB channel with the wrong audio after MIDI feedback's audio routing (untested on the S-4) gets its factory connection back with `/persistent/s4-routing.off` (within 2 s, no reboot, also after its helper has died), by removing MIDI feedback, or by switching the S-4 off and on with that off file in place.
2. **The app won't start, SSH still works:** `ls /etc/init.d`, check `/var/log/messages`, and remove what was added. The stock `S30s4` is saved as `/opt/launcher/S30s4.factory`.
3. **The S-4 boots to a broken state and SSH doesn't work: CTRL recovery.**
   1. Hold **CTRL** while switching on ([Torso's steps](https://docs.torsoelectronics.com/s4/system-management/recovery-mode/)).
   2. `S25recovery` runs `S4-recovery`, which puts the S-4 in USB storage mode.
   3. Copy the official `S-4-OS-*.zip` onto the drive, then eject it.
   4. It installs the zip into the other slot, then tries it.

   This works as long as the kernel and the root filesystem up to `S25recovery` are intact. Nothing s4tools adds runs before it.

   The zip comes from Torso's [S-4 support page](https://torsoelectronics.com/support/s4), which links the current one (now `https://downloads.torsoelectronics.com/s-4/images/S-4-OS-latest.zip`). **Keep a copy on the PC.** `/data` and `/persistent` are kept.
4. **The other slot:** slot A (`p2` + `p5`) holds an older stock S-4 OS (no Launcher, no s4tools). `rebootp '0 tryboot'` gives it a trial boot. **Once slot A gets as far as `S21init`, it most likely stays the default:** on slot B, `verify-update` in `S21init` makes a slot that came up from a trial boot permanent (§5 of the map), and slot A's OS probably does the same (its scripts weren't read). `S21init` runs early, before recovery mode, the app and SSH (§6 of the map). So if slot A's app or SSH then fails, slot A is most likely the default already, and switching off and on brings it up again. Switching off and on returns to slot B only if slot A stops before `verify-update`, for example when its kernel doesn't start. There are two likely ways back to B, and neither is checked: another trial boot, this time from A, which needs SSH to work on slot A; or CTRL recovery (step 3), if slot A's OS has the same recovery mode, which would install the zip into B without the Launcher and s4tools. If neither works, step 5 is what's left. Don't try it casually.

   **Caution:** the older app may not read projects saved by OS 2.2.0 (project format v14). Slot A's version isn't recorded. A 1.x OS expects the 1.x `/data` (an ext4 partition holding `usbdisk.img`, §7 of the map), and what it does with the FAT32 one isn't known. Back up `/data` first; it is backed up already.
5. **Nothing boots: reflash the eMMC from the PC.** The S-4 is a Raspberry Pi CM4.

   The rough steps:
   - put the CM4 in USB boot mode (`nRPIBOOT` pulled low; on the S-4 that means opening it, and the pin's location is not known yet);
   - run Raspberry Pi's `rpiboot` so the eMMC shows up on the PC as a drive;
   - write the images from the backup back with `dd`, including the partition table from `partition-table.hex`.

   This is the last resort and has **not been tried** on an S-4. Torso support is the other route.

## Backups

`device/backup/s4-backup.sh` copies the whole eMMC to the PC over SSH and checks each piece. It changes nothing on the S-4. Run it from Git Bash, with the S-4's address in place of `S4_IP`:

```powershell
sh device/backup/s4-backup.sh root@S4_IP
```

It writes to `~/S4-backup/<date>/`:

| File | What |
|---|---|
| `partitions.txt` | Partition table as text, mounts, `autoboot.txt`, OS version |
| `partition-table.hex` | The raw MBR and EBR sectors (`LBA hex` per line) |
| `mmcblk0p1.img.gz` … `p7` | `/persistent`, boot A and B, root A and B, `/factory` |
| `mmcblk0boot0/1.img.gz` | The eMMC's two boot areas (empty on the S-4, kept for completeness) |
| `rootfs-files.tar.gz` | The files of the running root filesystem, which a mounted partition's image can't copy consistently |
| `data.tar` | Every file on `/data`: projects, samples, settings |
| `SHA256SUMS`, `backup.log` | The S-4's own checksums and what matched |

Partitions mounted read-write (`/`, `/persistent`, `/factory`) can change while being read. The log says so when a checksum differs; such a copy is still usable.

**The backup holds secrets.** `mmcblk0p1` (`/persistent`) has the Wi-Fi password in `wpa_supplicant.conf`. The root filesystem images and `rootfs-files.tar.gz` have Torso's update key (`/etc/update.key`), the S-4's SSH host keys and the root password's hash. Keep the backup private: don't upload it, share it or attach it to an issue. `data.tar` alone holds only projects, samples and settings.

**First full backup:** 2026-11-30, in `~/S4-backup/2026-11-30` on the PC (outside the repository; never commit it).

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
