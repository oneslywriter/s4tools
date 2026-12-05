# USER plugins and the S-4's hidden devices

The S-4 app (OS 2.2.0) runs Pure Data patches as a **USER device in any slot**, once its experimental mode is on. It also has a CLAP host, not tried yet. The first one, **S4T TREMOLO**, ran on 2026-12-05: its two knobs work, and modulators drive them like any other device's knobs. None of this is documented by Torso. Everything here comes from the app's log, its strings, a trace of the files it looks up, and tries on the S-4.

## Experimental mode

An empty file **`/data/__torso_experimental_mode__`**, then restart the app (`echo s4_app > /tmp/s4_service`, or power-cycle). The log says "EXPERIMENTAL MODE ON". Delete the file and restart to turn it off. It's a plain file on the drive the computer sees in storage mode, so no SSH is needed.

What it turns on (seen on the S-4, 2026-12-05):

- **USER in every device slot,** with a browser of the plugins in `/data/PLUGINS`.
- **MODES in FILTER:** a modal resonator. It works, and it's still rough in places.
- **BLEND among the modulators.** It works.
- **A MIDI button on the RANDOM modulator** (`midi_trig`, stored in every WAVE and RANDOM save). It probably restarts the modulator on a MIDI note; not measured.
- Nothing new in Settings. Debug mode (already there) shows the S-4's CPU and memory use, which helps with plugins.

**Outside experimental mode,** a project can still hold USER, MODES or BLEND. The app makes the device and loads its settings, but the track's audio has no such device, so the sound passes dry and the page stays blank. The log shows why, about 1,500 times a second: "0 field(s) found matching enum type User" (or Modes). Load a project without them, or turn the mode on.

After the app restarts, the log shows about 20 s of xruns, then none.

## Making a plugin

**The folder.** `/data/PLUGINS/<NAME>.torsoplugin/` holding `<NAME>.pd` (a Pd patch) or `<NAME>.clap`. **The main file must have the folder's name.** On load, the app looks for `<NAME>.clap`, then `<NAME>.pd`, and nothing else. `metadata.json`'s `main_plugin_file` isn't used for this. The test plugin keeps a `metadata.json` with `name`, `creator`, `description` and `main_plugin_file`; where the app shows those is not known yet.

**In a project,** the slot stores `"user": {"plugin_path": ..., "param1": {"value", "mode"}, ...}`. `plugin_path` must name the folder: `/data/PLUGINS/<NAME>.torsoplugin` or `/tmp/S-4/browser/PLUGINS/USER/<NAME>.torsoplugin`. A path to the `.pd` itself, or the bare folder name, is "Plugin not found".

**Sound.** `adc~ 1 2` is the slot's stereo input, `dac~ 1 2` its output.

**Knobs.** The patch declares each control when it loads, as lists sent to `_torso_param`: `list <Label> <field> <value>`.

- The first message with a new label creates the control ("Created parameter: Rate" in the log).
- **`index`** puts it on a knob, **counting from 0**: index 0 is knob 1, up to 15 (16 controls). The log says "Bound control index 0 ('param1')".
- The app also takes `min`, `max`, `default`, `step`, `curve` and `value` (numbers), `unit` (text, for example `Hz`) and `states` (a list, probably for a stepped choice). Only index, min, max, default and unit have been tried.
- A message that starts with the label itself (no `list`) is ignored.
- **When a knob turns,** the app sends its value to a receiver named after the label (`r Rate`), already scaled to min-max.

Other things the app sends to the patch: `_torso_track`, the track number as a symbol, at load. Its strings also name `_torso_action` (8 actions: `index`, `value`, `default`, `states`), `_torso_array` (Pd arrays, saved with the project as `array_data`), `_torso_gui`, `_playhead` and `playing`. None of these are tried yet.

**The screen.** Without a picture of its own, the device shows the default `user.frag` shader (the triangles). The app looks for `.glsl` files next to a plugin, so a plugin can probably bring its own. The shader gets `param1`-`param16`, `amplitude`, `energy` and `time`.

**Pd's `print`** goes to the app's log as "Pd: …": `grep 'Pd:' /tmp/torso/latest/torso.log`.

**Reloading after a change.** Picking the same plugin again in a slot keeps the copy already loaded. Loading a project reads the patch fresh. So: copy the new patch, then load the project again, or copy it under a new folder name.

## Device numbers

Each slot's `selected` (from the app's type lists; the bold ones need experimental mode):

| Slot | 0 | 1 | 2 | 3 | 4 | 5 |
|---|---|---|---|---|---|---|
| MATERIAL | DISC | TAPE | POLY | **USER** | BYPASS | |
| GRANULAR | MOSAIC | **USER** | BYPASS | | | |
| FILTER | RING | **MODES** | **USER** | BYPASS | | |
| COLOR | DEFORM | **USER** | BYPASS | | | |
| SPACE | VAST | **USER** | BYPASS | | | |
| MODULATOR | WAVE | RANDOM | FOLLOW | **BLEND** | ADSR | **USER** |

Tried: USER in COLOR and SPACE (and picked from the menu in others), MODES, BLEND. A USER modulator (`UserModulatorProcessor`) and a USER material are not tried.

**MOSAIC's experimental values** (`experimental_pattern`, `_spray`, `_stretch`, `_accent`) are in the app's strings, but a project with them inside `mosaic` is rejected as a whole ("unknown_key"). The strings also name a `mosaic_experimental`; where it goes is not known yet.

## The test kit

- `S4T_TREMOLO.torsoplugin/`: a Pd tremolo. Knob 1 **Rate** (1-20 Hz), knob 2 **Depth** (0-1). It prints "s4tools tremolo loaded", the track number and every knob value to the log.
- `make_test_projects.py BASE OUT` writes two projects from a small base project (S4T TIMING):
  - **S4T PLUGIN:** the tremolo in COLOR on all four tracks (both `plugin_path` forms), with a sustained chord as the sample so the tremolo is heard.
  - **S4T HIDDEN:** T1's FILTER is MODES, T2's modulator 1 is BLEND, on the base project's click.

Both projects and the plugin are on the S-4 (copied 2026-12-05). Delete `/data/PLUGINS/S4T_TREMOLO.torsoplugin`, `/data/PROJECTS/S4T PLUGIN.s4project` and `/data/PROJECTS/S4T HIDDEN.s4project` to undo it.

```powershell
scp -r device/user-plugins/S4T_TREMOLO.torsoplugin root@192.168.1.55:/data/PLUGINS/
```

```powershell
ssh root@192.168.1.55 "grep -E 'Pd:|PureData|Plugin|parameter|Bound control' /tmp/torso/latest/torso.log | tail -40"
```

## What it could become

- **Build:** USER in each slot with a plugin picker and its knobs, the plugin copied into the export, and an "experimental" switch that also writes the mode file. MODES, BLEND and MIDI TRIG behind the same switch.
- **A library of Pd plugins** in this repo, each with its own picture: bitcrusher, comb, freeze/stutter, ring mod, a gate sequencer that keeps its pattern in `array_data`, synced to `_playhead`.
- **CLAP plugins** need an aarch64 toolchain (glibc, Buildroot 2025.08): for example `zig cc -target aarch64-linux-gnu.2.40`. Not set up on this computer.
