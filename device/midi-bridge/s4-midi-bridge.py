#!/usr/bin/env python3
"""s4-midi-bridge: MIDI feedback for the S-4 (the s4tools MIDI bridge). The S-4 sends out what changes on it, so
s4tools and controllers keep up.

The bridge sits between the S-4 app and its two MIDI ports. The S-4 app opens its USB MIDI port ("f_midi") and its
TRS MIDI port ("Serial MIDI 0-0") by name, through `amidi -l`. With this bridge running, /bin/amidi hands the app
two virtual ports instead (snd-virmidi devices 0 and 1), and the bridge owns the real ports:

    computer (USB) <-> real f_midi          <-> bridge <-> virtual dev 2 <-seq-> virtual dev 0 <-> S-4 app
    TRS jacks      <-> real Serial MIDI 0-0 <-> bridge <-> virtual dev 3 <-seq-> virtual dev 1 <-> S-4 app

Everything passes through unchanged. In addition, a CC that comes in on one real port is also sent out of the
other one (the echo), so a controller on the TRS jacks and s4tools on the computer each see what the other
changed.

The S-4 app itself sends no CC when its own knobs turn. So the bridge also reads the app's parameter values
from its memory (s4mem.py, read-only) and sends a CC out of both ports when one changes on the S-4. After each
look that works (at boot, after an app restart, after a project load moved the objects) it sends every value it
reads, unasked.

DISC, TAPE and POLY share their CC numbers, so only the material a track has loaded sends its values. The
bridge reads each track's choice as well and tells s4tools on USB, never on TRS (CC 102-105 below). A switch
sends that, then the new material's values. The other slots' choice isn't read: MOSAIC, RING, DEFORM and VAST
values are sent even while a plugin, MODES or BYPASS is in their slot.

A Tune Request (0xF6) from either real port asks for everything at once: the bridge answers on that port with
the current value of every parameter it reads from the app's memory, as CCs, and the app never sees the request.
On USB the answer starts with the hello block below. s4tools sends it when it connects, so it shows the S-4's real
settings straight away. CCs that came in from a controller aren't repeated: a scene or project load on the S-4 may
have changed them since, unseen by the bridge. (Web MIDI can send 0xF6 without SysEx permission, and the S-4 has
no use for it.)

Talking to s4tools: channel 14 (FB_CH), on the real USB port only. The S-4 maps no CC on channel 14 by default
and none below CC 14 on any channel. README.md has the details and the timing.

    out of USB, never TRS, never into the app
      CC 102-105  track 1-4 material: 0 DISC, 1 TAPE, 2 POLY, 3 USER, 4 BYPASS
      CC 106      hello: the protocol version (1; 1.2.0, which had audio routing, sent 2)
      CC 107      memory reading: 0 off, 1 the S-4 app isn't running, 2 looking, 3 reading, 4 couldn't read
      CC 108      threshold REC: 0 not installed (or MIDI feedback is stopping), 1 switched off, 2 ready,
                  3 armed, 4 recording
      CC 109      the run's target, 0 MAIN, 1-4 T1-T4 (before 108, while it is 3 or 4)
      CC 110      an event (threshctl.py), before the 109/108 it led to
      CC 116-119  where a DISC's START or LENGTH, or a TAPE's LENGTH, is on its grid (region_msg())
    into USB, from s4tools: commands as register writes (threshctl.Control)
      CC 3        select register 0-3
      CC 9        write the selected register: 1 target, 2 threshold (-dB), 3 Stops after (half seconds);
                  register 0 is the command: 1 arm, 2 stop, 3 keepalive

The hello block is 106, 107, then 109 (while armed or recording) and 108. It leads the USB answer to 0xF6, and
goes out unasked whenever the bridge opens the real USB port. 107 goes out on every change, and 109/108 whenever
a run starts, starts recording or ends (an install or a switch-off shows in the next hello).

What the bridge keeps and passes on:
- from USB: 0xF6 is answered, never passed. Channel-14 CC 3 and 9 are commands: not into the app, not echoed,
  not stored. Everything else goes into the app, and CCs are echoed to TRS.
- from TRS: 0xF6 is answered, never passed. Everything else goes into the app, and CCs are echoed to USB, except
  channel-14 CC 102-119, which would look like the bridge's own reports there. TRS can't arm threshold REC.
- the REC notes of threshold REC don't pass through here: s4-thresh sends them through the ALSA sequencer
  straight to the app's USB input (--rec-dest), except the one the bridge sends after s4-thresh died mid-take.

A computer without the cable: the bridge listens on a Unix socket, NET_SOCKET, which only root on the S-4 can open.
s4tools' helper on the computer (tools/s4net.py) reaches it through SSH. While something is connected there, it is a
third real port, `net`, that works as USB does: the same hello, answers and commands, and CCs are echoed between all
three. One connection at a time: a new one takes over, since an old one may be left from a network that went away.
Nothing listens on the network itself.

Options (environment): S4MB_NET is the socket's path (empty: none). S4MB_ECHO=0 turns the echo between the ports off (values read from memory still go out of
both ports), S4MB_MEM=0 the memory reading. S4MB_USB / S4MB_TRS replace the real ports and S4MB_APP_USB /
S4MB_APP_TRS the bridge's virtual ports (device paths, for testing), and S4MB_APP the S-4 app's program file
(s4mem.py, for testing). Threshold REC (threshctl.py): S4MB_THRESH is the s4-thresh program
(/opt/launcher/apps/s4-thresh/s4-thresh), S4MB_THRESH_OFF its off file (/persistent/s4-thresh.off),
S4MB_THRESH_DELAY the pre-roll for T1-T4 in ms (42; 0 for none), S4MB_THRESH_IN its --in ports (for tests with
jackhit.py), S4MB_UDC the USB gadget's state file (the first /sys/class/udc/*/state).
"""
import json
import os
import queue
import re
import select
import signal
import socket
import struct
import subprocess
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))

