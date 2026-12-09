# MIDI feedback for the S-4

MIDI feedback is the common name for a device sending out what changes on it, so that whatever is connected keeps up. On its own the S-4 sends no CC when its knobs turn: only MIDI clock, Start and Stop go out (tested on OS 2.2.0, [docs/S4-DEVICE-MAP.md](../../docs/S4-DEVICE-MAP.md) §9). This small service runs on the S-4 itself and gives it MIDI feedback:

- **A knob turned on the S-4** moves in Live, and on a controller with motorised faders or LED rings on the S-4's MIDI jacks. Nothing jumps back to an old value the next time you touch it.
- **A scene or project loaded on the S-4** brings Live back in sync (not yet checked on the S-4).
- **A controller on the S-4's MIDI jacks and s4tools follow each other:** turn one, and the other shows it.
- **When s4tools connects**, it asks for every value at once.

It also does two things for s4tools:

- **Threshold REC on the S-4:** s4tools' recorder can arm [threshold REC on the S-4](../thresh/README.md#armed-from-s4tools-untested-on-the-s-4), which presses REC from inside the S-4 (untested on the S-4).
- **Audio routing** (experimental, untested on the S-4): it keeps the [audio routing](#audio-routing) s4tools sets for the S-4's ten USB audio channels each way. Audio routing is ported from Audio Routing in [s4launcher](https://github.com/desolationjones/s4launcher) by desolationjones (MIT License).

s4tools' **Settings › MIDI ports › MIDI feedback** says whether the S-4 answers with it. **Settings › Experimental › Audio routing** sets the routing.

**Unofficial and unsupported.** Torso doesn't make or support it. It runs as root and adds a service to the S-4's system, so use it at your own risk. It is a package for the Launcher, a third-party loader for the S-4: [its project on GitHub](https://github.com/desolationjones/s4launcher) explains it and how to install it. s4tools doesn't support the Launcher or take responsibility for it.

The folder, the Launcher package (`s4-midi-bridge`), the service and its files keep the bridge's names, so an installed bridge should update in place (not yet tried on an S-4).

## What it does

The service sits between the S-4 app and its two MIDI ports: USB (to the computer) and the TRS jacks. Everything passes through as before. In addition, **a CC that comes in on one port also goes out of the other** (the echo):

- turn a knob on a controller on the TRS jacks (an encoder controller with LED rings, say), and s4tools on the computer sees the new value;
- move a control in s4tools, and the controller on the TRS jacks gets the value, so its rings follow.

**Changes made on the S-4 itself.** The S-4 app sends no CC when its own knobs turn. So MIDI feedback reads the app's parameter values from its memory (`s4mem.py`, read-only), and sends a CC out of both ports when one changes. That covers the device parameters and the mixer that have CCs (`s4cc-bridge.json`, 83 of them). Modulators, Perform macros, MAIN and rate/time-type parameters aren't covered yet.

**Loads on the S-4.** After each look at the app's memory that works, it sends every value it reads, unasked: to s4tools with each track's material, to the TRS jacks without. A look happens when the app starts, and again whenever the parameters have moved (a project load can move them). A load that changes values in place is followed like turned knobs, one change at a time. Neither scene nor project loads have been checked on the S-4 yet.

**Which material.** DISC, TAPE and POLY use the same CC numbers, so only the values of the material a track has loaded go out. MIDI feedback reads each track's choice from memory too and tells s4tools with a CC of its own, on USB only: channel 14, CC 102-105 for tracks 1-4, value 0 DISC, 1 TAPE, 2 POLY, 3 USER, 4 BYPASS. When a track switches, that message goes out first, then the new material's values, and Live switches the track's MATERIAL tile to match. With USER (a plugin) or BYPASS, no material values go out. The other slots' choice isn't read yet, so MOSAIC, RING, DEFORM and VAST values go out even while a plugin, MODES or BYPASS is in their slot.

**Which track.** Most devices sit in the app's memory in track order. The four DISCs are in blocks of their own, and MIDI feedback works out each one's track from pointers near them. That hasn't been checked against the S-4 yet ([docs/S4-DEVICE-MAP.md](../../docs/S4-DEVICE-MAP.md) §9). If two DISCs land on one track, the DISC values are left out, and the log says so.

**Everything at once.** A Tune Request (`0xF6`) from either port asks for the current value of every parameter MIDI feedback reads from the S-4's memory. It answers on that port with one CC each, and the app never sees the request. On USB the answer starts with the hello block ([below](#talking-to-s4tools-channel-14)), which tells s4tools that the S-4 answers with MIDI feedback and what state it is in. s4tools sends the request when it connects to the S-4, so Live shows the S-4's real settings straight away. Web MIDI can send `0xF6` without SysEx permission. CCs that came in from a controller for parameters it doesn't read (modulators, macros, MAIN) aren't sent back: a scene or project load on the S-4 may have changed them since, and it can't see that.

MIDI clock, Start and Stop from the S-4 pass through as before.

## Audio routing

**Untested on the S-4.** Audio routing (new in 1.2.0) hasn't run on an S-4. It has only run on a computer, in the [tests](#test), against a fake JACK. s4tools labels it untested until it has.

Audio routing is ported from Audio Routing in [s4launcher](https://github.com/desolationjones/s4launcher) by desolationjones (MIT License). Its copyright and permission notice is in [LICENSE-s4launcher.txt](LICENSE-s4launcher.txt), and at the top of `routectl.py` and `s4-routing.py`.

It chooses what each of the S-4's ten USB audio channels carries:

- **USB out 1-10** (to the computer): each gets one source only, or silence.
- **USB in 1-10** (from the computer): each goes to one destination only, or nowhere.
- A channel left on **Factory** stays as the S-4 app connects it.

s4tools sets it in **Settings › Experimental › Audio routing** ([the guide](../../docs/GUIDE.md#audio-routing)) and sends the whole table. The presets live in s4tools: the S-4 only ever gets a table. MIDI feedback saves the table on the S-4 and keeps it in place whenever the S-4 app reconnects its audio (when it starts, or when its USB audio comes back), and after a restart.

### Sources and destinations

The value is what goes over MIDI ([below](#talking-to-s4tools-channel-14)) and the name is what s4tools shows.

| Value | USB out N gets | USB in N goes to |
|---|---|---|
| 0 | Factory: as the S-4 app connects it | Factory: as the S-4 app connects it |
| 1 | Silent (`-`) | Nowhere (`-`) |
| 2 | Main L: `mix:out_1` | T1 USB in L: `track1:in_3` |
| 3 | Main R: `mix:out_2` | T1 USB in R: `track1:in_4` |
| 4 | T1 L: `mix:out_3` | T2 USB in L: `track2:in_3` |
| 5 | T1 R: `mix:out_4` | T2 USB in R: `track2:in_4` |
| 6 | T2 L: `mix:out_5` | T3 USB in L: `track3:in_3` |
| 7 | T2 R: `mix:out_6` | T3 USB in R: `track3:in_4` |
| 8 | T3 L: `mix:out_7` | T4 USB in L: `track4:in_3` |
| 9 | T3 R: `mix:out_8` | T4 USB in R: `track4:in_4` |
| 10 | T4 L: `mix:out_9` | Main mix L: `mix:in_11` |
| 11 | T4 R: `mix:out_10` | Main mix R: `mix:in_12` |
| 12 | T1 L, before the mixer: `track1:out_1` | T1 input L: `track1:in_1` |
| 13 | T1 R, before the mixer: `track1:out_2` | T1 input R: `track1:in_2` |
| 14 | T2 L, before the mixer: `track2:out_1` | T2 input L: `track2:in_1` |
| 15 | T2 R, before the mixer: `track2:out_2` | T2 input R: `track2:in_2` |
| 16 | T3 L, before the mixer: `track3:out_1` | T3 input L: `track3:in_1` |
| 17 | T3 R, before the mixer: `track3:out_2` | T3 input R: `track3:in_2` |
| 18 | T4 L, before the mixer: `track4:out_1` | T4 input L: `track4:in_1` |
| 19 | T4 R, before the mixer: `track4:out_2` | T4 input R: `track4:in_2` |
| 20 | Input L: `system:capture_2` | – |
| 21 | Input R: `system:capture_1` | – |

- **Sources:** T1-T4 at 4-11 are the tracks after the mixer, as the S-4 app sends them on USB out 3-10; at 12-19, before it. The S-4's input is crossed: `system:capture_2` is the left jack.
- **Destinations:** 2-9 are each track's USB input, 10-11 go straight into the main mix, and 12-19 are each track's audio input, where the S-4's input jacks reach it. A USB in takes 0-19 only.
- **Not offered:** the clock ports, `system:playback_*`, the other inputs of `mix`, and a USB in as a source.
- **The JACK ports:** USB out N is `usb-out:playback_N`, a JACK input, so a source connects into it. USB in N is `usb-in:capture_N`, a JACK output, so it connects to a destination.

**Factory** is how the S-4 app connects them on OS 2.2.0 ([docs/S4-DEVICE-MAP.md](../../docs/S4-DEVICE-MAP.md#8-audio) §8):

- USB out N gets `mix:out_N`: the main out on 1/2, then T1 on 3/4 … T4 on 9/10, after the mixer.
- USB in 1-8 go in pairs to each track's USB input (`track1:in_3`/`in_4` … `track4:in_3`/`in_4`), and USB in 9/10 to `mix:in_11`/`in_12`.

So channel N's factory connection is value N + 1 in the table, in both directions.

**The presets** in s4tools:

- **Tracks first:** USB out 1-8 get T1-T4 after the mixer, and 9/10 the main out. The USB ins stay as they are.
- **Main first:** the S-4's own layout on the USB outs, kept in place. The USB ins stay as they are.
- **Factory:** every channel back to Factory, both ways. The Launcher's own Factory resets only the outs.

### How it runs

- **`routectl.py`**, in the service, takes the table from s4tools, reports to it ([below](#from-midi-feedback-to-s4tools)) and checks for the Launcher's own Audio Routing service. It never writes to disk and never waits on the helper, so it can't hold up MIDI.
- **`s4-routing.py`**, the helper, is a separate process at normal priority. The service starts it only while a routing is set: the table has a rule, routing isn't switched off, and the Launcher's Audio Routing service isn't running. It saves the table and keeps it.
- **The helper is a JACK client** through libjack (Python's ctypes), ported from the Launcher's `audio-routing-service`. It has **no audio ports and no process callback**, so JACK keeps it out of the audio cycle. Being its own process, it can't hold up MIDI either.
- **Keeping the table:** for each channel with a rule, it disconnects everything else from that USB port and connects the one source or destination. JACK tells it when ports appear or connections change, and 150 ms later it does that again.
- **When something is missing:** a rule whose USB port or wanted port isn't there yet (the S-4 app isn't running, or its USB audio isn't up) waits, and connects once the port appears. Connects that fail are tried again after 250 ms, doubling up to 5 s. While JACK isn't running, it tries to reach it every 2 s.
- **A tug of war:** more than 300 changes in 10 s means another program keeps changing the same connections. It then pauses for 5 s (state 6).
- **If the helper dies,** the service starts it again after 10 s, doubling up to 300 s, and back to 10 s once it keeps a table. JACK keeps the connections it made, so until then the last routing may still be in place while CC 111 says 0. An apply from s4tools starts the helper at once (so **Factory** puts the S-4 app's own connections back), and so does the off switch ([below](#starting-stopping-and-switching-it-off)).

### The table

It lives in `/opt/launcher/data/s4-midi-bridge/routing.conf`, the package's data folder, which the Launcher keeps across updates of the package. The file is there only once a routing has been applied. It uses the line format of the Launcher's Audio Routing. Tracks first, as s4tools writes it:

```
# s4tools audio routing, kept by MIDI feedback (s4-midi-bridge). s4tools writes it: edits here apply at the next start.
# The format of Audio Routing in s4launcher by desolationjones:
# out N SOURCE: USB out N (to the computer) gets only SOURCE; '-' = silent
# in N DEST: USB in N (from the computer) goes only to DEST; '-' = nowhere
# channels not listed are left as the S-4 app connects them
out 1 mix:out_3
out 2 mix:out_4
out 3 mix:out_5
out 4 mix:out_6
out 5 mix:out_7
out 6 mix:out_8
out 7 mix:out_9
out 8 mix:out_10
out 9 mix:out_1
out 10 mix:out_2
```

- **s4tools writes it,** through MIDI feedback. A hand edit applies when the service next starts (`/etc/init.d/S29midi-bridge restart`, or a restart of the S-4).
- **Lines it can't use are left out:** another direction, a channel outside 1-10, or a port that isn't in the table above. The log names each one. `bridge` lines (the Launcher's better interface audio) and `#` comments are left out without a word. The last line for a channel wins. So a Launcher `routing.conf` copied in by hand keeps only the ports s4tools knows.
- **The old install** without the Launcher keeps it in `/opt/s4tools/midi-bridge/routing.conf`.

### The Launcher's own Audio Routing

The Launcher's Audio Routing app runs a service of its own, `audio-routing-service` (started by `/etc/init.d/S29zaudio-routing`), which changes the same connections. Two programs keeping different tables would undo each other. So while that service runs, MIDI feedback applies nothing: CC 111 says 2, an apply gets event 11, and a running helper changes nothing more. When the helper finds that service while it keeps a table, it first puts the channels it set back as the S-4 app connects them, once; that service then puts its own rules back about 150 ms later. So no channel keeps s4tools' routing while s4tools says it changes nothing there.

- **How it is found:** the pid in `/var/run/audio-routing.pid` counts when that process is alive and its program is called `audio-routing-service`.
- **How often:** the service reads that pid file every 2 s. The helper also reads it right before every pass, and looks through every process in `/proc` every 10 s, which finds the service without its pid file too.
- **What s4tools says:** to use s4tools' routing, turn that service off. Either remove the Audio Routing app in the Launcher's menu (MOD + HEXAGON on it), or stop it over SSH with `/etc/init.d/S29zaudio-routing stop`, which lasts until the next restart. It also says that the connections that service made stay until the S-4 restarts, so after removing the app, save and restart the S-4.
- **Afterwards:** once the service is gone, MIDI feedback notices within a few seconds, and the routing works with no reinstall.
- **Its connections stay:** when the Launcher's service stops, it only closes its JACK client, which has no ports of its own, and removing its app disconnects nothing either. So the connections it made stay until the S-4 restarts. Until then a channel s4tools leaves on Factory can still carry the Launcher's routing, and s4tools doesn't know it: it shows Factory, and the recorder says it hears the main out. After removing the app, save, then restart the S-4 before you use s4tools' routing. If it was only stopped (`/etc/init.d/S29zaudio-routing stop`), a restart starts it again, so instead give each channel the Launcher changed a value other than Factory (Main first does that for every USB out), since the helper then disconnects everything else from that USB port.
- **s4tools' Factory** puts back only the channels s4tools itself routed, those in its own earlier table. It doesn't know the Launcher's table.

It refuses whenever that service runs, even when the Launcher's own table is empty.

### Starting, stopping and switching it off

- **At boot:** MIDI feedback starts (`S29midi-bridge`, after JACK, before the S-4 app). If the table has a rule, routing isn't switched off and the Launcher's service isn't running, it starts the helper. The helper waits for JACK and the S-4 app's ports, then keeps the table.
- **CTRL at power-on:** Torso's recovery mode starts none of it.
- **The off switch:** create `/persistent/s4-routing.off`. Within 2 s the helper puts back the S-4 app's own connections for the channels it set, and exits. If the helper has died and waits to be started again, the service starts it once, only for that. No reboot needed. Delete the file and the routing comes back within a few seconds. MIDI feedback's own off switch (`/persistent/s4-midi-bridge.off`, then reboot) stops everything, as before.
- **Factory everywhere:** the helper puts every channel it set back as the S-4 app connects it, and exits. Nothing runs for routing then.
- **Removing the package:** its uninstall step runs `s4-routing.py --restore`, which puts back the S-4 app's own connections for the channels in the table, then deletes the table. That needs JACK to be running. If it isn't, there is nothing to put back: the next start builds the connections afresh. It gives up after 10 s.
- **The off switch and removing the package** put the connections back also while the Launcher's Audio Routing service runs; that service then puts its own rules back.
- **MIDI feedback stopped or restarted:** the helper stops and leaves the connections as they are. The next start applies the table again.

### Not included

Only the USB channel table is ported. These parts of the Launcher's Audio Routing aren't:

- the USB audio click fix (it puts the USB port in host mode, which cuts the S-4 off from the computer, and so from s4tools);
- better interface audio;
- keeping the S-4's sound cards first;
- the routing slots.

## How it works

The S-4 app finds its MIDI ports by name, by running `amidi -l`.

1. `S29midi-bridge` runs at boot, before the app. It:
   - loads `snd-virmidi` with four virtual ports;
   - pairs ports 0↔2 and 1↔3 in the ALSA sequencer;
   - starts `s4-midi-bridge.py`.
2. While it runs, `/bin/amidi` reports virtual port 0 as `f_midi` and port 1 as `Serial MIDI 0-0`. `/bin` comes before `/usr/bin` in the app's PATH, and the real `/usr/bin/amidi` is left alone.
3. `s4-midi-bridge.py` opens the real ports itself and copies messages between them and ports 2 and 3. It handles running status, SysEx and real-time bytes inside messages.
4. For threshold REC on the S-4, it starts `s4-thresh` ([device/thresh](../thresh/README.md)) for one take when s4tools arms it, and stops it with SIGTERM (`threshctl.py`). Nothing of it runs until then.
5. For audio routing, it starts the helper `s4-routing.py` while a routing is set (`routectl.py`, [above](#how-it-runs)). Nothing of it runs while no channel is routed.

If the service isn't running, `/bin/amidi` passes straight through, so the app opens the real ports as usual.

## Talking to s4tools (channel 14)

**Version 1.2.0, untested on the S-4.** It has only run on a computer, in the tests below. s4tools labels everything that depends on it untested until it has. 1.2.0 adds audio routing (CC 111-115, registers 4 and 10-29) and says hello with protocol version 2. Threshold REC's part is as in 1.1.0.

Everything is on MIDI channel 14 (status byte `0xBD`), on the S-4's USB port, plus the Tune Request. Numbers are decimal, with hex in brackets. No SysEx: Web MIDI is opened without it.

### From MIDI feedback to s4tools

Out of the USB port only: never out of the TRS jacks, never into the app.

| CC | What | Values |
|---|---|---|
| 102-105 (`0x66`-`0x69`) | Track 1-4's material | 0 DISC, 1 TAPE, 2 POLY, 3 USER, 4 BYPASS |
| 106 (`0x6A`) | Hello: the S-4 answers with MIDI feedback | the protocol version: 2 (1 from 1.1.0). s4tools offers audio routing only from 2 |
| 107 (`0x6B`) | Reading the knobs from memory | 0 off (`S4MB_MEM=0`), 1 the S-4 app isn't running, 2 looking (8 s after the app starts, then a scan of about 10 s), 3 reading, 4 couldn't read (the last look failed, for example on another OS version; it looks again later) |
| 108 (`0x6C`) | Threshold REC on the S-4 | 0 not installed, or MIDI feedback is stopping; 1 switched off, 2 ready, 3 armed, 4 recording |
| 109 (`0x6D`) | The run's target, just before 108 when 108 is 3 or 4 | 0 MAIN, 1-4 T1-T4 |
| 110 (`0x6E`) | An event, just before the 109/108 it led to | below |
| 111 (`0x6F`) | Audio routing's state | 0 unavailable (it can't run here, the helper failed and waits to be started again, or MIDI feedback is stopping), 1 switched off (`/persistent/s4-routing.off`), 2 the Launcher's Audio Routing service is running: nothing applied, 3 factory: no channel routed, nothing runs, 4 keeping the table, 5 waiting (for JACK, or the helper is starting), 6 paused for 5 s (another program keeps changing the same connections) |
| 112 (`0x70`) | Rules not in place | 0-20, in state 4 only: rules whose USB port or wanted port isn't there, or whose connect failed and is being tried again. 0 in every other state |
| 113 (`0x71`) | A channel of the table | 0-9 USB out 1-10, 10-19 USB in 1-10. Its value follows in 114 |
| 114 (`0x72`) | That channel's value | 0-21 ([sources and destinations](#sources-and-destinations)) |
| 115 (`0x73`) | A routing event, just before the routing block or status it led to | below |

108 is 0 when `/opt/launcher/apps/s4-thresh/s4-thresh` isn't there or can't be run, or when `threshctl.py` didn't load. It is 1 when `/persistent/s4-thresh.off` exists. Both are read at each answer and each arm, so installing threshold REC or switching it off needs no restart. Such a change isn't sent by itself: s4tools sees it in the next answer (**Check**, a reconnect, or a scene launch). 108 is 3 from the moment `s4-thresh` starts, and 4 once it has sent REC. It is 0 again as the service stops, so s4tools doesn't offer threshold REC until the service's next hello.

| CC 110 | What happened |
|---|---|
| 1 | A take started: s4-thresh sent REC |
| 2 | The take ended after the quiet (Stops after) |
| 3 | Stopped from s4tools. A running take got its REC at exit |
| 4 | Ended: nothing from s4tools for 90 s |
| 5 | Ended: the USB connection went (the gadget wasn't "configured" for 3 s) |
| 6 | Ended: the S-4 app restarted. Nothing is put back or ended ([below](#timing)) |
| 7 | Ended: the take reached 10 minutes |
| 8 | Ended: MIDI feedback is stopping (stopped, or being removed). A running take got its REC at exit. 108 = 0 follows |
| 10 | Not armed: settings missing or out of range |
| 11 | Not armed: already armed |
| 12 | Not armed: switched off or not installed |
| 13 | Not armed: the S-4 app isn't running |
| 20 | s4-thresh couldn't start, or stopped by itself (it exited with an error, ended with nothing to explain it, or didn't say it was listening within 5 s). The log says why |
| 21 | s4-thresh died without cleaning up (killed by a signal it doesn't catch, or by MIDI feedback's SIGKILL, [below](#timing)): MIDI feedback put the track's input back and, if a take was running, sent REC to end it |
| 22 | The same, but MIDI feedback couldn't put the track's input back, or couldn't check that it is back. If a take was running, it sent REC to end it. The log gives the `jack_connect` line that puts the input back. Restarting the S-4 does too, and reloading the project should (not tried) |

| CC 115 | What happened (audio routing) |
|---|---|
| 1 | Applied: the table is saved on the S-4 and kept from now on, also after a restart |
| 10 | Not applied: a channel register was missing or out of range |
| 11 | Not applied: the Launcher's Audio Routing service is running |
| 12 | Not applied: audio routing is switched off on the S-4 (`/persistent/s4-routing.off`) |
| 13 | Not applied: the table couldn't be saved on the S-4 (the log says why) |
| 14 | Not applied: audio routing can't run on this S-4 (the helper is missing, or libjack can't be loaded) |
| 15 | Not applied: another apply is still in progress |
| 20 | The routing helper stopped unexpectedly, or didn't answer within 4 s. MIDI feedback starts it again later. It can come without an apply |

The blocks:

- **The status block** (threshold REC) is 109 (only while 108 is 3 or 4), then 108.
- **The routing block** is 20 pairs of 113 = a channel and 114 = its value, for channels 0-19 in order, then 112, then 111. 111 ends it. It always holds all 20 pairs. If `routectl.py` didn't load, it is just 111 = 0.
- **The routing status** is 112, then 111.

When each goes out:

- **The answer to `0xF6`** on USB: 106, 107, the status block, the routing block, 102-105, then every value it reads (the hello block, then the snapshot). On TRS: the values only.
- **When it opens the USB port** (at start, and each time the port comes back): 106, 107, the status block and the routing block, unasked.
- 107 on every change. The status block whenever a run starts, starts recording or ends, with 110 first when an event caused it.
- **The routing status,** unasked, whenever 111 or 112 changes. MIDI feedback looks at the off file and the Launcher's pid file every 2 s, and the helper reports after each pass.
- **After an apply** (register 4, [below](#from-s4tools-to-midi-feedback)): 115, then the routing block. A refusal (10-15) comes at once. 1 or 13 comes once the helper has saved the table or failed to, usually within 0.5 s. If the helper hasn't answered within 4 s, 20.
- **When the helper dies outside an apply:** 115 = 20, then the routing status.
- After each look at the app's memory that works: 102-105 and every value ([above](#what-it-does)).

Examples:

- An answer while reading, with threshold REC ready and no channel routed: `BD 6A 02`, `BD 6B 03`, `BD 6C 02`, `BD 71 00`, `BD 72 00`, `BD 71 01`, `BD 72 00` … `BD 71 13`, `BD 72 00`, `BD 70 00`, `BD 6F 03`, `BD 66 01` …
- Armed for T1: `BD 6D 01`, `BD 6C 03`.
- A take started: `BD 6E 01`, `BD 6D 01`, `BD 6C 04`.
- The take ended after the quiet: `BD 6E 02`, `BD 6C 02`.
- The answer to the Tracks-first apply [below](#from-s4tools-to-midi-feedback): `BD 73 01`, `BD 71 00`, `BD 72 04`, `BD 71 01`, `BD 72 05` … `BD 71 08`, `BD 72 02`, `BD 71 09`, `BD 72 03`, `BD 71 0A`, `BD 72 00` … `BD 71 13`, `BD 72 00`, `BD 70 00`, `BD 6F 05` (waiting). Then, once the helper keeps it: `BD 70 00`, `BD 6F 04`.
- The Launcher's Audio Routing service found, unasked: `BD 70 00`, `BD 6F 02`. An apply then gets `BD 73 0B` and the routing block.

### From s4tools to MIDI feedback

Commands come in on USB only, as register writes:

- CC 3 selects a register: 0-3 for threshold REC, 4 and 10-29 for audio routing. Any other value selects nothing.
- CC 9 writes a value to the selected register, then clears the selection. A CC 9 with nothing selected is ignored.

Threshold REC:

| Register | What | Values |
|---|---|---|
| 1 | Target | 0 MAIN, 1-4 T1-T4 |
| 2 | Threshold | v is -v dBFS, 0-60 |
| 3 | Stops after | v half seconds, 0-20 (0 to 10 s); 0 records until stopped |
| 0 | The command | 1 arm, 2 stop, 3 keepalive; 4-127 are ignored |

Writing register 0 runs the command, then clears registers 1-3. An arm needs 1, 2 and 3 written since the last command, each in range; otherwise the answer is event 10. A stop works from anyone, and with nothing running it just sends the status block again. s4tools sends a command only after a hello on the current connection, so a stock S-4 or an older version of this service never gets one.

- Arm T2 at -30 dB, Stops after 2 s: `BD 03 01`, `BD 09 02`, `BD 03 02`, `BD 09 1E`, `BD 03 03`, `BD 09 04`, `BD 03 00`, `BD 09 01`.
- Stop: `BD 03 00`, `BD 09 02`.
- Keepalive: `BD 03 00`, `BD 09 03`, every 5 s from the window that armed, while armed or recording.

Audio routing (1.2.0):

| Register | What | Values |
|---|---|---|
| 10-19 (`0x0A`-`0x13`) | USB out 1-10 (register 9 + N) | a source, 0-21 ([sources and destinations](#sources-and-destinations)) |
| 20-29 (`0x14`-`0x1D`) | USB in 1-10 (register 19 + N) | a destination, 0-19 |
| 4 | The routing command | 1 apply; 0 and 2-127 are ignored |

- **An apply** needs all 20 registers 10-29 written since the last write to register 4, each in range. Otherwise the answer is event 10.
- **Writing register 4** runs the command, then clears registers 10-29. Writing register 0 clears only 1-3, so neither clears the other's registers, even when their writes come in between each other.
- **On the wire,** a channel is its register minus 10: 0-9 are USB out 1-10, 10-19 USB in 1-10, as in CC 113.
- **s4tools always sends the whole table:** registers 10 to 29 in order, then register 4 = 1, 1.5 ms apart. That is 42 messages, about 63 ms. It sends them only after a hello of version 2 or more on the current connection, so a stock S-4 or 1.1.0 never gets one.

Tracks first, with every USB in on Factory: `BD 03 0A`, `BD 09 04`, `BD 03 0B`, `BD 09 05`, `BD 03 0C`, `BD 09 06`, `BD 03 0D`, `BD 09 07`, `BD 03 0E`, `BD 09 08`, `BD 03 0F`, `BD 09 09`, `BD 03 10`, `BD 09 0A`, `BD 03 11`, `BD 09 0B`, `BD 03 12`, `BD 09 02`, `BD 03 13`, `BD 09 03`, then `BD 03 14`, `BD 09 00` and so on up to `BD 03 1D`, `BD 09 00`, then `BD 03 04`, `BD 09 01`.

### What it keeps and what it passes on

- **From USB:** `0xF6` is answered and kept from the app, as before. Channel-14 CC 3 and 9 are the commands above: they don't reach the app, aren't echoed to TRS and aren't stored. Everything else goes into the app, and CCs are echoed to TRS (unless `S4MB_ECHO=0`). That includes CC 3 and 9 on other channels, and channel-14 CC 102-119.
- **From TRS:** `0xF6` is answered and kept from the app, as before. Everything else goes into the app, and CCs are echoed to USB, except channel-14 CC 102-119: those still reach the app but aren't echoed to USB, where they would look like MIDI feedback's own reports. CC 3 and 9 from TRS aren't commands: only USB arms threshold REC or applies a routing.
- **The REC of threshold REC** doesn't pass through here. s4-thresh sends it through the ALSA sequencer straight to the app's USB input: note-on 127 then note-off on channel 16, note 36 MAIN or 37-40 T1-T4, as s4tools sends them. The address is client 16 + 4 × the virtual MIDI card's number, port 0, worked out from the service's own virtual port (`32:0` on this S-4, measured 2026-12-05/06; s4-thresh's `--rec-dest`). The one exception is events 21 and 22 when a take was running: MIDI feedback then writes `9F nn 7F`, `8F nn 00` into the app's USB input itself.

### Timing

- The answer to `0xF6` comes back at once: about 340 CCs on USB, in a few ms. s4tools says there is no answer if no hello arrives within 1.5 s.
- An apply is answered (115) once the helper has saved the table, usually within 0.5 s. The helper's first start adds about 0.3 s. MIDI feedback waits 4 s at most, then sends event 20 and stops the helper. s4tools waits 5 s, then says the S-4 didn't answer.
- The routing status follows a change within about 2 s: the off file and the Launcher's pid file are read every 2 s, and the helper reports after each pass. After the off file appears, the helper gets 5 s to put the connections back before MIDI feedback sends it SIGTERM.
- 108 = 3 comes back within ms of an arm. s4tools gives up after 3 s: it sends a stop and says so. MIDI feedback stops an s4-thresh that hasn't said it is listening within 5 s (event 20).
- While a run is on, s4tools sends a keepalive every 5 s and asks with `0xF6` every 30 s, since keepalives get no answer. One unanswered ask is let go (a look at the app's memory can hold the answer up); after a second, no hello within 1.5 s is lost contact. When the USB port goes and comes back, s4tools keeps the run for 5 s and asks again: a hello that reports the run (108 = 3 or 4) carries it on, anything else is lost contact.
- The REC goes out from s4-thresh's audio callback, as measured in [device/thresh](../thresh/README.md). 108 = 4 follows within a few ms. It can lag while MIDI feedback scans the app's memory; the REC itself can't.
- While a run is on, the service waits at most 0.25 s for MIDI, and checks the watchdogs once a second: no keepalive for 90 s, the USB gadget not "configured" for 3 s, the S-4 app's process gone, a take over 10 minutes. The app is the oldest process called `S4` at the arm, and counts as gone once that pid has gone or has another start time: its name isn't checked. If `/proc` can't be read for another reason (out of memory, say), it counts as still there, and the log says so once. The app is checked first. The others end the run with SIGTERM, which s4-thresh cleans up after in a few ms. If it is still there 10 s later (stuck in JACK, say), MIDI feedback sends SIGKILL and cleans up after it (event 21 or 22 if it had changed the input or started a take; otherwise the reason it was ended). Without that, a stuck s4-thresh would keep threshold REC armed, and a take running, until the service restarts.
- An S-4 app restart is the exception: s4-thresh gets SIGKILL at once, and nothing is put back or ended (event 6). The track's ports and the take went with the old app, the new app connects its own inputs, and a REC would start a take in the new app. The same goes when the app restarts while s4-thresh is ending, and when s4-thresh dies and the app it was armed against has gone too. A sound in the second before the service notices can still send REC to the app as it restarts.
- After s4-thresh dies without cleaning up, MIDI feedback first sends REC if a take was running, then puts the input back with `jack_connect`, and checks with `jack_lsp -c` if that fails (it also fails when the input is back already). MIDI waits for this, 3 s at most. It only happens in that rare case.
- When the service stops (its init script sends TERM, then KILL 2 s later), it sends SIGTERM to s4-thresh and waits up to 1.5 s for it to put the input back and end its take. Then it sends event 8 if a run was on, and 108 = 0, so s4tools doesn't go on showing the run. Then it stops the routing helper (SIGTERM, then SIGKILL 0.3 s later), which leaves the connections as they are, and sends 111 = 0. If the service is killed outright, s4tools hears nothing, and s4-thresh and the routing helper still get SIGTERM from the kernel (`--parent`).

### Why these numbers are safe

- **CC 3 and 9.** The S-4 app maps nothing below CC 14 on any channel. Tracks use CC 14-117 on channels 1-4, USER knobs CC 46 and up, Perform CC 46-53 on channel 15 and the mixer CC 46-61 on channel 16 ([schema/S4-CC.md](../../schema/S4-CC.md)). CC 3 and 9 are the only CCs below 14 that MIDI 1.0 leaves undefined. The app hands CCs it doesn't use to a plugin's `[ctlin]` ([device/user-plugins](../user-plugins/README.md)). With this version these two never reach the app, and none of the plugin pack reads `[ctlin]`: only the test patches S4T_LAB and S4T_PROBE print what they get.
- **Channel 14** isn't used by default: tracks use 1-4, Perform 15, the mixer and the transport and REC notes 16. Only a project can move a track there ([schema/S4-PROJECT.md](../../schema/S4-PROJECT.md), `track1_midi_channel` to `track4_midi_channel`).
- **CC 102-115** go out of USB only, never into the app or out of the TRS jacks, so they can't change the S-4. MIDI 1.0 leaves CC 102-119 undefined, and audio routing's 111-115 are inside that range. None of CC 120-127 is used. Older s4tools pages act only on 102-105 and ignore the rest.
- **Registers 4 and 10-29** are only values of CC 3 and 9, which never reach the app. 1.1.0 ignores a CC 3 above 3, and so the CC 9 after it, and s4tools sends them only after a hello of version 2.
- **`0xF6`** is system common: Web MIDI sends it without SysEx permission, the S-4 has no use for it, and the app never sees it.

## Install

It is a Launcher package, so it needs the Launcher on the S-4, a third-party loader: [its project](https://github.com/desolationjones/s4launcher) explains installing it. s4tools doesn't support the Launcher or take responsibility for it.

The package (`app.sh`, the Launcher's app format): id `s4-midi-bridge`, type `library`, because it is a background service with no screen. The Launcher lists it under **Options › Installed libraries** and **Options › Boot services**, and it can be removed there.

Copy the folder to the S-4 and run `install.sh` on it, which runs `launcher-pkg install`. The S-4 app restarts onto the service's ports, since it only picks its MIDI ports when it starts. **The restart loses an unsaved project**, so save on the S-4 first. The same steps should update an older version (1.0.x or 1.1.0) in place (not yet tried on an S-4). Audio routing's files (`routectl.py`, `s4-routing.py`, `LICENSE-s4launcher.txt`) are part of the package; nothing of it runs until s4tools applies a routing. In the commands, `S4_IP` stands for the S-4's address on your network.

```powershell
scp -r device/midi-bridge root@S4_IP:/tmp/
```

```powershell
ssh root@S4_IP "sh /tmp/midi-bridge/install.sh"
```

Then, for threshold REC on the S-4: [device/thresh](../thresh/README.md#armed-from-s4tools-untested-on-the-s-4).

Files on the S-4:
- `/opt/launcher/apps/s4-midi-bridge/`, with `LICENSE-s4launcher.txt`, the notice of the ported audio routing
- `/opt/launcher/data/s4-midi-bridge/routing.conf`, audio routing's table, only once a routing has been applied ([above](#the-table))
- `/bin/amidi`, added and removed by the package's install and uninstall steps. Without it the service doesn't start.
- `/etc/init.d/S29midi-bridge`
- log: `/tmp/s4-midi-bridge.log`, with threshold REC's lines (`threshold REC:`, and `thresh:` for what s4-thresh printed) and audio routing's (`s4-midi-bridge: audio routing:`, and `s4-routing:` from the helper)

An OS update removes all of it, because it lives on the root filesystem.

## Turn off or remove

- **Off without removing:** create `/persistent/s4-midi-bridge.off`, then reboot.
- **Audio routing alone:** create `/persistent/s4-routing.off`. Within 2 s the S-4 app's own connections come back for the channels it set, with no reboot. Delete the file to switch routing on again ([above](#starting-stopping-and-switching-it-off)).
- **CTRL at power-on:** holding CTRL at power-on starts Torso's recovery mode, which doesn't start it (nor the S-4 app).
- **Remove:** Launcher › Options › Installed libraries, or `/opt/launcher/bin/launcher-pkg remove s4-midi-bridge`. It also restarts the S-4 app on the real ports, which loses an unsaved project. It puts back the S-4 app's own audio connections for the channels audio routing set, and deletes the routing table.
- **An older copy installed without the Launcher** (in `/opt/s4tools/midi-bridge`) is removed with `sh /opt/s4tools/midi-bridge/uninstall.sh`. It restarts the S-4 app on the real ports too, and puts the audio connections back the same way.
- **Threshold REC on the S-4 stops with it.** Only MIDI feedback starts s4-thresh, and stopping the service stops a run first. So does the audio routing helper, which leaves the connections as they are until the service starts again.
- **Don't just delete `/bin/amidi`.** The running service keeps the real ports, so the app, once restarted, has no MIDI until the next boot.
- **Without the echo:** `S4MB_ECHO=0` stops a CC that comes in on one port from going out of the other. The values read from the S-4's memory still go out of both ports. For pass-through only, set `S4MB_MEM=0` as well (`0xF6` is still kept from the app, and channel-14 CC 3 and 9 from USB too). The service reads no settings file, so these last until the next boot:

  ```powershell
  ssh root@S4_IP "S4MB_ECHO=0 S4MB_MEM=0 /etc/init.d/S29midi-bridge restart"
  ```

  To keep them, put them before `exec` in the `start-stop-daemon` line of `/etc/init.d/S29midi-bridge`. Installing again puts the line back.

## Options

Environment variables of `s4-midi-bridge.py`, set as above:

| Variable | Default | What |
|---|---|---|
| `S4MB_ECHO` | 1 | 0: no echo between the ports |
| `S4MB_MEM` | 1 | 0: don't read the S-4's knobs from memory (CC 107 then says 0) |
| `S4MB_USB`, `S4MB_TRS` | the real ports | other device paths for the real ports (tests) |
| `S4MB_APP_USB`, `S4MB_APP_TRS` | virtual ports 2 and 3 | other device paths for the service's ends of the app's ports (tests) |
| `S4MB_THRESH` | `/opt/launcher/apps/s4-thresh/s4-thresh` | the s4-thresh program |
| `S4MB_THRESH_OFF` | `/persistent/s4-thresh.off` | threshold REC's off file |
| `S4MB_THRESH_DELAY` | 42 | the pre-roll for T1-T4, in ms; 0 for none. MAIN never has one |
| `S4MB_THRESH_IN` | (s4-thresh's own: the S-4's inputs) | s4-thresh's `--in` ports, e.g. `jackhit:out_1,jackhit:out_2` for tests with `jackhit.py` |
| `S4MB_UDC` | the first `/sys/class/udc/*/state` | the USB gadget's state file; empty: don't end a run when USB goes |
| `S4MB_ROUTING_CONF` | `/opt/launcher/data/s4-midi-bridge/routing.conf` (`routing.conf` next to the service in the old install) | audio routing's table |
| `S4MB_ROUTING_OFF` | `/persistent/s4-routing.off` | audio routing's off file |
| `S4MB_ROUTING_HELPER` | `s4-routing.py` next to the service | the routing helper (tests) |
| `S4MB_LAUNCHER_PID` | `/var/run/audio-routing.pid` | the pid file of the Launcher's Audio Routing service |
| `S4MB_PROC` | `/proc` | where the Launcher check reads the processes (tests) |

## What was tested

- 2026-11-29: installed on this unit. After a reboot the app opens the virtual ports, and Start and clock from the app reach the TRS jack.
- 2026-11-30: the echo between TRS and USB, end to end with s4tools on USB and an E-16 on TRS. Each side follows the other's CCs; the E-16 uses running status, and whole messages go out.
- 2026-11-30: the memory reading followed track 1's mixer level live while it was turned on the S-4.
- **1.2.0 (2026-12-09) has not run on an S-4.** Audio routing has only run on a computer, in the tests below, against a fake JACK: the helper's libjack calls have never met a real JACK. Not tried either: updating 1.1.0 to 1.2.0 with `launcher-pkg`, whether the Launcher keeps `routing.conf` across that update, and whether the helper costs the S-4's audio anything. It shouldn't: like the Launcher's own service, it has no audio ports and no process callback. But that hasn't been measured, so watch for xruns.
- **1.1.0 (2026-12-08) has not run on an S-4.** The hello block, the states, the commands, the TRS filter, the snapshot after each look and threshold REC have only run on a computer, in the tests below, where a shell script stands in for s4-thresh. The new s4-thresh options are tested as far as [device/thresh](../thresh/README.md#tests-on-a-computer) says: not on an S-4, nor with a real JACK. Not tried either: updating 1.0.x to 1.1.0 with `launcher-pkg`, and whether the S-4 has `jack_connect`, which putting the input back needs (`jack_lsp` is there). Without it the answer is event 22.

## Versions

- **1.2.0** (2026-12-09, untested on the S-4): audio routing for s4tools (Settings › Experimental), ported from Audio Routing in s4launcher by desolationjones; hello 2; CC 111-115; registers 4 and 10-29.
- **1.1.0** (2026-12-08, untested on the S-4): named MIDI feedback. The hello block and the states for s4tools (CC 106-110), commands from s4tools (channel-14 CC 3 and 9), threshold REC on the S-4 armed from s4tools, every value sent after each look, and channel-14 CC 102-119 from TRS no longer echoed to USB.
- **1.0.3** (2026-12-08): the answer to `0xF6` holds only values read from memory, USER material, and `S4MB_ECHO=0` turns off the echo only.

## Test

The tests run on any computer:

```powershell
python device/midi-bridge/test_bridge.py
```

They cover the parsing, the routing and the channel-14 rules, the commands, the hello block, the memory reading's states and the snapshot after a look. For audio routing they cover:

- the table: the sources and destinations against the factory layout, `routing.conf` written and read back, a Launcher `routing.conf` with lines it can't use, the save, and the registers;
- the register writes, fed in the same stream as threshold REC's, so that neither clears the other's registers;
- the Launcher check, against a made-up `/proc`;
- the helper's rules and its loop (`s4-routing.py`) against a fake JACK: replacing a connection, silence, missing ports, failed connects, putting the factory connections back, the tug of war, the Launcher's service (and handing the channels back when it starts), `off` and the end of its input;
- that the helper never registers a port or sets a process, thread-init, sync or timebase callback.

On Linux they also run threshold REC (`threshctl.py`) against a fake s4-thresh, through every event above, audio routing's side in the service (`routectl.py`) against a fake helper, through its states and events, and the whole service (`main()`) with pseudo-terminals for its four ports. Elsewhere those are skipped.
