# Auto-backup to a USB stick

A small service for the S-4 itself. **Plug in a USB stick that has a folder named `S4-BACKUP` at its root, and the S-4 copies its projects onto it in the background.**

- **What:** `PROJECTS` and `settings.json`. To include `SAMPLES` as well, put a line `samples` in `S4-BACKUP/options.txt`.
- **Only what changed:** it uses rsync, so a second backup copies only new and changed files.
- **Old versions are kept.** A file that a backup replaces moves to `S4-BACKUP/REPLACED/<n>/`, where `<n>` is the backup's number. The S-4 has no clock, so backups are numbered, not dated.
- **Nothing is deleted on the stick**, even when a project is deleted on the S-4.
- **Log:** `S4-BACKUP/backup.log` on the stick says what each backup did. `/tmp/s4-autobackup.log` on the S-4 says when it ran and when it finished ([below](#knowing-when-it-has-finished)).
- **It runs once per plug-in**, at the lowest CPU priority. Plug the stick in again for another backup.
- A stick without `S4-BACKUP` is left alone. The S-4 still offers its samples as `03_USB_DRIVE`, as always.
- **exFAT and NTFS sticks** work as well as FAT32: the service loads those drivers, which the S-4 doesn't do by itself.
- **A stick ready for it:** Build's **Project › USB stick for the S-4…** in s4tools makes the `S4-BACKUP` folder, with `samples` in `options.txt` if wanted.

**Unofficial and unsupported.** Torso doesn't make or support it. It runs as root and adds a service to the S-4's system, so use it at your own risk.

## Plugging a stick into the S-4

The S-4 has one USB-C port. A stick needs a USB-C OTG adapter (or a USB-C stick), and while it's in, the computer isn't connected. A powered USB-C hub can take a stick and other devices together. The port's host mode is the stock `dr_mode=otg` setting; nothing has to be switched.

## Knowing when it has finished

The S-4 shows nothing while a backup runs. The backup script in version 1.0.0 was tested on the S-4 only with a stand-in stick in RAM, so how long a real stick takes isn't known. Version 1.0.1 (how backups are numbered, the `finished: done` and `finished: FAILED` lines, `settings.json` copied with rsync) has not run on the S-4 yet. The first backup to a stick copies all of `PROJECTS` (2.2 GB on this unit, 2026-11-30); later ones copy only what changed.

- **Finished:** `/tmp/s4-autobackup.log` on the S-4 says `backup <n> finished: done` (read it over SSH). By then everything is written to the stick, and it can be pulled.
- **Failed:** it says `backup <n> finished: FAILED` instead, with rsync's exit code. The backup is incomplete, for example because the stick is full. What was copied is written to the stick, and it can be pulled; `backup.log` there has rsync's errors. `FAILED (rsync not run)` means `backup.log` on the stick couldn't be opened (a read-only or full stick), so nothing was copied.
- **On the stick:** `backup.log` ends each backup with `=== backup <n> done`, or `FAILED` and rsync's exit code. A backup with neither line was cut short: plug the stick in again.
- **Pulling the stick earlier** leaves an incomplete backup, and can damage the stick's file system.
- **Don't save a project while a backup runs.** A project saved during a backup can be copied half old, half new (inferred, not seen). The next backup copies the files that changed.

## Install, turn off, remove

It is a Launcher package, so it needs the Launcher on the S-4, a third-party loader: [its project](https://github.com/desolationjones/s4launcher) explains installing it. s4tools doesn't support the Launcher or take responsibility for it.

The package (`app.sh`): id `s4-autobackup`, type `library`, since it has no screen. The Launcher lists it under **Options › Installed libraries** and **Options › Boot services**. Copy the folder to the S-4 and run `install.sh` on it, which runs `launcher-pkg install`. In the commands, `S4_IP` stands for the S-4's address on your network.

```powershell
scp -r device/autobackup root@S4_IP:/tmp/
```

```powershell
ssh root@S4_IP "sh /tmp/autobackup/install.sh"
```

- **Off without removing:** create `/persistent/s4-autobackup.off`, then reboot.
- **CTRL at power-on:** holding CTRL at power-on starts Torso's recovery mode, which doesn't start it.
- **Remove:** Launcher › Options › Installed libraries, or `/opt/launcher/bin/launcher-pkg remove s4-autobackup`. An older copy installed without the Launcher is removed with `sh /opt/s4tools/autobackup/uninstall.sh`.
- **Testing it:** point it at a small folder with `S4AB_DATA`. Never mount a RAM disk as a stand-in stick for the real `/data`: `PROJECTS` alone can be bigger than the S-4's RAM.

An S-4 OS update removes it, like everything on the root filesystem.

## Restoring

Copy a project folder from `S4-BACKUP/PROJECTS` (or an older version from `REPLACED/<n>/`) back into `PROJECTS` on the S-4. Use USB storage mode, or SFTP over Wi-Fi.