LOG_PREFIX = "s4-midi-bridge:"


def log(*a):
    try:
        print(LOG_PREFIX, *a, file=sys.stderr, flush=True)
    except OSError:
        pass  # /tmp, where the log is, is full: MIDI goes on without it


# ---------------------------------------------------------------- MIDI parsing

def data_len(status):
    """Data bytes that follow a channel or system common status byte."""
    hi = status & 0xF0
    if hi in (0xC0, 0xD0):
        return 1
    if hi < 0xF0:
        return 2
    return {0xF1: 1, 0xF2: 2, 0xF3: 1}.get(status, 0)


class Parser:
    """Splits a byte stream into whole messages. Understands running status, SysEx and real-time bytes
    in the middle of other messages. Messages come out with their status byte."""

    def __init__(self):
        self.status = 0  # running status (channel messages only)
        self.buf = bytearray()
        self.sysex = None

    def feed(self, data):
        out = []
        for b in data:
            if b >= 0xF8:  # real time: passes straight through, even inside other messages
                out.append(bytes([b]))
                continue
            if self.sysex is not None:
                if b == 0xF7:
                    self.sysex.append(b)
                    out.append(bytes(self.sysex))
                    self.sysex = None
                    continue
                if b < 0x80:
                    self.sysex.append(b)
                    continue
                # another status byte ends an unterminated SysEx: drop it and go on
                self.sysex = None
            if b == 0xF0:
                self.sysex = bytearray([b])
                self.status = 0
                continue
            if b >= 0x80:
                self.buf = bytearray([b])
                self.status = b if b < 0xF0 else 0
                if data_len(b) == 0:
                    if b != 0xF7:
                        out.append(bytes(self.buf))
                    self.buf = bytearray()
                continue
            # data byte
            if not self.buf:
                if not self.status:
                    continue  # stray data byte
                self.buf = bytearray([self.status])
            self.buf.append(b)
            if len(self.buf) == 1 + data_len(self.buf[0]):
                out.append(bytes(self.buf))
                self.buf = bytearray()
        return out


DUMP_REQUEST = bytes([0xF6])  # Tune Request

FB_CH = MATERIAL_CH = 14  # MIDI feedback's own messages to and from s4tools (the docstring's table)
FB_STATUS = 0xB0 | (FB_CH - 1)
MATERIAL_CC = 102         # + track - 1
HELLO_CC, PROTO = 106, 1   # 1.2.0 sent 2 for its audio routing (CC 111-115), which 1.3.0 removed
MEM_CC, THRESH_CC, TARGET_CC, EVENT_CC = 107, 108, 109, 110
CTL_SELECT, CTL_WRITE = 3, 9  # s4tools' commands; MIDI 1.0 leaves both undefined, and the S-4 maps neither
REGION_CC = 116           # to 119; 111-115 were 1.2.0's
REPORTS = range(102, 120)     # kept for the bridge's reports to s4tools


def is_cc(msg):
    return len(msg) == 3 and (msg[0] & 0xF0) == 0xB0


def cc_key(msg):
    """(channel 1-16, cc) of a CC."""
    return (msg[0] & 15) + 1, msg[1]


def fb_msg(cc, v):
    return bytes([FB_STATUS, cc, v])


class Router:
    """Where each message goes. Ports: 'usb' and 'trs' (the real ones), 'net' (a computer over the network, while
    `net` is set: it goes into the app's USB port too), 'app_usb' and 'app_trs' (the bridge's ends of the app's
    virtual ports). handle() returns (port, bytes) pairs to write, plus (port, "dump")
    for a Tune Request and ("ctl", bytes) for a command from s4tools."""

    OTHERS = {"usb": ("trs", "net"), "trs": ("usb", "net"), "net": ("usb", "trs")}

    def __init__(self, echo=True):
        self.echo = echo
        self.net = False  # whether a computer is connected over the network
        # what both sides show, by (channel 1-16, cc): the last value that came in from one of them, or that
        # MemWatcher read from the S-4 and sent to both
        self.values = {}
        self.when = {}    # (channel 1-16, cc) -> time.monotonic() a CC last came in for it
        self.parsers = {p: Parser() for p in ("usb", "trs", "net", "app_usb", "app_trs")}

    def came_in(self, k, t, before=0.0):
        """Whether a CC for k, a (channel, cc), came in after time t or up to `before` seconds before it."""
        return self.when.get(k, -1e9) > t - before

    def handle(self, port, data):
        out = []
        for msg in self.parsers[port].feed(data):
            if port in self.OTHERS:
                if msg == DUMP_REQUEST:
                    out.append((port, "dump"))  # the main loop answers with every known value
                    continue
                fb = is_cc(msg) and msg[0] == FB_STATUS
                if fb and port != "trs" and msg[1] in (CTL_SELECT, CTL_WRITE):
                    out.append(("ctl", msg))  # a command from s4tools: not for the app or the TRS jacks
                    continue
                out.append(("app_trs" if port == "trs" else "app_usb", msg))  # into the S-4 app
                if is_cc(msg):
                    k = cc_key(msg)
                    self.when[k] = time.monotonic()
                    self.values[k] = msg[2]
                    if self.echo:
                        report = fb and msg[1] in REPORTS  # would look like the bridge's own to s4tools
                        out += [(o, msg) for o in self.OTHERS[port]  # echo to the other sides
                                if (o != "net" or self.net) and not (report and o != "trs")]
            else:
                out.append((port[4:], msg))  # the app's output to its real port
                if port == "app_usb" and self.net:
                    out.append(("net", msg))
        return out


