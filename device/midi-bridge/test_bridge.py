"""Tests for MIDI feedback (the bridge): its parsing and routing, what it tells s4tools, the memory reading with a
fake S-4 app, and threshold REC with a fake s4-thresh. Run on any computer:
python device/midi-bridge/test_bridge.py. Threshold REC and the end-to-end tests, also those that read another program's
memory, need Linux (/proc, ptys, posix_spawn) and are skipped elsewhere; the two about priorities need root there."""
import contextlib
import errno
import importlib.util
import json
import os
import queue
import random
import select
import shutil
import signal
import struct
import subprocess
import sys
import tempfile
import time
import types
import unittest
from unittest import mock


def load(name, file):
    spec = importlib.util.spec_from_file_location(name, os.path.join(os.path.dirname(__file__), file))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


bridge = load("bridge", "s4-midi-bridge.py")
s4mem = load("s4mem", "s4mem.py")
threshctl = load("threshctl", "threshctl.py")
LINUX = sys.platform.startswith("linux")


def fb(cc, v):
    return bytes([0xBD, cc, v])


def sent_by(out):
    """What MemWatcher has put in its queue: [(message, ports)]."""
    return [out.get()[:2] for _ in range(out.qsize())]


class ParserTest(unittest.TestCase):
    def feed(self, *chunks):
        p = bridge.Parser()
        out = []
        for c in chunks:
            out += p.feed(bytes(c))
        return out

    def test_whole_and_split_messages(self):
        self.assertEqual(self.feed([0xB0, 46, 64, 0x90, 60]), [bytes([0xB0, 46, 64])])
        self.assertEqual(self.feed([0xB0], [46], [64]), [bytes([0xB0, 46, 64])])

    def test_running_status(self):
        self.assertEqual(self.feed([0xB1, 1, 2, 3, 4, 5]), [bytes([0xB1, 1, 2]), bytes([0xB1, 3, 4])])

    def test_realtime_inside_a_message(self):
        self.assertEqual(self.feed([0xB0, 46, 0xF8, 64]), [bytes([0xF8]), bytes([0xB0, 46, 64])])

    def test_program_change_and_sysex(self):
        self.assertEqual(self.feed([0xCF, 3, 4]), [bytes([0xCF, 3]), bytes([0xCF, 4])])
        self.assertEqual(self.feed([0xF0, 1, 2, 0xF8, 3, 0xF7, 0xB0, 1, 2]),
                         [bytes([0xF8]), bytes([0xF0, 1, 2, 3, 0xF7]), bytes([0xB0, 1, 2])])

    def test_system_common_cancels_running_status(self):
        self.assertEqual(self.feed([0xB0, 1, 2, 0xF6, 3, 4]), [bytes([0xB0, 1, 2]), bytes([0xF6])])

    def test_stray_bytes(self):
        self.assertEqual(self.feed([5, 6, 0xF7, 0xFA]), [bytes([0xFA])])


class RouterTest(unittest.TestCase):
    def test_cc_from_usb_goes_to_app_and_trs(self):
        r = bridge.Router()
        self.assertEqual(r.handle("usb", bytes([0xB0, 46, 99])),
                         [("app_usb", bytes([0xB0, 46, 99])), ("trs", bytes([0xB0, 46, 99]))])
        self.assertEqual(r.values[(1, 46)], 99)

    def test_cc_from_trs_goes_to_app_and_usb(self):
        r = bridge.Router()
        self.assertEqual(r.handle("trs", bytes([0xBF, 46, 1])),
                         [("app_trs", bytes([0xBF, 46, 1])), ("usb", bytes([0xBF, 46, 1]))])

    def test_notes_and_clock_are_not_echoed(self):
        r = bridge.Router()
        self.assertEqual(r.handle("usb", bytes([0x90, 60, 100, 0xF8])),
                         [("app_usb", bytes([0x90, 60, 100])), ("app_usb", bytes([0xF8]))])

    def test_app_output_goes_to_its_own_port_only(self):
        r = bridge.Router()
        self.assertEqual(r.handle("app_trs", bytes([0xF8, 0xFA])), [("trs", bytes([0xF8])), ("trs", bytes([0xFA]))])
        self.assertEqual(r.handle("app_usb", bytes([0xB0, 1, 2])), [("usb", bytes([0xB0, 1, 2]))])

    def test_tune_request_asks_for_a_dump(self):
        r = bridge.Router()
        self.assertEqual(r.handle("usb", bytes([0xB0, 1, 2, 0xF6, 0xB0, 1, 3])),
                         [("app_usb", bytes([0xB0, 1, 2])), ("trs", bytes([0xB0, 1, 2])), ("usb", "dump"),
                          ("app_usb", bytes([0xB0, 1, 3])), ("trs", bytes([0xB0, 1, 3]))])
        self.assertEqual(r.handle("app_usb", bytes([0xF6])), [("usb", bytes([0xF6]))])

    def test_a_computer_on_the_network(self):
        r = bridge.Router()
        cc = bytes([0xB0, 46, 99])
        r.net = True
        self.assertEqual(r.handle("net", cc), [("app_usb", cc), ("usb", cc), ("trs", cc)])
        self.assertEqual(r.handle("usb", cc), [("app_usb", cc), ("trs", cc), ("net", cc)])
        self.assertEqual(r.handle("trs", cc), [("app_trs", cc), ("usb", cc), ("net", cc)])
        self.assertEqual(r.handle("app_usb", b"\xf8"), [("usb", b"\xf8"), ("net", b"\xf8")])
        self.assertEqual(r.handle("app_trs", b"\xf8"), [("trs", b"\xf8")])
        self.assertEqual(r.handle("net", fb(3, 1) + b"\xf6"), [("ctl", fb(3, 1)), ("net", "dump")])
        self.assertEqual(r.handle("trs", fb(106, 1)), [("app_trs", fb(106, 1))])
        self.assertEqual(r.handle("net", fb(106, 1)), [("app_usb", fb(106, 1)), ("trs", fb(106, 1))])

    def test_snapshot(self):
        w = bridge.MemWatcher(bridge.Router(), None, None)
        w.watched = [bridge.Watched(0, 16, 7, [], "a"), bridge.Watched(0, 2, 9, [], "b")]
        w.watched[0].last_cc = 100
        self.assertEqual(w.snapshot(), [bytes([0xBF, 7, 100])])
        # while a controller turns it, the S-4 may still be a step behind: the answer has what came in last
        w.router.handle("trs", bytes([0xBF, 7, 60]))
        self.assertEqual(w.snapshot(), [bytes([0xBF, 7, 60])])
        self.assertEqual(w.router.values, {(16, 7): 60})  # both sides show it
        w.router.when[16, 7] -= w.FOLLOW
        self.assertEqual(w.snapshot(), [bytes([0xBF, 7, 100])])
        self.assertEqual(w.router.values, {})  # one side shows 100 now: 60 goes out to both, should the S-4 get there

    def test_only_the_loaded_material_is_sent(self):
        W = bridge.Watched
        w = bridge.MemWatcher(bridge.Router(), None, None)
        w.watched = [W(0, 1, 46, [], "T1 disc.speed", track=1, material="disc"),
                     W(0, 1, 46, [], "T1 tape.speed", track=1, material="tape"),
                     W(0, 1, 62, [], "T1 mosaic.pitch", track=1)]
        for x, v in zip(w.watched, (10, 20, 30)):
            x.last_cc = v
        w.mat = {}  # choice unknown: neither, since they share their CC
        self.assertEqual(w.snapshot(True), [bytes([0xB0, 62, 30])])
        w.mat = {1: "tape"}
        self.assertEqual(w.snapshot(), [bytes([0xB0, 46, 20]), bytes([0xB0, 62, 30])])
        self.assertEqual(w.snapshot(materials=True)[0], bytes([0xBD, 102, 1]))  # ch 14, CC 102 = T1, 1 = TAPE
        w.mat = {1: "bypass"}
        self.assertEqual(w.snapshot(), [bytes([0xB0, 62, 30])])
        w.mat = {1: "user"}  # a plugin has the material CCs
        self.assertEqual(w.snapshot(), [bytes([0xB0, 62, 30])])

    def test_material_message(self):
        self.assertEqual(bridge.material_msg(4, "poly"), bytes([0xBD, 105, 2]))
        self.assertEqual(bridge.material_msg(2, "bypass"), bytes([0xBD, 103, 4]))
        self.assertEqual(bridge.material_msg(3, "user"), bytes([0xBD, 104, 3]))

    def test_echo_off(self):
        r = bridge.Router(echo=False)
        self.assertEqual(r.handle("trs", bytes([0xB0, 46, 1])), [("app_trs", bytes([0xB0, 46, 1]))])


