#!/usr/bin/env python3
"""s4-midi-bridge: sits between the S-4 app and its two MIDI ports, and shares CC values between them.

The S-4 app opens its USB MIDI port ("f_midi") and its TRS MIDI port ("Serial MIDI 0-0") by name, through
`amidi -l`. With this bridge running, /bin/amidi hands the app two virtual ports instead (snd-virmidi devices
0 and 1), and the bridge owns the real ports:

    computer (USB) <-> real f_midi          <-> bridge <-> virtual dev 2 <-seq-> virtual dev 0 <-> S-4 app
    TRS jacks      <-> real Serial MIDI 0-0 <-> bridge <-> virtual dev 3 <-seq-> virtual dev 1 <-> S-4 app

Everything passes through unchanged. In addition, a CC that comes in on one real port is also sent out of
the other one (feedback), so a controller on the TRS jacks and s4tools on the computer each see what the
other changed.

The S-4 app itself sends no CC when its own knobs turn. So the bridge also reads the app's parameter values
from its memory (s4mem.py, read-only) and sends a CC out of both ports when one changes on the S-4.

DISC, TAPE and POLY share their CC numbers, so only the material a track has loaded sends its values. The
bridge reads each track's choice as well and tells s4tools on USB, never on TRS, with a CC of its own:
channel 14 (MATERIAL_CH), CC 102-105 for tracks 1-4, value 0 DISC, 1 TAPE, 2 POLY, 3 USER, 4 BYPASS. A switch
sends that, then the new material's values. The other slots' choice isn't read: MOSAIC, RING, DEFORM and VAST
values are sent even while a plugin, MODES or BYPASS is in their slot.

A Tune Request (0xF6) from either real port asks for everything at once: the bridge answers on that port with
the current value of every parameter it reads from the app's memory, as CCs, and the app never sees the request.
s4tools sends it when it connects, so it shows the S-4's real settings straight away. CCs that came in from a
controller aren't repeated: a scene or project load on the S-4 may have changed them since, unseen by the bridge.
(Web MIDI can send 0xF6 without SysEx permission, and the S-4 has no use for it.)

Options (environment): S4MB_ECHO=0 turns the feedback off (values read from memory still go out of both ports),
S4MB_MEM=0 the memory reading. S4MB_USB / S4MB_TRS replace the real ports and S4MB_APP_USB / S4MB_APP_TRS the
bridge's virtual ports (device paths, for testing).
"""
import json
import os
import queue
import select
import signal
import struct
import subprocess
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))

LOG_PREFIX = "s4-midi-bridge:"


def log(*a):
    print(LOG_PREFIX, *a, file=sys.stderr, flush=True)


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


def is_cc(msg):
    return len(msg) == 3 and (msg[0] & 0xF0) == 0xB0


class Router:
    """Where each message goes. Ports: 'usb' and 'trs' (the real ones), 'app_usb' and 'app_trs' (the
    bridge's ends of the app's virtual ports). handle() returns (port, bytes) pairs to write."""

    OTHER = {"usb": "trs", "trs": "usb"}

    def __init__(self, echo=True):
        self.echo = echo
        self.values = {}  # (channel 1-16, cc) -> last value that came in from either side
        self.when = {}    # (channel 1-16, cc) -> time.monotonic() it came in
        self.parsers = {p: Parser() for p in ("usb", "trs", "app_usb", "app_trs")}

    def recently_in(self, ch, cc, v, within=1.5):
        """Whether this CC value came in from USB or TRS a moment ago (so the S-4's change is its echo)."""
        k = (ch, cc)
        return self.values.get(k) == v and time.monotonic() - self.when.get(k, -1e9) < within

    def handle(self, port, data):
        out = []
        for msg in self.parsers[port].feed(data):
            if port in ("usb", "trs"):
                if msg == DUMP_REQUEST:
                    out.append((port, "dump"))  # the main loop answers with every known value
                    continue
                out.append(("app_" + port, msg))  # into the S-4 app
                if is_cc(msg):
                    k = ((msg[0] & 15) + 1, msg[1])
                    self.values[k] = msg[2]
                    self.when[k] = time.monotonic()
                    if self.echo:
                        out.append((self.OTHER[port], msg))  # feedback to the other side
            else:
                out.append((port[4:], msg))  # the app's output to its real port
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
        if self.fd is not None or not self.path or time.monotonic() < self.retry_at:
            return
        try:
            self.fd = os.open(self.path, os.O_RDWR | os.O_NONBLOCK)
            log(f"{self.name}: opened {self.path}")
        except OSError as e:
            self.retry_at = time.monotonic() + 2
            if getattr(self, "_last_err", None) != e.errno:
                log(f"{self.name}: cannot open {self.path}: {e.strerror}; retrying")
            self._last_err = e.errno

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