# ---------------------------------------------------------------- ports

REAL_AMIDI = "/usr/bin/amidi"


def rawmidi_path(hw):
    """'hw:3,0' or 'hw:0,0,0' -> /dev/snd/midiC3D0"""
    parts = hw.split(":")[1].split(",")
    return f"/dev/snd/midiC{parts[0]}D{parts[1]}"


def find_ports():
    """(real usb, real trs, bridge usb, bridge trs) device paths."""
    names = {}
    try:
        txt = subprocess.run([REAL_AMIDI, "-l"], capture_output=True, text=True, timeout=5).stdout
    except Exception as e:  # noqa: BLE001
        log("amidi -l failed:", e)
        txt = ""
    virt = []
    for line in txt.splitlines()[1:]:
        f = line.split(None, 2)
        if len(f) < 3:
            continue
        hw, name = f[1], f[2].strip()
        if name.startswith("Virtual Raw MIDI"):
            virt.append(hw)
        else:
            names[name] = hw
    usb = os.environ.get("S4MB_USB") or (rawmidi_path(names["f_midi"]) if "f_midi" in names else None)
    trs = os.environ.get("S4MB_TRS") or (rawmidi_path(names["Serial MIDI 0-0"]) if "Serial MIDI 0-0" in names else None)
    vusb = os.environ.get("S4MB_APP_USB") or (rawmidi_path(virt[2]) if len(virt) > 2 else None)
    vtrs = os.environ.get("S4MB_APP_TRS") or (rawmidi_path(virt[3]) if len(virt) > 3 else None)
    return usb, trs, vusb, vtrs


class Port:
    """A raw MIDI device, reopened after errors (the USB gadget is rebuilt after storage mode)."""

    def __init__(self, name, path):
        self.name, self.path, self.fd, self.retry_at = name, path, None, 0.0
        self.dropped = 0

    def open(self):
        """True when this call opened it."""
        if self.fd is not None or not self.path or time.monotonic() < self.retry_at:
            return False
        try:
            self.fd = os.open(self.path, os.O_RDWR | os.O_NONBLOCK)
            log(f"{self.name}: opened {self.path}")
            return True
        except OSError as e:
            self.retry_at = time.monotonic() + 2
            if getattr(self, "_last_err", None) != e.errno:
                log(f"{self.name}: cannot open {self.path}: {e.strerror}; retrying")
            self._last_err = e.errno
            return False

    def close(self, why):
        if self.fd is not None:
            log(f"{self.name}: closed ({why})")
            try:
                os.close(self.fd)
            except OSError:
                pass
        self.fd = None
        self.retry_at = time.monotonic() + 1

    def read(self):
        try:
            return os.read(self.fd, 1024)
        except BlockingIOError:
            return b""
        except OSError as e:
            self.close(e.strerror)
            return b""

    def write(self, data):
        if self.fd is None:
            self.dropped += 1
            return
        try:
            os.write(self.fd, data)
        except BlockingIOError:
            self.dropped += 1  # nobody reading (e.g. no computer attached): drop, don't stall
        except OSError as e:
            self.close(e.strerror)


NET_SOCKET = "/run/s4-midi-bridge.sock"


