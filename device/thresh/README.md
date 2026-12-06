# Threshold recording on the S-4 itself

`s4-thresh.py` listens to the S-4's input inside the S-4 and presses its REC the moment a sound crosses the threshold. s4tools does the same from the computer, and that S-4 take misses about the first 45 ms of the sound (the audio's way over USB, Chrome's blocks, the REC note's way back; VERIFY.md). On the S-4 the sound is seen within one JACK period.

## How it works

- **Audio:** a JACK client (`s4-thresh`), through ctypes on `libjack.so.0`. By default it listens to `system:capture_1` and `system:capture_2`, the S-4's inputs, which also feed every track. Any other port works: a track's output, or `mix:out_*`.
- **REC:** a note tap on channel 16 (MAIN 36, T1-T4 37-40, as s4tools sends), written with the ALSA sequencer (ctypes on `libasound.so.2`) straight to client 32:0. That is `VirMIDI 4-0`, the port the app reads as its USB MIDI while [the MIDI bridge](../midi-bridge/README.md) runs. The bridge doesn't need changing: the sequencer delivers whole events, so they can't mix with the bridge's bytes.
- **Takes end** after `--hold` seconds below the threshold, with a second tap, and it re-arms. A take still running when it exits gets its second tap then, so the S-4 is never left recording.
- **Pre-roll, `--delay MS`:** the S-4's REC can't reach back in time, but the track's input can arrive late. The target track then gets this program's copy of the input, delayed by whole periods, in place of the input itself: each `--in` port's connections to that track are swapped for the copy's, and put back at exit (SIGINT, SIGTERM, or SIGHUP when the SSH session drops). REC then lands before the sound reaches the track. While it runs, that track hears its input that much late, and the app's audio cycle waits for this callback before the track's. Only the target track is changed. If it is killed with SIGKILL, the swap stays until the project is reloaded; it prints the `jack_connect` line that puts it back.
- **Two builds:** `s4-thresh.py` (Python through ctypes, nothing to build) and `s4thresh.c`, the same options in C. The C build sends the REC note from inside the audio callback instead of waking a second thread, and its callback costs microseconds. It loads JACK and ALSA with `dlopen`, so zig builds it on any computer:

```powershell
zig cc -target aarch64-linux-gnu.2.36 -O2 -std=c11 -D_GNU_SOURCE -Wall -Wextra -o device/thresh/s4-thresh device/thresh/s4thresh.c
```

## Measured on the S-4 (2026-12-05, `--dry-run`, 30 s, the app idle)

- 5,659 callbacks (256 frames at 48 kHz, one per 5.3 ms). The callback took 447 µs on average and 2.0 ms at most.
- **No xruns**, from JACK or in the app's log.
- The trigger reached the sending thread 2.2 ms after the period that crossed. With up to one period of detection that is roughly **2-8 ms from sound to REC**, against about 45 ms from s4tools.

Python is fast enough for a test, but it runs inside the S-4's audio cycle: everything waits for it. Hence the C build above.

## Real takes (2026-12-06, Python build, a test hit into T1)

`jackhit.py` played a hit into T1 inside the S-4, and s4-thresh sent T1's REC. The project wasn't saved, so the takes were read back from T1's output while the tape played them (`thresh_check.py --find`, below).

| Take | REC sent after the crossing period began | Take starts into the sound | In periods after the crossing period |
|---|---|---|---|
| 1 (empty tape) | 3.1 ms | 26.3 ms | 5, less 20 frames |
| 2 (overdub) | 3.4 ms | 10.3 ms | 2, less 19 frames |

- **10-26 ms lost, against about 45 ms from the PC** (VERIFY.md). The hit's peak, in its first ms, was lost both times.
- The S-4 starts recording 1-4 periods after the note arrives, always about 20 frames (0.4 ms) before a period boundary, and the take fades in over about 2 ms. Two takes are too few to show the spread, or whether an empty tape is slower to start.
- Both takes then sat under the second take's 3 min 49 s of overdub (`--keep` never ended a take then; fixed). Played back, they matched their inputs only loosely (0.65 on the waveform), so either the tape doesn't play back cleanly or long overdubs smear it. A fresh take will tell.

