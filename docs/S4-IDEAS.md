# Ideas: more from the S-4, more s4tools on it

Notes from a night of digging, 2026-12-05 (OS 2.2.0). Updated 2026-12-20.

Each idea has a status: **Done**, **Built, untested on the S-4**, **Covered by the Launcher**, **Open** or **Dropped: not needed**. What was built is in [S4-TODO.md](../S4-TODO.md#done) and the device READMEs, the facts are in [S4-DEVICE-MAP.md](S4-DEVICE-MAP.md), and more ideas on storage and the network are in [S4-INTEGRATION.md](S4-INTEGRATION.md).

The Launcher is [s4launcher](https://github.com/desolationjones/s4launcher), a third-party loader for the S-4 with apps of its own. s4tools doesn't support it or take responsibility for it. Its apps include Audio Routing (what each of the ten USB audio channels carries, both ways; on this S-4 since before these notes), MIDI Routing (Bluetooth MIDI into the app) and, since Launcher 1.4.0 (2026-12-06), a Sample Server (the S-4's drive as a network share over Wi-Fi, with no storage mode and the app still running). It also installs apps from a USB drive. Some of the ideas below are now its job.

## Tests that need hands on the S-4

1. ~~**User plugins.**~~ **Done 2026-12-05:** in experimental mode a Pd patch runs as a USER device in any slot, with working knobs ([device/user-plugins](../device/user-plugins/README.md)).
2. ~~**Hidden devices.**~~ **Done 2026-12-05:** MODES and BLEND work in experimental mode. Without it they load, but the audio skips them. Where MOSAIC's four experimental values go is still open: inside `mosaic` they make the app reject the project.
3. **Projects on the stick. Not done.** It left S4-TODO.md on 2026-12-20, so its steps are kept only here (VERIFY.md points here). With the stick in the S-4: `stick-test.sh up`, load **STICKTEST**, change a knob, save, record a DISC clip, save, load another project, `stick-test.sh down` ([device/stick-projects](../device/stick-projects/README.md#running-the-test); read its notes on storage mode first). The kit's guard and its stop on a busy unmount (2026-12-07) haven't run on the S-4 either.
4. **Threshold REC from a real sound, armed from s4tools. Open,** tracked in [S4-TODO.md](../S4-TODO.md#not-yet-confirmed-on-the-s-4). The setup, step by step: [docs/threshold.html](threshold.html). It needs s4-thresh built with zig and installed, and MIDI feedback 1.1.0 or later (the repository has 1.3.0).

**Left on the S-4** (looked at over SSH, read-only, 2026-12-20): `/data/PLUGINS` holds only the pack's 21 plugins (the test plugins came off on 2026-12-19). `/data/PROJECTS` has 22 S4T test projects, S4T PLUGIN, HIDDEN, PROBE and FX among them. Nothing is mounted. **Experimental mode is on** (`/data/__torso_experimental_mode__`, since 2026-12-05). The Launcher has Audio Routing 1.0.0, MIDI feedback 1.0.2 (still called "s4tools MIDI bridge"), the auto-backup, Terminal and Wireless Setup, but not s4-thresh or Sample Server. `S4-STICK-TEST/` should still be on the SanDisk stick (no stick was in, so not checked).

## The ideas

| | Idea | Status |
|---|---|---|
| 1 | User plugins from Build | Done |
| | MODES and BLEND from Build | Open |
| | CLAP plugins | Dropped: not needed (their knobs never arrive; compiled code goes in as Pd externals) |
| 2 | Threshold REC from the S-4 itself | Built, untested on the S-4 as armed from s4tools (the program ran by hand there on 2026-12-06) |
| 3 | Projects on a USB stick | Open, waits for test 3 |
| 4 | s4tools over Wi-Fi | Files: covered by the Launcher. Live without a cable: Open |
| 5 | Control maps that run without a computer | Open |
| 6 | The S-4 as a network MIDI device | Open (the Launcher's MIDI Routing covers Bluetooth MIDI in, from one device) |
| 7 | Stems recorded on the S-4 | Open |
| 8 | Projects as sound packs | Open, untested |
| 9 | Build and the Plugins view over the Sample Server share | Open (idea, 2026-12-20) |
| | Follow the audio routing | Dropped: not needed |

### 1. User plugins, and the hidden devices, from Build

**User plugins: Done** (2026-12-07). Build offers USER in each slot and stores every knob, an export writes the plugins it uses, Live names their knobs and drives them, and the Plugins view installs the pack ([plugins](../plugins/README.md); Install onto the real drive is checked only against a folder in memory, [VERIFY.md](../VERIFY.md#not-verified-on-the-s-4)). A sound file of your own becomes a reverb plugin too (js/ownir.js).

**MODES and BLEND from Build: Open.** Build doesn't offer them yet. They would go behind an "experimental" switch that also writes the mode file, with the RANDOM modulator's MIDI button. What their blocks store isn't known: S4T HIDDEN writes an empty `modes` block (make_test_projects.py). So a save from the S-4 with each one set comes first, then a calibration round for Live's units. tools/demo_hidden.sh already picks both from the S-4's panel through the panel shim, for a demo video, but it never saves and hasn't run on the S-4.

**CLAP plugins: Dropped: not needed.** The S-4 runs a CLAP plugin but never sends it its knobs: every value arrives as 0, as the app binds none of them (`ClapProcessor::setup_parameters` in `/usr/bin/S4`, 2026-12-14). Compiled code goes in as a Pd external instead: the five convolution reverbs are Pd patches around one ([Compiled code in a Pd patch](../device/user-plugins/README.md#compiled-code-in-a-pd-patch)). The CLAP builds stay in device/user-plugins/clap for the day Torso connects the knobs.

**Still open for plugins:** a step sequencer that keeps its pattern needs `array_data` to save (it stays empty, so STEPS brings its pattern back from its Seed knob). More plugins, compiled DSP under permissive licences as Pd externals, and s4tools writing the project's tempo into BPM knobs are listed in [what's next](../device/user-plugins/README.md#in-s4tools-and-whats-next).

### 2. Threshold REC from the S-4 itself

**Built, untested on the S-4 as armed from s4tools.** s4tools' recorder arms s4-thresh (the C build) through MIDI feedback (2026-12-08), which has run only on a computer. The program itself was run by hand over SSH on 2026-12-06, with hits played into a track inside JACK: without pre-roll the takes started 3-26 ms into the sound, against about 45 ms from the PC. With an 8-period pre-roll (the track's input held back 42.7 ms) all 14 takes had the whole sound. The delay left is the app's: it acts on a REC 1-6 periods late ([device/thresh](../device/thresh/README.md#real-takes-2026-12-06)). Test 4 above is what's left.

**Open, smaller:** MAIN has no pre-roll. MAIN's REC, a DISC track and a shorter pre-roll (6 periods was the latest start seen) haven't been tried. A take written by the program itself, from its own ring of the input, would give MAIN a pre-roll too: that is idea 7's recorder. Its `--keep` option already writes what it hears from 1 s before the crossing (up to 20 s, for measuring takes), so that recorder could start from it.

### 3. Projects on a USB stick

**Open, waits for test 3.** Found: a project folder from the stick mounted inside `/data/PROJECTS` looks like any other to the app. A normal save probably writes in place. A DISC recording is moved in from `/data/PROJECTS/.tmp`, which can't be a rename across drives. Storage mode unmounts `/data` without checking, so nothing may stay mounted under it. While the stick is in, the computer can't use USB, so this suits sets without a laptop, or with the TRS MIDI.

**Could be:** a stick with an `S4-PROJECTS` folder adds its projects to the S-4's list, or (simpler, safer) replaces the list while it's in, packaged like the auto-backup ([three ways to build it](../device/stick-projects/README.md#ways-to-build-it-once-the-test-has-run)). Moving projects on and off `/data` over Wi-Fi with the Launcher's Sample Server also eases the space problem, without a stick. The Launcher's roadmap plans growing `/data` into unused eMMC (not started; its own unit has 29 GiB), but this S-4's eMMC is 8 GB ([S4-DEVICE-MAP.md](S4-DEVICE-MAP.md#1-quick-facts)), the size the factory layout is written for, so there is probably little or nothing to grow into here.

### 4. s4tools over Wi-Fi

**Files: Covered by the Launcher.** Its Sample Server shares the S-4's whole drive (SAMPLES, PROJECTS, settings) over Wi-Fi as an SMB share, with no storage mode and the app still running, and its Wireless Setup joins a network from the S-4. That covers fetching and backing up projects, and putting them on the S-4 without a cable (the S-4 app may need to reopen a folder to see new samples, the Launcher's README says). Idea 9 is s4tools writing there itself.

**Live without a cable: Open.** Found: Python's standard library is on the S-4 (no SSL module), and nothing but SSH (and mDNS) listened on the network (2026-12-05). Chrome lets an https page fetch from a private address like 192.168.x.y over plain http after a permission prompt (Local Network Access, Chrome 142+, `fetch(url, {targetAddressSpace: 'local'})`). WebSockets to the LAN are harder to get past mixed-content rules. A small service on the S-4 could take knob moves as sequencer events and send the S-4's values back from MIDI feedback's memory reader, so Live would work from a phone or tablet, with storage mode, "restart the app", free space and the app's log beside it. It needs a pairing code, since anything on the network could reach the port, and Wi-Fi timing is fine for knobs but not for tight rhythm.

### 5. Control maps that run without a computer

**Open.** MIDI feedback already sits between a TRS controller and the app. It could apply s4tools' Learn mappings itself (curves, ranges, catch), saved from s4tools, so a controller set up once works with the laptop closed. It would build on MIDI feedback 1.3.0, which has run only on a computer, so it is best started once test 4 has confirmed it on the S-4. The Launcher's roadmap has ideas nearby (filtering the app's incoming MIDI, MIDI controllers as panel buttons; neither started), not this.

### 6. The S-4 as a network MIDI device

**Open.** The Launcher covers a little of it: its MIDI Routing plays one Bluetooth MIDI device into the app (in only, not over the network), and its roadmap plans Ableton Link as a clock source, turned into MIDI clock on the S-4 (evaluated 2026-12-06, not started). **RTP-MIDI (AppleMIDI)** is the open part: a responder would make the S-4 show up in macOS's Network MIDI and in rtpMIDI on Windows, for DAW control and clock over Wi-Fi, sent into the app through the sequencer as s4-thresh sends its REC. It would sit better beside the Launcher's MIDI Routing than in s4tools. Ableton Link is in the app, but nothing listened on its port (2026-12-05), so it seems to be off.

### 7. Stems recorded on the S-4

**Open.** Each track's output and the mix are JACK ports on the S-4. The Launcher's Audio Routing can put any of them on any USB channel, but Chrome hears only 2 of the 10, so s4tools in a browser records one pair at a time. A recorder on the S-4 could write all of them to WAVs on `/data` or a stick, with no resampling, to be fetched over the Sample Server. In C, as s4-thresh is (Python per channel adds up), and streamed to the drive, never held in memory: the S-4 has 907 MB and no swap, and a recording held in memory by a Python test tool once stopped SSH for almost two hours ([device/thresh](../device/thresh/README.md#real-takes-2026-12-06)). Ten channels at 24 bits take about 1.4 MB a second, and `/data` was 88 % full of 4.1 GB on 2026-12-05, so about 6 minutes of all ten: a stick, or fewer channels. s4tools could arm it through MIDI feedback, as it arms threshold REC.

### 8. Projects as sound packs

**Open, untested.** The S-4 unpacks any `*.torsosounds.zip` on its drive into `/data/SOUNDS` after storage mode, and its pack screen counts samples, plugins and projects. Build could export a project, its samples and any plugins as one pack, which makes projects easy to share. One pack made by hand answers the open question: whether a project inside a pack opens and saves like one in `PROJECTS`. A pack copied over the Sample Server probably waits for the next storage mode to be unpacked (inferred).

### 9. Build and the Plugins view over the Sample Server share

**Open (idea, 2026-12-20).** Build's export and the Plugins view write through the File System Access API to a folder picked once (js/s4drive.js, js/pack.js). If Chrome's folder picker takes the Launcher's share (a mapped network drive on Windows, a mounted share on a Mac), the same code might write projects with no storage mode while the S-4 keeps running. Not tried. It would also take storage mode out of daily use: on 2026-10-22, after two storage-mode round trips, the S-4 came back without its USB audio and then dropped off USB until a power cycle, and a controlled run afterwards without storage mode (MIDI, USB audio both ways, count-ins) never dropped it. To find out first:

- whether Chrome offers a network share in its folder picker;
- what the running app does when a project changes under it ([S4-DEVICE-MAP.md](S4-DEVICE-MAP.md#19-open-questions), question 5): load another project before writing;
- names: the S-4's drive takes only plain (ASCII) file names, the Launcher's README says, so a name with accents may not copy. Build's export replaces only the characters a FAT32 name can't hold;
- plugins: the app keeps a loaded plugin's compiled file (`.clap` or `.pd_linux`) mapped until it restarts, and one rewritten under the running app crashed it on 2026-12-14 ([device/user-plugins](../device/user-plugins/README.md#clap-plugins)). So the Plugins view would still need a restart first, or storage mode, which stops the app, and experimental mode only takes effect at a restart anyway.

Sample Server isn't on this S-4 yet (2026-12-20). It came with Launcher 1.4.0, and the device map records Launcher 1.0.0 here, so the Launcher probably needs updating first (its version wasn't read on 2026-12-20). Sharing is off after every restart until it is turned on at the S-4.

### Dropped

- **Follow the audio routing** (from S4-TODO.md's ideas): Play on and the recorder following a routing set by MIDI feedback 1.2.0. **Dropped: not needed.** s4tools' own audio routing, a port of the Launcher's Audio Routing that never ran on an S-4, was taken out on 2026-12-20 (MIDI feedback 1.3.0). The Launcher's Audio Routing is the one to use, and s4tools can't read what it sets. For an S-4 whose channels were moved, Play on's menu offers a second channel order (the S-4's own numbering, js/hwpreview.js).

## Smaller things noticed

- Every S-4 calls itself `buildroot.local`. A name in `/persistent/hostname` (for example `s4.local`) would make the Wi-Fi ideas easier to set up and survives updates. **Open, small:** this S-4 has none (2026-12-20). The Launcher's Sample Server shows the S-4's address on its screen, which covers most of the need.
- `kprobe_events` works on the S-4, which made it easy to see exactly which files the app looks for. Worth remembering for the open questions in the device map.