class MemoryTest(unittest.TestCase):
    def test_nearest_cc(self):
        vals = [i / 127 for i in range(128)]
        self.assertEqual(bridge.nearest_cc(vals, 0.505), 64)
        self.assertEqual(bridge.nearest_cc(vals, -3), 0)
        self.assertEqual(bridge.nearest_cc([-36, -24, -12, 0, 12], 11), 4)
        with open(os.path.join(os.path.dirname(__file__), "s4cc-bridge.json")) as f:
            t = json.load(f)["params"]
        # the middle of a range is between CC 63 and 64: the upper one, as s4tools has it (js/s4params.js, P.cc)
        for name, v in (("mixer.pan1", 0), ("disc.offset", 0), ("ring.pitch", 0), ("vast.size", 0.5)):
            self.assertEqual(bridge.nearest_cc(t[name]["values"], v), 64, name)
        self.assertEqual([bridge.nearest_cc(t["mixer.pan1"]["values"], t["mixer.pan1"]["values"][cc]) for cc in range(128)],
                         list(range(128)))
        steps = t["mosaic.pitch"]["values"]  # a choice: the first CC of its step
        self.assertEqual({bridge.nearest_cc(steps, v) for v in steps}, {steps.index(v) for v in steps})

    def test_spans_group_close_values(self):
        W = bridge.Watched
        ws = [W(0x1000, 1, 1, [], "a"), W(0x1208, 1, 2, [], "b"), W(0x900000, 1, 3, [], "c")]
        spans = bridge.MemWatcher.spans(ws)
        self.assertEqual(len(spans), 2)
        self.assertEqual((spans[0].start, spans[0].length), (0x1140, 0x208 + 4))
        self.assertEqual(spans[0].watched, ws[:2])
        buf = bytearray(b"\xff" * spans[0].length)  # everything else in between is left alone
        struct.pack_into("<f", buf, 0, 0.5)
        struct.pack_into("<f", buf, 0x208, -36)
        self.assertEqual(spans[0].unpack(bytes(buf)), (0.5, -36.0))

    def test_find_all(self):
        """Looked for without the zeros at its end, and found in the same places as the whole of it."""
        rnd = random.Random(1)
        for pat in (bytes.fromhex("08f4607855000000"), bytes.fromhex("bf5500000000"), b"octaves\0", b"abc"):
            buf = bytearray(5000)
            for _ in range(60):
                at = rnd.randrange(len(buf))
                bit = pat[:rnd.randint(1, len(pat))] + rnd.choice((b"", b"\1", b"\0"))  # often only a part of it
                buf[at:at + len(bit)] = bit[:len(buf) - at]
            buf[-len(pat):] = pat
            buf = bytes(buf)
            places = [i for i in range(len(buf)) if buf[i:i + len(pat)] == pat]
            self.assertGreater(len(places), 1)
            self.assertEqual(list(s4mem.find_all(buf, pat)), places)

    def test_cc_table_covers_the_mixer(self):
        with open(os.path.join(os.path.dirname(__file__), "s4cc-bridge.json")) as f:
            t = json.load(f)["params"]
        self.assertEqual((t["mixer.level2"]["ch"], t["mixer.level2"]["cc"]), (16, 47))
        self.assertEqual(len(t["disc.level"]["values"]), 128)
        self.assertEqual(bridge.nearest_cc(t["mixer.level1"]["values"], 1.044192), 100)

    def test_materials(self):
        class Mem(s4mem.Memory):  # one object per track, in track order, as on the S-4; track 2 has USER
            base, lo = 0x5500000000, 0x5510000000

            def __init__(self, loaded, second=0x8b5b00):
                self.buf = bytearray(0x30000)
                self.put(0x100, struct.pack("<Q", self.base + 0x8b5b80))  # what is left of a freed one
                for t, v in enumerate(loaded, 1):
                    self.put(0x8000 * t, struct.pack("<Q32xI4xQ", self.base + 0x8b5b80, v, self.base + second))

            def put(self, at, data):
                self.buf[at:at + len(data)] = data

            def heap(self):
                return [(self.lo, self.lo + len(self.buf))]

            def read(self, addr, n):
                return bytes(self.buf[addr - self.lo:addr - self.lo + n])
        mem = Mem((1, 3, 2, 4))
        addrs = s4mem.find_materials(mem)
        self.assertEqual(addrs, [mem.lo + 0x8000 * t for t in (1, 2, 3, 4)])
        self.assertEqual([s4mem.read_material(mem, a) for a in addrs], ["tape", "user", "poly", "bypass"])
        self.assertEqual({mem.read(a, 8) for a in addrs}, {s4mem.slot_vt(mem)})
        mem.put(0x8028, struct.pack("<I", 0))
        mem.put(0x10028, struct.pack("<I", 9))  # one that isn't known
        self.assertEqual([s4mem.read_material(mem, a) for a in addrs], ["disc", None, "poly", "bypass"])
        self.assertEqual(s4mem.find_materials(Mem((0, 0, 0))), [])  # not four: another OS version
        self.assertEqual(s4mem.find_materials(Mem((0, 0, 0, 0), second=0x8b5a00)), [])

    def test_a_device_at_the_start_of_its_mapping(self):
        """Some TAPEs and VASTs have a mapping of their own, sometimes with nothing before it: a read that begins there
        fails, and the device was left out. Nor is anything read past the mapping's end."""
        class Mem:
            base, lo, hi = 0x5500000000, 0x7f98057000, 0x7f98059000

            def mapping_of(self, addr):
                return (self.lo, self.hi) if self.lo <= addr < self.hi else None

            def read(self, addr, n):
                if not self.lo <= addr <= addr + n <= self.hi:
                    raise OSError(errno.EIO, "Input/output error")
                buf = bytearray(self.hi - self.lo)
                struct.pack_into("<Q", buf, 0x10, self.base + tape)
                return bytes(buf[addr - self.lo:addr - self.lo + n])
        tape = next(off for off, name in s4mem.DEVICES.items() if name == "tape")
        params = [Mem.lo + 0x228 + 0x208 * i for i in range(6)]  # as on the S-4
        self.assertEqual(s4mem.find_devices(Mem(), params), [(Mem.lo + 0x10, "tape")])
        self.assertEqual(s4mem.find_devices(Mem(), [Mem.hi - 0x208]), [(Mem.lo + 0x10, "tape")])
        self.assertEqual(s4mem.find_devices(Mem(), [Mem.hi + 0x228]), [])  # its mapping has gone since

    def test_two_discs_on_one_track(self):
        """The DISCs sit outside the heap and get their track from pointers near them. Two on one track: all DISC
        values are left out, rather than sent on another track's channel. Devices in the heap stay."""
        heap = (0x10000000, 0x10200000)
        sends = [heap[0] + 0x40000 * t for t in (1, 2, 3, 4)]  # each track's part of the heap ends with SENDS
        polys = [a - 0x20000 for a in sends]
        discs = [0x20000000 + 0x100000 * t for t in range(4)]  # in mappings of their own
        devices = sorted([(a, "sends") for a in sends] + [(a, "poly") for a in polys] + [(a, "disc") for a in discs])
        owner = {d + 0x100: d for d, _ in devices}  # one parameter per device

        class Mem:
            base = 0x400000

            def scan(self, patterns):
                return [(a, next(iter(patterns))) for a in owner]

            def heap(self):
                return [heap]

            def std_string(self, addr):
                return "level"

            def read(self, addr, n):
                return bytes(n)

        def locate(pointers):
            logs = []
            with mock.patch.multiple(s4mem, MIN_PARAMS=0, find_devices=lambda mem, params: devices,
                                     owners_in_heap=lambda mem, heap, targets: {d: pointers[d] for d in targets},
                                     owner_device=lambda mem, dev_addrs, a: owner[a]):
                ps = s4mem.locate(Mem(), log=logs.append)
            return sorted((p.track, p.device) for p in ps), logs

        in_heap = [(t, d) for t in (1, 2, 3, 4) for d in ("poly", "sends")]
        ps, logs = locate({d: polys[t] + 8 for t, d in enumerate(discs)})  # each DISC's pointer in its track's part
        self.assertEqual(ps, sorted(in_heap + [(t, "disc") for t in (1, 2, 3, 4)]))
        self.assertEqual(logs, [])
        ps, logs = locate({d: polys[max(t, 1) - 1] + 8 for t, d in enumerate(discs)})  # DISC 1 and 2 on track 1
        self.assertEqual(ps, sorted(in_heap))
        self.assertEqual(logs, ["two disc devices on one track; leaving out the disc devices outside the heap"])

    def test_memory_state_is_sent_on_change(self):
        out = queue.Queue()
        r, wpipe = os.pipe()
        try:
            w = bridge.MemWatcher(bridge.Router(), out, wpipe)
            self.assertEqual(w.state, 1)
            for s in (1, 2, 2, 3, 3):
                w.set_state(s)
        finally:
            os.close(r)
            os.close(wpipe)
        self.assertEqual(sent_by(out), [(fb(107, 2), ("usb",)), (fb(107, 3), ("usb",))])

    def test_a_value_a_controller_has_replaced_is_dropped(self):
        """The MIDI loop writes what the reading has put in the queue, but not a value read before a CC came in."""
        r, out, wrote = bridge.Router(), queue.Queue(), []
        ports = {p: types.SimpleNamespace(write=lambda m, p=p: wrote.append((p, m))) for p in ("usb", "trs")}
        t, both = time.monotonic(), ("usb", "trs")
        level1, level2 = bytes([0xBF, 46, 90]), bytes([0xBF, 47, 90])
        out.put((fb(107, 3), ("usb",), None))
        out.put((level1, both, t))
        out.put((level2, both, t))
        r.handle("trs", bytes([0xBF, 46, 91]))
        r.when[16, 46] = t + 0.001
        bridge.drain(out, r, ports)
        self.assertEqual(wrote, [("usb", fb(107, 3)), ("usb", level2), ("trs", level2)])
        out.put((level1, both, t + 0.002))  # read after the CC: what the S-4 made of it
        bridge.drain(out, r, ports)
        self.assertEqual(wrote[3:], [("usb", level1), ("trs", level1)])

    def test_the_log_on_a_full_disk(self):
        """The log is in /tmp, the S-4's RAM. When that is full, MIDI goes on without a log."""
        full = types.SimpleNamespace(write=mock.Mock(side_effect=OSError(errno.ENOSPC, "No space left on device")),
                                     flush=lambda: None)
        for f in (bridge.log, threshctl.log):
            with contextlib.redirect_stderr(full):
                f("anything")
        self.assertTrue(full.write.called)


class LookTest(unittest.TestCase):
    """s4mem.look(): the search for the parameters, in a process of its own."""

    def look(self, answer):
        with mock.patch.object(s4mem, "LOOK", [sys.executable, "-c", f"print({answer!r})"]):
            return s4mem.look(77, log=lambda *a: self.said.append(a))

    def test_its_answer(self):
        self.said = []
        answer = {"log": ["no track found for the disc device at 0x10"],
                  "params": [[4096, "level", "disc", 2, 0.5, 258]], "materials": [1, 2]}
        params, materials = self.look(json.dumps(answer))
        self.assertEqual([(p.addr, p.key, p.device, p.track, p.value, p.vt) for p in params],
                         [(4096, "level", "disc", 2, 0.5, struct.pack("<Q", 258))])
        self.assertEqual((materials, self.said), ([1, 2], [("no track found for the disc device at 0x10",)]))
        with self.assertRaisesRegex(RuntimeError, "found 0 parameters"):
            self.look(json.dumps({"log": [], "error": "found 0 parameters"}))
        with self.assertRaisesRegex(RuntimeError, "ended with 0 and no result"):
            self.look("")

    @unittest.skipUnless(LINUX, "needs Linux")
    def test_it_ends_with_what_started_it(self):
        """The real one, held up as it hands over its answer: the pipe for it is full."""
        r, w = os.pipe()
        os.set_blocking(w, False)
        with contextlib.suppress(BlockingIOError):
            while True:
                os.write(w, bytes(4096))
        os.set_blocking(w, True)
        p = subprocess.Popen(s4mem.LOOK + [str(os.getpid())], stdin=subprocess.PIPE, stdout=w)
        try:
            with self.assertRaises(subprocess.TimeoutExpired):
                p.wait(1)
            p.stdin.close()  # as when the service ends, however it does
            self.assertEqual(p.wait(5), 1)
        finally:
            p.kill()
            p.wait()
            os.close(r)
            os.close(w)


class FakeS4:
    """The S-4 app as MemWatcher sees it: parameters ("mixer.level1", "T1 tape.level") with their values, and the
    tracks' materials (T1="tape"). Every value is that of CC 0 at first. There is no process, and time only goes on
    while the watcher waits: at() plans what happens meanwhile. It has the MIDI loop's part too: `sent` is what the
    watcher had written to each port, `shown` what whoever is on that port shows for each CC."""

    class Stop(BaseException):
        pass

    def __init__(self, *names, **materials):
        self.now, self.plan, self.waits, self.end = 100.0, [], [], None
        self.started = 1       # its start time; None while it isn't running
        self.looks = []        # when each look began
        self.look_takes = 1.0  # seconds; what a look finds is as old when it is there
        self.look_fails = lambda n: None  # look n (from 1) -> why it fails
        self.pidofs = self.open = 0
        self.logs, self.out, self.router = [], queue.Queue(), bridge.Router()
        self.sent, self.shown = {"usb": [], "trs": []}, {"usb": {}, "trs": {}}
        self.loop_late = lambda: 0.0  # seconds until the MIDI loop gets to the queue
        self.read_takes = 0.0  # seconds the next reading is held up, once it has read (under load it waits for a CPU)
        self.slot = bytes(8)   # what each track's material slot starts with
        self.buf = bytearray(0x208 * len(names))
        self.addr = {n: 0x208 * i for i, n in enumerate(names)}
        self.choices = {0x100000 + int(t[1]): m for t, m in materials.items()}
        self.range = (-8.0, 8.0)
        self.regions = {}      # the address of a START or LENGTH -> what s4mem.region() says
        with open(os.path.join(os.path.dirname(__file__), "s4cc-bridge.json")) as f:
            table = json.load(f)["params"]
        self.row = {n: table.get(n.split(" ")[-1]) or bridge.REGION[n.split(" ")[-1]] for n in names}
        for n in names:
            if self.row[n]["values"]:
                self.turn(n, 0)

    def at(self, t, f, *a):
        """Has f(*a) happen t seconds from the start."""
        self.plan.append((100.0 + t, len(self.waits), len(self.plan), f, a))

    def sleep(self, s):
        self.waits.append(s)
        end = self.now + s
        if not self.out.empty():
            self.at(self.now - 100 + self.loop_late(), self.drain)
        while self.plan and min(self.plan)[0] <= end:
            first = min(self.plan)
            self.plan.remove(first)
            self.now = max(self.now, first[0])
            first[3](*first[4])
        self.now = end
        if self.now > self.end:
            raise self.Stop

    # the MIDI loop
    def drain(self):
        def port(p):
            return types.SimpleNamespace(write=lambda m: (self.sent[p].append(m), self.show(p, m)))
        bridge.drain(self.out, self.router, {p: port(p) for p in ("usb", "trs")})

    def show(self, port, msg):
        self.shown[port][msg[:2]] = msg[2]

    def controller(self, t, name, v, lag=0.01, port="trs", becomes=None):
        """A CC that comes in at t, and what the app does with it `lag` later."""
        def comes_in():
            msg = self.cc(name, v)
            self.show(port, msg)
            for p, m in self.router.handle(port, msg):
                if p in self.shown:  # the echo
                    self.show(p, m)
        self.at(t, comes_in)
        self.at(t + lag, self.turn, name, v if becomes is None else becomes)

    def ask(self, port):
        """A Tune Request, which the MIDI loop answers: whoever is on that port then shows the answer."""
        for msg in self.w.snapshot():
            self.show(port, msg)

    # its knobs
    def turn(self, name, cc):
        """The value of name becomes that of the CC."""
        struct.pack_into("<f", self.buf, self.addr[name] + 0x140, self.row[name]["values"][cc])

    def cc(self, name, v):
        return bytes([0xB0 | (self.row[name]["ch"] or int(name[1])) - 1, self.row[name]["cc"], v])

    def told(self, name):
        """The values the watcher sent for name, the same to both ports."""
        usb, trs = ([m[2] for m in self.sent[p] if m[:2] == self.cc(name, 0)[:2]] for p in ("usb", "trs"))
        assert usb == trs, (usb, trs)
        return usb

    def states(self):
        return [m[2] for m in self.sent["usb"] if m[:2] == fb(107, 0)[:2]]

    # s4mem.py, for the watcher
    def app_pid(self):
        self.pidofs += 1
        return 100 if self.started else None

    def start_time(self, pid):
        return self.started

    def look(self, pid, log):
        self.looks.append(self.now)
        old = bytes(self.buf)
        self.sleep(self.look_takes)
        why = self.look_fails(len(self.looks))
        if why:
            raise RuntimeError(why)
        ps = []
        for n, a in self.addr.items():
            dev, key = n.split(" ")[-1].split(".")
            ps.append(s4mem.Param(a, key, dev, int(n[1]) if n[0] == "T" else 0,
                                  struct.unpack_from("<f", old, a + 0x140)[0], old[a:a + 8]))
        return ps, sorted(self.choices)

    def read(self, addr, n):
        if not self.started:
            raise ProcessLookupError("the app (pid 100) has exited")
        data = self.slot[:n] if addr >= 0x100000 else bytes(self.buf[addr:addr + n])
        held_up, self.read_takes = self.read_takes, 0.0
        if held_up:
            self.sleep(held_up)
        return data

    def value_range(self, mem, addr):
        if isinstance(self.range, Exception):
            raise self.range
        return self.range

    def close(self):
        self.open -= 1

    def memory(self, pid):
        self.open += 1
        return self

    def run(self, secs):
        """Runs the watcher for that many seconds, and returns it."""
        self.end = 100.0 + secs
        stub = types.SimpleNamespace(app_pid=self.app_pid, start_time=lambda pid: self.start_time(pid), look=self.look,
                                     Memory=self.memory, read_material=lambda mem, a: self.choices[a],
                                     slot_vt=lambda mem: bytes(8), value_range=self.value_range,
                                     region=lambda mem, a: self.regions.get(a), GRIDS=s4mem.GRIDS)
        clock = types.SimpleNamespace(sleep=self.sleep, monotonic=lambda: self.now)
        wake_r, wake_w = os.pipe()  # a few bytes: never full
        w = self.w = bridge.MemWatcher(self.router, self.out, wake_w)
        try:
            with mock.patch.dict(sys.modules, s4mem=stub), mock.patch.object(bridge, "time", clock), \
                    mock.patch.object(bridge, "log", lambda *a: self.logs.append(" ".join(map(str, a)))):
                try:
                    w.run()
                except self.Stop:
                    pass
        finally:
            os.close(wake_r)
            os.close(wake_w)
        return w


