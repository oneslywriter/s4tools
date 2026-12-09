# Threshold recording on the S-4 itself

`s4-thresh` listens to the S-4's input inside the S-4 and presses its REC the moment a sound crosses the threshold. s4tools does the same from the computer, and that S-4 take misses about the first 45 ms of the sound (the audio's way over USB, Chrome's blocks, the REC note's way back; VERIFY.md). On the S-4 the sound is seen within one JACK period, but the S-4 app itself takes 1-6 periods to act on a REC note, so the take still misses 3-26 ms. **With the pre-roll (`--delay 42`) nothing was missed:** the takes started 11-39 ms before the sound.

s4tools' recorder can arm it through [MIDI feedback](../midi-bridge/README.md), as an installable package: [Armed from s4tools](#armed-from-s4tools-untested-on-the-s-4). That part is untested on the S-4. The rest of this page is how the program works and what was measured with it, run by hand over SSH.

## How it works

- **Audio:** a JACK client (`s4-thresh`). By default it listens to `system:capture_1` and `system:capture_2`, the S-4's inputs, which also feed every track. Any other port works: a track's output, or `mix:out_*`.
- **REC:** a note tap on channel 16 (MAIN 36, T1-T4 37-40, as s4tools sends), written with the ALSA sequencer straight to client 32:0. That is `VirMIDI 4-0`, the port the app reads as its USB MIDI while [MIDI feedback](../midi-bridge/README.md) runs (the C build's `--rec-dest` names another). MIDI feedback doesn't pass it on: the sequencer delivers whole events, so they can't mix with its bytes.
- **Takes end** after `--hold` seconds below the threshold, with a second tap, and it re-arms. A take it started and hasn't ended gets its second tap at exit, unless it is killed by a signal it doesn't catch (SIGKILL, SIGQUIT). With `--hold 0` takes don't end on quiet: it starts one, and ends it at exit.
- **It can't see whether the S-4 is recording:** each tap toggles REC. If a take stopped on the S-4 itself, by hand or because an empty tape reached 30 s (below), the next tap, at the take's end or at exit, starts a new take instead: stop that one on the S-4. With `--hold 0` this is the tap at exit. The C build's taps can also be the wrong way round after it prints "a REC note could not be sent".
- **Pre-roll, `--delay MS`:** the S-4's REC can't reach back in time, but the track's input can arrive late. The target track then gets this program's copy of the input, delayed by whole periods, in place of the input itself: each `--in` port's connections to that track are swapped for the copy's, and put back at exit (at `--seconds` or after `--once`, on SIGINT, SIGTERM or SIGHUP, or once its output has gone: below). REC then lands before the sound reaches the track. While it runs, that track hears its input that much late, and the app's audio cycle waits for this callback before the track's. Only the target track is changed. If it is killed by a signal it doesn't catch, the swap stays until the project is reloaded; it prints the `jack_connect` line that puts it back.
- **When the SSH session drops:** `ssh root@… "command"`, as below, has no terminal, so nothing sends SIGHUP. Once sshd has seen the connection close, it finds out at the next line it prints, at a take's start or end, and exits then as above (a take it has just started gets its second tap at once). Until a take starts or ends, it runs on: up to `--seconds`, or until it is killed if that is 0 (the default). Stop it then from a new SSH session with `kill` (SIGTERM; for the C build, `kill $(pidof s4-thresh)`), not `kill -9`, so that it puts the swap back and ends a running take. A link that just goes away (Wi-Fi lost, the computer asleep) can take sshd much longer to notice, and until then its prints still go through.
- **Two builds, use the C one.** `s4thresh.c` builds the `s4-thresh` binary: it loads JACK and ALSA with `dlopen`, so zig builds it on any computer ([Build](#build)), and it sends the REC note from inside the audio callback. `s4-thresh.py` has the same options (Python through ctypes, nothing to build), apart from the three for MIDI feedback, but it is too slow for the app's audio cycle: see below.

## Armed from s4tools (untested on the S-4)

**Built 2026-12-08, untested on the S-4.** The program was tested on the S-4 on 2026-12-06 (below). Arming it from s4tools hasn't run on an S-4 yet. MIDI feedback's side, and the C build's changes since the test (the three options below, its output flushed line by line, and the early exit when its parent has gone), have run only on a computer, against stand-ins ([Tests on a computer](#tests-on-a-computer)). Like everything that runs on the S-4 itself, it is unofficial and unsupported: Torso doesn't make or support it.

With this folder installed as a Launcher package (`s4-thresh`) and [MIDI feedback](../midi-bridge/README.md) 1.1.0 or later running, s4tools' recorder offers **Listen for sound › On the S-4, at its inputs** in Threshold mode. Arm there, and the S-4 listens at its own inputs and presses REC itself.

**What runs, and when.** Nothing, until s4tools arms it: there is no boot script and no service of its own. The arm reaches MIDI feedback as CCs on channel 14 ([the protocol](../midi-bridge/README.md#talking-to-s4tools-channel-14)), and MIDI feedback starts one s4-thresh for one take, for example:

```
s4-thresh --thresh -30 --target t2 --hold 2 --once --parent 412 --rec-dest 32:0 --delay 42
```

- `--thresh`: s4tools' threshold, 0 to -60 dB. It applies at the S-4's inputs (`system:capture_1` and `_2`), not to the main out that s4tools' meter shows, so the same setting can trigger differently.
- `--target`: T1-T4 or MAIN.
- `--hold`: s4tools' Stops after, 0-10 s in half seconds. 0 records until stopped.
- `--delay 42`: the pre-roll, for T1-T4 only (`S4MB_THRESH_DELAY`). MAIN has none: the pre-roll delays one track's input, and MAIN records the mix.
- `--once`: it exits after one take.
- `--parent` and `--rec-dest`: below.

MIDI feedback reads what it prints (`pre-roll:`, `listening to`, `start:`, `stop:`) and reports it to s4tools as states and events. Its output goes to MIDI feedback's log, `/tmp/s4-midi-bridge.log`. The C build opens its JACK client as exactly `s4-thresh`, so while another copy runs (one started by hand, or `s4-thresh.py`), it exits with an error and s4tools hears event 20. Before, JACK renamed the second copy, which then used the first one's ports.

**Three options, in the C build only:**
- `--parent PID`: asks the kernel for SIGTERM when PID, the process that started it, ends (`PR_SET_PDEATHSIG`), so it still cleans up if MIDI feedback is killed. If PID has gone already, it exits before it changes any connection.
- `--rec-dest CLIENT:PORT`: where the REC notes go. MIDI feedback works it out from its own virtual MIDI card (`32:0` on this S-4). Without it: `32:0`, as tested.
- `--version`: prints `s4-thresh 1.0.0` and exits without loading JACK or ALSA. The package's install step runs it to check the build.

**What ends a run.** Each of these but the app restart ends it with SIGTERM. s4-thresh then puts the track's input back and, if a take is running, sends REC to end it. That takes a few ms; if it is still there 10 s later (stuck in JACK, say), MIDI feedback sends SIGKILL and cleans up after it, as below.
- The take ends after Stops after's quiet (`--once`).
- A stop from s4tools.
- Nothing from s4tools for 90 s. s4tools sends a keepalive every 5 s while armed, so a crashed tab or a sleeping computer ends the run. Closing the tab that armed it sends a stop at once.
- The USB connection goes: the gadget isn't "configured" for 3 s.
- The S-4 app restarts. This one is SIGKILL at once, and nothing is put back or ended: the track's ports and the take went with the old app, the new app connects its own inputs, and a REC at exit could start a take in the new app. The same goes if the app restarts while s4-thresh is ending. Only clear evidence counts: the app's pid gone, or another process with it. A sound in the second before MIDI feedback notices can still send REC to the app as it restarts.
- The take reaches 10 minutes.
- It hasn't said it is listening 5 s after it started.
- MIDI feedback stops (it waits up to 1.5 s for the clean-up, then tells s4tools), or dies (`--parent`).

**If it dies without cleaning up** (SIGKILL, a crash), and the S-4 app it was armed against still runs, MIDI feedback does what its exit would have done: if a take was running it sends REC to end it, then it reconnects the input from the `jack_connect` line s4-thresh printed, and checks with `jack_lsp -c` if that fails. s4tools hears event 21, or 22 if the input isn't back or it can't tell (the log then gives the `jack_connect` line to run). s4-thresh flushes its `pre-roll:` and `stop:` lines as it prints them, so MIDI feedback knows what to put back and whether the take has ended. If both die hard, the swap stays until the `jack_connect` line from the log is run or the S-4 restarts (reloading the project should also do it: not tried).

**What it can't see.** REC is a toggle, and nothing here reads the S-4's record state. If a take stops on the S-4 (by hand, or an empty TAPE at 30 s, below), the next REC it sends starts a new take: stop that one on the S-4. While armed, the target track hears its input 43 ms late (the pre-roll), and gets it back when the run ends. A project load on the S-4 while armed may redo the app's JACK connections (not tried).

Any program on the computer that can send MIDI to the S-4 can arm or stop it, as s4tools does. That lets it press REC, and hold a track's input back while armed; it can't run code.

### Build

s4-thresh is built on a computer with zig. There is no ready-made build until it has run on an S-4, and the binary stays out of the repository (`.gitignore`). From the repository, into this folder:

```powershell
python -m pip install ziglang
```

```powershell
python -m ziglang cc -target aarch64-linux-gnu.2.36 -O2 -std=c11 -D_GNU_SOURCE -Wall -Wextra -o device/thresh/s4-thresh device/thresh/s4thresh.c
```

With zig installed on its own, `zig cc` takes the same arguments. Built 2026-12-08 with zig 0.17.1 from PyPI, with no warnings.

### Install

It is a Launcher package, so it needs the Launcher on the S-4, a third-party loader: [its project](https://github.com/desolationjones/s4launcher) explains installing it. s4tools doesn't support the Launcher or take responsibility for it. It also needs MIDI feedback 1.1.0 or later ([device/midi-bridge](../midi-bridge/README.md#install)): without it, it is installed but nothing starts it.

The package: id `s4-thresh`, type `library`, no service. Copy this folder with `s4-thresh` built into it, and run `install.sh`, which runs `launcher-pkg install`. Nothing restarts, so an unsaved project stays. The install step stops if `s4-thresh` is missing, or doesn't run on the S-4 (`--version`). In the commands, `S4_IP` stands for the S-4's address on your network.

```powershell
scp -r device/thresh root@S4_IP:/tmp/
```

```powershell
ssh root@S4_IP "sh /tmp/thresh/install.sh"
```

**Check** in s4tools' **Settings › MIDI ports › MIDI feedback** then says that threshold REC on the S-4 is installed.

Files on the S-4: `/opt/launcher/apps/s4-thresh/` only (the whole folder, test tools included). While armed, the JACK client `s4-thresh` has the target track's input going through it. An OS update removes it.

### Turn off or remove

- **Off without removing:** create `/persistent/s4-thresh.off`. MIDI feedback reads it at each arm, so no reboot is needed, and s4tools then says it is switched off. Delete the file to switch it back on.
- **Remove:** Launcher › Options › Installed libraries, or `/opt/launcher/bin/launcher-pkg remove s4-thresh`. A run in progress is stopped first, with SIGTERM.
- **Stop a run by hand:** stop it in s4tools, or `kill $(pidof s4-thresh)` over SSH (SIGTERM, not `kill -9`).
- Turning MIDI feedback off or removing it turns this off too.

### Tests on a computer

`python device/midi-bridge/test_bridge.py` runs MIDI feedback's side against a fake s4-thresh (on Linux): the arguments, every event, the watchdogs, the clean-up after a hard kill, and that s4-thresh starts at normal priority with SIGPIPE at its default.

The C build ran on 2026-12-08 as an x86-64 build (`-target x86_64-linux-gnu`): `--version` runs without JACK, and a malformed `--rec-dest` or `--parent` stops it with exit 2. It also ran against small stand-ins for libjack and libasound that log what it does (not kept in the repository). Under MIDI feedback's `threshctl.py`: a take that ended after the quiet, a stop from s4tools, a SIGKILL mid-take, and an app restart. On its own: its parent killed mid-take, its parent gone before it started, and JACK refusing its name because another copy has it (it exits 1). Each did what is described above, the swaps, the REC notes (to `--rec-dest`) and the events included. None of it has run with a real JACK, or on an S-4.

## Real takes (2026-12-06)

`jackhit.py` played hits into a track inside the S-4, and s4-thresh sent that track's REC. Projects weren't saved, so takes were read back from the track's output while the tape played them (`thresh_check.py --find`, below). The first two were on S4T THRESH (TAPE on T1); the rest on **S4T THRESH4**, a copy with a TAPE on all four tracks, one test per track with `tapetest.sh`: one hit into the empty tape, then six over a -45 dB noise bed, each 37 frames further into its period.

"N periods" is when the take started, counted from the start of the period in which the sound crossed the threshold. It is always N periods less about 20 frames (0.4 ms), and the take fades in over 1-2 ms.

| Takes | Build | Pre-roll | REC sent into the crossing period | Take started | Against the sound |
|---|---|---|---|---|---|
| S4T THRESH: empty tape, then an overdub | Python | none | 3.1, 3.4 ms | 5, 2 periods | 26.3, 10.3 ms into it |
| T1: empty tape | Python | none | 3.2 ms | 4 periods | 20.9 ms into it |
| T2: empty tape, then six | C | none | 0.7-2.4 ms | about 3; then 2, 2, 1, 4, 3, 3 | 3.4-18.6 ms into it |
| T3: empty tape, then six | Python | 8 periods (42.7 ms) | 2.7-3.7 ms | –; then 6, 1, 1, 1, 3, 2 | 11-39 ms before it |
| T4: empty tape, then six | C | 8 periods (42.7 ms) | 0.7-1.0 ms | –; then 5, 2, 3, 3, 2, 2 | 16-36 ms before it |

- **Without pre-roll, every take lost the hit's attack** (3-26 ms of it, the peak included). **With 8 periods of pre-roll, all 14 takes had the whole hit.** The empty-tape takes with pre-roll had no noise bed, so their start can't be seen, only that nothing of the hit is missing. T2's empty-tape take lies under a later take's tail, so it reads less sharply.
- **The delay is the app's.** `reclat.py` sends REC taps and reads back when the app's log says the record state changed: over 40 taps, 1.2-24.6 ms after the note (median 12.4 ms), spread evenly, as if the app read its MIDI input every 25 ms or so. That and the period the change waits for give the 1-6 periods above. The latest seen, 6 periods, leaves 10 ms of an 8-period pre-roll spare.
- **The C build doesn't save a period** (its REC goes out about 2 ms earlier, small against the app's 0-25 ms), **but it doesn't disturb the app.** Its callback took 12-26 µs on average and 0.6 ms at most, far inside the 5.3 ms period; its runs saw 0-3 xruns, which it didn't cause. The Python build took 0.5 ms on average and up to 2.6 ms without pre-roll (26 xruns in a 20 s take), and up to 11.8 ms with pre-roll (72-98 xruns). In the dry run of 2026-12-05, with the app less busy, it caused none.
- **An empty TAPE sets its length from the first take:** "Recording stopped, sample length set to 965376 frames (20.1 seconds)". Later takes overdub at the tape's position and keep what was there.

**The tape's sound.** Played back, a take is its input through a fixed linear filter (measured on T1; the fits on the other tracks match): coherence 0.98-0.999 at every frequency, a steady offset of 0.4 samples, no wow. It is about -1 dB below 1 kHz, a shelf 5-7 dB down from 1.5 to 15 kHz, then a steep low-pass: -13 dB at 17 kHz, -20 dB at 19 kHz, -37 dB at 21 kHz. That is the whole track at the test project's settings, not necessarily the TAPE alone. It is why takes matched their inputs only loosely the night before (0.65 on the waveform): the steep low-pass, not damage from long overdubs.

**Out of memory, the night before.** A batch recorded T1's output for 56 s with `jackrec.py`, which then held it as Python float lists (about 200 MB) to summarise it. The S-4 (907 MB, no swap) ran out of memory: SSH stopped answering for about 1 h 50 min (ping still did), and the kernel killed the app three times, S4-service restarting it each time. Once jackrec was killed, the S-4 came back by itself with the app running, but `alsa_out` (USB audio to a computer) had quit, so a reboot was needed for that. jackrec now keeps 4-byte arrays, and s4-thresh.py writes its kept input from bytes ([S4-SAFETY.md](../../docs/S4-SAFETY.md)).

## Measuring a take

`--keep WAV` also writes the input from 1 s before the period that crossed to the end of the take (up to 20 s; a ring of the last second, kept inside the callback). `{n}` in the name numbers the takes, and `--once` stops after one take. **`thresh_check.py`** then lines the S-4's take up against that input and says how far into the sound the take starts.

**`jackhit.py`** plays test hits inside the S-4, as a JACK client joined to a track's inputs (JACK adds it to the hardware input), so no cable or person is needed: a noise burst and a 200 Hz tone, each hit with its own noise (`--seed`), at chosen offsets into the period (`--offset`, `--step`), over a steady noise bed if wanted (`--bed -45`). s4-thresh listens to it with `--in jackhit:out_1,jackhit:out_2`. Start jackhit first and wait for its "hit(s) from" line: its ports exist before it can be connected to.

**`tapetest.sh N BUILD DELAY`** runs one track's whole test (above) and records the playback. **`reclat.py`** times the app's response to REC notes from its log, with no audio.

**Without saving the project:** record the track's output with `device/user-plugins/jackrec.py` while the tape plays the takes back, then `thresh_check.py KEPT.wav PLAYBACK.wav --find`. It finds the take among the recording's loud events, models the track's path from input to output as a 65-tap filter (it explains the takes to about -31 dB; 13 taps left -12 dB, because of the tape's steep low-pass), and finds the take's first sample as the point where the output starts to be that input (least squares on both sides). When the recording is quiet just before the take (nothing older on the tape there), the take's first sample above that quiet is used instead, which also catches the start of a fade-in. With a noise bed, this works when the take starts before the sound too. If an older take's tail covers the hit, give `--near SECONDS`. Checked on synthetic takes 15 ms early and 10.9 ms late: both found within 2 samples.

thresh_check lines takes up on second differences: these keep the noisy part of a sound and all but drop low tones, which repeat every cycle and fit many places nearly as well (the first version, on the raw waveform, put two real takes 100 ms out).

In the commands, `S4_IP` stands for the S-4's address on your network.

```powershell
scp device/thresh/s4-thresh device/thresh/s4-thresh.py device/thresh/jackhit.py device/thresh/tapetest.sh device/thresh/reclat.py device/user-plugins/jackrec.py root@S4_IP:/tmp/pdt/
```

```powershell
ssh root@S4_IP "sh /tmp/pdt/tapetest.sh 4 c 42"
```

With the project saved instead, the take is a file: `thresh_check.py KEPT.wav '/data/PROJECTS/<project>.s4project/tapes/scene1_track1_tape.wav'`.

## What the S-4's TAPE does with a REC (2026-12-06, from its log and the track's output)

- **An empty TAPE** records from the REC. Stopped by a second REC, the tape's length is the take's. Left running, it stops itself at 30 s ("Recorded to end of buffer, resizing to max size"), and the tape is then 30 s long (1,440,000 frames).
- **A TAPE that already has a length** overdubs at its current position: what was there stays, and the take goes on, loop after loop, until the next REC. One take left running for 3 min 49 s kept overdubbing the whole time.
- **The tape loops at its own length,** counted from its first take, not from the bar: two hits 66.82 s apart played back 6.82 s apart on the 30 s tape.
- **Until the project is saved, the take is only in memory.** `tapes/` stays empty, and `.tmp/disc_recording/sample_track1.wav`, which the app opens at every REC, holds only a WAV header (the log then says "Discarding recording of 0 frames").
- The REC shows in `/tmp/torso/latest/torso.log` as "Record state changed: Recording" on the track's audio thread (`jack_trackN`), so it takes effect at the start of a period. MIDI PLAY/STOP doesn't show in the log; a press of the PLAY button does.

## Measured on the S-4 (2026-12-05, `--dry-run`, 30 s, the app idle)

- Python: 5,659 callbacks (256 frames at 48 kHz, one per 5.3 ms). The callback took 447 µs on average and 2.0 ms at most, with no xruns. The trigger reached the sending thread 2.2 ms after the period that crossed.
- C (2026-12-06, the app busier): 12-13 µs on average, 0.13-0.58 ms at most, no xruns; REC would go out 2.1 ms after the period that crossed began.

## Not tried yet

- A shorter pre-roll: 6 periods was the latest start seen, so 7 might do, with no margin.
- A DISC track, and MAIN REC (the mix), which may answer REC differently.
- A control from s4tools: built 2026-12-08 ([Armed from s4tools](#armed-from-s4tools-untested-on-the-s-4)), untested on the S-4.
