# Driving the S-4 app over SSH (s4shim)

`s4shim.so` is a small library preloaded into the S-4 app. It can press the app's buttons, turn its knobs and take screenshots of its screen. With it the S-4 can be driven from the computer, with no hands on the unit:

- `s4panel.py load S4T THRESH4` opens a project through the app's own project browser;
- `s4panel.py plugin color S4T_CRUSH` puts a plugin in a slot of the current track through its PATCH BROWSER, and `s4panel.py plugin mod1 S4T_STEPS --track 2` puts one in a track's modulator;
- `s4panel.py track 3` picks a track;
- `s4panel.py leds` reads the buttons' LEDs, as the app last set them, and says whether the S-4 is playing;
- `s4panel.py read` reads the names in a browser list off the screen;
- `python s4video.py clip.png --host root@S4_IP --secs 10` records the screen as video (an animated PNG), on the computer. `S4_IP` is the S-4's address on your network.

Nothing is installed. The files live in `/tmp/s4shim` (RAM), and the app is restarted with the shim. A reboot, or `shimctl.sh stop`, brings back the stock app.

## How it works

- **The panel.** The app reads its buttons and encoders itself: 6 bytes over SPI (`/dev/spidev3.0`, `ioctl(SPI_IOC_MESSAGE)`) about 1,700 times a second. The shim wraps `ioctl`. After each real read it can lay a queued frame over the bytes (an AND and an OR mask). Each frame is shown for at least its time and at least one read. When the queue is empty, the real panel shows through again. Only the bits a frame changes are overridden, so real presses keep working.
- **Holding.** A hold lays its masks over every read, under the frames, until it's let go or its time runs out (60 s at most). It keeps CTRL down while other buttons are pressed and the screen is checked, and it can't stay stuck if the script that set it dies.
- **Commands** go to the FIFO `/tmp/s4shim/cmd`, one per line:
  - `f MS AND OR`: a frame;
  - `h MS AND OR`: a hold;
  - `h`: let go of the hold;
  - `x`: drop the queued frames and let go;
  - `s`: a screenshot;
  - `d`: write `/tmp/s4shim/state`: a `panel` line with the bytes the panel itself last sent (no frame or hold over them), then an `i2c AA` line per I2C address with its 256 registers as last written;
  - `i 1` / `i 0`: log each I2C register that changes to `shim.log`, or stop (the default: the PLAY LED's pulse would fill the log).

  `s4panel.py` writes them; nobody needs to by hand.
- **The LEDs.** The shim also watches every write the app makes to an I2C device (`write` after `I2C_SLAVE`, `I2C_RDWR` and SMBus writes alike) and keeps a copy of each address's registers. It only watches: nothing is sent to the bus. The app's LED chips are on `/dev/i2c-6` (below).
- **Screenshots.** The shim also wraps `SDL_GL_SwapWindow`. When asked, it reads the frame the app has just drawn with `glReadPixels` before the swap, and writes `/tmp/s4shim/screen.ppm`. That is 640 × 960, because the app draws the screen turned a quarter; upright it is 960 × 640. One frame is late by the time the read and write take. The app's xrun count didn't move over about 20 shots.
- **Only the app.** The shim does nothing unless the process is `/usr/bin/S4`. It also takes `LD_PRELOAD` out of the environment at once, so the app's children start without it.
- **Getting it into the app.** `S4-service` starts the app as `S4` through a PATH lookup and restarts it whenever it exits. `shimctl.sh start` stops S4-service and the app the way the Launcher's factory entry does. It then starts S4-service again with `/tmp/s4shim/bin` first on its PATH, where `S4` is a wrapper that preloads the shim.
- **It needs the Launcher** (third-party: [its project](https://github.com/desolationjones/s4launcher); s4tools doesn't support it). S4-service is started from the Launcher's factory entry (`/opt/launcher/apps/factory`), with its environment. Without that folder (a stock S-4, or after an OS update, which removes the Launcher) `start` and `stop` say so and stop nothing. The stock `S30s4` starts `/usr/bin/S4-service` too; with what environment, and whether it writes `/var/run/S4-service.pid`, isn't recorded. If S4-service isn't running 2 s after it's started again, `shimctl.sh` says so; a reboot brings the stock app back.
- **Falling back.** If the last run with the shim lasted under 30 s (a crash, most likely), the wrapper writes `/tmp/s4shim/off` and starts the stock app. A broken shim therefore can't keep the app down. One kind of short run doesn't count: the app failing to get the display ("Could not set videomode on CRTC"), which happens for some seconds after a restart to the stock app too. Then the wrapper tries the shim again, up to 10 times (`retries`).
- **Side effects of the restart.** An unsaved project is lost. `alsa_out` (USB audio to a computer) can quit during the xruns of the app's first half minute. Once the app has settled, `shimctl.sh` checks it in the background and runs the stock `S4-jack-utils start` if it's gone.

## The panel

At rest the bytes read `df ff fb ff ff 9f`. Buttons pull their bit to 0 while pressed. An encoder's two phase bits rest wherever the knob was left, so the resting bytes change once a knob is turned by hand (`dd ff fb ff ff de` later the same day); `turn` starts from whatever they read. The names come from the Launcher's `s4::Panel` (`kButtonBits`); its sampler, distortion and reverb are the app's MATERIAL, COLOR and SPACE.

| Button | Byte, bit | Button | Byte, bit | Button | Byte, bit |
|---|---|---|---|---|---|
| PROJECT | 5, 4 | MATERIAL | 3, 3 | PLAY | 4, 1 |
| CONFIG | 4, 4 | GRANULAR | 0, 4 | COPY | 4, 2 |
| MOD | 3, 7 | FILTER | 0, 3 | CLEAR | 2, 3 |
| triangle | 3, 0 | COLOR | 3, 2 | CTRL | 2, 4 (see below) |
| square | 3, 6 | SPACE | 3, 5 | TRACK | 4, 0 |
| hexagon | 3, 1 | MIX | 1, 4 | SCENE | 4, 3 |
| circle | 3, 4 | PERFORM | 1, 3 | TEMP | 5, 3 |

The encoders have two phase bits each (A and B) and a press bit. `s4panel.py` turns them a whole quadrature cycle per step (four transitions, back to the resting state), because the real panel shows through between commands and must find the bits where it left them. One step moves a list by one item and a parameter by about 0.6% of its range. The Launcher's `transitionsPerDetent` is 2, so a physical detent may be half a step; that isn't checked. A positive step raises a value or moves down a list.

| Knob | A | B | Press | Knob | A | B | Press |
|---|---|---|---|---|---|---|---|
| P1 | 1, 2 | 1, 5 | 1, 6 | P5 | 2, 2 | 2, 5 | 2, 6 |
| P2 | 1, 1 | 1, 7 | 1, 0 | P6 | 2, 1 | 2, 7 | 2, 0 |
| P3 | 0, 2 | 0, 5 | 0, 6 | P7 | 5, 5 | 5, 2 | 5, 1 |
| P4 | 0, 1 | 0, 7 | 0, 0 | P8 | 5, 6 | 5, 0 | 5, 7 |
| SELECT | 4, 7 | 4, 6 | 4, 5 | | | | |

- **P1-P4** are the top row of a device page's parameters, and **P5-P8** the bottom row. Bytes 0 and 2 are wired alike, and so are bytes 1 and 5. The A/B order differs between a byte's two knobs.
- **Mapping them:** flipping one bit and back, the app logged "Button pressed: pNKnob" for a press bit, "Knob turned: pNKnob" (twice) for one of the phase bits, and nothing for the other. The project page logs knob names; the track pages don't. The partner phases came from turning the candidate pairs on COLOR's DEFORM page and watching which bar moved. With the right partner the value goes up and back down; with a wrong one it creeps up whichever way the "turn" goes.
- **What the app logs:**
  - "Button pressed: projectButton" (and "released") for most buttons; nothing for the four shape buttons;
  - for CTRL only "Button long pressed: ctrlButton", though it acts at once;
  - "Button double pressed" for a quick second press;
  - "Knob turned: …" in some views (the project page) and not others (the browsers, the track pages).

## Loading a project

The app's own way, which `s4panel.py load NAME` follows:

1. **PROJECT** opens the project page. It shows the project's name, with LOAD, SAVE, SAVE AS and NEW on the four shape buttons. PROJECT again doesn't close the page; MATERIAL (or another page button) does.
2. **Triangle (LOAD)** opens the PROJECT BROWSER: ten rows, with SELECT, ↓, ↑ and BACK on the shape buttons. It lists the `.s4project` folders in `/data/PROJECTS`, sorted by folder name byte by byte ("COLD 2" comes before "COLD", because a space sorts before the dot of `.s4project`). The list doesn't wrap.
3. **SELECT knob** to the entry, then **triangle (SELECT)**. The app logs "Loading project from /data/PROJECTS/NAME.s4project" and shows "PROJECT LOADED".

The open project is dropped without a question, saved or not. Loading writes nothing: the checksums of every `project.json` were unchanged afterwards, and the only file the app saves on its own is `/data/settings.json`, at start.

`load` checks the screen before each step and stops if it isn't right. It reads three things from a screenshot:

- **which view is open:** the count of bright pixels in each 20-pixel column of the title, which repeats exactly for each view;
- **the highlighted row;**
- **the scroll bar:** scrolled k of the n - 10 items it can scroll, its thumb's top is k/(n - 10) of the way down the track (422 pixels from y = 100) less the thumb's own length. Being one item off moves it about 10 pixels with 43 projects, or 19 with 22 plugins.

It turns SELECT all the way up, checks that row 0 is highlighted, turns down to the project, and checks both the row and the scroll bar before pressing SELECT. Then it waits for the app's log line and goes back to the track's pages with MATERIAL.

Tested on 2026-12-06 with S4T THRESH4 (item 40 of 43, four times) and S4T CAL4 (item 28): the scroll bar was within a pixel of the prediction each time. For now `load` refuses anything not named "S4T ...", so that a slip can't open someone's own project.

## Loading a plugin

`s4panel.py plugin SLOT NAME` puts `/data/PLUGINS/NAME.torsoplugin` into a slot of the current track (experimental mode must be on), or of track N with `--track N`. SLOT is material, granular, filter, color or space, or a modulator, mod1 to mod4 ([below](#user-modulators)). The app's way for a slot:

1. **Hold CTRL and press the slot's button.** This works from any track page. The device-type menu opens, titled with the slot's name and with the slot's current type highlighted:
   - MATERIAL: DISC, TAPE, POLY, USER, BYPASS
   - GRANULAR: MOSAIC, USER, BYPASS
   - FILTER: RING, MODES, USER, BYPASS
   - COLOR: DEFORM, USER, BYPASS
   - SPACE: VAST, USER, BYPASS

   CTRL must already be down when the slot's button goes down: pressed on the same read, it counts as a plain press.
2. **Each further press moves down one, wrapping at the end.** Letting go of CTRL picks the highlighted type. BACK (the circle) doesn't cancel: the menu closes, but letting go still picks. That is how T1's COLOR became BYPASS in a test (put back the same way).
3. **USER in a slot with no plugin** opens the PATCH BROWSER at `PLUGINS/`, whose one entry is the USER folder. **Triangle (OPEN)** shows the plugins: ten rows, sorted like `/data/PLUGINS`, laid out like the project browser.
4. **SELECT knob** to the plugin, then **triangle (SELECT)**. The app logs "Loading PureData plugin /tmp/S-4/browser/PLUGINS/USER/NAME.torsoplugin/NAME.pd" (or a CLAP plugin) and shows the plugin's page.
5. **If the slot already has a plugin,** USER stays and its page shows. **CLEAR + triangle** unloads it and opens the PATCH BROWSER for another.

`plugin` checks the screen at each step. The menu's highlight bar is 56 pixels high (a browser's is 40), so a plugin's own picture can't pass for it. If the cursor doesn't move as expected, or anything else stops it while the menu is open (no screenshot, Ctrl-C), it presses on round to the type the slot had before letting go, and says if it couldn't. Then letting go picks whatever is highlighted. In the browser it checks:

- the title;
- the path bar: its text ends at x = 200 for `PLUGINS/USER/` and further left for `PLUGINS/`;
- the row and the scroll bar, as `load` does;
- the highlighted row's text ([below](#reading-text-off-the-screen)).

Tested on 2026-12-06 on T1 of S4T THRESH4:

- S4T_CRUSH into COLOR (from DEFORM);
- S4T_TREMOLO in its place (CLEAR + triangle);
- S4T_VERB into SPACE, started from the COLOR page;
- S4T_WAVE into MATERIAL (from TAPE, two places down the menu);
- S4T_SYNTH in its place.

Each loaded at the first try. The project was then loaded again to undo it all. S4T_WAVE's load cost the app about 20 xruns: it fills its wavetable then, as noted in [user-plugins](../user-plugins/README.md). For now `plugin` only takes the test plugins (`S4T_...`).

## USER modulators

Each track has four modulators. The app's way to put a plugin in one, which `plugin mod1`-`mod4` follows:

1. **Hold MOD and press a shape button:** triangle, square, hexagon or circle for modulator 1-4. The modulator's page opens, with a box in its header in the modulator's colour: blue, orange, green or red. That box tells `plugin` which modulator is showing. MOD with the shape of the modulator already showing closes its page (the app logs "SelectedModulatorPressed"), so `plugin` doesn't press it then. MOD alone opens or closes the modulators' page.
2. **Triangle (SELECT)** opens the MODULATION SOURCE menu: WAVE, RANDOM, FOLLOW, BLEND, ADSR, USER. The square moves down, the hexagon up, the triangle picks, and **the circle (BACK) closes it with nothing changed** (unlike the slots' menus). It opens where its cursor was last left for that modulator, at first WAVE, not at the modulator's source: modulator 2, a RANDOM, opened on WAVE.
3. **USER** opens the PATCH BROWSER, as for a slot. If the modulator already has a plugin, its page comes back with the plugin kept; **CLEAR + triangle** there opens the browser for another.

The SELECT knob on a modulator's page sets the tempo, as on the track pages.

Tested on 2026-12-06 on S4T THRESH4: S4T_STEPS into T1's modulator 1 (from RANDOM), then S4T_LFO in its place; S4T_LFO into T2's modulator 4 (`--track 2`), then S4T_STEPS in its place; S4T_STEPS into T1's modulator 1 again and S4T_LFO into its modulator 2 (from RANDOM, four rows down). The plugin's page shows its picture and eight knobs, at their minimum (as [user-plugins](../user-plugins/README.md) describes). The project was then loaded again.

## Picking the track

`s4panel.py track N`, and `plugin` with `--track N`:

1. **Hold TRACK.** The shape buttons' boxes at the bottom of the screen read TRACK 1 to TRACK 4, and the current track's box is lit.
2. **Press the shape** for the track (triangle, square, hexagon, circle for 1-4) while TRACK is held. Its box lights.

`track` checks the lit box before and after. Afterwards the TRACK page stays up (the chain icons and SEND 1-4); `plugin` goes on from there.

## The LEDs

Two LED chips on `/dev/i2c-6`, at 0x30 and 0x33, drive 18 RGB LEDs each. The app writes register 0x00 = 0x23, and LED n is registers 1 + 6n to 6 + 6n: red, green and blue as 16-bit values, low byte first. A write to 0x6D latches them; 0x6E-0x70 are written 0xff. Off is a dim white (about 0x42f, 0x41f, 0x42f), on a bright one (about 0x5fa, 0x562, 0x5fa).

| Chip | LED: button |
|---|---|
| 0x30 | 3 SPACE, 4 COLOR, 5 FILTER, 6 GRANULAR, 7 MATERIAL, 8 TEMP, 9 CTRL, 10 PROJECT, 11 CONFIG |
| 0x33 | 0 PERFORM, 1 MIX, 2 SCENE, 3 TRACK, 4 CLEAR, 5 COPY, 6 PLAY, 7 triangle, 8 hexagon, 9 circle, 10 square, 11 MOD |

The shape buttons' LEDs follow their panel bits (triangle, hexagon, circle, square), not their places. They were mapped by pressing each page button with `i 1` on and reading which registers changed.

`s4panel.py leds` prints each button's colour, marking the lit ones, and then **playing** or **stopped**: while the S-4 plays, the PLAY LED pulses with the beat, and stopped it stays dim. The LEDs show which page is up (MATERIAL lit on its page, MOD on a modulator's) and, while TRACK is held, the current track's shape.

## Reading text off the screen

`glyphs.py` reads the names in the browsers' lists from a screenshot. They're drawn in a fixed-width font, the same way every time: character j of row k sits at x = 54 + 18 j, in a row whose top is at y = 99 + 42.78 k (upright, full size), and the highlighted row is drawn dark on light. `glyphs.json` holds one 18 × 34 template per character, learned from screenshots of the project and patch browsers whose lists were known. A known character matches at 0.99 or more. Under 0.9 it reads as `?`: a character with no template yet (35 so far: 0-9, A-Z but K and Q, and `_`; names show in capitals). Two spaces end a row.

- `s4panel.py read` prints the ten rows on screen, `>` marking the highlighted one. It takes about 2.2 s on the S-4.
- `load` and `plugin` check that the highlighted row reads as the name before pressing SELECT. A `?` passes, but the length must match.
- `python glyphs.py learn glyphs.json SHOT.ppm FIRST NAMES.txt [...]` learns templates again, from screenshots (`s4panel.py shot`) with FIRST the list item in row 0 and NAMES.txt the list in the browser's order. `python glyphs.py read glyphs.json SHOT.ppm` reads one on the computer.

Tested on 2026-12-06: the project browser read PROJECT_15 to PROJECT_9 with the cursor on PROJECT_9; `load` read 'S4T THRESH4' (with its space) and `plugin` read 'S4T_CRUSH', 'S4T_FREEZE', 'S4T_STEPS' and 'S4T_LFO'.

## Video

`python s4video.py OUT.png --host root@S4_IP [--secs 10] [--fps 10] [--full]` records the screen and writes an animated PNG (it plays in web browsers; no other software needed). It keeps the raw stream as `OUT.s4v`; `--from OUT.s4v` converts it again.

- **In the shim** (`v MS FPS S`): at each due frame, the app's render thread has the GPU copy the frame, at half size (a linear blit averages each 2 × 2 block) or whole, into one of three framebuffers of the shim's own. A frame or two later, once a fence says the copy is done, it reads it back. A thread of the shim's own, at idle priority, XORs it with the frame before, compresses it with zlib and writes it to the FIFO `/tmp/s4shim/video`. If that thread is busy, the frame is dropped; the app never waits for the network.
- **On the computer**, `s4video.py` reads the FIFO over SSH, then writes each frame's changed rectangle only, so a still screen costs almost nothing.

What it costs the app (measured 2026-12-06 on S4T THRESH4, from the app's own status line, recorded in the video):

| Recording | The app's frame rate | xruns |
|---|---|---|
| none | 35-37 | – |
| half size, 10 fps (the default) | 26 | none |
| full size, 10 fps | 21 | none |
| half size, 20 fps | 18 | none |
| full size read by the CPU, 20 fps (first try) | 14 | about 130 in 10 s |

The copy costs the render thread about 22 ms a frame: on this GPU driver, `glBlitFramebuffer` from the window waits for the GPU to finish the app's frame, and so does `glReadPixels` into a buffer object. The first try read whole frames with `glReadPixels` (36 ms each, on the CPU) and caused xruns; reading a quarter of the bytes from the GPU's copy stopped them. Audio isn't recorded.

## Use

Build (on the computer):

```powershell
zig cc -target aarch64-linux-gnu.2.36 -O2 -std=c11 -Wall -Wextra -shared -fPIC -o device/panel-shim/s4shim.so device/panel-shim/s4shim.c
```

Copy everything over. The library goes under another name first and is then renamed: never overwrite the copy the app has loaded. In the commands, `S4_IP` stands for the S-4's address on your network.

```powershell
ssh root@S4_IP "mkdir -p /tmp/s4shim"
```

```powershell
scp device/panel-shim/s4shim.so root@S4_IP:/tmp/s4shim/s4shim.so.new
```

```powershell
scp device/panel-shim/S4 device/panel-shim/shimctl.sh device/panel-shim/s4panel.py device/panel-shim/glyphs.py device/panel-shim/glyphs.json root@S4_IP:/tmp/s4shim/
```

Restart the app with the shim (this loses an unsaved project):

```powershell
ssh root@S4_IP "cd /tmp/s4shim && mv s4shim.so.new s4shim.so && sh shimctl.sh start"
```

Then:

```powershell
ssh root@S4_IP "cd /tmp/s4shim && python3 s4panel.py load S4T THRESH4"
```

```powershell
ssh root@S4_IP "cd /tmp/s4shim && python3 s4panel.py plugin color S4T_CRUSH"
```

```powershell
python device/panel-shim/screenshot.py shot.png --host root@S4_IP
```

Other `s4panel.py` commands:

- `press NAME [NAME ...]`: press buttons together; the first is held around the rest.
- `turn KNOB STEPS`: turn select or p1-p8.
- `view`: what the screen shows (a browser's row and scroll bar, the source menu's row, or which modulator's page).
- `shot`: take a screenshot on the S-4.
- `track N`, `leds` and `read`: above.
- `idle`, `bit`, `pair` and `probe`: for mapping more of the panel.

`sh shimctl.sh status` shows whether the app has the shim. `sh shimctl.sh stop`, or a reboot, puts the stock app back.

## Not done yet

- Projects and plugins that aren't S4T test ones (the guards in `load` and `plugin`). `plugin` doesn't check which project is open: it changes the open one, whatever it is.
- A stock S-4 without the Launcher (`shimctl.sh` refuses there, above).
- Templates for K, Q and other characters not yet seen in a list (they read as `?`).
- Keeping the shim across reboots. That would need an init script; not planned.