class NetPort(Port):
    """The port of a computer on the network: one connection at a time to a Unix socket, which comes in through SSH.
    The path is empty for none."""

    TAKEN = b"\xff"  # the last byte to a computer whose place another one takes, so it doesn't take it straight back

    def __init__(self, name, path):
        super().__init__(name, path)
        self.listener = self.conn = None
        if not path:
            return
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            try:
                os.unlink(path)  # left by a service that was killed
            except FileNotFoundError:
                pass
            old = os.umask(0o177)  # root only, from the moment it is there
            try:
                s.bind(path)
            finally:
                os.umask(old)
            s.listen(2)
            s.setblocking(False)
            self.listener = s
        except OSError as e:  # MIDI goes on without it
            log(f"{name}: no socket at {path}: {e}")
            s.close()

    def open(self):
        return False  # only accept() opens it

    def accept(self):
        """Takes a waiting connection, in place of the one before. True when there was one."""
        try:
            conn, _ = self.listener.accept()
        except OSError:
            return False
        if self.conn:
            self.write(self.TAKEN)
            self.close("another computer took over")
        conn.setblocking(False)
        try:  # every small message takes a whole kernel buffer: the default holds about 280, one answer to 0xF6
            conn.setsockopt(socket.SOL_SOCKET, getattr(socket, "SO_SNDBUFFORCE", 32), 1 << 20)
        except OSError:
            pass  # not root (tests)
        self.conn, self.fd = conn, conn.fileno()
        log(f"{self.name}: a computer connected")
        return True

    def close(self, why):
        if self.conn:
            log(f"{self.name}: closed ({why})")
            self.conn.close()
        self.conn = self.fd = None

    def read(self):
        try:
            data = self.conn.recv(1024)
        except BlockingIOError:
            return b""
        except OSError as e:
            self.close(e.strerror)
            return b""
        if not data:
            self.close("it went away")
        return data

    def write(self, data):
        """Never waits. A computer that has stopped reading is let go: half a message would garble the rest."""
        if self.fd is None:
            return
        try:
            if self.conn.send(data, socket.MSG_NOSIGNAL) == len(data):
                return
            why = "it doesn't keep up"
        except BlockingIOError:
            why = "it doesn't keep up"
        except OSError as e:
            why = e.strerror
        self.close(why)


# ---------------------------------------------------------------- the S-4's own knobs, from its memory

def nearest_cc(values, v):
    """The CC (0-127) whose stored value is nearest to v. Midway between two (a pan at 0 is between 63 and 64) it is the
    upper one, as in s4tools; on a step of a choice, its first CC."""
    best, bd = 0, float("inf")
    for i, x in enumerate(values):
        d = abs(x - v)
        if d < bd - 1e-9 or d < bd + 1e-9 and x != values[best]:
            best, bd = i, d
    return best


MATERIAL_VALUE = {"disc": 0, "tape": 1, "poly": 2, "user": 3, "bypass": 4}


def material_msg(track, material):
    return fb_msg(MATERIAL_CC + track - 1, MATERIAL_VALUE[material])


# DISC's START and LENGTH and TAPE's LENGTH have no table of values: what a CC sets depends on the sample, the grid
# and START, and for a TAPE on the tempo
REGION = {"disc.start": {"ch": None, "cc": 48, "values": None}, "disc.length": {"ch": None, "cc": 49, "values": None},
          "tape.length": {"ch": None, "cc": 49, "values": None}}


def region_cc(region, v, step):
    """The CC that sets START or LENGTH to v, or the nearest to it: a CC goes evenly from the lowest to the highest
    value, in whole steps of the grid (step 0: FREE)."""
    _, lo, hi = region
    if hi <= lo:
        return 127 if lo else 0  # no choice: START at the beginning, LENGTH one step
    x = min(max((v - lo) / (hi - lo), 0), 1)
    if step:
        n = round((hi - lo) / step)
        x = round(x * n) / n if n else 0
    return int(x * 127 + 0.5)


def tape_cc(region, v, step):
    """The same for a TAPE's LENGTH: from one step (in FREE 1/48 s, though its range says 0) to the 30 s a TAPE holds,
    which needn't be a whole number of steps (calibration round 6)."""
    hi, lo = region[2], step or 1 / 48
    return int(min(max((v - lo) / (hi - lo), 0), 1) * 127 + 0.5) if hi > lo else 127


def region_msg(track, cc, region, v, tape=False):
    """START (CC 48) or LENGTH (49) as it is, for s4tools: a CC has too few steps for a long sample, and doesn't say
    the grid. Three numbers, each as CC 116 (which one: 8 * (track - 1) + 4 for LENGTH + 32 for a TAPE + 0 the
    grid, 1 the highest value, 2 the value) and its 21 bits in CC 117-119, the highest first. The grid is an index into s4mem.GRIDS; the
    values are in 1/128 beats, or in ms in FREE. The value comes last. One piece, so that nothing gets in between."""
    grid, _, hi = region
    out = b""
    for i, x in enumerate((grid, hi * (128 if grid else 1000), v * (128 if grid else 1000))):
        x = min(max(round(x), 0), (1 << 21) - 1)
        out += fb_msg(REGION_CC, 32 * tape + 8 * (track - 1) + 4 * (cc - 48) + i)
        out += b"".join(fb_msg(REGION_CC + 1 + j, x >> 14 - 7 * j & 127) for j in range(3))
    return out


class Watched:
    __slots__ = ("addr", "ch", "cc", "values", "last_v", "last_cc", "name", "vt", "track", "material", "region")

    def __init__(self, addr, ch, cc, values, name, vt=b"", track=0, material=None):
        self.addr, self.ch, self.cc, self.values, self.name, self.vt = addr, ch, cc, values, name, vt
        self.track, self.material = track, material  # material: "disc" / "tape" / "poly" for their parameters
        self.last_v = None
        self.last_cc = None  # None too while it can't be told (START and LENGTH with modes that aren't known)
        self.region = None   # START and LENGTH: what region_msg() says


