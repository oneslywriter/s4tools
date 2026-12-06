# USER plugins and the S-4's hidden devices

The S-4 app (OS 2.2.0) runs Pure Data patches as a **USER device in any slot**, once its experimental mode is on. It also has a CLAP host, not tried yet. The first one, **S4T TREMOLO**, ran on 2026-12-05: its knobs work, and modulators drive them like any other device's knobs. A probe plugin then mapped the rest of the format, and an effects pack followed (below). None of this is documented by Torso. Everything here comes from the app's log, its strings, a trace of the files it looks up, and tries on the S-4.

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
- **`min`, `max`, `default`, `unit`** (text, for example `Hz`): the knob's range, starting value and the unit the screen shows.
- **`step`** makes the knob move in steps (a Level with step 0.1 moved 0, 0.1, … 1).
- **`states`** (a list of names) makes a stepped choice: the screen shows the names, and the patch gets the position, 0 for the first.
- `curve` and `value` are accepted; what `curve` does on screen wasn't seen. **`modes`** is refused ("Invalid parameter field: modes"). A text `default` gives 0.
- A message that starts with the label itself (no `list`) is ignored.

**What the patch gets when a knob turns,** or a modulator moves it:

- **`r <Label>`:** one value, already scaled to min-max.
- **`r <Label>_values`:** two values, left and right. They differ when a modulator runs in stereo or split mode, so a stereo effect should read these: `[r Rate_values]` → `[unpack f f]`.
- **`r <Label>_mode`:** a symbol (empty so far). What it carries is not known yet.

**Actions** are the device page's buttons, declared the same way to `_torso_action` (fields `index`, `states`, `default`, `value`; up to 8). **Index 0 is the triangle button, index 1 the square button.** With `states OFF ON` the triangle toggles; the square sends a value when pressed. The value goes to `r <Label>`.

**Other receivers** (tried with the probe, 2026-12-05):

- `_torso_track`: the track number as a symbol, at load.
- `_playhead`: `playing 1` or `playing 0`, about 1,000 times a second. No position or tempo, so syncing to the S-4's clock is still open.
- `_torso_array`: `list <arrayname>` registers a Pd array ("Received array … of size N"); the symbol form doesn't. The save still had `"array_data": []`, so keeping a pattern in the project doesn't work yet.
- `_torso_gui`: the app reads it, but nothing tried was valid ("Invalid GUI data").
- **MIDI:** `[notein]` gets the notes on the track's channel (channels 1-4 for tracks 1-4) in MATERIAL and effect slots. A USER modulator got none.

Each device runs its own Pd instance, so two copies of a plugin don't share receivers.

**The screen.** Without a picture of its own, the device shows the default `user.frag` shader (the triangles). **A `<NAME>.glsl` in the plugin's folder replaces it.** The shader gets `uniform`s `resolution`, `amplitude`, `energy`, `time` and `param1`-`param16` (the knobs, apparently 0-1), with `in vec2 uv` (y is 1 at the top) and `out vec4 color`. `make_plugins.py` has five examples.

**In the save,** the slot's `user` holds `param1`-`param16` (`value` in the control's own units, and `mode`), `action1`-`action8` (`value`), `plugin_path` and `array_data`. A USER modulator's has `param1`-`param8` and `action1`-`action3`; it logged "No matching control found for index 0".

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

Tried: USER in MATERIAL, COLOR and SPACE (and picked from the menu in the others), MODES, BLEND. A USER material plays from MIDI notes. A USER modulator (`UserModulatorProcessor`) loads, but how it outputs a value is not known.

**MOSAIC's experimental values** (`experimental_pattern`, `_spray`, `_stretch`, `_accent`) are in the app's strings, but a project with them inside `mosaic` is rejected as a whole ("unknown_key"). The strings also name a `mosaic_experimental`; where it goes is not known yet.

## The effects pack

Written in Python with `pdpatch.py` (a small Pd patch builder) by **`make_plugins.py`**, which writes each `<NAME>.torsoplugin` folder: the patch, its picture and `metadata.json`. Every knob follows the S-4's stereo modulation per channel (`<Label>_values`).

