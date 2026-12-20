# Using s4tools

s4tools runs in your browser and works with a Torso S-4 connected over USB. **Live** plays the S-4 from your computer and records it. **Build** makes S-4 projects out of your own samples and puts them on the S-4. **Plugins** puts a pack of synths and effects onto the S-4, where they run inside it.

It is a free, independent project. Torso Electronics didn't make it and doesn't support it.

## Contents

1. [Getting set up](#1-getting-set-up)
2. [Playing the S-4 live](#2-playing-the-s-4-live)
3. [Learning your controller](#3-learning-your-controller)
4. [Recording](#4-recording)
5. [Building a project](#5-building-a-project)
6. [The Library](#6-the-library)
7. [Hearing it on the S-4](#7-hearing-it-on-the-s-4)
8. [Moving projects](#8-moving-projects)
9. [Plugins](#9-plugins)
10. [Settings](#10-settings)
11. [When things go wrong](#11-when-things-go-wrong)
12. [What it can't do](#12-what-it-cant-do)
13. [Tools that run on the S-4 (advanced)](#13-tools-that-run-on-the-s-4-advanced)

---

## 1. Getting set up

Use **Chrome or Edge on a computer**. s4tools needs Web MIDI, folder access and audio input, and is built and tested on Chrome and Edge. Firefox and Safari have no folder access, and Safari has no Web MIDI. Other browsers built on Chromium, such as Opera, may work but aren't tested.

Connect the S-4 with a USB cable. On Windows it appears twice: as **MIDI function** for MIDI and as **Source/Sink** for audio.

In the S-4's MIDI settings, switch these on:

| On the S-4 | Why |
|---|---|
| CC CONTROL | so knobs in Live reach it |
| PROGRAM CHANGE | so picking a scene in Live changes it |
| SYNC OUT | so s4tools sees its tempo and knows it heard start / stop |
| START STOP | only if Settings › Scenes and transport › Start / stop is set to MIDI start / stop |

The browser asks before s4tools may use:

- **MIDI**: needed for everything in Live;
- **the microphone**: the S-4's USB audio counts as one. Only the recorder and the lists of audio outputs need it;
- **a folder's files**: only when you export to the S-4's drive, open a project from it, or install plugins on it.

Open s4tools and allow MIDI. At the top right, a blue dot on the Settings button (the sliders) means it found the S-4. An empty ring means something in Settings needs a look; hover over the button to see what.

**Links to a view.** [slywriter.net/s4tools/#plugins](https://slywriter.net/s4tools/#plugins) opens the Plugins view, and `#live` and `#build` open Live and Build. The address follows the view you pick, so you can copy it.

**Your work stays in this browser.** Build projects, samples and control maps are kept for this web address in this browser. Clearing the site's data removes them, and they don't follow you to another computer. **Project › Back up for s4tools…** saves a copy you can keep.

**New versions.** When s4tools is updated while the page is open, a bar under the header says so. Reload with **Ctrl+Shift+R** (**Cmd+Shift+R** on a Mac) when it suits you: your work in Build is kept. **Later** hides the bar for half an hour.

---

## 2. Playing the S-4 live

Live shows the S-4 in three panes side by side: the tracks, the device you picked, and the macros.

**In the header:**

- **Scene**: the arrows step through the scenes, and the number opens all 128 as pads. Picking one sends the S-4 a program change.
- **play** starts and stops the S-4 (or press **Space**), **Rec** is the S-4's main recording, and the tempo appears while the S-4 plays.

**The panes.** The **–** at the top right of a pane folds it away to a thin strip; click the strip to open it again. One pane always stays open. Drag the grip between two open panes to share the width your way (or focus it and use the arrow keys), and double-click it to even them out again. s4tools remembers your layout. On a screen narrower than 1600 pixels the macros start folded.

**The tracks** are four lanes, each marked with the shape of its track key. The master's MAIN and COMPRESS sit at the top of the pane. In each lane:

- **M** mutes the track and **S** solos it. Under them, the track's own start / stop, record and monitor.
- Six tiles: MATERIAL, GRANULAR, FILTER, COLOR, SPACE and MODS. The little bars on a tile are its knobs at a glance. A tile turns pale when the device is switched off.
- At the end: the track's LVL, PAN and FLTR from the S-4's mixer.

**The device pane** holds the knobs of the tile you clicked (keys **1–4** jump between tracks), and a click on a tile opens it if it was folded.

- Its name is a menu. Set it to the device your S-4 really has in that slot, since MIDI can't tell s4tools, or change it on the S-4. For MODS, the menu sets each modulator's type (WAVE, RANDOM, FOLLOW, ADSR). For a [plugin](#9-plugins), choose it there and its knobs show by name.
- The three buttons switch the device off, put its knobs back to their defaults, and roll random values. Switching off turns its WET (or LEVEL) down to zero and remembers where it was, because MIDI has no bypass.

**The macros pane** shows M1–M8 as knobs and M9–M12 as buttons, held while you press them.

**What the knobs show.** On its own, the S-4 doesn't report its knobs, so Live shows what s4tools last sent. When you pick a scene, **Follow the project** (on by default) moves the knobs to that scene's values in the Build project, so open your S-4's project in Build first. The mixer and the macros belong to the whole project, not to a scene, so Live takes them once: on the first scene you pick after exporting or opening a project. After that they stay as you set them, as they do on the S-4. With [MIDI feedback](#midi-feedback) on the S-4, Live then asks the S-4 for its own values, and they replace the project's wherever it reads them; a knob turned on the S-4 shows up as you turn it. **Settings › Scenes and transport › Resend** goes the other way and sends every value to the S-4.

**Units.** The knobs show values as the S-4 has them: dB, Hz, seconds, note lengths, semitones, percent. A knob starts at the exact value the project sets, or a fresh device's default. Once Live sends it a CC (you move it, reset it, or Resend), it shows what that CC sets on the S-4, on the measured curves. The two can differ by a hair: PAN starts at 0, but no CC gives exactly 0, so the middle CC reads +0.8. A **hollow pointer** means the knob shows the S-4's exact value; it fills in once Live has sent that knob a CC. Where a parameter has modes (a rate in FREE, a wet as a SEND, a speed in a scale), Live shows the mode the Build project sets; without a project, the S-4's default mode. DISC START and LENGTH show beats or seconds once the project's sample is known, and a share of the sample before. MAIN shows dB, but never a project's value: an S-4 project doesn't store it, so until you move it Live doesn't know where the S-4's MAIN is.

### Knobs

- Drag up or down. Hold **Shift** for small steps.
- Scroll the mouse wheel, or use the arrow keys; **Home** and **End** jump to the ends.
- Double-click a knob to reset it to the S-4's own default (what a fresh device has).
- Click the value to type one, in the knob's unit: "-6 dB", "1/16", "250 ms", "3 bars". A plain number is taken in that unit.

---

## 3. Learning your controller

Plug your MIDI controller in and tick it under **Settings › MIDI ports › Controllers**.

**One control:** right-click anything in Live (a knob, a button, a scene pad) and choose **Learn from controller**. Then move a knob or press a pad on your controller. That's it.

**Many controls:** press **Learn** in the header (or **L**). Click a control on screen, move one on your controller, and carry on with the next. **Esc** or **Done** ends it. Learned controls get a small blue dot.

To unlearn, right-click the control and choose **Forget**.

### Control maps

Everything you learn goes into a **control map**: one per controller, or one per song. The **Control maps** menu switches between them, makes new ones, copies, renames and deletes them, and saves them to a file or loads them back.

**Edit this map…** lists every learned control. For each one you can:

- set the encoder type: **Absolute**, or **Relative 1–3** for endless encoders. s4tools guesses it while learning;
- **Invert** it;
- limit how far it reaches: drag either end of its range (double-click for the whole range);
- for buttons, choose **Toggle** (press on, press off) or **Hold** (on only while held).

Three switches at the bottom:

| | |
|---|---|
| **Catch** | A knob takes over only once it reaches the value on screen, so nothing jumps. A message tells you where to turn it. |
| **Play notes on the S-4** | Keys and pads you haven't learned play the track picked in Live, which is handy for POLY. |
| **Scenes from program changes** | Program changes from your controller pick the S-4's scene: program 1 is scene 1. |

---

## 4. Recording

The bar at the bottom of Live listens to the **S-4's main out**. With [audio routing](#audio-routing) on the S-4 (untested), it hears whatever USB out 1/2 carry, and the bar says so when that isn't the main out. Chrome only hands a page the main pair of the S-4's ten USB channels, so a single track is recorded by soloing it.

Click the meter to start listening (the browser asks for the microphone the first time). The arrow beside it chooses another input.

### Record to PC

Press **Record to PC**, then **Stop**. The take downloads as a 24-bit, 48 kHz WAV with the date and time in its name.

### Threshold

The take starts by itself when something plays.

1. Choose **Threshold**.
2. Set the **Threshold** knob a little above the noise floor. The line on the meter shows it.
3. Choose where it goes (the **→** button): **PC** for a WAV here, **T1–T4** for the S-4 to record that track, or **MAIN** for the S-4's main recording.
4. Set **Stops after**: seconds of quiet, or 0 to stop it yourself.
5. Press **Arm** and play.

A take on the PC starts half a second before the sound, so the attack is never cut.

A take on the S-4 needs a few things:

- The S-4 records only while it plays, so **Arm** starts it if needed.
- Set its TRACK RECORD (or MAIN RECORD) quantisation to **NONE**, or it waits for the beat.
- The sound must reach the main out, so turn the track's monitor on (the bar shows a **MON** button for it).
- The sound travels to the computer and the record command travels back, so **the S-4 misses about the first 45 ms**. For drums, record to the PC.
- **On the S-4 (untested):** with [threshold REC on the S-4](#threshold-rec-on-the-s-4) installed, the **→** menu offers **Listen for sound › On the S-4, at its inputs**. The S-4 then listens for the sound itself, and a track's take keeps the whole sound.

### Pre-click

The take starts after a pre-click of one or two bars, in time with the S-4.

1. Choose **Pre-click**.
2. In its menu, pick **1 or 2 bars** and where the **click** plays: **here** (any output on this computer; choose speakers or headphones, not the S-4), **on the S-4** (out of its main out; nothing to set up there), or **no click** (the button counts down).
3. Choose where the take goes, and its **Length** in bars (0: until you stop it).
4. Stop the S-4 and press **Pre-click**.

The tempo is the Build project's. On the first beat the S-4 starts (and records, for an S-4 take). Both commands are sent ahead of time so they land on the beat, and a take with a length ends on the bar (a take on the PC runs a moment longer, so the bar's end is all there). With the click on the S-4, its bar 1 lands within a few milliseconds of the click's beat.

The click on the S-4 goes to the USB channels of its main out. On a Mac or Linux, check the channel order first: see [Hearing it on the S-4](#7-hearing-it-on-the-s-4).

---

## 5. Building a project

Build makes a complete S-4 project: up to 128 scenes of four tracks each.

**The toolbar** under the header holds the **Project** menu, the name, the tempo (click to type, scroll to change), the **Key**, play and **Loop** for the preview, **Play on** and **Export**.

### Scenes

The pads show the 128 scenes; marks show which tracks have something in them.

- **Click** a pad to work on that scene. While the preview plays, it changes over when the time comes.
- **Double-click** to name it.
- **Right-click** for **Chain** and **Lock** (the S-4's own), rename, copy or clear.
- **New** jumps to the next empty scene; **Copy** and **Clear** act on the selected one.
- The sliders button sets **Scene changes**: the S-4's RULE, CHANCE and QUANTIZE (exported), and when the preview here switches.
- The arrow folds the pads to the selected scene's row.

### Tracks

Each lane is one track of the selected scene.

- The **material** under the track number: DISC, TAPE, POLY, BYPASS for live input, or one of the [plugin](#9-plugins) synths (USER), which plays the track from MIDI notes on its channel.
- **Drop** audio on the lane, drag it from the [Library](#6-the-library), or click the empty lane to pick a file. Drop several files or a folder and the first one loads; the rest go to the Library.
- Under the waveform, the **tempo** tag: ● from the file name or set by you, ≈ detected from the audio, ~ guessed from its length. Click it to double, halve, detect again or type a tempo.
- The **key** tag: the sample's key (≈ when detected), or **No key** for drums and other unpitched sounds, which are never shifted. Click it to detect a key, set one, or tune the sample to A440.
- **M** mutes the track in every scene, on the S-4 too. **S** solos it here, in the preview.
- **LVL, PAN, FLTR** at the end are the project's mixer: the same in every scene, like the S-4's MIX page.

### The inspector

Click a lane, then use the tabs on the right.

**Sample:**

- **Tempo:** *Sync* plays the sample at the project tempo by changing its speed (the pitch moves with it). *Stretch* keeps the pitch; **Warp** chooses how: BEATS for drums, TONES for single notes and bass, COMPLEX for chords and full mixes, or S-4 to let the S-4 stretch it (DISC, whole semitones only). *As recorded* leaves it alone.
- **Key:** with a project key set in the toolbar, loops whose key is known move into it. Only Stretch can change pitch without changing tempo, so tracks switch to it when they need to. **Leave** keeps a track out of it.
- The material's knobs and switches (REVERSE, FREEZE, LOOP, MONITOR), with **Reset** and **Randomize**.
- **Trim and fades:** drag **IN** and **OUT** on the waveform, set the fades, and **Audition** the track by itself. The expand button opens the editor in place of the lanes.

**Effects:** MOSAIC, RING, DEFORM and VAST, each **On** or **Bypass**. The values are in the S-4's own units; where a name has a dotted line, click it to change the S-4's mode for that knob. Moving a knob switches the effect on. The device's name in the heading is a menu: choose a plugin effect there to use it in that slot instead, with its own knobs and buttons.

**Sends:** how much of this track feeds tracks 1–4, per scene.

**Mods:** the track's four modulators in this scene: type (or USER, for STEPS), values, and where each one goes (**Add a target**). A plugin's knobs can be targets too.

### Previewing

**Space** plays the selected scene here. With **Loop** on it repeats; off, the next scene follows. The preview plays samples, tempo, key, trims, fades and the mixer. It doesn't imitate the S-4's effects, sends, modulators or plugins (a plugin synth is silent here, and a plugin effect passes the sound through); for those, [play it on the S-4](#7-hearing-it-on-the-s-4).

### The Project menu

| | |
|---|---|
| Export to the S-4 · Open a project from the S-4… · Choose the S-4 folder… | Write to and read from the S-4's drive. See [Moving projects](#8-moving-projects). |
| USB stick for the S-4… | Gets a USB stick ready for the s4tools auto-backup, which copies every project onto the stick when it is plugged into the S-4. It works only on an S-4 that has the auto-backup installed: an unofficial add-on that needs the Launcher, like the tools in [§13](#13-tools-that-run-on-the-s-4-advanced). A stock S-4 copies nothing to the stick. [device/autobackup](https://github.com/oneslywriter/s4tools/blob/main/device/autobackup/README.md) says more. |
| New project | Starts over. Export or back up first if you want to keep the current one. |
| Project settings… | The S-4 project's own settings, written into the export: inputs, MIC GAIN, track MIDI channels, record quantisation, what keeps running, POST RECORD ACTION, scene changes, KEEP SAMPLE / PARAMS, which tracks play on load, and the names of the PERFORM macros. |
| Perform: macros and modulators… | Macro values, what each macro moves, and the four Perform modulators. |
| Mix modulators… | The four modulators that move the mixer. |
| Import an S-4 project folder… · Import a project zip… | Bring in an S-4 project, a zip of one, or an s4tools backup. |
| Export as a zip for the S-4… · Back up for s4tools… | Download the project. |
| Clear out unused samples | Removes stored samples that no scene uses. |

---

## 6. The Library

The Library on the left of Build is for finding samples.

- **Folder…** picks a folder on your computer; dropping a folder onto the Library works too.
- Type in **Search** to narrow the list.
- **Click** a file to listen. Click it again, or press **Esc**, to stop.
- **Drag** a file onto a lane to load it, or point at it and use the **1–4** buttons.

Browsers don't let a page keep a folder open between visits, so you choose it again next time. The library button at its top folds the panel away.

---

## 7. Hearing it on the S-4

**Play on** in the toolbar chooses where the preview plays:

- **The S-4 › Its tracks:** each track plays into its own S-4 track, so you hear the S-4's real effects and mixer. First set the MATERIAL of all four tracks to **BYPASS** on the S-4: a track in BYPASS plays whatever arrives on its USB input. **Send each scene's effects over MIDI**, in the same menu, sends GRANULAR, FILTER, COLOR and SPACE whenever a scene starts.
- **The S-4 › Its main out:** the mix as you hear it in the browser, straight out of the S-4. No BYPASS needed.
- **This computer:** your speakers, headphones or any other output.

The first time, the browser may ask for the microphone, only so it can show the outputs' names.

Nothing from the S-4? While the preview plays on it, **Test** in the menu beeps on T1 to T4 and then the main out. If the beeps land on the wrong tracks, choose the other channel order below it.

**On a Mac or Linux, run Test before you rely on it.** [Torso's USB audio table](https://docs.torsoelectronics.com/s4/miscellaneous/usb-audio-interface) gives two orders. What the S-4 sends to the computer: the main out on 1/2, T1 on 3/4 … T4 on 9/10. What it takes from the computer, which is what Play on the S-4 uses: T1 on 1/2 … T4 on 7/8, the main out on 9/10. s4tools measured that second order on Windows and uses it there. On a Mac or Linux it assumes the S-4's own numbering instead (the main out on 1/2, T1 on 3/4 … T4 on 9/10), which nobody has measured there and which Torso's table makes unlikely. If the beeps land one track off, choose **T1 = 1/2 … T4 = 7/8, master 9/10**. The pre-click's click on the S-4 uses the same setting, so choosing the order here sets it for both.

If [audio routing](#audio-routing) on the S-4 (untested) moves its USB inputs, Play on and the click on the S-4 may land elsewhere; s4tools says so when they start.

Keep your speakers, not the S-4, as the computer's default output: system sounds would go to the S-4 too, and a sound that stops abruptly can leave it buzzing on track 1.

---

## 8. Moving projects

### Onto the S-4

1. Put the S-4 in **USB storage mode**; it shows up as a drive.
2. Press **Export** in the toolbar.
3. The first time, choose the S-4's drive itself (the one with **PROJECTS** and **SAMPLES**) and let the browser edit it. s4tools remembers it. Choosing the PROJECTS folder also works, but not for a project that uses plugins: they go next to PROJECTS, not inside it.
4. The project is written as `NAME.s4project`. Names are up to 12 capitals, digits, spaces, `_` or `-`. An existing project is never overwritten; you are asked for another name.
5. Eject the drive, leave USB storage mode, and open the project on the S-4.

Samples are written as 48 kHz, 24-bit WAV. TAPE and POLY tracks share the S-4's 36 sample buffers per project, and the export warns you if the project needs more. A project that uses [plugins](#9-plugins) puts them on the drive too.

### Off the S-4

**Project › Open a project from the S-4…** lists the projects on the drive and brings in the one you choose, samples included. Some of a project isn't shown in Build (its MIDI and audio settings, routings and more). Those parts stay in the project, and Export puts them back exactly as they were.

### Files

- **Export as a zip for the S-4…** downloads a zipped `NAME.s4project` folder. Unzip it into the S-4's PROJECTS folder.
- **Back up for s4tools…** downloads the project with its samples, for **Import a project zip…** here or on another computer.

---

## 9. Plugins

The **Plugins** view puts the s4tools plugin pack onto the S-4: three synths and a drum synth, sixteen effects (five of them convolution reverbs), and a modulator. They are Pure Data patches that the S-4 runs as **USER** devices once its experimental mode is on. Torso hasn't documented that mode and doesn't support it. It is one empty file on the S-4's drive, and deleting it turns it off. The [plugin guide](https://github.com/oneslywriter/s4tools/blob/main/plugins/README.md) lists every plugin's knobs. [slywriter.net/s4tools/#plugins](https://slywriter.net/s4tools/#plugins) opens this view.

### Installing

1. Put the S-4 in **USB storage mode**.
2. In **Plugins**, press **Install**. The first time, choose the S-4's drive itself (the one with PROJECTS and SAMPLES) and let the browser edit it.
3. s4tools writes each plugin into the drive's `PLUGINS` folder and adds the experimental-mode file at its top. Each plugin then shows **installed**, **update** (the drive has another version) or **not installed**.
4. Eject the drive, leave USB storage mode, and switch the S-4 off and on. It looks for plugins only when it starts.

The view shows each plugin's picture as the S-4 draws it, and **Listen** on the picture plays a few seconds of it, rendered on the S-4 by the plugin itself (an effect's demo plays its loop dry for 4 seconds, then through the effect). In a browser without folder access (Firefox and Safari), download the pack as a zip instead. Unzip it and copy its `PLUGINS` folder and the experimental-mode file to the drive's top folder; if the drive has a `PLUGINS` folder already, copy the `S4T_*` folders into it.

### On the S-4

- **Pick one:** hold **CTRL** and press a slot's button (MATERIAL, GRANULAR, FILTER, COLOR or SPACE). Still holding CTRL, press it again until **USER** is highlighted (once more in GRANULAR, COLOR and SPACE), then let go. The PATCH BROWSER opens: **triangle** opens the USER folder, the **SELECT** knob moves to a plugin, and **triangle** loads it.
- **Swap it:** **CLEAR + triangle** on the plugin's page opens the browser again.
- **A knob's default:** hold **CLEAR** and turn the knob.
- The synths go in MATERIAL and play from **MIDI notes on the track's channel**. The effects go in the other four slots. STEPS is a modulator: **MOD** + a shape button, then **triangle** and USER.
- The **triangle** button on a plugin's page freezes VERB, CLOUD and FREEZE, and holds DELAY's loop.

Picked by hand, a plugin's knobs show their minimum on the S-4's screen, since the S-4 starts every knob there. The plugins keep their own starting values anyway until you turn a knob; the first turn jumps the value to where the knob is.

### In Build and Live

- **Build** offers the plugins as **USER** devices in each slot, with every knob set to a sensible value. Writing the project to the S-4 installs the plugins it uses, so it opens with the knobs as you set them. One exception: if every knob of a plugin is at its minimum or 0, the plugin can't tell the project from a fresh pick and plays its own starting values (a Mix of 0 with the other knobs where Build sets them plays as stored) ([known issues](https://github.com/oneslywriter/s4tools/blob/main/plugins/README.md#known-issues-and-limits)).
- In **SPACE**, s4tools sends only a plugin's first 10 knobs: knobs 11-16 would be on CC 120-125, which MIDI keeps for channel messages. Build still stores all 16.
- **Live** shows a plugin's knobs by name and turns them over MIDI. With a controller, keys you haven't learned play the picked track (**Play notes on the S-4**), so you can play the synths from s4tools. Switching a plugin effect off in Live sets its Mix to 0, which passes the sound dry, though TAPE still delays it 8 ms and most effects still round off peaks above about -1 dBFS (CHORUS -2 dBFS).

### Your own reverb

The last section of **Plugins** turns a reverb's impulse response of your own (a WAV, or any sound file the browser can open, up to 12 s) into a plugin like the pack's reverbs. Choose the file, give it a name, and set where its six knobs start: Mix, Pre, LoCut, HiCut, Width (for a stereo IR) and Level. **Listen** plays it on the drum demo in the browser; **Install** writes it to the S-4's drive in USB storage mode, and **Download** gives it as a zip. It runs the pack's reverb engine, and **Install all** keeps that up to date in it. Live and Build know the reverbs you made in that browser, and those **Check the S-4** finds; a project from Build expects them on the S-4 already.

### When a plugin doesn't work

**No USER in the menu, or the plugin isn't in the browser.** The experimental-mode file is missing, or the S-4 wasn't restarted after installing. Put the S-4 in storage mode and check **Plugins**, then switch the S-4 off and on.

**A synth stays silent.** It plays only from MIDI notes on its track's channel (1–4 for tracks 1–4, unless the project sets others). If you've turned its Level, it jumped near 0 on the first turn: turn it up. The filter can also silence it: FM goes quiet with Reso at 0, Env at 1 or Cutoff at 1, SYNTH with Reso at 0 and Cutoff high, and WAVE nearly so at Cutoff 1. The first turn of a knob jumps near its minimum, so one touch of FM's Reso does it: turn Reso up a little or Cutoff down.

**A project's plugins pass the sound through dry** and their page is blank. Experimental mode is off. Install the pack again, or put the file back, and restart.

**STEPS doesn't move anything.** Its Amount is at 0: turn it up. Picked by hand, STEPS starts at Amount 1, but a project that stores some of its knobs may hold Amount at 0.

**DELAY or STEPS is out of time.** No clock reaches a plugin on the S-4. Set its BPM knob to the project's tempo.

**A plugin still sounds like the old version.** The S-4 keeps a loaded plugin until it restarts or the project is loaded again, and a convolution reverb's compiled part until it restarts. The pack of 2026-12-19 changes that compiled part, so switch the S-4 off and on after installing it, and press **Install all** to give a reverb you made the new one.

**A project saved with an older pack sounds louder or wetter.** Until 2026-12-19 several effects took 3-6 dB off the sound they got; now they keep its level. A project keeps the values it stored, and nothing converts them: at their starting values COMB, CLOUD, CHORUS and SHIFT play about 3-5.5 dB louder (CLOUD wetter too), VERB at Mix 0.3, where it used to start, about 3 dB louder, and DELAY at Mix 0.35 puts its first repeat as loud as the dry sound (0.2, where it starts now, gives the old balance). FM plays about 5 dB quieter at the same Level, and DRUM's hats much louder. Turn the knob or the track to match.

**The S-4 clicks.** For about 20 seconds after it starts it does anyway. If it keeps clicking, take a plugin off the busiest track. The S-4's debug mode shows its load.

### Turning them off and removing them

- **Experimental mode off:** put the S-4 in USB storage mode, delete `__torso_experimental_mode__` from the top of the drive, eject it, and switch the S-4 off and on. USER, MODES and BLEND are gone then, and projects that use plugins play those slots dry until the file is back.
- **Removing the plugins:** delete the `S4T_*.torsoplugin` folders from `PLUGINS` the same way. Installing changes nothing else on the S-4, but for the compiled part of a reverb you made in s4tools, which gets the pack's.

**If the S-4 app won't start after installing:**

1. Switch the S-4 off and on once more.
2. If it still doesn't start, reach the drive without the app through Torso's [recovery mode](https://docs.torsoelectronics.com/s4/system-management/recovery-mode/): with the power cable out, connect the S-4 to the computer over USB, hold **CTRL** and plug the power in. It shows Recovery Mode and goes into USB storage mode. Delete the file and the `S4T_*` folders as above, eject the drive, and switch the S-4 off and on.
3. If it still won't start, [Getting back to a working S-4](https://github.com/oneslywriter/s4tools/blob/main/docs/S4-SAFETY.md#getting-back-to-a-working-s-4) has the further steps, down to installing the S-4 OS again, and [Getting help](#getting-help) says where to ask.

### After an S-4 OS update

An update normally keeps the S-4's drive, so the plugins and the experimental-mode file stay and the S-4 loads them again. A major update can ask you to clear the drive first, as the one from OS 1 to OS 2 did: then they go with everything else, and you install them again. The pack was made and tested on S-4 OS 2.2.0, and an update may change experimental mode or the plugin format. Before you update, copy the `PROJECTS` and `SAMPLES` folders off the S-4 in storage mode. If plugins stop working afterwards, or projects that use them won't open, [report it](#getting-help) with the new OS version.

MIDI feedback, threshold REC on the S-4 ([§13](#13-tools-that-run-on-the-s-4-advanced)) and the other tools that run on the S-4 itself ([Inside the S-4](https://github.com/oneslywriter/s4tools#inside-the-s-4) in the README) live on its system partition. An update removes them along with the Launcher, and puts back the stock SSH settings. Install them again if you need them.

---

## 10. Settings

The sliders button at the top right. The categories down the left side each open their own page; Settings opens on the one you used last.

| | |
|---|---|
| **MIDI ports** | **S-4 output / S-4 input**: the MIDI ports. Left alone, s4tools finds the S-4 by name ("MIDI function" on Windows). **Controllers**: the inputs Learn and your control maps listen to. **MIDI feedback**: whether the S-4 answers with [MIDI feedback](#midi-feedback), and what that gives; **Check** asks again. |
| **Scenes and transport** | **Scene channel**: the channel for program changes (16 unless you changed it on the S-4). **Start / stop**: note C0 on channel 16 (the default), or MIDI start / stop. **Follow the project**: picking a scene in Live shows its values from the Build project. **Resend**: sends every value in Live to the S-4. |
| **Theme** | s4tools is drawn like the S-4's display. The four tracks are told apart by the shapes of the S-4's track keys: triangle, square, hexagon and circle. **Colours:** Black and White (the S-4's screen and its white theme), Paper (light), Night (dark), Mono and Chalk (shades of grey), Slate and Meadow. System picks Black or White to match your computer. |
| **MIDI monitor** | What went out and came in, newest first. |
| **Experimental** | **Audio routing** (untested on the S-4): which S-4 signal each USB channel carries, through [MIDI feedback](#midi-feedback) on the S-4. Usable once the S-4 answers with MIDI feedback 1.2.0. See [Audio routing](#audio-routing). |
| **About** | What s4tools is, that it is unofficial and comes without warranty, the version this page runs, and links to the guide, the license, the source, the issue tracker and Ko-fi. The s4tools name at the top left opens it too. |

**Keys:** **Space** starts and stops the S-4 in Live and the preview in Build. In Live, **L** toggles Learn and **1–4** pick a track. **Esc** ends Learn and closes menus and windows.

---

## 11. When things go wrong

**No S-4 found** (an empty ring on Settings). The S-4 isn't plugged in, or another program holds its MIDI port. Close your DAW and other MIDI software, check the cable, and if needed choose the port under **Settings › MIDI ports › S-4 output**.

**MIDI blocked or missing** (an empty ring on Settings). The browser blocked MIDI. Allow it in the site settings (the icon left of the address), then press **Try again** in Settings. Safari has no Web MIDI. Firefox has had it since version 108, but asks you to install a site-permission add-on first. s4tools is built and tested for Chrome and Edge. Installing plugins also needs folder access, which Firefox and Safari lack, so there the Plugins view offers the pack as a zip.

**The S-4 didn't reply** (an empty ring on Settings). The S-4 didn't answer a start or stop. This happens after it has dropped off USB: the browser can hold on to a dead connection that still looks alive. s4tools reopens MIDI by itself, so try once more; if it still fails, reload the page. Otherwise make sure the S-4 isn't in USB storage mode, plug it in again, or restart the browser.

**Knobs do nothing.** Switch on CC CONTROL on the S-4, and check that the device pane names the device the S-4 really has.

**Live doesn't follow knobs turned on the S-4.** A stock S-4 doesn't send them; [MIDI feedback](#midi-feedback) does.

**Scenes don't change.** Switch on PROGRAM CHANGE on the S-4, and check the scene channel in Settings.

**No tempo in the header.** Switch on SYNC OUT on the S-4. The tempo shows while it plays.

**The meter stays flat.** Allow the microphone for the page, and check the input (the arrow by the meter). A track that only listens to its input needs its monitor on to reach the main out.

**No click in the pre-click.** The default output may be the S-4 itself. Choose your speakers or headphones in the pre-click menu, or the click on the S-4.

**Nothing on the S-4's tracks.** Their MATERIAL must be in BYPASS. **Test** in the Play on menu beeps on each track.

**A sample says Missing.** This browser no longer has the file, because the site data was cleared or the project came from somewhere else. Drop the file on its lane again.

**Export can't find the S-4.** Put it in USB storage mode, then use **Project › Choose the S-4 folder…** and pick PROJECTS again.

**A plugin is missing, silent or out of time.** See [When a plugin doesn't work](#when-a-plugin-doesnt-work).

**The S-4 won't start after installing plugins, or plugins act up after an S-4 OS update.** See [Turning them off and removing them](#turning-them-off-and-removing-them) and [After an S-4 OS update](#after-an-s-4-os-update).

**A clip you deleted on the S-4 keeps coming back.** The S-4 can leave a deleted clip's file in the project and load it again. When you open such a project, the report says so and Build leaves the file out, so exporting the project under a new name fixes it. [More ways to fix it](ghost-clips.html).

### Getting help

If nothing here helps, look through the [open issues](https://github.com/oneslywriter/s4tools/issues) on GitHub, or [open one](https://github.com/oneslywriter/s4tools/issues/new/choose). Say:

- the browser and its version, and the computer's OS;
- the S-4's OS version (**CONFIG › SYSTEM › FIRMWARE VERSION** on the S-4) and the s4tools version (**Settings › About**);
- which view, what you did, what happened and what you expected;
- whether experimental mode and the plugins are installed on the S-4, and any of the [tools that run on the S-4](#13-tools-that-run-on-the-s-4-advanced).

Torso Electronics doesn't support s4tools, so Torso's support can't help with it. A security problem goes to the owner privately: see [SECURITY.md](https://github.com/oneslywriter/s4tools/blob/main/SECURITY.md).

---

## 12. What it can't do

- **Read the S-4's knobs**, unless the S-4 has [MIDI feedback](#midi-feedback). A stock S-4 sends nothing when they turn, so Live shows what was sent, or the Build project's values with Follow the project on.
- **Follow MAIN.** An S-4 project doesn't store it, so it stays where Live last set it.
- **Change devices, modulator types or routings over MIDI**, or truly bypass a device. Build writes all of these into the project file instead.
- **Record a single track.** Chrome passes on only the main pair of the S-4's USB channels. [Audio routing](#audio-routing) on the S-4 (untested) can put a track on that pair instead.
- **Catch the very start on the S-4.** A take on the S-4 started by sound begins about 45 ms late; record to the PC to keep everything, or, for T1-T4, use [threshold REC on the S-4](#threshold-rec-on-the-s-4) (untested).
- **Sound exactly like the S-4 in the browser.** The preview leaves out the effects, sends and modulators. Playing on the S-4's tracks adds the effects (sent over MIDI); sends and modulators need the export.
- **Keep your work outside this browser** unless you back it up.

---

## 13. Tools that run on the S-4 (advanced)

Everything above works with a stock S-4. Two optional tools run inside the S-4 itself and let s4tools do more with it. They are unofficial and unsupported: Torso doesn't make or support them, and like the rest of s4tools they come without warranty. They change the S-4's system, so use them at your own risk.

They need the **Launcher**, a third-party loader that installs packages on the S-4. [Its project on GitHub](https://github.com/desolationjones/s4launcher) explains it and how to install it. s4tools doesn't support the Launcher or take responsibility for it.

On an S-4 that has the Launcher, each tool is set up from a computer over SSH (a remote login to the S-4), and its README on GitHub says how. Threshold REC has to be built first: there is no ready-made copy yet. The Launcher lists them under **Options › Installed libraries**, where they can be removed. An S-4 OS update removes them along with the Launcher. If the S-4 won't start properly, Torso's [recovery mode](https://docs.torsoelectronics.com/s4/system-management/recovery-mode/) (hold **CTRL** at power-on) runs none of them, and [Getting back to a working S-4](https://github.com/oneslywriter/s4tools/blob/main/docs/S4-SAFETY.md#getting-back-to-a-working-s-4) says what to do next.

### MIDI feedback

On its own the S-4 sends nothing when you turn its knobs or load a scene on it, so Live and your controllers keep the old values. The next time one of them moves that knob, the sound jumps back to where they had it.

With MIDI feedback, the S-4 sends out what changes on it, so everything connected keeps up:

- **A knob turned on the S-4** moves in Live, and on a controller with motorised faders or LED rings on the S-4's MIDI jacks. The next touch carries on from there.
- **A scene or project loaded on the S-4** brings Live back in sync. After a project load that can take about 20 seconds. Loads haven't been checked on the S-4 yet.
- **A controller on the S-4's MIDI jacks and s4tools follow each other:** turn one, and the other shows it.
- **A controller on the computer** with **Catch** on ([Control maps](#control-maps)) lets go when a knob moves on the S-4, and takes over again once it reaches the new value.
- **When s4tools connects**, it asks for every value at once, so Live starts from the S-4's real settings.

It covers the devices' knobs and the mixer. Modulators, the Perform macros, MAIN and some rate and time knobs aren't covered yet. **Settings › MIDI ports › MIDI feedback** says whether the S-4 answers with it, and **Check** asks again.

A knob turned on the S-4 (track 1's level) and a controller on the MIDI jacks were tested with an earlier version (2026-11-30). The current version, 1.2.0, which answers Settings' Check, arms threshold REC and also keeps the [audio routing](#audio-routing), hasn't run on an S-4 yet.

**What it changes.** A service starts with the S-4 and sits between the S-4 app and its two MIDI ports, USB and the MIDI jacks. What comes in still reaches the app, apart from the few messages s4tools uses to talk to the service (on channel 14). It also sends CCs out of the MIDI jacks: what the computer sends, the S-4's own knob changes, and every value at start-up and after a project load. A synth on the MIDI out that listens on channels 1-4 or 16 gets them too. It reads the app's knob values from its memory without changing them. Once you apply an [audio routing](#audio-routing) (untested), it also changes the connections of the USB audio channels you set. Installing or removing it restarts the S-4 app, which loses an unsaved project, so save first. To turn it off, remove it in the Launcher (**s4tools MIDI feedback**, or **s4tools MIDI bridge** for an older version), or switch it off without removing it ([its README](https://github.com/oneslywriter/s4tools/blob/main/device/midi-bridge/README.md#turn-off-or-remove) says how). Threshold REC on the S-4 stops with it. Setup: [device/midi-bridge](https://github.com/oneslywriter/s4tools/blob/main/device/midi-bridge/README.md).

### Threshold REC on the S-4

**Untested on the S-4.** The program was tested on the S-4 on 2026-12-06. Arming it from s4tools hasn't run on an S-4 yet.

From the computer, a take that sound starts on the S-4 misses about the first 45 ms: the sound travels to the computer, and REC travels back ([Threshold](#threshold)). Threshold REC on the S-4 listens at the S-4's inputs, inside the S-4, and presses REC itself. For a track it also holds the track's input back by 43 ms while it waits (the pre-roll), so REC lands before the sound reaches the track. With the pre-roll, all 14 test takes (2026-12-06) had the whole sound.

It needs MIDI feedback. Once the S-4 reports it, the recorder offers it:

1. Choose **Threshold**, then a track or **MAIN** with the **→** button.
2. In the same menu, choose **Listen for sound › On the S-4, at its inputs**. The button then reads **→ T1 · S-4**, or the target you chose.
3. Set the **Threshold** and **Stops after**, and press **Arm**. It starts the S-4 if it is stopped.

**Settings and limits.**

- The threshold applies at the S-4's inputs, not to the main out the meter shows, so the same setting can trigger differently.
- As for any take on the S-4, set its TRACK RECORD (or MAIN RECORD) quantisation to **NONE**.
- MAIN has no pre-roll, so a MAIN take can still miss the start: track takes without the pre-roll missed 3-26 ms (2026-12-06). MAIN REC hasn't been tried on the S-4.
- Changes made while it is armed apply at the next arm.

**What it changes.**

- Nothing runs until you arm it.
- While armed, the track hears its input 43 ms late. It gets it back when the run ends.
- Closing the tab that armed it stops it. It ends by itself if s4tools goes quiet for 90 seconds (a crashed tab, a sleeping computer), the USB connection goes, or the S-4 app restarts. A take never runs longer than 10 minutes.
- It can't see the S-4's REC. If a take stops on the S-4 (by hand, or an empty TAPE filling at 30 seconds), the next REC it sends starts a new take: stop that one on the S-4.

To turn it off, remove it in the Launcher (**s4tools threshold REC**), or switch it off without removing it ([its README](https://github.com/oneslywriter/s4tools/blob/main/device/thresh/README.md#turn-off-or-remove) says how). Setup: [device/thresh](https://github.com/oneslywriter/s4tools/blob/main/device/thresh/README.md#armed-from-s4tools-untested-on-the-s-4).

### Audio routing

**Untested on the S-4.** It hasn't run on an S-4 yet.

Audio routing is ported from Audio Routing in [s4launcher](https://github.com/desolationjones/s4launcher) by desolationjones (MIT License).

The S-4 has ten USB audio channels each way. Audio routing chooses which signal each channel to the computer carries: the main out, one side of a track (after or before the mixer), the S-4's input, or silence. It also chooses where each channel from the computer goes in the S-4: a track's USB input, a track's audio input, straight into the main mix, or nowhere. A channel left on **Factory** stays as the S-4 app connects it. With **Tracks first**, for example, a program on the computer that records all ten channels gets each track on its own pair.

It needs [MIDI feedback](#midi-feedback) 1.2.0 on the S-4. In s4tools, open **Settings › Experimental › Audio routing**. **Check** asks the S-4. Until the S-4 answers with 1.2.0, the page says what it needs and sends nothing.

1. Pick a preset, or choose a signal for each channel:
   - **Tracks first:** T1-T4 on USB out 1-8, the main out on 9-10.
   - **Main first:** the S-4's own layout (the main out on 1/2, T1-T4 on 3-10), kept in place.
   - **Factory:** every channel back to how the S-4 app connects it, both ways.
2. Tracks first and Main first set only the USB outs. A channel you have changed is marked, and **Revert** goes back to what the S-4 has.
3. Press **Apply**. The S-4 saves the table and keeps it from then on: when the S-4 app reconnects its audio, and after a restart. The page shows what the S-4 reports, such as applied, or still starting on the S-4.

**The Launcher's own Audio Routing.** The Launcher has an Audio Routing app of its own, which this is ported from. While its service runs on the S-4, s4tools' routing changes nothing there, and Settings says so. To use s4tools' routing, turn that service off: remove the Audio Routing app in the Launcher's menu (MOD + HEXAGON on it), or stop its service over SSH with `/etc/init.d/S29zaudio-routing stop`, which lasts until the S-4 restarts. s4tools notices within a few seconds, with nothing to reinstall. Stopping the service or removing the app doesn't undo the connections it made, though: until the S-4 restarts, a channel s4tools leaves on **Factory** can still carry the Launcher's routing, and s4tools doesn't know it. So after removing the app, save, then switch the S-4 off and on before you use s4tools' routing. If you stopped it over SSH, a restart starts it again, so instead give each channel the Launcher changed a choice other than Factory in s4tools (**Main first** does that for every USB out).

**What it means for s4tools.** s4tools doesn't follow the routing:

- The [recorder](#4-recording) hears USB out 1/2. That is the main out unless a routing moves it, and the bar then names what it hears.
- [Play on the S-4](#7-hearing-it-on-the-s-4) and the pre-click's click on the S-4 send to the USB inputs as the S-4 connects them by default. When a routing has moved a USB input, each says so when it starts.

**What it changes, and turning it off.** It changes only the connections of the USB channels you set. **Factory** puts back the S-4 app's own connections for the channels s4tools set, and nothing runs for it on the S-4 then. `/persistent/s4-routing.off` switches it off without a reboot, and the S-4 app's own connections come back within seconds. Removing MIDI feedback puts them back too. If audio routing stops unexpectedly on the S-4, the page says so, and the last routing may still be in place until MIDI feedback starts it again: **Factory** and **Apply**, or the off file, put back the S-4 app's own connections then too. MIDI feedback's README, through the setup link under [MIDI feedback](#midi-feedback), has the details.

**Not included:** the Launcher's USB audio click fix, its better interface audio, keeping the S-4's sound cards first, and its routing slots.

---

s4tools is free and open source under the MIT license. The source is on [GitHub](https://github.com/oneslywriter/s4tools).

What s4tools keeps in this browser, and what the web server sees: the [privacy notice](https://slywriter.net/s4tools/docs/privacy.html).