class Span:
    """One contiguous read, with the values in it: items is [(offset, Watched)], by offset. unpack() takes them all out
    of what was read in one go, since that happens 50 times a second."""
    __slots__ = ("start", "length", "watched", "unpack", "last")

    def __init__(self, start, length, items):
        self.start, self.length, self.watched, self.last = start, length, [w for _, w in items], None
        ends = [0] + [off + 4 for off, _ in items]
        self.unpack = struct.Struct("<" + "".join(f"{off - end}xf" for (off, _), end in zip(items, ends))).unpack_from


class MemWatcher(threading.Thread):
    """Finds the S-4 app's parameters after it starts, then polls them. A changed value goes into `out` as
    a CC message (bytes) and `wake` is written to, so the main loop sends it out of both real ports. `state` is
    what s4tools is told in CC 107: 1 the app isn't running, 2 looking, 3 reading, 4 the last look failed."""

    NO_APP, LOOKING, READING, FAILED = 1, 2, 3, 4

    POLL = 0.02        # seconds between reads
    SETTLE = 8.0       # seconds to let a freshly started app build its project before looking
    REGION_EVERY = 0.2  # seconds between looks at the grid and the range of START and LENGTH
    CHECK_EVERY = 2.0  # seconds between checks that the objects are still there
    RETRY = 10.0       # seconds before looking again after a failure; doubled up to RETRY_MAX while looks fail
    RETRY_MAX = 300.0
    FOLLOW = 0.1       # seconds the app may take to follow a CC: until then its memory may still hold an older value
    PACE = 0.001       # seconds between values sent one after the other: about what one takes on the TRS jacks
    OFFSET = " disc.offset"  # how its Watched.name ends

    def __init__(self, router, out, wake):
        super().__init__(daemon=True)
        self.router, self.out, self.wake = router, out, wake
        with open(os.path.join(HERE, "s4cc-bridge.json")) as f:
            self.table = json.load(f)["params"]
        self.watched = []
        self.changed = {}  # Watched -> None, in order: their values are still to be sent
        self.mat = {}      # track -> its loaded material; without the tracks whose choice isn't known
        self.state = self.NO_APP
        self.found = None  # the S-4 app: (pid, when it started)

    def set_state(self, s):
        if s != self.state:
            self.state = s
            self.send(fb_msg(MEM_CC, s), ("usb",))

    def run(self):
        import s4mem
        self.s4mem = s4mem
        # This thread has normal priority (main() gives real-time priority to the MIDI loop only), so the audio never
        # waits for it. The reading is short, and the MIDI loop hardly notices that they share Python's lock (the GIL);
        # a look isn't, so it runs in a process of its own (s4mem.look). Both measured on the S-4: README.md.
        while True:
            try:
                if not self.runs():
                    self.found, self.retry = None, self.RETRY
                    pid = s4mem.app_pid()  # only now a process is started to look for it (pidof)
                    start = s4mem.start_time(pid) if pid else None
                    if start is None:
                        self.set_state(self.NO_APP)
                        time.sleep(2)
                        continue
                    self.found = pid, start
                self.set_state(self.LOOKING)
                time.sleep(self.SETTLE)
                if self.runs():
                    self.watch()
            except Exception as e:  # noqa: BLE001 - keep MIDI running whatever happens here
                if self.found and not self.runs():
                    log("memory: the app went away during the look")
                    continue
                log("memory:", type(e).__name__, e, f"(looking again in {self.retry:.0f} s)")
                self.set_state(self.FAILED)
                end = time.monotonic() + self.retry
                self.retry = min(self.retry * 2, self.RETRY_MAX)  # a layout that doesn't match fails every time
                while time.monotonic() < end and (self.runs() or not self.found):  # an app that restarts gets its own
                    time.sleep(max(0, min(2, end - time.monotonic())))

    def runs(self):
        """Whether the app that was found still runs: a pid that another process has got since doesn't count. When
        /proc can't be read for another reason, it counts as running: once the app has gone, its memory can't be read
        either, and watch() ends."""
        found = self.found
        try:
            return found is not None and self.s4mem.start_time(found[0]) == found[1]
        except OSError:
            return True

    def app_pid(self):
        """The app's pid, for threshold REC: found without a process started for it (pidof), which would hold MIDI up
        at each arm. None when this doesn't know it."""
        found = self.found
        return found[0] if found and self.runs() else None

    @staticmethod
    def loaded(w, mat):
        """Whether w's device is in use, with the tracks' materials `mat`: always, except a material its track hasn't
        loaded. (The other slots' choice isn't read, so their devices count as in use.) While a track's choice isn't
        known, its DISC, TAPE and POLY don't count: they share their CCs, so their values would contradict each
        other."""
        return w.material is None or mat.get(w.track) == w.material

    def snapshot(self, materials=False):
        """CC messages for the current value of every watched parameter of a loaded device (empty until they are
        found), led by each track's material message when `materials` (for s4tools on USB). A control that is being
        turned from USB or TRS has the value that came in last: the S-4 may still be on its way there. An S-4 that is
        busy (loading a project) can take longer than FOLLOW: then the answer has its older value, and what the two
        sides show is forgotten, so that tell() sends the new one once the S-4 has it."""
        now, mat = time.monotonic(), dict(self.mat)  # a copy: this is the MIDI loop, and the reading goes on
        msgs = [material_msg(t, m) for t, m in sorted(mat.items())] if materials else []
        for w in list(self.watched):
            if w.last_cc is not None and self.loaded(w, mat):
                k = w.ch, w.cc
                turning = self.router.came_in(k, now, self.FOLLOW)
                cc = self.router.values.get(k, w.last_cc) if turning else w.last_cc
                if self.router.values.get(k, cc) != cc:
                    self.router.values.pop(k, None)
                msgs.append(bytes([0xB0 | (w.ch - 1), w.cc, cc]))
                if materials and w.region:
                    msgs.append(w.region)
        return msgs

    def send(self, msg, dsts=("usb", "trs"), read_at=None):
        """Has the main loop write msg to these ports. read_at: when the value in it was read from the S-4 (drain())."""
        self.out.put((msg, dsts, read_at))
        try:
            os.write(self.wake, b"x")
        except BlockingIOError:
            pass  # the main loop has a wake-up pending already

    def watch(self):
        s4mem = self.s4mem
        t0, pid = time.monotonic(), self.found[0]
        mem = s4mem.Memory(pid)
        try:
            params, mat_addrs = s4mem.look(pid, log=lambda *a: log("memory:", *a))
            self.retry = self.RETRY  # the look worked, so whatever ends this watch waits RETRY at most
            watched = []
            for p in params:
                name = f"{p.device}.{p.key}"
                row = self.table.get(name) or REGION.get(name)
                if not row:
                    continue
                w = Watched(p.addr, row["ch"] or p.track, row["cc"], row["values"], f"T{p.track} {name}", p.vt,
                            p.track, p.device if p.device in ("disc", "tape", "poly") else None)
                w.last_v = p.value
                w.last_cc = self.cc_of(mem, w)
                watched.append(w)
            for t, a in enumerate(mat_addrs, 1):
                m = s4mem.read_material(mem, a)
                if m is not None:
                    self.mat[t] = m
            self.watched = watched
            self.set_state(self.READING)
            spans = self.spans(watched)
            log(f"memory: watching {len(watched)} of {len(params)} parameters ({time.monotonic() - t0:.0f} s)")
            log("memory: materials " + " ".join(f"T{t} {m}" for t, m in self.mat.items()) if self.mat
                else "memory: the material choice wasn't found; DISC, TAPE and POLY values go out only as they change")
            # everything, unasked: a project load moved the objects, or s4tools and a controller have stale values
            for t, m in self.mat.items():
                self.send(material_msg(t, m), ("usb",))
            self.again(w for w in watched if self.loaded(w, self.mat))
            marks = [(w.addr, w.vt) for w in watched[::25]] + [(a, s4mem.slot_vt(mem)) for a in mat_addrs]
            offsets = [w for w in watched if w.name.endswith(self.OFFSET)]
            regions = [w for w in watched if w.values is None]
            next_check = time.monotonic() + self.CHECK_EVERY
            next_region = 0
            while True:
                try:
                    self.poll_materials(mem, mat_addrs)
                    if time.monotonic() >= next_region:
                        next_region = time.monotonic() + self.REGION_EVERY
                        for w in regions:  # another grid or sample; START also moves LENGTH's highest value
                            if self.loaded(w, self.mat):
                                self.update(mem, w)
                    self.poll(mem, spans)
                    if time.monotonic() >= next_check:
                        next_check = time.monotonic() + self.CHECK_EVERY
                        # no process for this: it runs all the time, whatever the audio is doing
                        if not self.runs() or any(mem.read(a, 8) != vt for a, vt in marks):
                            log("memory: the app restarted or its parameters moved; looking again")
                            return
                        for w in offsets:  # another sample: the same value is another CC
                            self.update(mem, w)
                except OSError:  # s4mem.Memory.read raises it once the app has exited
                    log("memory: the app went away")
                    return
                time.sleep(self.POLL)
        finally:
            self.watched, self.changed, self.mat = [], {}, {}
            mem.close()

    def poll_materials(self, mem, addrs):
        """A track that switched material: say so to s4tools, then send the new material's values."""
        for t, a in enumerate(addrs, 1):
            m = self.s4mem.read_material(mem, a)
            if m == self.mat.get(t):
                continue
            log(f"memory: T{t} {self.mat.get(t)} -> {m}")
            if m is None:  # one that isn't known here
                del self.mat[t]
                continue
            self.mat[t] = m
            self.send(material_msg(t, m), ("usb",))
            self.again(w for w in self.watched if w.track == t and w.material == m)

    @staticmethod
    def spans(watched, gap=0x4000):
        """Groups the values to read into a few contiguous reads: [Span]."""
        ws = sorted(watched, key=lambda w: w.addr)
        out = []
        for w in ws:
            va = w.addr + 0x140
            if out and va + 4 - out[-1][0] <= gap:
                start, _, items = out[-1]
                items.append((va - start, w))
                out[-1] = (start, va + 4 - start, items)
            else:
                out.append((va, 4, [(0, w)]))
        return [Span(*s) for s in out]

    def poll(self, mem, spans):
        """Reads the values and sends those that have changed."""
        t = time.monotonic()
        for s in spans:
            values = s.unpack(mem.read(s.start, s.length))
            if values == s.last:
                continue
            s.last = values
            for w, v in zip(s.watched, values):
                if v != w.last_v:
                    w.last_v = v
                    self.update(mem, w)
        if self.changed:
            self.tell(t)

    def update(self, mem, w):
        """Notes w's CC, to be sent if it is another one."""
        region = w.region
        cc = self.cc_of(mem, w)
        if cc != w.last_cc or w.region != region:
            w.last_cc = cc
            self.changed[w] = None

    def cc_of(self, mem, w):
        """The CC for w's value. DISC's OFFSET goes as far as the sample is long, where its table has 8 s: its range
        is read along with it. Where that can't be read (another OS version), the table's holds."""
        v = w.last_v
        if w.values is None:
            return self.region_of(mem, w, v)
        if w.name.endswith(self.OFFSET):
            try:
                longest = self.s4mem.value_range(mem, w.addr)[1]
                if 0 < longest < 1e5:
                    v *= w.values[-1] / longest
            except (OSError, OverflowError, struct.error):  # if the app has exited, the next read says so
                pass
        return nearest_cc(w.values, v)

    def region_of(self, mem, w, v):
        """The CC for START or LENGTH at v, and w.region with it. None where the range can't be read."""
        w.region = None
        try:
            r = self.s4mem.region(mem, w.addr)
            if r is None:
                return None
            tape = w.material == "tape"
            w.region = region_msg(w.track, w.cc, r, v, tape)
            return (tape_cc if tape else region_cc)(r, v, self.s4mem.GRIDS[r[0]])
        except (OSError, OverflowError, ValueError, struct.error):  # if the app has exited, the next read says so
            return None

    def again(self, watched):
        """Has poll() send these, whether or not they change."""
        for w in watched:
            self.router.values.pop((w.ch, w.cc), None)
            self.changed[w] = None

    def tell(self, read_at):
        """Sends what has changed, as it was read at read_at, unless both sides show it already: the S-4 followed a CC
        from one of them, and the other got its echo. One by one, no faster than the TRS jacks carry them: many at
        once (every value after a look, a scene launch) would hold MIDI clock up there.

        A control that a CC has just come in for waits for the next read. The S-4 follows a moment later, so what was
        read may be an older value of the same turn, and would pull the knob back on the side that turns it. Once
        FOLLOW has gone by without another CC, the S-4 has either what came in or made something else of it, which
        goes out then."""
        for w in list(self.changed):
            k = w.ch, w.cc
            if self.router.came_in(k, read_at, self.FOLLOW):
                continue
            del self.changed[w]
            if w.track in self.mat and not self.loaded(w, self.mat):
                continue  # a material the track hasn't loaded: its CCs would set the loaded one's knobs
            if w.last_cc is None:
                continue
            if self.router.values.get(k) != w.last_cc:
                self.router.values[k] = w.last_cc
                self.send(bytes([0xB0 | (w.ch - 1), w.cc, w.last_cc]), read_at=read_at)
                time.sleep(self.PACE)
            if w.region:  # after the CC: it is the exact one
                self.send(w.region, ("usb",))