class WatcherTest(unittest.TestCase):
    """The memory reading (MemWatcher) on FakeS4. It settles for 8 s and looks for 1 s, so it reads from second 9."""

    def test_the_wait_after_a_failed_look(self):
        """It grows while looks fail, up to RETRY_MAX, and a look that works resets it."""
        s4 = FakeS4("mixer.level1", T1="tape")
        s4.look_fails = lambda n: "found 0 parameters" if n in (1, 2, 3, 5) else None
        s4.at(121, lambda: struct.pack_into("<Q", s4.buf, 0, 1))  # the parameters have moved: look 5
        s4.run(160)
        # each time 8 s to settle and 1 s for the look, then the wait: 10, 20, 40 s; what works isn't followed by one
        self.assertEqual([round(b - a) for a, b in zip(s4.looks, s4.looks[1:])], [19, 29, 49, 25, 19])
        self.assertEqual(s4.states(), [2, 4, 2, 4, 2, 4, 2, 3, 2, 4, 2, 3])
        self.assertEqual((s4.pidofs, s4.open), (1, 0))  # one process, and each look's memory closed again
        self.assertIn("memory: RuntimeError found 0 parameters (looking again in 20 s)", s4.logs)

    def test_an_app_that_restarts_is_looked_at_at_once(self):
        """However long the wait after the looks that failed has become. And an app that goes away during a look says
        nothing about whether this S-4's knobs can be read: s4tools hears that it isn't running."""
        s4 = FakeS4("mixer.level1", T1="tape")
        s4.look_fails = lambda n: "found 0 parameters" if n < 7 else None
        s4.at(150, setattr, s4, "started", 2)       # another run of the app, 36 s before the next look
        s4.at(177.5, setattr, s4, "started", None)  # it goes away during its second look
        s4.at(185, setattr, s4, "started", 3)
        s4.run(210)
        self.assertEqual(len(s4.looks), 7)
        self.assertLess(s4.looks[4] - 250, 2.1 + 8)     # 2 s at most to notice, and 8 to settle
        self.assertEqual(s4.looks[5] - s4.looks[4], 19)  # its own first failure: 10 s again
        self.assertLess(s4.looks[6] - 285, 2.1 + 8)
        self.assertEqual(s4.states(), [2, 4] * 5 + [2, 1, 2, 3])
        self.assertIn("memory: the app went away during the look", s4.logs)

    def test_the_regular_check(self):
        """It starts no process, and it notices an app restart even when the new app has the old one's pid."""
        s4 = FakeS4("mixer.level1", T1="tape")
        s4.at(70, lambda: s4.logs.append(f"{s4.pidofs} so far"))
        s4.at(70, setattr, s4, "started", 2)
        s4.run(90)
        self.assertIn("1 so far", s4.logs)  # looked for once, before the first look
        self.assertEqual((s4.pidofs, len(s4.looks), s4.states()), (2, 2, [2, 3, 2, 3]))
        self.assertLess(s4.looks[1] - 170, 2.1 + 8)
        self.assertEqual(sum("looking again" in m for m in s4.logs), 1)
        # threshold REC gets the app's pid from here, but not once another process has it
        self.assertEqual(s4.w.app_pid(), 100)
        s4.started = 3
        self.assertIsNone(s4.w.app_pid())

    def test_an_app_that_goes_before_the_look(self):
        """No look at one that has gone, and the next one gets its own time to settle."""
        s4 = FakeS4("mixer.level1", T1="tape")
        s4.at(3, setattr, s4, "started", None)
        s4.at(4, setattr, s4, "started", 2)
        s4.run(30)
        self.assertEqual(len(s4.looks), 1)
        self.assertGreaterEqual(s4.looks[0] - 104, 8)

    def test_a_material_slot_that_goes(self):
        """The regular check covers the slots the materials are read from."""
        s4 = FakeS4("mixer.level1", T1="tape")
        s4.at(20, setattr, s4, "slot", b"\1" * 8)
        s4.at(23, setattr, s4, "slot", bytes(8))
        s4.run(40)
        self.assertEqual(len(s4.looks), 2)

    def test_after_a_look(self):
        """Everything goes out, unasked: the materials to USB, then the values to USB and TRS, one by one."""
        s4 = FakeS4("mixer.level1", "T1 disc.level", "T1 tape.level", "T1 poly.level", "T2 poly.level", "T2 vast.size",
                    "T3 disc.level", T1="tape", T2="user", T3=None)  # T3: one that isn't known
        for name, v in zip(s4.addr, (100, 11, 22, 33, 44, 55, 66)):
            s4.turn(name, v)
        w = s4.run(9.5)
        values = [s4.cc("mixer.level1", 100), s4.cc("T1 tape.level", 22), s4.cc("T2 vast.size", 55)]
        self.assertEqual(s4.sent["usb"], [fb(107, 2), fb(107, 3), fb(102, 1), fb(103, 3)] + values)
        self.assertEqual(s4.sent["trs"], values)
        self.assertEqual(s4.waits.count(w.PACE), 3)  # no faster than the TRS jacks: MIDI clock goes in between

    def test_a_look_that_finds_no_materials(self):
        """DISC, TAPE and POLY share their CCs: which of the three values holds isn't known, so none goes out until
        one changes, which is most likely a knob of the loaded one."""
        s4 = FakeS4("mixer.level1", "T1 disc.level", "T1 tape.level", "T1 poly.level")
        s4.at(20, s4.turn, "T1 tape.level", 80)
        w = s4.run(30)
        self.assertEqual(s4.told("mixer.level1"), [0])
        self.assertEqual(s4.told("T1 tape.level"), [80])
        self.assertEqual([m for m in s4.sent["usb"] if m[0] == 0xBD], [fb(107, 2), fb(107, 3)])
        self.assertEqual((w.mat, s4.open), ({}, 0))

    def test_a_material_switched(self):
        s4 = FakeS4("mixer.level1", "T1 disc.level", "T1 tape.level", "T1 tape.sos", T1="disc")
        s4.turn("T1 disc.level", 70)
        s4.turn("T1 tape.level", 70)  # the same CC and the same value: it goes out all the same
        s4.at(20, s4.choices.update, {0x100001: "tape"})
        s4.at(21, s4.turn, "T1 disc.level", 20)  # not loaded any more
        s4.at(22, s4.choices.update, {0x100001: None})  # one that isn't known
        s4.at(23, s4.choices.update, {0x100001: "disc"})
        s4.run(30)
        self.assertEqual([m for m in s4.sent["usb"] if m[0] != 0xBF], [
            fb(107, 2), fb(107, 3), fb(102, 0), s4.cc("T1 disc.level", 70),
            fb(102, 1), s4.cc("T1 tape.level", 70), s4.cc("T1 tape.sos", 0), fb(102, 0), s4.cc("T1 disc.level", 20)])
        self.assertIn("memory: T1 tape -> None", s4.logs)

    def test_a_controller_turns_a_knob(self):
        """The app is a few CCs behind. Its older values don't go out: they would pull the knob back on the side that
        turns it. At the end both sides show what the S-4 has, and a knob turned on the S-4 itself goes out again."""
        for lag in (0.002, 0.012, 0.027, 0.06):
            s4 = FakeS4("mixer.level1")
            for i in range(80):
                s4.controller(20 + 0.01 * i, "mixer.level1", 20 + i, lag, ("usb", "trs")[i % 2])
            s4.at(25, s4.turn, "mixer.level1", 50)
            s4.at(26, s4.turn, "mixer.level1", 99)  # back to what the controller sent last
            s4.run(30)
            self.assertEqual(s4.told("mixer.level1"), [0, 50, 99], f"{lag} s behind")

    def test_an_app_that_hangs_for_a_moment(self):
        """It follows a controller half a second late. Older values may go out then, but not as the last word."""
        s4 = FakeS4("mixer.level1")
        for i in range(30):
            s4.controller(20 + 0.01 * i, "mixer.level1", 20 + i, 0.5)
        s4.run(30)
        self.assertEqual(s4.told("mixer.level1")[-1], 49)

    def test_a_cc_that_overtakes_a_value(self):
        """A knob is turned on the S-4, and a moment later by a controller. When the MIDI loop has the controller's CC
        before the older value it is to send, that value stays out."""
        for ms in range(40):  # the reading comes within 20 ms, the loop 10 ms later
            s4 = FakeS4("mixer.level1")
            s4.loop_late = lambda: 0.01
            s4.at(20, s4.turn, "mixer.level1", 50)
            s4.controller(20 + ms / 1000, "mixer.level1", 90)
            s4.run(22)
            self.assertEqual([s4.shown[p][s4.cc("mixer.level1", 0)[:2]] for p in ("usb", "trs")], [90, 90], f"{ms} ms")

    def test_a_reading_that_is_held_up(self):
        """Under load the audio may take the CPU in the middle of a reading. What it has read is as old as the reading,
        whenever it gets on: a controller has turned the knob since."""
        s4 = FakeS4("mixer.level1")
        s4.at(20, lambda: (s4.turn("mixer.level1", 50), setattr(s4, "read_takes", 0.3)))
        s4.controller(20.1, "mixer.level1", 90)
        s4.run(25)
        self.assertEqual(s4.told("mixer.level1"), [0])

    def test_asked_while_the_app_is_busy(self):
        """An app that loads a project follows a controller up to a second late. Asked for everything meanwhile, the
        watcher has the older value to tell. The new one goes out once the S-4 has it."""
        for port in ("usb", "trs"):
            s4 = FakeS4("mixer.level1")
            s4.controller(20, "mixer.level1", 90, 0.9)
            s4.at(20.5, s4.ask, port)
            s4.at(20.6, lambda: self.assertEqual(s4.shown[port][s4.cc("mixer.level1", 0)[:2]], 0))
            s4.run(25)
            self.assertEqual([s4.shown[p][s4.cc("mixer.level1", 0)[:2]] for p in ("usb", "trs")], [90, 90], port)

    def test_what_waited_goes_with_the_app(self):
        """A value held back when the app exits isn't sent after the next one's look."""
        s4 = FakeS4("mixer.level1")
        s4.controller(20, "mixer.level1", 90)
        s4.at(20.05, setattr, s4, "started", None)
        s4.at(21, lambda: (s4.turn("mixer.level1", 30), setattr(s4, "started", 2)))
        s4.run(40)
        self.assertEqual(s4.told("mixer.level1"), [0, 30])

    def test_what_the_s4_makes_of_a_cc(self):
        """A CC the S-4 takes as another value (a step of a choice, say) is put right on both sides, once it rests."""
        s4 = FakeS4("mixer.level1")
        s4.controller(20.00, "mixer.level1", 64)
        s4.controller(20.05, "mixer.level1", 62, becomes=60)
        s4.at(20.14, lambda: self.assertEqual(s4.told("mixer.level1"), [0]))
        s4.at(20.18, lambda: self.assertEqual(s4.told("mixer.level1"), [0, 60]))
        s4.run(30)
        self.assertEqual(s4.told("mixer.level1"), [0, 60])

    def test_a_controller_turned_during_a_look(self):
        """What a look finds is old by the time it is sent. A knob that a controller has set meanwhile keeps the
        controller's value on both sides, or gets what the S-4 made of it."""
        names = [f"mixer.{k}{t}" for k in ("level", "cutoff", "pan") for t in (1, 2, 3, 4)]
        s4 = FakeS4(*names)
        when = (8.1, 8.5, 8.9, 8.93, 8.96, 8.98, 8.995, 9.001, 9.004, 9.008, 9.02, 9.1)  # the look ends at 9
        for name, t in zip(names, when):
            s4.controller(t, name, 90, 0.03, becomes=88 if name == "mixer.pan1" else None)
        s4.run(12)
        for name, t in zip(names, when):
            has = 88 if name == "mixer.pan1" else 90
            self.assertEqual([s4.shown[p][s4.cc(name, 0)[:2]] for p in ("usb", "trs")], [has, has], (name, t))
            if t < 9:
                self.assertNotIn(0, s4.told(name))  # nor does the old value go out first

    def test_both_sides_end_up_with_what_the_s4_has(self):
        """Controllers on both sides, the S-4's own knobs and requests for everything at any moment, an app that is up to
        60 ms behind, at times up to a second, and a MIDI loop up to 5 ms: whatever crosses, both sides show the S-4's
        values once it rests."""
        rnd = random.Random(1)
        names = ["mixer.level1", "mixer.cutoff1", "mixer.pan1", "T1 tape.level", "T1 tape.sos"]
        for n in range(150):
            s4 = FakeS4(*names, T1="tape")
            s4.loop_late = lambda: rnd.choice((0, 0, 0.001, 0.005)) * rnd.random()
            t = {name: 7.0 for name in names}  # the look goes from 8 to 9
            values = {name: rnd.sample(range(128), 128) for name in names}  # each only once: every change can be seen
            for _ in range(60):
                name = rnd.choice(names)
                t[name] += rnd.choice((0.001, 0.01, 0.05, 0.1, 0.3)) * rnd.random() * 2
                v = values[name].pop()
                if rnd.random() < 0.8:
                    s4.controller(t[name], name, v, rnd.choice((0.001, 0.02, 0.06, 0.06, 1)) * rnd.random(),
                                  rnd.choice(("usb", "trs")), values[name].pop() if rnd.random() < 0.3 else None)
                else:
                    s4.at(t[name], s4.turn, name, v)
                if t[name] > 9.5 and rnd.random() < 0.2:
                    s4.at(t[name] + rnd.random(), s4.ask, rnd.choice(("usb", "trs")))
            s4.run(max(t.values()) + 6)
            for name in names:
                v, = struct.unpack_from("<f", s4.buf, s4.addr[name] + 0x140)
                has = bridge.nearest_cc(s4.row[name]["values"], v)
                self.assertEqual([s4.shown[p][s4.cc(name, 0)[:2]] for p in ("usb", "trs")], [has, has], (n, name))

    def test_offset(self):
        """DISC's OFFSET goes as far as the sample is long. The table has it for one of 8 s."""
        s4 = FakeS4("T1 disc.offset", T1="disc")
        struct.pack_into("<f", s4.buf, 0x140, 0)
        s4.at(20, setattr, s4, "range", (-0.5, 0.5))
        for t, seconds in ((21, -0.5), (22, 0.2087), (23, 0.5)):
            s4.at(t, struct.pack_into, "<f", s4.buf, 0x140, seconds)
        s4.at(24, setattr, s4, "range", (-8.0, 8.0))  # another sample, and the same half a second
        # where the range isn't one or can't be read (another OS version), the table holds, and all goes on
        for i, r in enumerate(((float("nan"), float("nan")), OSError(errno.EIO, "Input/output error"),
                               OverflowError("Python int too large to convert to C long"), struct.error("8 bytes"))):
            s4.at(27 + 3 * i, setattr, s4, "range", r)
            s4.at(29 + 3 * i, struct.pack_into, "<f", s4.buf, 0x140, i)
        s4.run(40)
        self.assertEqual(s4.told("T1 disc.offset"), [64, 0, 90, 127, 67, 64, 71, 79, 87])
        self.assertEqual((len(s4.looks), s4.states()), (1, [2, 3]))

    def test_start_and_length(self):
        """DISC's START and LENGTH: the CC for both ports, then the exact place on the grid for s4tools."""
        names = "T1 disc.start", "T1 disc.length"
        s4 = FakeS4(*names, T1="disc")
        start, length = (s4.addr[n] for n in names)

        def put(addr, beats, region):
            struct.pack_into("<f", s4.buf, addr + 0x140, beats)
            s4.regions[addr] = region
        put(start, 0, (7, 0, 11.5))      # 12 beats on 1/8
        put(length, 12, (7, 0.5, 12))
        s4.at(20, put, start, 11.5, (7, 0, 11.5))
        s4.at(20, put, length, 12, (7, 0.5, 0.5))  # START leaves one step
        s4.at(21, put, start, 11.5, (8, 0, 11.75))  # another grid, the same place
        s4.at(22, put, start, 11.5, None)           # can't be read: nothing goes out
        s4.run(25)
        self.assertEqual(s4.told("T1 disc.start"), [0, 127, 124])
        self.assertEqual(s4.told("T1 disc.length"), [127])
        said = [m for m in s4.sent["usb"] if m[:2] == fb(116, 0)[:2]]
        self.assertEqual(said, [bridge.region_msg(1, 48, (7, 0, 11.5), 0), bridge.region_msg(1, 49, (7, 0.5, 12), 12),
                                bridge.region_msg(1, 48, (7, 0, 11.5), 11.5),
                                bridge.region_msg(1, 49, (7, 0.5, 0.5), 12),
                                bridge.region_msg(1, 48, (8, 0, 11.75), 11.5)])
        self.assertFalse([m for m in s4.sent["trs"] if m[0] == 0xBD])
        self.assertEqual(len(s4.looks), 1)

    def test_tape_length(self):
        """TAPE's LENGTH: at 90 BPM its 30 s are 45 beats. Only the loaded material's LENGTH goes out."""
        s4 = FakeS4("T2 tape.length", "T2 disc.length", T1="disc", T2="tape")
        for a in s4.addr.values():
            struct.pack_into("<f", s4.buf, a + 0x140, 4)
            s4.regions[a] = (4, 0, 45)
        s4.at(20, struct.pack_into, "<f", s4.buf, 0x140, 20)
        s4.run(22)
        self.assertEqual(s4.told("T2 tape.length"), [0, 50])
        self.assertEqual([m for m in s4.sent["usb"] if m[:2] == fb(116, 0)[:2]],
                         [bridge.region_msg(2, 49, (4, 0, 45), v, True) for v in (4, 20)])
        self.assertEqual(s4.sent["usb"][-1][-12:], fb(116, 46) + fb(117, 0) + fb(118, 20) + fb(119, 0))

    def test_tape_cc(self):
        for hi, step in ((45, 4), (45, 16), (60, 2), (60, 1)):  # the curve measured on the S-4
            b = hi / step
            for k in range(1, int(b) + 1):
                cc = bridge.tape_cc((1, 0, hi), k * step, step)
                self.assertEqual(int(1 + cc / 127 * (b - 1) + 0.5), k)
            self.assertEqual(bridge.tape_cc((1, 0, hi), hi, step), 127)
        self.assertEqual([bridge.tape_cc((0, 0, 30), v, 0) for v in (0, 8.749521, 30)], [0, 37, 127])
        self.assertEqual(bridge.tape_cc((1, 0, 30), 30, 32), 127)  # under one step in 30 s

    def test_start_turned_from_outside(self):
        """Live drags START: nothing comes back until it rests, then the step the S-4 made of it."""
        s4 = FakeS4("T1 disc.start", T1="disc")
        s4.regions[0] = (6, 0, 7)
        struct.pack_into("<f", s4.buf, 0x140, 0)
        for i in range(10):
            s4.at(20 + i * 0.03, lambda v: s4.router.handle("usb", bytes([0xB0, 48, v])), 10 * i)
            s4.at(20.01 + i * 0.03, struct.pack_into, "<f", s4.buf, 0x140, round(10 * i / 127 * 7))
        s4.run(22)
        said = [m for m in s4.sent["usb"] if m[:2] == fb(116, 0)[:2]]
        self.assertEqual(said, [bridge.region_msg(1, 48, (6, 0, 7), 0), bridge.region_msg(1, 48, (6, 0, 7), 5)])
        self.assertEqual(s4.told("T1 disc.start"), [0, 91])

    def test_region_cc(self):
        for n in (1, 2, 8, 24, 128):  # every step comes back from its CC, by the curve measured on the S-4
            for k in range(n):
                cc = bridge.region_cc((6, 0, n - 1), k, 1)
                self.assertEqual(int(cc / 127 * (n - 1) + 0.5), k)
        self.assertEqual(bridge.region_cc((0, 0, 8.0), 4.0, 0), 64)
        self.assertEqual(bridge.region_cc((1, 32, 20.5), 12, 32), 127)  # a sample shorter than one step
        self.assertEqual(bridge.region_msg(2, 49, (7, 0.5, 12), 12)[-12:], fb(116, 14) + fb(117, 0) + fb(118, 12) + fb(119, 0))

    def test_region(self):
        mem = s4mem.Memory.__new__(s4mem.Memory)
        modes = b"".join(struct.pack("<4f184x", g, 12, 0, g) for g in s4mem.GRIDS)

        def read(a, n):
            return {0x1188: struct.pack("<I", mode), 0x1198: struct.pack("<Q", 0x9000)}.get(a) or modes[a - 0x9000:][:n]
        mem.read = read
        for mode in range(11):
            self.assertEqual(s4mem.region(mem, 0x1000), (mode, s4mem.GRIDS[mode], 12))
        mode = 11
        self.assertIsNone(s4mem.region(mem, 0x1000))
        mode, modes = 3, struct.pack("<4f184x", 0, 12, 0, 1) * 11  # the steps aren't the grid's
        self.assertIsNone(s4mem.region(mem, 0x1000))

    def test_value_range(self):
        mem = s4mem.Memory.__new__(s4mem.Memory)
        data = {0x1198: struct.pack("<Q", 0x9000), 0x9000: struct.pack("<ff", -0.5, 0.5)}
        mem.read = lambda a, n: data[a][:n]
        self.assertEqual(s4mem.value_range(mem, 0x1000), (-0.5, 0.5))

    def test_proc_that_cant_be_read_is_not_an_exit(self):
        s4 = FakeS4("mixer.level1")
        s4.at(20, setattr, s4, "start_time", mock.Mock(side_effect=OSError(errno.EMFILE, "Too many open files")))
        s4.at(30, s4.turn, "mixer.level1", 90)
        s4.run(40)
        self.assertEqual((len(s4.looks), s4.states(), s4.told("mixer.level1")[1:]), (1, [2, 3], [90]))


