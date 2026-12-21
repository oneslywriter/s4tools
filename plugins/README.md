# The s4tools plugin pack

Twenty-one plugins for the Torso S-4: three synths and a drum synth for MATERIAL, sixteen effects (five of them convolution reverbs), and a modulator. They are Pure Data patches, which the S-4 runs as **USER** devices once its experimental mode is on; the convolution reverbs' patches load compiled code of their own for the heavy part. Each has up to 16 knobs, named on the S-4's screen, and all but STEPS draw their own picture there. The S-4's modulators move their knobs as they move any other device's, and the synths play from MIDI.

They are free, under the MIT licence, like s4tools. Experimental mode is not documented or supported by Torso. Everything here was found and tested on S-4 OS 2.2.0, and a later OS may change it.

1. [Installing](#installing)
2. [On the S-4](#on-the-s-4)
3. [The plugins](#the-plugins)
4. [CPU and clicks](#cpu-and-clicks)
5. [Known issues and limits](#known-issues-and-limits)
6. [Turning it off and removing them](#turning-it-off-and-removing-them)
7. [Making your own](#making-your-own)
8. [Licence](#licence)

## Installing

### With s4tools

1. Open [s4tools](https://slywriter.net/s4tools/) in Chrome or Edge and go to **Plugins**. It shows the pack, each plugin with its picture as the S-4 draws it and a demo to listen to.
2. Put the S-4 in **USB storage mode**.
3. Press **Install**. The first time, choose the S-4's drive itself (the one with PROJECTS and SAMPLES) and let the browser edit it. s4tools writes each plugin into the drive's `PLUGINS` folder and switches on experimental mode: an empty file, `__torso_experimental_mode__`, at the top of the drive. Each plugin then shows as installed, update (the drive has another version) or not installed.
4. Eject the drive, leave storage mode, and **switch the S-4 off and on**. It reads the plugins and the mode only when it starts.

The same view also downloads the pack as a zip, for a browser without folder access. Unzip it, then copy its `PLUGINS` folder and the experimental-mode file to the top of the drive (its README.txt and LICENSE.txt stay on the computer). Build installs plugins too: a project written to the S-4 brings the plugins it uses.

### By hand

1. Get the `S4T_*.torsoplugin` folders: from the zip, or from [this folder](https://github.com/oneslywriter/s4tools/tree/main/plugins) of the repository.
2. Put the S-4 in USB storage mode.
3. Copy the folders into `PLUGINS` at the top of the drive (make the folder if it isn't there). Keep their names: the S-4 wants `PLUGINS/S4T_VERB.torsoplugin/S4T_VERB.pd`, and so on.
4. At the top of the drive, make an empty file named exactly `__torso_experimental_mode__`: two underscores at each end and no extension. On Windows, check that it didn't become a `.txt`.
5. Eject the drive, leave storage mode, and switch the S-4 off and on.

**Updating:** copy the new folders over the old ones the same way, then restart the S-4. A plugin that is already loaded keeps its old copy until the S-4 restarts or the project is loaded again (the convolution reverbs' compiled part until the S-4 restarts).

## On the S-4

### Picking a plugin

The synths go in **MATERIAL**. The effects go in **GRANULAR, FILTER, COLOR or SPACE** (COLOR and SPACE are the ones tested most). Several copies can run at once, each with its own settings.

1. Hold **CTRL** and press the slot's button. The device-type menu opens with the slot's current type highlighted.
2. Still holding CTRL, press the slot's button again until **USER** is highlighted, then let go of CTRL. Letting go picks; BACK doesn't cancel. From the S-4's own device, USER is one more press in GRANULAR, COLOR and SPACE:

   | Slot | Its menu |
   |---|---|
   | MATERIAL | DISC, TAPE, POLY, USER, BYPASS |
   | GRANULAR | MOSAIC, USER, BYPASS |
   | FILTER | RING, MODES, USER, BYPASS |
   | COLOR | DEFORM, USER, BYPASS |
   | SPACE | VAST, USER, BYPASS |

3. In a slot with no plugin, USER opens the **PATCH BROWSER**. Press **triangle** (OPEN) on the USER folder, turn the **SELECT** knob to the plugin, and press **triangle** (SELECT). The browser lists the plugins by folder name, S4T_CHORUS to S4T_WAVE.

**STEPS goes in a modulator.** Hold **MOD** and press a shape button: triangle, square, hexagon or circle for modulator 1-4. On its page, **triangle** opens the MODULATION SOURCE menu, where **square** moves down, **hexagon** up and **circle** closes it with nothing changed. Pick **USER** with triangle, and the PATCH BROWSER opens as above.

### Swapping and resetting

- **CLEAR + triangle** on a plugin's page unloads it and opens the PATCH BROWSER for another, which starts as a fresh pick: its own starting values.
- Switching a slot's type away from USER and back brings the same plugin back.
- **CLEAR + turning a knob** sets it to the plugin's own default.

### Knobs when you pick a plugin by hand

The S-4 starts every knob of a plugin picked from the browser at its minimum, whatever the plugin asks for. So the plugins keep their own starting values until a knob is turned: they sound right straight away. The screen shows each knob at its minimum until you turn it, and the first turn jumps the value to where the knob is, near the bottom of its range. Turn it on up from there.

A project keeps the values you set. Projects from s4tools store every knob's value, so they open as set, unless every stored value looks like a fresh pick ([known issues](#known-issues-and-limits)).

### Playing them from MIDI

- **The synths** (SYNTH, WAVE, FM, DRUM) play from MIDI notes on the track's MIDI channel: 1-4 for tracks 1-4, unless the project sets others. They are silent until notes arrive.
- **Some effects take notes too:** COMB and RING tune to the note, SHIFT takes its pitch from it (counted from C4), FREEZE freezes while a note is held, and TREMOLO restarts its cycle on each note.
- **MIDI CCs** on the track's channel turn a plugin's knobs, with the slot's own CC numbers: knob n is the slot's first CC + n - 1. The first CCs are MATERIAL 46, GRANULAR 62, FILTER 78, COLOR 94 and SPACE 110. Knob k of a USER modulator in modulator slot n is CC 14 + (n - 1) × 8 + k - 1.
- **A knob with named states** (Shape, Div, Ratio, Table, Reverse...) spreads its states over CC 0-127, and the S-4's screen shows a CC between two states as the lower one. The plugins play the state the screen shows (since 2026-12-20; before, they played the nearer state, so the upper half of each step played the next one). A controller of your own should send each state's CC rounded up: state s of n is CC ceil(s × 127 / (n - 1)).
- **In s4tools,** Live shows a plugin's knobs by name and sends those CCs for you, each state on the CC the screen shows as that state. With a MIDI controller, keys you haven't learned play the track picked in Live (**Play notes on the S-4**, in the control map).

### The triangle button

On a plugin's page, the triangle button belongs to the plugin. It freezes VERB's tail, CLOUD's buffer and FREEZE's loop, and holds DELAY's loop. Press it again to let go.

### Also in experimental mode

Experimental mode also turns on two of the S-4's hidden devices: **MODES** in FILTER, a modal resonator (it works, and is still rough in places), and **BLEND** among the modulators. The RANDOM modulator gains a MIDI button, which probably restarts it on a MIDI note (not measured). The S-4's **debug mode**, in its settings, shows its CPU and memory use, which helps with plugins.

## The plugins

Knobs run 0-1 unless a range is shown. With the S-4's stereo modulation, an effect's knobs follow each side, except these, which take one value for both sides: TREMOLO's Shape and Phase, RING's Shape, CHORUS's Width, SHIFT's Window, VERB's Width and Pre, DELAY's BPM, Div, Ping and Wobble, CLOUD's knobs 1-7 and every knob of the convolution reverbs. VERB's Size and Damp and CLOUD's Feedback follow the left side only, as do all the knobs of SYNTH, WAVE and FM. DRUM and STEPS take one value for each knob.

### Synths (MATERIAL)

Six voices each, played by MIDI notes on the track's channel. Their knobs are 0-1, mapped inside to musical ranges. Their output ends in a soft limit, not a hard clip: at the starting values and velocity 100, one held note is about -25 dBFS RMS and a four-note chord peaks about -1.5 dBFS (FM -3.5) without clipping, and anything louder is rounded off below full scale (measured on the S-4, 2026-12-19; until then such a chord clipped).

| Plugin | Knobs |
|---|---|
| **S4T SYNTH** | An analogue-style synth. 1 Wave (saw to square), 2 Detune, 3 Cutoff, 4 Reso, 5 Env (the filter envelope), 6 Attack, 7 Decay, 8 Sustain, 9 Release, 10 Glide, 11 Sub, 12 Noise, 13 Spread, 14 Level, 15 Octave -2 to +2, 16 Velocity. |
| **S4T WAVE** | A wavetable synth: four banks of eight single-cycle frames. BASIC is sine, triangle, saw, then narrowing pulses; VOCAL the vowels a-e-i-o-u; ORGAN drawbar mixes; SYNC a hard-sync sweep. 1 Table, 2 Position (through the bank, crossfaded), 3 Sweep -1 to 1 (the envelope moves the position), 4 Detune (a second oscillator), 5 Cutoff, 6 Reso, 7 Env, 8 Attack, 9 Decay, 10 Sustain, 11 Release, 12 Glide, 13 Spread, 14 Level, 15 Octave -2 to +2, 16 Velocity. |
| **S4T FM** | Two sines: a modulator bends the carrier's phase. 1 Ratio x0.5 to x7 (x0.5 adds a tone an octave down, x1.5 a fifth), 2 Index, 3 IdxEnv (each note's envelope adds to the index, so notes start bright and mellow), 4 Fine (up to one more on the ratio, for bells), 5 Cutoff, 6 Reso, 7 Env, 8 Attack, 9 Decay, 10 Sustain, 11 Release, 12 Glide, 13 Spread, 14 Level, 15 Octave -2 to +2, 16 Velocity. |
| **S4T DRUM** | A drum synth, by note name: **C kick, D snare, F# closed hat, A# open hat** (a closed hat chokes the open one), and every other note a tom at its own pitch, so toms play tunes. Kick: 1 KickTune 30-90 Hz, 2 KickDecay 50-1500 ms, 3 KickPunch, 4 KickDrive. Snare: 5 SnareTune 120-400 Hz, 6 SnareDecay 50-600 ms, 7 SnareSnap. Hats: 8 HatTone, 9 HatDecay 10-300 ms (closed), 10 OpenDecay 100-1500 ms. Toms: 11 TomDecay 50-1500 ms, 12 TomBend. 13 Spread (hats right, toms either side), 14 Level, 15 Velocity, 16 Tune ±12 semitones (everything). Its output ends in a soft limit, so hits that land together bend toward full scale instead of clipping. At the starting values and velocity 100 the kick peaks about -2.5 dBFS (measured on the S-4, 2026-12-19), and the closed hat still sounds well under it. |

### Effects (GRANULAR, FILTER, COLOR, SPACE)

| Plugin | Knobs |
|---|---|
| **S4T VERB** | Freeverb, a stereo reverb. 1 Size (how long the tail is, at about the same loudness), 2 Damp, 3 Width, 4 Mix (0 dry, 0.5 dry and reverb both at full level, 1 reverb only; it starts at 0.2), 5 Pre (pre-delay) 0-100 ms. Triangle freezes the tail. |
| **S4T DELAY** | A ping-pong tape delay. 1 BPM 40-240, 2 Div (1/2, 1/4, 3/16, 1/8, 1/8T, 1/16), 3 Feedback 0-0.95, 4 Ping (0: two separate delays; 1: the input starts left and bounces; the repeats are as loud either way), 5 Tone (a low-pass in the loop, 500 Hz to 16 kHz), 6 Drive (squashes loud repeats), 7 Wobble (tape wow on the time), 8 Mix (as VERB's: the dry sound stays whole up to 0.5; it starts at 0.2). The loop cuts only below 50 Hz, so the repeats keep the bass. A new time glides like tape. Triangle holds the loop: it neither fades nor grows. |
| **S4T CLOUD** | A granular cloud from the last four seconds of input. 1 Position (how far back, up to 3.4 s), 2 Size 20-500 ms, 3 Density 1-50 grains a second, 4 Pitch ±24 semitones, 5 Spray (random position), 6 Wander 0-12 semitones (random pitch per grain), 7 Width (random stereo placement), 8 Feedback 0-0.9 (the cloud back into the buffer), 9 Mix (the level holds as it turns; at 0.5, where it starts, an equal blend of cloud and dry). Triangle freezes the buffer, and the grains keep playing what's in it. |
| **S4T SHIFT** | A pitch shifter. 1 Pitch ±24 semitones, 2 Fine ±1 semitone, 3 Window 20-150 ms, 4 Feedback 0-0.9 (at +12, a shimmer that climbs in octaves, held under full scale), 5 Mix (the level holds as it turns). MIDI notes set Pitch, counted from C4. |
| **S4T CHORUS** | Two swept delay voices per side. 1 Rate 0.05-5 Hz, 2 Depth, 3 Width 0-0.5 (the right side's sweep offset), 4 Mix (the level holds as it turns). The bass below about 150 Hz passes dry at every Mix. |
| **S4T TAPE** | A worn tape machine. 1 Wow, 2 Flutter, 3 Drive (soft saturation), 4 Tone (700 Hz to 18 kHz), 5 Mix. The dry sound comes 8 ms late, as the tape does, so a Mix between 0 and 1 doesn't hollow out the bass, and even Mix 0 is 8 ms late. |
| **S4T CRUSH** | A bitcrusher. 1 Bits 1-16, 2 Down 1-32 (a sample-rate divider), 3 Drive 0-24 dB (the level is roughly compensated), 4 Mix. Few Bits crush a quiet sound instead of silencing it; Bits 1-3 sound much alike on most material. |
| **S4T COMB** | A tuned comb resonator. 1 Note 24-84 (a MIDI note number), 2 Feedback 0-0.98, 3 Damp, 4 Mix (the level holds as it turns; at 1, the comb alone). MIDI notes set the note. Sound in key with the note rings louder than the rest. The comb rings only on its note and the harmonics above it, so at a high Mix it thins the bass below the note (C3, 130.8 Hz, at the start): set Note to the key or the bass, or play it from MIDI. |
| **S4T RING** | A ring modulator. 1 Note 24-96, 2 Fine ±1 semitone, 3 Shape SINE / SQUARE (both about as loud as the input), 4 Mix (the level dips about 2 dB at most on the way). MIDI notes set the note. |
| **S4T FREEZE** | Repeats the last moment. 1 Length 20-1000 ms, 2 Decay 0.5-1, 3 Mix (it acts while frozen: at 0.5 the loop and the input play at 0.59 each, a little more than a crossfade's 0.5, so where they line up they can peak 1.5 dB over the input). Triangle freezes; so does a held MIDI note. A held loop keeps its highs as it repeats, whatever the Length. |
| **S4T TREMOLO** | A stereo tremolo. 1 Rate 1-20 Hz, 2 Depth, 3 Shape SINE / TRI / SQUARE, 4 Phase (the right side's offset). A MIDI note restarts the cycle, at full volume in every shape. SQUARE's edges are softened just enough not to click, and Depth and Phase glide over 20 ms when turned. |

**Levels** (measured on the S-4, 2026-12-19, each effect at its starting values, on music with a kick and a bass and on pink noise): the effects above come out within 1.3 dB of their input, except TREMOLO, about 4.3 dB down at full Depth, which is the tremolo itself. Until then COMB, CLOUD, SHIFT, CHORUS, DELAY and RING came out 3-6.4 dB under it. Turning Mix up no longer takes the level down: at Mix 1 those with a Mix are within 2 dB of the input on pink noise. VERB and DELAY keep the dry sound whole up to Mix 0.5 and add to it, CHORUS, SHIFT and CLOUD blend at equal power, and COMB, RING and FREEZE each blend in a way of their own. Where an effect moves the bass to other pitches (RING, SHIFT) or rings above it (COMB at a high Mix), the lowest notes come out thinner: that is the effect, not a lost low end. Every effect but CRUSH, TAPE, TREMOLO and FREEZE ends in a soft limit, which leaves the sound alone up to about -0.9 dBFS (CHORUS -1.9 dBFS) and rounds louder peaks off before full scale.

### Convolution reverbs

Five reverbs that convolve the sound with an impulse response (IR): the echo of a space, here made from the knobs. They share the same 13 knobs and differ in where they start, and in how long Decay goes:

| Plugin | Starts as | Decay up to |
|---|---|---|
| **S4T IRROOM** | A small, bright room, 0.7 s. | 3 s |
| **S4T IRHALL** | A large, dark hall, 2.8 s. | 6 s |
| **S4T IRPLATE** | A dense, bright plate, 1.9 s, with no early reflections. | 5 s |
| **S4T IRSWELL** | A reversed reverb: each sound swells up over 1.4 s, then stops. | 4 s |
| **S4T IRVAST** | A vast, slow space, 9 s. The heaviest of the five. | 12 s |

**Knobs:** 1 Mix (0 dry, 0.5 dry and wet both at full level, 1 wet only), 2 Decay (how long the reverb takes to fall 60 dB), 3 Pre 0-250 ms (pre-delay), 4 Size 0-200 ms (the time over which the early reflections arrive), 5 Bright 200 Hz-20 kHz (how bright the reverb starts), 6 Dark 100 Hz-20 kHz (how bright it ends), 7 LoCut 20-1000 Hz and 8 HiCut 1-20 kHz (on the wet sound), 9 Width 0-2 (0 mono, 1 as made, 2 wider), 10 Level -24 to +12 dB (the wet sound), 11 Attack 0-2 s (a swell into the reverb), 12 Early 0-64 (how many early reflections), 13 Reverse OFF / ON (in IRSWELL ON / OFF, so that the knob's first position is the reversed sound it starts with). In SPACE, MIDI CCs reach knobs 1-10 only.

- **Decay, Size, Bright, Dark, Attack, Early and Reverse reshape the IR:** turning one makes a new IR in the background (25-400 ms on the S-4), which takes over without a click while the old one rings out what it holds, for up to 2.5 s. While you keep turning, a new IR comes about twice a second and the tail before it fades out quickly, so the reverb sounds shorter until you stop. The other knobs act at once; the cuts glide over a few milliseconds, so a jump doesn't click.
- **Levels** (measured on the S-4, 2026-12-19): at the starting values each reverb adds its tail to the whole dry sound, so the track comes out up to about 2 dB louder (IRSWELL and IRVAST, on pink noise). At Mix 1 the wet sound is 1.4-2.7 dB under the input on pink noise (IRVAST level with it), and further under on music with a lot of bass, mostly because LoCut (80-200 Hz at the start) takes the lows off the wet sound: turn it down to keep them. The output ends in a soft limit, which leaves it alone up to about -0.9 dBFS and rounds louder peaks off before full scale.
- **A knob turned just after the pick** (fixed on 2026-12-19): one turned while the reverb was making its first IR, in about the first 0.3 s for IRVAST and 0.1 s for the others, took every other knob to its minimum or 0 with it, as a fresh pick sends them (Decay 0.1 s, HiCut 1 kHz, Width 0...), so the reverb came out short, dark and mono. Now a reverb tells a pick from a project in its first 50 ms of sound, as the other plugins do, whatever it is building. The fix is in the compiled part ([restart the S-4](#known-issues-and-limits) after updating).
- **`settings.txt`**, in each plugin's folder, holds its starting sound and a few settings no knob reaches: `seed` (another IR of the same kind), `length`, and `ir = NAME.wav`, which uses a WAV file of your own in place of a made IR (a recording of a real space; mono or stereo, any sample rate, up to 12 s). With a WAV the IR knobs do nothing, and Mix, Pre, the cuts, Width and Level still work. The file explains every setting.
- **Your own reverb:** Install and updates replace `settings.txt`, so make it a copy. In USB storage mode, copy a reverb's folder in `PLUGINS` under a new name (`MY_HALL.torsoplugin`), rename the `.pd` and `.glsl` inside to match (`MY_HALL.pd`, `MY_HALL.glsl`), put your WAV in it and edit its `settings.txt`. The copy runs the reverb's compiled part, which the S-4 loads once for both: after an update of the pack, copy the new `.pd_linux` into your folder too. Load the project again to hear a change to the file.
- **Your own reverb from s4tools:** the last section of the Plugins view, **Your own reverb**, does that for you from a sound file (a WAV, or anything the browser can open; up to 12 s): it cuts the silence before it, can shorten or reverse it, and writes `PLUGINS/<NAME>.torsoplugin/` with the IR as a 48 kHz 24-bit WAV, a patch with the six knobs that act on an IR from a file (Mix, Pre, LoCut, HiCut, Width and Level, starting where you set them; Width widens a stereo IR, and does nothing with a mono one), its `settings.txt`, the IR picture shaped by your IR, and S4T IRHALL's compiled part. Install writes it to the S-4 in USB storage mode: it replaces a folder of the same name only if s4tools made it (and asks first if that was from another file), never one made by hand or another plugin; Download gives a zip; Listen plays it on the drum demo in the browser (the browser's convolver, so roughly). After an update of the pack, **Install all** gives every reverb of yours on the drive the pack's new compiled part, and **Check the S-4** says when one has an older one. Live names its knobs and Build offers it in the effect slots, for the reverbs made in that browser or found on the drive by Check; a project from Build doesn't write them, so they have to be on the S-4 already.
- **CPU:** each takes 8-15% of one of the S-4's cores, several times another effect, so use one or two in a project ([CPU and clicks](#cpu-and-clicks)).
- The compiled part is `s4t_irroom~.pd_linux` and so on, beside each patch, built for the S-4 from [device/user-plugins/clap](../device/user-plugins/clap/) (MIT, like the rest).

### Modulator

| Plugin | Knobs |
|---|---|
| **S4T STEPS** | A random step sequence, Turing-machine style. 1 BPM 40-240, 2 Div 1/4 to 1/32, 3 Length 2-16 steps, 4 Change (the chance a step is replaced each time round), 5 Smooth (slew), 6 Seed 0-127 (picks the pattern, so a project brings it back), 7 Amount, 8 Offset -1 to 1. It runs at its BPM knob and restarts from step 1 when the S-4 starts playing. |

## CPU and clicks

The S-4 computes its audio in cycles of 5.33 ms. A cycle that runs late drops out for a moment: a click, which the S-4 counts as an xrun. Its debug mode shows the load as RT%.

- Every plugin costs about 1.5-2% of one of the S-4's four cores just to run. Playing: SYNTH about 4% and WAVE 4.5% with four notes held, FM 3.5%, VERB 3.5%, SHIFT and DELAY 3%, CLOUD 2.5-3%, DRUM 2.3% on a busy pattern. Idle, the synths and DRUM drop to 1.5%: voices, drum parts and grains compute only while they sound. The changes of 2026-12-19 added 0.3% of a core or less to each plugin (`pdtest.py` on the S-4), so these figures stand.
- Most of the load is the S-4's own engine: each track takes about half a core whatever its plugins do.
- A test project with DRUM into VERB on one track, FM into DELAY on the next, a sample into CLOUD on the third and a sample into DELAY then CLOUD on the fourth played 90 s without a click, at 68% load on average with peaks of 83-84%. A heavier project can still click: keep the busiest track's plugins light.
- For about 20 s after the S-4 starts, it clicks anyway; then it stops.
- Loading WAVE costs about 20 xruns while it fills its wavetable.
- **The convolution reverbs** are the heaviest: in the S-4, IRSWELL takes about 8% of a core, IRROOM 10%, IRHALL 10-13%, IRPLATE 11% and IRVAST 15%, and a longer Decay costs more (IRHALL at 5.9 s: 20%). They cost the same on silence as on sound. Use one or two in a project: a test project with all five on its four tracks, each playing a click every 2 s, clicked 15-19 times a minute while it played, and not at all without them.

## Known issues and limits

- **No clock reaches a plugin.** The S-4 doesn't pass its tempo to plugins, so DELAY and STEPS have a BPM knob: set it to your tempo.
- **Knobs picked by hand show their minimum** until turned, while the plugins keep their own starting values ([above](#knobs-when-you-pick-a-plugin-by-hand)). Until 2026-12-19 STEPS really started there, Amount 0 included, so it moved nothing.
- **Stored values that look like a fresh pick are ignored:** the plugins tell a fresh pick from a project by its values. If every stored knob is at its minimum or 0, they keep their own starting values (a fresh pick, a pick saved untouched and a swap send exactly that). A knob stored at its default counts, so Mix 0 with every other knob at its default plays Mix 0. This holds for projects saved on the S-4 and from s4tools alike: to have every knob at its minimum or 0, set one just above it. The other way round: a pick saved after only a CLEAR + turn (that knob at its default) with the rest untouched counts as stored, so its untouched knobs load at their minimum, as a partly turned pick's do (until 2026-12-16 it played the plugin's own starting values).
- **A swap starts the new plugin fresh:** one swapped in with CLEAR + triangle plays its own starting values, not the previous one's (measured 2026-12-16). CLEAR + turn sets a knob to the plugin's default.
- **A changed plugin needs a restart.** The S-4 keeps a loaded plugin until it restarts or the project is loaded again. The convolution reverbs' compiled part stays until the S-4 restarts, even when the project is loaded again; their patch and `settings.txt` are read again with the project. The pack of 2026-12-19 changes that compiled part, so restart the S-4 after installing it, and give a reverb of your own the new one too (**Install all**, or a copy by hand, [above](#convolution-reverbs)).
- **Projects saved with an older pack sound different with the pack of 2026-12-19,** and nothing converts them: they keep the values they stored. A stored DELAY Mix 0.35 now puts the first repeat about as loud as the dry sound, where it sat 5.4 dB under (0.2, where DELAY now starts, gives the old balance). A stored VERB Mix 0.3 keeps its balance at Size 0.6 but plays about 3 dB louder, as the dry sound now stays whole. VERB's reverb no longer grows with Size, so at Size 1, where it could clip, it is about 5 dB quieter than before (10 dB at Mix 1). At the same values COMB, CLOUD, CHORUS, SHIFT and RING come out louder (about 5.5, 4.7, 3, 3 and 2.6 dB at their starting values), and CLOUD's Mix 0.5 gives about 5.7 dB more cloud against the dry. FM plays about 5 dB quieter and WAVE 1.5-2.5 dB, so that chords don't clip; DRUM's kick is 1.4 dB louder, its snare 2 dB, its toms 2.5 dB and its hats about 13 dB. TREMOLO's TRI runs half a cycle on from before, so a MIDI note now restarts it at full volume, where it started at its quietest.
- **Mix 0 is not an exact bypass.** The soft limit at the end of most effects and of the convolution reverbs ([levels](#effects-granular-filter-color-space)) works at Mix 0 too, on peaks above about -0.9 dBFS (CHORUS -1.9 dBFS), and TAPE is 8 ms late at any Mix. Switching a plugin off in s4tools' Live sets its Mix to 0, so the same holds there.
- **The synths' filter can fall silent.** At a low Reso it gets quieter as the cutoff opens, and silent near the top. From the starting values FM goes silent with Reso at 0, Env at 1 or Cutoff at 1, and as the first turn of a knob jumps near its minimum, one touch of FM's Reso does it. SYNTH is silent with Reso at 0 from Cutoff 0.8 up, and WAVE drops to about -48 dBFS at Cutoff 1. Turn Reso up a little or Cutoff down (and FM's Env down from 1).
- **Without experimental mode,** a project that uses plugins still loads, but those slots pass the sound through dry and their page stays blank.
- **STEPS's pattern isn't stored in the project;** its Seed knob brings it back. STEPS seems to get its knob values only once the S-4 starts playing: it holds them for 50 ms, as the other plugins do, and stays in step from the start of play.
- **STEPS has no picture of its own:** the S-4 shows its default one.
- **S-4 OS 2.2.0.** An update may change experimental mode or the plugin format.

## Turning it off and removing them

- **Experimental mode off:** in USB storage mode, delete `__torso_experimental_mode__` from the top of the drive, then restart the S-4. Projects that use plugins then play those slots dry until it's back on.
- **Removing the plugins:** delete the `S4T_*.torsoplugin` folders from `PLUGINS`. Installing changes nothing else on the S-4, but for the compiled part of a reverb you made in s4tools, which gets the pack's.

## Making your own

[device/user-plugins](../device/user-plugins/README.md) is the write-up of the format as the S-4 reads it, with the kit that built this pack (`make_plugins.py`, `pdpatch.py`; the reverbs' compiled part with `clap/build_clap.py`) and tests plugins on the S-4 (`pdtest.py`, `levelcheck.py`, `jackrec.py`, `jackload.py`).

## Licence

MIT, like s4tools ([LICENSE](../LICENSE)). S4T VERB uses Freeverb's tuning (by Jezar, public domain), and S4T SHIFT is built after Pure Data's example G09 (BSD). The pack is independent and not affiliated with Torso Electronics.