# ---------------------------------------------------------------- talking to s4tools

def guarded(f, *a, default=None, what="threshold REC"):
    """Calls into threshold REC (threshctl.py) and the memory reading. Whatever goes wrong there, MIDI goes on."""
    try:
        return f(*a)
    except Exception as e:  # noqa: BLE001
        log(f"{what}:", type(e).__name__, e)
        return default


def hello(watcher, thresh):
    """The hello block for s4tools on USB: 106 (the protocol), 107 (memory reading), then threshold REC's state
    (109 and 108, or 108 = 0 when threshctl.py didn't load)."""
    block = (guarded(thresh.status_block) if thresh else None) or [fb_msg(THRESH_CC, 0)]
    return [fb_msg(HELLO_CC, PROTO), fb_msg(MEM_CC, watcher.state if watcher else 0)] + block


def dump_msgs(port, watcher, thresh):
    """The answer to a Tune Request on one port: on USB and the network the hello block and each track's material first, then every
    value read from the S-4's memory. Not the CCs in router.values: a scene or project load may have changed those
    on the S-4 since, and s4tools would show them over the scene's own."""
    return ((hello(watcher, thresh) if port != "trs" else [])
            + (guarded(watcher.snapshot, port != "trs", default=[], what="memory") if watcher else []))


