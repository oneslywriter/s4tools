# s4tools

s4tools is free. If it helps you, [buy me a coffee on Ko-fi](https://ko-fi.com/slywriter).

Browser tools for the Torso S-4, and a pack of 21 plugins that run inside it. **Use it at [slywriter.net/s4tools](https://slywriter.net/s4tools/)**: nothing to install. Open it in Chrome or Edge, plug the S-4 in over USB, and:

- **Plugins:** put the s4tools plugin pack onto the S-4: three synths, a drum synth, sixteen effects (five of them convolution reverbs) and a modulator, which the S-4 runs as USER devices in any slot. s4tools writes them to the S-4's drive in USB storage mode and switches on its hidden experimental mode. Restart the S-4 and they are there. No SSH needed. Each one's picture and a demo to hear are in the view first.
- **Live:** play the S-4 from your computer: scenes, start and stop, every device's knobs (a plugin's by name), the mixer and the macros, in the S-4's own units. Teach it any MIDI controller with a right-click (**Learn**) and keep a control map per controller.
- **Record** the S-4's main out to WAV files, or start a take on a threshold or after a pre-click, on the computer or on the S-4.
- **Build:** make S-4 projects from your own samples: 128 scene pads, a Library, tempo and key handling, effects, sends and modulators in the S-4's own units, and the plugins as USER devices with every knob set. Preview it in the browser or play it through the S-4 itself, then write it straight onto the S-4's drive, with the plugins it uses. Projects from the S-4 open back up for editing.

**Unofficial, and without warranty.** s4tools is an independent project. It is not affiliated with Torso Electronics, which didn't make it, doesn't endorse it and doesn't support it. It comes as it is, with no warranty of any kind (MIT license): you use it, and anything it writes to your S-4, at your own risk. The plugins rely on the S-4's experimental mode, which Torso hasn't documented and may change in any OS update. Problems with s4tools go to [Help and problems](#help-and-problems), not to Torso.

**Privacy.** s4tools sets no cookies, adds no analytics and needs no account: your work stays in your browser. The [privacy notice](https://slywriter.net/s4tools/docs/privacy.html) says what is kept where and what the web server sees.

![The Plugins view in s4tools: the four install steps, Install all 21 on the S-4, and the instrument cards with their live pictures, knobs and Listen buttons](docs/img/plugins-view.jpg)

It is drawn like the S-4's own screen, in Black or White (or System, to follow your computer) or six other colour themes, with the four tracks in the shapes of its track keys. The [guide](docs/GUIDE.md) explains setup, each view, recording, building, plugins, and what to do when something goes wrong. [docs/FEATURES.md](docs/FEATURES.md) lists everything this project adds.

## The plugin pack

![The S-4's own screen showing each of the 20 plugins' pages (all but the modulator): its picture above its knobs, named](docs/img/s4-screens.jpg)

Twenty-one Pure Data patches, made for the S-4 and tested on it (OS 2.2.0); the five convolution reverbs bring compiled code of their own for the heavy part. Each has up to 16 knobs, named on the S-4's screen, and all but STEPS draw their own picture there. The S-4's modulators move their knobs like any other device's. The synths play from MIDI notes on the track's channel, and so do a few of the effects. All but the convolution reverbs are light: a project with a drum synth, an FM synth, two delays, two granular clouds and a reverb across its four tracks played 90 s on the S-4 without a click.

| Plugin | Kind | What it does |
|---|---|---|
| S4T SYNTH | Synth | A six-voice analogue-style synth: saw to square, filter, envelopes, glide, sub and noise. |
| S4T WAVE | Synth | A six-voice wavetable synth: four banks of eight frames (basic, vocal, organ, sync) to sweep through. |
| S4T FM | Synth | A six-voice FM synth: bells, keys and basses from two sines, with an envelope on the brightness. |
| S4T DRUM | Synth | A drum synth: kick on C, snare on D, hats on F# and A#, and every other note a tuned tom. |
| S4T VERB | Effect | Freeverb, a stereo reverb with pre-delay. The triangle button freezes the tail. |
| S4T DELAY | Effect | A ping-pong tape delay with tone, drive and wobble. The triangle button holds the loop. |
| S4T CLOUD | Effect | A granular cloud from the last four seconds: position, size, density, pitch, spray. |
| S4T SHIFT | Effect | A pitch shifter. With feedback at +12 it climbs into a shimmer. |
| S4T CHORUS | Effect | Two swept voices per side for a wide, moving chorus. |
| S4T TAPE | Effect | Wow, flutter, saturation and tone, like a worn tape machine. |
| S4T CRUSH | Effect | Bit and sample-rate reduction with drive, from gentle grit to broken. |
| S4T COMB | Effect | A tuned comb resonator: play its note from MIDI and the track rings in key. |
| S4T RING | Effect | A ring modulator, playable from MIDI, for bells and metal. |
| S4T FREEZE | Effect | Catches the last moment and repeats it, from the triangle button or a held note. |
| S4T TREMOLO | Effect | A stereo tremolo in sine, triangle or square, with the right side offset. |
| S4T IRROOM | Effect | A convolution reverb that starts as a small, bright room (0.7 s). |
| S4T IRHALL | Effect | A convolution reverb that starts as a large, dark hall (2.8 s). |
| S4T IRPLATE | Effect | A convolution reverb that starts as a dense, bright plate (1.9 s). |
| S4T IRSWELL | Effect | A reversed reverb: each sound swells up over 1.4 s, then stops. |
| S4T IRVAST | Effect | A convolution reverb that starts as a vast, slow space (9 s); the heaviest plugin. |
| S4T STEPS | Modulator | A random step sequence, Turing-machine style: Change lets it mutate, Seed brings a pattern back. |

The synths go in MATERIAL, the effects in the other four slots, STEPS in a modulator. The convolution reverbs share 13 knobs, seven of which reshape their impulse response as they turn, and each takes 8-15% of a core on the S-4, so use one or two in a project. Installing them, picking them on the S-4, every knob, and the known issues: [plugins/README.md](plugins/README.md). How the S-4 runs plugins, and how to make your own: [device/user-plugins](device/user-plugins/README.md).

Plugins need the S-4's experimental mode, which Torso hasn't documented or supported. It is one empty file on the S-4's drive: delete it and restart to turn it off. Turning them off, removing them, and what to do if the S-4 won't start: [the guide](docs/GUIDE.md#turning-them-off-and-removing-them).

## Help and problems

The guide's [When things go wrong](docs/GUIDE.md#11-when-things-go-wrong) covers the common problems. If it doesn't help, or something is broken, [open an issue](https://github.com/oneslywriter/s4tools/issues) (look through the open ones first). Say:

- the browser and its version, and the computer's OS;
- the S-4's OS version (CONFIG › SYSTEM › FIRMWARE VERSION on the S-4) and the s4tools version (Settings › About);
- which view or tool, what you did, what happened and what you expected;
- whether experimental mode and the plugins are installed, and any of the tools that run on the S-4.

Don't attach a full backup of the S-4 (device/backup): it holds your Wi-Fi password and keys. A security problem goes through [SECURITY.md](SECURITY.md) instead of an issue.

## Projects and s4doctor

[schema/S4-PROJECT.md](schema/S4-PROJECT.md) describes every field of an S-4 `project.json` (meaning, values, units, defaults, MIDI CC), and [schema/s4project.schema.json](schema/s4project.schema.json) has the same as a JSON Schema. Both come from `tools/make_schema.py`. [schema/S4-CC.md](schema/S4-CC.md) lists what every MIDI CC sets on the S-4 across 0-127, measured on the hardware, and [schema/s4cc.json](schema/s4cc.json) has all 128 values of each (from `tools/make_ccref.js`). To check a project:

```bash
python tools/check_schema.py "PROJECTS/MY SONG.s4project/project.json"
```

**A deleted clip that keeps coming back?** Deleting a track's sample on the S-4 can leave its audio file in the project, and the S-4 loads it again next time. `tools/s4doctor.py` finds those files in a project or a whole PROJECTS folder (the S-4 in USB storage mode) and moves them into a folder you name; it never deletes anything. Run without a path (or double-clicked), it finds the S-4 by itself and asks before moving anything to a folder on your desktop. Step by step: [the ghost clips page](https://slywriter.net/s4tools/docs/ghost-clips.html).

```bash
python tools/s4doctor.py "D:/PROJECTS" --move-to "C:/s4-moved"
```

## Inside the S-4

[docs/S4-DEVICE-MAP.md](docs/S4-DEVICE-MAP.md) maps what runs inside the S-4 (a Raspberry Pi CM4 on Buildroot Linux): partitions, boot and updates, the services, the S-4 app, audio, MIDI, USB, the screen and panel, where user data lives, and the ways to run your own code on it. It was read over SSH and is the starting point for native ports. [device/user-plugins](device/user-plugins/README.md) is the plugin format, measured the same way.

**Advanced: tools that run on the S-4 itself.** They are unofficial and unsupported, and some add services to its system. MIDI feedback, threshold REC on the S-4 and the auto-backup are packages for the Launcher, a third-party loader for the S-4 ([its project on GitHub](https://github.com/desolationjones/s4launcher)), and each is installed over SSH from a computer (threshold REC is built first). The Launcher's project explains installing it; s4tools doesn't support the Launcher or take responsibility for it. The others are developer tools that run over SSH. What MIDI feedback and threshold REC on the S-4 do for s4tools: [the guide](docs/GUIDE.md#13-tools-that-run-on-the-s-4-advanced). Read [docs/S4-SAFETY.md](docs/S4-SAFETY.md) first: what each one changes, how to undo it, and how to recover a broken S-4. An S-4 OS update removes them. The S-4 allows root login with a password, so on Wi-Fi anyone on that network who has the password gets root: [switch to a key](docs/S4-SAFETY.md#ssh-and-wi-fi) first.

- [MIDI feedback](device/midi-bridge/README.md) (`device/midi-bridge`): the S-4 sends out what changes on it. A knob turned on the S-4, or a scene or project loaded there (loads not yet checked on the S-4), shows up in Live and on a controller with motorised faders or LED rings on its TRS jacks, and that controller and s4tools follow each other. It also keeps the audio routing s4tools sets for the S-4's ten USB channels (untested on the S-4). Audio routing is ported from Audio Routing in [s4launcher](https://github.com/desolationjones/s4launcher) by desolationjones (MIT License).
- [Threshold REC on the S-4](device/thresh/README.md) (`device/thresh`) presses the S-4's REC from inside it when a sound crosses a threshold. With its pre-roll, no track's take missed the start of the sound. s4tools' recorder can arm it through MIDI feedback (untested on the S-4).
- [device/autobackup](device/autobackup/README.md) copies the S-4's projects to a USB stick in the background whenever one with an `S4-BACKUP` folder is plugged in. **Project › USB stick for the S-4…** in Build gets a stick ready for it.
- [device/panel-shim](device/panel-shim/README.md) drives the S-4 app from the computer: it presses buttons, turns knobs, reads the LEDs and the text on the screen, loads projects and plugins by name, and records the screen as screenshots or video.
- [device/backup](device/backup/s4-backup.sh) copies the S-4's whole eMMC to the computer and checks it. The copy holds your Wi-Fi password, Torso's update key and the S-4's SSH host keys: keep it private.

[docs/S4-IDEAS.md](docs/S4-IDEAS.md) and [docs/S4-INTEGRATION.md](docs/S4-INTEGRATION.md) collect ideas for what could come next.

## Measurements

Units, modes, defaults and the export format were measured on an S-4: test projects with known material, recorded over its ten USB channels and analysed, plus readings from its screen. [VERIFY.md](VERIFY.md) lists the results and `tools/` holds the scripts (`tools/devserver.py` is a local server that also accepts their uploads). [S4-TODO.md](S4-TODO.md) tracks what is still open.

## Running your own copy

It is a static page with no build step. Web MIDI needs https or `localhost`, so serve the folder locally:

```bash
python -m http.server 8765
```

and open http://localhost:8765/. Any https host works too.

## Testing

`tools/selftest.js` runs through the whole app in the browser against a fake S-4, a fake MIDI controller and a generated audio input, and checks what goes out over MIDI, what lands in the project and what the screen shows, in every theme. It replaces the Build project, so run it in a browser profile without work in it.

It needs test material that git doesn't hold (`tools/uploads/` is ignored). Make the test samples with `tools/verify_gen.py`, then serve the repository with `tools/devserver.py`, which also serves each folder given after the webroot as `/ext/0/`, `/ext/1/` and so on, in that order. The fourth, `/ext/3/`, must be the test samples: the verify scripts read them there. The first is for the Library checks: at least five WAVs of your own whose names differ in their first seven characters (`C:/samples` below). The second and third can be any folder.

```bash
python tools/verify_gen.py tools/uploads/verify
python tools/devserver.py 8765 . "C:/samples" "C:/samples" "C:/samples" tools/uploads/verify
```

Open http://localhost:8765/ and, once, build `tools/uploads/S4T_VERIFY5.zip` in the console: `tools/verify5_build.js` makes S4T VERIFY5 from the test samples with the app's own export, and the server saves it there.

```js
await (0, eval)(await (await fetch('/tools/verify5_build.js')).text())
```

Then reload the page and run the selftest in the console:

```js
await (0, eval)(await (await fetch('/tools/selftest.js')).text())
```

## Credits

- **[s4launcher](https://github.com/desolationjones/s4launcher)** by desolationjones: the Launcher, a boot menu and app launcher for the S-4. Its project explains installing it; s4tools doesn't support it or take responsibility for it. It was installed on the S-4 this project works with and opened it up. Its apps include a Wi-Fi setup and an on-screen root terminal; MIDI feedback, threshold REC and the auto-backup are packaged in its format, and the panel shim's button names come from its panel code. MIDI feedback's audio routing is ported from its Audio Routing app (MIT License; the notice is in [device/midi-bridge/LICENSE-s4launcher.txt](device/midi-bridge/LICENSE-s4launcher.txt)). What it is and what it changes: [docs/S4-DEVICE-MAP.md](docs/S4-DEVICE-MAP.md#15-the-launcher-third-party-installed-on-this-unit), §15.
- **Freeverb** by Jezar (public domain): S4T VERB uses its tuning.
- **Pure Data** and its documented examples (BSD): the S-4 runs the plugins in Pure Data, and S4T SHIFT is built after example G09.

## License

MIT, see [LICENSE](LICENSE); the plugin pack too. The IBM Plex fonts the site serves (`css/fonts/`) are under the SIL Open Font License, see [css/fonts/OFL.txt](css/fonts/OFL.txt). s4tools is independent and not affiliated with Torso Electronics.
