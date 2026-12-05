# Threshold recording on the S-4 itself

`s4-thresh.py` listens to the S-4's input inside the S-4 and presses its REC the moment a sound crosses the threshold. s4tools does the same from the computer, and that S-4 take misses about the first 45 ms of the sound (the audio's way over USB, Chrome's blocks, the REC note's way back; VERIFY.md). On the S-4 the sound is seen within one JACK period.

## How it works

- **Audio:** a JACK client (`s4-thresh`), through ctypes on `libjack.so.0`. By default it listens to `system:capture_1` and `system:capture_2`, the S-4's inputs, which also feed every track. Any other port works: a track's output, or `mix:out_*`.
- **REC:** a note tap on channel 16 (MAIN 36, T1-T4 37-40, as s4tools sends), written with the ALSA sequencer (ctypes on `libasound.so.2`) straight to client 32:0. That is `VirMIDI 4-0`, the port the app reads as its USB MIDI while [the MIDI bridge](../midi-bridge/README.md) runs. The bridge doesn't need changing: the sequencer delivers whole events, so they can't mix with the bridge's bytes.
- **Takes end** after `--hold` seconds below the threshold, with a second tap, and it re-arms.

## Measured on the S-4 (2026-12-05, `--dry-run`, 30 s, the app idle)

- 5,659 callbacks (256 frames at 48 kHz, one per 5.3 ms). The callback took 447 µs on average and 2.0 ms at most.
- **No xruns**, from JACK or in the app's log.
- The trigger reached the sending thread 2.2 ms after the period that crossed. With up to one period of detection that is roughly **2-8 ms from sound to REC**, against about 45 ms from s4tools.

Python is fast enough for a test, but it runs inside the S-4's audio cycle: everything waits for it. A C version would take about 10 µs per callback; it needs an aarch64 toolchain (none on this computer yet).

## Not tried yet

- Sending the REC for real (`--dry-run` off), into a test project with a track armed. Then compare the take's start with a click, as VERIFY.md did for the 45 ms.
- **Pre-roll with nothing cut:** the client could keep the last second of input and write its own WAV into `/data/SAMPLES/RECORDINGS`, starting before the sound. The S-4's own REC can't be given a pre-roll; this take would be a sample to load instead. Better done in C.
- A control from s4tools: s4tools arms it and sets the threshold over MIDI, through the bridge.

```powershell
scp device/thresh/s4-thresh.py root@192.168.1.55:/tmp/
```

```powershell
ssh root@192.168.1.55 "python3 /tmp/s4-thresh.py --dry-run --seconds 30"
```