def drain(from_memory, router, ports):
    """Writes what MemWatcher has put in the queue, except a value for a control that a CC has come in for since it was
    read: that one is newer, and both sides show it already. What goes to USB goes to a computer on the network too."""
    while True:
        try:
            msg, dsts, read_at = from_memory.get_nowait()
        except queue.Empty:
            return
        if read_at is None or not router.came_in(cc_key(msg), read_at):
            for d in dsts + (("net",) if "usb" in dsts and "net" in ports else ()):
                ports[d].write(msg)


def rec_dest(app_usb):
    """The ALSA sequencer address of the app's USB input (virtual port 0), from the bridge's end of the same card
    (port 2, /dev/snd/midiC4D2 on the S-4): client 16 + 4 * card, port 0, so 32:0 as measured. None for a device
    path that doesn't say (S4MB_APP_USB in tests): s4-thresh then uses 32:0."""
    m = re.search(r"midiC(\d+)D", app_usb or "")
    return f"{16 + 4 * int(m.group(1))}:0" if m else None


# The MIDI loop's real-time priority (SCHED_FIFO). The app's audio threads have 5 and jackd 10: just below them, MIDI
# clock comes before everything ordinary and never takes a CPU from the audio. A higher one (20 up to 1.3.0) gains the
# clock next to nothing: the kernel hands messages on through the virtual ports at normal priority, so under load they
# wait for the audio there anyway (measured on the S-4: README.md).
RT_PRIO = 4


