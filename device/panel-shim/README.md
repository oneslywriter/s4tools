# Driving the S-4 app over SSH (s4shim)

`s4shim.so` is a small library preloaded into the S-4 app. It can press the app's buttons, turn its knobs and take screenshots of its screen. With it the S-4 can be driven from the computer, with no hands on the unit:

- `s4panel.py load S4T THRESH4` opens a project through the app's own project browser;
- `s4panel.py plugin color S4T_CRUSH` puts a plugin in a slot of the current track through its PATCH BROWSER.

Nothing is installed. The files live in `/tmp/s4shim` (RAM), and the app is restarted with the shim. A reboot, or `shimctl.sh stop`, brings back the stock app.

## How it works

- **The panel.** The app reads its buttons and encoders itself: 6 bytes over SPI (`/dev/spidev3.0`, `ioctl(SPI_IOC_MESSAGE)`) about 1,700 times a second. The shim wraps `ioctl`. After each real read it can lay a queued frame over the bytes (an AND and an OR mask). Each frame is shown for at least its time and at least one read. When the queue is empty, the real panel shows through again. Only the bits a frame changes are overridden, so real presses keep working.
- **Holding.** A hold lays its masks over every read, under the frames, until it's let go or its time runs out (60 s at most). It keeps CTRL down while other buttons are pressed and the screen is checked, and it can't stay stuck if the script that set it dies.
- **Commands** go to the FIFO `/tmp/s4shim/cmd`, one per line:
  - `f MS AND OR`: a frame;
  - `h MS AND OR`: a hold;
  - `h`: let go of the hold;
  - `x`: drop the queued frames and let go;
  - `s`: a screenshot.

  `s4panel.py` writes them; nobody needs to by hand.
- **Screenshots.** The shim also wraps `SDL_GL_SwapWindow`. When asked, it reads the frame the app has just drawn with `glReadPixels` before the swap, and writes `/tmp/s4shim/screen.ppm`. That is 640 × 960, because the app draws the screen turned a quarter; upright it is 960 × 640. One frame is late by the time the read and write take. The app's xrun count didn't move over about 20 shots.
- **Only the app.** The shim does nothing unless the process is `/usr/bin/S4`. It also takes `LD_PRELOAD` out of the environment at once, so the app's children start without it.
- **Getting it into the app.** `S4-service` starts the app as `S4` through a PATH lookup and restarts it whenever it exits. `shimctl.sh start` stops S4-service and the app the way the Launcher's factory entry does. It then starts S4-service again with `/tmp/s4shim/bin` first on its PATH, where `S4` is a wrapper that preloads the shim.
- **Falling back.** If the last run with the shim lasted under 30 s (a crash, most likely), the wrapper writes `/tmp/s4shim/off` and starts the stock app. A broken shim therefore can't keep the app down.
- **Side effects of the restart.** An unsaved project is lost. `alsa_out` (USB audio to a computer) can quit during the xruns of the app's first half minute. Once the app has settled, `shimctl.sh` checks it in the background and runs the stock `S4-jack-utils start` if it's gone.

## The panel

At rest the bytes read `df ff fb ff ff 9f`. Buttons pull their bit to 0 while pressed. The names come from the Launcher's `s4::Panel` (`kButtonBits`); its sampler, distortion and reverb are the app's MATERIAL, COLOR and SPACE.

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

`s4panel.py plugin SLOT NAME` puts `/data/PLUGINS/NAME.torsoplugin` into a slot of the current track (experimental mode must be on). SLOT is material, granular, filter, color or space. The app's way:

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

`plugin` checks the screen at each step. The menu's highlight bar is 56 pixels high (a browser's is 40), so a plugin's own picture can't pass for it. If the cursor doesn't move as expected, it presses on round to the type the slot had before letting go. In the browser it checks:

- the title;
- the path bar: its text ends at x = 200 for `PLUGINS/USER/` and further left for `PLUGINS/`;
- the row and the scroll bar, as `load` does.

Tested on 2026-12-06 on T1 of S4T THRESH4:

- S4T_CRUSH into COLOR (from DEFORM);
- S4T_TREMOLO in its place (CLEAR + triangle);
- S4T_VERB into SPACE, started from the COLOR page;
- S4T_WAVE into MATERIAL (from TAPE, two places down the menu);
- S4T_SYNTH in its place.

Each loaded at the first try. The project was then loaded again to undo it all. S4T_WAVE's load cost the app about 20 xruns: it fills its wavetable then, as noted in [user-plugins](../user-plugins/README.md). For now `plugin` only takes the test plugins (`S4T_...`).

## Use

Build (on the computer):

```powershell
zig cc -target aarch64-linux-gnu.2.36 -O2 -std=c11 -Wall -Wextra -shared -fPIC -o device/panel-shim/s4shim.so device/panel-shim/s4shim.c
```

Copy everything over. The library goes under another name first and is then renamed: never overwrite the copy the app has loaded.

```powershell
ssh root@192.168.1.55 "mkdir -p /tmp/s4shim"
```

```powershell
scp device/panel-shim/s4shim.so root@192.168.1.55:/tmp/s4shim/s4shim.so.new
```

```powershell
scp device/panel-shim/S4 device/panel-shim/shimctl.sh device/panel-shim/s4panel.py root@192.168.1.55:/tmp/s4shim/
```

Restart the app with the shim (this loses an unsaved project):

```powershell
ssh root@192.168.1.55 "cd /tmp/s4shim && mv s4shim.so.new s4shim.so && sh shimctl.sh start"
```

Then:

```powershell
ssh root@192.168.1.55 "cd /tmp/s4shim && python3 s4panel.py load S4T THRESH4"
```

```powershell
ssh root@192.168.1.55 "cd /tmp/s4shim && python3 s4panel.py plugin color S4T_CRUSH"
```

```powershell
python device/panel-shim/screenshot.py shot.png
```

Other `s4panel.py` commands:

- `press NAME [NAME ...]`: press buttons together; the first is held around the rest.
- `turn KNOB STEPS`: turn select or p1-p8.
- `view`: what the screen shows.
- `shot`: take a screenshot on the S-4.
- `idle`, `bit`, `pair` and `probe`: for mapping more of the panel.

`sh shimctl.sh status` shows whether the app has the shim. `sh shimctl.sh stop`, or a reboot, puts the stock app back.

## Not done yet

- The LEDs.
- Picking the track (`plugin` uses the current one), and USER modulators.
- Projects and plugins that aren't S4T test ones (the guards in `load` and `plugin`).
- Keeping the shim across reboots. That would need an init script; not planned.
