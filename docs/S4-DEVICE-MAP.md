# S-4 device map

What runs inside a Torso S-4 and where everything lives on it, read over SSH from a unit on S-4 OS **v2.2.0** (2026-11-29). It is the reference for porting s4tools to native apps, and for anyone (person or AI) who logs into the S-4.

Unless a line says otherwise, everything here was read on the device. **Inferred** marks things worked out from file names, strings in binaries or code without being tested.

## Contents

1. [Quick facts](#1-quick-facts)
2. [Getting in](#2-getting-in)
3. [Hardware](#3-hardware)
4. [Storage and partitions](#4-storage-and-partitions)
5. [Boot, A/B slots and updates](#5-boot-ab-slots-and-updates)
6. [Startup sequence and services](#6-startup-sequence-and-services)
7. [The S-4 app](#7-the-s-4-app)
8. [Audio](#8-audio)
9. [MIDI](#9-midi)
10. [USB](#10-usb)
11. [Network](#11-network)
12. [Screen, buttons, knobs and LEDs](#12-screen-buttons-knobs-and-leds)
13. [User data (/data)](#13-user-data-data)
14. [Runtime directories (/tmp)](#14-runtime-directories-tmp)
15. [The Launcher (third-party, installed on this unit)](#15-the-launcher-third-party-installed-on-this-unit)
16. [Ways to run your own code](#16-ways-to-run-your-own-code)
17. [What this means for porting s4tools](#17-what-this-means-for-porting-s4tools)
18. [Do not touch without a plan](#18-do-not-touch-without-a-plan)
19. [Open questions](#19-open-questions)
20. [How this map was made](#20-how-this-map-was-made)

---

## 1. Quick facts

| | |
|---|---|
| Computer | Raspberry Pi **Compute Module 4** Rev 1.1, BCM2711, 4 × Cortex-A72 at 1.5 GHz (governor `performance`), ~907 MB RAM, no swap |
| Storage | 8 GB eMMC (`/dev/mmcblk0`) |
| OS | **Buildroot 2025.08.3**, Linux **6.1.77-rt24-v8** (PREEMPT_RT), aarch64, glibc, BusyBox init |
| S-4 OS | `v2.2.0` (`/version`) |
| Hardware version | `1_white` (`/persistent/hardware_version`; the app logs "HW version: 1 (White)") |
| Main program | `/usr/bin/S4`: C++, 9.3 MB, SDL3 + OpenGL ES 3.2, JACK, libpd, CLAP host, Ableton Link |
| Audio | JACK2 at 48 kHz, 256-frame periods × 2, on a TI **TLV320AIC3204** codec |
| Screen | MIPI-DSI panel (ILI9881C driver, "DLC350" overlay), **640 × 960** native mode |
| USB-C | Composite gadget: network (ECM) + mass storage + 10-in/10-out audio (UAC2) + MIDI |
| Network | Wi-Fi (`wlan0`), `eth0`, `usb0`, all on DHCP; mDNS name `buildroot.local`; OpenSSH 10.0 |
| Root login | `root`, password login allowed, key login works (see §2) |

## 2. Getting in

- `ssh root@S4_IP`, with the S-4's address on your network for `S4_IP` (the router's list of devices shows it, and mDNS names it `buildroot.local`, §11). This unit is on Wi-Fi. `sshd` allows root login with a password or a key. On Wi-Fi that is open to anyone on the network who has the password: use a key and turn password login off ([S4-SAFETY.md](S4-SAFETY.md#ssh-and-wi-fi)).
- `/root/.ssh/authorized_keys` is read the normal way. **At every boot, `/persistent/authorized_keys` (if present) is copied over it** (`/etc/init.d/S21init`). `/persistent` survives firmware updates and the root filesystem doesn't (§5), so a key meant to last belongs in `/persistent/authorized_keys`. On this unit the s4tools-pc key is in both places (copied 2026-11-29). Because the boot copy overwrites the rootfs file, add new keys to `/persistent/authorized_keys` too, or they're lost at the next boot.
- `/persistent/hostname`, if present, replaces `/etc/hostname` at boot the same way.
- Tools on the device: BusyBox, `vim`, `htop`, `rsync`, `scp`/`sftp-server`, `wget`, `python3` (3.13), `lua`, `sqlite3`, `gdbserver`, `perf`, `strace`-style `trace`, ALSA utilities, JACK utilities, `gpio*`, `i2c*`, `parted`, `fdisk`, `xxd`, `pv`, `flac`. No compiler: build on a computer and copy the binaries over.
- The device clock starts at 1970-01-01 on every boot: there is no RTC and no NTP client. Timestamps in logs and on files written by the device are not real dates.

## 3. Hardware

| Part | How it shows up | Notes |
|---|---|---|
| Audio codec | `tlv320aic32x4` on I2C bus 1 at `0x18`; ALSA card 1 `audiosensepi` | Reset on GPIO 26. The app sets its mixer with `amixer` (16 commands in the binary: input resistors, Mic PGA, PGA level) |
| Display | DSI `fe700000.dsi`, `ili9881c-dsi`, DRM `card1-DSI-1` 640×960 | Overlay `dlc350-panel`. `S21init` checks the log for "DSI transfer failed" and rebinds the driver up to 4 times (`reset-display`) |
| Backlight | `/sys/class/backlight/rpi_backlight/brightness`, 0–15 | **Inverted:** 0 is full brightness, 15 is off (`standby` writes 15, `wakeup` writes 0) |
| Buttons and encoders | Shift registers on **SPI3** (`/dev/spidev3.0`), latch on **GPIO 27**, GPIO 24 input with pull-up (both held by "s4-panel") | Not Linux input devices: the S-4 app and the Launcher read the SPI bytes themselves |
| Pots/ADC | Code for a **TLA2518** ADC on SPI0 is in the app, but `spi0-2cs` is commented out in `config.txt` | Inferred: not used on this hardware |
| LEDs | **I2C bus 6** (`/dev/i2c-6`) | RGB per button (the factory test checks red, green and blue) |
| DIN/TRS MIDI | UART3 with a MIDI baud-rate fix (`midi-uart3`, `serial-midi-uart3` overlays); ALSA card 0 `SerialMIDI` | |
| USB-C | `dwc2` in OTG mode, gadget controller `fe980000.usb` | Can be switched to xHCI host mode by the Launcher's Audio Routing app (§15) |
| Wi-Fi | Broadcom `brcmfmac` on `mmc1` | Bluetooth is turned off (`disable-bt`) |
| HDMI | vc4 HDMI 0 and 1, both disconnected | The inittab puts a getty on `tty1` (HDMI console) and on the serial console |

Controls, named as in the factory test (`/persistent/diagnostics.log`, all passed on this unit): buttons `project config material granular filter color space play copy clear ctrl track scene mix perform temp mod triangle square hex circle`; knobs `select` and `p1`–`p8`, each of which turns and presses. Inputs and outputs in the test: MIDI, headphone L/R, line L/R, clock, USB.

`config.txt` sets `total_mem=1024`, `arm_64bit=1`, `arm_boost=1`, the KMS driver `vc4-kms-v3d-pi4,noaudio=1`, and `dtoverlay=dwc2,dr_mode=otg`.

## 4. Storage and partitions

| Partition | Size | Label / FS | Mounted at | What's on it |
|---|---|---|---|---|
| `mmcblk0p1` | 32 MB | `PERSISTENT`, vfat, `sync` | `/persistent` | Boot-slot choice (`autoboot.txt`), Wi-Fi (`wpa_supplicant.conf`), `hardware_version`, factory test log. **Survives updates.** |
| `mmcblk0p2` | 64 MB | `BOOT_A`, vfat | not mounted (`/boot_a` is `noauto`) | Kernel `Image`, `bcm2711-rpi-cm4.dtb`, `overlays/`, `config.txt`, `cmdline.txt`, firmware for slot A |
| `mmcblk0p3` | 64 MB | `BOOT_B`, vfat | not mounted (`/boot_b`) | The same for slot B. **This unit boots from B.** |
| `mmcblk0p4` | – | extended partition | – | Holds p5–p8 |
| `mmcblk0p5` | 1 GB | `rootfs`, ext4 | `/` when slot A runs | Root filesystem A |
| `mmcblk0p6` | 1 GB | `rootfs`, ext4 | **`/` now** (rw) | Root filesystem B: 228 MB used |
| `mmcblk0p7` | 1 GB | ext4, `sync` | `/factory` | `factory/samples/`: 8 folders, about 200 MB of factory sounds. Can be refreshed by an update (`factory-samples.bin`) |
| `mmcblk0p8` | 4.1 GB | `S-4`, **FAT32, 32 KiB clusters**, `flush,dirsync` | `/data` | **All user data** (§13). This is the drive a computer sees in USB storage mode |

- `/` is mounted read-write. Anything changed there stays until the next firmware update, which writes and boots the *other* slot (§5).
- `S21init` formats `/data` (FAT32, 512-byte sectors, 64 sectors per cluster) and `/factory` (ext4) if it finds no filesystem on them. It also runs `resize2fs /dev/root` on every boot.
- `factory-reset` rewrites the p8 entry in the MBR to end at sector 15269887, zeroes its first 10 MB and reboots, and `S21init` then makes a fresh FAT32.

## 5. Boot, A/B slots and updates

The Raspberry Pi firmware's **tryboot A/B** scheme:

```
/persistent/autoboot.txt (this unit)
[all]
tryboot_a_b=1
boot_partition=3        <- normal boots: slot B (p3, root on p6)
[tryboot]
boot_partition=2        <- a "tryboot" reboot tries slot A (p2, root on p5)
```

The slot that booted can be read from `/proc/device-tree/chosen/bootloader/partition` (a big-endian u32), and `.../tryboot` says whether this is a trial boot.

**An update** (`S-4-OS-*.zip`, from `/data`, a USB stick, or downloaded; Torso's [S-4 support page](https://torsoelectronics.com/support/s4) links the current zip, on 2026-12-08 `https://downloads.torsoelectronics.com/s-4/images/S-4-OS-latest.zip`):

1. `install-update` writes the *inactive* slot: `boot_a.bin` or `boot_b.bin` to its boot partition and `rootfs.bin` to its root partition, plus `factory-samples.bin` to `/factory/samples` if the zip has it. Each one goes `unzip | decrypt-update | xz -d | dd`. `decrypt-update` is `openssl enc -d -aes-256-cbc -pbkdf2` with the key in `/etc/update.key` (Torso's; not copied here).
2. It reboots with `rebootp '0 tryboot'`, a trial boot of the new slot.
3. On that boot, `verify-update` (called from `S21init`) sees tryboot, and `set-boot-partition a|b` rewrites `autoboot.txt` to make the new slot permanent. Nothing beyond "it booted" is checked yet: the S4-is-running check is commented out. If the new slot fails to boot, a power cycle returns to the old one.
4. Updating to a 1.x image (`check-os-v1`) zeroes the first sector of `/data`.

A trial boot started by hand (`rebootp '0 tryboot'`, to try slot A) goes through the same step 3: if slot A's `verify-update` works like slot B's, slot A becomes the default as soon as its `S21init` runs, before the app and SSH start, even if they then fail (slot A's scripts weren't read).

**Consequence for anything we install:** the root filesystem in use (now p6) is not copied to the new slot. After an OS update the S-4 runs from a fresh image, without the Launcher, without changes to `/etc/init.d` and without `/root/.ssh`. Only `/persistent`, `/data` and `/factory` carry over.

**Recovery mode:** holding **CTRL** at power-on makes `ctrl-button-check` succeed. `S25recovery` then runs `S4-recovery`, which installs `/data/S-4-OS*` if present and otherwise offers USB storage mode in a loop. `S30s4` doesn't start the S-4 app in that case.

## 6. Startup sequence and services

`/etc/inittab` (BusyBox init): mount `/proc`, remount `/` read-write, `mount -a`, set the hostname, run `/etc/init.d/rcS` (every `S??*` in order, output to syslog with the tag `sysinit`), then gettys on the serial console and `tty1`.

| Script | What it does |
|---|---|
| `S01seedrng`, `S01syslogd`, `S02klogd`, `S02sysctl`, `S10mdev` | Buildroot standard. syslogd keeps 2 × 1000 kB in `/var/log/messages` and rotates the old one to `messages.prev` at boot |
| **`S21init`** | Torso's: display check/reset, `verify-update`, hostname and `authorized_keys` from `/persistent`, `resize2fs`, makes `/factory` if missing, `modprobe i2c-dev snd-seq`, writes a default `wpa_supplicant.conf` if missing, **`S4-usb init`** (USB gadget, §10), `alsactl restore` from `/etc/asound.state`, makes `/data` if missing, warns if the cluster size isn't 32 KiB |
| `S25recovery` | Recovery mode when CTRL is held (§5) |
| **`S29jackd`** | `jackd -d alsa -d hw:1 -p 256 -n 2` |
| `S29zaudio-routing` | *Added by the Launcher* (§15): the Audio Routing service |
| **`S30s4`** | Stock: after 1 s, starts `/usr/bin/S4-service` unless CTRL is held. *On this unit the Launcher has replaced it* with a script that starts `/opt/launcher/bin/launcher --boot`. The stock script is saved at `/opt/launcher/S30s4.factory` |
| `S40network` | `ifup -a`: `eth0`, `usb0` and `wlan0` on DHCP (`/etc/network/interfaces`) |
| `S50avahi-daemon`, `S50crond`, `S50sshd` | mDNS, cron (no crontabs), OpenSSH |

**`mdev` hotplug** (`/etc/mdev.conf`):

- A USB stick partition (`sd[a-z][0-9]`) is mounted by `/etc/mdev/mount.sh` at `/mnt/sdXN` (`noatime`, `bfq` scheduler) and linked to `/tmp/S-4/browser/SAMPLES/03_USB_DRIVE`. Then Torso's stick hook runs (§16).
- A new ALSA PCM other than card 0 runs `S4-jack-utils start`, which restarts the `alsa_in`/`alsa_out` bridges on an external "USB Audio" card if there is one, else on the UAC2 gadget.
- USB MIDI devices are only logged.

**Processes on this unit at the time of the survey** (besides kernel threads): `jackd` (125 MB RSS), `alsa_in -j usb-in -d hw:2 -c 10 -q 1` and `alsa_out -j usb-out -d hw:2 -c 10 -q 1` (about 105 MB each), `udhcpc` on `eth0`/`usb0`/`wlan0`, `wpa_supplicant`, `avahi-daemon`, `crond`, `sshd`, `syslogd`, `klogd`, `mdev -df`, the Launcher (`launcher --boot`) and `audio-routing-service`. **The S-4 app itself was not running**: the Launcher's menu was in front, and its log shows the app had been started and then stopped while the Launcher was being installed.

## 7. The S-4 app

### `S4-service` (Python, `/usr/bin/S4-service`)

It supervises the app and switches between the app and the system screens. It:

- kills stray `S4` processes or other `S4-service` instances, and quits if `S4-update` or `factory-reset` is running;
- runs `migrate-filesystem --check` and, if needed, the move from the 1.x layout (an ext4 `/data` holding `usbdisk.img`) to FAT32;
- makes the FIFO **`/tmp/s4_service`** and reads **one command per line** from it. With no command, it (re)starts `S4`.

| Command written to `/tmp/s4_service` | Runs |
|---|---|
| `s4_app` | `S4` (the app) |
| `s4_msd` | `S4-splash msd`: USB storage mode until the computer ejects the drive |
| `s4_update` | `S4-update file`: install `S-4-OS*` from `/data` or a USB stick |
| `s4_download` | `S4-update download`: download the latest OS and install it |
| `s4_standby` | `standby; wakeup`: backlight off, CPU governor `powersave`, wait for a press of the select knob |
| `s4_factory_reset` | `factory-reset -f`: **erases /data** |

Whatever is running is stopped first (SIGINT, then TERM, then KILL). The app most likely sends these commands itself from its menus (inferred). For our tools, it means storage mode or standby can be started over SSH without touching the S-4:

```sh
echo s4_msd > /tmp/s4_service     # only while S4-service is running
```

### `S4` (C++, `/usr/bin/S4`)

Built from Torso's `s4software-custom` tree with their `torsolib` library. It is linked against SDL3 (3.2.16), glad (GLES 3.2; `MESA_GLES_VERSION_OVERRIDE=3.2` is set everywhere), FreeType, JACK, ALSA, libremidi 5.3, libsndfile (WAV, FLAC, Ogg/Vorbis, Opus), libsamplerate, **libpd-multi** (Pure Data), libgpiod 2, libi2c and libdw (stack traces). `S4-splash`, `ctrl-button-check`, `power-button-wait` and `S4-diagnostics` are linked against the same libraries, so they're probably built from the same code base (inferred).

What the strings in the binary show (inferred from strings and source paths, not tested):

- **Modules:** `src/s4/` has Project, SampleBrowser, PluginBrowser, ConfigBrowser, SoundsPackageManager and DiscFileManager; processors DiscProcessor/DiscDspUnit (DISC), TapeProcessor (TAPE), PolyProcessor (POLY), MixProcessor, RingProcessor, UserProcessor (plugins), FollowModulatorProcessor, UserModulatorProcessor and BeatTimeControl; views PerformView, VastView and UserView; save_data with a ProjectMigrater. `torsolib/` has DSP (Granular, ModalResonator, LoopCrossfader, SampleRateConverter, ScaleLibrary, ExternalClockSync, ClapProcessor, PdProcessor), GUI (Screen, Shader, Window, a set of views), peripherals (Gpio, MidiManager, AlsaRawMidiPort) and chips (`ShiftRegister`, `TLA2518`).
- **Project format versions:** `save_data_v0` to `save_data_v14`. Projects saved by v2.2.0 say `"version":"v14"` and older ones are migrated on load. System settings: `settings_v0` to `v4`. The project format itself is in [schema/S4-PROJECT.md](../schema/S4-PROJECT.md).
- **Plugins:** a CLAP host ("Loading CLAP plugin", `clap.plugin-factory`, `.clap`) and Pure Data patches through libpd ("Loading PureData plugin"), packaged as **`.torsoplugin`** with a `metadata.json` (and a `main_plugin_file`), kept in **`/data/PLUGINS`** (browsed as `/tmp/S-4/browser/PLUGINS/USER` in a "PATCH BROWSER"). They run as a USER device in any of the five slots, or as a USER modulator, with 16 params and 8 actions bound by index. A project stores one as `"user": {"plugin_path", "param1"-"param16", "action1"-"action8", "array_data"}`. **They work in experimental mode** (below): a Pd tremolo ran with working knobs on 2026-12-05. The main file must be named after its folder (`X.torsoplugin/X.pd`), and the patch declares its knobs as lists to `_torso_param`. Torso publishes no SDK (`github.com/torsoelectronics/torso` is a 404). The format, the hidden devices (MODES, BLEND) and a test kit: [device/user-plugins](../device/user-plugins/README.md).
- **Sound packs:** `*.torsosounds.zip` placed in `/data` or `/data/SOUNDS` are unpacked into `/data/SOUNDS` by `install-sounds` after storage mode. A pack has a `metadata.json` with `creator`, `description` and `cover`.
- **Ableton Link** (`ableton::link`, the multicast address 224.76.78.75 in the strings): the S-4 can share tempo over Wi-Fi/LAN (inferred; not tried).
- **Flags in the log:** "DRUM MACHINE MODE OFF" and "EXPERIMENTAL MODE OFF". At every start the app checks for the files **`/data/__torso_drum_machine_mode__`** and **`/data/__torso_experimental_mode__`** (traced with a kprobe, 2026-12-05). An empty `__torso_experimental_mode__` makes the log say "EXPERIMENTAL MODE ON" and adds USER to every device slot, MODES to FILTER, BLEND to the modulators and a MIDI trigger to RANDOM, all working (2026-12-05; on since then). **Drum machine mode** (tried 2026-12-07) needs only that file: nothing on the system partition changes. On OS 2.2.0 it does nothing you can see. The log says "DRUM MACHINE MODE ON" and the app tries to load `/usr/share/torso/assets/projects/drum_machine/DEFAULT_PROJECT.s4develop/project.json`. The release build can't read that file's `"version": "develop"` ("Failed to deserialize from JSON: no_matching_variant_type"), so it starts the usual new project. Projects still load from the browser, and plugins get nothing extra: probes in every slot saw no MIDI clock, no MIDI and nothing on `adc~ 3`-`8`, stopped or playing, only `_playhead`. The project shows what Torso is building: **a drum machine made of plugins that aren't released.**
  - On every track, MATERIAL is USER `SEQUENCER/STEPS` (knobs 3-6 at 16, 2, 60 and 100, and 13-15 at 0.5, 0.25 and 0.6).
  - GRANULAR is a drum voice: `SYNTH/KICK`, `SNARE`, `HAT2` and `PULSAR` on tracks 1-4.
  - FILTER is `FX/AMP` on tracks 1-3, and BYPASS on track 4.
  - The other slots and the modulators are left at their defaults.

  None of those plugins is on the unit (the root filesystem was searched).

  Their paths, `/tmp/S-4/browser/PLUGINS/USER/<FOLDER>/<NAME>.torsoplugin`, are folders inside `/data/PLUGINS`, and **plugins in such subfolders load**. The test copied the project with its version changed to `v14` as a test project, and put silent probe plugins at those six paths. The project then loaded as an ordinary one, with every probe in its slot and receiving its stored knob values. The probes and that project were deleted after the test, and every other project's files were checked unchanged. Whether the PATCH BROWSER lists plugins in subfolders isn't checked. The app's "temp mode" ("Cannot load project while in temp mode") wasn't reached, because the default project never loaded. Its temporary folder is `/data/PROJECTS/.tmp`, which every start clears and makes again.
- **The project at boot:** in normal mode the app opens no project file at start (its log reads only `/data/settings.json`). It builds a new, unsaved project in code. That drum machine project is the only one it opens by itself, and there is no setting for a last-used project. Nothing outside the panel loads a project: the buttons and encoders are read by the app straight from SPI (§12), and over MIDI it takes only transport, REC, mute and monitor notes (`js/ccmap.js`). The panel can be faked, though. [device/panel-shim](../device/panel-shim/README.md) is preloaded into the app; it presses its buttons and reads its screen. On 2026-12-06 it loaded projects through the app's own project browser, and plugins through its PATCH BROWSER, over SSH.
- **Runtime tuning pipes:** each `PipeVar` makes a FIFO under `/tmp/torso/pipes/<Module>/<NAME>` (world-writable). The log strings ("Got new value from pipe '{}'") say that writing a value changes that constant while the app runs. On this unit: DiscDevice and DiscDspUnit streaming chunk sizes and thread sleeps, ExternalClockSync PID gains and thresholds, LoopCrossfader/TapeProcessor/SoundFileWindow crossfades, `Project/AUTO_SAVE_SCENE`, SampleBrowser and WaveformChunkLoader budgets, and `System/UPDATE_INTERVAL_MS`. Their defaults aren't known, so don't write to them blindly.
- **Logs:** to syslog via `S4-service` (tag `S4-service[pid]`), plus `/tmp/torso/<boot-time>/` per run (`/tmp/torso/latest` links to the newest). `/data/system_log.tar` (`torso.log`, `messages`, `messages.prev`) is probably written when debug mode is on (inferred: `debug_mode` is a setting).
- **Assets:** `/usr/share/torso/assets/` holds GLSL shaders (one per kind of view: `waveform`, `vast_reverb`, `vast_delay`, `perform`, `scene`, `moire`, `vu_meter_cursor`, a `user` shader pair for plugins…), `images/sounds_cover.png` and the default project. The font is `/usr/share/fonts/Torso-Display-Light.ttf`.
- **Debugging:** `S4-debug start [binary]` runs the app under `gdbserver localhost:3000`.

`/usr/bin/migrate_legacy_project.py` (39 kB) converts 1.x projects (not read in detail).

## 8. Audio

```
            TLV320AIC3204 (ALSA hw:1) ── jackd -d alsa -d hw:1 -p 256 -n 2  (48 kHz)
                                              │  system:capture_1..2 / system:playback_1..2
USB host ⇄ UAC2 gadget (ALSA hw:2, 10ch, 16-bit, 48 kHz)
            ├─ alsa_in  -j usb-in  -c 10 -q 1   → usb-in:capture_1..10
            └─ alsa_out -j usb-out -c 10 -q 1   → usb-out:playback_1..10
S4 app JACK clients: clock, track1..4 (in_3/in_4, out_1/out_2), mix (in_1..14, out_1..10)
```

- A JACK period is 256 frames, 5.3 ms at 48 kHz, with 2 periods.
- `alsa_in`/`alsa_out` are JACK's resampling bridges (`-q 1`: low quality, low CPU), so USB audio is resampled to follow the host's clock.
- The JACK graph with the app running (`jack_lsp -c`, 2026-11-29):

  | From | To |
  |---|---|
  | `system:capture_2` / `capture_1` (the line input, crossed) | `in_1` / `in_2` of every track and of `mix` |
  | `usb-in:capture_1..8` in pairs | `track1..4:in_3/in_4` (USB audio into each track) |
  | `usb-in:capture_9/10` | `mix:in_11/12` |
  | `clock:out_1/2` | `in_5/in_6` of every track, `mix:in_13/14` |
  | `trackN:out_1/2` | `mix:in_3..10` (track 1 on 3/4 … track 4 on 9/10) |
  | `mix:out_1..10` | `usb-out:playback_1..10` |
  | `mix:out_1` / `out_2` | `system:playback_2` / `playback_1` (the main output, crossed like the input) |

  So a JACK program on the device can record each track's stereo output (`trackN:out_*`) or the mix (`mix:out_*`), with no USB involved. The channel meanings measured from the computer's side are in [VERIFY.md](../VERIFY.md) (main out on 9/10).

  The Launcher's Audio Routing app (§15) can change the `usb-out` and `usb-in` rows. Its service only closes its JACK client when it stops, so the connections it made stay after it stops or its app is removed, until the S-4 restarts.
- **Priorities** (2026-12-25): `jackd`'s audio thread has `SCHED_FIFO` 10, and the app's (`jack_track1`-`4`, `jack_mix`, `jack_clock`) have 5. Above them the app runs its `UI` thread (`SCHED_RR` 99) and `DiscStream1`-`4` (40). Anything else that runs above 5 for a few ms takes a CPU from the audio: MIDI feedback up to 1.3.0 did (§9), and with a project at about 65% JACK load the audio dropped out.
- `/etc/asound.conf` makes card 1 (the codec) ALSA's default. Mixer state is restored from `/etc/asound.state` at boot.
- ALSA cards: 0 SerialMIDI, 1 codec, 2 UAC2 gadget, 3 USB MIDI gadget. The order matters: `jackd` is hard-wired to `hw:1`, and a USB audio interface plugged into the S-4 at power-on can take card 0 and push the codec to card 2. That's why the Audio Routing app pins USB interfaces to cards 4 and up.

## 9. MIDI

| ALSA | Port | What |
|---|---|---|
| `hw:0,0,0`, seq client 16 | `Serial MIDI 0-0` | The S-4's MIDI jacks (UART3) |
| `hw:3,0`, seq client 28 | `f_midi` | USB MIDI to the computer (the "S-4 MIDI" gadget function) |
| seq client 14 | `Midi Through` | Kernel loopback, not used by the app |

The app opens **raw MIDI** ports by name (libremidi; the log says "Opening MIDI input: Serial MIDI 0-0", "f_midi").

**Tested 2026-11-29, with the app running:**

- **Only those two ports.** It finds them by running `amidi -l | awk '$0 ~ /NAME$/ { print $2 }'` and opens the raw devices exclusively (`/dev/snd/midiC0D0`, `midiC3D0`), so no second program can open them. A virtual port (`modprobe snd-virmidi`) appeared as `hw:4,0`. The app did not open it, either while running or after a restart (`echo s4_app > /tmp/s4_service`). A libremidi seq observer (`libremidi-observe`, client 129) runs, but it doesn't add ports.
- **No CC out for knob turns.** About 1000 knob turns on several pages added nothing to the jacks' transmit counter beyond MIDI clock while playing (48 bytes/s at 120 BPM, `sync_out_enabled`). The counter is `Tx bytes` in `/proc/asound/card0/midi0`. USB MIDI (`card3`) sent 0 bytes, but no computer was attached, so USB is untested.
- **A MIDI bridge works (tested 2026-11-29).**
  - `/bin` is its own directory and comes before `/usr/bin` in the app's PATH, so a script at `/bin/amidi` shadows the real `/usr/bin/amidi`. No system file is replaced.
  - With `modprobe snd-virmidi midi_devs=2`, the script makes `amidi -l` report the first virtual port (`hw:4,0`) as `f_midi`. When the card isn't loaded it passes straight through, so after a reboot the app opens the real port again.
  - After `echo s4_app > /tmp/s4_service`, the app opened `/dev/snd/midiC4D0` as "f_midi".
  - Routing in the kernel sequencer:
    - `aconnect 28:0 32:0` and `32:0 28:0` pass the real USB MIDI through.
    - `aconnect 33:0 32:0` and `32:0 33:0` give a second virtual port (`/dev/snd/midiC4D1`) to our own program.
  - Result: a MIDI Start written to `midiC4D1` started the S-4. Its clock and Start came back on `midiC4D1`, and a Stop stopped it.
  - The same trick would work for `Serial MIDI 0-0`.
  - The module and the routing last until a reboot; `/bin/amidi` stays until deleted.
  - An `LD_PRELOAD` shim on `/usr/bin/S4` would be the other way in.
  - **Any local process can send MIDI to the app** (2026-12-05): with the bridge running, the app reads `VirMIDI 4-0` (sequencer client 32:0) as its USB MIDI, so an ALSA sequencer event sent straight to 32:0 reaches the app as if it came from the computer, without touching the bridge. [device/thresh](../device/thresh/README.md) does this with ctypes on `libasound`.
- **Built on this:** MIDI feedback ([device/midi-bridge](../device/midi-bridge/README.md)), a service that starts at boot (`S29midi-bridge`, before the app). It bridges both ports and sends each CC that comes in on one real port out of the other as well, so a TRS controller and s4tools see each other's changes.
  - It answers s4tools with its state and arms threshold REC on the S-4: [Talking to s4tools](../device/midi-bridge/README.md#talking-to-s4tools-channel-14). That came with 1.1.0 (2026-12-08). 1.2.0 (2026-12-09) also had audio routing for the USB channels (§8), removed in 1.3.0: the Launcher's Audio Routing app (§15) does that.
  - 1.3.1 (2026-12-25) leaves the CPUs to the audio ([The audio comes first](../device/midi-bridge/README.md#the-audio-comes-first)). It runs on this unit since then, in place of 1.0.2. Arming threshold REC is untested there.
  - **The app's own MIDI clock goes in whole audio periods** (traced 2026-12-25 at 120 BPM): its `UI` thread writes each clock to both ports 21.3 ms after the last, or 16.0 ms about every eleventh time, where an even clock has 20.8 ms. The way through a virtual port adds about 2.5 ms, up to 4.5 ms at 65% JACK load: a kernel worker at normal priority hands each message on.
  - Installed on this unit 2026-11-29. After a reboot the app opens `midiC4D0` (USB) and `midiC4D1` (TRS).
  - App → bridge → TRS jack measured: Start, then clock at 48 bytes/s.
  - Tested end to end 2026-11-30 with s4tools on USB and an E-16 on TRS: each side follows the other's CCs. The E-16 uses running status, and the bridge sends whole messages.
- **Reading the S-4's own knob values from memory (tested 2026-11-30).** As root, `/proc/<pid>/mem` of `S4` can be read while it runs, with no stop and no side effects.
  - Track 1's mixer level was found by setting it with CCs (+6, −100, 1.044 dB) and searching anonymous rw memory for float32 values. 169 hits came down to 2, in about 20 s per full search.
  - One address is a parameter object: float32 value in dB, then float32 knob position 0–1. That's finer than 127 steps.
  - Polled every 20 ms while the level knob was turned on the S-4, it followed the knob live (157 changes in 14 s).
  - **Parameter objects (OS 2.2.0).** Every parameter is a 0x208-byte object starting with the type pointer `S4 base + 0x8b5408`, where the base is the start of `/usr/bin/S4` in `/proc/<pid>/maps`. Fields:

    | Offset | Field |
    |---|---|
    | +0x140 | the value, float32, in the units of `project.json` |
    | +0x148 | the `project.json` key, as a `std::string` {ptr, len, inline buffer} (e.g. `level1`, `cutoff`, `delay_wet`) |
    | +0x168 | the display name, also a `std::string` (e.g. `att curve`) |
    | +0x188 | the mode it is in, a uint32: an index into its modes (2027-01-02) |
    | +0x198 | a pointer to its modes, 200 bytes each. Each starts with the lowest and the highest value it can have now, two float32, with its step at +0xc and its name at +0x70, a `std::string` (START and LENGTH: `free`, then `8/1` to `1/64`, steps in beats; LENGTH's highest value is what START leaves of the sample). On the screen, values in beats are bars:beats from 0:0, rounded to sixteenths, with those as a third number unless it is 0 (from the program's code, 2027-01-02). DISC OFFSET's go as far as the sample is long: ±0.5 with samples of 0.5 s, ±8 with samples of 8 s (2026-12-26) |

    A scan for that pointer finds 1136 objects with 89 distinct keys in about 10 s. That covers every device on all four tracks (all material types are created, not just the one in use), all four modulator types for every slot, the mixer (`level1-4`, `cutoff1-4`, `pan1-4`, `compress_amount`, `main`) and Perform (`chance`, `rule`).
  - **Which track:**
    - A device's parameters sit inline after the device's own type pointer: DISC `+0x4a7410`, TAPE `+0x8ca908`, POLY `+0x8c9060`, MOSAIC `+0x8c7ef8`, RING `+0x8c9c28`, DEFORM `+0x8c5d60`, VAST `+0x8cbb68`, sends `+0x8cafa0`.
    - POLY, MOSAIC, RING, DEFORM, the resonator, the sends and most TAPEs are in the heap in track order.
    - VAST and one TAPE are in separate mmapped blocks, but each is pointed to from inside its track's heap block. The device can sit 16 bytes from the start of its block, with nothing readable before it. Because of that, one look in five (54 of 274) left a TAPE or a VAST out until MIDI feedback was fixed on 2026-12-26.
    - The four DISCs (mmapped) have no pointer to their marker. By address they seem to be allocated top-down like VAST (track 1 highest): unconfirmed. `s4mem.py` goes by pointers near them instead, and that gave each its right track in the runs tried on 2026-12-26 (OFFSET set by CC on each track, and read back).
  - **Which material a track has loaded** (`track.material.selected` in `project.json`: 0 DISC, 1 TAPE, 2 POLY, 3 USER, 4 BYPASS) is in memory three times (2026-12-26, by switching T1-T4 by hand through four project loads and searching the 1 GB for what followed):
    - **The track's material slot**, an object of 0x50a0 bytes in the track's part of the heap: type pointers `+0x8b5b80` at its start and `+0x8b5b00` at 0x30, the uint32 at 0x28. It stays where it is for as long as the app runs, and changes about 35 ms after CTRL is let go. `s4mem.find_materials()` finds it, and MIDI feedback (the bridge) uses it to send only the loaded material's values. There are exactly four objects of this type.
    - **The type menu's choice**, right after it: type pointer `+0x8b7b60`, the uint32 at 0x28, the key `"material"` at 0x30. It follows the highlighted row while CTRL is held, before anything is picked.
    - **The open project's data:** a uint32 followed by the uint32 1, then DISC's SPEED, TEMPO, START and LENGTH as `project.json` has them (value, then mode as a `std::string`). The four tracks are 0x3F00 apart, and each scene has its own four. A project load puts them somewhere else, from the second load of a run on outside the heap. Up to 1.3.0, MIDI feedback read this one, found by the mode `"octaves"` and a SPEED of 0: with another SPEED or scale it found nothing, and after two loads it went on reading what the app had left behind.
  - **Screen copies:** the GUI keeps its own objects (type `+0x8d72a0`, 2017 of them, with the displayed text and screen coordinates). These are not the parameters.
  - The probe scripts are in [device/memprobe](../device/memprobe). `refs.py` (who points at what) takes about 5 min, so it is for working out the layout only, not for use at run time.
- **Watching the app:**
  - The `/proc/asound/cardN/midi0` byte counters.
  - Per-knob events in `torso.log` (`ModMappingState: …, KnobTurned`, `Button pressed: playButton`).
  - `perf` is on the device. Ftrace is mounted at `/sys/kernel/tracing`, with `raw_syscalls` only and no per-syscall events.

**Settings:** the app-wide MIDI settings are in `/data/settings.json` (§13); per-track channels and CC behaviour are in the project. The CC map is in [schema/S4-CC.md](../schema/S4-CC.md).

## 10. USB

`S4-usb init` builds one configfs gadget, `/sys/kernel/config/usb_gadget/S4`, with VID:PID **1d6b:0104** (Linux Foundation "Multifunction Composite Gadget"), bcdDevice 1.0.0, USB 2, manufacturer "Torso Electronics", product "S-4", and the serial `fedcba9876543220` (the same on every unit, inferred from the script). Its functions:

| Function | Settings | Linux side |
|---|---|---|
| `ecm.usb0` | Host MAC `48:6f:73:74:50:43` ("HostPC"), device MAC `42:61:64:55:53:42` ("BadUSB") | `usb0`, which runs a **DHCP client**: the computer has to offer DHCP (e.g. Windows ICS or a static setup) for the S-4 to get an address. It had none during the survey |
| `mass_storage.usb0` | `stall=1`; `lun.0/file` empty until storage mode starts | `msd`: unmounts `/data`, sets `lun.0/file=/dev/mmcblk0p8`, waits until it's ejected or the cable is pulled, empties the file, remounts `/data`, runs `install-sounds` |
| `uac2.usb0` | 48 kHz both ways, 10 channels each way (`chmask 1023`), 16-bit | ALSA card 2, bridged into JACK (§8) |
| `midi.usb0` | 1 in, 1 out, id "S-4 MIDI" | ALSA card 3 `f_midi` |

- `check-usb` reads `/sys/class/udc/fe980000.usb/state` ("not attached" while no cable is in).
- During storage mode `/data` isn't mounted on the S-4: the computer has the whole FAT32 partition.
- **`msd` doesn't check its unmount.** It runs `umount /data` and goes on to `S4-usb msd-start` whatever the result. If anything is mounted under `/data` (a bind mount, say), the unmount fails and the computer gets the partition while the S-4 still has it mounted: two writers on one FAT32 drive. Unmount everything under `/data` before storage mode.
- `format-usb-drive <dev>` formats a USB stick plugged into the S-4 as one FAT32 partition.

## 11. Network

- Interfaces (`/etc/network/interfaces`): `lo`, plus `eth0`, `usb0` and `wlan0` all on DHCP. Only `wlan0` was up, with an address and DNS from the router's DHCP.
- Wi-Fi: `wpa_supplicant -i wlan0 -c /persistent/wpa_supplicant.conf`. If the file is missing, `S21init` writes a default one. The Launcher's Wireless Setup adds networks to it with `priority=100`.
- mDNS: `avahi-daemon` announces `buildroot.local`. Every S-4 has the same hostname unless `/persistent/hostname` sets one.
- `sshd`: `PermitRootLogin yes`, `AuthorizedKeysFile .ssh/authorized_keys`, SFTP available. Host keys are made on the device by `ssh-keygen -A` in `S50sshd` (dated the first boot of this slot), so each unit has its own. They live on the rootfs, so **they change after an OS update**, and `ssh` will warn about a changed host key the first time after one.
- Ableton Link (UDP multicast) in the app, see §7.
- No other servers were seen, but the survey didn't get a clean list of listening ports: BusyBox `netstat -tulpn` printed nothing.

## 12. Screen, buttons, knobs and LEDs

- **Drawing:** DRM/KMS on `/dev/dri/card1` (the app's strings name `/dev/dri/card0`, probably as a starting point). The S-4 app goes through SDL3 + GLES 3.2. The Launcher draws with plain `libdrm` and FreeType (no GL), so a native app needs neither SDL nor Mesa. Only one program can hold DRM master at a time: the Launcher's stop logic waits for `S4` to release the display.
- **Panel (buttons and encoders):** bytes read over `spidev3.0` from shift registers, with GPIO 27 as the latch. From the Launcher's symbols: `s4::Panel::readPanel`, `decode`, `kButtonBits`, `transitionsPerDetent` (the encoders are quadrature, read through the shift registers), `poll`/`push` for an event queue.
- **How the app reads it (measured 2026-12-06, through [device/panel-shim](../device/panel-shim/README.md)):** 6 bytes by `ioctl(SPI_IOC_MESSAGE)`, about 1,700 times a second. They read `df ff fb ff ff 9f` at rest, and a pressed button reads 0. An encoder's phase bits rest wherever the knob was left, so the resting bytes change once a knob is turned by hand. All 21 buttons and all nine encoders (phases and presses) are mapped; the tables are in that README. SELECT is byte 4: press on bit 5, quadrature on bits 7 and 6. The app moves a list one item per whole quadrature cycle, and a parameter about 0.6% of its range. The app logs CTRL only as a long press, and the shape buttons not at all.
- **Screenshots:** the app draws 640 × 960 (the screen turned a quarter) through SDL3 and GLES. Wrapping `SDL_GL_SwapWindow` and reading the back buffer with `glReadPixels` before the swap gives an exact copy of the screen (panel-shim), with no xruns seen. The browsers' lists use a fixed-width font drawn the same way every time, so their names can be read back by matching glyph templates (panel-shim's `glyphs.py`).
- **LEDs:** on `/dev/i2c-6`, RGB per button (`s4::Panel::setLed(Button, r, g, b)`, `flushLeds`, `ledsOff`). **Measured 2026-12-06** by watching the app's own writes through the shim, with nothing sent to the bus: two LED chips, at **0x30 and 0x33**, 18 RGB channels each. Register 0x00 is written 0x23. LED n is registers 1 + 6n to 6 + 6n: red, green and blue as 16-bit values, low byte first. A write to 0x6D latches them, and 0x6E-0x70 are written 0xff. The app shows a dim white (about 0x42f, 0x41f, 0x42f) for off and a bright one (about 0x5fa, 0x562, 0x5fa) for on. 0x30 drives SPACE, COLOR, FILTER, GRANULAR, MATERIAL, TEMP, CTRL, PROJECT and CONFIG (LEDs 3-11); 0x33 drives PERFORM, MIX, SCENE, TRACK, CLEAR, COPY, PLAY, the four shapes and MOD (LEDs 0-11). The shape buttons' LEDs follow their panel bits (triangle, hexagon, circle, square), not their places. While the S-4 plays, the PLAY LED pulses with the beat. The full map is in the panel-shim README.
- **Backlight:** `/sys/class/backlight/rpi_backlight/brightness`, 0 (bright) to 15 (off). The app's own brightness setting (`display_brightness` in settings.json, 10 on this unit) is separate.

The Launcher already has a working panel driver (`s4::Panel`) and screen code (`s4::Screen`). Its source isn't on this computer; if it can be found, it is the quickest starting point for native on-device apps.

## 13. User data (`/data`)

FAT32, `/dev/mmcblk0p8`, the same tree a computer sees in USB storage mode:

```
/data
├── settings.json                   system settings, {"version":"v4","data":{...}}
├── system_log.tar                  torso.log + syslog (debug)
├── PROJECTS/
│   ├── .file_counter               next number for "PROJECT_N" (15 here)
│   ├── .tmp/disc_recording/        DISC recordings in progress
│   └── <NAME>.s4project/
│       ├── project.json            {"version":"v14","data":{...}}, see schema/S4-PROJECT.md
│       ├── discs/                  scene<S>_track<T>.wav
│       ├── tapes/
│       └── granular_buffers/
├── SAMPLES/                        "02_USER" in the sample browser
│   ├── RECORDINGS/                 S4_MainOut_<N>.wav, .file_counter, peaks/
│   └── BOUNCES/<PROJECT>/
├── SOUNDS/                         sound packs (from *.torsosounds.zip)         (not present on this unit)
├── PLUGINS/                        .torsoplugin packages                          (made by the app; the s4tools plugins since 2026-12-05)
└── S-4-OS*.zip                     an update waiting to be installed           (only when one is copied there)
```

On this unit: 31 projects (2.2 GB), 1.2 GB of samples, 344 WAV files. Folders a computer leaves behind (`.Spotlight-V100`, `System Volume Information`, `LOST.DIR`) don't seem to bother the S-4.

`settings.json` on this unit:

```json
{"version":"v4","data":{"display_brightness":10,"midi_settings":{"cc_control_enabled":true,"sync_in_enabled":true,"sync_out_enabled":true,"start_stop_enabled":true,"program_change_enabled":true},"debug_mode":false,"main_level":0,"theme":0,"led_backlight":true}}
```

`main_level` lives here, not in the project, which is why MAIN can't be read from a project.json.

`/factory/samples` ("01_FACTORY"): `01_MELODIC`, `02_HARMONIC`, `03_RHYTHMIC`, `04_NOTES & PADS`, `05_SHORTS`, `06_EFFECTS`, `07_FIELD RECORDINGS`, `08_TOOLBOX`, owned by uid 501 and with macOS `._*` files, so they were packed on a Mac.

## 14. Runtime directories (`/tmp`)

`/tmp` is RAM (tmpfs) and is cleared at every boot.

| Path | What |
|---|---|
| `/tmp/s4_service` | `S4-service`'s command FIFO (§7) |
| `/tmp/S-4/browser/SAMPLES/` | `01_FACTORY → /factory/samples`, `02_USER → /data/SAMPLES`, `03_USB_DRIVE → /mnt/sdXN` (while a stick is in). Project files store sample paths in this tree (`library_sample_path`) |
| `/tmp/S-4/browser/PLUGINS/USER` | → `/data/PLUGINS` |
| `/tmp/torso/pipes/<Module>/<NAME>` | Runtime tuning FIFOs (§7) |
| `/tmp/torso/<date_time>/`, `latest` | Per-run log folders |
| `/tmp/audio-routing.*`, `/tmp/launcher-*` | The Launcher's state |

## 15. The Launcher (third-party, installed on this unit)

**Not part of the stock S-4.** It is third-party: [its project](https://github.com/desolationjones/s4launcher) explains installing it, and s4tools doesn't support it or take responsibility for it. Launcher v1.0.0 was installed on this unit during this session's boot; its install log shows it.

- **Files:** `/opt/launcher/` holds `bin/launcher` (C++, libdrm + FreeType, drives the screen and panel itself), `bin/launcher-pkg` (a shell package manager), `launcher.conf` (`default=factory`, `timeout=5`, `order=…`), `apps/<id>/`, `data/<id>/`, `log/`, `uninstall.sh` and `S30s4.factory`.
- **Boot:** its own `/etc/init.d/S30s4` starts `launcher --boot` instead of `S4-service`. That shows a menu, and after the timeout it starts the default app ("factory", which runs the stock `S4-service` command). Holding CTRL at power-on still skips everything, as stock.
- **Apps on this unit:** `factory` (the stock S-4 app, built in and can't be removed), `terminal` (a root shell on the screen, needs a USB keyboard; hold CIRCLE to quit), `wifi-setup` (join Wi-Fi with an on-screen or USB keyboard, through `wifi.sh`), and `audio-routing` (routes S-4 signals to USB channels through `routing.conf`, with a service `S29zaudio-routing`). In the Launcher's source (1.4.2), that service runs `audio-routing-service` with its pid in `/var/run/audio-routing.pid`. Stopping the service or removing the app leaves the connections it made until the S-4 restarts (§8).
- **App format:** a folder with an `app.sh` whose header block lists `id`, `name`, `version`, `description`, `exec`, `stop`, `mode` (`foreground`/`background`), `requires`, `services` and `uninstall`, between `# === LAUNCHER APP ===` and `# === END ===`. `launcher-pkg install` takes a folder, a single-file `.sh` installer or a `.tar.gz`. Its comment points to a `docs/app-format.md` that isn't on the device.
- **The USB "click fix":** `audio-routing/usbmode.sh set xhci` switches the USB-C port to **xHCI host mode** by editing `config.txt` on the booted boot partition (`otg_mode=1`, the `dwc2` line commented out; a backup is kept as `config.txt.audio-routing.bak`). In that mode an audio interface plugged into the S-4 plays without clicks, but **the S-4 is no longer a USB device: no USB audio, MIDI, network or storage to a computer**. `/usr/bin/msd` is then replaced by a wrapper that reboots into gadget mode for one storage session. On this unit the port is in normal gadget mode (`/sys/class/udc/fe980000.usb` exists).
- **Removing it:** `/opt/launcher/uninstall.sh` puts the stock `S30s4` back, and `--purge` also removes the apps and `/opt/launcher`.

Since it lives on the root filesystem, the next OS update removes it (§5).

## 16. Ways to run your own code

| Way | How | Runs as | Survives an OS update | Notes |
|---|---|---|---|---|
| **SSH** | `scp` an aarch64 binary over and run it | root | No (unless kept in `/data` or `/persistent`) | Simplest for development. Stop the S-4 app first if you need the screen or panel |
| **USB stick hook** | A script on a USB stick, which the stock S-4 runs as root when the stick goes in. How isn't described here | root | Yes: it is stock behaviour, so it works on any S-4 | **Anyone with a stick gets root**: worth remembering in public places |
| **Launcher app** | A package for `launcher-pkg` (§15) | root | No | Gives a menu entry and start/stop handling |
| **Plugins inside the app** | A `.torsoplugin` (CLAP `.clap` or a Pd patch + `metadata.json`) in `/data/PLUGINS` | inside `S4`'s audio engine | Yes (`/data`) | The only way to add DSP to the S-4's own tracks. Needs experimental mode; the format: [device/user-plugins](../device/user-plugins/README.md) |
| **JACK client in Python** | ctypes on `/usr/lib/libjack.so.0` (and `libasound.so.2` for MIDI) | root | No (unless kept in `/data`) | No compiler needed. Measured 2026-12-05: a 2-input level meter took 447 µs per 5.3 ms period on average, 2.0 ms at most, with no xruns ([device/thresh](../device/thresh/README.md)). Fine for tests; it runs inside the S-4's audio cycle |
| **`S4-service` FIFO** | `echo <cmd> > /tmp/s4_service` | – | – | Storage mode, standby, update, restart the app (§7) |
| **Preloaded into the app** | Restart `S4-service` with a PATH whose `S4` is a wrapper that sets `LD_PRELOAD` ([device/panel-shim](../device/panel-shim/README.md)) | inside `S4` | No (`/tmp`; gone at reboot) | Sees the app's panel reads, its LED writes and its frames. Used to press buttons, read the LEDs and take screenshots. Restarting the app loses an unsaved project |
| **init.d script** | Add `/etc/init.d/S??name` | root at boot | No | What the Launcher does |

For building: aarch64, glibc (Buildroot 2025.08), C++ with libstdc++. Shared libraries already on the device include libdrm, Mesa GBM/EGL/GLES, SDL3, FreeType, JACK2, ALSA, libremidi, libsndfile, libsamplerate, libopus, FLAC, Vorbis, libgpiod v2, libi2c, zlib, OpenSSL 3, Python 3.13 and Lua. Either link against these exactly (a Buildroot 2025.08 aarch64 toolchain) or build statically.

## 17. What this means for porting s4tools

s4tools today does everything from the computer's side of the USB cable: Web MIDI to `f_midi`, Chrome's view of the UAC2 audio (only the main-out pair), and the File System Access API on the storage-mode drive. A native port has more options:

| s4tools feature | Today (browser) | Native, on the computer | Native, on the S-4 (or over its network) |
|---|---|---|---|
| **Live** (play the S-4 with CCs) | Web MIDI | Any MIDI API to "S-4 MIDI". Nothing changes on the S-4 side | An on-device app can't easily inject MIDI into the app: it opens the raw ports itself (§9). Open question |
| **Record** | Main-out pair only | **All 10 UAC2 channels** at 48 kHz/16-bit through WASAPI/CoreAudio/ALSA | On the S-4 the same signals are JACK ports (`mix:out_*`) and could be recorded to `/data` with no USB at all (would need checking that it doesn't upset the app's timing) |
| **Build → write project** | Storage mode + File System Access | Storage mode as now, or **SFTP to `/data/PROJECTS` over Wi-Fi or `usb0`**, with no storage mode, while the app keeps running | Same, locally. The app should be on another project or restarted (`echo s4_app > /tmp/s4_service`) to read the change (inferred) |
| **Open projects from the S-4** | Storage mode | SFTP read of `/data/PROJECTS/*.s4project` | – |
| **s4doctor** (ghost clips) | Python on the mounted drive | The same over SFTP, or `python3` on the S-4 itself (3.13 is installed) | |
| **Storage mode on demand** | Press on the S-4 | `ssh … 'echo s4_msd > /tmp/s4_service'` | |
| **Hardware preview** | MIDI + USB audio | The same | – |
| **Measurements / calibration** | Recorded from USB | The same, or read straight from `project.json` and the app's log | `/tmp/torso/latest` and syslog show the app's own view (e.g. "Resetting length to: 96000 frames = 4 beats") |
| **Learn / control maps** | Browser | A native MIDI router, or one on the S-4 (§19) | |

Things to keep in mind whatever the port does:

- **The project format is the contract.** It is at v14 in OS 2.2.0, and the app migrates older versions on load. A new OS can raise the version, so check `"version"` before writing.
- **FAT32 rules on `/data`:** case-insensitive names, no `:` or `\` in names, 4 GB file limit. The S-4 writes `flush,dirsync`, so files written over SFTP should be `sync`ed before the app is pointed at them.
- **Paths inside projects** use the browser tree (`/tmp/S-4/browser/SAMPLES/01_FACTORY|02_USER|03_USB_DRIVE/…`) or `/data/SAMPLES/…`, not paths on the computer.
- **USB audio is resampled** (alsa_in/out `-q 1`) and is 16-bit: fine for monitoring, and worth knowing for measurements.

## 18. Do not touch without a plan

- **`/persistent/autoboot.txt`, the boot partitions p2/p3 and their `config.txt`:** a mistake can leave the S-4 unable to boot. A broken trial boot falls back after a power cycle, but a broken *default* slot needs a reflash.
- **`factory-reset`, `echo s4_factory_reset > /tmp/s4_service`, `migrate-filesystem --test`:** they erase `/data`.
- **`/etc/update.key`:** Torso's key for decrypting updates. Don't publish it. The full-disk backup (`device/backup`) copies it with the root filesystem, so keep backups private ([S4-SAFETY.md](S4-SAFETY.md#backups)).
- **`/tmp/torso/pipes/*`:** they change the running app's internals, with no known defaults.
- **Writing to `/data` while the computer has it in storage mode:** two writers on one FAT32 filesystem will corrupt it.
- **I2C/SPI probing** (`i2cdetect`, raw `spidev` writes) while the app runs: it shares those buses.
- **xHCI mode:** it removes the S-4's own USB functions until it's switched back (§15).

## 19. Open questions

1. **Plugin format:** answered for Pd patches (2026-12-05, [device/user-plugins](../device/user-plugins/README.md)), including actions, stereo values, MIDI in, `_playhead` and a plugin's own `.glsl` picture. Since answered: a USER modulator outputs its patch's `dac~`, and no clock reaches a patch. **CLAP plugins run, but OS 2.2.0 never connects their knobs** (every parameter arrives as 0, no transport, no MIDI). Still open: saving arrays (`array_data` stays empty), `_torso_gui`, and where `metadata.json` is shown.
2. ~~**On-device MIDI into the app**~~ Answered 2026-12-05: yes, an ALSA sequencer event to client 32:0 (§9).
3. **Pipe value format and defaults** for `/tmp/torso/pipes` (the log suggests text tokens).
4. ~~**The LED driver chip on i2c-6 and the panel bit map**~~ Answered 2026-12-06 (§12): the buttons, all nine encoders, and the LEDs' addresses and registers, all through the panel shim. Only the chip's part number is unknown; nothing needs it.
5. **What happens when a project changes on disk under a running app:** does it reload, overwrite on auto-save (`Project/AUTO_SAVE_SCENE`), or ignore it?
6. **Ableton Link:** whether it's on by default and which setting controls it.
7. ~~**Drum machine mode**~~ Answered 2026-12-07 (§7): on OS 2.2.0 it can't read its own default project, and it gives plugins nothing extra. The project is a drum machine built from Torso plugins that aren't released (a STEPS sequencer and drum voices), and plugins in subfolders of `/data/PLUGINS` load. Still open: whether the PATCH BROWSER lists such subfolders, and where MOSAIC's four experimental values (`mosaic_experimental`) go.
8. ~~**Listening ports**~~ 2026-12-05, with the app running: TCP 22 (sshd) only; UDP 5353 (mDNS) and two high ports (avahi). Nothing on Ableton Link's UDP 20808, so Link is probably off unless a setting turns it on (question 6).
9. Whether the USB serial number (`fedcba9876543220`) is the same on every S-4, as the script suggests.
10. **Does a project folder mounted from a USB stick save and record?** A test kit is in [device/stick-projects](../device/stick-projects/README.md).

## 20. How this map was made

Tracing tip (2026-12-05): `kprobe_events` works, so `p:s4probe/getname getname_flags fn=+0(%x0):ustring` with a filter on `fn` shows every path a process looks up. Remove the probe afterwards.

A read-only survey over SSH as root (key login), on 2026-11-29: `cat` of every Torso script in `/usr/bin` and `/etc/init.d`, `strings` of `/usr/bin/S4` and the Launcher, `ldd`-style library lists, `/proc`, `/sys`, ALSA/JACK/GPIO listings, a read-only mount of the boot partition in use, and listings of `/data`, `/factory` and `/persistent`. Nothing on the device was changed. The root password and the Wi-Fi password are left out on purpose.

To refresh this map after an OS update, rerun the same reads. The quickest check is `cat /version`, `ls -la /usr/bin | grep -iE 's4|update|msd'`, `md5sum /usr/bin/S4`, and `strings /usr/bin/S4 | grep -oE 'save_data_v[0-9]+' | sort -uV | tail -1`.
