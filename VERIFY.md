# Hardware verification

The app's export checked on the S-4 itself. `tools/verify_build.js` builds **S4T VERIFY** through the app's real export. It uses test samples with known content from `tools/verify_gen.py`: 8 beats, each a click plus a tone at 400 + 100·k Hz, and a seamless 440 Hz sine. `tools/verify_play.js` plays the 10 scenes over MIDI. `tools/record10.ps1` records the S-4's 10 USB returns (master and T1–T4), and `tools/verify_analyze.py` measures them. The analyzer passes its own self-test on the source samples with known changes applied.

Run 2026-10-16 (`verify_rec2.wav`), S-4 OS 2.x, project tempo 120. Effects were bypassed on every track except in the effects test.

| What | Set in the app | Measured on the S-4 | |
|---|---|---|---|
| DISC SYNC, sample at 120 | — | clicks every 0.500 s, beats 0–7 in order | ✓ |
| Material LEVEL | −6 dB | −6.00 dB | ✓ |
| REVERSE | on | beats 7…0 | ✓ |
| START / LENGTH (grid 1/4) | 2 / 4 beats | beats 2,3,4,5 looping | ✓ |
| OFFSET | +0.6 s | content 0.600 s further into the sample: unit is seconds | ✓ |
| AS RECORDED (FREE tempo) | — | 0.500 s, in order | ✓ |
| DISC SPEED | +1 oct | 879.96 Hz (−0.1 c) | ✓ |
| DISC SPEED MAJOR | +4 | 554.33 Hz (−0.1 c); on the clicks ×1.2599 and 0.397 s: varispeed (pitch and tempo move together) | ✓ |
| DISC SPEED | −1 oct | ×0.5, clicks every 1.0 s | ✓ |
| S-4 STRETCH, chromatic | +7 | 658.79 Hz (−1.2 c)¹ | ✓ |
| S-4 STRETCH, pentatonic | +5 | 587.35 Hz (+0.1 c)¹ | ✓ |
| S-4 STRETCH, 100 BPM sample at 120 | 0 | clicks every 0.500 s, ×1.0001¹ | ✓ |
| S-4 STRETCH on the clicks | −5 | ×0.7498 (+1.4 c)¹, 0.500 s | ✓ |
| DISC SYNC, 100 BPM sample at 120 | — | 0.500 s, ×1.2 | ✓ |
| TAPE SYNC, 100 BPM sample at 120 (FREE speed correction +3.156 st, LENGTH 9.6 beats) | — | 0.500 s, ×1.2, no gap at the loop point: TAPE LENGTH counts tape time | ✓² |
| TAPE / DISC stretched by the app (BEATS) | — | 0.500 s, ×1.0 | ✓ |
| TAPE SPEED chromatic | +5 | 587.28 Hz (−0.1 c) | ✓ |
| TAPE SPEED octaves ('') | −12 | 220.00 Hz | ✓ |
| POLY, note 60, PITCH 0 | — | 439.96 Hz: note 60 plays the sample at its own pitch | ✓ |
| POLY PITCH | +3 | +300.1 c against PITCH 0 | ✓ |
| POLY PITCH FREE | +2.5 | +250.0 c against PITCH 0 | ✓ |
| DISC AS RECORDED, SPEED FREE | +2 | 493.85 Hz (−0.1 c) | ✓ |
| DISC SYNC, SPEED MINOR | −4 | 349.19 Hz (−0.2 c) | ✓ |
| DISC AS RECORDED, SPEED | +1 oct | 879.93 Hz (−0.1 c) | ✓ |
| SEND T1 → T2 (T2 BYPASS, input SENDS ONLY) | −6 dB | −6.00 dB | ✓ |
| Effects left at the S-4's defaults vs bypassed | — | not a valid test: that track's empty effect slots inherited "bypassed" from the scene before (see VERIFY2) | ✗ |
| COLOR (DEFORM) DRIVE | 0.5 | THD −13 dB, +4.6 dB | ✓ |
| Mixer T4 −6 dB, pan −0.5, on T4's own return | — | L −0.66 dB, R −8.32 dB against a centred track at 0 dB | open³ |
| Scene 10 (T4 alone) | — | T4 silent; T2 and T3 kept scene 9's sound | open⁴ |

¹ The S-4's STRETCH is granular, with grains of about 24 ms at 83.6 Hz. A pure tone comes out as a comb of lines 83.6 Hz apart. The pitch is the comb's centre, solved from the two strongest lines with a Hann-grain model. That model predicts the measured line ratios exactly (−6.4 dB against −6.1 dB measured, and −14.8 dB against −14.8 dB measured).
² The TAPE softens the very first click at transport start. The analyzer misses that click, but the beat-0 tone plays at full level.
³ Pan is applied on the per-track returns. Whether the mixer LEVEL is, and what the pan law is, needs a track alone on the master (VERIFY2).
⁴ Under investigation: the file naming of two-digit scenes (`scene10_track4.wav`), and what an empty track in a scene does (VERIFY2).

## VERIFY2 (2026-10-16)

`tools/verify2_build.js`, `verify2_play.js`, `verify2_analyze.py` and `verify2_saved.py` (the saved project read back).

