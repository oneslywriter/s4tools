# What s4tools adds to the Torso S-4

s4tools is a free browser app for the Torso S-4, a pack of plugins that run inside it, and a record of how the S-4 works inside. It is independent, not affiliated with Torso Electronics, and MIT-licensed.

- The app: https://slywriter.net/s4tools/
- The code and the docs: https://github.com/oneslywriter/s4tools

## Plugins on the S-4

- 21 plugins that run inside the S-4 as USER devices, in its hidden experimental mode (tested on S-4 OS 2.2.0).
- Three synths for MATERIAL, six voices each: SYNTH (analogue-style), WAVE (wavetables: four banks of eight frames) and FM (two sines, with an envelope on the brightness).
- DRUM, a drum synth for MATERIAL: kick, snare, closed and open hats, and a tuned tom on every other note.
- Eleven effects: VERB (Freeverb), DELAY (ping-pong tape delay), CLOUD (granular), SHIFT (pitch shifter and shimmer), CHORUS, TAPE (wow, flutter, saturation), CRUSH, COMB, RING, FREEZE and TREMOLO.
- Five convolution reverbs: IRROOM, IRHALL, IRPLATE, IRSWELL (reversed) and IRVAST. Seven of their 13 knobs reshape the impulse response while they play (a new one is built in the background and takes over while the old one rings out), and a WAV of your own can replace it. A compiled Pd external does the convolution.
- STEPS, a USER modulator: a random step sequence, Turing-machine style.
- Up to 16 knobs each, named on the S-4's screen, and the S-4's modulators move them: most effect knobs each side on its own in stereo, the rest with one value for both ([the list](../plugins/README.md#the-plugins)).
- Their own pictures on the S-4's screen, in one style (all but STEPS).
- Playable from MIDI on the track's channel: the synths and drums; COMB and RING tune to the note, SHIFT follows it, FREEZE holds while a note is held.
- Freeze and hold on the triangle button: VERB, CLOUD, FREEZE and DELAY.
- Light on the S-4's CPU, all but the convolution reverbs: about 1.5-4.5% of one core each, as voices, drum parts and grains compute only while they sound.
- Effects that keep the level of the sound they get, within 1.5 dB at their starting values (measured on the S-4; the convolution reverbs add their tail, up to about 2 dB, and a full tremolo dips about 4 dB), and synths and drums that round off loud chords and hits instead of clipping.
- Their own starting values when picked by hand, although the S-4 starts every knob at its minimum.
- Installed in USB storage mode with no SSH: from s4tools, or by copying folders and one empty file.
- Experimental mode also opens two hidden devices: MODES in FILTER and BLEND among the modulators.
- For plugin makers: a write-up of the format as the S-4 reads it, and the kit that built the pack (a Pd patch builder, the pack's generator, and tools that test a plugin on the S-4).

## s4tools

Runs in Chrome or Edge with the S-4 on USB. Nothing to install.

### Plugins

- Shows the pack, each plugin with its picture drawn live as on the S-4.
- **Listen** to each plugin: a short demo rendered on the S-4 by the plugin itself, with its picture moving to the sound.
- Installs the pack onto the S-4's drive in USB storage mode and switches on experimental mode.
- Shows each plugin as installed, update or not installed.
- Downloads the pack as a zip for browsers without folder access.

### Live

- Plays the S-4 from the computer over USB MIDI: start and stop, scenes, every device's knobs, the mixer and the macros.
- Three panes side by side (the tracks, the picked device, the macros) that fold and share the width.
- Knobs in the S-4's own units (dB, Hz, seconds, note lengths, semitones), on curves measured on the S-4; values can be typed in those units.
- Picking a scene shows its values from the Build project.
- A plugin's knobs by name, driven over MIDI.
- Learn any MIDI controller with a right-click, and keep a control map per controller or per song.
- Per learned control: encoder type, invert, range, toggle or hold, and Catch, so nothing jumps.
- A controller's unlearned keys play the picked track, and its program changes pick scenes.
- A warning when the S-4 doesn't answer a start or stop.
- With MIDI feedback on the S-4: a knob turned on the S-4 shows up in Live, and so does a scene or project loaded there (not yet checked on the S-4). Settings says whether the S-4 answers with it.
- Settings › Experimental › Audio routing (untested on the S-4), with MIDI feedback 1.2.0 on the S-4: which signal each of the S-4's ten USB audio channels carries to the computer, and where each channel from the computer goes, with the presets Tracks first, Main first and Factory. The S-4 keeps it, also after a restart. It applies nothing while the Launcher's own Audio Routing service runs, and says how to turn that off. Audio routing is ported from Audio Routing in [s4launcher](https://github.com/desolationjones/s4launcher) by desolationjones (MIT License).

### Record

- The S-4's main out to 24-bit, 48 kHz WAV.
- Threshold: a take starts by itself when sound arrives, half a second early on the computer, or presses the S-4's own REC on T1-T4 or MAIN.
- Threshold on the S-4 itself, armed from the recorder through MIDI feedback: the S-4 listens at its inputs and presses REC, with a pre-roll for T1-T4 (untested on the S-4).
- Pre-click: one or two bars of click (on the computer, on the S-4, or counted on screen), then the S-4 starts on the beat; takes of a set number of bars.

### Build

- S-4 projects from your own samples: up to 128 scenes of four tracks.
- A Library to browse, search and audition folders of samples.
- Tempo from the file name, detected or set; Sync, or Stretch with BEATS, TONES, COMPLEX or the S-4's own stretch.
- Key detection, and loops moved into the project's key.
- Trim, fades and a waveform editor.
- Effects, sends, modulators, Perform macros, mix modulators, scene chains, locks and rules, and the project's settings, in the S-4's own units.
- The plugins as USER devices in each slot, with every knob set to a sensible value.
- A preview in the browser, or played through the S-4's own tracks and effects, or out of its main out.
- Writes the project straight onto the S-4's drive, with the plugins it uses.
- Opens projects from the S-4 for editing, and writes back the parts it doesn't show as they were.
- A warning when a project needs more than the S-4's 36 sample buffers.
- Finds deleted clips that would come back when opening a project, and leaves them out.
- Zip export and backups.
- A USB stick set up for the S-4's auto-backup.

### Everywhere

- Drawn like the S-4's screen: Black, White, System or six other colour themes, with the tracks in the shapes of its track keys.
- Work stays in the browser, with backups to a file.
- A notice when a new version is out.
- A guide to setup, each view, and what to do when something goes wrong.

## Projects and tools

- s4doctor: finds deleted clips that keep coming back (files left in the project) and moves them out; it never deletes. Run without a path, it finds the S-4 by itself.
- A reference for every field of an S-4 project.json, also as a JSON Schema, checked against 62 projects, with a checker.
- A MIDI CC reference: what every CC sets on the S-4 across 0-127, measured on the hardware.
- A self-test that runs the whole app against a fake S-4, a fake controller and a generated audio input.

## On the S-4 itself (advanced)

These run inside the S-4. They are unofficial and unsupported, and some add services to its system. MIDI feedback, threshold REC and the auto-backup are packages for the Launcher, a third-party loader, and each is installed over SSH from a computer (threshold REC is built first). The Launcher's project (https://github.com/desolationjones/s4launcher) explains installing it, and s4tools doesn't support it or take responsibility for it. The others are developer tools that run over SSH. Read the safety notes first: what each one changes, how to undo it, and how to recover (https://github.com/oneslywriter/s4tools/blob/main/docs/S4-SAFETY.md). An S-4 OS update removes them.

- MIDI feedback: the S-4 sends out what changes on it (its own knob turns, scene and project loads; loads not yet checked on the S-4), and CCs are shared between its USB and TRS MIDI ports, so s4tools and controllers keep up. It also keeps the audio routing s4tools sets for the S-4's ten USB channels, as the S-4 app reconnects its audio and after a restart (untested on the S-4). Audio routing is ported from Audio Routing in [s4launcher](https://github.com/desolationjones/s4launcher) by desolationjones (MIT License).
- Threshold REC on the S-4: presses REC from inside the S-4 when a sound arrives; with its pre-roll (T1-T4), no take missed the start of the sound (from the computer, a take misses about 45 ms). s4tools' recorder can arm it (untested on the S-4).
- Auto-backup: the S-4's projects copied to a USB stick with an S4-BACKUP folder, in the background, keeping older versions.
- Panel shim: presses the S-4's buttons, turns its knobs, reads its LEDs and the text on its screen, and loads projects and plugins by name.
- Screenshots and screen video of the S-4, recorded over SSH.
- A full backup of the S-4's eMMC to the computer, checked.
- Plugin test tools: a plugin run offline through the S-4's own Pd, the app's audio recorded from inside, and its audio load and clicks watched.

## Research

- A map of the S-4's insides: hardware, partitions, boot and updates, services, the S-4 app, audio, MIDI, USB, the screen and panel, user data, and the ways to run your own code.
- The plugin format: what the S-4 does with user plugins, measured on it, including CLAP plugins (they run on OS 2.2.0, but their knobs aren't connected).
- The hidden drum machine mode: the one file that turns it on, the unreleased drum machine built from plugins that it tries to load, and why it changes nothing on OS 2.2.0.
- Every button, encoder and LED of the panel, mapped.
- The S-4's units, curves, defaults, modes and timings, measured from test projects recorded over USB.
- How the S-4's TAPE answers a REC, and how long the app takes to act on one.
- Safety notes: what was changed on the S-4, how to undo it, and how to recover a broken one.
- Ideas for what could come next, each with what was checked on the S-4.