**Out of memory, the same night.** A batch of six takes recorded T1's output for 56 s with `jackrec.py`, which then held it as Python float lists (about 200 MB) to summarise it. The S-4 (907 MB, no swap) ran out of memory: SSH stopped answering for about 1 h 50 min (ping still did), and the kernel killed the app three times, S4-service restarting it each time. Once jackrec was killed, the S-4 came back by itself with the app running, but `alsa_out` (USB audio to a computer) had quit, so a reboot is needed for that. jackrec now keeps 4-byte arrays ([S4-SAFETY.md](../../docs/S4-SAFETY.md)). The batch, the C build and `--delay` are therefore written but not yet run on the S-4.

## Measuring a take

`--keep WAV` also writes the input from 1 s before the period that crossed to the end of the take (a ring of the last second, kept inside the callback; about 0.07 ms more per period). `{n}` in the name numbers the takes, and `--once` stops after one take. **`thresh_check.py`** then lines the S-4's take up against that input and says how far into the sound the take starts. The test project **S4T THRESH** (on the S-4, from S4T TIMING) has a TAPE on T1 and TRACK RECORD quantisation NONE.

**`jackhit.py`** plays test hits inside the S-4, as a JACK client joined to a track's inputs (JACK adds it to the hardware input), so no cable or person is needed: a noise burst and a 200 Hz tone, each hit with its own noise (`--seed`), at chosen offsets into the period (`--offset`, `--step`), over a steady noise bed if wanted (`--bed -45`). s4-thresh listens to it with `--in jackhit:out_1,jackhit:out_2`.

**Without saving the project:** record the track's output with `device/user-plugins/jackrec.py` while the tape plays the takes back, then `thresh_check.py KEPT.wav PLAYBACK.wav --find`. It finds the take among the recording's loud events, models the track's path from input to output as a short filter (the tape plays back through interpolation, so it isn't a plain gain), and finds the take's first sample as the point where the output starts to be that input (least squares on both sides). When the recording is quiet just before the take (nothing older on the tape there), the take's first sample above that quiet is used instead, since a poor fit pulls the least-squares point late (by about 5 ms on the two takes above). It also prints how the take fades in. With a noise bed, this works when the take starts before the sound too. Checked on synthetic takes 15 ms early and 10.9 ms late: both found within 2 samples.

thresh_check lines takes up on second differences: these keep the noisy part of a sound and all but drop low tones, which repeat every cycle and fit many places nearly as well (the first version, on the raw waveform, put two real takes 100 ms out).

```powershell
ssh root@192.168.1.55 "python3 /tmp/s4-thresh.py --target t1 --thresh -20 --once --keep /tmp/kept.wav --seconds 120"
```

Then save the project on the S-4, and:

```powershell
ssh root@192.168.1.55 "python3 /tmp/thresh_check.py /tmp/kept.wav '/data/PROJECTS/S4T THRESH.s4project/tapes/scene1_track1_tape.wav'"
```

## What the S-4's TAPE does with a REC (2026-12-06, from its log and the track's output)

- **An empty TAPE** records from the REC. Left running, it stops itself at 30 s ("Recorded to end of buffer, resizing to max size"), and the tape is then 30 s long (1,440,000 frames).
- **A TAPE that already has a length** overdubs at its current position: what was there stays, and the take goes on, loop after loop, until the next REC. One take left running for 3 min 49 s kept overdubbing the whole time.
- **The tape loops at its own length,** counted from its first take, not from the bar: two hits 66.82 s apart played back 6.82 s apart on the 30 s tape.
- **Until the project is saved, the take is only in memory.** `tapes/` stays empty, and `.tmp/disc_recording/sample_track1.wav`, which the app opens at every REC, holds only a WAV header (the log then says "Discarding recording of 0 frames").
- The REC shows in `/tmp/torso/latest/torso.log` as "Record state changed: Recording" on the `jack_track1` thread, so it takes effect at the start of a period.

## Not tried yet

- **The batch:** six takes at different offsets into the period (`jackhit.py --count 6 --every 3 --step 37 --bed -45`), to see how the S-4's start spreads. Record the playback in short pieces, or with the fixed jackrec.
- **The C build** on the S-4: callback time, and whether sending REC from the callback saves a period.
- **`--delay`** (pre-roll): with 6-8 periods (32-43 ms) the take should start before the sound. Test it with jackhit first (its connections to the track are the ones swapped, not the app's own).
- A fresh empty TAPE, to see whether takes play back cleanly.
- A control from s4tools: s4tools arms it and sets the threshold over MIDI, through the bridge.

```powershell
scp device/thresh/s4-thresh.py root@192.168.1.55:/tmp/
```

```powershell
ssh root@192.168.1.55 "python3 /tmp/s4-thresh.py --dry-run --seconds 30"
```