class FeedbackRouterTest(unittest.TestCase):
    """Channel 14: s4tools' commands in from USB, and the bridge's reports kept off USB when a controller sends them."""

    def test_commands_from_usb_are_kept(self):
        r = bridge.Router()
        self.assertEqual(r.handle("usb", bytes([0xBD, 3, 1, 0xBD, 9, 2])), [("ctl", fb(3, 1)), ("ctl", fb(9, 2))])
        self.assertEqual(r.handle("usb", bytes([0xBD, 3, 0, 9, 1])), [("ctl", fb(3, 0)), ("ctl", fb(9, 1))])  # running
        self.assertEqual(r.values, {})

    def test_cc_3_on_other_channels_and_reports_from_usb_pass(self):
        r = bridge.Router()
        cc3 = bytes([0xB0, 3, 1])
        self.assertEqual(r.handle("usb", cc3), [("app_usb", cc3), ("trs", cc3)])
        self.assertEqual(r.handle("usb", fb(102, 1)), [("app_usb", fb(102, 1)), ("trs", fb(102, 1))])
        self.assertEqual(r.handle("usb", fb(14, 5)), [("app_usb", fb(14, 5)), ("trs", fb(14, 5))])

    def test_reports_from_trs_stay_off_usb(self):
        r = bridge.Router()
        for cc in (102, 106, 110, 119):
            self.assertEqual(r.handle("trs", fb(cc, 1)), [("app_trs", fb(cc, 1))])
        self.assertEqual(r.values[(14, 106)], 1)
        self.assertEqual(r.handle("trs", fb(101, 1)), [("app_trs", fb(101, 1)), ("usb", fb(101, 1))])
        self.assertEqual(r.handle("trs", fb(120, 1)), [("app_trs", fb(120, 1)), ("usb", fb(120, 1))])
        # TRS can't arm threshold REC: CC 3 and 9 from there are ordinary CCs
        self.assertEqual(r.handle("trs", fb(3, 0)), [("app_trs", fb(3, 0)), ("usb", fb(3, 0))])

    def test_tune_request_still_answered_from_trs(self):
        self.assertEqual(bridge.Router().handle("trs", bytes([0xF6])), [("trs", "dump")])


class ControlTest(unittest.TestCase):
    def feed(self, c, *ccs):
        return [c.feed(cc, v) for cc, v in ccs]

    def test_arm_burst(self):
        c = threshctl.Control()
        got = self.feed(c, (3, 1), (9, 2), (3, 2), (9, 30), (3, 3), (9, 4), (3, 0), (9, 1))
        self.assertEqual(got[:-1], [None] * 7)
        self.assertEqual(got[-1], (1, {1: 2, 2: 30, 3: 4}))

    def test_a_command_clears_the_settings(self):
        c = threshctl.Control()
        self.feed(c, (3, 1), (9, 2), (3, 0), (9, 3))
        self.assertEqual(self.feed(c, (3, 0), (9, 1)), [None, (1, {})])

    def test_stray_writes_are_ignored(self):
        c = threshctl.Control()
        self.assertEqual(self.feed(c, (9, 1), (3, 4), (9, 1), (3, 1), (9, 2), (9, 3)), [None] * 6)
        self.assertEqual(c.regs, {1: 2})  # the second CC 9 had nothing selected
        self.assertEqual(self.feed(c, (3, 0), (5, 1), (9, 2)), [None, None, (2, {1: 2})])


class HelloTest(unittest.TestCase):
    def watcher(self, state=3):
        w = bridge.MemWatcher(bridge.Router(), None, None)
        w.watched = [bridge.Watched(0, 16, 47, [], "mixer.level2")]
        w.watched[0].last_cc = 90
        w.mat, w.state = {1: "tape"}, state
        return w

    def test_dump_order(self):
        thresh = types.SimpleNamespace(status_block=lambda: [fb(109, 2), fb(108, 3)])
        self.assertEqual(bridge.dump_msgs("usb", self.watcher(), thresh),
                         [fb(106, 1), fb(107, 3), fb(109, 2), fb(108, 3), fb(102, 1), bytes([0xBF, 47, 90])])
        self.assertEqual(bridge.dump_msgs("trs", self.watcher(), thresh), [bytes([0xBF, 47, 90])])

    def test_without_memory_reading_or_threshold_rec(self):
        self.assertEqual(bridge.dump_msgs("usb", None, None), [fb(106, 1), fb(107, 0), fb(108, 0)])
        self.assertEqual(bridge.dump_msgs("trs", None, None), [])
        self.assertEqual(bridge.hello(self.watcher(4), None), [fb(106, 1), fb(107, 4), fb(108, 0)])

    def test_a_failing_memory_reading_leaves_the_hello(self):
        w, logs = self.watcher(), []
        w.watched[0].ch = None
        with mock.patch.object(bridge, "log", lambda *a: logs.append(a)):
            self.assertEqual(bridge.dump_msgs("usb", w, None), [fb(106, 1), fb(107, 3), fb(108, 0)])
        self.assertEqual([a[:2] for a in logs], [("memory:", "TypeError")])

    def test_a_failing_threshold_rec_says_not_installed(self):
        def broken():
            raise OSError("broken")
        logs = []
        with mock.patch.object(bridge, "log", lambda *a: logs.append(a)):
            self.assertEqual(bridge.hello(None, types.SimpleNamespace(status_block=broken))[2], fb(108, 0))
        self.assertEqual([(a[0], a[1], str(a[2])) for a in logs], [("threshold REC:", "OSError", "broken")])

    def test_rec_dest(self):
        self.assertEqual(bridge.rec_dest("/dev/snd/midiC4D2"), "32:0")
        self.assertEqual(bridge.rec_dest("/dev/snd/midiC5D2"), "36:0")
        self.assertIsNone(bridge.rec_dest("/dev/pts/3"))
        self.assertIsNone(bridge.rec_dest(None))

    def test_the_numbers_agree(self):
        """The bridge and threshctl.py each have the channel-14 numbers (threshctl has to load without the bridge)."""
        self.assertEqual(bridge.FB_STATUS, threshctl.FB)
        self.assertEqual((bridge.THRESH_CC, bridge.TARGET_CC, bridge.EVENT_CC),
                         (threshctl.THRESH_CC, threshctl.TARGET_CC, threshctl.EVENT_CC))
        self.assertEqual((bridge.CTL_SELECT, bridge.CTL_WRITE), (threshctl.Control.SELECT, threshctl.Control.WRITE))
        self.assertEqual((bridge.HELLO_CC, bridge.PROTO, bridge.MEM_CC), (106, 1, 107))
        self.assertEqual(list(bridge.REPORTS), list(range(102, 120)))


