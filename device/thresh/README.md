# Threshold recording on the S-4 itself

`s4-thresh` listens to the S-4's input inside the S-4 and presses its REC the moment a sound crosses the threshold. s4tools does the same from the computer, and that S-4 take misses about the first 45 ms of the sound (the audio's way over USB, Chrome's blocks, the REC note's way back; VERIFY.md). On the S-4 the sound is seen within one JACK period, but the S-4 app itself takes 1-6 periods to act on a REC note, so the take still misses 3-26 ms. **With the pre-roll (`--delay 42`) nothing was missed:** the takes started 11-39 ms before the sound.

## How it works

- **Audio:** a JACK client (`s4-thresh`). By default it listens to `system:capture_1` and `system:capture_2`, the S-4's inputs, which also feed every track. Any other port works: a track's output, or `mix:out_*`.
- **REC:** a note tap on channel 16 (MAIN 36, T1-T4 37-40, as s4tools sends), written with the ALSA sequencer straight to client 32:0. That is `VirMIDI 4-0`, the port the app reads as its USB MIDI while [the MIDI bridge](../midi-bridge/README.md) runs. The bridge doesn't need changing: the sequencer delivers whole events, so they can't mix with the bridge's bytes.
- **Takes end** after `--hold` seconds below the threshold, with a second tap, and it re-arms. A take it started and hasn't ended gets its second tap at exit, unless it is killed by a signal it doesn't catch (SIGKILL, SIGQUIT). With `--hold 0` takes don't end on quiet: it starts one, and ends it at exit.
- **It can't see whether the S-4 is recording:** each tap toggles REC. If a take stopped on the S-4 itself, by hand or because an empty tape reached 30 s (below), the next tap, at the take's end or at exit, starts a new take instead: stop that one on the S-4. With `--hold 0` this is the tap at exit. The C build's taps can also be the wrong way round after it prints "a REC note could not be sent".
- **Pre-roll, `--delay MS`:** the S-4's REC can't reach back in time, but the track's input can arrive late. The target track then gets this program's copy of the input, delayed by whole periods, in place of the input itself: each `--in` port's connections to that track are swapped for the copy's, and put back at exit (at `--seconds` or after `--once`, on SIGINT, SIGTERM or SIGHUP, or once its output has gone: below). REC then lands before the sound reaches the track. While it runs, that track hears its input that much late, and the app's audio cycle waits for this callback before the track's. Only the target track is changed. If it is killed by a signal it doesn't catch, the swap stays until the project is reloaded; it prints the `jack_connect` line that puts it back.
- **When the SSH session drops:** `ssh root@… "command"`, as below, has no terminal, so nothing sends SIGHUP. Once sshd has seen the connection close, it finds out at the next line it prints, at a take's start or end, and exits then as above (a take it has just started gets its second tap at once). Until a take starts or ends, it runs on: up to `--seconds`, or until it is killed if that is 0 (the default). Stop it then from a new SSH session with `kill` (SIGTERM; for the C build, `kill $(pidof s4-thresh)`), not `kill -9`, so that it puts the swap back and ends a running take. A link that just goes away (Wi-Fi lost, the computer asleep) can take sshd much longer to notice, and until then its prints still go through.
- **Two builds, use the C one.** `s4thresh.c` builds the `s4-thresh` binary: it loads JACK and ALSA with `dlopen`, so zig builds it on any computer, and it sends the REC note from inside the audio callback. `s4-thresh.py` has the same options (Python through ctypes, nothing to build), but it is too slow for the app's audio cycle: see below.

```powershell
zig cc -target aarch64-linux-gnu.2.36 -O2 -std=c11 -D_GNU_SOURCE -Wall -Wextra -o device/thresh/s4-thresh device/thresh/s4thresh.c
```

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
- A control from s4tools: s4tools arms it and sets the threshold over MIDI, through the bridge.