def main():
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    try:  # for this thread, the MIDI loop, alone: with SCHED_RESET_ON_FORK every thread and process it starts is normal
        os.sched_setscheduler(0, os.SCHED_FIFO | os.SCHED_RESET_ON_FORK, os.sched_param(RT_PRIO))
    except (AttributeError, OSError) as e:
        log("no real-time priority:", e)
    sys.setswitchinterval(0.0005)  # how long MIDI waits for the memory reading to let go of Python's lock (it was 5 ms)

    usb, trs, vusb, vtrs = find_ports()
    if not (vusb and vtrs):
        log("the virtual MIDI ports are missing (modprobe snd-virmidi midi_devs=4)")
        sys.exit(1)
    ports = {n: Port(n, p) for n, p in (("usb", usb), ("trs", trs), ("app_usb", vusb), ("app_trs", vtrs))}
    net = ports["net"] = NetPort("net", os.environ.get("S4MB_NET", NET_SOCKET))
    router = Router(echo=os.environ.get("S4MB_ECHO", "1") != "0")
    log("running:", ", ".join(f"{n}={p.path}" for n, p in ports.items()), "echo" if router.echo else "no echo")

    from_memory = queue.Queue()
    wake_r, wake_w = os.pipe()
    os.set_blocking(wake_r, False)
    os.set_blocking(wake_w, False)
    watcher = None
    if os.environ.get("S4MB_MEM", "1") != "0":
        watcher = MemWatcher(router, from_memory, wake_w)
        watcher.start()

    # threshold REC on the S-4: s4tools arms it with commands on channel 14 (threshctl.py)
    try:
        import s4mem
        import threshctl
        thresh = threshctl.Thresh(send=lambda msgs: [ports[p].write(m) for m in msgs for p in ("usb", "net")],
                                  tap=lambda m: ports["app_usb"].write(m), rec_dest=rec_dest(vusb),
                                  linked=lambda: net.fd is not None,
                                  app_pid=lambda: watcher and watcher.app_pid() or s4mem.app_pid(threshctl.log))
        control = threshctl.Control()
        log("threshold REC:", ("not installed", "switched off", "ready")[thresh.available()], thresh.bin)
    except Exception as e:  # noqa: BLE001
        log("threshold REC: off:", e)
        thresh = control = None

    def dump(port):
        msgs = dump_msgs(port, watcher, thresh)
        for m in [b"".join(msgs)] if port == "net" else msgs:
            ports[port].write(m)
        log(f"sent {len(msgs)} CCs to {port}")

    try:
        while True:
            for p in ports.values():
                if p.open() and p.name == "usb":
                    for m in hello(watcher, thresh):  # s4tools may be listening already
                        p.write(m)
            router.net = net.fd is not None
            live = {p.fd: p for p in ports.values() if p.fd is not None}
            tfd = guarded(thresh.fileno) if thresh else None
            busy = bool(thresh and guarded(thresh.running))
            try:
                ready, _, _ = select.select(list(live) + [wake_r] + ([net.listener] if net.listener else []) + ([tfd] if tfd is not None else []), [], [],
                                            0.25 if busy else 1.0)
            except OSError:
                continue
            if wake_r in ready:
                try:
                    os.read(wake_r, 4096)
                except BlockingIOError:
                    pass
                drain(from_memory, router, ports)
            if net.listener in ready and net.accept():
                router.parsers["net"] = Parser()
                router.net = True
                net.write(b"".join(hello(watcher, thresh)))
                continue  # the old connection's number may be the new one's: see what is ready again
            for fd in ready:
                if fd in (wake_r, tfd):
                    continue
                p = live[fd]
                if p.fd != fd:
                    continue  # closed by a failed write earlier in this round
                data = p.read()
                if data:
                    for dst, msg in router.handle(p.name, data):
                        if dst == "ctl":
                            got = guarded(control.feed, msg[1], msg[2]) if control else None
                            if got:
                                guarded(thresh.command, *got)
                        elif msg == "dump":
                            dump(dst)
                        else:
                            ports[dst].write(msg)
            if tfd is not None and tfd in ready:
                guarded(thresh.read)
            if thresh:
                guarded(thresh.tick)
    finally:  # SIGTERM ends up here too: let s4-thresh put the input back and end its take, then tell s4tools
        if thresh:
            guarded(thresh.stop, 1.5)


if __name__ == "__main__":
    main()
