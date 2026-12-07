# USER plugins and the S-4's hidden devices

The S-4 app (OS 2.2.0) runs Pure Data patches as a **USER device in any slot**, once its experimental mode is on. It also runs CLAP plugins, but in OS 2.2.0 their knobs don't reach them (below). The first one, **S4T TREMOLO**, ran on 2026-12-05: its knobs work, and modulators drive them like any other device's knobs. A probe plugin then mapped the rest of the format, and an effects pack followed (below). None of this is documented by Torso. Everything here comes from the app's log, its strings, a trace of the files it looks up, and tries on the S-4.

## Experimental mode

An empty file **`/data/__torso_experimental_mode__`**, then restart the app (`echo s4_app > /tmp/s4_service`, or power-cycle). The log says "EXPERIMENTAL MODE ON". Delete the file and restart to turn it off. It's a plain file on the drive the computer sees in storage mode, so no SSH is needed.

What it turns on (seen on the S-4, 2026-12-05):

- **USER in every device slot,** with a PATCH BROWSER of the plugins in `/data/PLUGINS`. In the log, every pick from it (2026-12-06) came after CTRL held and the slot's button pressed twice. That is the device-type menu: with CTRL held, the slot's button opens it at the slot's type, each further press moves down (wrapping), and letting go of CTRL picks the highlighted type (BACK doesn't cancel). USER in a slot with no plugin opens the PATCH BROWSER. [device/panel-shim](../panel-shim/README.md) does all of it over SSH: `s4panel.py plugin color S4T_CRUSH`, or `s4panel.py plugin mod1 S4T_STEPS` for a modulator (MOD held and a shape button picks modulator 1-4; its triangle opens the MODULATION SOURCE menu, where USER opens the same browser). Once a slot has a plugin, switching its device type away and back to USER brings the same plugin back. **CLEAR + triangle unloads it** and lets the browser pick another (found by hand, 2026-12-06; the log shows only CLEAR held, then the next pick loading). **The slot keeps its knob values** across a swap: S4T FREEZE, picked after FM, was bound FM's x0.5, 0.35 and 0.4. **CLEAR + turning a knob** sets it to the default the plugin declares.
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
- **`states`** (a list of names) makes a stepped choice: the screen shows the names, and the patch gets the position, 0 for the first. **The names can't be numbers:** `states 0.5 1 2` is refused ("Invalid parameter states value"), so S4T FM says `x0.5 x1 x2`. Declare `states` without `min` and `max`, as S4T STEPS and DELAY do.
- `curve` and `value` are accepted; what `curve` does on screen wasn't seen, and `value` doesn't set the knob. **`mode`** and **`modes`** are refused ("Invalid parameter field"). A text `default` gives 0.
- A message that starts with the label itself (no `list`) is ignored.

**A knob with no stored value starts at its minimum,** not at its `default` (2026-12-05). The probe got `Rate_values: 1 1` for a Rate declared with min 1 and default 6, and turning the knob moved it up from 1. In the first S4T FX project that left Depth and every Mix at 0, so all four tracks played dry. **A project should store every knob's value** (below, "In the save"): S4T LAB's stored knob arrived with its value, and a declared `value` changed nothing. **A plugin picked from the browser gets the same:** every knob at its minimum (2026-12-06, after a restart: DRUM and two FMs picked fresh, every "Bound control" value 0, and the FMs, at Level 0, silent on every channel). S4T PROBE, picked from the browser on T2 (2026-12-06), got its knob values once, 8 ms after it loaded (Rate 1, its minimum; Shape and Level 0), and not again when PLAY was pressed; after a restart the S-4 restored such a pick with every knob at 0, Octave (minimum -2) included. So the S4T plugins hold the values that arrive in their first 50 ms: if each is at its minimum, 0 or its declared default, a fresh or restored pick, they keep their own starting values instead (`FX` in `make_plugins.py`). The screen then shows the minimum until a knob is turned, and the first turn jumps to where the knob is. Stored values (any one above its minimum) apply as before. S4T STEPS, a modulator built without `FX`, doesn't do this yet. The log's "Bound control … value:" line isn't otherwise a guide: it shows stale or garbled numbers.