| Plugin | Knobs (and buttons) |
|---|---|
| **S4T_TREMOLO** | 1 Rate 1-20 Hz, 2 Depth, 3 Shape SINE / TRI / SQUARE, 4 Phase (the right channel's offset). A MIDI note restarts the cycle. |
| **S4T_CRUSH** | 1 Bits 1-16, 2 Down (sample-rate divider 1-32), 3 Drive 0-24 dB (the level is compensated), 4 Mix. |
| **S4T_COMB** | A tuned comb resonator. 1 Note 24-84, 2 Feedback, 3 Damp, 4 Mix. MIDI notes on the track's channel set the note. |
| **S4T_FREEZE** | Repeats the last moment. 1 Length 20-1000 ms, 2 Decay, 3 Mix. The triangle button freezes; so does a held MIDI note. |
| **S4T_TAPE** | 1 Wow, 2 Flutter, 3 Drive (soft saturation), 4 Tone (700 Hz to 18 kHz), 5 Mix. |

**S4T_PROBE** tries the parts of the format listed above and prints everything it gets to the log.

**Testing offline: `pdtest.py`** runs a plugin on the S-4 through the app's own libpd (`/usr/lib/libpd-multi.so`), without touching the app. It declares the controls the way the app does, plays a chord, clicks or silence through the plugin, and prints peak, RMS and f~ (a brightness reading) per channel per half second. Pd errors fail it.

```powershell
scp -r device/user-plugins/pdtest.py device/user-plugins/S4T_CRUSH.torsoplugin root@192.168.1.55:/tmp/pdt/
```

```powershell
ssh root@192.168.1.55 "cd /tmp/pdt && python3 pdtest.py S4T_CRUSH.torsoplugin --set Down=8@0.5 --set Bits=3@1 --seconds 2"
```

`--set Label=L,R`, `--action Label=V` and `--note N` take `@T` for a time in seconds. `--input chord|clicks|silence`, `--silence-after S`.

All five passed on 2026-12-05: no Pd errors, levels close to dry at the defaults, and each knob moved the readings the way it should.

## The test kit

- `make_test_projects.py BASE OUT` writes four projects from a small base project (S4T TIMING):
  - **S4T PLUGIN:** the tremolo in COLOR on all four tracks (both `plugin_path` forms), with a sustained chord as the sample so the tremolo is heard.
  - **S4T HIDDEN:** T1's FILTER is MODES, T2's modulator 1 is BLEND, on the base project's click.
  - **S4T PROBE:** the probe as T1's MATERIAL, T2's COLOR and T3's modulator 1.
  - **S4T FX:** the effects pack on the chord: T1 TREMOLO, T2 CRUSH, T3 COMB, T4 TAPE (all in COLOR), and FREEZE in T4's SPACE.

The projects and the plugins are on the S-4 (copied 2026-12-05). To undo it, delete the `S4T_*.torsoplugin` folders in `/data/PLUGINS` and the `S4T PLUGIN`, `S4T HIDDEN`, `S4T PROBE` and `S4T FX` projects.

```powershell
scp -r device/user-plugins/S4T_TREMOLO.torsoplugin root@192.168.1.55:/data/PLUGINS/
```

```powershell
ssh root@192.168.1.55 "grep -E 'Pd:|PureData|Plugin|parameter|Bound control' /tmp/torso/latest/torso.log | tail -40"
```

## What it could become

- **Build:** USER in each slot with a plugin picker and its knobs, the plugin copied into the export, and an "experimental" switch that also writes the mode file. MODES, BLEND and MIDI TRIG behind the same switch.
- **More Pd plugins:** ring mod, a gate sequencer (once `array_data` saves and there's a clock to sync to), a USER material synth played from MIDI.
- **CLAP plugins** need an aarch64 toolchain (glibc, Buildroot 2025.08): for example `zig cc -target aarch64-linux-gnu.2.40`. Not set up on this computer.
