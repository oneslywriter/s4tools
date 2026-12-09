# Ideas: more from the S-4, more s4tools on it

Notes from a night of digging, 2026-12-05 (OS 2.2.0). Each idea says what was checked on the S-4 and what is still a guess. The facts went into [S4-DEVICE-MAP.md](S4-DEVICE-MAP.md) as well.

## Tests that need hands on the S-4

Everything is in place for 1-3, and each takes a few minutes. Test 4 needs setting up first.

1. ~~**User plugins.**~~ **Done 2026-12-05: they work.** In experimental mode, a Pd patch runs as a USER device in any slot, and its knobs work (S4T TREMOLO). How to make one: [device/user-plugins](../device/user-plugins/README.md).
2. ~~**Hidden devices.**~~ **Done 2026-12-05:** MODES and BLEND work in experimental mode. Without it they load but the audio skips them. The four experimental MOSAIC values make the app reject the project; where they go is still open.
3. **Projects on the stick.** `stick-test.sh up`, load **STICKTEST**, change a knob, save, record a DISC clip, save, load another project, `stick-test.sh down` ([device/stick-projects](../device/stick-projects/README.md)).
4. **Native threshold REC, for real.** Armed from s4tools' recorder, with a test project playing and a sound into the input ([device/thresh](../device/thresh/README.md#armed-from-s4tools-untested-on-the-s-4)). First build s4-thresh with zig and install MIDI feedback (1.1.0 or later) and s4-thresh. The first-try list is in [S4-TODO.md](../S4-TODO.md#not-yet-confirmed-on-the-s-4).

Left on the S-4: the `S4T_*.torsoplugin` folders in `/data/PLUGINS` (the tremolo, the probe and the effects pack), the projects `S4T PLUGIN`, `S4T HIDDEN`, `S4T PROBE` and `S4T FX`, and `S4-STICK-TEST/` on the SanDisk stick. Nothing is mounted. **Experimental mode is on** (`/data/__torso_experimental_mode__`, since 2026-12-05).

## The ideas, best-founded first

### 1. User plugins, and the hidden devices, from Build

**Found, and working (2026-12-05):** with experimental mode on (one empty file on the drive), the app runs Pure Data patches as a USER device in every slot, and offers MODES in FILTER, BLEND among the modulators and a MIDI trigger on RANDOM. The first plugin, a tremolo, works with its knobs and with modulators. A probe then mapped stereo knob values, the two buttons, MIDI in, the transport flag and custom pictures, and an effects pack followed (tremolo, crush, comb, freeze, tape). A project stores one as `"user": {"plugin_path", "param1"-"param16", ...}`; the patch declares its knobs itself. The format: [device/user-plugins](../device/user-plugins/README.md). Since then: the pack grew to sixteen (synths, a drum synth, a USER modulator) and s4tools installs it from the browser ([plugins](../plugins/README.md)); a first CLAP plugin loads and runs too (its knobs get 0 so far).

**Could be:** Build offers USER in each slot with a plugin picker and its 16 knobs, writes the plugin into the export, and ships the Pd plugins from this repo (the effects pack, later a step sequencer once `array_data` saves). MODES and BLEND appear behind an "experimental" switch that also writes the mode file.

**Depends on:** nothing more for Pd: it's Build work plus writing plugins. CLAP needs a cross-compiler (an aarch64 glibc toolchain, for example `zig cc`), which means a download.

### 2. Threshold REC from the S-4 itself