# A stand-in for s4-thresh: it writes its arguments, its pid and its signal masks to $FAKE_DIR, then prints what the
# real one prints, following $FAKE_DIR/plan:
#   take       pre-roll (with --delay), listening, start, stop, exit 0
#   fail       exit 1
#   crash      pre-roll, listening, start, then SIGKILL to itself
#   wait       pre-roll, listening, then waits for SIGTERM and exits 0
#   wait-take  the same, with start, and "stop: ..., at exit" after SIGTERM
#   stuck      pre-roll, listening, start, then ignores SIGTERM (as if stuck in JACK)
#   hang       prints nothing (SIGTERM kills it)
FAKE_THRESH = """#!/bin/sh
printf '%s\\n' "$@" > "$FAKE_DIR/argv"
echo $$ > "$FAKE_DIR/pid"
grep -E '^Sig(Ign|Blk)' /proc/$$/status > "$FAKE_DIR/sigs"
policy() { set -- $(cut -d')' -f2- /proc/$$/stat); echo "${39}" >> "$FAKE_DIR/policy"; }
policy
plan=$(cat "$FAKE_DIR/plan")
case $plan in
  fail) exit 1 ;;
  hang) exec sleep 30 ;;
esac
term=
trap 'term=1' TERM
case " $* " in
  *" --delay "*) echo "pre-roll: track2:in_1 now hears system:capture_1 8 periods (42.7 ms) late; if this is killed hard, reconnect them with jack_connect system:capture_1 track2:in_1" ;;
esac
echo "listening to system:capture_1,system:capture_2 at 48000 Hz, 256 frames; threshold -30 dB -> REC t2"
case $plan in
  take) echo "start: REC t2, sent 0.80 ms after the period that crossed began"; echo "stop: REC t2"; exit 0 ;;
  crash) echo "start: REC t2, sent 0.80 ms after the period that crossed began"; kill -9 $$ ;;
  wait-take) echo "start: REC t2, sent 0.80 ms after the period that crossed began" ;;
  stuck) echo "start: REC t2, sent 0.80 ms after the period that crossed began"; trap '' TERM
         while :; do sleep 0.02; done ;;
esac
while [ -z "$term" ]; do sleep 0.02; done
[ "$plan" = wait-take ] && echo "stop: REC t2, at exit"
exit 0
"""
# jack_connect logs its arguments and exits with $FAKE_DIR/jack_connect_exit (0 without it); jack_lsp prints
# $FAKE_DIR/lsp (and fails without it)
FAKE_JACK_CONNECT = """#!/bin/sh
echo "$@" >> "$FAKE_DIR/jack_connect"
set -- $(cut -d')' -f2- /proc/$$/stat)
echo "${39}" >> "$FAKE_DIR/policy"
exit $(cat "$FAKE_DIR/jack_connect_exit" 2>/dev/null || echo 0)
"""
FAKE_JACK_LSP = """#!/bin/sh
cat "$FAKE_DIR/lsp"
"""
# pidof prints $FAKE_DIR/app, the stand-in for the S-4 app (on an S-4 the real one runs too), and logs that it ran and
# its scheduling policy
FAKE_PIDOF = """#!/bin/sh
set -- $(cut -d')' -f2- /proc/$$/stat)
echo "policy ${39}" >> "$FAKE_DIR/pidof"
cat "$FAKE_DIR/app" 2>/dev/null
"""
LSP = """system:capture_1
   mix:in_2
   track1:in_2
system:capture_2
   track2:in_1
   mix:in_1
track2:in_1
   system:capture_2
"""
T2 = {1: 2, 2: 30, 3: 4}  # T2, -30 dB, Stops after 2 s


def executable(path, text):
    with open(path, "w", newline="\n") as f:
        f.write(text)
    os.chmod(path, 0o755)


class FakeThresh:
    """A temporary folder with the fake s4-thresh, its off and USB state files, and fake jack_connect, jack_lsp and
    pidof on PATH."""

    def __init__(self):
        self.dir = tempfile.mkdtemp(prefix="s4thresh-test-")
        self.bin = os.path.join(self.dir, "s4-thresh")
        self.off = os.path.join(self.dir, "s4-thresh.off")
        self.udc = os.path.join(self.dir, "udc-state")
        os.mkdir(os.path.join(self.dir, "bin"))
        executable(self.bin, FAKE_THRESH)
        executable(os.path.join(self.dir, "bin", "jack_connect"), FAKE_JACK_CONNECT)
        executable(os.path.join(self.dir, "bin", "jack_lsp"), FAKE_JACK_LSP)
        executable(os.path.join(self.dir, "bin", "pidof"), FAKE_PIDOF)
        self.state("configured")
        self.plan("wait")
        self.env = dict(os.environ, S4MB_THRESH=self.bin, S4MB_THRESH_OFF=self.off, S4MB_UDC=self.udc,
                        FAKE_DIR=self.dir, PATH=os.path.join(self.dir, "bin") + os.pathsep + os.environ["PATH"])

    def plan(self, plan):
        self.write("plan", plan)

    def write(self, name, text):
        with open(os.path.join(self.dir, name), "w") as f:
            f.write(text)

    def state(self, s):
        with open(self.udc, "w") as f:
            f.write(s + "\n")

    def read(self, name):
        try:
            with open(os.path.join(self.dir, name)) as f:
                return f.read()
        except FileNotFoundError:
            return ""

    def argv(self):
        return self.read("argv").splitlines()

    def remove(self):
        shutil.rmtree(self.dir, ignore_errors=True)


