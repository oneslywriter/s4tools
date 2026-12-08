# MIDI bridge for the S-4

A small service that runs on the S-4 itself and sits between the S-4 app and its two MIDI ports: USB (to the computer) and the TRS jacks. Everything passes through as before. In addition, **a CC that comes in on one port also goes out of the other**:

- turn a knob on a controller on the TRS jacks (an encoder controller with LED rings, say), and s4tools on the computer sees the new value;
- move a control in s4tools, and the controller on the TRS jacks gets the value, so its rings follow.

**Changes made on the S-4 itself.** The S-4 app sends no CC when its own knobs turn (tested on OS 2.2.0, see [docs/S4-DEVICE-MAP.md](../../docs/S4-DEVICE-MAP.md) §9). So the bridge reads the app's parameter values from its memory (`s4mem.py`, read-only), and sends a CC out of both ports when one changes. That covers the device parameters and the mixer that have CCs (`s4cc-bridge.json`, 83 of them). Modulators, Perform macros and rate/time-type parameters aren't covered yet.

**Which material.** DISC, TAPE and POLY use the same CC numbers, so the bridge sends only the values of the material a track has loaded. It reads each track's choice from memory too and tells s4tools with a CC of its own, on USB only: channel 14, CC 102-105 for tracks 1-4, value 0 DISC, 1 TAPE, 2 POLY, 3 USER, 4 BYPASS. When a track switches, that message goes out first, then the new material's values, and Live switches the track's MATERIAL tile to match. With USER (a plugin) or BYPASS, no material values go out. The other slots' choice isn't read yet, so MOSAIC, RING, DEFORM and VAST values go out even while a plugin, MODES or BYPASS is in their slot.

**Which track.** Most devices sit in the app's memory in track order. The four DISCs are in blocks of their own, and the bridge works out each one's track from pointers near it. That hasn't been checked against the S-4 yet ([docs/S4-DEVICE-MAP.md](../../docs/S4-DEVICE-MAP.md) §9). If two DISCs land on one track, the bridge leaves the DISC values out, and the log says so.

**Everything at once.** A Tune Request (`0xF6`) from either port asks the bridge for the current value of every parameter it reads from the S-4's memory. It answers on that port with one CC each, and the app never sees the request. s4tools sends it when it connects to the S-4, so Live shows the S-4's real settings straight away. Web MIDI can send `0xF6` without SysEx permission. CCs that came in from a controller for parameters the bridge doesn't read (modulators, macros, MAIN) aren't sent back: a scene or project load on the S-4 may have changed them since, and the bridge can't see that.

MIDI clock, Start and Stop from the S-4 pass through as before.

## How it works

The S-4 app finds its MIDI ports by name, by running `amidi -l`.

1. `S29midi-bridge` runs at boot, before the app. It:
   - loads `snd-virmidi` with four virtual ports;
   - pairs ports 0↔2 and 1↔3 in the ALSA sequencer;
   - starts `s4-midi-bridge.py`.
2. While the bridge runs, `/bin/amidi` reports virtual port 0 as `f_midi` and port 1 as `Serial MIDI 0-0`. `/bin` comes before `/usr/bin` in the app's PATH, and the real `/usr/bin/amidi` is left alone.
3. The bridge opens the real ports itself and copies messages between them and ports 2 and 3. It handles running status, SysEx and real-time bytes inside messages.

If the bridge isn't running, `/bin/amidi` passes straight through, so the app opens the real ports as usual.

## Install

The folder is a Launcher package (`app.sh`, see the Launcher's `docs/app-format.md`): id `s4-midi-bridge`, type `library`, because it is a background service with no screen. The Launcher lists it under **Options › Installed libraries** and **Options › Boot services**, and it can be removed there.

Copy the folder to the S-4 and run `install.sh` on it. With the Launcher installed, that runs `launcher-pkg install`; without it, the bridge goes into `/opt/s4tools/midi-bridge`. Either way the S-4 app restarts onto the bridge's ports, since it only picks its MIDI ports when it starts. **The restart loses an unsaved project**, so save on the S-4 first. It also replaces an older `/opt/s4tools` copy. In the commands, `S4_IP` stands for the S-4's address on your network.

```powershell
scp -r device/midi-bridge root@S4_IP:/tmp/
```

```powershell
ssh root@S4_IP "sh /tmp/midi-bridge/install.sh"
```

Files on the S-4:
- `/opt/launcher/apps/s4-midi-bridge/` (or `/opt/s4tools/midi-bridge/` without the Launcher)
- `/bin/amidi`, added and removed by the package's install and uninstall steps. Without it the service doesn't start.
- `/etc/init.d/S29midi-bridge`
- log: `/tmp/s4-midi-bridge.log`

An OS update removes all of it, because it lives on the root filesystem.

## Turn off or remove

- **Off without removing:** create `/persistent/s4-midi-bridge.off`, then reboot.
- **Off for one boot:** hold CTRL at power-on (Torso's recovery mode). The bridge doesn't start, and the app uses the real ports.
- **Remove:** Launcher › Options › Installed libraries, or `/opt/launcher/bin/launcher-pkg remove s4-midi-bridge` (`sh /opt/s4tools/midi-bridge/uninstall.sh` without the Launcher). It also restarts the S-4 app on the real ports, which loses an unsaved project.
- **Don't just delete `/bin/amidi`.** The running bridge keeps the real ports, so the app, once restarted, has no MIDI until the next boot.
- **Without feedback:** `S4MB_ECHO=0` stops a CC that comes in on one port from going out of the other. The values the bridge reads from the S-4's memory still go out of both ports. For pass-through only, set `S4MB_MEM=0` as well (the bridge still keeps `0xF6` from the app). The service reads no settings file, so these last until the next boot:

  ```powershell
  ssh root@S4_IP "S4MB_ECHO=0 S4MB_MEM=0 /etc/init.d/S29midi-bridge restart"
  ```

  To keep them, put them before `exec` in the `start-stop-daemon` line of `/etc/init.d/S29midi-bridge`. Installing the bridge again puts the line back.

## Test

The parsing and routing tests run on any computer:

```powershell
python device/midi-bridge/test_bridge.py
```
