# Projects on a USB stick

The idea: keep S-4 projects on a stick, so the S-4's 4.1 GB `/data` (88 % full on 2026-12-05) stops being the limit, and have them show up in the S-4's own project list.

## What we know

- The app lists `/data/PROJECTS` and has no other project path. A folder mounted inside `PROJECTS` looks like any other project to it.
- `mount --bind /mnt/sda1/<folder>/X.s4project /data/PROJECTS/X.s4project` works (tried 2026-12-05 with a copy of S4T TIMING called STICKTEST; nothing written by the app yet). Underneath the mount, the folder on `/data` stays empty.
- **The stick blocks the computer.** The S-4 has one USB-C port: while a stick is in it, there is no USB MIDI, USB audio or storage mode. MIDI over the TRS jacks still works.
- **Saving.** A normal save writes into the project's folder (inferred from the app's strings: "Saving project to {}"). That should work on the stick.
- **DISC recordings may not.** They are recorded into `/data/PROJECTS/.tmp/disc_recording` and then moved into the project. For a project on the stick that move crosses filesystems, which a plain rename can't do ("Error in fs::rename", "Failed to rename file {} to {}"). If the app doesn't copy instead, the take could fail or be left in `.tmp`.
- **Storage mode is the hazard.** `msd` unmounts `/data` without checking that it worked, then hands the partition to the computer. Anything mounted under `/data` makes that unmount fail, and the computer and the S-4 would both write to one FAT32 drive. Storage mode can't start while the stick is in (the port is a host then), but a permanent setup must unmount everything before `msd` runs and should guard `msd` too.

## The test kit

- `watch.py`: logs what happens to files under some folders (inotify through ctypes; it only reads). `OPEN-DIR /data/PROJECTS` shows the app reading its project list, `MOVED-FROM`/`MOVED-TO` pairs show renames, `WRITE` a file written and closed.
- `stick-test.sh up|down|status [STICK_PROJECT]`: mounts one project folder from the stick into `PROJECTS` and starts `watch.py`; `down` unmounts it, removes the empty folder, and prints the file log and the app's log since `up`. It refuses anything not on `/mnt/sd*` and never copies or deletes project files.

Tried up and down on 2026-12-05: nothing left mounted, no folder left behind.

### Running the test

The stick copy is already there: `/mnt/sda1/S4-STICK-TEST/STICKTEST.s4project` (on the SanDisk stick).

```powershell
scp -r device/stick-projects root@192.168.1.55:/tmp/
```

```powershell
ssh root@192.168.1.55 "sh /tmp/stick-projects/stick-test.sh up"
```

On the S-4: open the project list, load **STICKTEST**, change a knob, save. Then record a short DISC clip on a track and save again. Load another project, then:

```powershell
ssh root@192.168.1.55 "sh /tmp/stick-projects/stick-test.sh down"
```

Leave the stick in until `down` has run.

## Ways to build it, once the test has run

1. **Stick projects in the list (the aim).** When a stick with an `S4-PROJECTS` folder goes in, each project in it is mounted into `PROJECTS`; when it comes out, they're unmounted first. New projects are still made on `/data`; a "move to stick" step moves one over. Needs the save and DISC-recording test to pass, and a guard for `msd`.
2. **The whole `PROJECTS` folder on the stick.** At boot, if the stick is in, mount its `S4-PROJECTS` over `/data/PROJECTS` (with its own `.tmp`, so every rename stays on one drive). The S-4 then sees only the stick's projects; without the stick, its own. Simplest and safest with the app's save; not a combined list.
3. **One combined folder** with mergerfs (a FUSE union; the kernel has the FUSE module). New projects go where there's room. Needs a downloaded binary, and every project read and write, recording included, goes through it.

Packaging would follow [autobackup](../autobackup/README.md): a Launcher package with an mdev hook, the exFAT and NTFS drivers loaded, an off switch in `/persistent`.