**MIDI CCs move a USER device's knobs,** on the track's channel, with the same CC numbers as the slot's own device: **knob n is the slot's first CC + n - 1.** Measured on the S-4: MATERIAL (from CC 46), COLOR (from CC 94) and SPACE (from CC 110). The slots' first CCs are MATERIAL 46, GRANULAR 62, FILTER 78, COLOR 94 and SPACE 110, 16 apart, so all 16 knobs fit. **A USER modulator's knob k** in modulator slot n is CC 14 + (n - 1) × 8 + k - 1, as for the built-in modulators (measured for modulator 1). s4tools' Live can drive plugin knobs as it drives the built-in devices.

**What the patch gets when a knob turns,** or a modulator moves it:

- **`r <Label>`:** one value, already scaled to min-max.
- **`r <Label>_values`:** two values, left and right. They differ when a modulator runs in stereo or split mode, so a stereo effect should read these: `[r Rate_values]` → `[unpack f f]`.
- **`r <Label>_mode`:** a symbol (empty so far). What it carries is not known yet.

**Actions** are the device page's buttons, declared the same way to `_torso_action` (fields `index`, `states`, `default`, `value`; up to 8). **Index 0 is the triangle button, index 1 the square button.** With `states OFF ON` the triangle toggles; the square sends a value when pressed. The value goes to `r <Label>`.

**Other receivers** (tried with the probe, 2026-12-05):

- `_torso_track`: the track number as a symbol, at load.
- `_playhead`: a list, `playing 1` or `playing 0`, about 1,000 times a second: `[r _playhead]` → `[list trim]` → `[route playing]` → `[change]`. No position or tempo.
- **No clock reaches a plugin** (S4T LAB, 2026-12-05). JACK feeds the S-4's clock into every track's `in_5`/`in_6`, but a plugin's `adc~ 3`-`8` read 0, and `[midirealtimein]` and `[midiin]` get nothing. Nor does a USER modulator's (S4T MODPROBE in LAB2: `adc~ 3`-`6` read 0, `adc~ 1`-`2` only a faint signal around 0.00005). A plugin that needs a tempo takes a BPM knob and restarts when `_playhead` says `playing 1` (S4T STEPS does).
- `_torso_array`: `list <arrayname>` registers a Pd array ("Received array … of size N"); the symbol form doesn't. The save still had `"array_data": []`, so keeping a pattern in the project doesn't work yet.
- `_torso_gui`: the app reads it, but nothing tried was valid ("Invalid GUI data").
- **MIDI:** `[notein]` gets the notes on the track's channel (channels 1-4 for tracks 1-4) in MATERIAL and effect slots: a held note froze S4T FREEZE in a SPACE slot, played over MIDI into the running app. A USER modulator got none. **`[ctlin]` gets the CCs the app doesn't use itself** (CC 1 on channel 2 reached S4T LAB on T2), so a plugin can have controls beyond its 16 knobs. A patch's `[noteout 1]` didn't play track 1; where its notes go is not known.

Each device runs its own Pd instance, so two copies of a plugin don't share receivers.

**The screen.** Without a picture of its own, the device shows the default `user.frag` shader (the triangles). **A `<NAME>.glsl` in the plugin's folder replaces it.** The shader gets `uniform`s `resolution`, `amplitude`, `energy`, `time` and `param1`-`param16` (the knobs, apparently 0-1), with `in vec2 uv` (y is 1 at the top) and `out vec4 color`. `make_plugins.py` has six examples.

**In the save,** the slot's `user` holds `param1`-`param16` (`value` in the control's own units, and `mode`), `action1`-`action8` (`value`), `plugin_path` and `array_data`. A USER modulator's has `param1`-`param8` and `action1`-`action3`.

