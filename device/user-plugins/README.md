# USER plugins and the S-4's hidden devices

The S-4 app (OS 2.2.0) has a plugin host built in, and a few devices it doesn't show. None of this is documented by Torso, and the device menus don't offer it ("the UI is not wired", as one owner who tried put it on Elektronauts). Everything here comes from the app's strings, its log and a trace of its file lookups, 2026-12-05.

## What the app has

- **A USER device in every slot** (MATERIAL, GRANULAR, FILTER, COLOR, SPACE) and **a USER modulator** (`UserProcessor`, `UserModulatorProcessor`).
- **Two plugin kinds:** CLAP (`.clap`, loaded with `dlopen` and `clap_entry`) and Pure Data patches (libpd, `libpd-multi.so`, one Pd instance per device). The app logs "Loading CLAP plugin {}" or "Loading PureData plugin {}".
- **Plugins live in `/data/PLUGINS`**, which the app shows as `/tmp/S-4/browser/PLUGINS/USER` in a "PATCH BROWSER". A plugin is a `.torsoplugin` with a `metadata.json`; the app reads a `main_plugin_file` from somewhere. Sound packs (`/data/SOUNDS/<pack>`) can carry plugins too: their info screen counts "{} PLUGINS".
- **16 parameters and 8 actions per USER device,** bound by index ("Bound control index {} ('{}')"). For CLAP the app reads each parameter's name, range and default.
- **The device's screen** is drawn by `user.vert` with a fragment shader; `user.frag` gets `param1`-`param16`, `amplitude`, `energy` and `time` as uniforms. The app also looks for `.glsl` files next to a plugin, so a plugin can probably bring its own picture.
- **In a project** (`project.json` v14) a USER device is stored as `"user": {"plugin_path": "...", "param1": {...}, ..., "param16", "action1"-"action8", "array_data"}` inside its slot; `array_data` is probably the Pd arrays.

Device numbers in each slot's `selected` (from the app's own type lists, in order):

| Slot | 0 | 1 | 2 | 3 | 4 | 5 |
|---|---|---|---|---|---|---|
| MATERIAL | DISC | TAPE | POLY | **USER** | BYPASS | |
| GRANULAR | MOSAIC | **USER** | BYPASS | | | |
| FILTER | RING | **MODES** | **USER** | BYPASS | | |
| COLOR | DEFORM | **USER** | BYPASS | | | |
| SPACE | VAST | **USER** | BYPASS | | | |
| MODULATOR | WAVE | RANDOM | FOLLOW | **BLEND** | ADSR | **USER** |

MODES (key `modes`, probably the modal resonator behind the `ModalResonator` pipe) and BLEND (key `blend`) are hidden devices. MOSAIC also has four hidden values: `experimental_pattern`, `experimental_spray`, `experimental_stretch` and `experimental_accent`.

## Experimental mode

At every start the app looks for two files (traced with a kprobe on `getname_flags`):

- `/data/__torso_experimental_mode__`: the log then says "EXPERIMENTAL MODE ON". Tried on 2026-12-05 (empty file, app restarted, file removed, app restarted). The startup log is otherwise the same, so what it changes is in the menus; one owner reports a "vanilla-ish filter" in place of RING (probably MODES).
- `/data/__torso_drum_machine_mode__`: loads `projects/drum_machine/DEFAULT_PROJECT.s4develop`, which isn't on this unit. Not tried.

Both are plain files on the drive a computer sees in storage mode, so a user can make or delete them without SSH.

## The test kit

- `S4T_TREMOLO.torsoplugin/`: a Pd tremolo (`main.pd`: `adc~` → `*~` by a 1-20 Hz `osc~` → `dac~`; `r param1` sets the rate). On load it prints "s4tools tremolo loaded", and it prints whatever arrives on `param1` and `_torso_track`.
- `make_test_projects.py`: writes two projects from a small base project (S4T TIMING), with its click sample on all four tracks:
  - **S4T PLUGIN**: COLOR is USER on every track, `param1` 0.25, with `plugin_path` written four ways: T1 `/data/PLUGINS/S4T_TREMOLO.torsoplugin`, T2 `/tmp/S-4/browser/PLUGINS/USER/S4T_TREMOLO.torsoplugin`, T3 `.../S4T_TREMOLO.torsoplugin/main.pd`, T4 the bare folder name. One load shows which form the app takes.
  - **S4T HIDDEN**: T1 FILTER is MODES, T2 MODULATOR 1 is BLEND, T3 MOSAIC has the four experimental values at 0.5.

Both projects and the plugin were copied onto the S-4 on 2026-12-05 (`/data/PROJECTS/S4T PLUGIN.s4project`, `/data/PROJECTS/S4T HIDDEN.s4project`, `/data/PLUGINS/S4T_TREMOLO.torsoplugin`). Delete those three folders to undo it.

### Running the test

1. On the S-4, load **S4T PLUGIN** and play. A track whose plugin loaded has a tremolo on the click; the COLOR page may show the USER device.
2. Then read the app's log:
   ```powershell
   ssh root@192.168.1.55 "grep -i -E 'plugin|pd:|metadata|clap|S4TOOLS|param|control' /tmp/torso/latest/torso.log | tail -40"
   ```
   It names what loaded and, if something failed, what it missed ("metadata.json missing required field '...'", "Plugin not found at ...").
3. Load **S4T HIDDEN** and look at T1's FILTER, T2's modulator 1 and T3's MOSAIC. Then try both projects again with experimental mode on: create the empty file `/data/__torso_experimental_mode__` and restart the app (`echo s4_app > /tmp/s4_service`, or power-cycle); delete the file to turn it off again.

If a plugin crashes the app, load another project after it restarts; the app doesn't reopen the last project by itself.

## What it could become

- Build gets a USER device in each slot: pick a plugin from `/data/PLUGINS` (or bundle one with the export), set its 16 parameters, and write the `user` block.
- A small library of Pd plugins in this repo (tremolo, bitcrusher, comb, freeze, a sequencer that fills `array_data`), each with its own `.glsl` picture.
- CLAP plugins need an aarch64 toolchain (glibc, Buildroot 2025.08): for example `zig cc -target aarch64-linux-gnu.2.40`. Not set up on this computer.
- Build could drop the experimental-mode file on export, for people who want MODES and BLEND.