# ---------------------------------------------------------------- the S-4's own knobs, from its memory

def nearest_cc(values, v):
    """The CC (0-127) whose stored value is nearest to v."""
    best, bd = 0, float("inf")
    for i, x in enumerate(values):
        d = abs(x - v)
        if d < bd:
            best, bd = i, d
    return best


MATERIAL_CH = 14     # the bridge's own message to s4tools: a track's material
MATERIAL_CC = 102    # + track - 1
MATERIAL_VALUE = {"disc": 0, "tape": 1, "poly": 2, "user": 3, "bypass": 4}


def material_msg(track, material):
    return bytes([0xB0 | (MATERIAL_CH - 1), MATERIAL_CC + track - 1, MATERIAL_VALUE[material]])


class Watched:
    __slots__ = ("addr", "ch", "cc", "values", "last_v", "last_cc", "name", "vt", "track", "material")

    def __init__(self, addr, ch, cc, values, name, vt=b"", track=0, material=None):
        self.addr, self.ch, self.cc, self.values, self.name, self.vt = addr, ch, cc, values, name, vt
        self.track, self.material = track, material  # material: "disc" / "tape" / "poly" for their parameters
        self.last_v = None
        self.last_cc = None


class MemWatcher(threading.Thread):
    """Finds the S-4 app's parameters after it starts, then polls them. A changed value goes into `out` as
    a CC message (bytes) and `wake` is written to, so the main loop sends it out of both real ports."""

    POLL = 0.02        # seconds between reads
    SETTLE = 8.0       # seconds to let a freshly started app build its project before looking
    CHECK_EVERY = 2.0  # seconds between checks that the objects are still there
    RETRY = 10.0       # seconds before looking again after a failure; doubled up to RETRY_MAX while looks fail
    RETRY_MAX = 300.0

    def __init__(self, router, out, wake):
        super().__init__(daemon=True)
        self.router, self.out, self.wake = router, out, wake
        self.table = json.load(open(os.path.join(HERE, "s4cc-bridge.json")))["params"]
        self.watched = []
        self.mat = {}  # track -> its loaded material; empty when the choice wasn't found (then all are sent)

    def run(self):
        import s4mem
        self.s4mem = s4mem
        # A look runs at main()'s real-time priority, like the rest of this thread, and keeps a CPU busy for seconds.
        # It isn't lowered: the MIDI thread waits for the GIL while this thread scans, and at normal priority any
        # other task could hold the scan up. A look in a process of its own would avoid both. Neither cost has been
        # measured on the S-4.
        self.retry = self.RETRY
        while True:
            try:
                pid = s4mem.app_pid()
                if not pid:
                    time.sleep(2)
                    continue
                time.sleep(self.SETTLE)
                if s4mem.app_pid() != pid:
                    continue
                self.watch(pid)
            except Exception as e:  # noqa: BLE001 - keep MIDI running whatever happens here
                log("memory:", type(e).__name__, e, f"(looking again in {self.retry:.0f} s)")
                time.sleep(self.retry)
                self.retry = min(self.retry * 2, self.RETRY_MAX)  # a layout that doesn't match fails every time

    def loaded(self, w):
        """Whether w's device is in use: always, except a material the track hasn't loaded. (The other slots'
        choice isn't read, so their devices count as in use.)"""
        mat = getattr(self, "mat", {})
        return w.material is None or not mat or mat.get(w.track) == w.material

    def snapshot(self, materials=False):
        """CC messages for the current value of every watched parameter of a loaded device (empty until they are
        found), led by each track's material message when `materials` (for s4tools on USB)."""
        mat = dict(getattr(self, "mat", {}))
        msgs = [material_msg(t, m) for t, m in sorted(mat.items())] if materials else []
        return msgs + [bytes([0xB0 | (w.ch - 1), w.cc, w.last_cc]) for w in list(self.watched)
                       if w.last_cc is not None and self.loaded(w)]

    def send(self, msg, dsts=("usb", "trs")):
        self.out.put((msg, dsts))
        try:
            os.write(self.wake, b"x")
        except BlockingIOError:
            pass  # the main loop has a wake-up pending already

    def watch(self, pid):
        s4mem = self.s4mem
        t0 = time.monotonic()
        mem = s4mem.Memory(pid)
        try:
            params = s4mem.locate(mem, log=lambda *a: log("memory:", *a))
            self.retry = self.RETRY  # the look worked, so whatever ends this watch waits RETRY at most
            watched = []
            for p in params:
                name = f"{p.device}.{p.key}"
                row = self.table.get(name)
                if not row:
                    continue
                w = Watched(p.addr, row["ch"] or p.track, row["cc"], row["values"], f"T{p.track} {name}", p.vt,
                            p.track, p.device if p.device in ("disc", "tape", "poly") else None)
                w.last_v = p.value
                w.last_cc = nearest_cc(w.values, p.value)
                watched.append(w)
            mat_addrs = s4mem.find_materials(mem)
            self.mat = {t: s4mem.read_material(mem, a) for t, a in enumerate(mat_addrs, 1)}
            self.watched = watched
            spans = self.spans(watched)
            log(f"memory: watching {len(watched)} of {len(params)} parameters ({time.monotonic() - t0:.0f} s)")
            log("memory: materials " + " ".join(f"T{t} {m}" for t, m in self.mat.items()) if self.mat
                else "memory: the material choice wasn't found; sending DISC, TAPE and POLY values alike")
            for t in self.mat:  # s4tools may be listening already
                self.send(material_msg(t, self.mat[t]), ("usb",))
            next_check = time.monotonic() + self.CHECK_EVERY
            while True:
                time.sleep(self.POLL)
                try:
                    self.poll_materials(mem, mat_addrs)
                    self.poll(mem, spans)
                    if time.monotonic() >= next_check:
                        next_check = time.monotonic() + self.CHECK_EVERY
                        if s4mem.app_pid() != pid or any(mem.read(w.addr, 8) != w.vt for w in watched[::25]):
                            log("memory: the app restarted or its parameters moved; looking again")
                            return
                except OSError:  # s4mem.Memory.read raises it once the app has exited
                    log("memory: the app went away")
                    return
        finally:
            self.watched = []
            self.mat = {}
            mem.close()

    def poll_materials(self, mem, addrs):
        """A track that switched material: say so to s4tools, then send the new material's values."""
        for t, a in enumerate(addrs, 1):
            m = self.s4mem.read_material(mem, a)
            if m is None or m == self.mat.get(t):
                continue
            log(f"memory: T{t} {self.mat.get(t)} -> {m}")
            self.mat[t] = m
            self.send(material_msg(t, m), ("usb",))
            for w in list(self.watched):
                if w.track == t and w.material == m and w.last_cc is not None:
                    self.send(bytes([0xB0 | (w.ch - 1), w.cc, w.last_cc]))

    @staticmethod
    def spans(watched, gap=0x4000):
        """Groups the values to read into a few contiguous reads: [(start, length, [(offset, Watched)])]."""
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
        return out

    def poll(self, mem, spans):
        for start, length, items in spans:
            buf = mem.read(start, length)
            for off, w in items:
                v = struct.unpack_from("<f", buf, off)[0]
                if v == w.last_v:
                    continue
                w.last_v = v
                cc = nearest_cc(w.values, v)
                if cc == w.last_cc:
                    continue
                w.last_cc = cc
                if not self.loaded(w):
                    continue  # a material the track hasn't loaded: its CCs would set the loaded one's knobs
                if self.router.recently_in(w.ch, w.cc, cc):
                    continue  # the S-4 following a CC that came from USB or TRS: both sides know it
                self.send(bytes([0xB0 | (w.ch - 1), w.cc, cc]))


