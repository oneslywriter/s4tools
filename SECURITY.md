# Security

s4tools is a web page, a plugin pack for the Torso S-4, and tools that run on the S-4 as root. This page says how to report a security problem and what is in scope.

## Reporting a problem

Don't describe a security problem in a public issue: other people's S-4s may be open to it until it is fixed.

On GitHub, open this repository's **Security** tab and use **[Report a vulnerability](https://github.com/oneslywriter/s4tools/security/advisories/new)**. Only the owner, [oneslywriter](https://github.com/oneslywriter), sees that report.

If you can't use it, [open an issue](https://github.com/oneslywriter/s4tools/issues/new) titled "Security contact" that asks for a private way to send a report, with no details of the problem in it. The owner answers there with one.

Say what is affected, how to reproduce it, and what someone could do with it. The S-4's OS version (CONFIG › SYSTEM › FIRMWARE VERSION on the S-4) and the s4tools version (Settings › About in the app) help.

## In scope

- **The site**, [slywriter.net/s4tools](https://slywriter.net/s4tools/): the app, the guide, the ghost-clips page and the threshold REC page, and how they are deployed (`.github/workflows/`, `deploy/`).
- **The app** (`index.html`, `css/`, `js/`). It uses Web MIDI, the microphone, and write access to the folder you choose, usually the S-4's drive. Build's **USB stick for the S-4…** writes sticks for the S-4's auto-backup.
- **The plugin pack** (`plugins/`): Pure Data patches that run inside the S-4's audio engine, and what Install writes to the drive.
- **The tools that run on the S-4** (`device/`). They run as root, as Launcher packages or over SSH, and some install services that start at every boot. MIDI feedback 1.1.0 and later takes threshold-REC commands over USB MIDI: any program on the computer that can send MIDI to the S-4 can arm or stop threshold REC (press REC, and hold a track's input back while armed); it can't run code.
- **The scripts you run on your computer**, such as `tools/s4doctor.py` and `device/backup/s4-backup.sh`. `tools/s4net.py` connects s4tools to the S-4 over the network: it logs in as root with your SSH key and serves the page to this computer only. While it runs, any program on this computer can use it to play the S-4 and to read its drive and write to `PROJECTS`, `PLUGINS` and `SAMPLES`; web pages from other sites can't.

The S-4 itself is Torso's: its OS, its app, its root password login, and the stick hook that runs a script from a USB stick as root ([S4-DEVICE-MAP.md](docs/S4-DEVICE-MAP.md#16-ways-to-run-your-own-code), §16). Report problems in those to Torso Electronics, and problems in the Launcher to [its project](https://github.com/desolationjones/s4launcher). Where s4tools makes one of them worse, it is in scope here.

## Root SSH on the S-4

The tools in `device/` need SSH access to the S-4 as root. Stock, its `sshd` allows root login with a password (`PermitRootLogin yes`, [§11 of the device map](docs/S4-DEVICE-MAP.md#11-network)). On Wi-Fi, anyone on the same network who knows the root password gets root on the S-4. That password comes with the OS image (an update puts it back), so it is most likely the same on every S-4: treat it as known. Root has every project and sample on the S-4. Before you use these tools over Wi-Fi:

- log in with a key and turn root password login off. [S4-SAFETY.md](docs/S4-SAFETY.md#ssh-and-wi-fi) has the steps. Keep the key in `/persistent/authorized_keys`: the S-4 copies it to `/root/.ssh/authorized_keys` at every boot, and it survives an OS update;
- turn password login off again after each OS update, which brings back the stock SSH settings and root password;
- join only networks you trust.

Never share a full backup of the S-4 (`device/backup`): it holds the Wi-Fi password, Torso's update key and the S-4's SSH host keys.

The app and the plugins don't need SSH, unless you use them over the network (`tools/s4net.py`). Otherwise they work over MIDI and USB storage mode.
