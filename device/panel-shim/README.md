# Driving the S-4 app over SSH (s4shim)

`s4shim.so` is a small library preloaded into the S-4 app. It can press the app's buttons, turn its SELECT knob and take screenshots of its screen. With it the S-4 can be driven from the computer, with no hands on the unit: `s4panel.py load S4T THRESH4` opens a project through the app's own project browser.

Nothing is installed. The files live in `/tmp/s4shim` (RAM), and the app is restarted with the shim. A reboot, or `shimctl.sh stop`, brings back the stock app.

## How it works

- **The panel.** The app reads its buttons and encoders itself: 6 bytes over SPI (`/dev/spidev3.0`, `ioctl(SPI_IOC_MESSAGE)`) about 1,700 times a second. The shim wraps `ioctl`. After each real read it can lay a queued frame over the bytes (an AND and an OR mask). Each frame is shown for at least its time and at least one read. When the queue is empty, the real panel shows through again. Only the bits a frame changes are overridden, so real presses keep working.
- **Commands** go to the FIFO `/tmp/s4shim/cmd`, one per line: `f MS AND OR` (a frame), `x` (drop queued frames) and `s` (screenshot). `s4panel.py` writes them; nobody needs to by hand.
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
| triangle | 3, 0 | COLOR | 3, 2 | CTRL | 2, 4 |
| square | 3, 6 | SPACE | 3, 5 | TRACK | 4, 0 |
| hexagon | 3, 1 | MIX | 1, 4 | SCENE | 4, 3 |
| circle | 3, 4 | PERFORM | 1, 3 | TEMP | 5, 3 |

- **SELECT knob:** press on byte 4 bit 5, quadrature on byte 4 bits 7 and 6 (both 1 at rest). One list item takes a whole cycle of four transitions, back to the resting state. The Launcher's `transitionsPerDetent` is 2, but the app's lists move one item per cycle. In `s4panel.py`, a positive turn (bit 7 changes first) moves down a list.
- **The other eight encoders** are most likely on the bits that remain in bytes 0, 1, 2 and 5 (inferred). Not mapped yet.
- **What the app logs:** "Button pressed: projectButton" (and "released") for most buttons, but nothing for the four shape buttons. "Knob turned: selectKnob" shows in some views and not in the project browser.

## Loading a project

The app's own way, which `s4panel.py load NAME` follows:

1. **PROJECT** opens the project page. It shows the project's name, with LOAD, SAVE, SAVE AS and NEW on the four shape buttons. PROJECT again doesn't close the page; MATERIAL (or another page button) does.
2. **Triangle (LOAD)** opens the PROJECT BROWSER: ten rows, with SELECT, ↓, ↑ and BACK on the shape buttons. It lists the `.s4project` folders in `/data/PROJECTS`, sorted by folder name byte by byte ("COLD 2" comes before "COLD", because a space sorts before the dot of `.s4project`). The list doesn't wrap.
3. **SELECT knob** to the entry, then **triangle (SELECT)**. The app logs "Loading project from /data/PROJECTS/NAME.s4project" and shows "PROJECT LOADED".

The open project is dropped without a question, saved or not. Loading writes nothing: the checksums of every `project.json` were unchanged afterwards, and the only file the app saves on its own is `/data/settings.json`, at start.

`load` checks the screen before each step and stops if it isn't right. It reads three things from a screenshot:

- **which view is open:** the count of bright pixels in each 20-pixel column of the title, which repeats exactly for each view;
- **the highlighted row;**
- **the scroll bar:** its thumb's top is at 100 + offset × 417.5 / n pixels, so being one item off moves it about 10 pixels with 43 projects.

It turns SELECT all the way up, checks that row 0 is highlighted, turns down to the project, and checks both the row and the scroll bar before pressing SELECT. Then it waits for the app's log line and goes back to the track's pages with MATERIAL.

Tested on 2026-12-06 with S4T THRESH4 (item 40 of 43) and S4T CAL4 (item 28). Both times the scroll bar was within a pixel of the prediction. For now `load` refuses anything not named "S4T ...", so that a slip can't open someone's own project.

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
python device/panel-shim/screenshot.py shot.png
```

Other `s4panel.py` commands:

- `press NAME [NAME ...]`: press buttons together; the first is held around the rest.
- `turn select STEPS`: turn SELECT.
- `view`: what the screen shows.
- `shot`: take a screenshot on the S-4.
- `idle`, `bit`, `pair` and `probe`: for mapping more of the panel.

`sh shimctl.sh status` shows whether the app has the shim. `sh shimctl.sh stop`, or a reboot, puts the stock app back.

## Not done yet

- The eight parameter encoders and their presses, and the LEDs.
- Loading a plugin through the PATCH BROWSER the same way.
- Loading projects that aren't S4T test projects (the guard in `load`).
- Keeping the shim across reboots. That would need an init script; not planned.