def main():
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    try:  # a little real-time priority keeps MIDI clock steady; below JACK's
        os.sched_setscheduler(0, os.SCHED_FIFO, os.sched_param(20))
    except (AttributeError, OSError) as e:
        log("no real-time priority:", e)

    usb, trs, vusb, vtrs = find_ports()
    if not (vusb and vtrs):
        log("the virtual MIDI ports are missing (modprobe snd-virmidi midi_devs=4)")
        sys.exit(1)
    ports = {n: Port(n, p) for n, p in (("usb", usb), ("trs", trs), ("app_usb", vusb), ("app_trs", vtrs))}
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

    def dump(port):
        """Every value read from the S-4's memory out of one port. Not the CCs in router.values: a scene or project
        load may have changed those on the S-4 since, and s4tools would show them over the scene's own."""
        msgs = watcher.snapshot(materials=port == "usb") if watcher else []
        for m in msgs:
            ports[port].write(m)
        log(f"sent {len(msgs)} values to {port}")

    while True:
        for p in ports.values():
            p.open()
        live = {p.fd: p for p in ports.values() if p.fd is not None}
        try:
            ready, _, _ = select.select(list(live) + [wake_r], [], [], 1.0)
        except OSError:
            continue
        if wake_r in ready:
            try:
                os.read(wake_r, 4096)
            except BlockingIOError:
                pass
            while True:
                try:
                    msg, dsts = from_memory.get_nowait()
                except queue.Empty:
                    break
                for d in dsts:
                    ports[d].write(msg)
        for fd in ready:
            if fd == wake_r:
                continue
            p = live[fd]
            if p.fd != fd:
                continue  # closed by a failed write earlier in this round
            data = p.read()
            if data:
                for dst, msg in router.handle(p.name, data):
                    if msg == "dump":
                        dump(dst)
                    else:
                        ports[dst].write(msg)


if __name__ == "__main__":
    main()
