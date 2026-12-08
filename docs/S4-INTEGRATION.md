# s4tools and the S-4: what's possible next

Notes from looking inside the S-4 ([S4-DEVICE-MAP.md](S4-DEVICE-MAP.md)), on storage, installing without a stick, and more ways for s4tools to work with the device. Built so far:
- the MIDI bridge (`device/midi-bridge`);
- the USB-stick auto-backup (`device/autobackup`);
- the PC backup script (`device/backup`).

The bridge and the auto-backup are Launcher packages (`app.sh` headers, type `library`), so the Launcher's Options pages list them and can remove them. `launcher-pkg install` takes them from anywhere, a stick's `apps/` folder included. The Launcher's format doc says libraries are hidden from its app list, so its INSTALL FROM USB screen probably won't offer them on their own (not tested). A future s4tools app with a screen could list them under `requires:`, and then the Launcher would install them with it.

## Storage expansion

**What the stock S-4 already does with a USB stick** (one plugged into its USB-C port through an OTG adapter):
- It mounts the stick at `/mnt/sdXN`.
- Its samples appear in the sample browser as `03_USB_DRIVE`.
- It runs `s4diagnostics` from the stick if there is one.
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

## Emulating a thumb drive

**The S-4 needs to see a USB mass-storage device on its port.**
- **The PC can't be one.** A Windows PC is always the USB host, never the device.
- **A phone mostly can't:** Android dropped USB mass-storage mode years ago.
- **A small board can.** Each of these shows up as a USB drive when plugged into the S-4 through the OTG adapter:
  - a Raspberry Pi Pico running CircuitPython (its `CIRCUITPY` drive is a FAT disk);
  - a Pico or Pi Zero with TinyUSB or the Linux `g_mass_storage` gadget;
  - a Flipper Zero's Mass Storage app.

  A Pi Zero 2 W or Pico W could even fetch the loader over Wi-Fi and present it as a drive. That's a fun project, but more work than a stick.
- **On an S-4 that already has SSH (like this one), no stick is needed.** The stick hook is just `S4-test <folder>`, and it runs from any folder:
  1. copy the loader folder into `/data` (USB storage mode or SFTP);
  2. run `S4-test /data/<folder>` over SSH or from the Launcher's Terminal.

  It does exactly what plugging in a stick would do, including stopping and restarting the app.

## Getting the loader onto the S-4 from a browser

**A stock S-4 has no server a browser can talk to.** No HTTP, and SSH isn't reachable from a web page. The first install therefore always needs a stick (or the emulated drive above). After that, a small service on the S-4 can take over. Options:

1. **"Make an installer stick" in s4tools.** The user picks the stick in Chrome (File System Access). s4tools writes `s4diagnostics`, `launcher/` and `apps/` to it from the release zip, and fills in Wi-Fi details if asked.

   This needs no new code on the S-4 and saves unzipping by hand. It also fixes the classic mistakes: the wrong folder level, CRLF line endings in `s4diagnostics`, and an exFAT stick when it should be FAT32.
2. **A small web service on the S-4 (`s4web`)**, installed once by stick or SSH:
   - serves its own page at `http://<s4>.local:8080`;
   - lists projects;
   - downloads and uploads projects and samples;
   - installs Launcher app packages (`launcher-pkg install`);
   - shows the logs;
   - triggers a backup.

   **Same-origin, so no browser restrictions.** The page comes from the S-4 itself, so an `https://` s4tools isn't blocked by mixed-content rules. s4tools served from `localhost` can also call it directly.

   **It needs a pairing code or token** shown on the S-4's screen. Otherwise anyone on the Wi-Fi gets root-level file access.
3. **The USB network.** The S-4 already offers USB Ethernet (`usb0`, ECM), but only as a DHCP client. With a static address on the S-4 side (e.g. `10.4.4.1`) and on the PC, s4tools on the PC could reach SSH or the web service over the cable, with no Wi-Fi.

   Windows needs a driver for ECM. Recent Windows 11 builds include one (UsbNcm/ECM support varies), so this needs a test.

## More ways s4tools can work with the S-4

**Live and MIDI**
- **Full state on connect (built).** A Tune Request (`0xF6`) makes the bridge send every value it knows. s4tools sends one when it connects, so Live shows the S-4's real knob positions straight away, not only after something moves.
- **Cover more parameters:** modulators, Perform macros, and the rate/time-type parameters, which use another object class (§9 of the map).
- **Track names, colours and the selected track** from the app's GUI objects, so s4tools follows what's on the S-4's screen.
- **Ableton Link** is in the app. s4tools on the PC could join the same Link session to stay in tempo without MIDI clock.

**Audio**
- **A threshold recorder on the S-4.** A JACK client records `mix:out_*` (or every track's output) to `/data/RECORDINGS` when the level passes a threshold, with no PC attached. JACK runs at 256 frames ×2, so the recorder must never block the audio thread (ring buffer, writer thread at low priority).
- **All 10 USB channels on the PC.** A native s4tools recorder can record every track separately; the browser only gets the main pair.

**Projects and files**
- **Project manager over Wi-Fi** (needs `s4web` or SFTP). Browse, back up, restore and copy projects between S-4s, without storage mode, while the S-4 keeps playing.
- **s4doctor on the device:** Python 3.13 is on the S-4, so the ghost-clip check could run there and report through `s4web`.
- **Sample-usage report:** which samples each project uses, which are missing, and which aren't used by any project.

**Control**
- **A phone remote:** a page served by `s4web` with Web MIDI-free controls (WebSocket to the bridge), for mixing from across the room.
- **Learn and control maps on the S-4 itself.** The bridge sits between every MIDI port and the app, so it can remap, filter or scale CCs. An E-16 could then work without a computer.

## Order I'd suggest

1. **Test what's built with real hardware:** a stick with `S4-BACKUP`; knob turns on the S-4 arriving in s4tools; the E-16 both ways.
2. **"Make an installer stick" in s4tools.** Small, no device risk.
3. **Full state on connect for Live:** built; test it with the S-4 connected to s4tools.
4. **`s4web`, read-only first:** status, logs, project list and download. Uploads and installs come later, behind a pairing code.
5. **Threshold recorder.**
