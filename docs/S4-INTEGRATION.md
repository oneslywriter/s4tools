# s4tools and the S-4: what's possible next

Notes from looking inside the S-4 ([S4-DEVICE-MAP.md](S4-DEVICE-MAP.md)), on storage, and more ways for s4tools to work with the device. Built so far:
- MIDI feedback (`device/midi-bridge`);
- threshold REC on the S-4 (`device/thresh`), armed from s4tools' recorder (built 2026-12-08, untested on the S-4);
- the USB-stick auto-backup (`device/autobackup`);
- the PC backup script (`device/backup`).

MIDI feedback, threshold REC on the S-4 and the auto-backup are Launcher packages (`app.sh` headers, type `library`), so the Launcher's Options pages list them and can remove them. The Launcher is third-party: [its project](https://github.com/desolationjones/s4launcher) explains installing it, and s4tools doesn't support it or take responsibility for it. `launcher-pkg install` takes our packages from any folder. The Launcher's format doc says libraries are hidden from its app list, so its INSTALL FROM USB screen probably won't offer them on their own (not tested). A future s4tools app with a screen could list them under `requires:`, and then the Launcher would install them with it.

## Storage expansion

**What the stock S-4 already does with a USB stick** (one plugged into its USB-C port through an OTG adapter):
- It mounts the stick at `/mnt/sdXN`.
- Its samples appear in the sample browser as `03_USB_DRIVE`.
- It runs a script from the stick as root if the stick has one (Torso's stick hook, §16 of the map).
- Only FAT32 is mounted out of the box. The exFAT and NTFS drivers are on the S-4 but not loaded; the auto-backup service loads them.

**Built: automatic project backup to a stick.**
- A stick with an `S4-BACKUP` folder gets `PROJECTS` and `settings.json` (and `SAMPLES` on request) copied to it in the background.
- Only changed files are copied, and every replaced file is kept as an older version.
- See [device/autobackup/README.md](../device/autobackup/README.md). Version 1.0.0 was tested on the S-4 with a stand-in stick in RAM, not yet with a real stick; 1.0.1 hasn't run on the S-4 yet.

**Possible next steps:**

| Idea | How | Notes |
|---|---|---|
| **Projects on the stick, opened from it** | Bind-mount or symlink a stick folder into `/data/PROJECTS` | Risky: the app expects projects to stay put, and a pulled stick mid-save loses work. Not recommended |
| **Samples on the stick** | Works already (`03_USB_DRIVE`) | Projects that use those samples break when the stick is out. An s4tools check could warn about it |
| **Free up `/data`** | An s4tools page listing big samples, unused samples, and projects by size, with "move to stick" | `/data` is 4.1 GB with 3.4 GB used on this unit. Easy to build from the PC side |
| **Backups over Wi-Fi instead of a stick** | The PC pulls `/data` with SFTP/rsync on a schedule (`device/backup` does a one-off full copy) | No adapter needed and the S-4 stays connected to the PC |
| **A bigger `/data`** | Not possible without repartitioning the eMMC (7.4 GB, and the layout is fixed by Torso's updates) | Don't |

**One port:** a stick and the PC can't both use the USB-C port, unless a powered USB-C hub sits in between. The S-4's port is then a host, so the PC can't see it.

## More ways s4tools can work with the S-4

**Live and MIDI**
- **Full state on connect (built).** A Tune Request (`0xF6`) makes MIDI feedback send every value it knows. s4tools sends one when it connects, so Live shows the S-4's real knob positions straight away, not only after something moves.
- **Cover more parameters:** modulators, Perform macros, and the rate/time-type parameters, which use another object class (§9 of the map).
- **Track names, colours and the selected track** from the app's GUI objects, so s4tools follows what's on the S-4's screen.
- **Ableton Link** is in the app. s4tools on the PC could join the same Link session to stay in tempo without MIDI clock.

**Audio**
- **Threshold REC on the S-4, armed from s4tools (built 2026-12-08, untested on the S-4).** s4tools' recorder arms `s4-thresh` through MIDI feedback, and the S-4 presses REC itself ([device/thresh](../device/thresh/README.md#armed-from-s4tools-untested-on-the-s-4)).
- **A threshold recorder on the S-4.** A JACK client records `mix:out_*` (or every track's output) to `/data/RECORDINGS` when the level passes a threshold, with no PC attached. JACK runs at 256 frames ×2, so the recorder must never block the audio thread (ring buffer, writer thread at low priority).
- **All 10 USB channels on the PC.** A native s4tools recorder can record every track separately; the browser only gets the main pair.

**Over the network**
- **A stock S-4 has no server a browser can talk to.** No HTTP, and SSH isn't reachable from a web page.
- **A small web service on the S-4 (`s4web`)**, installed as a Launcher package:
  - serves its own page at `http://<s4>.local:8080`;
  - lists projects;
  - downloads and uploads projects and samples;
  - installs Launcher app packages (`launcher-pkg install`);
  - shows the logs;
  - triggers a backup.

  **Same-origin, so no browser restrictions.** The page comes from the S-4 itself, so an `https://` s4tools isn't blocked by mixed-content rules. s4tools served from `localhost` can also call it directly.

  **It needs a pairing code or token** shown on the S-4's screen. Otherwise anyone on the Wi-Fi gets root-level file access.
- **The USB network.** The S-4 already offers USB Ethernet (`usb0`, ECM), but only as a DHCP client. With a static address on the S-4 side (e.g. `10.4.4.1`) and on the PC, s4tools on the PC could reach SSH or the web service over the cable, with no Wi-Fi.

  Windows needs a driver for ECM. Recent Windows 11 builds include one (UsbNcm/ECM support varies), so this needs a test.

**Projects and files**
- **Project manager over Wi-Fi** (needs `s4web` or SFTP). Browse, back up, restore and copy projects between S-4s, without storage mode, while the S-4 keeps playing.
- **s4doctor on the device:** Python 3.13 is on the S-4, so the ghost-clip check could run there and report through `s4web`.
- **Sample-usage report:** which samples each project uses, which are missing, and which aren't used by any project.

**Control**
- **A phone remote:** a page served by `s4web` with Web MIDI-free controls (WebSocket to MIDI feedback's service), for mixing from across the room.
- **Learn and control maps on the S-4 itself.** MIDI feedback sits between every MIDI port and the app, so it can remap, filter or scale CCs. An E-16 could then work without a computer.

## Order I'd suggest

1. **Test what's built with real hardware:** a stick with `S4-BACKUP`; knob turns on the S-4 arriving in s4tools; the E-16 both ways; threshold REC armed from s4tools ([S4-TODO.md](../S4-TODO.md#not-yet-confirmed-on-the-s-4)).
2. **Full state on connect for Live:** built; test it with the S-4 connected to s4tools.
3. **`s4web`, read-only first:** status, logs, project list and download. Uploads and installs come later, behind a pairing code.
4. **A threshold recorder that writes its own WAV on the S-4** (Audio, above).