@unittest.skipUnless(LINUX, "needs Linux")
class ThreshTest(unittest.TestCase):
    def setUp(self):
        self.fake = FakeThresh()
        self.sent, self.taps, self.logs, self.alive = [], [], [], True
        self.patch = mock.patch.object(threshctl, "log", lambda *a: self.logs.append(" ".join(map(str, a))))
        self.patch.start()
        # the fake jack_connect, run by the bridge with its own environment
        self.env_patch = mock.patch.dict(os.environ, PATH=self.fake.env["PATH"], FAKE_DIR=self.fake.dir)
        self.env_patch.start()
        self.th = self.make()

    def tearDown(self):
        pid = self.th.pid
        self.th.stop(1.5)
        if pid:  # a fake that ignores SIGTERM, left behind by a failure: still our child, so its pid is ours
            try:
                if os.waitpid(pid, os.WNOHANG) == (0, 0):
                    os.kill(pid, signal.SIGKILL)
                    os.waitpid(pid, 0)
            except ChildProcessError:
                pass
        self.env_patch.stop()
        self.patch.stop()
        self.fake.remove()

    def make(self, **kw):
        kw.setdefault("app_pid", lambda: 4242)
        kw.setdefault("app_alive", lambda pid: self.alive)
        th = threshctl.Thresh(send=self.sent.extend, tap=self.taps.append, rec_dest="32:0", env=self.fake.env, **kw)
        th.CHECK_EVERY = 0.05
        return th

    def run_until(self, cond, timeout=5.0):
        end = time.monotonic() + timeout
        while not cond():
            self.assertLess(time.monotonic(), end, f"timed out; sent {self.sent}, log {self.logs}")
            fd = self.th.fileno()
            if fd is not None and select.select([fd], [], [], 0.02)[0]:
                self.th.read()
            elif fd is None:
                time.sleep(0.02)
            self.th.tick()

    def finished(self):
        self.run_until(lambda: not self.th.running())

    def arm(self, regs=T2, plan="wait"):
        self.fake.plan(plan)
        self.th.command(1, dict(regs))

    def test_states(self):
        self.assertEqual(self.th.status_block(), [fb(108, 2)])
        os.chmod(self.fake.bin, 0o644)
        self.assertEqual(self.th.available(), 0)  # there, but not executable
        os.remove(self.fake.bin)
        self.assertEqual(self.th.status_block(), [fb(108, 0)])
        executable(self.fake.bin, FAKE_THRESH)
        open(self.fake.off, "w").close()
        self.assertEqual(self.th.status_block(), [fb(108, 1)])

    def test_arguments(self):
        self.arm()
        self.assertEqual(self.sent, [fb(109, 2), fb(108, 3)])  # at spawn, before s4-thresh says anything
        self.run_until(lambda: self.th.listening)
        self.assertEqual(self.fake.argv(), ["--thresh", "-30", "--target", "t2", "--hold", "2", "--once",
                                            "--parent", str(os.getpid()), "--rec-dest", "32:0", "--delay", "42"])
        self.assertEqual(self.th.swaps, [("system:capture_1", "track2:in_1")])
        self.th.command(2, {})
        self.finished()
        self.sent.clear()
        self.th.rec_dest = None
        self.arm({1: 0, 2: 0, 3: 1})  # MAIN, 0 dB, half a second: no pre-roll
        self.run_until(lambda: self.th.listening)
        self.assertEqual(self.fake.argv(), ["--thresh", "0", "--target", "main", "--hold", "0.5", "--once",
                                            "--parent", str(os.getpid())])
        self.assertEqual(self.sent, [fb(109, 0), fb(108, 3)])

    def test_pre_roll_and_inputs_from_the_environment(self):
        self.fake.env.update(S4MB_THRESH_DELAY="0", S4MB_THRESH_IN="jackhit:out_1,jackhit:out_2")
        self.th = self.make()
        self.arm({1: 4, 2: 60, 3: 0})
        self.run_until(lambda: self.th.listening)
        self.assertEqual(self.fake.argv(), ["--thresh", "-60", "--target", "t4", "--hold", "0", "--once",
                                            "--parent", str(os.getpid()), "--rec-dest", "32:0",
                                            "--in", "jackhit:out_1,jackhit:out_2"])

    def test_a_take(self):
        self.arm(plan="take")
        self.finished()
        self.assertEqual(self.sent, [fb(109, 2), fb(108, 3),
                                     fb(110, 1), fb(109, 2), fb(108, 4),  # REC sent: recording
                                     fb(110, 2), fb(108, 2)])             # ended after the quiet: ready again
        self.assertEqual(self.taps, [])

    def test_stop_from_s4tools(self):
        self.arm(plan="wait-take")
        self.run_until(lambda: self.th.started)
        self.th.command(2, {})
        self.finished()
        self.assertEqual(self.sent[-2:], [fb(110, 3), fb(108, 2)])
        self.assertIn("thresh: stop: REC t2, at exit", self.logs)
        self.assertEqual(self.taps, [])  # s4-thresh ended its own take
        self.assertFalse(any("SIGKILL" in m for m in self.logs))
        self.sent.clear()
        self.th.command(2, {})  # nothing running: just the state
        self.assertEqual(self.sent, [fb(108, 2)])

    def test_refusals(self):
        for regs in ({1: 2, 2: 30}, {1: 5, 2: 30, 3: 4}, {1: 2, 2: 61, 3: 4}, {1: 2, 2: 30, 3: 21}, {}):
            self.sent.clear()
            self.th.command(1, regs)
            self.assertEqual(self.sent, [fb(110, 10), fb(108, 2)], regs)
        self.sent.clear()
        self.arm()
        self.th.command(1, dict(T2))
        self.assertEqual(self.sent[2:], [fb(110, 11), fb(109, 2), fb(108, 3)])
        self.th.stop(1.5)
        open(self.fake.off, "w").close()
        self.sent.clear()
        self.th.command(1, dict(T2))
        self.assertEqual(self.sent, [fb(110, 12), fb(108, 1)])
        os.remove(self.fake.off)
        os.remove(self.fake.bin)
        self.sent.clear()
        self.th.command(1, dict(T2))
        self.assertEqual(self.sent, [fb(110, 12), fb(108, 0)])
        executable(self.fake.bin, FAKE_THRESH)
        self.th = self.make(app_pid=lambda: None)
        self.sent.clear()
        self.th.command(1, dict(T2))
        self.assertEqual(self.sent, [fb(110, 13), fb(108, 2)])
        self.assertFalse(self.th.running())

    def test_unknown_commands_are_ignored(self):
        for cmd in (0, 4, 127):
            self.th.command(cmd, dict(T2))
        self.assertEqual(self.sent, [])
        self.assertFalse(self.th.running())

    def test_s4_thresh_fails(self):
        self.arm(plan="fail")
        self.finished()
        self.assertEqual(self.sent[-2:], [fb(110, 20), fb(108, 2)])

    def test_s4_thresh_cannot_start(self):
        executable(self.fake.bin, "not a program\n")  # no #! line: posix_spawn fails
        self.arm()
        self.assertEqual(self.sent, [fb(110, 20), fb(108, 2)])
        self.assertFalse(self.th.running())

    def test_s4_thresh_hangs(self):
        self.th.START_WAIT = 0.3
        self.arm(plan="hang")
        self.finished()
        self.assertEqual(self.sent[-2:], [fb(110, 20), fb(108, 2)])
        self.assertEqual(self.taps, [])
        self.assertEqual(self.fake.read("jack_connect"), "")  # it hadn't taken any input

    def test_s4_thresh_dies_mid_take(self):
        self.arm(plan="crash")
        self.finished()
        self.assertEqual(self.fake.read("jack_connect"), "system:capture_1 track2:in_1\n")
        self.assertEqual(self.taps, [bytes([0x9F, 38, 127]), bytes([0x8F, 38, 0])])  # REC T2, to end the take
        self.assertEqual(self.sent[-2:], [fb(110, 21), fb(108, 2)])

    def test_input_not_put_back(self):
        self.fake.write("jack_connect_exit", "1")
        self.arm(plan="crash")
        self.finished()
        self.assertEqual(self.fake.read("jack_connect"), "system:capture_1 track2:in_1\n")
        self.assertEqual(len(self.taps), 2)  # the take is still ended
        self.assertEqual(self.sent[-2:], [fb(110, 22), fb(108, 2)])  # no jack_lsp: it can't tell, so it says so
        self.assertTrue(any("Put it back with: jack_connect system:capture_1 track2:in_1" in m for m in self.logs))
        self.sent.clear()
        self.fake.write("lsp", LSP)  # jack_lsp works, but capture_1 doesn't feed track2:in_1
        self.arm(plan="crash")
        self.finished()
        self.assertEqual(self.sent[-2:], [fb(110, 22), fb(108, 2)])

    def test_input_back_already(self):
        # jack_connect fails for a connection that is there (s4-thresh had put it back): jack_lsp says it's back
        self.fake.write("jack_connect_exit", "1")
        self.fake.write("lsp", "system:capture_1\n   track1:in_2\n   track2:in_1\n")
        self.arm(plan="crash")
        self.finished()
        self.assertEqual(self.sent[-2:], [fb(110, 21), fb(108, 2)])

    def test_no_jack_tools(self):
        with mock.patch.dict(os.environ, PATH=os.path.join(self.fake.dir, "none")):
            self.arm(plan="crash")
            self.finished()
        self.assertEqual(len(self.taps), 2)
        self.assertEqual(self.sent[-2:], [fb(110, 22), fb(108, 2)])

    def test_jack_lsp_connections(self):
        conns = threshctl.connections(LSP + "\n   \nusb-in:capture_9\n")
        self.assertEqual(conns["system:capture_1"], {"mix:in_2", "track1:in_2"})
        self.assertEqual(conns["system:capture_2"], {"track2:in_1", "mix:in_1"})
        self.assertEqual(conns["usb-in:capture_9"], set())
        self.assertEqual(threshctl.connections(""), {})

    def test_stuck_after_sigterm(self):
        self.th.KILL_AFTER = 0.3
        self.arm(plan="stuck")
        self.run_until(lambda: self.th.started)
        self.th.command(2, {})
        t = time.monotonic()
        self.finished()
        self.assertGreater(time.monotonic() - t, 0.3)  # SIGTERM first, and time to clean up
        self.assertTrue(any("SIGKILL" in m for m in self.logs))
        # then what a crash gets: the input put back and the take ended
        self.assertEqual(self.fake.read("jack_connect"), "system:capture_1 track2:in_1\n")
        self.assertEqual(self.taps, [bytes([0x9F, 38, 127]), bytes([0x8F, 38, 0])])
        self.assertEqual(self.sent[-2:], [fb(110, 21), fb(108, 2)])
        self.sent.clear()
        self.arm()  # and it can be armed again
        self.assertEqual(self.sent, [fb(109, 2), fb(108, 3)])

    def test_app_restarts_while_stuck(self):
        """A stop, s4-thresh stuck in JACK, then the S-4 app restarts: SIGKILL then, not KILL_AFTER later, and no REC
        or reconnection, which would reach the new app."""
        self.arm(plan="stuck")
        self.run_until(lambda: self.th.started)
        self.th.command(2, {})
        end = time.monotonic() + 0.2  # several checks with the app still there
        while time.monotonic() < end:
            self.th.tick()
            time.sleep(0.02)
        self.assertTrue(self.th.running())
        self.assertFalse(self.th.killed)
        self.alive = False
        t = time.monotonic()
        self.finished()
        self.assertLess(time.monotonic() - t, self.th.KILL_AFTER)
        self.assertTrue(self.th.killed)
        self.assertEqual(self.taps, [])
        self.assertEqual(self.fake.read("jack_connect"), "")
        self.assertEqual(self.sent[-2:], [fb(110, 6), fb(108, 2)])

    def test_s4_thresh_dies_after_the_app_went(self):
        """s4-thresh killed by a signal before a check has found the app gone: still no REC or reconnection."""
        self.th.CHECK_EVERY = 100  # no check during the run
        self.alive = False
        self.arm(plan="crash")
        self.finished()
        self.assertTrue(any("nothing to put back or end" in m for m in self.logs))
        self.assertEqual(self.taps, [])
        self.assertEqual(self.fake.read("jack_connect"), "")
        self.assertEqual(self.sent[-2:], [fb(110, 6), fb(108, 2)])

    def test_no_keepalive(self):
        self.th.ALIVE = 0.3
        self.arm()
        end = time.monotonic() + 0.6
        while time.monotonic() < end:  # keepalives hold it
            self.th.command(3, {})
            time.sleep(0.05)
            self.th.tick()
        self.assertTrue(self.th.running())
        self.finished()
        self.assertEqual(self.sent[-2:], [fb(110, 4), fb(108, 2)])

    def test_usb_gone(self):
        self.th.UDC_GRACE = 0.2
        self.arm()
        self.run_until(lambda: self.th.listening)
        self.fake.state("not attached")
        self.finished()
        self.assertEqual(self.sent[-2:], [fb(110, 5), fb(108, 2)])

    def test_app_restarted(self):
        self.arm(plan="wait-take")
        self.run_until(lambda: self.th.started)
        self.alive = False
        self.finished()
        self.assertEqual(self.sent[-2:], [fb(110, 6), fb(108, 2)])
        # SIGKILL, and nothing put back or ended: the track's ports and the take went with the old app, and a REC
        # would start a take in the new one
        self.assertTrue(self.th.killed)
        self.assertNotIn("thresh: stop: REC t2, at exit", self.logs)
        self.assertEqual(self.taps, [])
        self.assertEqual(self.fake.read("jack_connect"), "")

    def test_an_app_restart_comes_first(self):
        """When another end comes in the same check, the app restart still decides: SIGKILL and no clean-up."""
        self.arm(plan="wait-take")
        self.run_until(lambda: self.th.started)
        self.th.ALIVE, self.alive = 0, False  # no keepalive, and the app gone
        time.sleep(0.01)
        self.finished()
        self.assertEqual(self.sent[-2:], [fb(110, 6), fb(108, 2)])
        self.assertTrue(self.th.killed)
        self.assertEqual(self.taps, [])
        self.assertEqual(self.fake.read("jack_connect"), "")

    def test_rec_goes_before_the_input_is_put_back(self):
        """After a crash mid-take, REC ends the take before the slower jack_connect, so stopping the bridge then
        can't leave the S-4 recording; and the reaped s4-thresh is never signalled again."""
        order = []
        self.th.tap = lambda m: order.append(("tap", m))

        def stopped(argv, end):  # the bridge gets SIGTERM while jack_connect runs
            order.append(("jack", argv[0]))
            raise SystemExit(0)
        self.arm(plan="crash")
        with mock.patch.object(threshctl, "jack", stopped), mock.patch.object(threshctl.os, "kill") as kill:
            with self.assertRaises(SystemExit):
                self.finished()
            self.assertEqual(order, [("tap", bytes([0x9F, 38, 127])), ("tap", bytes([0x8F, 38, 0])),
                                     ("jack", "jack_connect")])
            self.assertFalse(self.th.running())
            self.sent.clear()
            self.th.stop(1.5)
            kill.assert_not_called()
        self.assertEqual(self.sent, [fb(108, 0)])

    def test_the_oldest_s4_is_the_app(self):
        """pidof S4 can also find a child the app has just forked: the app is the one that started first."""
        out = types.SimpleNamespace(stdout="400 300 200 100\n")
        starts = {300: 50, 200: 10, 100: None}  # 100 has exited

        def start(pid):
            if pid == 400:
                raise OSError(errno.EMFILE, "Too many open files")  # can't tell: left out
            return starts[pid]
        with mock.patch.object(s4mem.subprocess, "run", return_value=out) as run, \
                mock.patch.object(s4mem, "start_time", start):
            self.assertEqual(s4mem.app_pid(self.logs.append), 200)
        self.assertLessEqual(run.call_args[1]["timeout"], 2)  # a pidof that hangs doesn't hold MIDI up for good
        self.assertEqual(self.logs, ["pid 400: [Errno 24] Too many open files"])
        with mock.patch.object(s4mem.subprocess, "run", return_value=types.SimpleNamespace(stdout="")):
            self.assertIsNone(s4mem.app_pid())

    def test_the_app_is_followed_by_its_start_time(self):
        """Not by its name: a stand-in for the S-4 app called sleep keeps a run going until it exits."""
        app = subprocess.Popen(["sleep", "30"])
        try:
            self.th = self.make(app_pid=lambda: app.pid, app_alive=None)
            self.arm()
            self.run_until(lambda: self.th.listening)
            end = time.monotonic() + 0.3  # several checks
            while time.monotonic() < end:
                self.th.tick()
                time.sleep(0.02)
            self.assertTrue(self.th.running())
            self.assertEqual(self.th.app_start, s4mem.start_time(app.pid))
            self.th.app_start -= 1  # as if another process had got the app's pid
            self.finished()
            self.assertEqual(self.sent[-2:], [fb(110, 6), fb(108, 2)])
            self.sent.clear()
            self.arm()
            self.run_until(lambda: self.th.listening)
            app.kill()
            app.wait()
            self.finished()
            self.assertEqual(self.sent[-2:], [fb(110, 6), fb(108, 2)])
        finally:
            if app.poll() is None:
                app.kill()
                app.wait()

    def test_the_app_counts_as_running_when_proc_cant_be_read(self):
        """Only clear evidence is an app restart. /proc/<app>/stat failing otherwise (out of file descriptors or
        memory) mid-take isn't: the run carries on, rather than SIGKILL with nothing cleaned up."""
        app = subprocess.Popen(["sleep", "30"])
        real_open, fails = open, []

        def emfile(path, *a, **kw):
            if path == f"/proc/{app.pid}/stat":
                fails.append(path)
                raise OSError(errno.EMFILE, "Too many open files")
            return real_open(path, *a, **kw)
        try:
            self.th = self.make(app_pid=lambda: app.pid, app_alive=None)
            self.arm(plan="wait-take")
            self.run_until(lambda: self.th.started)
            with mock.patch.object(threshctl.s4mem, "open", emfile, create=True):
                end = time.monotonic() + 0.3  # several checks
                while time.monotonic() < end:
                    self.th.tick()
                    time.sleep(0.02)
            self.assertGreater(len(fails), 1)
            self.assertTrue(self.th.running())
            self.assertIsNone(self.th.reason)
            self.assertEqual(sum("can't check the S-4 app" in m for m in self.logs), 1)  # said once
            app.kill()
            app.wait()
            self.finished()  # a real restart is still seen
            self.assertEqual(self.sent[-2:], [fb(110, 6), fb(108, 2)])
        finally:
            if app.poll() is None:
                app.kill()
                app.wait()

    def test_start_time(self):
        with open("/proc/uptime") as f:
            now = float(f.read().split()[0]) * os.sysconf("SC_CLK_TCK")
        p = subprocess.Popen(["sleep", "10"])
        try:
            self.assertLess(abs(s4mem.start_time(p.pid) - now), 5 * os.sysconf("SC_CLK_TCK"))
            self.assertGreaterEqual(s4mem.start_time(p.pid), s4mem.start_time(os.getpid()))
        finally:
            p.kill()
            p.wait()
        stat = "77 (S4 (x)) R 1 1 1 0 -1 4 0 0 0 0 1 2 0 0 20 0 9 0 5000 {} 100 18446744073709551615"
        for size, start in ((90000000, 5000), (0, None)):  # exiting: its memory has gone, the process not yet
            with mock.patch.object(s4mem, "open", mock.mock_open(read_data=stat.format(size).encode()), create=True):
                self.assertEqual(s4mem.start_time(77), start)
        p = subprocess.Popen(["true"])
        end = time.monotonic() + 5
        while s4mem.start_time(p.pid) is not None:  # exited, not yet reaped: a zombie counts as gone
            self.assertLess(time.monotonic(), end)
            time.sleep(0.01)
        with open(f"/proc/{p.pid}/stat") as f:
            self.assertIn(") Z ", f.read())
        p.wait()
        self.assertIsNone(s4mem.start_time(p.pid))
        with mock.patch.object(s4mem, "open", side_effect=OSError(errno.ENOMEM, "Cannot allocate memory"),
                               create=True):
            with self.assertRaises(OSError):  # can't tell, which isn't "exited"
                s4mem.start_time(os.getpid())

    def test_take_too_long(self):
        self.th.MAX_TAKE = 0.3
        self.arm(plan="wait-take")
        self.finished()
        self.assertEqual(self.sent[-2:], [fb(110, 7), fb(108, 2)])

    def test_stop_when_the_bridge_exits(self):
        self.arm(plan="wait-take")
        self.run_until(lambda: self.th.started)
        pid = self.th.pid
        self.sent.clear()
        self.th.stop(1.5)
        self.assertFalse(self.th.running())
        self.assertIsNone(self.th.fileno())
        self.assertIn("thresh: stop: REC t2, at exit", self.logs)  # s4-thresh ended its take
        self.assertEqual(self.sent, [fb(110, 8), fb(108, 0)])  # and s4tools hears that threshold REC has gone
        with self.assertRaises(ChildProcessError):
            os.waitpid(pid, os.WNOHANG)  # reaped
        self.sent.clear()
        self.th.stop(1.5)  # with no run: the state only
        self.assertEqual(self.sent, [fb(108, 0)])

    def test_child_runs_at_normal_priority(self):
        try:  # the bridge runs at real-time priority on the S-4: do the same here
            os.sched_setscheduler(0, os.SCHED_FIFO, os.sched_param(1))
        except OSError:
            self.skipTest("needs permission to set SCHED_FIFO (root)")
        try:
            self.arm()
        finally:
            os.sched_setscheduler(0, os.SCHED_OTHER, os.sched_param(0))
        self.run_until(lambda: self.th.listening)
        self.assertEqual(os.sched_getscheduler(self.th.pid), os.SCHED_OTHER)

    def test_child_has_sigpipe_default(self):
        self.arm()
        self.run_until(lambda: self.th.listening)
        sigs = dict(line.split(":") for line in self.fake.read("sigs").split("\n") if line)
        self.assertFalse(int(sigs["SigIgn"], 16) & (1 << (signal.SIGPIPE - 1)))  # Python ignores it; the child doesn't