**Found:** a JACK client on the S-4 hears the input with no USB in between, and a sequencer event to client 32:0 reaches the app's MIDI input (the bridge doesn't need changing). A Python prototype ran 30 s with no xruns (447 µs mean, 2.0 ms worst per 5.3 ms period) and was ready to send 2.2 ms after the crossing: about **2-8 ms from sound to REC instead of ~45 ms**. Measured on 2026-12-06, the app takes 1-6 periods to act on a REC, so takes without a pre-roll started 3-26 ms into the sound ([device/thresh](../device/thresh/README.md#real-takes-2026-12-06)).

**Could be:** s4tools' Threshold gets an "on the S-4" option that arms this service over MIDI. Then a better version in C with **pre-roll**: it keeps the last second and writes its own WAV, so nothing is cut at all. The S-4's REC can't take a pre-roll; this take would be a sample in `SAMPLES/RECORDINGS`.

**Built 2026-12-08, untested on the S-4:** s4tools' recorder arms s4-thresh (the C build) through MIDI feedback ([device/thresh](../device/thresh/README.md#armed-from-s4tools-untested-on-the-s-4)). Its pre-roll holds the track's input back instead, so a track's take on the S-4 has the whole sound (2026-12-06). MAIN has no pre-roll.

### 3. Projects on a USB stick

**Found:** a project folder from the stick mounted inside `/data/PROJECTS` looks like any other to the app. A normal save probably writes in place. A DISC recording is moved in from `/data/PROJECTS/.tmp`, which can't be a rename across drives. Storage mode unmounts `/data` without checking, so nothing may stay mounted under it.

**Could be:** a stick with an `S4-PROJECTS` folder adds its projects to the S-4's list, or (simpler, safer) replaces the list while it's in. Packaged like autobackup.

**Depends on:** test 3. While the stick is in, the computer can't use USB, so this suits sets without a laptop, or with the TRS MIDI.

### 4. s4tools over Wi-Fi

**Found:** Python's standard library is on the S-4 (no SSL module), and only SSH listens on the network. Chrome lets an https page fetch from a private address like 192.168.x.y over plain http after a permission prompt (Local Network Access, Chrome 142+, `fetch(url, {targetAddressSpace: 'local'})`). WebSockets to the LAN are harder to get past mixed-content rules.

**Could be:** a small service on the S-4 that s4tools talks to over Wi-Fi:
- send a Build export straight into `/data/PROJECTS`, and back up or fetch projects, without storage mode and with the app running;
- Live without a cable: knob moves as sequencer events (as in idea 2), and the S-4's own values back from MIDI feedback's memory reader;
- storage mode, standby and "restart the app" buttons, free space, the app's log.

With that, Live would work from a phone or tablet. Needs a pairing code, since anything on the network could reach the port, and timing over Wi-Fi is fine for knobs but not for tight rhythm.

### 5. Control maps that run without a computer

MIDI feedback (the MIDI bridge) already sits between a TRS controller and the app. It could apply s4tools' Learn mappings itself (curves, ranges, catch), saved from s4tools, so a controller set up once works with the laptop closed.

### 6. The S-4 as a network MIDI device

An RTP-MIDI (AppleMIDI) responder in Python would make the S-4 show up in macOS's Network MIDI and in rtpMIDI on Windows: DAW control and clock over Wi-Fi, through the same sequencer route. Ableton Link is in the app but nothing listens on its port, so it seems to be off.

### 7. Stems recorded on the S-4

Each track's output and the mix are JACK ports on the S-4. A recorder there could write all of them to WAVs on `/data` or a stick, beyond Chrome's 2 of 10 USB channels and with no resampling. Better in C (Python per channel adds up).

### 8. Projects as sound packs

The S-4 unzips any `*.torsosounds.zip` on its drive into `/data/SOUNDS` after storage mode, and its pack screen counts samples, plugins and projects. Build could export a project, its samples and any plugins as one pack, which makes projects easy to share. Not known yet: whether a project inside a pack opens and saves like one in `PROJECTS`.

## Smaller things noticed

- Every S-4 calls itself `buildroot.local`. A name in `/persistent/hostname` (for example `s4.local`) would make the Wi-Fi ideas easier to set up and survives updates.
- `kprobe_events` works on the S-4, which made it easy to see exactly which files the app looks for. Worth remembering for the open questions in the device map.