| What | Measured | |
|---|---|---|
| Scenes 10, 11, 12, 20, 99, 100, 128 (own samples `discs/scene<N>_track<T>.wav`) | each plays its own pitch (−0.1 … +0.1 c): two- and three-digit scene file names are right | ✓ |
| DISC / BYPASS / TAPE / POLY without a sample, right after a scene where all four play | silent: samples are not inherited | ✓ |
| All four effects on at the S-4's defaults, written out (554 Hz tone) | +0.03 dB, THD −77.6 dB against bypassed (at 440 Hz it is −1.09 dB: see VERIFY3) | ✓ |
| COLOR (DEFORM) DRIVE 0.5 | THD −13.2 dB, +4.6 dB | ✓ |
| Mixer LEVEL −6 dB, centre | −6.00 dB on the master and on the track's own return (both post-fader) | ✓ |
| Mixer pan +1 (0 dB) | R +6.02 dB, L silent, on master and return | ✓ |
| Mixer −6 dB, pan −0.5 | L −0.67 dB, R −8.32 dB on master and return | law open¹ |
| Mode names kept after a save | all 13 other scales (dorian … tetratonic), RAND PITCH 'random', CRUSH 'redux', FOLLOW 'track 4' and 'mix'; 'fifths' is MOSAIC's default and comes back as '' | ✓ |
| FOLLOW 'input 1/2', 'input 1' | reset to '' (MATERIAL); the scene still loads | not valid names |
| Effect slots left empty (`{}`) after a scene | the on / bypass state is carried over, the values reset: a DEFORM-drive track came back undistorted but +1.46 dB louder than bypassed² | ✗ for the app |
| Modulator slots left empty | the previous scene's modulators are carried over (and saved into the scene) | ✗ for the app |
| Sends left empty | not carried over | ✓ |

¹ Hard pan doubles the side (+6.02 dB) but the centre is 0 dB, so it isn't a plain sin / cos law. VERIFY3 pans −1, −0.5 and +0.5 at 0 dB.
² VERIFY3 measures each effect alone at its defaults.

**Consequence for the app:** in scenes it creates, it must write every effect and modulator slot out in full: the S-4's defaults when nothing is set. Otherwise a scene sounds different depending on the scene played before it. Imported S-4 projects keep their own blocks.

## VERIFY3 (2026-10-16)

