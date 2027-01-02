# MIDI feedback for the S-4

MIDI feedback is the common name for a device sending out what changes on it, so that whatever is connected keeps up. On its own the S-4 sends no CC when its knobs turn: only MIDI clock, Start and Stop go out (tested on OS 2.2.0, [docs/S4-DEVICE-MAP.md](../../docs/S4-DEVICE-MAP.md) §9). This small service runs on the S-4 itself and gives it MIDI feedback:

- **A knob turned on the S-4** moves in Live, and on a controller with motorised faders or LED rings on the S-4's MIDI jacks. Nothing jumps back to an old value the next time you touch it.
- **A scene or project loaded on the S-4** brings Live back in sync (checked on the S-4 as far as its MIDI ports, not with Live yet).
- **A controller on the S-4's MIDI jacks and s4tools follow each other:** turn one, and the other shows it.
- **When s4tools connects**, it asks for every value at once.

It also lets s4tools' recorder arm [threshold REC on the S-4](../thresh/README.md#armed-from-s4tools-untested-on-the-s-4), which presses REC from inside the S-4 (untested on the S-4). s4tools' **Settings › MIDI ports › MIDI feedback** says whether the S-4 answers with it.

**Unofficial and unsupported.** Torso doesn't make or support it. It runs as root and adds a service to the S-4's system, so use it at your own risk. It is a package for the Launcher, a third-party loader for the S-4: [its project on GitHub](https://github.com/desolationjones/s4launcher) explains it and how to install it. s4tools doesn't support the Launcher or take responsibility for it.

The folder, the Launcher package (`s4-midi-bridge`), the service and its files keep the bridge's names, so an installed bridge updates in place ([Install](#install)).

## What it does

The service sits between the S-4 app and its two MIDI ports: USB (to the computer) and the TRS jacks. Everything passes through as before. In addition, **a CC that comes in on one port also goes out of the other** (the echo):

- turn a knob on a controller on the TRS jacks (an encoder controller with LED rings, say), and s4tools on the computer sees the new value;
- move a control in s4tools, and the controller on the TRS jacks gets the value, so its rings follow.

**Changes made on the S-4 itself.** The S-4 app sends no CC when its own knobs turn. So MIDI feedback reads the app's parameter values from its memory (`s4mem.py`, read-only), and sends a CC out of both ports when one changes. That covers the device parameters and the mixer that have CCs (`s4cc-bridge.json`, 83 of them, DISC's START and LENGTH, and TAPE's LENGTH). Modulators, Perform macros, MAIN and rate/time-type parameters aren't covered yet. DISC's OFFSET reaches as far as the sample is long, so MIDI feedback reads its range along with it, and Live shows it as a share of the sample. Where the range can't be read, OFFSET goes out as for a sample of 8 s. DISC's START and LENGTH depend on the sample, the grid and each other, so MIDI feedback reads those along with them (since 1.5.0). Each goes out as its nearest CC, and to s4tools also as its exact place on the grid ([CC 116-119](#talking-to-s4tools-channel-14)). TAPE's LENGTH goes the same way (since 1.5.1); its range goes by the tempo. Where the grid can't be read, they aren't sent. The middle of a range (a pan at 0) is between CC 63 and 64. It goes out as 64, which is the middle for s4tools too.

**A control turned from outside.** The S-4 follows a CC a little later, so while a controller or Live turns a control, the app's memory still has older values of the same turn. They aren't sent: they would pull the knob back on the side that turns it. A tenth of a second after the last CC for it, the S-4 has either the value that came in, which both sides show already, or made something else of it (the nearest step of a choice, say). That goes out to both then.

**Loads on the S-4.** After each look at the app's memory that works, it sends every value it reads, unasked: to s4tools with each track's material, to the TRS jacks without. A look happens when the app starts, and again whenever the parameters have moved. A load that changes values in place is followed like turned knobs, one change at a time. The scene launches and project loads tried on the S-4 (2026-12-25 and 26) were all of that kind. Either way the values go out one by one, no faster than the TRS jacks carry them (up to half a second for all of them), so MIDI clock goes on in between.

**Which material.** DISC, TAPE and POLY use the same CC numbers, so only the values of the material a track has loaded go out. MIDI feedback reads each track's choice from memory too, in the track's own material slot, which stays in its place through project loads, and tells s4tools with a CC of its own, on USB only: channel 14, CC 102-105 for tracks 1-4, value 0 DISC, 1 TAPE, 2 POLY, 3 USER, 4 BYPASS. When a track switches, that message goes out first, then the new material's values, and Live switches the track's MATERIAL tile to match. With USER (a plugin) or BYPASS, no material values go out. When a look doesn't find the choice (another OS version, say), the DISC, TAPE and POLY values are neither sent unasked nor part of an answer, since the three would contradict each other: they go out only as they change. The other slots' choice isn't read yet, so MOSAIC, RING, DEFORM and VAST values go out even while a plugin, MODES or BYPASS is in their slot.

**Which track.** Most devices sit in the app's memory in track order. The four DISCs are in blocks of their own, and MIDI feedback works out each one's track from pointers near them ([docs/S4-DEVICE-MAP.md](../../docs/S4-DEVICE-MAP.md) §9). That was right on the S-4 in each run of the app it was tried in (2026-12-26): OFFSET, set by CC on each track, came back on that track's channel. If two DISCs land on one track, the DISC values are left out, and the log says so.

**Everything at once.** A Tune Request (`0xF6`) from either port asks for the current value of every parameter MIDI feedback reads from the S-4's memory. It answers on that port with one CC each, and the app never sees the request. On USB the answer starts with the hello block ([below](#talking-to-s4tools-channel-14)), which tells s4tools that the S-4 answers with MIDI feedback and what state it is in. s4tools sends the request when it connects to the S-4, so Live shows the S-4's real settings straight away. While the S-4 loads a heavy project, it can take up to a second to follow a CC. An answer in that time may have the older value, and the new one goes out as soon as the S-4 has it. Web MIDI can send `0xF6` without SysEx permission. CCs that came in from a controller for parameters it doesn't read (modulators, macros, MAIN) aren't sent back: a scene or project load on the S-4 may have changed them since, and it can't see that.

MIDI clock, Start and Stop from the S-4 pass through as before.

**A computer on the network** (1.4.0). MIDI feedback also listens on a Unix socket, `/run/s4-midi-bridge.sock`, which only root on the S-4 can open. [`tools/s4net.py`](../../tools/s4net.py) on the computer reaches it through SSH, so nothing new listens on the network. While it is connected it is a third port that works as USB does: the hello, the answer to `0xF6`, the commands of [channel 14](#talking-to-s4tools-channel-14), and the echo to and from the other two. What it sends goes into the app's USB port, and what the app sends to USB goes to it as well. There is one connection at a time: a new one takes over, and one that stops reading is let go, so the MIDI loop never waits for it. While one is connected, and for 20 s after it goes, threshold REC doesn't end because USB is away.

## How it works

The S-4 app finds its MIDI ports by name, by running `amidi -l`.

1. `S29midi-bridge` runs at boot, before the app. It:
   - loads `snd-virmidi` with four virtual ports;
   - pairs ports 0↔2 and 1↔3 in the ALSA sequencer;
   - starts `s4-midi-bridge.py`.
2. While it runs, `/bin/amidi` reports virtual port 0 as `f_midi` and port 1 as `Serial MIDI 0-0`. `/bin` comes before `/usr/bin` in the app's PATH, and the real `/usr/bin/amidi` is left alone.
3. `s4-midi-bridge.py` opens the real ports itself and copies messages between them and ports 2 and 3. It handles running status, SysEx and real-time bytes inside messages. A second thread in it reads the knobs' values ([The audio comes first](#the-audio-comes-first)).
4. For threshold REC on the S-4, it starts `s4-thresh` ([device/thresh](../thresh/README.md)) for one take when s4tools arms it, and stops it with SIGTERM (`threshctl.py`). Nothing of it runs until then.

If the service isn't running, `/bin/amidi` passes straight through, so the app opens the real ports as usual.

### The audio comes first

The S-4 makes its sound in steps of 5.3 ms, and with heavy plugins most of each step is used up. So the service leaves the audio alone:

- **Only the loop that passes MIDI on** runs at real-time priority, just below the app's audio threads (`SCHED_FIFO` 4; the audio threads have 5, `jackd` 10). MIDI clock comes before everything ordinary, never before the audio.
- **Everything else has normal priority:** the thread that reads the knobs' values 50 times a second, and every program the service starts (`pidof`, `amidi`, s4-thresh, the JACK tools).
- **The look** that finds the parameters in the app's memory reads about 1 GB, in a process of its own. It takes 11 to 16 s, and it ends when the service does.
- **Whether the app still runs** is read from `/proc` every 2 s, with no program started. `pidof` looks for it only when the service starts and while the app is gone, and at an arm of threshold REC if the memory reading doesn't know the app (or is off).

Up to 1.3.0, all of it ran above the audio (`SCHED_FIFO` 20), with a `pidof` every 2 s. With a project at about 65% JACK load, that made the audio drop out, nearly always a multiple of 2 s apart: several times a minute in some stretches, not at all in others. And during each look, MIDI clock came through in bursts, up to 0.18 s late. The figures are in [What was tested](#what-was-tested).

## Talking to s4tools (channel 14)

**On the S-4 since 1.3.1 (2026-12-25), except threshold REC.** The hello, CC 102-107, the answer to `0xF6` and the rules for channel 14 were checked there with a small program in s4tools' place, not yet with s4tools itself over USB. Threshold REC (CC 108-110 and the commands) has only run on a computer, in the tests below. s4tools labels everything that depends on this untested until it has. What follows is as in 1.1.0.

Everything is on MIDI channel 14 (status byte `0xBD`), on the S-4's USB port, plus the Tune Request. Numbers are decimal, with hex in brackets. No SysEx: Web MIDI is opened without it.

### From MIDI feedback to s4tools

Out of the USB port only: never out of the TRS jacks, never into the app.

| CC | What | Values |
|---|---|---|
| 102-105 (`0x66`-`0x69`) | Track 1-4's material | 0 DISC, 1 TAPE, 2 POLY, 3 USER, 4 BYPASS |
| 106 (`0x6A`) | Hello: the S-4 answers with MIDI feedback | the protocol version: 1 (1.2.0 sent 2, [Versions](#versions)) |
| 107 (`0x6B`) | Reading the knobs from memory | 0 off (`S4MB_MEM=0`), 1 the S-4 app isn't running, 2 looking (8 s for the app to settle, then the look: 11 to 16 s), 3 reading, 4 couldn't read (the last look failed, for example on another OS version; it looks again after 10 s, then after twice as long each time, up to 5 minutes, or as soon as the app restarts) |
| 108 (`0x6C`) | Threshold REC on the S-4 | 0 not installed, or MIDI feedback is stopping; 1 switched off, 2 ready, 3 armed, 4 recording |
| 109 (`0x6D`) | The run's target, just before 108 when 108 is 3 or 4 | 0 MAIN, 1-4 T1-T4 |
| 110 (`0x6E`) | An event, just before the 109/108 it led to | below |
| 116-119 (`0x74`-`0x77`) | Where a DISC's START or LENGTH is, or a TAPE's LENGTH | 116 says which number follows: 8 × (track − 1), + 4 for LENGTH, + 32 for a TAPE, + 0 the grid, 1 the highest value it can have now, 2 the value. Its 21 bits are in 117, 118 and 119, the highest first. The grid is 0 for FREE, then 1-10 for 8/1 to 1/64; the values are in 1/128 beats, or ms in FREE. All three come together, the value last, right after CC 48 or 49 |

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

The **status block** is 109 (only while 108 is 3 or 4), then 108. When each goes out:

- **The answer to `0xF6`** on USB: 106, 107, the status block, 102-105, then every value it reads (the hello block, then the snapshot). On TRS: the values only.
- **When it opens the USB port** (at start, and each time the port comes back): 106, 107 and the status block, unasked.
- 107 on every change. The status block whenever a run starts, starts recording or ends, with 110 first when an event caused it.
- After each look at the app's memory that works: 102-105 and every value ([above](#what-it-does)).

Examples:

- An answer while reading, with threshold REC ready: `BD 6A 01`, `BD 6B 03`, `BD 6C 02`, `BD 66 01` …
- Armed for T1: `BD 6D 01`, `BD 6C 03`.
- A take started: `BD 6E 01`, `BD 6D 01`, `BD 6C 04`.
- The take ended after the quiet: `BD 6E 02`, `BD 6C 02`.

### From s4tools to MIDI feedback

Commands come in on USB only, as register writes:

- CC 3 selects register 0-3. Any other value selects nothing.
- CC 9 writes a value to the selected register, then clears the selection. A CC 9 with nothing selected is ignored.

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

### What it keeps and what it passes on

- **From USB:** `0xF6` is answered and kept from the app, as before. Channel-14 CC 3 and 9 are the commands above: they don't reach the app, aren't echoed to TRS and aren't stored. Everything else goes into the app, and CCs are echoed to TRS (unless `S4MB_ECHO=0`). That includes CC 3 and 9 on other channels, and channel-14 CC 102-119.
- **From TRS:** `0xF6` is answered and kept from the app, as before. Everything else goes into the app, and CCs are echoed to USB, except channel-14 CC 102-119: those still reach the app but aren't echoed to USB, where they would look like MIDI feedback's own reports. CC 3 and 9 from TRS aren't commands: only USB arms threshold REC.
- **The REC of threshold REC** doesn't pass through here. s4-thresh sends it through the ALSA sequencer straight to the app's USB input: note-on 127 then note-off on channel 16, note 36 MAIN or 37-40 T1-T4, as s4tools sends them. The address is client 16 + 4 × the virtual MIDI card's number, port 0, worked out from the service's own virtual port (`32:0` on this S-4, measured 2026-12-05/06; s4-thresh's `--rec-dest`). The one exception is events 21 and 22 when a take was running: MIDI feedback then writes `9F nn 7F`, `8F nn 00` into the app's USB input itself.

### Timing

- The answer to `0xF6` comes back at once: about 300 CCs on USB, in a few ms. s4tools says there is no answer if no hello arrives within 1.5 s.
- 108 = 3 comes back within ms of an arm. s4tools gives up after 3 s: it sends a stop and says so. MIDI feedback stops an s4-thresh that hasn't said it is listening within 5 s (event 20).
- While a run is on, s4tools sends a keepalive every 5 s and asks with `0xF6` every 30 s, since keepalives get no answer. One unanswered ask is let go (up to 1.3.0, a look at the app's memory could hold the answer up); after a second, no hello within 1.5 s is lost contact. When the USB port goes and comes back, s4tools keeps the run for 5 s and asks again: a hello that reports the run (108 = 3 or 4) carries it on, anything else is lost contact.
- The REC goes out from s4-thresh's audio callback, as measured in [device/thresh](../thresh/README.md). 108 = 4 follows within a few ms.
- While a run is on, the service waits at most 0.25 s for MIDI, and checks the watchdogs once a second: no keepalive for 90 s, the USB gadget not "configured" for 3 s, the S-4 app's process gone, a take over 10 minutes. The app is the one whose memory is being read, or else the oldest process called `S4` at the arm. It counts as gone once that pid has gone, has no memory left or has another start time: its name isn't checked. If `/proc` can't be read for another reason (out of memory, say), it counts as still there, and the log says so once. The app is checked first. The others end the run with SIGTERM, which s4-thresh cleans up after in a few ms. If it is still there 10 s later (stuck in JACK, say), MIDI feedback sends SIGKILL and cleans up after it (event 21 or 22 if it had changed the input or started a take; otherwise the reason it was ended). Without that, a stuck s4-thresh would keep threshold REC armed, and a take running, until the service restarts.
- An S-4 app restart is the exception: s4-thresh gets SIGKILL at once, and nothing is put back or ended (event 6). The track's ports and the take went with the old app, the new app connects its own inputs, and a REC would start a take in the new app. The same goes when the app restarts while s4-thresh is ending, and when s4-thresh dies and the app it was armed against has gone too. A sound in the second before the service notices can still send REC to the app as it restarts.
- After s4-thresh dies without cleaning up, MIDI feedback first sends REC if a take was running, then puts the input back with `jack_connect`, and checks with `jack_lsp -c` if that fails (it also fails when the input is back already). MIDI waits for this, 3 s at most. It only happens in that rare case.
- When the service stops (its init script sends TERM, then KILL 2 s later), it sends SIGTERM to s4-thresh and waits up to 1.5 s for it to put the input back and end its take. Then it sends event 8 if a run was on, and 108 = 0, so s4tools doesn't go on showing the run. If the service is killed outright, s4tools hears nothing, and s4-thresh still gets SIGTERM from the kernel (`--parent`).

### Why these numbers are safe

- **CC 3 and 9.** The S-4 app maps nothing below CC 14 on any channel. Tracks use CC 14-117 on channels 1-4, USER knobs CC 46 and up, Perform CC 46-53 on channel 15 and the mixer CC 46-61 on channel 16 ([schema/S4-CC.md](../../schema/S4-CC.md)). CC 3 and 9 are the only CCs below 14 that MIDI 1.0 leaves undefined. The app hands CCs it doesn't use to a plugin's `[ctlin]` ([device/user-plugins](../user-plugins/README.md)). With this version these two never reach the app, and none of the plugin pack reads `[ctlin]`: only the test patches S4T_LAB and S4T_PROBE print what they get.
- **Channel 14** isn't used by default: tracks use 1-4, Perform 15, the mixer and the transport and REC notes 16. Only a project can move a track there ([schema/S4-PROJECT.md](../../schema/S4-PROJECT.md), `track1_midi_channel` to `track4_midi_channel`).
- **CC 102-110** go out of USB only, never into the app or out of the TRS jacks, so they can't change the S-4. MIDI 1.0 leaves CC 102-119 undefined. Older s4tools pages act only on 102-105 and ignore the rest.
- **`0xF6`** is system common: Web MIDI sends it without SysEx permission, the S-4 has no use for it, and the app never sees it.

## Install

It is a Launcher package, so it needs the Launcher on the S-4, a third-party loader: [its project](https://github.com/desolationjones/s4launcher) explains installing it. s4tools doesn't support the Launcher or take responsibility for it.

The package (`app.sh`, the Launcher's app format): id `s4-midi-bridge`, type `library`, because it is a background service with no screen. The Launcher lists it under **Options › Installed libraries** and **Options › Boot services**, and it can be removed there.

Copy the folder to the S-4 and run `install.sh` on it, which runs `launcher-pkg install`. The S-4 app restarts onto the service's ports, since it only picks its MIDI ports when it starts. **The restart loses an unsaved project**, so save on the S-4 first.

The same steps update an older version in place. The app goes on running then, since it is on the service's ports already, and MIDI is out for a few seconds: tried with 1.0.2 to 1.3.1 on 2026-12-25. Save first all the same: if the app isn't on those ports, it restarts. If the install fails, it puts the old version back but doesn't start it: `/etc/init.d/S29midi-bridge start` does. Updating 1.2.0 deletes the table of its audio routing (`routing.conf`), and the install output says so once. Restarting the S-4 fully clears a routing applied with 1.2.0. In the commands, `S4_IP` stands for the S-4's address on your network.

```powershell
scp -r device/midi-bridge root@S4_IP:/tmp/
```

```powershell
ssh root@S4_IP "sh /tmp/midi-bridge/install.sh"
```

Then, for threshold REC on the S-4: [device/thresh](../thresh/README.md#armed-from-s4tools-untested-on-the-s-4).

Files on the S-4:
- `/opt/launcher/apps/s4-midi-bridge/`
- `/bin/amidi`, added and removed by the package's install and uninstall steps. Without it the service doesn't start.
- `/etc/init.d/S29midi-bridge`
- log: `/tmp/s4-midi-bridge.log`, with threshold REC's lines (`threshold REC:`, and `thresh:` for what s4-thresh printed)

An OS update removes all of it, because it lives on the root filesystem.

## Turn off or remove

- **Off without removing:** create `/persistent/s4-midi-bridge.off`, then reboot.
- **CTRL at power-on:** holding CTRL at power-on starts Torso's recovery mode, which doesn't start it (nor the S-4 app).
- **Remove:** Launcher › Options › Installed libraries, or `/opt/launcher/bin/launcher-pkg remove s4-midi-bridge`. It also restarts the S-4 app on the real ports, which loses an unsaved project.
- **An older copy installed without the Launcher** (in `/opt/s4tools/midi-bridge`) is removed with `sh /opt/s4tools/midi-bridge/uninstall.sh`. It restarts the S-4 app on the real ports too.
- **Threshold REC on the S-4 stops with it.** Only MIDI feedback starts s4-thresh, and stopping the service stops a run first.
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
| `S4MB_NET` | `/run/s4-midi-bridge.sock` | the socket for a computer on the network; empty for none |
| `S4MB_APP` | `/usr/bin/S4` | the S-4 app's program file, which its memory is found by (tests) |
| `S4MB_THRESH` | `/opt/launcher/apps/s4-thresh/s4-thresh` | the s4-thresh program |
| `S4MB_THRESH_OFF` | `/persistent/s4-thresh.off` | threshold REC's off file |
| `S4MB_THRESH_DELAY` | 42 | the pre-roll for T1-T4, in ms; 0 for none. MAIN never has one |
| `S4MB_THRESH_IN` | (s4-thresh's own: the S-4's inputs) | s4-thresh's `--in` ports, e.g. `jackhit:out_1,jackhit:out_2` for tests with `jackhit.py` |
| `S4MB_UDC` | the first `/sys/class/udc/*/state` | the USB gadget's state file; empty: don't end a run when USB goes |

## What was tested

- 2026-11-29: installed on this unit. After a reboot the app opens the virtual ports, and Start and clock from the app reach the TRS jack.
- 2026-11-30: the echo between TRS and USB, end to end with s4tools on USB and an E-16 on TRS. Each side follows the other's CCs; the E-16 uses running status, and whole messages go out.
- 2026-11-30: the memory reading followed track 1's mixer level live while it was turned on the S-4.
- **2026-12-25: 1.3.1 on this unit, in place of 1.0.2.** No computer was on USB: a small program on the S-4 took the place of the USB port (`S4MB_USB`). The TRS jacks, the app and its memory were the real ones. For the load, a project with four heavy plugins, at 65% JACK load.
  - **The update** took 2 s. MIDI was out for 1.5 s, and the app went on running.
  - **Out:** the hello, CC 107 from 1 to 3, the materials and about 200 values after a look, and the answer to `0xF6` (205 messages in 10 ms). T1's level, turned on the S-4 24 times, came out of USB and TRS each time, as fast as with 1.0.2. A material switched on the S-4 was reported with its values.
  - **In:** a CC from USB reached the app and the TRS jacks and didn't come back. Start and Stop from USB started and stopped the S-4, and its clock went out of both ports. CC 3 and 9 on channel 14 and `0xF6` reached neither the app nor the TRS jacks.
  - **An app restart** was noticed as the old app went, and the new one was read 27 s later. **Project loads and scene launches** went out as the values that changed, on both ports.
  - **Dropouts:** the app was started afresh each time, with the service reading its memory, and the project loaded and played; the app's own log counted the dropouts of the first 90 s. With 1.0.2 there were 53 in 9 runs: none in five of them, 8 to 18 in the others, nearly always a multiple of 2 s apart. With 1.3.1 there was one in 9 runs, a burst 3 s after PLAY, like those the app makes by itself while it starts. Longer into a run, neither had any: 16 minutes with 1.0.2 and 20 with 1.3.1, in turns.
  - **Time taken from the audio** (traced for 28 s): 1.0.2 pushed the app's audio threads off a CPU 1870 times, for 0.76 s in all. 1.3.1 never did.
  - **MIDI clock**, from the app's write to the service's on its way to the TRS jacks: 2.8 ms (99%: 3.4 ms) with both versions, most of it spent in the kernel's virtual ports. During the 22 s of a look, 1.0.2 sent it about 21 ms late, at worst 180 ms; with 1.3.1 a look makes no difference (worst 4.2 ms). The app's own clock goes in steps of whole audio periods, up to 5.5 ms off an even one.
  - **CPU and memory:** 6.1% of one core and about 10 to 12 MB, against 7.5% and 17.5 MB with 1.0.2. A look takes another 15 MB while it lasts.
- **2026-12-26: the last changes to 1.3.1**, with the same project and one with two scenes and samples of half a second. Test programs took the place of USB and of the TRS jacks; the app and its memory were the real ones. "Before" is 1.3.1 as of 2026-12-25; 1.0.2 does the same. The update took 2 s, and the app went on running.
  - **Materials through project loads** (one after the other, in one run of the app): each switch was reported after each of five loads, and TAPE's LEVEL went out. Before, nothing of either came from the second load on. With a DISC SPEED other than 0 while the service looked, it didn't know the materials at all; now it does. A project with TAPE and POLY loaded and a launch of a scene with other materials were reported right too.
  - **Controls turned from outside** (240 short moves from USB and TRS, 8 to 30 steps each): no older value came back, and both sides ended up with the S-4's value each time. Before, 72 moves brought 472 older values back, and after 34 of them the knob showed another value than the S-4 had.
  - **OFFSET** set from USB with samples of half a second: 30, 90 and 120 stand. Before, they sprang back to 61, 65 and 67.
  - **A device left out:** in one run of the app, a look found 303 of the 309 parameters, without T1's TAPE. Now it finds all of them. One look in five in the log (54 of 274, of all versions) had left a TAPE or a VAST out like that, and its knobs weren't sent until the app's next run.
  - **Scene launches** go out one value at a time as well: 187 values in 0.4 s.
  - **Dropouts:** none in 12 minutes of the project with four heavy plugins, from a fresh start of the app. CPU and memory are as before.
  - **Asked for everything while a project loads,** just after a controller had turned a knob: both sides ended up with the S-4's value in each of three loads. In two of them the S-4 was still behind when asked. Before, USB stayed on the older value each time.
  - **The middle:** all 36 knobs that stood at 0 went out as CC 64.
  - **OFFSET with long samples** reaches as far as the sample is long: ±20 s for 20 s, ±45 s for 45 s.
  - **On a computer only so far:** going on when OFFSET's range can't be read.
- **2027-01-01: 1.4.0 on this unit, in place of 1.3.1**, with s4tools itself over Wi-Fi and USB plugged in. The app went on running through the update. The hello came 35 ms after the question, with 212 messages. T4's pan, moved from Live, was read back from the S-4's memory both ways. Start and Stop worked, and the clock read 120.0 bpm. The network port with USB unplugged, a knob turned on the S-4 itself, Wi-Fi going away, and threshold REC over the network were not tried there.
- **Not run on an S-4 yet:** 1.3.1 with s4tools itself over USB, a controller on the TRS jacks with it, a restart of the S-4 with it, and updating from 1.1.0 or 1.2.0. Nor anything of threshold REC: s4-thresh isn't installed on this unit, and in the tests below a shell script stands in for it. The new s4-thresh options are tested as far as [device/thresh](../thresh/README.md#tests-on-a-computer) says: not on an S-4, nor with a real JACK. The S-4 does have `jack_connect` and `jack_lsp`, which putting the input back needs.

## Versions

- **1.5.1** (2027-01-02): TAPE's LENGTH too. On this unit since that day: a TAPE's LENGTH turned on the S-4 moved in Live.
- **1.5.0** (2027-01-02): DISC's START and LENGTH go out when they change on the S-4, with the grid and the exact step for s4tools (CC 116-119). On this unit since that day: the app went on running through the update, and Live, over the network, showed the S-4's grid and step for all four DISCs. START turned on the S-4 moved in Live. A LENGTH set from Live with START moved was followed there too.
- **1.4.0** (2027-01-01): a port for a computer on the network, through SSH ([What it does](#what-it-does)).
- **1.3.1** (2026-12-25): no more dropouts from MIDI feedback when the S-4 is busy ([The audio comes first](#the-audio-comes-first)). Only the MIDI loop has real-time priority, now below the app's audio; the look runs in a process of its own and takes a third of the work; checking on the app starts no program. Values that change together (after a look, a scene launch) go out no faster than the TRS jacks carry them, and without DISC, TAPE and POLY values when the material choice wasn't found.
  - 2026-12-26: a control turned by a controller or in Live isn't pulled back to older values any more, and both sides end up with what the S-4 has, also when it is turned during a look. A request for everything while the S-4 is busy doesn't leave one side behind. The materials are followed through project loads, with any DISC SPEED. No TAPE or VAST is left out. OFFSET fits the sample's length. A knob in the middle goes out as CC 64, not 63. An app that restarts is read sooner, whatever failed before. A full `/tmp` doesn't end the service, and an arm of threshold REC no longer waits for `pidof`.
- **1.3.0** (2026-12-20, never run on an S-4): 1.2.0's audio routing removed. The hello says protocol version 1 again, and the install step deletes the routing files and table 1.2.0 left behind.
- **1.2.0** (2026-12-09, never run on an S-4) had audio routing: s4tools chose what each of the S-4's USB audio channels carried (hello 2, CC 111-115). It was removed in 1.3.0 because the Launcher's own Audio Routing app does the same, and stays in git history at commit `b06a0b1`.
- **1.1.0** (2026-12-08, never run on an S-4): named MIDI feedback. The hello block and the states for s4tools (CC 106-110), commands from s4tools (channel-14 CC 3 and 9), threshold REC on the S-4 armed from s4tools, every value sent after each look, and channel-14 CC 102-119 from TRS no longer echoed to USB.
- **1.0.3** (2026-12-08): the answer to `0xF6` holds only values read from memory, USER material, and `S4MB_ECHO=0` turns off the echo only.

## Test

The tests run on any computer:

```powershell
python device/midi-bridge/test_bridge.py
```

They cover the parsing, the routing between the ports and the channel-14 rules, the commands, the hello block, and the memory reading with a stand-in S-4 that has its own clock: its states, what goes out after a look, and that both sides end up with what the S-4 has when CCs, its own knobs and requests cross. (Two CCs that cross on the cable, within a few ms, can still leave one side behind.) On Linux they also run threshold REC (`threshctl.py`) against a fake s4-thresh, through every event above, and the whole service (`main()`) with pseudo-terminals for its four ports, also reading the memory of a stand-in for the S-4 app (skipped on a Linux that lets only root do that). Elsewhere those are skipped. As root they check too that nothing but the MIDI loop has real-time priority. They run on the S-4 itself as well (Python 3.13; copy the folder to `/tmp`).
