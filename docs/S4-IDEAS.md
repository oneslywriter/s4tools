# Ideas: more from the S-4, more s4tools on it

Notes from a night of digging, 2026-12-05 (OS 2.2.0). Each idea says what was checked on the S-4 and what is still a guess. The facts went into [S4-DEVICE-MAP.md](S4-DEVICE-MAP.md) as well.

## Tests that need hands on the S-4

Everything is in place for these. Each takes a few minutes.

1. **User plugins.** Load **S4T PLUGIN** and play: a track whose plugin loaded has a tremolo on the click. Then read the log (command in [device/user-plugins](../device/user-plugins/README.md)). It tells which of four ways of naming the plugin works, or what's missing.
2. **Hidden devices.** Load **S4T HIDDEN**: T1's FILTER is MODES, T2's modulator 1 is BLEND, T3's MOSAIC has the four experimental values. Then the same with experimental mode on (an empty file `/data/__torso_experimental_mode__`, app restarted).
3. **Projects on the stick.** `stick-test.sh up`, load **STICKTEST**, change a knob, save, record a DISC clip, save, load another project, `stick-test.sh down` ([device/stick-projects](../device/stick-projects/README.md)).
4. **Native threshold REC, for real.** `s4-thresh.py --target t1` with a test project playing and a sound into the input ([device/thresh](../device/thresh/README.md)).

What tonight left on the S-4: `/data/PLUGINS/S4T_TREMOLO.torsoplugin`, `/data/PROJECTS/S4T PLUGIN.s4project`, `/data/PROJECTS/S4T HIDDEN.s4project`, and `S4-STICK-TEST/` on the SanDisk stick. Nothing is mounted, no mode file is set, and the app was restarted three times (to trace its startup, and once each with experimental mode on and off).

## The ideas, best-founded first

### 1. User plugins, and the hidden devices, from Build

**Found:** the app hosts CLAP plugins and Pure Data patches as a USER device in every slot and as a USER modulator, with 16 parameters, 8 actions and an optional shader for the screen. A project stores one as `"user": {"plugin_path", "param1"-"param16", ...}`. The menus don't offer it, but a project file can. There are also two hidden devices (MODES in FILTER, BLEND as a modulator), four hidden MOSAIC values, and an experimental mode switched on by a file on the drive.

**Could be:** Build offers USER in each slot with a plugin picker and its 16 knobs, writes the plugin into the export, and ships a small library of Pd plugins from this repo (tremolo, bitcrusher, comb, freeze, a step sequencer in `array_data`). MODES and BLEND appear behind an "experimental" switch that also writes the mode file.

**Depends on:** test 1. If Pd patches load from a project, this is mostly Build work. CLAP needs a cross-compiler (an aarch64 glibc toolchain, for example `zig cc`), which means a download.

### 2. Threshold REC from the S-4 itself

**Found:** a JACK client on the S-4 hears the input with no USB in between, and a sequencer event to client 32:0 reaches the app's MIDI input (the bridge doesn't need changing). A Python prototype ran 30 s with no xruns (447 µs mean, 2.0 ms worst per 5.3 ms period) and was ready to send 2.2 ms after the crossing: about **2-8 ms from sound to REC instead of ~45 ms**.

**Could be:** s4tools' Threshold gets an "on the S-4" option that arms this service over MIDI. Then a better version in C with **pre-roll**: it keeps the last second and writes its own WAV, so nothing is cut at all. The S-4's REC can't take a pre-roll; this take would be a sample in `SAMPLES/RECORDINGS`.

### 3. Projects on a USB stick

**Found:** a project folder from the stick mounted inside `/data/PROJECTS` looks like any other to the app. A normal save probably writes in place. A DISC recording is moved in from `/data/PROJECTS/.tmp`, which can't be a rename across drives. Storage mode unmounts `/data` without checking, so nothing may stay mounted under it.

**Could be:** a stick with an `S4-PROJECTS` folder adds its projects to the S-4's list, or (simpler, safer) replaces the list while it's in. Packaged like autobackup.

**Depends on:** test 3. While the stick is in, the computer can't use USB, so this suits sets without a laptop, or with the TRS MIDI.

### 4. s4tools over Wi-Fi

**Found:** Python's standard library is on the S-4 (no SSL module), and only SSH listens on the network. Chrome lets an https page fetch from a private address like 192.168.1.55 over plain http after a permission prompt (Local Network Access, Chrome 142+, `fetch(url, {targetAddressSpace: 'local'})`). WebSockets to the LAN are harder to get past mixed-content rules.

**Could be:** a small service on the S-4 that s4tools talks to over Wi-Fi:
- send a Build export straight into `/data/PROJECTS`, and back up or fetch projects, without storage mode and with the app running;
- Live without a cable: knob moves as sequencer events (as in idea 2), and the S-4's own values back from the bridge's memory reader;
- storage mode, standby and "restart the app" buttons, free space, the app's log.

With that, Live would work from a phone or tablet. Needs a pairing code, since anything on the network could reach the port, and timing over Wi-Fi is fine for knobs but not for tight rhythm.

### 5. Control maps that run without a computer

The bridge already sits between a TRS controller and the app. It could apply s4tools' Learn mappings itself (curves, ranges, catch), saved from s4tools, so a controller set up once works with the laptop closed.

### 6. The S-4 as a network MIDI device

An RTP-MIDI (AppleMIDI) responder in Python would make the S-4 show up in macOS's Network MIDI and in rtpMIDI on Windows: DAW control and clock over Wi-Fi, through the same sequencer route. Ableton Link is in the app but nothing listens on its port, so it seems to be off.

### 7. Stems recorded on the S-4

Each track's output and the mix are JACK ports on the S-4. A recorder there could write all of them to WAVs on `/data` or a stick, beyond Chrome's 2 of 10 USB channels and with no resampling. Better in C (Python per channel adds up).

### 8. Projects as sound packs

The S-4 unzips any `*.torsosounds.zip` on its drive into `/data/SOUNDS` after storage mode, and its pack screen counts samples, plugins and projects. Build could export a project, its samples and any plugins as one pack, which makes projects easy to share. Not known yet: whether a project inside a pack opens and saves like one in `PROJECTS`.

## Smaller things noticed

- Every S-4 calls itself `buildroot.local`. A name in `/persistent/hostname` (for example `s4.local`) would make the Wi-Fi ideas easier to set up and survives updates.
- `kprobe_events` works on the S-4, which made it easy to see exactly which files the app looks for. Worth remembering for the open questions in the device map.