`tools/verify3_build.js` (built before the exporter change, so scenes 10–13 are VERIFY's scenes 9 / 10 byte for byte), `verify3_play.js`, `verify3_analyze.py`.

| What | Measured (440 Hz sine, against all bypassed) | |
|---|---|---|
| MOSAIC alone at its defaults | +0.00 dB, clean | ✓ |
| RING alone at its defaults | −2.55 dB (a filterbank: depends on the note) | ✓ |
| DEFORM alone at its defaults | +1.46 dB, clean: the "+1.46 dB" of VERIFY2 | ✓ |
| VAST alone at its defaults | +0.00 dB | ✓ |
| All four at their defaults | −1.09 dB (= −2.55 + 1.46) | ✓ |
| Pan −1 / −0.5 / +0.5 at 0 dB | L +6.02 / R off; L +5.33 R −2.32; L −2.32 R +5.33 dB (return and master alike) | ✓ |
| VERIFY's scene 9 → 10, replayed | fails again the same way (T1 silent, T2 / T3 keep scene 9, T4 silent) | reproduced |
| The same scene 10 without its FOLLOW modulators | plays correctly (T4 alone) | ✓ |

**Pan law** (now in the app's preview, `A.panGains`): at exactly 0, unity on both sides; otherwise L = 2·cos θ, R = 2·sin θ with θ = (pan + 1)·π/4. This fits all five measured points, including VERIFY2's −6 dB / −0.5 (L −0.67, R −8.32). Pans between 0 and ±0.5 have not been measured.

**A fresh S-4 track is not perfectly neutral:** RING and DEFORM at their defaults change the level. The export writes the S-4's defaults out for anything not set, which matches a fresh S-4 track. Bypass is the cleanest option.

**VERIFY scene 10:** the FOLLOW modulators the test put there make the S-4 drop the rest of that scene (T1 had four FOLLOWs with input names 'input 1/2', 'input 1', 'input 2', 'track 1'; T2 had four with 'track 2', 'track 3', 'mix', 'material'). A single invalid name does not do it (VERIFY2); VERIFY4 isolates it.

**FOLLOW INPUT names**, read from VERIFY3 after setting them on the S-4's screen and saving: MATERIAL = '' (default), INPUT 1/2 = 'in1/in2', INPUT 1 = 'in1', INPUT 2 = 'in2', TRACK 1–4 = 'track 1' … 'track 4', MIX = 'mix'. All are offered in the app.

## VERIFY4 (2026-10-16)

`tools/verify4_build.js`, `verify4_play.js`, `verify4_analyze.py` (`verify4_rec1.wav`), and `verify4_replay.js` / `verify4_replay_analyze.py` (`verify4_rec2.wav`: scene 2 three times, then scene 1 twice).

| What | Measured | |
|---|---|---|
| VAST TIME, mode '' (the default), steps 5 / 6 / 7 / 8 / 9 / 10 / 11 at 120 BPM, on a single click | echo after 2.999 / 1.500 / 0.751 / 0.377 / 0.190 / 0.096 / 0.049 s = 1/1 … 1/64 **dotted** | ✓¹ |
| VAST TIME 'triplet', step 8 | 0.169 s = 1/8T | ✓¹ |
| MOSAIC PITCH chromatic +7 / MINOR −4 / FIFTHS (default) +7 / 0 | 658.08 / 350.99 / 658.08 / 440.11 Hz (−3.1 / +8.7 / −3.1 / +0.4 c)² | ✓ |
| Mixer pan +1/64, +6/64, ±0.25 at 0 dB, on the returns | L +2.90 R +3.12; L +2.32 R +3.60; L +0.91 R +4.42 (mirrored for −0.25) dB: the pan law to ±0.01 dB | ✓ |
| FOLLOW names that are valid, in T1 and T2 (all four slots) | the scene loads | ✓ |
| VERIFY's T2 FOLLOW blocks ('track 2', 'track 3', 'mix', 'material') | loads ('material' alone too: reset to '') | ✓ |
| VERIFY's T1 FOLLOW blocks ('input 1/2', 'input 1', 'input 2', 'track 1') | scene dropped: the previous scene keeps playing | ✗ |
| T1 'input 1/2' in MOD 1 + 'input 1' in MOD 2 | dropped | ✗ |
| T1 'input 1' in MOD 2 only (MOD 1 untouched) | dropped | ✗ |
| METER TRACK PLAY / TRACK RECORD / MAIN RECORD stored 3 / 4 / 5, read on the screen | 1/4, 1/2, 1 BAR; after 4 BAR (7) the list goes back to NONE, so there is no 8 BAR | ✓ |

¹ The echoes land 0–3 ms after the note length: the envelope runs in 1 ms steps, and VAST softens the repeat. Tolerance is 4 ms or 1 %, still far apart from the other modes (1/64: dotted 46.9 ms, straight 31.3, triplet 20.8). The S-4's backups store VAST TIME modes '', 'straight' and 'triplet'. VAST TIME is the only parameter with a 'straight', and its default 8 shows as 1/8D. So **VAST TIME's default mode '' is DOTTED and STRAIGHT is stored as 'straight'**. That also explains CAL3: 'dotted' is not a name, it was reset to '', and the screen showed 1/8D. The app now offers DOTTED (''), STRAIGHT ('straight'), TRIPLET and FREE.
² MOSAIC's grain comb, measured at its centre.

**VAST glides to a new TIME:** when a scene changes the delay time, the delay slides to it over about a second. The first play of scene 2 after scene 1 gave 0.39 s for 1/16D (0.1875 s), 0.25 s for 1/32D and 0.069 s for 1/64D. The second play gave the exact values.

**An invalid FOLLOW INPUT name in modulator slot 2 or later makes the S-4 drop the whole scene.** It keeps playing the previous scene. In MOD 1 the same name is reset to MATERIAL and the scene loads (VERIFY2). The app only offers the nine names the S-4 saves itself, and an imported project keeps the S-4's own names.

**VERIFY4 saved on the S-4 and read back** (`tools/uploads/S4T_VERIFY4.zip` against the saved project.json):
- MOSAIC PITCH kept 'chromatic' and 'minor'; VAST TIME kept '' and 'triplet'. The screen showed scene 1's VAST TIME as 1/1D, 1/2D, 1/4D, 1/8D.
- The scenes that loaded (5, 9, 11) came back as exported, with 'material' reset to ''. The S-4 also fills in `default_sample_tempo`.
- **The dropped scenes (7, 13, 15) lose their data on save.** T2–T4 are byte-for-byte copies of the scene before. T1 has its own (empty) material, and its modulators are only partly read: an invalid name comes back as '', and the slots after it are the S-4's defaults. This is an S-4 bug worth reporting to Torso: one bad name silently overwrites three tracks of a scene.

## VERIFY5 (2026-10-16)

`tools/verify5_build.js`, `verify5_play.js` and `verify5_analyze.py` (`verify5_rec1.wav`, plus `verify5_rec2.wav`: scenes 1, 2, 1 replayed). The saved project was read back against the export.

| What | Measured | |
|---|---|---|
| VAST TIME 'straight' 1/8, 1/16, 1/1 | echo after 0.253, 0.128, 2.003 s | ✓ |
| VAST TIME FREE 2 Hz | 0.503 s: the delay is 1 / Hz | ✓ |
| VAST TIME steps 4 and 3: straight 2/1, 4/1; dotted 2/1D, 4/1D | 4.002, 8.002, 6.002, 12.001 s: no cap up to 12 s | ✓ |
| MOD 1 WAVE → DISC SPEED, routed by the app, RATE 7 in mode '' | 0.4994 s per cycle = 1/4 **straight** | ✓ |
| WAVE RATE 7 'dotted', and FREE 1.5 | 0.7497 s (1/4D), 0.6675 s (1.5 Hz) | ✓ |
| WAVE SHAPE 0 / 1 / 2 | sine / triangle / square, from the pitch trace (fit 0.993 / 0.996 / 0.989); the screen shows SINE, TRIANGLE, SQUARE | ✓ |
| Routing amount +0.1, bipolar (mode 0) | ±7.2 st on DISC SPEED FREE: a tenth of its full ±36 st range | ✓ |
| Routing amount +0.1, unipolar (mode 1) | 0 … +7.3 st (mean +3.6): upward only | ✓ |
| Routing amount −0.1, bipolar | the mirror image of +0.1 (correlation −0.98) | ✓ |
| DISC FREEZE, freeze_position 1152 / 105600 | a steady grain loop (the STRETCH engine) on the tone at 0.024 s / 2.2 s (400.55 / 799.12 Hz): **freeze_position is in samples** | ✓ |
| Scale modes in the scene active at load (DISC SPEED 'major' / 'minor' in SYNC, MOSAIC 'minor', FREE +2) | right pitches, and kept after a save: CAL3's fallback to 'octaves' did not happen again | ✓ |
| DISC LOOP off with the region = the whole sample | the click came back after 8 s, as with LOOP on: this test can't tell (needs a region shorter than the sample) | open |
| Read on the screen | DEFORM TILT '' = MID, RING DECAY '' = SUSTAIN, VAST TIME 'straight' 8 = STRAIGHT 1/8 | ✓ |
| Saved and read back | equal to the export apart from float32 rounding of the random buffers; 'straight', 'major' in SYNC, shapes, routings and freeze positions kept | ✓ |

**Recording note:** the first seconds of any capture run sharp. It starts at +5 c and falls to +1 c over 4 s, the same on every track. Scene 1 replayed later in the same capture is at 0 c. So start the recorder about 10 s before the first play.

**MOSAIC RATE** '' is STRAIGHT. In VERIFY4's recording, MOSAIC at its default (step 9) gives grain lines exactly 8.0 Hz apart, which is 1/16 at 120 BPM.

**DISC SPEED in SYNC:** the S-4's screen offers no scale there, and one turn of the knob on a SYNC track stored as 'octaves' moves it +12. The S-4's own saves always store SYNC speeds as 'octaves' with whole octaves (354 of 354). A scale mode written by the app is kept and played (+4 MAJOR = 554 Hz), and it still sets the knob's steps: on a SYNC track stored as MAJOR +4, one turn went to +5. Decided (2026-10-16): the app offers OCTAVES only in SYNC. A scale already stored on a SYNC track (imported, or carried over from FREE) is shown and kept as it is.

## VERIFY6 (2026-10-20)

`tools/verify6_build.js`, `verify6_play.js` and `verify6_analyze.py` (`verify6_rec1.wav`). The recorder was started 10 s before the first scene.

| What | Measured | |
|---|---|---|
| DISC SYNC, region START 2 LENGTH 2 (beats), LOOP on | beats 2 3 2 3 … every 0.500 s for 12 s | ✓ |
| The same region, LOOP off | identical: 2 3 2 3 … for 12 s | ✓¹ |
| START 0 LENGTH 2, LOOP off | 0 1 0 1 … for 12 s | ✓¹ |
| START 6 LENGTH 2 (the sample's last beats), LOOP off | 6 7 6 7 … for 12 s | ✓¹ |
| WAVE RATE 3 / 2 / 1 / 0 (mode '') on DISC SPEED | 8.00 / 16.00 / 32.00 / 64.00 s per cycle = 4/1, 8/1, 16/1, 32/1 at 120 BPM | ✓ |

With VERIFY4–6, every note-length step from 0 to 11 is now timed on the S-4 (32/1 … 1/64).

¹ As expected. LOOP only matters when the DISC's LENGTH is longer than the sample: with LOOP off the sample plays once, then silence until the region comes round (observed on the S-4, 2026-10-20). Here the regions were shorter than the sample. The S-4 showed LOOP off on T2 and on on T1, so the stored value was taken. The app caps LENGTH at the sample, so LOOP only matters for imported tracks; the switch carries this as a hint.

## Scene QUANTIZE (2026-10-20)

Set on the S-4's screen and saved, then read from the saved project.json:

| Set on the S-4 | Stored in `global_slots.scene.scene.quantize` |
|---|---|
| FREE, screen 0.500 Hz | `{value: 0.49999997, mode: 'free'}`: the value is in Hz, 0.020 to 50 (the knob's ends, read on the screen) |
| OFF | `{value: 0, mode: 'off'}` |
| SAMPLE END, TRACK 2 | `{value: 1, mode: 'sample end'}`: the track counted from 0 (saves with 0 for T1 and 3 for T4) |

STRAIGHT ('') / TRIPLET / DOTTED keep a step of the note-length list (VERIFY4–6).

The app's QUANTIZE control offers all six modes, in Project settings and in the scene list's Scene launch panel:
- TRACK 1–4 under SAMPLE END;
- a value in Hz under FREE;
- nothing under OFF.

Imported, the S-4's own SAMPLE END / TRACK 2 save shows as such and exports unchanged.

## USB audio in Chrome and the threshold recorder (2026-10-21)

- **Chrome gets 2 of the S-4's 10 USB channels**: `getUserMedia` reports `channelCount` max 2, and `exact: 10` is refused. The 2 are the main pair. With MON on T1 and T2, their input noise in Chrome matched a 10-channel Windows capture (record10.ps1): Chrome L to main L at 0.905 and Chrome R to main R at 0.900 (16-bit rounding of very quiet noise keeps it below 1), the T1 / T2 returns at 0.54-0.66 (they are part of the main mix), T3 / T4 at 0. Chrome reports 7-10 ms of input latency and delivers 10 ms blocks.
- **A track passes USB or input audio only with MON on (or while recording)** (observed on the S-4). Tones sent to every USB input with no track monitoring came back as silence.
- **Threshold REC on the S-4 misses about 45 ms**. Setup: TAPE on T1 with MON on, TRACK RECORD quantisation NONE, threshold -15 dB, one sharp sound into the input. The app sent T1's REC on the first 10 ms block above the threshold, and the S-4's tape (scene1_track1_tape.wav, 2.07 s) was lined up against a separate capture of the main out. Three windows of the tape agree on the same point within 0.8 ms.

  | In the main-out capture | ms |
  |---|---|
  | sound starts (4x the noise floor) | 2988.9 |
  | crosses -15 dB | 2991.2 |
  | REC sent (Chrome's sample count at that moment) | about 3000 |
  | the S-4's tape starts | 3034.4 |

  So the tape starts 45 ms into the sound, already at -13 dB. About 11 ms of that is before the REC goes out (the rise to the threshold and the rest of Chrome's 10 ms block); the rest is the audio reaching the PC, the note reaching the S-4 and the S-4 starting to record, which the app can't shorten. One take, so expect a few ms either way. A PC take with pre-roll keeps the whole sound.

## Threshold REC from inside the S-4 (2026-12-06)

- **Without pre-roll, takes start 3-26 ms into the sound, against about 45 ms from the PC. With an 8-period pre-roll (`--delay 42`), all 14 takes had the whole sound, starting 11-39 ms before it.** `device/thresh/s4-thresh` ran on the S-4. Test hits were played into a track inside JACK (`jackhit.py`, no cable), and the REC went to that track through the MIDI bridge's virtual port. The projects weren't saved, so the takes were read back from the track's output while the tape played them (`thresh_check.py --find`). 24 takes on S4T THRESH and S4T THRESH4 (a TAPE on every track), both builds.
- The S-4 starts recording 1-6 periods after the period in which the sound crossed the threshold, always about 20 frames before a period boundary, fading in over 1-2 ms. That delay is the app's: timed from its log (`reclat.py`), it acts on a REC note 1.2-24.6 ms after it's sent (40 taps, median 12.4 ms). The C build sends REC about 2 ms sooner, which doesn't change that, but its callback costs about 20 µs against Python's 0.5 ms; Python caused 26-98 xruns per run. Details: [device/thresh](device/thresh/README.md).
- A take plays back as its input through a fixed linear filter: about -1 dB below 1 kHz, 5-7 dB down from 1.5 to 15 kHz, and a steep low-pass above 16 kHz (-20 dB at 19 kHz).

## Calibration round 4: the CC curves Live lacked (2026-10-22)

**S4T CAL4** (`tools/cal4_build.js`) has 32 scenes of a 4 s, 220 Hz sine (8 beats at 120 BPM), with the material in each tempo and speed mode. `tools/cal4_send.js` set one or two parameters per track over MIDI, scene by scene, at CC 0, 18, 36, 54, 73, 91, 109 and 127. It then set the mixer, COMPRESS, MAIN and macros 1–8, and the S-4 saved the project. `tools/cal4_fit.py` checks each curve against the saved project.json: every value matches to float precision. x = CC / 127.

| Parameter (CC) | Stored value |
|---|---|
| DISC / TAPE SPEED (46) | −36 + 72x semitones; OCTAVES and the scales take the nearest step, DISC STRETCH whole semitones |
| DISC TEMPO (47) | 20 + 979x BPM in every tempo mode; whole BPM in SYNC |
| DISC START (48), SYNC | grid step round(x (n − 1)) of the n steps in the sample (grid 1/4: 0–7 beats; grid 1/16: 0–7.75) |
| DISC LENGTH (49), SYNC | grid steps round(x (n − 1)) + 1 (1/4: 1–8 beats; 1/16: 0.25–8) |
| DISC START / LENGTH, AS RECORDED | x times the sample's length in seconds (0–4 s) |
| TAPE LENGTH (49), grid 1/1 | 1 + round(14x) bars, 4–60 beats at 120 BPM (60 beats = the 30 s a TAPE holds; other tempos: round 5) |
| TAPE LEVEL (50) | the material LEVEL curve: −100 to +12 dB (−50.63 dB at 18, +2.64 dB at 73) |
| POLY PITCH (46) | −12 + 24x semitones, unrounded in CHROMATIC too |
| POLY START / LENGTH (48 / 49) | x |
| Mixer LEVEL (46–49, ch 16) | −100 to +6 dB, the same exponential shape with k = 3: 0 → −100, 64 → −13.04, 100 → +1.04, 127 → +6 |
| Mixer PAN (54–57) / FILTER (50–53) | −1 + 2x |
| COMPRESS (58) | x (64 → 0.504) |
| MACRO 1–8 (46–53, ch 15) | −1 + 2x (with or without routings: round 5) |
| MAIN (61) | not stored in the project (its curve: [2026-12-16](#main-2026-12-16)) |

The save also showed two things the app doesn't depend on. The S-4 added `default_sample_tempo` to the unused DISC entry of TAPE and POLY tracks. After TEMPO or SPEED was set on a STRETCH DISC, it changed that DISC's START / LENGTH grid (to 1/1 and 1/16).

Fed back into Live (`S4.follow.apply` on the imported save), every followed CC gives back the stored value. Stepped values come back as a different CC in the same step.

## Calibration round 5: TAPE LENGTH at 90 BPM, macros with routings (2026-10-23)

**S4T CAL5** (`tools/cal5_build.js`) runs at 90 BPM. It has 9 scenes of four TAPE tracks: 36 tapes, all the sample buffers a project has. Macros 1–4 are routed UNIPOLAR onto T1 PAN, 5–6 BIPOLAR onto T2 PAN, and 7–8 have no routings. `tools/cal5_send.js` set each tape's LENGTH (CC 49) to one of 36 values spread over 0–127, then the macros, and the S-4 saved the project. `tools/cal5_fit.py` reads it.

- **TAPE LENGTH follows the tempo.** At 90 BPM it goes from 1 to 11 bars (4–44 beats), not 15. The knob runs from 1 bar to the 30 s a TAPE holds, here 11.25 bars, and rounds to whole bars: round(1 + x · (B − 1)) bars, B = 30 s in bars at the project tempo. That fits all 36 points at 90 BPM and the 8 of round 4 at 120 BPM (B = 15). A range of whole bars only (1 + round(10x)) misses 4 of the step edges.
- **Macros map the same with routings.** UNIPOLAR, BIPOLAR or none, CC 0–127 sets −1 to +1 (CC 0, 32, 64, 96 gave −1, −0.496, 0.008, 0.512 on the UNIPOLAR ones). The routings were still there in the saved file.

## A CC on a plugin's knob (2026-12-07)

S4T PROBE on T2's COLOR slot (channel 2, knobs on CC 94-96), sent CCs from inside the S-4 through the MIDI bridge's virtual port as if over USB; the patch printed each value it got to the app's log.

- **Linear over the range:** Rate (1-20 Hz) read 5.787 at CC 32, 10.575 at CC 64 and 20 at CC 127, min + (max - min) · CC / 127.
- **Not rounded to a stepped choice:** Shape (three states) read 0.3307, 0.6614, 1.00787 and 2 at CC 21, 42, 64 and 127, (CC / 127) · 2. No CC lands exactly on the middle state, so a plugin must round; the pack's plugins do ([device/user-plugins](device/user-plugins/README.md#midi-ccs)).
- **`curve` k is exponential, `step` is ignored:** Level (0-1, step 0.1, curve 2) read 0.2723 at CC 64 and 0.5533 at CC 96, (e^(2x) - 1) / (e^2 - 1) with x = CC / 127.

## MAIN (2026-12-16)

MAIN isn't stored in a project, but the app keeps it as `main_level` (dB) in `/data/settings.json` and saves that a little after each change. Every CC 0-127 sent on channel 16 (CC 61) from the S-4 itself (ALSA sequencer, nothing playing), each read back from the file 3.15 s later (`tools/main_sweep.py`, which now waits for the file's contents to change instead: files on /data keep a 1980 mtime while the S-4's clock is in 1970, so their times never showed the save; that version hasn't run):

- **MAIN has the mixer LEVEL's shape (rexp, k = 3), from −100 to 0 dB:** −100 · (e^(3(1−x)) − 1) / (e^3 − 1) dB, x = CC / 127, so −100 dB at 0, −17.97 at 64, −10.66 at 80, 0 at 127. The largest error over the 128 points is 0.00001 dB. Live now shows it in dB (`P.MAIN` in js/s4params.js).
- The owner's level (−11.19 dB, between CC 78 and 79) went back into the file byte for byte and the app was restarted to read it.

## Calibration round 6: the Mix and Perform modulators, TAPE LENGTH on every grid (2026-12-16)

**S4T CAL6** is S4T CAL5 (90 BPM, 36 TAPEs) with each TAPE's LENGTH in one of ten modes, the nine grids other than 1/1 (8/1 to 1/64; rounds 4 and 5 measured 1/1) and FREE, three or four TAPEs each, the Mix modulators 1-4 set to WAVE, RANDOM, FOLLOW and ADSR, and the Perform modulators 1-4 to ADSR, FOLLOW, RANDOM and WAVE. `tools/cal6_make.py` made it and `tools/cal6_run.py`, on the S-4 (the ALSA sequencer for MIDI, device/panel-shim for the buttons), ran eight rounds: each scene's four LENGTHs (CC 49, the scene picked by a program change on channel 16), the 64 modulator CCs (CC 14-45 on channels 16 and 15), then SAVE on the PROJECT page. Each save changed S4T CAL6 only. `tools/cal6_fit.py` read the saves.

- **The Mix and Perform modulators are a track's modulators on channels 16 and 15,** with the same parameters and values. All 496 saved values equal the track modulators' (rates as note lengths, and the lin, expo and geo knobs), every type in one Mix slot and one Perform slot, all in their default modes. A FOLLOW's HOLD in OFF stayed where it was, as on a track (16 more values). [schema/S4-CC.md](schema/S4-CC.md) lists them.
- **Round 6b** (the same day, `tools/cal6_make.py --modes`): the same slots in other modes, RATE in FREE, TRIPLET and DOTTED, FOLLOW's INPUT from TRACK 2 and MIX, HOLD in FREE and DOTTED, and four rounds in which all 64 modulator CCs had different values (round 6 sent CC c and c + 16 the same ones, so it couldn't tell MOD 1 from MOD 3 or MOD 2 from MOD 4). All 256 values equal the track modulators' in those modes, so MOD n is on CC 14 + 8 · (n - 1) + i, as Torso documents, and the modes behave as on a track. The first two tries stopped before saving round 2 (below); nothing else was saved.
- **TAPE LENGTH on a grid** follows round 5's rule on every grid, but never passes the 30 s a TAPE holds: g · round(1 + x · (B - 1)) beats, at most the 30 s, with g the grid in beats and B the grid steps in 30 s at the project tempo (45 beats here: 1.41 steps of 8/1 up to 720 of 1/64). A .5 rounds up: the one exact .5 at 90 BPM, 1/2 at CC 127 (22.5 steps), saved the 30 s, where rounding down gives 44 beats. So on 4/1 it gives 16, 32 and then 45 beats (CC 106 and up), and the top CC gives 45 beats on 2/1 (not 48) and on 1/2 (not 46). All 264 points fit.
- **TAPE LENGTH in FREE** is seconds, linear from 1/48 s (0.0208) at CC 0 to 30 s at CC 127: 24 points, all within 0.000002 s.
- Every LENGTH kept the mode it was set to.

**The script on the S-4 learned two things.** After a save the app reloads the project, and while it does it takes a button press up to 5 s late: the PROJECT page didn't open in the first try of 6b, and in the second the script's own MATERIAL press, logged late, read as someone touching the S-4. `tools/cal6_run.py` now retries the PROJECT page, and instead of a time window it counts the presses the app logs (one "Button pressed" line each; none for the shape buttons) against its own: one more, or any knob turn, is someone else, at any check, at the end too. That version ran round 6b once more (four rounds, all 256 values again, the stock app back at the end); round 6 and the first three tries of 6b ran earlier forms of it, with the same CCs and saves.

Live now shows a TAPE LENGTH in FREE in seconds, also from a project it follows, and stops a grid's LENGTH at the 30 s (`P.TAPE_FREE_LENGTH` in js/s4params.js, js/state.js); the CC reference has these rows, MAIN and both sets of modulators.

## What a plugin pick sends its knobs (2026-12-16)

S4T IRHALL and IRROOM with their log on (it records every value of the first 50 ms), in a copy of a test project with no USER device, picked over SSH with device/panel-shim (`s4panel.py plugin`):

- **A fresh pick** from the PATCH BROWSER: every knob at its minimum (Mix 0, Decay 0.1, Bright 200, Dark 100, LoCut 20, HiCut 1000, Width 0), but Level (-24 to +12 dB) at 0.
- **Saved untouched, the app restarted, the project loaded:** the same. The save stored every knob as 0 (Decay 0 too), and the load brought each up to its minimum. Without a save, a restart keeps nothing: the app opens no project at start.
- **A swap** (CLEAR + triangle, another plugin): the same, although IRROOM's MIX and DECAY had been turned before. The slot does not pass its values on.

No pick gave a knob its declared default, so the pack's gate no longer drops stored values at their default (S4-TODO, Done, 2026-12-16): offline (pdtest), S4T VERB with Mix 0 and the rest at their defaults now plays dry (its tail at -180 dBFS against -55.6 before), and a fresh pick still keeps its own Mix.

## Plugin levels (2026-12-19)

Listening to the pack, the owner heard COMB and other effects as far too quiet, as if without their low end. `device/user-plugins/levelcheck.py` ran every plugin of the pack offline on the S-4, one at a time, through the app's own libpd (`pdtest.py` there; nothing plays aloud), before and after that day's changes ([S4-TODO.md](S4-TODO.md), Done, 2026-12-19). The effects got 2 s of music (a kick and a bass line under a chord and hats, -15.7 dBFS RMS) and then 2.5 s of pink noise (-20.1 dBFS RMS), peaking at -3.1 dBFS: once from a fresh pick (every knob at its minimum, so each keeps its own starting values), and once with Mix turned to 1 at 0.1 s. Out against in, music / noise, in dB:

| Effect | Starting values, before → after | Mix 1, before → after |
|---|---|---|
| COMB | -6.4 / -5.6 → -0.9 / -0.1 | -15.1 / -9.6 → -5.8 / -0.3 |
| CLOUD | -5.0 / -5.3 → -0.3 / -0.5 | -6.8 / -6.8 → -1.0 / -0.8 |
| SHIFT | -3.9 / -3.9 → -0.8 / -0.9 | -1.7 / -1.4, unchanged |
| CHORUS | -3.6 / -3.5 → -0.5 / -0.1 | -2.1 / -1.2 → -0.8 / -0.2 |
| DELAY (Mix 0.35 → 0.2) | -3.5 / -3.4 → +0.6 / +0.4 | -6.6 / -5.4 → -1.8 / -2.0 |
| RING | -3.0 / -3.0 → -0.4 / -0.4 | starts at Mix 1 |
| VERB (Mix 0.3 → 0.2) | -1.8 / -2.0 → +0.7 / +0.5 | +2.5 / +1.9, peak -0.8 dBFS → -0.3 / -0.8, peak -4.4 |
| TAPE | -0.3 / +1.3, unchanged | starts at Mix 1 |
| CRUSH, FREEZE (not frozen) | 0.0 / 0.0, unchanged | start at Mix 1 |
| TREMOLO | -4.7 / -4.3, unchanged | no Mix |
| IRROOM, IRHALL, IRPLATE, IRSWELL, IRVAST | 0.0 to +1.2 / +0.8 to +2.2, unchanged (the tail over the whole dry) | ROOM -6.8 / -2.5, HALL -3.8 / -1.4, PLATE -9.6 / -2.7, SWELL -10.2 / -2.6, unchanged; VAST -12.1 / -15.5 → -2.9 / +0.2 |

- **What stays under the input is the effect's own:** at Mix 1 COMB keeps only its note's harmonics, and at Note 48 (C3, 130.8 Hz) it has none below that, so the music's sub band (20-80 Hz) is -12.4 dB (-21.6 before). RING moves the lows (sub -15.2 dB on the music), and so does SHIFT's octave up (-12.9 at Mix 1). At Mix 1 the convolution reverbs' LoCut (80-200 Hz, on the wet) takes the lows, where 70-89% of the test music's power lies. TREMOLO's -4.3 dB is a full tremolo's dip.
- **IRVAST at Mix 1** shows the reverbs' start-hold fault: the Mix turned at 0.1 s came while its first IR was still building, was held with the fresh pick's minimums (pdtest's, Level -24 dB among them; the S-4 sends Level 0) and applied with them (on noise: mids -37.5 dB, highs -71.5).

The synths played a velocity-100 C3, then C3 G3 C4 E4, then C2: the RMS of the note and of the chord, and the whole run's peak, in dBFS:

| | Note | Chord | Peak |
|---|---|---|---|
| SYNTH | -25.7 → -25.2 | -18.3 → -18.6 | 0.0, 12 samples clipped → -1.5 |
| WAVE | -24.0 → -25.6 | -15.6 → -18.1 | 0.0, 57 clipped → -1.6 |
| FM | -19.2 → -24.0 | -12.6 → -17.5 | 0.0, 32 clipped → -3.5 |

- **DRUM** (RMS / peak, dBFS): kicks -10.7 / -3.9 → -9.3 / -2.5, snares and hats -25.5 / -4.7 → -22.8 / -1.5, toms -21.2 / -8.5 → -18.7 / -6.0; nothing clipped either time.
- **STEPS** from a fresh pick sat still before (Amount 0; pdtest read -1.0, as it gives Offset its minimum where the S-4 sends 0), and now steps over -0.86 to +0.88.
- **CPU** (pdtest, share of one core): up 0.0 to 0.3 points per plugin, the most IRHALL (7.7 → 8.0) and IRPLATE (7.3 → 7.6), so the app's figures in the docs stand.

## Not verified on the S-4

The sanity check (VERIFY to VERIFY6, 2026-10-16 to 2026-10-20) left nothing open. These are still unchecked on the hardware; [S4-TODO.md](S4-TODO.md#open) tracks each one:

- **Play on, by ear:** the S-4's main out, and its tracks with all four in BYPASS. Only tested silently.
- **The USB channel order on macOS and Linux:** there, Play on the S-4's tracks and the pre-click's click on the S-4 assume the main out on 1/2 and T1 on 3/4 … T4 on 9/10. Only Windows was measured: T1 on 1/2 … T4 on 7/8, the main out on 9/10, as in [Torso's USB audio table](https://docs.torsoelectronics.com/s4/miscellaneous/usb-audio-interface), which gives that order for Windows, macOS and Linux.
- **Install on the real drive:** the Plugins view's Install and Check with the S-4 in USB storage mode, then a restart and a pick. The selftest covers them only against a folder in memory.
- **Why ghost clips happen:** whether a save leaves a deleted clip's file behind and a load picks it up by its name.
- **Projects on a USB stick,** and **threshold REC on the S-4 from a real sound at its input** (the takes above were played into a track inside JACK).
- **MIDI feedback 1.1.0 and threshold REC armed from s4tools** (built 2026-12-08): the hello and states in Settings, the snapshot after a scene or project load, and an arm, a take and each way a run ends. Only run on a computer so far.
- **Audio routing in MIDI feedback 1.2.0** (built 2026-12-09): applying a routing from Settings › Experimental, keeping it while the S-4 app reconnects and after a restart, the Launcher check, the off file and Factory. Only run on a computer so far, against a fake JACK.
- **The convolution reverbs by ear** (S4T IR*, 2026-12-14): every knob was checked from the plugins' logs and a recording, but nobody has listened, IRSWELL's Reverse included; nor has the pack's first binary file (each reverb's `.pd_linux`) been installed onto the real drive from the Plugins view.
- **The plugins' new levels by ear** (2026-12-19): measured offline through the app's own Pd ([above](#plugin-levels-2026-12-19)), but nobody has listened in the app. The whole pack is on the S-4: IRHALL's, IRPLATE's and IRVAST's compiled parts went on after an app restart on 2026-12-20, and all 72 files match the repo (md5).
- **A dead MIDI port:** whether the app's fresh MIDI access, after an unanswered START / STOP, brings a dead port back.