# runs the bridge's main() as on the S-4, except for its real-time priority
DRIVER = """import os, runpy, sys
sys.path.insert(0, os.path.dirname(sys.argv[1]))
def not_here(*a):
    raise OSError("not in tests")
os.sched_setscheduler = not_here
sys.argv = sys.argv[1:]
runpy.run_path(sys.argv[0], run_name="__main__")
"""
ARM_T2 = [0xBD, 3, 1, 0xBD, 9, 2, 0xBD, 3, 2, 0xBD, 9, 30, 0xBD, 3, 3, 0xBD, 9, 4, 0xBD, 3, 0, 0xBD, 9, 1]
STOP = [0xBD, 3, 0, 0xBD, 9, 2]


@unittest.skipUnless(LINUX, "needs Linux")
class BridgeTest(unittest.TestCase):
    """The whole bridge, with pseudo-terminals for its four MIDI ports, no memory reading, the fake s4-thresh, and
    sleep for the S-4 app."""
    DRIVER, ENV = DRIVER, {"S4MB_MEM": "0"}

    def setUp(self):
        import tty  # Unix only
        self.fake = FakeThresh()
        self.app = None
        self.start_app()
        self.sock = os.path.join(self.fake.dir, "net.sock")
        self.ports, env = {}, dict(self.fake.env, S4MB_NET=self.sock, **self.ENV)
        for name, var in (("usb", "S4MB_USB"), ("trs", "S4MB_TRS"), ("app_usb", "S4MB_APP_USB"),
                          ("app_trs", "S4MB_APP_TRS")):
            master, slave = os.openpty()
            tty.setraw(slave)  # bytes as they are: 0x03 isn't ^C here
            os.set_blocking(master, False)
            self.ports[name] = (master, slave)
            env[var] = os.ttyname(slave)
        self.parsers = {n: bridge.Parser() for n in self.ports}
        self.got = {n: [] for n in self.ports}
        self.log = open(os.path.join(self.fake.dir, "bridge.log"), "w+")
        here = os.path.dirname(os.path.abspath(__file__))
        self.proc = subprocess.Popen([sys.executable, "-c", self.DRIVER, os.path.join(here, "s4-midi-bridge.py")],
                                     env=env, stdout=self.log, stderr=self.log)

    def tearDown(self):
        if self.proc.poll() is None:
            self.proc.kill()
            self.proc.wait()
        try:  # a fake s4-thresh left behind by a failure
            os.kill(int(self.fake.read("pid")), signal.SIGKILL)
        except (ValueError, ProcessLookupError):
            pass
        self.stop_app()
        for master, slave in self.ports.values():
            os.close(master)
            os.close(slave)
        self.log.close()
        self.fake.remove()

    def start_app(self):
        self.app = subprocess.Popen(["sleep", "60"])
        self.fake.write("app", str(self.app.pid))

    def stop_app(self):
        if self.app:
            self.fake.write("app", "")
            self.app.kill()
            self.app.wait()
            self.app = None

    def bridge_log(self):
        self.log.flush()
        self.log.seek(0)
        return self.log.read()

    def send(self, port, data):
        os.write(self.ports[port][0], bytes(data))

    def pump(self, timeout):
        names = {master: n for n, (master, _) in self.ports.items()}
        for master in select.select(list(names), [], [], timeout)[0]:
            try:
                data = os.read(master, 4096)
            except OSError:
                continue
            self.got[names[master]] += self.parsers[names[master]].feed(data)

    def expect(self, port, msgs, timeout=3.0):
        end = time.monotonic() + timeout
        while len(self.got[port]) < len(msgs) and time.monotonic() < end:
            self.pump(0.05)
        got, self.got[port] = self.got[port][:len(msgs)], self.got[port][len(msgs):]
        self.assertEqual(got, msgs, f"on {port}; the bridge's log:\n{self.bridge_log()}")

    def nothing_more(self, wait=0.3):
        end = time.monotonic() + wait
        while time.monotonic() < end:
            self.pump(0.05)
        self.assertEqual(self.got, {n: [] for n in self.ports}, self.bridge_log())

    def test_bridge(self):
        hello = [fb(106, 1), fb(107, 0), fb(108, 2)]  # memory reading off here; threshold REC ready
        self.expect("usb", hello)  # when it opens the USB port, unasked
        self.send("usb", [0xF6])
        self.expect("usb", hello)
        self.send("trs", [0xF6])  # TRS gets the values only, and there are none
        # pass-through and the echo, with a report from TRS kept off USB
        self.send("usb", [0xB0, 46, 64])
        self.expect("app_usb", [bytes([0xB0, 46, 64])])
        self.expect("trs", [bytes([0xB0, 46, 64])])
        self.send("trs", [0xBD, 106, 1, 0xB0, 47, 1])
        self.expect("app_trs", [fb(106, 1), bytes([0xB0, 47, 1])])
        self.expect("usb", [bytes([0xB0, 47, 1])])
        self.nothing_more()

        # arm T2, a take starts, s4tools stops it
        self.fake.plan("wait-take")
        self.send("usb", ARM_T2)
        self.expect("usb", [fb(109, 2), fb(108, 3), fb(110, 1), fb(109, 2), fb(108, 4)])
        self.assertEqual(self.fake.argv(), ["--thresh", "-30", "--target", "t2", "--hold", "2", "--once",
                                            "--parent", str(self.proc.pid), "--delay", "42"])
        self.send("usb", STOP)
        self.expect("usb", [fb(110, 3), fb(108, 2)])
        self.nothing_more()  # the commands reached neither the app nor the TRS jacks

        # s4-thresh killed mid-take: the bridge puts the input back and ends the take
        self.fake.plan("crash")
        self.send("usb", ARM_T2)
        self.expect("usb", [fb(109, 2), fb(108, 3), fb(110, 1), fb(109, 2), fb(108, 4), fb(110, 21), fb(108, 2)])
        self.expect("app_usb", [bytes([0x9F, 38, 127]), bytes([0x8F, 38, 0])])
        self.assertEqual(self.fake.read("jack_connect"), "system:capture_1 track2:in_1\n")

        # the S-4 app goes away while armed (SIGKILL, nothing put back), and then can't be armed
        self.fake.plan("wait")
        self.send("usb", ARM_T2)
        self.expect("usb", [fb(109, 2), fb(108, 3)])
        self.stop_app()
        self.expect("usb", [fb(110, 6), fb(108, 2)], timeout=4)
        self.assertEqual(self.fake.read("jack_connect"), "system:capture_1 track2:in_1\n")  # still the crash's only
        self.send("usb", ARM_T2)
        self.expect("usb", [fb(110, 13), fb(108, 2)])

        # switched off
        open(self.fake.off, "w").close()
        self.send("usb", ARM_T2 + [0xF6])
        self.expect("usb", [fb(110, 12), fb(108, 1)] + [fb(106, 1), fb(107, 0), fb(108, 1)])
        os.remove(self.fake.off)

        # the bridge stopped while a take runs (init.d's SIGTERM): s4-thresh ends it and is reaped
        self.start_app()
        self.fake.plan("wait-take")
        self.send("usb", ARM_T2)
        self.expect("usb", [fb(109, 2), fb(108, 3), fb(110, 1), fb(109, 2), fb(108, 4)])
        child = int(self.fake.read("pid"))
        self.proc.terminate()
        self.assertEqual(self.proc.wait(timeout=5), 0)
        self.assertIn("thresh: stop: REC t2, at exit", self.bridge_log())
        with self.assertRaises(ProcessLookupError):
            os.kill(child, 0)
        self.expect("usb", [fb(110, 8), fb(108, 0)])  # threshold REC goes with MIDI feedback
        self.nothing_more(0.1)


@unittest.skipUnless(LINUX, "needs Linux")
class NetTest(BridgeTest):
    """The same service with a computer connected over the network."""

    def connect(self):
        import socket
        s = socket.socket(socket.AF_UNIX)
        s.settimeout(3)
        s.connect(self.sock)
        return s

    def heard(self, s, *msgs):
        want, got = b"".join(msgs), b""
        while len(got) < len(want):
            data = s.recv(len(want) - len(got))
            self.assertTrue(data, f"closed after {got.hex(' ')}")
            got += data
        self.assertEqual(got, want)

    def test_bridge(self):
        hello = [fb(106, 1), fb(107, 0), fb(108, 2)]
        self.expect("usb", hello)
        self.assertEqual(os.stat(self.sock).st_mode & 0o777, 0o600)
        a = self.connect()
        self.heard(a, *hello)
        cc, clock = bytes([0xB0, 46, 64]), b"\xf8"
        a.sendall(cc)
        for p in ("app_usb", "usb", "trs"):
            self.expect(p, [cc])
        self.send("app_usb", clock)
        self.expect("usb", [clock])
        self.heard(a, clock)
        self.send("trs", cc)
        self.expect("app_trs", [cc])
        self.expect("usb", [cc])
        self.heard(a, cc)
        a.sendall(b"\xf6")
        self.heard(a, *hello)

        # armed from the network with no USB: the run goes on past the USB watchdog's grace
        self.fake.write("udc", "not attached")
        self.fake.plan("wait")
        a.sendall(bytes(ARM_T2))
        self.heard(a, fb(109, 2), fb(108, 3))
        self.expect("usb", [fb(109, 2), fb(108, 3)])
        time.sleep(4.5)
        a.close()  # the network goes for a while, and the run is still there after it
        time.sleep(5)
        a = self.connect()
        self.heard(a, fb(106, 1), fb(107, 0), fb(109, 2), fb(108, 3))
        a.sendall(bytes(STOP))
        self.heard(a, fb(110, 3), fb(108, 2))
        self.expect("usb", [fb(110, 3), fb(108, 2)])

        # a new connection takes over, and USB goes on when it leaves too
        b = self.connect()
        self.heard(b, *hello)
        self.assertEqual(a.recv(10), b"\xff")  # the sign that another one took its place
        self.assertEqual(a.recv(10), b"")
        a.close()
        b.sendall(cc)
        for p in ("app_usb", "usb", "trs"):
            self.expect(p, [cc])
        b.close()
        self.send("usb", cc)
        self.expect("app_usb", [cc])
        self.expect("trs", [cc])
        # one that stops reading is let go, and the service doesn't wait for it
        c = self.connect()
        self.heard(c, *hello)
        end = time.monotonic() + 10
        while "doesn't keep up" not in self.bridge_log() and time.monotonic() < end:
            try:
                self.send("app_usb", clock * 1000)
            except BlockingIOError:
                pass  # the pseudo-terminal is full: the service is on its way through it
            self.pump(0.01)
        self.assertIn("doesn't keep up", self.bridge_log())
        c.close()
        self.assertIsNone(self.proc.poll())


# A stand-in for the S-4 app: the objects s4mem.py looks for, where it expects them, in this process's heap. Each track
# has its material slot and its eight devices, SENDS last, with 16 parameters each; the mixer's come after them.
# T1's TAPE is at the start of a mapping of its own, with a pointer to it among the other devices. Lines on stdin change
# them: "T1 poly.cutoff 0.5", "mixer.level2 -12", "material 1 2". With "empty" it has none.
FAKE_APP = """import ctypes, json, mmap, os, struct, sys
sys.path.insert(0, sys.argv[1])
import s4mem
with open(s4mem.APP, "rb") as f:
    program = mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ)
base = s4mem.Memory(os.getpid()).base
libc = ctypes.CDLL(None)
# PR_SET_PTRACER, PR_SET_PTRACER_ANY: on Ubuntu, only root may read another program's memory without this
libc.prctl(0x59616d61, ctypes.c_ulong(-1), 0, 0, 0)
if sys.argv[2:] == ["empty"]:
    print("ready", flush=True)
    sys.stdin.read()
    sys.exit()
libc.sbrk.restype, libc.sbrk.argtypes = ctypes.c_void_p, [ctypes.c_ssize_t]
at = libc.sbrk(1 << 20) + 0xFFF & ~0xFFF
with open(sys.argv[1] + "/s4cc-bridge.json") as f:
    table = json.load(f)["params"]
where = {}
def put(a, data):
    ctypes.memmove(a, data, len(data))
def params(dev, name):
    global at
    keys = [k.split(".")[1] for k in table if k.startswith(dev + ".")]
    for i, key in enumerate(keys + [f"other{i}" for i in range(16 - len(keys))]):
        put(at, struct.pack("<Q", base + s4mem.PARAM_VTS[i % 3]))
        put(at + s4mem.KEY_OFF, struct.pack("<QQ", at + s4mem.KEY_OFF + 16, len(key)) + key.encode())
        where[name + "." + key] = at + s4mem.VALUE_OFF
        at += 0x208
    at += 0x800
types = {v: k for k, v in s4mem.DEVICES.items()}
for t in (1, 2, 3, 4):
    put(at, struct.pack("<Q", base + s4mem.SLOT_VT))
    put(at + s4mem.LOADED_OFF, struct.pack("<I", 1))  # TAPE
    put(at + s4mem.SLOT_VT2_OFF, struct.pack("<Q", base + s4mem.SLOT_VT2))
    where[f"material {t}"] = at + s4mem.LOADED_OFF
    at += 0x90
    for dev in ("disc", "tape", "poly", "mosaic", "ring", "deform", "vast", "sends"):
        heap = at
        if (t, dev) == (1, "tape"):
            libc.mmap.restype = ctypes.c_void_p
            block = libc.mmap(None, ctypes.c_size_t(0x6000), 3, 0x22, -1, ctypes.c_long(0))  # private, anonymous
            for end in (block, block + 0x5000):
                libc.mprotect(ctypes.c_void_p(end), ctypes.c_size_t(0x1000), 0)  # not to be read
            at = block + 0x1010
            put(heap, struct.pack("<Q", at))
        put(at, struct.pack("<Q", base + types[dev]))
        at += 0x40
        params(dev, f"T{t} {dev}")
        if (t, dev) == (1, "tape"):
            at = heap + 0x40
params("mixer", "mixer")
offset = where["T1 disc.offset"] - s4mem.VALUE_OFF  # T1's sample is half a second long
put(offset + s4mem.RANGE_OFF, struct.pack("<Q", offset + 0x1b0))
where["range"] = offset + s4mem.RANGE_OFF + 4  # half of that pointer: -1 makes it one that no program can have
put(offset + 0x1b0, struct.pack("<ff", -0.5, 0.5))
print("ready", flush=True)
for line in sys.stdin:
    name, v = line.rsplit(None, 1)
    put(where[name], struct.pack("<I", int(v)) if name.startswith("material") else struct.pack("<f", float(v)))
"""
# main() with its real-time priority, looking sooner after the app starts and checking on it more often
MEMORY_DRIVER = """import importlib.util, os, sys
sys.path.insert(0, os.path.dirname(sys.argv[1]))
spec = importlib.util.spec_from_file_location("bridge", sys.argv[1])
bridge = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bridge)
bridge.MemWatcher.SETTLE, bridge.MemWatcher.CHECK_EVERY = 0.2, 0.2
real = sys.setswitchinterval
def noted(s):
    real(s)
    with open(os.environ["FAKE_DIR"] + "/switchinterval", "w") as f:
        f.write(str(s))
sys.setswitchinterval = noted
if os.environ.get("SLOW_LOOK"):
    import s4mem
    s4mem.LOOK = [sys.executable, "-c", "import sys, time; sys.path.insert(0, sys.argv[1]); import s4mem; "
                  "s4mem.end_with(0); open(sys.argv[2], 'w').write('looking'); time.sleep(60)",
                  os.path.dirname(sys.argv[1]), os.environ["SLOW_LOOK"]]
bridge.main()
"""


