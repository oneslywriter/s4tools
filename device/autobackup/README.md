# Auto-backup to a USB stick

A small service for the S-4 itself. **Plug in a USB stick that has a folder named `S4-BACKUP` at its root, and the S-4 copies its projects onto it in the background.**

- **What:** `PROJECTS` and `settings.json`. To include `SAMPLES` as well, put a line `samples` in `S4-BACKUP/options.txt`.
- **Only what changed:** it uses rsync, so a second backup copies only new and changed files.
- **Old versions are kept.** A file that a backup replaces moves to `S4-BACKUP/REPLACED/<n>/`, where `<n>` is the backup's number. The S-4 has no clock, so backups are numbered, not dated.
- **Nothing is deleted on the stick**, even when a project is deleted on the S-4.
- **Log:** `S4-BACKUP/backup.log` on the stick says what each backup did. `/tmp/s4-autobackup.log` on the S-4 says when it ran.
- **It runs once per plug-in**, at the lowest CPU priority. Plug the stick in again for another backup.
- A stick without `S4-BACKUP` is left alone. The S-4 still offers its samples as `03_USB_DRIVE`, as always.
- **exFAT and NTFS sticks** work as well as FAT32: the service loads those drivers, which the S-4 doesn't do by itself.

## Plugging a stick into the S-4

The S-4 has one USB-C port. A stick needs a USB-C OTG adapter (or a USB-C stick), and while it's in, the computer isn't connected. A powered USB-C hub can take a stick and other devices together. The port's host mode is the stock `dr_mode=otg` setting; nothing has to be switched.

## Install, turn off, remove

The folder is a Launcher package (`app.sh`): id `s4-autobackup`, type `library`, since it has no screen. The Launcher lists it under **Options › Installed libraries** and **Options › Boot services**. `install.sh` runs `launcher-pkg install` when the Launcher is there, and otherwise installs into `/opt/s4tools/autobackup`.

```powershell
scp -r device/autobackup root@192.168.1.55:/tmp/
```

```powershell
ssh root@192.168.1.55 "sh /tmp/autobackup/install.sh"
```

- **Off without removing:** create `/persistent/s4-autobackup.off`, then reboot.
- **Remove:** Launcher › Options › Installed libraries, or `/opt/launcher/bin/launcher-pkg remove s4-autobackup` (`sh /opt/s4tools/autobackup/uninstall.sh` without the Launcher).
- **Testing it:** point it at a small folder with `S4AB_DATA`. Never mount a RAM disk as a stand-in stick for the real `/data`: `PROJECTS` alone can be bigger than the S-4's RAM.

An S-4 OS update removes it, like everything on the root filesystem.

## Restoring

Copy a project folder from `S4-BACKUP/PROJECTS` (or an older version from `REPLACED/<n>/`) back into `PROJECTS` on the S-4. Use USB storage mode, or SFTP over Wi-Fi.