**A USER modulator's output is its `dac~`** (S4T LFO, 2026-12-05): a 1 Hz sine on `dac~ 1 2`, mapped to T3's DISC level, moved T3's level. Map it in a project as `"modulator_mappings": {"material": {"disc": {"level": {"0": {"value": 0.5, "mode": 0}}}}}` ("0" is modulator 1). **A USER device's knob is mapped as `{"color": {"user": {"param1": {"0": …}}}}`** (the slot, `user`, then `param1`-`param16`): S4T STEPS moved S4T RING's Note that way in LAB2. Its Pd instance seemed to get its messages (`_torso_track`, knob values) only once the S-4 started playing.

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

## The effects pack

Written in Python with `pdpatch.py` (a small Pd patch builder) by **`make_plugins.py`**, which writes each `<NAME>.torsoplugin` folder (the patch, its picture and `metadata.json`) into [plugins/](../../plugins) at the top of the repository, with `pack.json`: each plugin's knobs, ranges and defaults, which s4tools reads. The test plugins stay in this folder. Every knob follows the S-4's stereo modulation per channel (`<Label>_values`).

| Plugin | Knobs (and buttons) |
|---|---|
| **S4T_TREMOLO** | 1 Rate 1-20 Hz, 2 Depth, 3 Shape SINE / TRI / SQUARE, 4 Phase (the right channel's offset). A MIDI note restarts the cycle. |
| **S4T_CRUSH** | 1 Bits 1-16, 2 Down (sample-rate divider 1-32), 3 Drive 0-24 dB (the level is compensated), 4 Mix. |
| **S4T_COMB** | A tuned comb resonator. 1 Note 24-84, 2 Feedback, 3 Damp, 4 Mix. MIDI notes on the track's channel set the note. |
| **S4T_FREEZE** | Repeats the last moment. 1 Length 20-1000 ms, 2 Decay, 3 Mix. The triangle button freezes; so does a held MIDI note. |
| **S4T_TAPE** | 1 Wow, 2 Flutter, 3 Drive (soft saturation), 4 Tone (700 Hz to 18 kHz), 5 Mix. |
| **S4T_RING** | A ring modulator. 1 Note 24-96, 2 Fine (±1 semitone), 3 Shape SINE / SQUARE, 4 Mix. MIDI notes on the track's channel set the note. |
| **S4T_CHORUS** | Two swept delay voices per channel. 1 Rate 0.05-5 Hz, 2 Depth, 3 Width (the right channel's sweep offset), 4 Mix. |
| **S4T_SHIFT** | A pitch shifter after Pd's own example G09 (BSD): two windowed delay taps. 1 Pitch -24 to +24 semitones, 2 Fine, 3 Window 20-150 ms, 4 Feedback (at +12, a shimmer that climbs in octaves), 5 Mix. MIDI notes set Pitch from C4. About 3% of one core. |
| **S4T_VERB** | Freeverb's tuning (Jezar's public-domain reverb): eight damped combs, then four allpasses per side. The input is mono, so one bank of combs serves both sides (left their sum, right the even ones minus the odd ones). 1 Size, 2 Damp (both follow the left channel's modulation), 3 Width, 4 Mix, 5 Pre-delay 0-100 ms. The triangle button freezes the tail. About 3.5% of one core. |
| **S4T_DELAY** | A ping-pong tape delay. 1 BPM 40-240, 2 Div (1/2, 1/4, 3/16, 1/8, 1/8T, 1/16), 3 Feedback, 4 Ping (0: two separate delays; 1: the input starts left and bounces), 5 Tone (a low-pass in the loop, 500 Hz-16 kHz, with a fixed low cut at 80 Hz), 6 Drive (saturation that squashes loud repeats), 7 Wobble (tape wow on the time), 8 Mix. A new time glides like tape. The triangle button holds the loop: input off, feedback 1, filters bypassed, so it neither fades nor grows. No clock reaches a plugin, so BPM is a knob: s4tools can store the project's tempo in it. About 3% of one core. |
| **S4T_CLOUD** | A granular cloud. The input is recorded round and round into a 4 s buffer; eight grain voices replay smooth-windowed pieces of it. 1 Position (how far back, up to 3.4 s), 2 Size 20-500 ms, 3 Density 1-50 grains a second, 4 Pitch ±24 semitones, 5 Spray (random position), 6 Wander (random pitch per grain, up to ±12 semitones), 7 Width (random stereo placement), 8 Feedback (the cloud back into the buffer), 9 Mix. The triangle button freezes the buffer, and the grains keep playing what's in it. A grain voice computes only while its grain plays: about 2.5-3% of one core. |
| **S4T_SYNTH** | For MATERIAL: a six-voice synth played by MIDI notes on the track's channel. 1 Wave (saw to square), 2 Detune, 3 Cutoff, 4 Reso, 5 Env (filter envelope), 6 Attack, 7 Decay, 8 Sustain, 9 Release, 10 Glide, 11 Sub, 12 Noise, 13 Spread, 14 Level, 15 Octave, 16 Velocity. Knobs are 0-1, mapped inside to musical ranges. A voice computes only from its note until its release ends: about 4% of one core with four notes held, 1.5% idle. Pd's Moog-style `bob~` filter took six times as much as `vcf~`, so it uses `vcf~`. |
| **S4T_WAVE** | For MATERIAL: a six-voice wavetable synth. Four banks of eight single-cycle frames (BASIC: sine, triangle, saw, then narrowing pulses; VOCAL: the vowels a-e-i-o-u; ORGAN: drawbar mixes; SYNC: a hard-sync sweep), made by `make_plugins.py` from band-limited harmonics and filled into a table at load. 1 Table, 2 Position (through the bank, crossfaded), 3 Sweep (the envelope moves the position, -1 to 1), 4 Detune (a second oscillator), 5 Cutoff, 6 Reso, 7 Env, 8 Attack, 9 Decay, 10 Sustain, 11 Release, 12 Glide, 13 Spread, 14 Level, 15 Octave -2 to +2, 16 Velocity. About 4.5% of one core with four notes held, 1.5% idle. |
| **S4T_FM** | For MATERIAL: a six-voice FM synth. A sine modulator at 1 Ratio (0.5, 1, 1.5, 2, 3, 4, 5, 6, 7: x0.5 adds a tone an octave down, x1.5 a fifth) plus 4 Fine (up to one more, for bells) bends the carrier's phase by 2 Index; 3 IdxEnv lets each note's envelope add to the index, so notes start bright and mellow. Then the same filter and envelope as SYNTH: 5 Cutoff, 6 Reso, 7 Env, 8 Attack, 9 Decay, 10 Sustain, 11 Release, 12 Glide, 13 Spread, 14 Level, 15 Octave, 16 Velocity. Its output is doubled, since two sines alone came out about 6 dB under SYNTH: a loud four-note chord now just reaches full scale at Level 0.8. Silent until notes arrive on the track's channel. About 3.5% of one core with four notes held, 1.5% idle. |
| **S4T_DRUM** | For MATERIAL: a drum synth, by note name on the track's channel: **C kick, D snare, F# closed hat, A# open hat** (a closed hat chokes the open one), and **every other note a tom at its own pitch**, so toms play tunes. Kick: a sine with a pitch drop and saturation (1 Tune 30-90 Hz, 2 Decay, 3 Punch, 4 Drive). Snare: two sines and filtered noise (5 Tune, 6 Decay, 7 Snap). Hats: six square waves and noise through a high-pass, after the classic analogue hat (8 Tone, 9 closed Decay, 10 open Decay). Toms: 11 Decay, 12 Bend. 13 Spread (hats right, toms either side), 14 Level, 15 Velocity, 16 Tune (±12 semitones for everything). Each part computes only while it sounds: about 2.3% of one core on a busy pattern, 1.5% idle. |
| **S4T_STEPS** | A USER **modulator**: a random step sequence, Turing-machine style. 1 BPM 40-240, 2 Div 1/4-1/32, 3 Length 2-16, 4 Change (the chance a step is replaced each time round), 5 Smooth (slew), 6 Seed (picks the pattern, so a project brings it back), 7 Amount, 8 Offset. No clock reaches a plugin, so it runs at its BPM knob and restarts from step 1 when the S-4 starts playing. |

In the app (2026-12-05), recorded with `jackrec.py` while the knobs were set over MIDI: the tremolo pulsed, the crusher brightened (f~ 260 → 1300), the comb rang and the tape saturated.

**Test plugins:** S4T_PROBE tries the parts of the format listed above and prints everything it gets to the log. **S4T_LAB** (an effect) prints what reaches the slot: adc~ channels 3-8, MIDI clock and raw bytes, CCs, bends, aftertouch, program changes and notes; echoes each note a fifth up with `[noteout 1]`; and tries a knob with `value`, a knob with two `mode`s, and a stored knob. **S4T_LFO** puts a 1 Hz sine on a USER modulator's output (it showed that the S-4 reads a modulator's audio as its value). **S4T_MODPROBE** (a modulator) prints its `adc~ 1`-`6` at load and for 3 s after PLAY.

**Porting.** The S-4 has Pd vanilla and nothing else: no externals, no compiler. A port is either a Pd vanilla patch (Freeverb and Pd's own BSD examples went that way) or, later, a CLAP plugin built on another computer (below). Code under the MIT licence or public domain can go into a paid pack; GPL code can't without publishing the pack's source.

**Testing offline: `pdtest.py`** runs a plugin on the S-4 through the app's own libpd (`/usr/lib/libpd-multi.so`), without touching the app. It declares the controls the way the app does, plays a chord, clicks or silence through the plugin, and prints peak, RMS and f~ (a brightness reading) per channel per half second. Pd errors fail it.

```powershell
scp -r device/user-plugins/pdtest.py plugins/S4T_CRUSH.torsoplugin root@192.168.1.55:/tmp/pdt/
```

```powershell
ssh root@192.168.1.55 "cd /tmp/pdt && python3 pdtest.py S4T_CRUSH.torsoplugin --set Down=8@0.5 --set Bits=3@1 --seconds 2"
```

`--set Label=L,R`, `--action Label=V` and `--note N[:VEL]` take `@T` for a time in seconds; a note takes `+DUR` for its length. `--loop S` repeats the notes every S seconds, for a pattern. `--input chord|clicks|silence`, `--silence-after S`, `--start min` (every knob at its minimum, as in the app without stored values), `--block N` (frames per call; the app uses 128). Each row ends with its slowest call, and the run with the CPU time the patch used: its own thread's time, so the moments the app's real-time threads have the cores don't count (the clock time is in brackets).

**Testing in the app: `jackrec.py`** records the running app's own audio on the S-4, as a JACK client, while it plays MIDI into the app (the same way as [device/thresh](../thresh/README.md)). No computer audio, no cable. The app's JACK clients are `track1`-`track4` (`out_1`, `out_2`), `mix` (`out_1`-`out_10`: the main pair, then each track's pair) and **`clock`**. `clock:out_1` is a ramp from 0 to 1 for each beat and `clock:out_2` counts beats; both feed every track's `in_5` and `in_6`, and run while the S-4 is stopped. A plugin that could read them would be in sync: S4T LAB checks whether they reach `adc~ 3`-`6`.

```powershell
ssh root@192.168.1.55 "cd /tmp/pdt && python3 jackrec.py --ports track1:out_1,track1:out_2 --tap 16:24@0.1 --cc 1:95:127@1 --tap 16:24@3.5 --seconds 4 --env"
```

That presses PLAY (a tap of note 24 on channel 16), turns T1's COLOR knob 2 up at 1 s, stops at 3.5 s, and prints each port's level, brightness and a 50 ms level line. `--note CH:NOTE:VEL@T+DUR` holds a note; `--out FILE.wav` keeps the audio. Connecting its ports to the app now and then costs the app an xrun (2 in about 8 runs).

All five passed on 2026-12-05: no Pd errors, levels close to dry at the defaults, and each knob moved the readings the way it should.

## CPU and clicks

Debug mode's RT% is JACK's DSP load: how much of each 5.33 ms cycle (256 frames at 48 kHz) the app needs. A cycle that runs past 100% drops out for a moment: a click (an xrun). **`jackload.py`** watches both from inside the S-4, as a JACK client with no ports, without touching the app:

```powershell
ssh root@192.168.1.55 "cd /tmp/pdt && python3 jackload.py --seconds 30 --every 50"
```

S4T LAB3, playing as it loads (2026-12-05): 74% on average, a floor near 72% with peaks of 84-92% about every 2 s, and an xrun every 4-16 s. What that showed:

- Every track's audio thread (`jack_track1`-`4`) reads about 50% of one core whatever its plugins do: T3 with one plugin the same as T1 with two. Most of it is the app's own work, and the plugins added 4-8% of one core per track. They still count: a track's time is part of every cycle.
- pdtest's old CPU figure was the clock time of its calls, which on a busy S-4 includes waiting while the app's real-time threads have the cores: 2.5 times the real figure. It now reports its thread's own CPU time.
- Every plugin costs about 1.5-2% of one core just to run (TREMOLO, nearly empty: 1.9%).
- In Pd an idle voice costs as much as a playing one. Synth voices, drum parts and grains are now subpatches with `[switch~]` (`Voice` in `make_plugins.py`, `Patch.sub()` in `pdpatch.py`) that compute only while they sound: idle DRUM 3.2 → 1.5%, idle FM 4.1 → 1.6%, CLOUD 4.4 → 3.1% and 3.9 → 2.4%. VERB shares one comb bank between its sides, 4.9 → 3.5%. The busiest LAB3 track's plugins went from about 8% to about 5% of one core.
- CLOUD restarts its recording every 4 s; that costs nothing measurable (no slower call at 4, 8 or 12 s).
- `jackrec.py` runs Python inside the real-time cycle: while it records, the S-4 clicks more (it did in the drum tests). Use it for tests, not while listening.

With the lighter plugins, LAB3 reloaded and playing the same way: 68% on average, a floor near 66%, peaks of 83-84%, and **no xruns in 90 s** (before: 74.5% average, peaks up to 92%, 4 xruns in 30 s). The S-4's own engine is still most of the load, so a heavier project can still click: keep the busiest track's plugins light.

## CLAP plugins

A `.torsoplugin` folder can hold `<NAME>.clap` instead of a patch; the app looks for it first. **The S-4 has no compiler, so a CLAP plugin is cross-compiled on a computer.** `clap/build_clap.py` does it with [zig](https://ziglang.org) (0.17.1) and the [CLAP SDK](https://github.com/free-audio/clap)'s headers (1.2.11, MIT), for `aarch64-linux-gnu` with glibc 2.36 (the S-4 has 2.41; zig carries every glibc's stubs, so no Linux toolchain is needed):

```powershell
python device/user-plugins/clap/build_clap.py --zig C:\path	o\zig.exe --clap C:\path	o\clap\include
```

**The app's host**, measured with S4T CLAPPROBE in the app on 2026-12-05 (projects S4T CLAP and S4T CLAP2):

- **Audio works.** The app loads `clap_entry`, takes the factory's first plugin, initialises, activates and runs it: four copies at once, for minutes, no crash or xrun. 48 kHz in **128-frame blocks**, one stereo input and one stereo output (32-bit float). An effect slot gets the track's audio (the chord read RMS 0.17 on the way in); a MATERIAL slot gets silence in. The host calls itself "S-4" by "torso electronics", CLAP 1.2.5.
- **It asks the plugin only for `clap.params`**: never `clap.audio-ports`, `clap.state` or `clap.note-ports`. It offers the plugin only `clap.thread-check` (no `clap.log`), though its strings name more.
- **The knobs aren't connected.** It reads the parameters ("Found 4 parameters"), then sends every one as a `CLAP_EVENT_PARAM_VALUE` in every block, and every value is **0.0**: whatever the project stores, after the knobs are turned over MIDI, and below a parameter's minimum (Rate's is 0.1). The events are well formed (the raw bytes: size 56, type 5, the right ids, port 0, value 0). For a Pd patch the log binds each knob ("Bound control index 0 ('param1')"); for a CLAP plugin it binds none. So it is in the app, and a plugin can't work around it from its parameters.
- **No transport** (`process->transport` is NULL, `steady_time` -1), **no notes and no MIDI** events, and a modulator mapped onto a CLAP knob sent nothing either.

So **in OS 2.2.0 a CLAP plugin runs but can't be controlled**: Pd patches are the way to make plugins for now. Once Torso connects the knobs, CLAP builds are ready to go (`build_clap.py`, `clapcheck`). A CLAP plugin could still take settings from a file beside it, written by s4tools, but not live from the knobs.

**Never copy over a `.clap` the app has loaded:** the app maps the file into memory, and rewriting it in place can crash the app. Copy a changed plugin under a new folder name (S4T CLAP2 used `S4T_CLAPPROBE2.torsoplugin`), or load another project first.

**S4T_CLAPPROBE** (`clap/s4t_clapprobe.c`, 14 KB) is a stereo tremolo, 1 Rate, 2 Depth, 3 Sync (FREE or 1/4-1/32, locked to the host's transport if it sends one), 4 Gain, that writes everything the host does to `/tmp/s4t_clapprobe.log`: the extensions asked for and offered, sample rate and block sizes, ports and channels, input and output levels, the transport (tempo, beat position, playing), each kind of event (parameter values and modulation, notes, MIDI), and the raw bytes of the first events and of any parameter value that changes. The log stops growing after a few minutes.

**`clapcheck`** (`clap/clapcheck.c`) runs a CLAP plugin on the S-4 offline, the way `pdtest.py` runs a patch: it loads it as a host does, lists its parameters and ports, plays the test chord through it with a 120 BPM transport at the S-4's 256-frame blocks, and prints peak, RMS, f~ and CPU. The probe passed (2026-12-05): it loads from `/data/PLUGINS` (a FAT drive), and at Depth 1 the RMS fell to 0.61 of dry, as a full tremolo should; 0.7% of one core.

```powershell
scp device/user-plugins/clap/clapcheck device/user-plugins/S4T_CLAPPROBE.torsoplugin/S4T_CLAPPROBE.clap root@192.168.1.55:/tmp/pdt/clap/
```

```powershell
ssh root@192.168.1.55 "cd /tmp/pdt/clap && chmod +x clapcheck && ./clapcheck ./S4T_CLAPPROBE.clap --seconds 3 --set 1=1 --set 2=3@1.5"
```

`--set ID=VALUE[@T]` sends a parameter value (at T seconds), `--tempo BPM`, `--input chord|silence`.

## The test kit

- `make_test_projects.py BASE OUT` writes four projects from a small base project (S4T TIMING):
  - **S4T PLUGIN:** the tremolo in COLOR on all four tracks (both `plugin_path` forms), with a sustained chord as the sample so the tremolo is heard.
  - **S4T HIDDEN:** T1's FILTER is MODES, T2's modulator 1 is BLEND, on the base project's click.
  - **S4T PROBE:** the probe as T1's MATERIAL, T2's COLOR and T3's modulator 1.
  - **S4T FX:** the effects pack on the chord: T1 TREMOLO, T2 CRUSH, T3 COMB, T4 TAPE (all in COLOR), and FREEZE in T4's SPACE, every knob stored.
  - **S4T LAB:** T1's MATERIAL is S4T SYNTH (play it on MIDI channel 1), T2's COLOR is S4T LAB, T3's modulator 1 is S4T LFO mapped to T3's DISC level, T4 has a stereo tremolo (stored values) and FREEZE.
  - **S4T LAB2:** T1's MATERIAL is S4T WAVE (MIDI channel 1) into CHORUS and VERB; T2 plays the chord into SHIFT (+12 with feedback, a shimmer) and VERB; T3 plays it into RING, with S4T STEPS as modulator 1 mapped to RING's Note and S4T MODPROBE as modulator 2; T4's MATERIAL is S4T SYNTH (MIDI channel 4) into VERB. In the app (2026-12-05): WAVE loads in about 0.1 s (filling its table) and plays; CC 47 (MATERIAL knob 2, Position) brightened it (f~ 545 → 1006). SYNTH played on channel 4, SHIFT shimmered, and STEPS stepped RING through an 8-step pattern each second (120 BPM, 1/16), which went flat when its Amount knob (CC 20 on channel 3) went to 0 and came back the same.
  - **S4T LAB3:** T1's MATERIAL is S4T DRUM (MIDI channel 1) into a small VERB; T2's is S4T FM (MIDI channel 2) into a 3/16 ping-pong DELAY; T3 plays the chord into CLOUD an octave up; T4 plays it into a driven DELAY, then a slow CLOUD an octave down. In the app (2026-12-05) all of it played over MIDI and all four pictures loaded, but it clicked now and then (below).
  - **S4T CLAP:** the first CLAP plugin, S4T CLAPPROBE (above), in COLOR on the chord: T1 free at 4 Hz, T2 synced to 1/8 notes, T3 at no depth with S4T LFO (modulator 1) mapped to its Depth, and T4 with it as MATERIAL. It plays silent: every knob reaches the plugin as 0, Gain included (above). **S4T CLAP2** is the same with S4T_CLAPPROBE2, the probe that also dumps raw events.

The projects and the plugins are on the S-4 (copied 2026-12-05). To undo it, delete the `S4T_*.torsoplugin` folders in `/data/PLUGINS` and the `S4T PLUGIN`, `S4T HIDDEN`, `S4T PROBE`, `S4T FX`, `S4T LAB`, `S4T LAB2`, `S4T LAB3`, `S4T CLAP` and `S4T CLAP2` projects.

```powershell
scp -r plugins/S4T_TREMOLO.torsoplugin root@192.168.1.55:/data/PLUGINS/
```

```powershell
ssh root@192.168.1.55 "grep -E 'Pd:|PureData|Plugin|parameter|Bound control' /tmp/torso/latest/torso.log | tail -40"
```

## What it could become

- **Build:** USER in each slot with a plugin picker and its knobs, the plugin copied into the export, and an "experimental" switch that also writes the mode file. MODES, BLEND and MIDI TRIG behind the same switch.
- **Installing from s4tools, no SSH:** `js/s4drive.js` already writes projects to the S-4's drive in USB storage mode. The same can write `PLUGINS/<NAME>.torsoplugin/` and the empty `__torso_experimental_mode__` at the drive's root; the S-4 then needs a restart.
- **Live:** plugin knobs are MIDI CCs (above), so Live's knob pages can name and drive them.
- **More Pd plugins:** a gate sequencer or arpeggiator (with a BPM knob, as STEPS and DELAY do, until a clock reaches a plugin), a vocoder; more of Pd's own documented examples (BSD).
- **Tempo from s4tools:** a plugin can't hear the S-4's tempo, but s4tools knows the project's: when it installs or edits a project it can store that tempo in every BPM knob (DELAY, STEPS).
- **CLAP plugins** (above), once the S-4 connects their knobs, open compiled DSP under permissive licences: Airwindows (MIT, hundreds of effects) and Mutable Instruments' Eurorack code (MIT: Plaits, Rings, Clouds). GPL projects (Surge, Vital, Dexed) don't suit a paid pack.
