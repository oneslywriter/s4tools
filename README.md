# s4tools

Browser tools for the Torso S-4. **Use it at [slywriter.net/s4tools](https://slywriter.net/s4tools/)**, nothing to install.

Open the page in Chrome or Edge, plug the S-4 in over USB, and:

- **Live**: play the S-4 from your computer. Four lanes for the four tracks, a tile per device, knobs in an inspector. Teach it any MIDI controller with a right-click (**Learn**), and keep a control map per controller.
- **Record** the S-4's main out to WAV files, or start a take on a threshold or after a pre-click, on the computer or on the S-4.
- **Build**: make S-4 projects from your own samples. A Library to browse folders, 128 scene pads, lanes with tempo and key handling, effects, sends and modulators in the S-4's own units. Preview it in the browser or play it through the S-4 itself, then write the project straight onto the S-4's drive. Projects from the S-4 open back up for editing.

Drawn like the S-4's own screen, in Black or White (or System, to follow your computer) or six other colour themes, with the four tracks in the shapes of its track keys.

The [guide](docs/GUIDE.md) explains setup, each view, recording, building, and what to do when something goes wrong.

## Running your own copy

It is a static page with no build step. Web MIDI needs https or `localhost`, so serve the folder locally:

```bash
python -m http.server 8765
```

and open http://localhost:8765/. Any https host works too.

## The S-4 project format

[schema/S4-PROJECT.md](schema/S4-PROJECT.md) describes every field of an S-4 `project.json` (meaning, values, units, defaults, MIDI CC), and [schema/s4project.schema.json](schema/s4project.schema.json) has the same as a JSON Schema. Both come from `tools/make_schema.py`. [schema/S4-CC.md](schema/S4-CC.md) lists what every MIDI CC sets on the S-4 across 0-127, measured on the hardware, and [schema/s4cc.json](schema/s4cc.json) has all 128 values of each (from `tools/make_ccref.js`). To check a project:

```bash
python tools/check_schema.py "PROJECTS/MY SONG.s4project/project.json"
```

**A deleted clip that keeps coming back?** Deleting a track's sample on the S-4 can leave its audio file in the project, and the S-4 loads it again next time. `tools/s4doctor.py` finds those files in a project or a whole PROJECTS folder (the S-4 in USB storage mode). Double-clicked (or run without a path) it finds the S-4 by itself and asks before moving anything to a folder on your desktop. With `--move-to` it moves them out of the project into a folder you name; it never deletes anything:

```bash
python tools/s4doctor.py "D:/PROJECTS" --move-to "C:/s4-moved"
```

## Inside the S-4

[docs/S4-DEVICE-MAP.md](docs/S4-DEVICE-MAP.md) maps what runs inside the S-4 (a Raspberry Pi CM4 on Buildroot Linux): partitions, boot and updates, the services, the S-4 app, audio, MIDI, USB, the screen and panel, where user data lives, and the ways to run your own code on it. It was read over SSH and is the starting point for native ports.

[device/midi-bridge](device/midi-bridge/README.md) is a small service for the S-4 itself. It shares CC values between the S-4's USB and TRS MIDI ports, so a controller on the TRS jacks and Live in s4tools follow each other's changes.

[device/autobackup](device/autobackup/README.md) copies the S-4's projects to a USB stick in the background whenever one with an `S4-BACKUP` folder is plugged in. **Project > USB stick for the S-4** in Build gets a stick ready for it, or writes an S-4 USB installer (such as the Launcher's) onto a stick from its release zip.

[device/backup](device/backup/s4-backup.sh) copies the S-4's whole eMMC to the computer and checks it. [docs/S4-SAFETY.md](docs/S4-SAFETY.md) says what was changed on the S-4, how to undo each part, and how to recover a broken S-4. [docs/S4-INTEGRATION.md](docs/S4-INTEGRATION.md) collects ideas for what s4tools could do next with the device.

## Measurements

Units, modes, defaults and the export format were measured on an S-4: test projects with known material, recorded over its ten USB channels and analysed, plus readings from its screen. [VERIFY.md](VERIFY.md) lists the results and `tools/` holds the scripts (`tools/devserver.py` is a local server that also accepts their uploads). [S4-TODO.md](S4-TODO.md) tracks what is still open.

## Testing

`tools/selftest.js` runs through the whole app in the browser against a fake S-4, a fake MIDI controller and a generated audio input, and checks what goes out over MIDI, what lands in the project and what the screen shows, in every theme. It replaces the Build project, so run it in a browser profile without work in it. It imports `tools/uploads/S4T_VERIFY5.zip` (made by `tools/verify5_build.js`) and browses the folders `tools/devserver.py` serves under `/ext/`. Serve the folder with `tools/devserver.py`, open the page, and in the console:

```js
await (0, eval)(await (await fetch('/tools/selftest.js')).text())
```

## License

MIT, see [LICENSE](LICENSE). s4tools is independent and not affiliated with Torso Electronics.