def threads(pid):
    """{thread id: (scheduling policy, real-time priority)} of a process."""
    found = {}
    for tid in os.listdir(f"/proc/{pid}/task"):
        with open(f"/proc/{pid}/task/{tid}/stat") as f:
            fields = f.read().rpartition(")")[2].split()  # from field 3 on
        found[int(tid)] = (int(fields[38]), int(fields[37]))
    return found


def children(pid):
    found = []
    for p in filter(str.isdigit, os.listdir("/proc")):
        try:
            with open(f"/proc/{p}/stat") as f:
                if int(f.read().rpartition(")")[2].split()[1]) == pid:
                    found.append(int(p))
        except (FileNotFoundError, ProcessLookupError):
            pass
    return found


@unittest.skipUnless(LINUX, "needs Linux")
class MemoryBridgeTest(BridgeTest):
    """The whole bridge with its memory reading, on FAKE_APP. Any program file will do for the app's."""
    DRIVER, ENV = MEMORY_DRIVER, {"S4MB_APP": os.path.realpath(shutil.which("sleep") or "")}
    test_bridge = None

    def start_app(self, *args):
        here = os.path.dirname(os.path.abspath(__file__))
        self.app = subprocess.Popen([sys.executable, "-B", "-c", FAKE_APP, here, *args], stdin=subprocess.PIPE,
                                    stdout=subprocess.PIPE, universal_newlines=True, bufsize=1,
                                    env=dict(os.environ, **self.ENV))
        self.assertEqual(self.app.stdout.readline(), "ready\n")
        try:
            open(f"/proc/{self.app.pid}/mem", "rb").close()
        except PermissionError:
            self.stop_app()
            self.fake.remove()
            self.skipTest("this Linux lets only root read another program's memory")
        self.fake.write("app", str(self.app.pid))

    def stop_app(self):
        app = self.app
        super().stop_app()
        if app:
            app.stdin.close()
            app.stdout.close()

    def turn(self, name, v):
        self.app.stdin.write(f"{name} {v}\n")

    def until(self, cond, timeout=10.0):
        end = time.monotonic() + timeout
        while not cond():
            self.assertLess(time.monotonic(), end, f"timed out; got {self.got}; the log:\n{self.bridge_log()}")
            self.pump(0.02)

    def count(self, *tape):
        """How many CCs all the values are, with TAPE on these tracks and POLY on the others."""
        n = {}
        for k in bridge.MemWatcher(bridge.Router(), None, None).table:
            n[k.split(".")[0]] = n.get(k.split(".")[0], 0) + 1
        mixer, _, tape_n, poly = n.pop("mixer"), n.pop("disc"), n.pop("tape"), n.pop("poly")
        return mixer + 4 * sum(n.values()) + len(tape) * tape_n + (4 - len(tape)) * poly

    def reading(self):
        """Waits for a look and everything it sends. Returns what came out of USB and TRS."""
        values = self.count(1, 2, 3, 4)
        self.until(lambda: len(self.got["trs"]) >= values and sum(m[0] != 0xBD for m in self.got["usb"]) >= values)
        usb, trs = self.got["usb"], self.got["trs"]
        self.got["usb"], self.got["trs"] = [], []
        self.assertEqual(len(trs), values, self.bridge_log())
        self.assertEqual([m for m in usb if m[0] != 0xBD], trs)
        return usb, trs

    def test_reading(self):
        usb, _ = self.reading()
        states = [m for m in usb if m[0] == 0xBD]
        self.assertIn(states[:3], [[fb(106, 1), fb(107, v), fb(108, 2)] for v in (1, 2)])  # the hello
        self.assertEqual(states[3:], [fb(107, 2), fb(107, 3)] + [fb(102 + t, 1) for t in range(4)])  # TAPE
        table = bridge.MemWatcher(bridge.Router(), None, None).table
        cc = {k: (row["cc"], row["values"]) for k, row in table.items()}

        # a knob turned on the S-4 goes out of both ports
        level, values = cc["mixer.level2"]
        t = time.monotonic()
        self.turn("mixer.level2", values[90])
        self.expect("usb", [bytes([0xBF, level, 90])])
        self.assertLess(time.monotonic() - t, 1)
        self.expect("trs", [bytes([0xBF, level, 90])])
        # one that follows a CC from USB doesn't
        self.send("usb", [0xBF, level, 80])
        self.expect("app_usb", [bytes([0xBF, level, 80])])
        self.expect("trs", [bytes([0xBF, level, 80])])  # the echo
        self.turn("mixer.level2", values[80])
        self.nothing_more()
        # nor does one of a material the track hasn't loaded, until it is
        key = next(k for k in cc if k.startswith("poly."))
        self.turn(f"T3 {key}", cc[key][1][70])
        self.nothing_more()
        self.turn("material 3", 2)
        poly = sum(k.startswith("poly.") for k in cc)
        self.until(lambda: len(self.got["trs"]) >= poly and len(self.got["usb"]) > poly)
        self.assertEqual(self.got["usb"][0], fb(104, 2))
        self.assertIn(bytes([0xB2, cc[key][0], 70]), self.got["trs"])
        self.assertEqual(self.got["usb"][1:], self.got["trs"])
        self.got["usb"], self.got["trs"] = [], []
        # and all of it is in the answer to a Tune Request
        self.send("usb", [0xF6])
        self.until(lambda: len(self.got["usb"]) >= 7 + self.count(1, 2, 4))
        got, self.got["usb"] = self.got["usb"], []
        self.assertEqual(len(got), 7 + self.count(1, 2, 4))
        self.assertEqual(got[:7], [fb(106, 1), fb(107, 3), fb(108, 2), fb(102, 1), fb(103, 1), fb(104, 2), fb(105, 1)])
        self.assertIn(bytes([0xBF, level, 80]), got)
        self.assertIn(bytes([0xB2, cc[key][0], 70]), got)
        self.nothing_more()
        # a controller turns a knob, and the app is one CC behind: nothing comes back, and the last value stands
        for v in range(80, 40, -1):
            self.turn("mixer.level2", values[v])
            self.send("trs", [0xBF, level, v - 1])
            self.pump(0.01)
        self.turn("mixer.level2", values[40])
        self.expect("usb", [bytes([0xBF, level, v - 1]) for v in range(80, 40, -1)])
        self.expect("app_trs", [bytes([0xBF, level, v - 1]) for v in range(80, 40, -1)])
        self.nothing_more()
        # DISC's OFFSET, with a sample of half a second
        self.turn("material 1", 0)
        disc = sum(k.startswith("disc.") for k in cc)
        self.until(lambda: len(self.got["trs"]) >= disc and len(self.got["usb"]) > disc)
        self.got["usb"], self.got["trs"] = [], []
        self.turn("T1 disc.offset", 0.2087)
        self.expect("usb", [bytes([0xB0, cc["disc.offset"][0], 90])])
        # its range can't be read: it goes out as with a sample of 8 s, and the reading goes on
        self.turn("range", -1)
        self.turn("T1 disc.offset", 4)
        self.turn("mixer.level2", values[70])
        for msg in (bytes([0xB0, cc["disc.offset"][0], 95]), bytes([0xBF, level, 70])):
            self.until(lambda: msg in self.got["usb"])

    def test_the_regular_check_starts_no_process(self):
        self.reading()
        looked = self.fake.read("pidof")
        t, seen = time.monotonic(), set()
        while time.monotonic() - t < 1.5:  # seven checks
            seen.update(children(self.proc.pid))
            self.pump(0.001)
        self.assertEqual(seen, set())
        self.assertEqual(self.fake.read("pidof"), looked)
        self.send("usb", ARM_T2)  # nor does an arm look for the app: MIDI would wait for it
        self.expect("usb", [fb(109, 2), fb(108, 3)])
        self.assertEqual(self.fake.read("pidof"), looked)
        self.assertEqual(self.fake.read("switchinterval"), "0.0005")  # MIDI waits no longer for the reading

    def test_the_app_restarts(self):
        self.reading()
        t = time.monotonic()
        self.stop_app()
        self.expect("usb", [fb(107, 1)])
        self.assertLess(time.monotonic() - t, 2)
        self.start_app()
        usb, _ = self.reading()
        self.assertEqual([m for m in usb if m[:2] == fb(107, 0)[:2]], [fb(107, 2), fb(107, 3)])

    def test_a_look_fails(self):
        self.stop_app()
        self.start_app("empty")
        self.until(lambda: fb(107, 4) in self.got["usb"])
        self.assertIn("memory: RuntimeError found 0 parameters, expected over 500: another S-4 OS version? "
                      "(looking again in 10 s)", self.bridge_log())

    def test_a_look_ends_with_the_service(self):
        """However it ends: here with SIGKILL, in the middle of a look."""
        self.proc.kill()
        self.proc.wait()
        mark = os.path.join(self.fake.dir, "slow-look")
        here = os.path.dirname(os.path.abspath(__file__))
        env = dict(self.fake.env, SLOW_LOOK=mark, **self.ENV)
        env.update({f"S4MB_{n.upper()}": os.ttyname(slave) for n, (_, slave) in self.ports.items()})
        self.proc = subprocess.Popen([sys.executable, "-c", self.DRIVER, os.path.join(here, "s4-midi-bridge.py")],
                                     env=env, stdout=self.log, stderr=self.log)
        self.until(lambda: os.path.exists(mark))
        looking = children(self.proc.pid)
        self.assertEqual(len(looking), 1)
        self.proc.kill()
        self.proc.wait()
        self.until(lambda: s4mem.start_time(looking[0]) is None, timeout=2)

    def test_only_the_midi_loop_is_real_time(self):
        """Not the memory reading, not a look, nor any program it starts."""
        try:
            os.sched_setscheduler(0, os.SCHED_FIFO, os.sched_param(1))
            os.sched_setscheduler(0, os.SCHED_OTHER, os.sched_param(0))
        except OSError:
            self.skipTest("needs permission to set SCHED_FIFO (root)")
        seen = set()
        end = time.monotonic() + 10
        while len(self.got["trs"]) < 10 and time.monotonic() < end:  # until the look is over
            for pid in children(self.proc.pid):
                try:
                    seen.update(threads(pid).values())
                except (FileNotFoundError, ProcessLookupError):
                    pass
            self.pump(0.001)
        self.reading()
        self.assertEqual(seen, {(os.SCHED_OTHER, 0)})
        found = threads(self.proc.pid)
        self.assertEqual(found.pop(self.proc.pid), (os.SCHED_FIFO, bridge.RT_PRIO))
        self.assertEqual(set(found.values()), {(os.SCHED_OTHER, 0)})  # the memory reading
        self.assertLess(bridge.RT_PRIO, 5)  # the S-4 app's audio threads
        # threshold REC: s4-thresh, and jack_connect after it died (and pidof, from before the look)
        self.fake.plan("crash")
        self.send("usb", ARM_T2)
        self.until(lambda: fb(110, 21) in self.got["usb"])
        self.assertEqual(set(self.fake.read("pidof").split("\n")), {f"policy {os.SCHED_OTHER}", ""})
        self.assertEqual(self.fake.read("policy").split(), [str(os.SCHED_OTHER)] * 2)


class PortsTest(unittest.TestCase):
    def test_rawmidi_path(self):
        self.assertEqual(bridge.rawmidi_path("hw:3,0"), "/dev/snd/midiC3D0")
        self.assertEqual(bridge.rawmidi_path("hw:0,0,0"), "/dev/snd/midiC0D0")


if __name__ == "__main__":
    unittest.main()
