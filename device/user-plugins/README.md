# Making plugins for the S-4

How the Torso S-4 (OS 2.2.0) runs user plugins, for anyone making their own. None of it is documented by Torso: everything here comes from the app's log, its strings, a trace of the files it looks up, and tries on the S-4 in December 2026. **To install and use the s4tools plugin pack, see [plugins/README.md](../../plugins/README.md).**

In short: once its experimental mode is on, the S-4 app runs **Pure Data patches as a USER device in any slot**, the modulators included. A patch declares up to 16 knobs and 8 buttons, gets the slot's stereo audio, MIDI notes and spare CCs, and can draw its own picture with a shader. The app also runs CLAP plugins, but in OS 2.2.0 their knobs don't reach them ([below](#clap-plugins)). The first plugin, **S4T TREMOLO**, ran on 2026-12-05: its knobs worked, and modulators drove them like any other device's knobs. A probe plugin then mapped the rest of the format, and the pack in [plugins/](../../plugins/README.md) followed.

1. [Experimental mode](#experimental-mode)
2. [The format](#the-format)
3. [Device numbers](#device-numbers)
4. [The kit](#the-kit)
5. [How the pack is built](#how-the-pack-is-built)
6. [CPU and clicks](#cpu-and-clicks)
7. [CLAP plugins](#clap-plugins)
8. [Test plugins and projects](#test-plugins-and-projects)
9. [In s4tools, and what's next](#in-s4tools-and-whats-next)

## Experimental mode

An empty file **`/data/__torso_experimental_mode__`**, then restart the app (`echo s4_app > /tmp/s4_service`, or power-cycle). The log says "EXPERIMENTAL MODE ON". Delete the file and restart to turn it off. It's a plain file on the drive the computer sees in storage mode, so no SSH is needed.

What it turns on (seen on the S-4, 2026-12-05):

- **USER in every device slot,** with a PATCH BROWSER of the plugins in `/data/PLUGINS`.
  - **Picking.** In the log, every pick from it (2026-12-06) came after CTRL held and the slot's button pressed twice. That is the device-type menu: with CTRL held, the slot's button opens it at the slot's type, each further press moves down (wrapping), and letting go of CTRL picks the highlighted type (BACK doesn't cancel). USER in a slot with no plugin opens the PATCH BROWSER.
  - **Over SSH,** [device/panel-shim](../panel-shim/README.md) does all of it: `s4panel.py plugin color S4T_CRUSH`, or `s4panel.py plugin mod1 S4T_STEPS` for a modulator (MOD held and a shape button picks modulator 1-4; its triangle opens the MODULATION SOURCE menu, where USER opens the same browser).
  - Once a slot has a plugin, switching its device type away and back to USER brings the same plugin back.
  - **CLEAR + triangle unloads it** and lets the browser pick another (found by hand, 2026-12-06; the log shows only CLEAR held, then the next pick loading).
  - **A swap starts the new plugin like a fresh pick** (2026-12-16): S4T IRROOM with MIX and DECAY turned, swapped for S4T IRHALL with CLEAR + triangle, gave IRHALL every knob at its minimum, not IRROOM's values. (An earlier note here said the slot keeps its values across a swap, from the log's "Bound control" lines, which are no guide: see below.)
  - **CLEAR + turning a knob** sets it to the default the plugin declares.
- **MODES in FILTER:** a modal resonator. It works, and it's still rough in places.
- **BLEND among the modulators.** It works.
- **A MIDI button on the RANDOM modulator** (`midi_trig`, stored in every WAVE and RANDOM save). It probably restarts the modulator on a MIDI note; not measured.
- Nothing new in Settings. Debug mode (already there) shows the S-4's CPU and memory use, which helps with plugins.

**Outside experimental mode,** a project can still hold USER, MODES or BLEND. The app makes the device and loads its settings, but the track's audio has no such device, so the sound passes dry and the page stays blank. The log shows why, about 1,500 times a second: "0 field(s) found matching enum type User" (or Modes). Load a project without them, or turn the mode on.

After the app restarts, the log shows about 20 s of xruns, then none.

## The format

### The folder

`/data/PLUGINS/<NAME>.torsoplugin/` holding `<NAME>.pd` (a Pd patch) or `<NAME>.clap`. **The main file must have the folder's name.** On load, the app looks for `<NAME>.clap`, then `<NAME>.pd`, and nothing else; `metadata.json`'s `main_plugin_file` isn't used for this. The pack keeps a `metadata.json` with `name`, `creator`, `description` and `main_plugin_file`; where the app shows those is not known yet.

### In a project

The slot stores `"user": {"plugin_path": ..., "param1": {"value", "mode"}, ...}`. `plugin_path` must name the folder: `/data/PLUGINS/<NAME>.torsoplugin` or `/tmp/S-4/browser/PLUGINS/USER/<NAME>.torsoplugin`. A path to the `.pd` itself, or the bare folder name, is "Plugin not found".

### Sound

`adc~ 1 2` is the slot's stereo input, `dac~ 1 2` its output. Each device runs its own Pd instance, so two copies of a plugin don't share receivers.

### Knobs

The patch declares each control when it loads, as lists sent to `_torso_param`: `list <Label> <field> <value>`.

- The first message with a new label creates the control ("Created parameter: Rate" in the log).
- **`index`** puts it on a knob, **counting from 0**: index 0 is knob 1, up to 15 (16 controls). The log says "Bound control index 0 ('param1')".
- **`min`, `max`, `default`, `unit`** (text, for example `Hz`): the knob's range, starting value and the unit the screen shows.
- **`step`** makes the knob move in steps (a Level with step 0.1 moved 0, 0.1, … 1).
- **`states`** (a list of names) makes a stepped choice: the screen shows the names, and the patch gets the position, 0 for the first. **The names can't be numbers:** `states 0.5 1 2` is refused ("Invalid parameter states value"), so S4T FM says `x0.5 x1 x2`. Declare `states` without `min` and `max`, as S4T STEPS and DELAY do.
- **`curve`** k bends the knob: it gives (e^(k·x) - 1) / (e^k - 1) of the range at a position x from 0 to 1 (Level, 0 to 1 with curve 2, read 0.27 at the middle; measured over MIDI, 2026-12-07). `value` is accepted but doesn't set the knob. **`mode`** and **`modes`** are refused ("Invalid parameter field"). A text `default` gives 0.
- A message that starts with the label itself (no `list`) is ignored.

### Starting values

**A knob with no stored value starts at its minimum,** not at its `default`.

- **In a project** (2026-12-05): the probe got `Rate_values: 1 1` for a Rate declared with min 1 and default 6, and turning the knob moved it up from 1. In the first S4T FX project that left Depth and every Mix at 0, so all four tracks played dry. S4T LAB's stored knob arrived with its value, and a declared `value` changed nothing. So **a project should store every knob's value** ([In the save](#in-the-save)).
- **Picked from the browser** (2026-12-06), the same: after a restart, DRUM and two FMs picked fresh had every "Bound control" value 0, and the FMs, at Level 0, were silent on every channel. S4T PROBE, picked on T2, got its knob values once, 8 ms after it loaded (Rate 1, its minimum; Shape and Level 0), and not again when PLAY was pressed. After a restart the S-4 restored such a pick with every knob at 0, Octave (minimum -2) included.
- **Every way a pick starts, measured (2026-12-16),** with the convolution reverbs, whose log shows what arrives in their first 50 ms: a fresh pick from the PATCH BROWSER, the same pick saved untouched and loaded again after an app restart, and a swap all gave every knob its minimum, or 0 where the range crosses 0 (Level, -24 to +12 dB, came as 0). A save stores an untouched knob as 0 (Decay 0, although its minimum is 0.1), and loading brings it up to the minimum. No pick gave a knob its declared default.
- **The pack's way round it:** the S4T plugins hold the values that arrive in their first 50 ms. If each is at its minimum or 0 (a fresh pick, a pick saved untouched, a swap), they keep their own starting values instead; stored values (any one above its minimum and not 0) apply, a value at its declared default included, so a project that stores Mix 0 and every other knob at its default plays Mix 0. After that, values pass straight through (`FX` in `make_plugins.py`). The screen still shows the minimum until a knob is turned, and the first turn jumps to where the knob is. The cost: a project whose stored values are all at their minimum or 0 looks the same as a pick and is dropped too. Until 2026-12-16 a value at its default counted as a pick's too, so that Mix 0 project played the default Mix. The values can't tell that project from the next case, so the gate chose Build's: the other way round: a pick saved after only a CLEAR + turn (that knob at its default) with the rest untouched counts as stored, so its untouched knobs load at their minimum, as a partly turned pick's do (until 2026-12-16 it played the plugin's own starting values). S4T STEPS, a modulator, has done the same since 2026-12-19; before, it took a pick's values, Amount 0 included, and moved nothing.
- The log's "Bound control … value:" line is no guide to any of this: it shows stale or garbled numbers.

### MIDI CCs

**MIDI CCs move a USER device's knobs,** on the track's channel, with the same CC numbers as the slot's own device: **knob n is the slot's first CC + n - 1.** Measured on the S-4: MATERIAL (from CC 46), COLOR (from CC 94) and SPACE (from CC 110). The slots' first CCs are MATERIAL 46, GRANULAR 62, FILTER 78, COLOR 94 and SPACE 110, 16 apart, so all 16 knobs fit, except in SPACE: there knobs 11-16 would be CC 120-125, MIDI's channel-mode messages, so s4tools doesn't send them (Live, the hardware preview and Resend stop at knob 10; Build still stores all 16 in the project). **A USER modulator's knob k** in modulator slot n is CC 14 + (n - 1) × 8 + k - 1, as for the built-in modulators (measured for modulator 1). s4tools' Live drives plugin knobs as it drives the built-in devices.

**How a CC sets the value** (S4T PROBE on T2's COLOR, its log, 2026-12-07): CC 0-127 is spread straight over the knob's range, CC / 127 of the way from `min` to `max` (Rate, 1 to 20 Hz: CC 32 gave 5.787, CC 64 gave 10.575). **The value isn't rounded to the knob's `step` or `states`:** CC 64 on a choice of three gave 1.00787, not 1, and no CC value lands exactly on a middle state. An S-4 modulator on the knob most likely does the same (not measured). So a patch has to round a stepped knob itself before it picks with `[sel]` or reads a table; the pack's plugins all do (`FX._snap` in `make_plugins.py`), as below. A `curve` knob follows its curve (above).

**The screen shows a stepped value rounded down** (screenshots through [panel-shim](../panel-shim/README.md), OS 2.2.0, 2026-12-20). On a choice of twelve, CC 64 (5.54) and CC 69 (5.98) showed the sixth state (5) and CC 23 (1.99) the second (1); on a choice of four, CC 42 (0.99) showed the first (0). So a plugin that rounds to the nearest state plays the state above the screen's for the upper half of each step. The pack's plugins round a choice (`states`) down too, as `floor(value + 0.001)` clamped to the states: the 0.001 is for a value a hair under its state, and is less than the 1/127 of a state between two CCs, so every CC reads as the screen shows it. Their pictures do the same (`pick` in `pictures.py`), and so does the IR reverbs' Reverse (`s4t_conv_pd.c`). Until 2026-12-20 they all went to the nearest state. s4tools sends a choice's state as the CC at or just above it (`Math.ceil`, `U.toCC` in `js/user.js`): with `round`, state 2 of twelve went as CC 23, 1.99, which the screen showed as 1, and so did 49 of the states of choices of 2 to 16. A `step` knob (Bits, Note, Octave, Early...) shows no number, only its bar, and the bar is drawn at the value itself, not at a step (S4T CRUSH's Bits, 1-16 in steps of 1, measured from the bar's length, 2026-12-21: CC 64 drew 8.56, CC 8 1.95, CC 9 2.06). Turning the knob by hand moves it one whole step from wherever it is, without putting it on a step: after CC 64, turns gave 9.56, 10.57, 11.58. So the screen names no step to agree with, and the pack rounds a `step` knob to the nearest step, the one its bar is closest to; s4tools sends it on the nearest CC.

### What the patch gets when a knob turns

Or when a modulator moves it:

- **`r <Label>`:** one value, already scaled to min-max.
- **`r <Label>_values`:** two values, left and right. They differ when a modulator runs in stereo or split mode, so a stereo effect should read these: `[r Rate_values]` → `[unpack f f]`. In the pack, `FX.param` reads a knob this way and `FX.scalar` reads `r <Label>`, for a knob that is one setting for both sides (a choice, a tempo, a width). SYNTH, WAVE and FM, VERB's Size and Damp and CLOUD's Feedback use only the left value; DRUM and STEPS read `r <Label>` (the list is in [plugins/README.md](../../plugins/README.md#the-plugins)).
- **`r <Label>_mode`:** a symbol (empty so far). What it carries is not known yet.

### Buttons (actions)

The device page's buttons, declared the same way to `_torso_action` (fields `index`, `states`, `default`, `value`; up to 8). **Index 0 is the triangle button, index 1 the square button.** With `states OFF ON` the triangle toggles; the square sends a value when pressed. The value goes to `r <Label>`.

### Other receivers

Tried with the probe, 2026-12-05:

- `_torso_track`: the track number as a symbol, at load.
- `_playhead`: a list, `playing 1` or `playing 0`, about 1,000 times a second: `[r _playhead]` → `[list trim]` → `[route playing]` → `[change]`. No position or tempo.
- **No clock reaches a plugin** (S4T LAB, 2026-12-05). JACK feeds the S-4's clock into every track's `in_5`/`in_6`, but a plugin's `adc~ 3`-`8` read 0, and `[midirealtimein]` and `[midiin]` get nothing. Nor does a USER modulator's (S4T MODPROBE in LAB2: `adc~ 3`-`6` read 0, `adc~ 1`-`2` only a faint signal around 0.00005). A plugin that needs a tempo takes a BPM knob and restarts when `_playhead` says `playing 1` (S4T STEPS does).
- `_torso_array`: `list <arrayname>` registers a Pd array ("Received array … of size N"); the symbol form doesn't. The save still had `"array_data": []`, so keeping a pattern in the project doesn't work yet.
- `_torso_gui`: the app reads it, but nothing tried was valid ("Invalid GUI data").
- **MIDI:** `[notein]` gets the notes on the track's channel (channels 1-4 for tracks 1-4) in MATERIAL and effect slots: a held note froze S4T FREEZE in a SPACE slot, played over MIDI into the running app. A USER modulator got none. **`[ctlin]` gets the CCs the app doesn't use itself** (CC 1 on channel 2 reached S4T LAB on T2), so a plugin can have controls beyond its 16 knobs. With [MIDI feedback](../midi-bridge/README.md#what-it-keeps-and-what-it-passes-on) 1.1.0 or later on the S-4, channel-14 CC 3 and 9 from USB are its commands and never reach the app, so a plugin on a track set to channel 14 doesn't get those two. A patch's `[noteout 1]` didn't play track 1; where its notes go is not known.

### The picture

Without a picture of its own, the device shows the default `user.frag` shader (the triangles). **A `<NAME>.glsl` in the plugin's folder replaces it.** The shader gets `uniform`s `resolution`, `amplitude`, `energy`, `time` and `param1`-`param16`, with `in vec2 uv` (y is 1 at the top) and `out vec4 color`. **`param1`-`param16` carry each knob's value in its own units**, min to max, and a stepped choice its position, 0 for the first (measured 2026-12-06: S4T TREMOLO's Rate at 4 Hz arrived as 4). So a shader normalises each knob itself. The picture area is about 3:1, 960 × 315 pixels or so.

The pack's pictures are in `pictures.py`, which `make_plugins.py` imports. They are one family, drawn like the S-4's own pictures: black, one light ink, bold shapes hatched at 45 degrees with a solid edge, and each knob normalised inside the shader.

### In the save

The slot's `user` holds `param1`-`param16` (`value` in the control's own units, and `mode`), `action1`-`action8` (`value`), `plugin_path` and `array_data`. A USER modulator's has `param1`-`param8` and `action1`-`action3`.

### USER modulators

**A USER modulator's output is its `dac~`** (S4T LFO, 2026-12-05): a 1 Hz sine on `dac~ 1 2`, mapped to T3's DISC level, moved T3's level. Map it in a project as `"modulator_mappings": {"material": {"disc": {"level": {"0": {"value": 0.5, "mode": 0}}}}}` ("0" is modulator 1). **A USER device's knob is mapped as `{"color": {"user": {"param1": {"0": …}}}}`** (the slot, `user`, then `param1`-`param16`): S4T STEPS moved S4T RING's Note that way in LAB2. Its Pd instance seemed to get its messages (`_torso_track`, knob values) only once the S-4 started playing. So S4T STEPS's start hold (since 2026-12-19) may end 50 ms into play, with its clock already running at its starting tempo: it then puts the clock back on the grid of the knobs as they now are, counted from the start of play, so the step due plays at once and the next comes on time.

### Debugging and reloading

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

Tried: USER in MATERIAL, COLOR and SPACE (and picked from the menu in the others), MODES, BLEND. A USER material plays from MIDI notes. A USER modulator (`UserModulatorProcessor`) outputs what its patch sends to `dac~`.

**MOSAIC's experimental values** (`experimental_pattern`, `_spray`, `_stretch`, `_accent`) are in the app's strings, but a project with them inside `mosaic` is rejected as a whole ("unknown_key"). The strings also name a `mosaic_experimental`; where it goes is not known yet.

## The kit

The S-4 has Pd vanilla and no compiler; its libpd can load a compiled external from a plugin's folder ([below](#compiled-code-in-a-pd-patch)), built on a computer. Everything below runs on a computer with Python 3, or on the S-4 over SSH (its Python 3.13). In the commands, `S4_IP` stands for the S-4's address on your network.

- **`pdpatch.py`**: a small Pd patch builder in Python. `Patch.sub()` makes a subpatch with `[switch~]`, for parts that compute only while they sound.
- **`make_plugins.py`**: writes the pack. Each `<NAME>.torsoplugin` folder (the patch, its picture and `metadata.json`) goes into [plugins/](../../plugins/README.md) at the top of the repository, with `pack.json`: each plugin's knobs, ranges and defaults, which s4tools reads. The test plugins stay in this folder. `FX` is the scaffolding for a stereo effect (the controls, their starting values, MIDI in), `Voice` a synth voice.
- **`pdtest.py`**: runs a plugin offline on the S-4 (below).
- **`levelcheck.py`**: runs the pack's plugins through `pdtest.py` on the S-4 and measures their levels on the computer, an effect's against its input, band by band ([below](#checking-levels-levelcheckpy)).
- **`jackrec.py`**: records the running app's audio on the S-4 while it plays MIDI into the app (below).
- **`jackload.py`**: watches the app's audio load and clicks ([CPU and clicks](#cpu-and-clicks)).
- **`appbench.py`** and **`appbench_report.py`**: measure projects in the app the same way each time and compare them ([Pd against CLAP](#pd-against-clap)).
- **`make_test_projects.py`**: writes the test projects ([below](#test-plugins-and-projects)).
- **`clap/`**: the compiled plugins: the S4T IR* convolution reverbs' engine, their Pd external and CLAP form, and the PC test, `convtest`; S4T CLAPPROBE ([CLAP plugins](#clap-plugins)). `reverbs.py` defines the reverbs ([Convolution reverbs](#convolution-reverbs-s4t-ir)).

**Porting.** A port is either a Pd vanilla patch (Freeverb and Pd's own BSD examples went that way) or, later, a CLAP plugin built on another computer. Code under the MIT licence or in the public domain can go into an MIT pack like this one; GPL code can't without putting the pack under the GPL.

### Testing offline: pdtest.py

`pdtest.py` runs a plugin on the S-4 through the app's own libpd (`/usr/lib/libpd-multi.so`), without touching the app. It declares the controls the way the app does, plays a chord, clicks or silence through the plugin, and prints peak, RMS and f~ (a brightness reading) per channel per half second. Pd errors fail it.

```powershell
scp -r device/user-plugins/pdtest.py plugins/S4T_CRUSH.torsoplugin root@S4_IP:/tmp/pdt/
```

```powershell
ssh root@S4_IP "cd /tmp/pdt && python3 pdtest.py S4T_CRUSH.torsoplugin --set Down=8@0.5 --set Bits=3@1 --seconds 2"
```

`--set Label=L,R`, `--action Label=V` and `--note N[:VEL]` take `@T` for a time in seconds; a note takes `+DUR` for its length. `--loop S` repeats the notes every S seconds, for a pattern. `--input chord|clicks|silence`, `--silence-after S`, `--start min` (every knob at its minimum, as in the app without stored values), `--block N` (frames per call; the app uses 128), `--realtime` (calls the patch no faster than real time, for a plugin with its own threads, such as the reverbs below, which build an IR in the background), `--in-wav IN.wav` (plays a WAV file through the plugin in place of the test signal: 48 kHz, 16 or 24-bit), `--out OUT.wav` (keeps the output as a 16-bit WAV), `--playing 1@T` (sends `playing 1` on `_playhead` at T, as the S-4 does when it starts playing; 0 when it stops). Since 2026-12-19 it keeps an input WAV in compact arrays, not lists of Python floats, for the S-4's small memory: levelcheck's 6 s stereo WAV takes 2.4 MB in place of 18.4 (tracemalloc, on a PC). Each row ends with its slowest call, and the run with the CPU time the patch used: its own thread's time, so the moments the app's real-time threads have the cores don't count (the clock time is in brackets).

The first five effects (TREMOLO, CRUSH, COMB, FREEZE, TAPE) all passed on 2026-12-05: no Pd errors, and each knob moved the readings the way it should. Their levels were noted then as close to dry at the defaults, which was wrong for two ([levelcheck.py](#checking-levels-levelcheckpy), 2026-12-19): COMB was 6.4 dB under its input on music (fixed that day), and TREMOLO is 4.3 dB under at Depth 1, as a full tremolo is.

### Checking levels: levelcheck.py

`levelcheck.py` runs the pack's plugins one at a time through `pdtest.py` on the S-4 (the app's own libpd, offline: nothing plays aloud and the app keeps running), brings each output back and measures it on the computer, which needs numpy and scipy:

```powershell
python device/user-plugins/levelcheck.py S4_IP [--only VERB,COMB] [--plugins DIR] [--out DIR] [--start min|default] [--set NAME:Label=v] [--wet]
```

It copies `pdtest.py`, its test signal and each plugin from `--plugins` (by default the pack in [plugins/](../../plugins/README.md), so a changed plugin is checked before it goes onto the S-4's drive) to `/tmp/lvl` on the S-4, and deletes each plugin and its output there once it has the output back, so the S-4 holds one at a time: never run two at once (the S-4 has about 907 MB and no swap). `--start min`, the default, starts every knob at its minimum, as a pick does (though where a range crosses 0 the S-4 sends 0), so each plugin plays its own starting values; `--start default` sends the declared defaults, as a project from Build stores them. `--wet` turns Mix to 1 at 0.1 s, after the start hold, wherever there is a Mix, and `--set NAME:Label=v` passes `--set Label=v` to `pdtest.py` for that plugin only (`--set COMB:Note=43`). It prints tables and writes the figures to `levels.json` (`levels_wet.json` with `--wet`) in `--out`, with the WAVs and pdtest's logs.

The effects get 6 s, the same on both sides: 2 s of music (a kick falling from 110 to 50 Hz every half second, a low-passed saw bass on A1, F1 and G1, an A major chord and hats; peak -3 dBFS, -15.7 dBFS RMS), 2.5 s of pink noise at -20 dBFS RMS, then silence. Output against input is measured on the music (0.5-2 s) and on the noise (2.75-4.5 s), overall and in six bands from Welch spectra of both: sub 20-80 Hz, bass 80-250 Hz, lowmid 250 Hz-1 kHz, mid 1-4 kHz, high 4-12 kHz and air 12-20 kHz; with them the output's peak, its samples at full scale and the tail's level (4.7-6 s). The synths get C3, a C3 G3 C4 E4 chord and C2, all at velocity 100, and DRUM four kicks, then snares and hats, then three toms: each part's RMS and peak. STEPS runs with the S-4 playing from 0.1 s and Change turned to 0.5 at 0.2 s, and its range is read.

**The level round (2026-12-19).** COMB and others sounded far too quiet on the S-4, as if their low end had gone. Every plugin was measured this way, the causes found and fixed, and every plugin measured again. Output against input in dB, music / noise, at the starting values (`--start min`) and with Mix turned to 1 (`--wet`); for the sources, dBFS. How each is built now is in its row in [How the pack is built](#how-the-pack-is-built).

| Plugin | Starting values, before → after | Mix 1, before → after | What was wrong |
|---|---|---|---|
| COMB | -6.4 / -5.6 → -0.9 / -0.1 | -15.1 / -9.6 → -5.8 / -0.3 | A wet scaled for the resonance's peak, 9.3 dB under the input on broadband sound, and a crossfade Mix. At Mix 1 the music's sub band (-21.6 → -12.4) is the comb at C3, which has no harmonic under 130.8 Hz |
| CHORUS | -3.6 / -3.5 → -0.5 / -0.1 | -2.1 / -1.2 → -0.8 / -0.2 | Voices with 0.72 of the input's power, a crossfade Mix, and a fixed notch at 32 Hz against the dry |
| SHIFT | -3.9 / -3.9 → -0.8 / -0.9 | -1.7 / -1.4, the same | A crossfade Mix. At Mix 1 the octave moves the bass up (music sub band -12.9) |
| VERB | -1.8 / -2.0 → +0.7 / +0.5 | +2.5 / +1.9 → -0.3 / -0.8 | A crossfade Mix (Mix now starts at 0.2, not 0.3), and a wet over the input's level that grew with Size and clipped at Size 1 |
| DELAY | -3.5 / -3.4 → +0.6 / +0.4 | -6.6 / -5.4 → -1.8 / -2.0 | A crossfade Mix (Mix now starts at 0.2, not 0.35), Ping 1 halving the repeats' power, and the 80 Hz low cut |
| CLOUD | -5.0 / -5.3 → -0.3 / -0.5 | -6.8 / -6.8 → -1.0 / -0.8 | Grains 6.8 dB under the input, and a crossfade Mix |
| RING | -3.0 / -3.0 → -0.4 / -0.4 (it starts at Mix 1) | | A sine carrier of peak 1, which halves the power. Ring modulation moves the lows (sub band -7.8 on noise, -15.2 on music) |
| TAPE, CRUSH, FREEZE | -0.3 / +1.3, 0.0, 0.0: the same (they start at Mix 1) | | Nothing at these settings; TAPE combed the low end at a Mix between 0 and 1, and CRUSH silenced a quiet sound at few Bits |
| TREMOLO | -4.7 / -4.3, the same | | Nothing: a full tremolo |
| IR reverbs | +0.0 to +1.2 / +0.8 to +2.2, the same | ROOM -6.8 / -2.5, HALL -3.8 / -1.4, PLATE -9.6 / -2.7, SWELL -10.2 / -2.6, the same; VAST -12.1 / -15.5 → -2.9 / +0.2 | VAST: the start hold ([below](#convolution-reverbs-s4t-ir)). At Mix 1 the LoCut on the wet takes the lows (at LoCut 20 Hz they are about level, in a run of the external on a PC). SWELL and VAST keep their starting Mix: +1.9 and +2.2 on noise is the tail added to the whole dry |
| SYNTH, WAVE, FM | a note -25.7, -24.0, -19.2 → -25.2, -25.6, -24.0 RMS; a chord -18.3, -15.6, -12.6 → -18.6, -18.1, -17.5; peak 0.0 → -1.5, -1.6, -3.5 | | Gains set on held chords: a chord's attack clipped (12, 57 and 32 samples at full scale) |
| DRUM | RMS / peak: kick -10.7 / -3.9 → -9.3 / -2.5; snare and hats -25.5 / -4.7 → -22.8 / -1.5; toms -21.2 / -8.5 → -18.7 / -6.0 | | Hats far under the kick (their high-pass past `hip~`'s limit), and a hard clip, which a kick and a snare together passed |
| STEPS | a fresh pick: stuck at -1.0 → steps over -0.86 to +0.88 | | No start hold: a pick's Amount 0 left only Offset (pdtest's minimum, -1; the S-4 sends 0) |

Every effect but CRUSH, TAPE, TREMOLO and FREEZE now ends in a soft limit, straight up to 0.9 (-0.9 dBFS; CHORUS 0.8, -1.9 dBFS) and never reaching full scale, so Mix 0 passes the dry unchanged only below that. A project saved before 2026-12-19 keeps the values it stored, and they now play by the new laws: DELAY's 0.35 puts the first repeat level with the dry on the left, not 5.4 dB under it, VERB's 0.3 is about 3 dB louder with the same balance, and COMB, CLOUD, CHORUS and SHIFT, whose starting values didn't change, come out louder by about what the table's first column shows. Nothing converts them. The reverbs' fix is in their external: `build_clap.py` builds it, and the S-4 runs the new one only after a restart ([CLAP plugins](#clap-plugins): never copy over a loaded external); a reverb of your own from s4tools' Plugins view, which runs IRHALL's external, gets it with Install all. CPU, from the same pdtest runs on the S-4: 0.0 to 0.3% of one core more per plugin (IRHALL 7.7 → 8.0%, IRPLATE 7.3 → 7.6%, the most; VERB 3.3 → 3.5%), so the figures in this README stand.

### Testing in the app: jackrec.py

`jackrec.py` records the running app's own audio on the S-4, as a JACK client, while it plays MIDI into the app (the same way as [device/thresh](../thresh/README.md)). No computer audio, no cable. The app's JACK clients are `track1`-`track4` (`out_1`, `out_2`), `mix` (`out_1`-`out_10`: the main pair, then each track's pair) and **`clock`**. `clock:out_1` is a ramp from 0 to 1 for each beat and `clock:out_2` counts beats; both feed every track's `in_5` and `in_6`, and run while the S-4 is stopped. A plugin that could read them would be in sync, but none can ([Other receivers](#other-receivers)).

```powershell
ssh root@S4_IP "cd /tmp/pdt && python3 jackrec.py --ports track1:out_1,track1:out_2 --tap 16:24@0.1 --cc 1:95:127@1 --tap 16:24@3.5 --seconds 4 --env"
```

That presses PLAY (a tap of note 24 on channel 16), turns T1's COLOR knob 2 up at 1 s, stops at 3.5 s, and prints each port's level, brightness and a 50 ms level line. `--note CH:NOTE:VEL@T+DUR` holds a note; `--out FILE.wav` keeps the audio. Connecting its ports to the app now and then costs the app an xrun (2 in about 8 runs). It runs Python inside the real-time cycle, so the S-4 clicks more while it records: use it for tests, not while listening.

In the app (2026-12-05), recorded with `jackrec.py` while the knobs were set over MIDI: the tremolo pulsed, the crusher brightened (f~ 260 → 1300), the comb rang and the tape saturated.

## How the pack is built

The knobs of each plugin are listed in [plugins/README.md](../../plugins/README.md#the-plugins) and `pack.json`. How each one works:

| Plugin | How it's built |
|---|---|
| **S4T_TREMOLO** | Rate 1-20 Hz, Depth, Shape (SINE / TRI / SQUARE) and Phase, the right channel's offset. A MIDI note restarts the cycle at full volume, in every shape (TRI restarted silent until 2026-12-19). SQUARE's edges take 1% of a cycle (1.8 ms at 6 Hz), so they don't click; Depth and Phase glide over 20 ms. At Depth 1, SINE takes the level 4.3 dB under the input's on average (0.61 of dry): that is the effect. |
| **S4T_CRUSH** | Bit depth 1-16 and a sample-rate divider 1-32, with a Drive of 0-24 dB whose level is roughly compensated (sound it doesn't clip comes out up to Drive / 2 dB louder). The step is 2^(1 - Bits) of full scale, but no coarser than 1.5 times the sound's mean level (`abs~` into `lop~ 20`), down to 2^-10, so few Bits crush a quiet sound instead of rounding it to silence: until 2026-12-19 anything under half a step (-6 dBFS at Bits 1, -12 at Bits 2 and so on) came out silent. Bits 1-3 now sound alike on most material. |
| **S4T_COMB** | A tuned comb resonator (Note 24-84, Feedback, Damp). MIDI notes on the track's channel set the note. Dry and wet share a make-up gain, 1 / sqrt((1 - Mix)^2 + (Mix·k)^2), where k = 1.5 sqrt((1 - fb) / (1 + fb)) is the comb's gain on broadband sound at Feedback fb, so on broadband sound the level holds at every Mix, and Mix 1 is the comb normalised by power. Until 2026-12-19 the wet was scaled for the resonance's peak, 9.3 dB under the input on broadband sound at Feedback 0.9, and the crossfade halved the dry ([the level round](#checking-levels-levelcheckpy)). On its harmonics, at Mix 1 and Feedback 0.9, it now rings up to 12.8 dB over the input, so the wet has a soft limit from 0.5 and the sum one from 0.9. It has no harmonic between 0 Hz and its note (130.8 Hz at Note 48, C3), so at a high Mix it thins the bass under the note: set Note to the key or the bass, or play it from MIDI. |
| **S4T_FREEZE** | Repeats the last 20-1000 ms, with a Decay. The triangle button freezes; so does a held MIDI note. Length is rounded to whole samples: the held loop goes through `delread4~` on every pass, and between samples its interpolation wore the highs away (until 2026-12-19: at 251.3 ms, 12-20 kHz 50 dB down after 10 s). Frozen, Mix gives the loop Mix^0.75 and the input (1 - Mix)^0.75, 0.59 each at 0.5, between a crossfade and equal power, so at Mix 0.5 a loop in step with the input can peak at 1.19 times it. |
| **S4T_TAPE** | Wow, flutter, soft saturation, and a Tone from 700 Hz to 18 kHz. The wet is read from a delay line around 8 ms and the dry from the same line at 8 ms, so a Mix in between blends two copies only the wow and flutter apart. Until 2026-12-19 the dry was the input itself, and against the wet 8 ms late it combed the low end (notches at 62.5 Hz, 187.5 Hz and up: the test music 6 dB down at Mix 0.5). The cost: the plugin is 8 ms late at every Mix, Mix 0 included, so switched off in Live, which sets Mix to 0, it is still 8 ms late. |
| **S4T_RING** | A ring modulator (Note 24-96, Fine ±1 semitone, SINE or SQUARE). MIDI notes on the track's channel set the note. The SINE carrier peaks at 1.35: one of peak 1 halves the power (3 dB under the input until 2026-12-19), and at 1.35 SINE is 0.4 dB under the input and SQUARE level with it. Mix is a law of its own, the input × (dry + Mix × carrier) with dry = min(1, 1.35 (1 - Mix)): the wet is the dry times the carrier, so their peaks add, and the dry stays whole only up to Mix 0.26, then fades, so the sum never peaks over 1.35 times the input, the wet's own peak. The level dips 2.3 dB at most on the way (at Mix 2/3; the crossfade dipped 4.9). A soft limit from 0.9 on the output. Ring modulation moves the lows: at Note 60 the test music's sub band is 15 dB down. |
| **S4T_CHORUS** | Two swept delay voices per channel (Rate 0.05-5 Hz); Width is the right channel's sweep offset. Below about 150 Hz (a one-pole split, `hip~ 150` and the rest) the sound passes dry at every Mix: the two voices' delays always add up to 31 ms, so against the dry they made a notch at 32 Hz that the sweep never moved. Above it each voice is × 0.7, so the two carry the input's power (× 0.6 until 2026-12-19), and Mix is equal power (the sine and cosine of Mix × 90°). Where the dry and both voices meet in phase, on a held tone, they reach 1.7 times the input, so the sum has a soft limit from 0.8 (-1.9 dBFS). |
| **S4T_SHIFT** | A pitch shifter after Pd's own example G09 (BSD): two windowed delay taps (Window 20-150 ms), -24 to +24 semitones. Feedback at +12 makes a shimmer that climbs in octaves. MIDI notes set Pitch from C4. Mix is equal power, since the shifted sound is another pitch (until 2026-12-19 the crossfade put dry and shifted 6 dB down each at Mix 0.5, 3.9 dB under the input together). A soft knee on the shifted sound from 0.8, before both the mix and the loop, keeps the shimmer under full scale (at Feedback 0.9 a held tone used to build up to the loop's `clip~` and +6 dBFS), and another on the sum from 0.9. About 3% of one core. |
| **S4T_VERB** | Freeverb's tuning (Jezar's public-domain reverb): eight damped combs, then four allpasses per side. The input is mono, so one bank of combs serves both sides (left their sum, right the even ones minus the odd ones). Size and Damp follow the left channel's modulation; Pre-delay 0-100 ms. The triangle button freezes the tail. The input goes in at 0.011 × sqrt((1 - fb^2) / (1 - 0.868^2)), fb the combs' feedback (0.7 + 0.28 × Size), so Size sets the length and not the loudness; until 2026-12-19 Freeverb's fixed 0.015 left the wet 2.5 dB over the input at Mix 1 and 9-11 dB over at Size 1, where it clipped. Mix keeps the dry whole up to 0.5 while the wet comes up to full, as the convolution reverbs' does, and starts at 0.2 (0.3 before): as loud a reverb as before, now over the whole dry. A soft limit on the wet (flat at 0.95) catches a held tone on a comb's resonance, and one from 0.9 on the sum. About 3.5% of one core. |
| **S4T_DELAY** | A ping-pong tape delay. Div (1/2, 1/4, 3/16, 1/8, 1/8T, 1/16) of a BPM knob, 40-240: no clock reaches a plugin, so s4tools can store the project's tempo in it. Ping 0 is two separate delays; 1 starts the input left and bounces it. Tone is a low-pass in the loop (500 Hz-16 kHz) with a fixed low cut at 50 Hz (80 until 2026-12-19, which took 5.5 dB off the first repeat at 50 Hz), Drive a saturation that squashes loud repeats, Wobble tape wow on the time. A new time glides like tape. The triangle button holds the loop: input off, feedback 1, filters bypassed, so it neither fades nor grows. Mix keeps the dry whole up to 0.5 and starts at 0.2, which puts the first repeat 4.9 dB under the dry, about where 0.35 put it before (5.4 dB). The repeats on their way out, not round the loop, get a pan law, × 1.41 at Ping 1, where each sits on one side, so Ping 1 is as loud as Ping 0; dry and repeats then pass a soft limit from 0.9 that never reaches full scale. About 3% of one core. |
| **S4T_CLOUD** | A granular cloud. The input is recorded round and round into a 4 s buffer; eight grain voices replay smooth-windowed pieces of it. Position reaches back up to 3.4 s; Size 20-500 ms; Density 1-50 grains a second; Pitch ±24 semitones; Spray, Wander (up to ±12 semitones per grain) and Width randomise each grain's position, pitch and stereo place; Feedback sends the cloud back into the buffer. The triangle button freezes the buffer, and the grains keep playing what's in it. A grain voice computes only while its grain plays: about 2.5-3% of one core. The cloud is about as loud as its input: the grain gain divides by the square root of the overlap, Density × Size in seconds, at most 8 (eight voices), or by the in-phase sum when every grain reads the same moment (Spray, Pitch and Wander 0, not frozen). Feedback takes the cloud at 0.2 (0.5 before), so no loop reaches 1 at Feedback 0.9. A soft limit holds the cloud under 0.98, Mix is equal power, and the sum has a soft limit from 0.9. Until 2026-12-19 the cloud was 6.8 dB under the input and a crossfade Mix cut the dry. Mix still starts at 0.5, now an equal blend: about 5.7 dB more cloud against the dry than before. |
| **S4T_SYNTH** | For MATERIAL: six voices played by MIDI notes on the track's channel. Knobs are 0-1, mapped inside to musical ranges. A voice computes only from its note until its release ends: about 4% of one core with four notes held, 1.5% idle. Pd's Moog-style `bob~` filter took six times as much as `vcf~`, so it uses `vcf~`. But `vcf~`'s low-pass loses level as the cutoff rises against its Q, and passes nothing once the cutoff is over Q × 48000 / 2π (found 2026-12-19, not fixed yet): SYNTH is silent at Reso 0 from Cutoff 0.8 up, WAVE falls to about -48 dBFS at Cutoff 1, and FM, from its starting values, goes silent at Reso 0, Env 1 or Cutoff 1 (one touch of a fresh FM's Reso does it, as the first turn lands near the minimum). The output goes through a soft knee from 0.85 (-1.4 dBFS) that never reaches 1, in place of a hard clip, and each voice's oscillators start at their own phase when the plugin loads, so their edges don't all fall together on a fresh plugin's first chord (which made it about 2 dB louder). The three synths' output gains, set on 2026-12-19, put a four-note chord at velocity 100 at -1.5 dBFS, attack included (FM -3.5), and one held note at about -25 dBFS RMS; before, that chord's attack went past full scale and the clip cut it. |
| **S4T_WAVE** | For MATERIAL: six wavetable voices. Four banks of eight single-cycle frames (BASIC: sine, triangle, saw, then narrowing pulses; VOCAL: the vowels a-e-i-o-u; ORGAN: drawbar mixes; SYNC: a hard-sync sweep), made by `make_plugins.py` from band-limited harmonics and filled into a table at load. Position crossfades through the bank, Sweep lets the envelope move it, Detune adds a second oscillator. Output gain 0.58 (0.7 until 2026-12-19), with SYNTH's output stage and start phases. About 4.5% of one core with four notes held, 1.5% idle. |
| **S4T_FM** | For MATERIAL: six FM voices. A sine modulator at a Ratio (0.5, 1, 1.5, 2, 3, 4, 5, 6, 7: x0.5 adds a tone an octave down, x1.5 a fifth) plus Fine (up to one more, for bells) bends the carrier's phase by Index; IdxEnv lets each note's envelope add to the index, so notes start bright and mellow. Then SYNTH's filter, envelope and output stage, without the start phases (sines that start together are no louder). Its output gain is 1.15: it was 2 until 2026-12-19, which took a four-note chord's attack past full scale at Level 0.8. Now that chord at velocity 100 peaks at -3.5 dBFS, and a held note is about -24 dBFS RMS, a little over SYNTH's and WAVE's. Silent until notes arrive on the track's channel. About 3.5% of one core with four notes held, 1.5% idle. |
| **S4T_DRUM** | For MATERIAL: a drum synth, by note name on the track's channel: C kick, D snare, F# closed hat, A# open hat (a closed hat chokes the open one), and every other note a tom at its own pitch, so toms play tunes. Kick: a sine with a pitch drop and saturation. Snare: two sines and filtered noise. Hats: six square waves and noise through a high-pass, after the classic analogue hat. Spread puts the hats right and the toms either side; Tune moves everything ±12 semitones. Each part computes only while it sounds: about 2.3% of one core on a busy pattern, 1.5% idle. On 2026-12-19 the kick came up 1.4 dB, the snare 2, the toms 2.5 and the faint hats 13: from HatTone 0.45 up their high-pass asks for more than `hip~` can do (sr / 2π, 7.6 kHz), so its two `hip~` stages are each a plain difference and together leave about 2% of the metal's power. The sum goes out through a soft knee from 0.8 (-1.9 dBFS) that never reaches 1, so a kick and a snare on one step bend instead of clipping. On levelcheck's pattern it now peaks at -1.5 dBFS; the closed hat still sits well under the kick. |
| **S4T_STEPS** | A USER **modulator**: a random step sequence, Turing-machine style. Change is the chance a step is replaced each time round; Seed picks the pattern, so a project brings it back. No clock reaches a plugin, so it runs at its BPM knob and restarts from step 1 when the S-4 starts playing. Its knobs go through `FX`'s start hold (since 2026-12-19), as the effects' do ([Starting values](#starting-values)), so a fresh pick plays its own starting values (120 BPM, 1/16, Length 8, Seed 1, Amount 1); if the hold ends while the S-4 plays, it puts its clock back on the grid ([USER modulators](#user-modulators)). |

## CPU and clicks

Debug mode's RT% is JACK's DSP load: how much of each 5.33 ms cycle (256 frames at 48 kHz) the app needs. A cycle that runs past 100% drops out for a moment: a click (an xrun). **`jackload.py`** watches both from inside the S-4, as a JACK client with no ports, without touching the app:

```powershell
ssh root@S4_IP "cd /tmp/pdt && python3 jackload.py --seconds 30 --every 50"
```

S4T LAB3, playing as it loads (2026-12-05): 74% on average, a floor near 72% with peaks of 84-92% about every 2 s, and an xrun every 4-16 s. What that showed:

- Every track's audio thread (`jack_track1`-`4`) reads about 50% of one core whatever its plugins do: T3 with one plugin the same as T1 with two. Most of it is the app's own work, and the plugins added 4-8% of one core per track. They still count: a track's time is part of every cycle.
- pdtest's old CPU figure was the clock time of its calls, which on a busy S-4 includes waiting while the app's real-time threads have the cores: 2.5 times the real figure. It now reports its thread's own CPU time.
- Every plugin costs about 1.5-2% of one core just to run (TREMOLO, nearly empty: 1.9%).
- In Pd an idle voice costs as much as a playing one. Synth voices, drum parts and grains are now subpatches with `[switch~]` (`Voice` in `make_plugins.py`, `Patch.sub()` in `pdpatch.py`) that compute only while they sound: idle DRUM 3.2 → 1.5%, idle FM 4.1 → 1.6%, CLOUD 4.4 → 3.1% and 3.9 → 2.4%. VERB shares one comb bank between its sides, 4.9 → 3.5%. The busiest LAB3 track's plugins went from about 8% to about 5% of one core.
- CLOUD restarts its recording every 4 s; that costs nothing measurable (no slower call at 4, 8 or 12 s).
- `jackrec.py` runs Python inside the real-time cycle: while it records, the S-4 clicks more (it did in the drum tests).
- Loading S4T WAVE cost the app about 20 xruns ([device/panel-shim](../panel-shim/README.md#loading-a-plugin)): it fills its wavetable then.

With the lighter plugins, LAB3 reloaded and playing the same way: 68% on average, a floor near 66%, peaks of 83-84%, and **no xruns in 90 s** (before: 74.5% average, peaks up to 92%, 4 xruns in 30 s). The S-4's own engine is still most of the load, so a heavier project can still click: keep the busiest track's plugins light.

## CLAP plugins

A `.torsoplugin` folder can hold `<NAME>.clap` instead of a patch; the app looks for it first. **The S-4 has no compiler, so a CLAP plugin is cross-compiled on a computer.** `clap/build_clap.py` does it with [zig](https://ziglang.org) (0.17.1) and the [CLAP SDK](https://github.com/free-audio/clap)'s headers (1.2.11, MIT), for `aarch64-linux-gnu` with glibc 2.36 (the S-4 has 2.41; zig carries every glibc's stubs, so no Linux toolchain is needed):

```powershell
python device/user-plugins/clap/build_clap.py --zig C:\path\to\zig.exe --clap C:\path\to\clap\include
```

**The app's host**, measured with S4T CLAPPROBE in the app on 2026-12-05 (projects S4T CLAP and S4T CLAP2):

- **Audio works.** The app loads `clap_entry`, takes the factory's first plugin, initialises, activates and runs it: four copies at once, for minutes, no crash or xrun. 48 kHz in **128-frame blocks**, one stereo input and one stereo output (32-bit float). An effect slot gets the track's audio (the chord read RMS 0.17 on the way in); a MATERIAL slot gets silence in. The host calls itself "S-4" by "torso electronics", CLAP 1.2.5.
- **It asks the plugin only for `clap.params`**: never `clap.audio-ports`, `clap.state` or `clap.note-ports`. It offers the plugin only `clap.thread-check` (no `clap.log`), though its strings name more.
- **The knobs aren't connected.** It reads the parameters ("Found 4 parameters"), then sends every one as a `CLAP_EVENT_PARAM_VALUE` in every block, and every value is **0.0**: whatever the project stores, after the knobs are turned over MIDI, and below a parameter's minimum (Rate's is 0.1). The events are well formed (the raw bytes: size 56, type 5, the right ids, port 0, value 0). For a Pd patch the log binds each knob ("Bound control index 0 ('param1')"); for a CLAP plugin it binds none. So it is in the app, and a plugin can't work around it from its parameters. In the binary (`/usr/bin/S4`, 2026-12-14): `ClapProcessor::setup_parameters` makes a control for each parameter but never adds it to the list that `bind_controls_by_index` binds the USER knobs to, so that list stays empty and every knob, CC and stored value goes nowhere. A memory scan in the app agreed: with S4T IR loaded, the 704 USER knob objects all read 0.0, and USER CCs and turns of the S-4's knobs on a CLAP slot moved none of them (CCs to DEFORM on the same channel did). The S-4 shows a CLAP slot's knob boxes empty. A plugin could push its own controls into that list from inside the app, but that writes the app's memory from a plugin, with an audio thread reading the list and a use-after-free when the plugin goes: not done.
- **No transport** (`process->transport` is NULL, `steady_time` -1), **no notes and no MIDI** events, and a modulator mapped onto a CLAP knob sent nothing either.

So **in OS 2.2.0 a CLAP plugin runs but can't be controlled**: only a Pd patch's knobs work, and a patch can run compiled code as an external ([below](#compiled-code-in-a-pd-patch)). Once Torso connects CLAP knobs, CLAP builds are ready to go (`build_clap.py`, `clapcheck`). A CLAP plugin can still take settings from a file beside it, read when the app loads it.

**Never copy over a `.clap` (or a Pd external, `.pd_linux`) the app has loaded:** the app maps the file into memory, and rewriting it in place can crash the app. Loading another project doesn't free it: the app keeps a CLAP plugin mapped until it restarts. On 2026-12-14 S4T_IRHALL was copied over after another project had been loaded, and the app crashed (SIGABRT) the next time a project used it; S4-service restarted it. Copy a changed plugin under a new folder name (S4T CLAP2 used `S4T_CLAPPROBE2.torsoplugin`), or restart the app first (`shimctl.sh start` or `stop` in [panel-shim](../panel-shim/README.md) does, or a reboot) and copy before anything loads it. A changed Pd external needs a new name too, not only a new folder: its class is made once and shared by name ([below](#compiled-code-in-a-pd-patch)), so the same external in a new folder runs the code already loaded.

**S4T_CLAPPROBE** (`clap/s4t_clapprobe.c`, 14 KB) is a stereo tremolo, 1 Rate, 2 Depth, 3 Sync (FREE or 1/4-1/32, locked to the host's transport if it sends one), 4 Gain, that writes everything the host does to `/tmp/s4t_clapprobe.log`: the extensions asked for and offered, sample rate and block sizes, ports and channels, input and output levels, the transport (tempo, beat position, playing), each kind of event (parameter values and modulation, notes, MIDI), and the raw bytes of the first events and of any parameter value that changes. The log stops growing after a few minutes.

**`clapcheck`** (`clap/clapcheck.c`) runs a CLAP plugin on the S-4 offline, the way `pdtest.py` runs a patch: it loads it as a host does, lists its parameters and ports, plays the test chord through it with a 120 BPM transport in 256-frame blocks (the S-4's JACK period; `--block 128` for the app's plugin calls), and prints peak, RMS and f~ per half second with that half second's slowest call. At the end it gives how long `activate` took, the CPU the plugin used (its thread's CPU time, as a share of one core) and its slowest call against the block's length. `--input burst` plays a 10 ms noise burst and then silence, to follow a reverb's tail. The probe passed (2026-12-05): it loads from `/data/PLUGINS` (a FAT drive), and at Depth 1 the RMS fell to 0.61 of dry, as a full tremolo should; 0.7% of one core.

```powershell
scp device/user-plugins/clap/clapcheck device/user-plugins/S4T_CLAPPROBE.torsoplugin/S4T_CLAPPROBE.clap root@S4_IP:/tmp/pdt/clap/
```

```powershell
ssh root@S4_IP "cd /tmp/pdt/clap && chmod +x clapcheck && ./clapcheck ./S4T_CLAPPROBE.clap --seconds 3 --set 1=1 --set 2=3@1.5"
```

`--set ID=VALUE[@T]` sends a parameter value (at T seconds), `--tempo BPM`, `--input chord|silence|burst`, `--block N`.

### Compiled code in a Pd patch

The app's libpd (`/usr/lib/libpd-multi.so`: Pd 0.56.0, one Pd instance per plugin, single-precision floats) keeps Pd's loader, so a patch can use an external compiled for the S-4: `NAME.pd_linux` in the plugin's folder makes the object `[NAME]` (Pd looks in the patch's folder). The patch gives the knobs, which the app connects as for any patch; the external does the work. Tested on 2026-12-14 with a test external (a stereo gain with two knobs) and then the reverbs below:

- **It loads in the app** and in `pdtest.py`. The class is made once (its setup runs on the app's GUI thread) and shared by every copy in every slot; each copy runs on its track's audio thread (`jack_track1`-`4`, SCHED_FIFO 5) in 64-sample ticks. Two copies in two tracks ran side by side.
- **Its knobs work like any patch's:** the S-4 shows them by name, its own knobs move them, USER CCs move them (the patch's `[r Label]` gets the value), and a project stores them. **The knob values arrive on the track's audio thread**, in the middle of its audio work, so a message handler must not block, allocate or do slow work.
- **Building one:** `clap/s4pd.h` declares the part of Pd's `m_pd.h` an external needs (from Pd 0.56), so no Pd source is needed; zig builds it as for CLAP (`-shared -fPIC`), leaving Pd's functions undefined: the app's libpd supplies them. Export only `NAME_setup` (with `~` written `_tilde`), and check `sys_getfloatsize()` against `sizeof(t_float)` before making the class: it returns bytes (4 here).
- **One class per name:** two plugins with an external of the same name share the first one loaded, so each external needs its own name (the reverbs: `s4t_irroom~`, `s4t_irhall~` and so on).

### Convolution reverbs: S4T IR*

Five convolution reverbs, made on 2026-12-13 to see whether one fits on the S-4, and in the pack since 2026-12-14 ([plugins/README.md](../../plugins/README.md#convolution-reverbs)). The DSP is in `clap/conv_engine.h`. Each is a folder in [plugins/](../../plugins/) with a `settings.txt`:

- **The pack's form, a Pd patch:** `<NAME>.pd` declares 13 knobs and passes their values to the reverb, a Pd external (`s4t_<name>~.pd_linux`, from `clap/s4t_conv_pd.c`). **Its knobs work: on the S-4, from its modulators, and over MIDI from s4tools' Live page.** `reverbs.py` defines the five (their settings, knobs, patch and `settings.txt`). `make_plugins.py` writes them into the pack with the others, with a picture each (`pictures.py`). `clap/build_clap.py` compiles the externals into the pack's folders and then writes the pack again, so `pack.json`'s hashes cover them.
- **A CLAP form** (`build_clap.py --clap-reverbs`): `<NAME>_CLAP.torsoplugin/<NAME>_CLAP.clap` in this folder (not in the pack, and kept out of git), from `clap/s4t_conv.c`, with the same `settings.txt` values. Its knobs read 0 (above), so it follows `settings.txt` only. It is there to compare the two ([below](#pd-against-clap)).

| Plugin | Sound | IR | Decay knob | Memory | In the app, all five at once: Pd, CLAP | `clapcheck` |
|---|---|---|---|---|---|---|
| **S4T_IRROOM** | A small, bright room | 0.7 s | up to 3 s | 0.9 MB | 9.8%, 10.3% | 3.5% |
| **S4T_IRHALL** | A large hall | 2.9 s | up to 6 s | 2.1 MB | 10.3-12.6%, 13.4% | 4.7% |
| **S4T_IRPLATE** | A dense, bright plate | 1.9 s | up to 5 s | 1.6 MB | 11.2%, 11.9% | 4.1% |
| **S4T_IRSWELL** | A reversed reverb: each sound swells up over 1.4 s, then stops | 1.4 s | up to 4 s | 1.3 MB | 7.9%, 7.7% | 4.1% |
| **S4T_IRVAST** | A vast space; also the heaviest, for measuring | 9.3 s | up to 12 s | 6.0 MB | 14.8%, 15.8% | 6.7% |

The CPU figures are shares of one S-4 core: the audio thread's own CPU time, from the plugin's log in the app (the Pd form on 2026-12-14, the CLAP form the night before) and from `clapcheck` on the S-4 at 128 frames, with the app running a project without plugins. A longer IR costs more: IRHALL at a 5.9 s Decay took 20%.

**The Pd form in the app (2026-12-14),** in S4T IR, silent (PLAY not pressed): all five loaded and ran on their tracks' audio threads. JACK's load was 68.6% over a quiet minute (the CLAP form: 69%), with 2 xruns in that minute. Every knob reached its reverb as USER CCs sent the way s4tools does (Mix, Pre, Width, Level and the cuts at once; Decay, Size, Bright, Dark, Attack, Early and Reverse by a new IR), and Decay, Dark and Mix also from the S-4's own knobs (through the panel shim). A Decay swept over two seconds by CC made a new IR every 0.3-0.5 s, each built in 12-350 ms, with one xrun during the sweep. CC 111 = 100 on the hall gave a Decay of 3.07 s, as its curve says.

**Playing (2026-12-14),** S4T IR with each track playing a click every 2 s, T2 (IRHALL) and T4 (IRSWELL into IRVAST) recorded while CCs turned the knobs, then measured click by click: Decay 1.0 s gave a tail falling 60 dB in 0.99 s, 5.0 s 4.8 s and 2.0 s 1.9 s; Mix 1 took the dry click out (-5.8 to -25 dB) and Mix 0 the tail (-48 to -77 dB); Pre 200 ms moved the reverb's start from 40 to 210 ms; IRVAST's 9 s tail became 3.9 s at 3 s (measured through IRSWELL before it). The S-4's own knobs reached it too (DECAY, DARK and MIX turned on the panel through the shim). The idle workers took 0.009-0.013% each. **Loading** S4T IR, once the app had settled, brought 3 xruns in one load and none in the other; seven of the pack's other patches (S4T PICS2) brought a burst of about 28 callbacks each time, and no plugins (S4T IR NONE) none: the burst at a load comes with making Pd plugins, not from the reverbs.

**On the S-4 (2026-12-14):** all five load from `/data/PLUGINS` and run. In the test project S4T IR (below) they ran together: IRROOM, IRHALL, IRPLATE and IRVAST in T1-T4's SPACE, with IRSWELL before IRVAST in T4's COLOR. `jackload.py` read 69% where the app read 54% with no plugins, and there were no xruns in a minute. One IRHALL alone took 9.7% of a core and didn't move the JACK load (56%). Nothing was played (it was night), so that was the reverbs on silence, which costs them the same as sound, without the app's own playing load. Building the IR took 25-85 ms when a project loaded, and 330 ms for IRVAST. Nobody has listened to them on the S-4 yet; clapcheck there gave the expected levels.

**Why the app costs 2-3 times what clapcheck reads.** It is memory, not arithmetic. 65% of the plugins' time in the app was the multiply-adds (`perf`), which read each stored spectrum once per block. Four copies of one bench run at once each took twice the CPU of one alone (8.5-9% against 4.5%), so they wait on the cache and memory that the four cores share, and in the app also on the app's own tracks and its GPU. The fixes went for the bytes read: stereo-from-mono input (`input = mono`: one input spectrum serves both IRs, read once for both), 16-bit spectra after the first stage (`half = on`), and prefetching in the multiply-adds (17% on its own). From the first S-4 build to this one, clapcheck fell about 45% (IRHALL 8.5 → 4.7%, IRVAST 12.3 → 6.7%); the last two steps (16-bit input spectra, the fused multiply-adds and prefetching) took the app's figures down another 10-15%.

**Other things tried**, on the hall in a bench on the S-4: the multiply-adds in slices of bins through every partition, to keep each slice in cache, were slower at every slice size (6.1% whole against 8.1% at 128 bins). Other partition layouts (a 4th stage of 16,384, a first block of 128) were no better, except 128/1024/8192 for IRVAST's 9 s. A uniform convolver (`partitions = 64`) took 125% of a core on the hall.

**The impulse response (IR)** is made from the settings when the plugin starts (in CLAP on the host's main thread when it activates the plugin; in Pd on the plugin's own worker thread, which also makes each new one when a knob changes the IR): noise through a lowpass that closes from `bright` to `dark` Hz while it decays 60 dB in `decay` seconds, with `early` reflections over the first `size` ms, an `attack` to swell in, and `reverse` to play it backwards. Each side has its own noise, so the reverb is stereo from a mono source. `ir = NAME.wav` reads a WAV file from the plugin's folder instead (16, 24 or 32-bit, or float; mono or stereo; any rate, resampled; up to 12 s). `normalize` sets the IR's level so the wet signal is about as loud as the dry between 200 Hz and 4 kHz; on pink noise the examples' wet signal is 1-3 dB under the dry.

**The convolution** is partitioned in three stages: the IR's first 1,024 samples in 64-sample blocks, convolved as each block arrives; up to 8,192 in 512-sample blocks; the rest in 4,096-sample blocks (IRVAST: 128, 1,024 and 8,192). The FFTs use NEON on the S-4. A later stage starts far enough into the IR that it has a whole block of time for each block's work, so it cuts that work into units of about the same size (each pass of each FFT, each partition's multiply-add) and does an equal share in every 64-sample step. Each audio call then does about the same work: on the PC the slowest 128-frame call took 2-3 times the average (4-5 times in WSL, which adds its own noise; 10 times there before the FFTs were cut up). Memory is allocated and written when the plugin activates, so the audio thread doesn't take page faults. The reverb adds 64 samples (1.3 ms; IRVAST 128), taken out of the pre-delay. After it come a low cut and a high cut on the wet signal, the width and the mix. The cuts are 12 dB an octave, state-variable filters (the same Butterworth response as a biquad while they stand still) that glide to a new frequency with a 10 ms time constant, in 8-sample steps, so a knob that jumps doesn't click: with biquads that changed at once, HiCut jumping from 2 to 20 kHz by CC ticked at -46 dBFS on the S-4, 13 dB over the tail it was cutting. With the glide, the same jump in the same recording on the S-4 left no click: the sharpest change around it (the largest 4th difference over 200 ms) fell from -48 to -112 dBFS, about what the tail has anyway. `convtest` checks both. `partitions = 64` turns it into a plain uniform convolver, to compare: much heavier on a long IR. In the Pd form the output, after the mix, goes through a soft limit (since 2026-12-19; the CLAP form has none): straight up to 0.9 (-0.9 dBFS), then bending toward full scale without reaching it (1.0 comes out at 0.95, 2.0 at 0.99), as the dry at full level with the wet added, Level up to +12 dB, or a held note where the IR rings over its average can each pass full scale. So even at Mix 0 the dry passes unchanged only below -0.9 dBFS.

**The knobs (Pd form):** 1 Mix, 2 Decay, 3 Pre, 4 Size, 5 Bright, 6 Dark, 7 LoCut, 8 HiCut, 9 Width, 10 Level (dB on the wet signal), 11 Attack, 12 Early, 13 Reverse. The first ten are the ones a USER CC reaches in the SPACE slot (CC 110-119 on the track's channel: 120 and up are MIDI's channel-mode messages); in the other slots all 13 are reached. The frequencies and times have curves, so a knob spreads them about evenly in ratio. A knob that changes the IR (2, 4, 5, 6, 11, 12, 13) has the worker build a new one once the knob has stopped for 0.1 s, or every 0.35 s while it keeps moving. The new IR takes the input at the next block, and the old one rings out what it holds over up to 2.5 s, fading over the last 0.3 s, so neither the tail nor the change clicks. At most two run at once: a third waiting cuts the oldest tail short over 80 ms. So while a knob keeps moving, a new IR comes about every 0.5 s (the 0.35 s and the build), and each tail rings 0.5-1 s before it is cut: on the S-4 (2026-12-14), Decay swept from 0.7 to 5 s over 4.8 s cut a click's tail after 0.8 s, 25-30 dB down, and the whole tail came back once the knob stopped. That trades a shorter reverb while turning for a quick answer; a minimum ring before a cut would keep more of the tail and answer more slowly. Nobody has listened to it yet. `convtest` checks that the output then equals the old IR's response to the input before the change plus the new IR's to the input after it, and that a tail cut short (by a third IR, or after 2.5 s) leaves nothing behind for the next hand-over: until 2026-12-15 its last block played again then, at full level (found in a review, not by ear). These knobs change a made IR only, not `ir = FILE.wav`.

**Where a knob starts.** `settings.txt` gives each knob's starting value (and the settings no knob reaches). The S-4 sends every knob at its minimum (or 0) just after it makes the plugin when the project stores nothing for it, as for the pack's patches; so, like them, the plugin holds the values of the first 50 ms and drops them if each is at its minimum or 0. The 50 ms are counted in the audio played from the first value (as the patches' `[delay 50]` counts them; 1.5 s if none comes), and the external's audio routine (`px_perform`) ends the hold, on the track's audio thread, which the knob values come on too: on time whatever the worker is doing, so a project's values apply 50 ms in. The worker only logs it. Until 2026-12-19 the worker ended it, between IR builds, so it lasted at least until the first IR was built (IRVAST: about 0.3 s): a knob turned in that time was held with the pick's minimums (or 0), and then all of them applied as a project's values: Decay 0.1 s, HiCut 1 kHz, Width 0 and the rest. `levelcheck.py --wet`, which turns Mix to 1 at 0.1 s, caught it on IRVAST: 12.1 dB under the input on music and 15.5 dB on noise, the mids 37 dB down and the highs 71 dB (its fresh pick, `pdtest.py --start min`, also gives Level its minimum, -24 dB, where the S-4 sends 0). Now it gives -2.9 / +0.2 dB, as a project that stores Mix 1 did before and does now (-3.0 / +0.2). A project that stores turned knobs starts from those, and so does one that stores knobs at settings.txt's values (as Build does). **But the S-4 still shows a fresh pick's knobs at their minimum**, and the first turn of one starts from there: turning DECAY up one step on a fresh IRROOM gave 0.10 s, not 0.7 s plus a step. A patch can't set where the S-4 shows a knob (`value` doesn't); a CC can. A project from s4tools' Build stores every knob at its starting value, so there the screen matches. Two things follow from the screen. It draws a knob it has no value for from 0, through the inverse of the knob's curve: Dark (100 Hz-20 kHz) and HiCut (1-20 kHz) had curves just over ln(max/min), where that inverse is the log of a number below 0, and they showed full bars on a fresh pick; their curves are now 5.29 and 2.99, just under, and they show empty like the rest. And IRSWELL starts reversed, so its Reverse runs ON, OFF: the knob's first position is then the sound it starts with. The patch makes its external as `s4t_irswell~ 1`, and the external reads the position that way. The start hold compares the positions the S-4 sent, so a project that stores only Reverse OFF counts as turned; when the patch turned the position round itself (`expr 1 - $f1`, until 2026-12-15), OFF reached the hold as 0, its minimum, and such a project played reversed. A CC equal to the knob's position sends nothing, so with OFF, ON a first CC 0 did nothing and the next 127 too.

**The CLAP form** reads `settings.txt` the same way, with `knobs = auto`: it keeps the file's values until a knob sends anything but 0, and follows the knobs from then on, which in OS 2.2.0 is never. To change its sound, edit `settings.txt` on the drive and load the project again. Copying a folder under a new name (the main file renamed to match) makes another reverb, in either form; rename the `.glsl` too, or the copy shows the default picture (the S-4 looks for `<NAME>.glsl`). A Pd copy keeps the external's name, and two copies share the one loaded first: after a pack update, copy the new `.pd_linux` into the copy too, or the older one may serve both.

**The log**, `/tmp/<NAME>.log` (`log = on`; off in the pack), has the settings, what was built and how long it took, the thread the host's audio calls come on (the app: its track's audio thread, SCHED_FIFO 5), and in the Pd form the knob values as they change (twice a second at most), each IR handed over, and the start hold's end (the values held and whether they applied), which the worker writes once the audio thread has ended the hold. **`timing = on`** (off by default) adds the time the audio calls take: on average by the clock and in the thread's own CPU time, and at its slowest by the clock, as a share of one core and of the block. The slowest calls in the app were 0.8-2 ms (30-75% of a 128-frame block) against averages of 0.2-0.5 ms. It is written every 10 s for a minute, then every minute, 20 times in all. It costs a little: each call reads the thread's CPU clock twice, a system call, and the Pd form makes twice as many calls (64-sample ticks); and the CLAP form opens the log file on the audio thread, which a finished plugin wouldn't do (the Pd form writes it from its worker thread). The CPU figures in this section were measured with it on. Each copy writes at most 1 MB (`/tmp` is in memory), and a file over 1 MB is started afresh when a copy is made.

**On the PC**, `build_clap.py --test` builds `convtest` (`clap/convtest.c`) for the computer and runs it: the real FFT against a plain DFT; the convolver against direct convolution, for 14 IR lengths around the stage boundaries in 6 partition plans, stereo and mono in, 32 and 16-bit (largest error 4e-6 of the output's RMS in 32-bit, 1.6e-3 in 16-bit); a hand-over to a new IR mid-stream, three in a row, and a tail cut short leaving nothing behind; Pre gliding to 0 without reading past its buffer; the cuts against a double-precision biquad and a cut knob that jumps; the WAV reader; then each example's IR, wet level and time per call. `--render DIR` writes a 9-second test phrase (snare, kick, hat, a chord stab, plucks, a held chord, then the tail) dry and through each example, as WAV files. On an x86 PC the examples took 0.5-0.7% of one core, a 128-frame call 12-19 us on average and 25-41 us at the slowest. The S-4's Cortex-A72 cores are several times slower, so the real figures are for `clapcheck` on the S-4, which runs the CLAP form (`--clap-reverbs`):

```powershell
python device/user-plugins/clap/build_clap.py --zig C:\path\to\zig.exe --clap C:\path\to\clap\include --test --render C:\path\to\renders
```

```powershell
ssh root@S4_IP "mkdir -p /tmp/pdt/clap"; scp -r device/user-plugins/clap/clapcheck device/user-plugins/S4T_IRHALL_CLAP.torsoplugin root@S4_IP:/tmp/pdt/clap/
```

```powershell
ssh root@S4_IP "cd /tmp/pdt/clap && chmod +x clapcheck && ./clapcheck ./S4T_IRHALL_CLAP.torsoplugin/S4T_IRHALL_CLAP.clap --block 128 --input burst --seconds 4"
```

In the app they install like the pack's other plugins (s4tools' Plugins view, or the whole folder into `PLUGINS`), then pick one in an effect slot. IRVAST takes 6 MB for each copy and up to about three times that while a knob that changes the IR keeps moving (the IR playing, the one ringing out and the next one waiting) (the S-4 has about 907 MB and no swap, and the app uses about 480). The Pd form is on the S-4 (copied 2026-12-14), with S4T IR. To try one offline with the app's libpd, its knobs turned in real time:

```powershell
scp -r device/user-plugins/pdtest.py plugins/S4T_IRHALL.torsoplugin root@S4_IP:/tmp/pdt/
```

```powershell
ssh root@S4_IP "cd /tmp/pdt && sed -i 's/^log = off/log = on/' S4T_IRHALL.torsoplugin/settings.txt && python3 pdtest.py S4T_IRHALL.torsoplugin --realtime --input clicks --seconds 7 --set Mix=1@0.5 --set Decay=5.5@2.5 --set Level=-6@4; tail /tmp/S4T_IRHALL.log"
```

### Pd against CLAP

The same five reverbs in both forms, in the app, on 2026-12-14. Three test projects are the same but for the plugins' paths: **S4T IR PD** and **S4T IR CLAP** (the five in each form, as in S4T IR), and **S4T IR NONE**, the same project with no reverbs. All four tracks play a click every 2 s. Both forms were built with `timing = off`, the same engine and the same `settings.txt` values. `appbench.py` ran on the S-4 for 47 minutes, 10 runs in the order NONE, PD, CLAP, CLAP, PD, CLAP, PD, PD, CLAP, NONE. Each run restarts the app, loads the project, waits until every IR is built, then measures 60 s stopped and 60 s playing, and records the four tracks. Nobody touched the S-4, the SoC stayed at 1.5 GHz and 52-56 °C with no throttling, and the two NONE runs at either end read the same. `appbench_report.py` compares each PD run with the CLAP run next to it (4 pairs), with a 95% confidence interval. Three independent checks recomputed the figures from the raw data.

| | PD | CLAP | NONE | PD − CLAP |
|---|---|---|---|---|
| The 4 tracks' audio threads, stopped (% of a core) | 171.5 | 165.0 | 133.4 | **+6.5 ± 0.8** |
| The same, playing | 174.8 | 168.3 | 136.9 | **+6.5 ± 0.8** |
| Per track: T1 ROOM, T2 HALL, T3 PLATE, T4 SWELL + VAST | | | | +1.3, +1.3, +1.5, +2.5 |
| The app, all its threads (stopped) | 252.5 | 245.9 | 207.4 | **+6.6 ± 1.8** |
| JACK's load, stopped (%) | 71.8 | 70.5 | 57.9 | +1.4 ± 4.2; with alsa_out taken out **+3.5 ± 0.6** |
| JACK's load, playing (%) | 79.7 | 78.3 | 63.1 | +1.4 ± 5.5; with alsa_out taken out **+5.7 ± 2.5** |
| Xruns, stopped (events a minute) | 5.7 | 3.5 | 0 | **+2.2 ± 1.5** (PD more in all 4 pairs) |
| Xruns, playing (events a minute) | 19.4 | 15.2 | 0 | +4 ± 26 |
| Memory the project added (Pss, MiB) | 27.2 | 22.3 | 2.5 | +4.9 |
| IR builds at load, all five | 0.47 s, at once | 0.6 s, one by one | | |

- **The Pd form costs about 1.3% of a core more per reverb** (2.5% on T4, which has two), on the track's audio thread, stopped or playing. That is about 20% on top of what the reverbs cost (38% of a core on the four tracks against 32%). The extra is the same for a 0.7 s room as for a 9 s space, so it is a cost per plugin and not the reverb's: Pd calls the external every 64 samples where the app calls a CLAP plugin every 128, and runs its own DSP graph around it. It matches what an empty patch costs (TREMOLO, 1.9%, [above](#cpu-and-clicks)). The workers that build the IRs added 0.1% each while they waited; they now sleep until a knob wakes them, or 0.25 s, and take 0.012% (S4T IR on the S-4, 2026-12-14).
- **JACK's load is 3.5 points higher with PD** (stopped; about 5.7 playing, less sure) once the USB bridge is accounted for. The paired figures alone show no difference, because alsa_out, the bridge that carries the S-4's audio to the computer and runs in JACK's cycle (about 3% of a core), quit more often in the PD runs: in runs 05 and 07 while JACK settled after the restart, before the project loaded, and in 08 during the stopped minute. With it, JACK's load reads 3.4-4.3 points higher. The report fits the load on the form, the share of each phase alsa_out ran and the run's place in the order. `appbench.py` now reruns a run whose alsa_out quit before the load.
- **Both forms click while playing with all five reverbs**: about 15-19 xrun events a minute, against none for NONE. They fall on a 2-s rhythm through stopped and playing alike, so some periodic peak in the S-4 tips the cycle over once the reverbs have used up the headroom. Stopped, PD had slightly more (about 6 a minute against 3.5). JACK's xrun callback comes 2-3 times for one xrun, and alsa_out quitting brings a burst of 12-30, so the report counts callbacks within 50 ms once. **Loading** a PD project brought a burst of xruns (10-23 callbacks within 0.15 s) when the app made the five Pd plugins, in every PD run; the CLAP form had none there.
- **They sound the same.** Over the first click and its tail (about 2 s, the only stretch that lines up to the sample between runs), PD against CLAP differs by 71-78 dB under the signal per track, as two runs of one form do (71-83 dB), with no delay between them; the third-octave bands match within 0.001 dB, against 4.5 dB with NONE. The S-4 isn't bit-exact even without plugins: two NONE runs differ by 83 dB. Later clicks don't line up: the S-4 spaces them 95,872 to 96,001 samples apart, differently in each run.
- **The recordings have a few glitches:** a 256-frame JACK period held twice, the one before it lost, 9 times in 6 of the 8 reverb runs, in both forms. Those checked (runs 03 and 05) fall on xruns of the recording phase. The recorder (`jackrec.py`) is Python inside JACK's cycle, so they may be the recording's, not the S-4's own output.
- **Memory:** PD adds 27 MiB to the app, CLAP 22 MiB (Rss 25.4 against 20.6), and NONE 2.5. The Pd form's extra is about 1 MiB for each Pd instance.
- **Building the IRs:** each Pd IR takes longer by the clock (ROOM 55 against 25 ms, VAST 400 against 365 ms), because all five build at once on low-priority workers beside the audio threads; together they are ready sooner (0.47 s against 0.6 s). A project is ready in about 9 s either way, most of it the project browser.

So the Pd form, the one whose knobs work, costs about 1.3% of a core and 1 MiB more per reverb. Five convolution reverbs on four tracks are too much for this project while it plays, in either form. A lighter load wasn't measured playing; one IRHALL alone, silent, didn't move JACK's load (above).

To run it again: `build_clap.py --clap-reverbs` and `make_test_projects.py` for the plugins and the projects, [panel-shim](../panel-shim/README.md)'s files in `/tmp/s4shim`, then on the S-4, with the five reverbs' folders of both forms in `/tmp/ab/install` (installed while no project is loaded):

```powershell
ssh root@S4_IP "cd /tmp/ab && nohup python3 appbench.py --out /data/appbench --install /tmp/ab/install > appbench.out 2>&1 &"
```

Then copy `/data/appbench` (about 140 MB with the WAVs) to the computer and read it with numpy:

```powershell
python device/user-plugins/appbench_report.py C:\path\to\appbench --out C:\path\to\appbench\report.md
```

## Test plugins and projects

The test plugins stay in this folder and aren't part of the pack:

- **S4T_PROBE** tries the parts of the format listed above and prints everything it gets to the log.
- **S4T_LAB** (an effect) prints what reaches the slot: adc~ channels 3-8, MIDI clock and raw bytes, CCs, bends, aftertouch, program changes and notes; echoes each note a fifth up with `[noteout 1]`; and tries a knob with `value`, a knob with two `mode`s, and a stored knob.
- **S4T_LFO** puts a 1 Hz sine on a USER modulator's output (it showed that the S-4 reads a modulator's audio as its value).
- **S4T_MODPROBE** (a modulator) prints its `adc~ 1`-`6` at load and for 3 s after PLAY.
- **S4T_CLAPPROBE**: the CLAP probe ([above](#clap-plugins)).
- **S4T_IRROOM_CLAP** to **S4T_IRVAST_CLAP**: the convolution reverbs' CLAP form, written by `build_clap.py --clap-reverbs` ([above](#convolution-reverbs-s4t-ir)). The reverbs themselves are in the pack.

`make_test_projects.py BASE OUT` writes the test projects from a small base project (S4T TIMING):

- **S4T PLUGIN:** the tremolo in COLOR on all four tracks (both `plugin_path` forms), with a sustained chord as the sample so the tremolo is heard.
- **S4T HIDDEN:** T1's FILTER is MODES, T2's modulator 1 is BLEND, on the base project's click.
- **S4T PROBE:** the probe as T1's MATERIAL, T2's COLOR and T3's modulator 1.
- **S4T FX:** the first effects on the chord: T1 TREMOLO, T2 CRUSH, T3 COMB, T4 TAPE (all in COLOR), and FREEZE in T4's SPACE, every knob stored.
- **S4T LAB:** T1's MATERIAL is S4T SYNTH (play it on MIDI channel 1), T2's COLOR is S4T LAB, T3's modulator 1 is S4T LFO mapped to T3's DISC level, T4 has a stereo tremolo (stored values) and FREEZE.
- **S4T LAB2:** T1's MATERIAL is S4T WAVE (MIDI channel 1) into CHORUS and VERB; T2 plays the chord into SHIFT (+12 with feedback, a shimmer) and VERB; T3 plays it into RING, with S4T STEPS as modulator 1 mapped to RING's Note and S4T MODPROBE as modulator 2; T4's MATERIAL is S4T SYNTH (MIDI channel 4) into VERB. In the app (2026-12-05): WAVE loads in about 0.1 s (filling its table) and plays; CC 47 (MATERIAL knob 2, Position) brightened it (f~ 545 → 1006). SYNTH played on channel 4, SHIFT shimmered, and STEPS stepped RING through an 8-step pattern each second (120 BPM, 1/16), which went flat when its Amount knob (CC 20 on channel 3) went to 0 and came back the same.
- **S4T LAB3:** T1's MATERIAL is S4T DRUM (MIDI channel 1) into a small VERB; T2's is S4T FM (MIDI channel 2) into a 3/16 ping-pong DELAY; T3 plays the chord into CLOUD an octave up; T4 plays it into a driven DELAY, then a slow CLOUD an octave down. In the app (2026-12-05) all of it played over MIDI and all four pictures loaded, but it clicked now and then ([CPU and clicks](#cpu-and-clicks)).
- **S4T IR PD:** the convolution reverbs on the click: IRROOM, IRHALL, IRPLATE and IRVAST in T1-T4's SPACE, and IRSWELL in T4's COLOR before IRVAST. No knob values are stored, so they start from their `settings.txt`. **S4T IR CLAP** is the same with the CLAP form (`S4T_IR*_CLAP`, from `build_clap.py --clap-reverbs`): the two differ only in the five `plugin_path` values. **S4T IR NONE** is the same without them (the base project's DEFORM and VAST in those slots), as a baseline. (S4T IR, from before, is S4T IR PD under its old name.)
- **S4T CLAP:** the first CLAP plugin, S4T CLAPPROBE, in COLOR on the chord: T1 free at 4 Hz, T2 synced to 1/8 notes, T3 at no depth with S4T LFO (modulator 1) mapped to its Depth, and T4 with it as MATERIAL. It plays silent: every knob reaches the plugin as 0, Gain included. **S4T CLAP2** is the same with S4T_CLAPPROBE2, the probe that also dumps raw events.

The projects and the plugins are on the S-4 (copied 2026-12-05). On 2026-12-19 the test plugins were taken off it (S4T_CLAPPROBE, CLAPPROBE2, LAB, LFO, MODPROBE, PROBE and the five `S4T_IR*_CLAP`; a copy is kept off the S-4), so only the pack's 21 are in `/data/PLUGINS`: the projects that used a test plugin (S4T PROBE, LAB, LAB2, CLAP, CLAP2 and IR CLAP) now load with those slots saying "Plugin not found". Copy a test plugin back from this folder (or `build_clap.py`) to use one again. To undo it all, delete the `S4T_*.torsoplugin` folders in `/data/PLUGINS` and the `S4T PLUGIN`, `S4T HIDDEN`, `S4T PROBE`, `S4T FX`, `S4T LAB`, `S4T LAB2`, `S4T LAB3`, `S4T CLAP`, `S4T CLAP2`, `S4T IR`, `S4T IR PD`, `S4T IR CLAP` and `S4T IR NONE` projects.

```powershell
scp -r plugins/S4T_TREMOLO.torsoplugin root@S4_IP:/data/PLUGINS/
```

```powershell
ssh root@S4_IP "grep -E 'Pd:|PureData|Plugin|parameter|Bound control' /tmp/torso/latest/torso.log | tail -40"
```

## In s4tools, and what's next

**In s4tools:**

- **Plugins** installs the pack with no SSH: in USB storage mode it writes `PLUGINS/<NAME>.torsoplugin/` and the empty `__torso_experimental_mode__` at the drive's top (`js/pack.js`, through the same File System Access code as Build's export in `js/s4drive.js`). The S-4 then needs a restart.
- **Build** offers the plugins as USER devices in each slot, storing every knob's value, and writing a project installs the plugins it uses.
- **Live** names a plugin's knobs and drives them with the CCs above. It takes the names and ranges from `pack.json`; a plugin that isn't there gets faders named KNOB 1 onward (10 in SPACE, 8 in a modulator, 16 in the other slots: `U.liveKnobs` in `js/user.js`) that send the same CCs. They work, but show the CC's 0-127, not the knob's name and value.

**Next:**

- **Build:** MODES, BLEND and the RANDOM modulator's MIDI button, behind an "experimental" switch.
- **More Pd plugins:** a gate sequencer or arpeggiator (with a BPM knob, as STEPS and DELAY do, until a clock reaches a plugin), a vocoder; more of Pd's own documented examples (BSD).
- **Tempo from s4tools:** a plugin can't hear the S-4's tempo, but s4tools knows the project's: when it installs or edits a project it can store that tempo in every BPM knob (DELAY, STEPS).
- **CLAP plugins** ([above](#clap-plugins)), once the S-4 connects their knobs (or as Pd externals now), open compiled DSP under permissive licences: Airwindows (MIT, hundreds of effects) and Mutable Instruments' Eurorack code (MIT: Plaits, Rings, Clouds). GPL projects (Surge, Vital, Dexed) would need the pack under the GPL.
