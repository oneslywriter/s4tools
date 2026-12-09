"""Tests for MIDI feedback (the bridge): its parsing and routing, what it tells s4tools, threshold REC with a
fake s4-thresh, and audio routing (routectl.py, s4-routing.py) with a fake JACK and a fake helper. Run on any computer:
python device/midi-bridge/test_bridge.py. The threshold REC, audio routing helper and end-to-end tests need Linux
(/proc, ptys, posix_spawn) and are skipped elsewhere."""
import errno
import hashlib
import importlib.util
import io
import os
import queue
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
routectl = load("routectl", "routectl.py")
sys.modules.setdefault("routectl", routectl)  # s4-routing.py imports it: the same module, for mock.patch
s4routing = load("s4routing", "s4-routing.py")
LINUX = sys.platform.startswith("linux")
HERE = os.path.dirname(os.path.abspath(__file__))


def fb(cc, v):
    return bytes([0xBD, cc, v])


TRACKS_FIRST = [4, 5, 6, 7, 8, 9, 10, 11, 2, 3] + [0] * 10  # the preset: T1-T4 on USB out 1-8, main on 9-10


def route_burst(values, cmd=1):
    """s4tools' register writes for an apply: registers 10-29 in order, then register 4."""
    out = []
    for i, v in enumerate(values):
        out += [0xBD, 3, 10 + i, 0xBD, 9, v]
    return out + [0xBD, 3, 4, 0xBD, 9, cmd]


def route_block(values, missing, state):
    """The routing block: 113/114 for each channel, then 112 and 111."""
    msgs = []
    for i, v in enumerate(values):
        msgs += [fb(113, i), fb(114, v)]
    return msgs + [fb(112, missing), fb(111, state)]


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

    def test_snapshot(self):
        w = bridge.MemWatcher.__new__(bridge.MemWatcher)
        w.watched = [bridge.Watched(0, 16, 7, [], "a"), bridge.Watched(0, 2, 9, [], "b")]
        w.watched[0].last_cc = 100
        self.assertEqual(w.snapshot(), [bytes([0xBF, 7, 100])])

    def test_only_the_loaded_material_is_sent(self):
        W = bridge.Watched
        w = bridge.MemWatcher.__new__(bridge.MemWatcher)
        w.watched = [W(0, 1, 46, [], "T1 disc.speed", track=1, material="disc"),
                     W(0, 1, 46, [], "T1 tape.speed", track=1, material="tape"),
                     W(0, 1, 62, [], "T1 mosaic.pitch", track=1)]
        for x, v in zip(w.watched, (10, 20, 30)):
            x.last_cc = v
        w.mat = {}  # choice unknown: everything
        self.assertEqual(w.snapshot(), [bytes([0xB0, 46, 10]), bytes([0xB0, 46, 20]), bytes([0xB0, 62, 30])])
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

    def test_spans_group_close_values(self):
        W = bridge.Watched
        ws = [W(0x1000, 1, 1, [], "a"), W(0x1208, 1, 2, [], "b"), W(0x900000, 1, 3, [], "c")]
        spans = bridge.MemWatcher.spans(ws)
        self.assertEqual(len(spans), 2)
        start, length, items = spans[0]
        self.assertEqual((start, length), (0x1140, 0x208 + 4))
        self.assertEqual([off for off, _ in items], [0, 0x208])

    def test_cc_table_covers_the_mixer(self):
        import json
        with open(os.path.join(os.path.dirname(__file__), "s4cc-bridge.json")) as f:
            t = json.load(f)["params"]
        self.assertEqual((t["mixer.level2"]["ch"], t["mixer.level2"]["cc"]), (16, 47))
        self.assertEqual(len(t["disc.level"]["values"]), 128)
        self.assertEqual(bridge.nearest_cc(t["mixer.level1"]["values"], 1.044192), 100)

    def test_materials_with_a_plugin(self):
        class Heap:  # four material words 0x3F00 apart, as on the S-4; track 2 has USER
            lo = 0x10000
            buf = bytearray(0x10000)

            def heap(self):
                return [(self.lo, self.lo + len(self.buf))]

            def read(self, addr, n):
                return bytes(self.buf[addr - self.lo:addr - self.lo + n])
        mem = Heap()
        for t, v in enumerate((1, 3, 2, 4)):
            a = mem.lo + 0x100 + t * 0x3F00
            struct.pack_into("<IIQQQ8s", mem.buf, a - mem.lo, v, 1, 0, a + 0x20, 7, b"octaves\x00")
        addrs = s4mem.find_materials(mem)
        self.assertEqual([s4mem.read_material(mem, a) for a in addrs], ["tape", "user", "poly", "bypass"])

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

    def test_app_restarts(self):
        """The wait before looking again grows only while looks fail. An app that exits ends the watch without one,
        and any failure after a look that worked waits RETRY."""
        plan = ["exit", "error", "fail", "fail", "error", "exit", "error"]  # what happens to each look in turn
        state = {"look": -1, "pid": 100, "polls": 0, "mem": b""}
        waits = []

        class Stop(BaseException):
            pass

        class Mem(s4mem.Memory):  # the real read(), over state["mem"] in place of /proc/<pid>/mem
            def __init__(self, pid):
                self.pid, self.fd = pid, -1
                state["mem"] = bytes(0x1000)

            def close(self):
                pass

        def locate(mem, log):
            state["look"] += 1
            if state["look"] == len(plan):
                raise Stop
            if plan[state["look"]] == "fail":
                raise RuntimeError("found 0 parameters")
            return [s4mem.Param(0, "level1", "mixer", 0, 0.0, bytes(8))]

        def sleep(s):
            waits.append(s)
            if s == bridge.MemWatcher.POLL:
                state["polls"] += 1
                if state["polls"] == 3:  # the app exits (its memory reads as nothing), or a read comes back short
                    state["mem"] = b"" if plan[state["look"]] == "exit" else bytes(0x142)
                    state["pid"] += 1
                    state["polls"] = 0

        stub = types.SimpleNamespace(app_pid=lambda: state["pid"], Memory=Mem, locate=locate,
                                     find_materials=lambda mem: [0x100], read_material=lambda mem, a: "tape")
        clock = types.SimpleNamespace(sleep=sleep, monotonic=lambda: sum(waits))
        out = queue.Queue()
        wake_r, wake_w = os.pipe()  # a few bytes: never full
        w = bridge.MemWatcher(bridge.Router(), out, wake_w)
        try:
            with mock.patch.dict(sys.modules, s4mem=stub), mock.patch.object(bridge, "time", clock), \
                    mock.patch.object(bridge, "log", lambda *a: None), \
                    mock.patch.object(os, "pread", lambda fd, n, at: state["mem"][at:at + n], create=True):
                with self.assertRaises(Stop):
                    w.run()
        finally:
            os.close(wake_r)
            os.close(wake_w)
        self.assertEqual([s for s in waits if s not in (w.POLL, w.SETTLE)], [10, 20, 40, 10, 10])
        sent = []
        while not out.empty():
            sent.append(out.get())
        # CC 107 on every change, to USB only: 2 looking, 3 reading, 4 the look failed (and the app ran throughout)
        self.assertEqual([m[2] for m, d in sent if m[:2] == bytes([0xBD, 107])],
                         [2, 3, 2, 3, 4, 2, 4, 2, 4, 2, 3, 4, 2, 3, 2, 3, 4, 2])
        self.assertTrue(all(d == ("usb",) for m, d in sent if m[:2] == bytes([0xBD, 107])))
        # after each look that works, everything: the material to USB, the values to USB and TRS
        level = bytes([0xBF, 46, bridge.nearest_cc(w.table["mixer.level1"]["values"], 0.0)])
        after = [(m, d) for m, d in sent if m[:2] != bytes([0xBD, 107])]
        self.assertEqual(after, [(fb(102, 1), ("usb",)), (level, ("usb", "trs"))] * 5)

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
        self.assertEqual([out.get(), out.get()], [(fb(107, 2), ("usb",)), (fb(107, 3), ("usb",))])
        self.assertTrue(out.empty())

    def test_recently_in(self):
        r = bridge.Router()
        r.handle("usb", bytes([0xBF, 46, 100]))
        self.assertTrue(r.recently_in(16, 46, 100))
        self.assertFalse(r.recently_in(16, 46, 99))
        self.assertFalse(r.recently_in(16, 46, 100, within=-1))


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
        w = bridge.MemWatcher.__new__(bridge.MemWatcher)
        w.watched = [bridge.Watched(0, 16, 47, [], "mixer.level2")]
        w.watched[0].last_cc = 90
        w.mat, w.state = {1: "tape"}, state
        return w

    def test_dump_order(self):
        thresh = types.SimpleNamespace(status_block=lambda: [fb(109, 2), fb(108, 3)])
        block = route_block(TRACKS_FIRST, 0, 4)
        route = types.SimpleNamespace(block=lambda: block)
        self.assertEqual(bridge.dump_msgs("usb", self.watcher(), thresh, route),
                         [fb(106, 2), fb(107, 3), fb(109, 2), fb(108, 3)] + block
                         + [fb(102, 1), bytes([0xBF, 47, 90])])
        self.assertEqual(bridge.dump_msgs("trs", self.watcher(), thresh, route), [bytes([0xBF, 47, 90])])

    def test_without_memory_reading_or_threshold_rec(self):
        self.assertEqual(bridge.dump_msgs("usb", None, None), [fb(106, 2), fb(107, 0), fb(108, 0), fb(111, 0)])
        self.assertEqual(bridge.dump_msgs("trs", None, None), [])
        self.assertEqual(bridge.hello(self.watcher(4), None), [fb(106, 2), fb(107, 4), fb(108, 0), fb(111, 0)])

    def test_a_failing_audio_routing_says_unavailable(self):
        def broken():
            raise OSError("broken")
        logs = []
        with mock.patch.object(bridge, "log", lambda *a: logs.append(a)):
            self.assertEqual(bridge.hello(None, None, types.SimpleNamespace(block=broken))[3:], [fb(111, 0)])
        self.assertEqual([(a[0], a[1], str(a[2])) for a in logs], [("audio routing:", "OSError", "broken")])

    def test_the_hello_example(self):
        """The protocol's example: factory, reading the knobs, threshold REC ready."""
        r = types.SimpleNamespace(block=lambda: route_block([0] * 20, 0, 3))
        got = b"".join(bridge.hello(self.watcher(3), types.SimpleNamespace(status_block=lambda: [fb(108, 2)]), r))
        self.assertTrue(got.startswith(bytes.fromhex("BD6A02 BD6B03 BD6C02 BD7100 BD7200 BD7101 BD7200")))
        self.assertTrue(got.endswith(bytes.fromhex("BD7113 BD7200 BD7000 BD6F03")))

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
        self.assertEqual((bridge.HELLO_CC, bridge.PROTO, bridge.MEM_CC), (106, 2, 107))
        self.assertEqual(list(bridge.REPORTS), list(range(102, 120)))
        # audio routing (routectl.py also has to load without the bridge)
        ccs = (bridge.ROUTE_CC, bridge.ROUTE_MISSING_CC, bridge.ROUTE_CH_CC, bridge.ROUTE_VALUE_CC, bridge.ROUTE_EVENT_CC)
        self.assertEqual(ccs, (routectl.ROUTE_CC, routectl.MISSING_CC, routectl.CH_CC, routectl.VALUE_CC,
                               routectl.EVENT_CC))
        self.assertEqual(ccs, (111, 112, 113, 114, 115))
        self.assertTrue(all(cc in bridge.REPORTS and cc < 120 for cc in ccs))
        self.assertEqual((routectl.CMD_REG, routectl.OUT_REG0, routectl.IN_REG0, routectl.APPLY), (4, 10, 20, 1))
        self.assertEqual(routectl.FB, bridge.FB_STATUS)
        self.assertEqual((routectl.Control.SELECT, routectl.Control.WRITE), (bridge.CTL_SELECT, bridge.CTL_WRITE))
        self.assertFalse({routectl.CMD_REG, *range(10, 30)} & {0, 1, 2, 3})  # threshold REC's registers


class RouteTableTest(unittest.TestCase):
    """Audio routing's table: the lists, the factory connections and routing.conf."""

    def test_lists(self):
        S, D = routectl.SOURCES, routectl.DESTS
        self.assertEqual(len(S), 22)
        self.assertEqual(len(D), 20)  # the protocol's destination table: 0-19
        self.assertEqual(len(set(S)), len(S))
        self.assertEqual(len(set(D)), len(D))
        self.assertEqual((S[0], S[1], S[2], S[12], S[20], S[21]),
                         (None, "-", "mix:out_1", "track1:out_1", "system:capture_2", "system:capture_1"))
        self.assertEqual((D[0], D[1], D[2], D[9], D[10], D[12], D[19]),
                         (None, "-", "track1:in_3", "track4:in_4", "mix:in_11", "track1:in_1", "track4:in_2"))
        for n in range(1, 11):  # factory = index n + 1 in both
            self.assertEqual(S[n + 1], routectl.factory_out(n))
            self.assertEqual(D[n + 1], routectl.factory_in(n))
        self.assertEqual([routectl.factory_in(n) for n in (1, 2, 3, 8, 9, 10)],
                         ["track1:in_3", "track1:in_4", "track2:in_3", "track4:in_4", "mix:in_11", "mix:in_12"])

    def test_rules(self):
        self.assertEqual(routectl.rule(0, 4), ("usb-out:playback_1", "mix:out_3", True))
        self.assertEqual(routectl.rule(9, 20), ("usb-out:playback_10", "system:capture_2", True))
        self.assertEqual(routectl.rule(19, 1), ("usb-in:capture_10", "-", False))
        self.assertEqual(routectl.rule(12, 10), ("usb-in:capture_3", "mix:in_11", False))
        self.assertEqual(routectl.factory_rule(9), ("usb-out:playback_10", "mix:out_10", True))
        self.assertEqual(routectl.factory_rule(12), ("usb-in:capture_3", "track2:in_3", False))

    def test_text_round_trip(self):
        values = TRACKS_FIRST[:10] + [1, 0, 10, 11, 12, 0, 0, 0, 19, 2]
        text = routectl.to_text(values)
        self.assertTrue(text.startswith("# s4tools audio routing, kept by MIDI feedback (s4-midi-bridge)."))
        self.assertIn("\nout 1 mix:out_3\nout 2 mix:out_4\n", text)
        self.assertIn("\nout 10 mix:out_2\nin 1 -\nin 3 mix:in_11\n", text)
        self.assertTrue(text.endswith("\nin 9 track4:in_2\nin 10 track1:in_3\n"))
        logs = []
        self.assertEqual(routectl.parse(text, logs.append), values)
        self.assertEqual(logs, [])
        self.assertEqual(routectl.to_text([0] * 20), routectl.HEADER)  # factory: comments only
        self.assertEqual(routectl.parse(routectl.HEADER), [0] * 20)

    def test_a_launcher_table(self):
        """A routing.conf from the Launcher's Audio Routing: what s4tools doesn't offer is left out, and logged."""
        text = ("# Audio Routing table (edited by the Audio Routing app)\n"
                "# out N SOURCE: USB out N (to the computer) gets only SOURCE; '-' = silent\n"
                "bridge better\n"
                "out 1 mix:out_3\n"
                "out 2 mix:out_4\n"
                "out 11 mix:out_1\n"
                "out 2 clock:out_1\n"
                "in 3 track2:in_3\n"
                "in 3 mix:in_11\n"
                "\n"
                "sideways 1 mix:out_1\n"
                "out x mix:out_1\n"
                "in 4 system:capture_1\n"
                "out 9 system:capture_1\n")
        logs = []
        values = routectl.parse(text, logs.append)
        self.assertEqual(values, [4, 5, 0, 0, 0, 0, 0, 0, 21, 0] + [0, 0, 10] + [0] * 7)  # in 3: the last line wins
        self.assertEqual(logs, ["ignored line 6: out 11 mix:out_1", "ignored line 7: out 2 clock:out_1",
                                "ignored line 11: sideways 1 mix:out_1", "ignored line 12: out x mix:out_1",
                                "ignored line 13: in 4 system:capture_1"])

    def test_load_and_save(self):
        d = tempfile.mkdtemp(prefix="s4route-test-")
        try:
            path = os.path.join(d, "data", "s4-midi-bridge", "routing.conf")
            self.assertEqual(routectl.load(path), [0] * 20)  # none yet: factory
            with mock.patch.object(routectl.os, "fsync", wraps=os.fsync) as fsync:
                routectl.save(path, TRACKS_FIRST)  # makes the folder
            self.assertGreaterEqual(fsync.call_count, 1)  # the file (and the folder, on POSIX)
            with open(path, newline="") as f:
                self.assertEqual(f.read(), routectl.to_text(TRACKS_FIRST))
            self.assertEqual(os.listdir(os.path.dirname(path)), ["routing.conf"])  # no .tmp left behind
            self.assertEqual(routectl.load(path), TRACKS_FIRST)
            # a failed save leaves the old table, and no .tmp
            with mock.patch.object(routectl.os, "replace", side_effect=OSError(errno.EROFS, "Read-only file system")):
                with self.assertRaises(OSError):
                    routectl.save(path, [0] * 20)
            self.assertEqual(routectl.load(path), TRACKS_FIRST)
            self.assertEqual(os.listdir(os.path.dirname(path)), ["routing.conf"])
            open(os.path.join(d, "file"), "w").close()
            with self.assertRaises(OSError):  # a folder that can't be made
                routectl.save(os.path.join(d, "file", "data", "routing.conf"), TRACKS_FIRST)
        finally:
            shutil.rmtree(d, ignore_errors=True)

    def test_default_conf(self):
        self.assertEqual(routectl.default_conf("/opt/launcher/apps/s4-midi-bridge"),
                         "/opt/launcher/data/s4-midi-bridge/routing.conf")
        self.assertEqual(routectl.default_conf("/opt/s4tools/midi-bridge"),
                         os.path.join("/opt/s4tools/midi-bridge", "routing.conf"))

    def test_table_from_regs(self):
        regs = {10 + i: v for i, v in enumerate(TRACKS_FIRST)}
        self.assertEqual(routectl.table_from_regs(regs), TRACKS_FIRST)
        self.assertIsNone(routectl.table_from_regs({k: v for k, v in regs.items() if k != 17}))
        self.assertIsNone(routectl.table_from_regs({**regs, 15: 22}))
        self.assertIsNone(routectl.table_from_regs({**regs, 25: 20}))  # an in channel: 0-19
        self.assertEqual(routectl.table_from_regs({**regs, 25: 19, 9: 21})[15], 19)
        self.assertTrue(routectl.valid([21] * 10 + [19] * 10))
        self.assertFalse(routectl.valid([0] * 19))


def feed_control(c, data):
    return [c.feed(data[i + 1], data[i + 2]) for i in range(0, len(data), 3)]


class RouteControlTest(unittest.TestCase):
    """s4tools' register writes for audio routing (routectl.Control), next to threshold REC's."""

    def test_tracks_first(self):
        c = routectl.Control()
        got = feed_control(c, route_burst(TRACKS_FIRST))
        self.assertEqual(got[:-1], [None] * 41)
        self.assertEqual(got[-1], (1, {10 + i: v for i, v in enumerate(TRACKS_FIRST)}))
        self.assertEqual((c.regs, c.sel), ({}, None))  # the command cleared them

    def test_the_protocols_example(self):
        example = ("BD 03 0A, BD 09 04, BD 03 0B, BD 09 05, BD 03 0C, BD 09 06, BD 03 0D, BD 09 07, BD 03 0E, BD 09 08, "
                   "BD 03 0F, BD 09 09, BD 03 10, BD 09 0A, BD 03 11, BD 09 0B, BD 03 12, BD 09 02, BD 03 13, BD 09 03, "
                   "BD 03 14, BD 09 00, BD 03 15, BD 09 00, BD 03 16, BD 09 00, BD 03 17, BD 09 00, BD 03 18, BD 09 00, "
                   "BD 03 19, BD 09 00, BD 03 1A, BD 09 00, BD 03 1B, BD 09 00, BD 03 1C, BD 09 00, BD 03 1D, BD 09 00, "
                   "BD 03 04, BD 09 01")
        self.assertEqual(bytes(route_burst(TRACKS_FIRST)), bytes.fromhex(example.replace(",", "")))

    def test_other_registers_select_nothing(self):
        c = routectl.Control()
        for v in (0, 1, 2, 3, 5, 9, 30, 127):
            self.assertEqual(feed_control(c, [0xBD, 3, v, 0xBD, 9, 7]), [None, None], v)
        self.assertEqual(c.regs, {})

    def test_stray_writes_are_ignored(self):
        c = routectl.Control()
        self.assertEqual(feed_control(c, [0xBD, 9, 1, 0xBD, 3, 10, 0xBD, 9, 4, 0xBD, 9, 5]), [None] * 4)
        self.assertEqual(c.regs, {10: 4})  # the second CC 9 had nothing selected
        self.assertEqual(feed_control(c, [0xBD, 3, 4, 0xBD, 5, 1, 0xBD, 9, 0]), [None, None, (0, {10: 4})])

    def test_both_controls_read_one_stream(self):
        """threshctl.Control and routectl.Control see every command; neither acts on the other's registers."""
        settings = [0xBD, 3, 1, 0xBD, 9, 2, 0xBD, 3, 2, 0xBD, 9, 30, 0xBD, 3, 3, 0xBD, 9, 4]
        keepalive = [0xBD, 3, 0, 0xBD, 9, 3]
        burst = route_burst(TRACKS_FIRST)
        for data, t_want in ((settings + burst, []),                                     # apply after arm settings
                             (burst[:30] + keepalive + burst[30:], [(3, {})])):          # a keepalive mid-burst
            t, r = threshctl.Control(), routectl.Control()
            tgot, rgot = feed_control(t, data), feed_control(r, data)
            self.assertEqual([g for g in tgot if g], t_want)
            self.assertEqual([g for g in rgot if g], [(1, {10 + i: v for i, v in enumerate(TRACKS_FIRST)})])
        t = threshctl.Control()
        feed_control(t, settings + burst)
        self.assertEqual(t.regs, {1: 2, 2: 30, 3: 4})  # the routing apply left threshold REC's settings alone


LAUNCHER_ARGV0 = "/opt/launcher/apps/audio-routing/audio-routing-service"


def fake_process(proc, pid, argv0, state="S"):
    d = os.path.join(proc, str(pid))
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "cmdline"), "wb") as f:
        f.write(argv0.encode() + b"\0")
    with open(os.path.join(d, "stat"), "w") as f:
        f.write(f"{pid} (audio-routing-s) {state} 1 {pid} {pid} 0 -1 4194560\n")


class LauncherCheckTest(unittest.TestCase):
    """Finding the Launcher's own Audio Routing service, with a folder standing in for /proc."""

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="s4route-test-")
        self.proc = os.path.join(self.dir, "proc")
        self.pidfile = os.path.join(self.dir, "audio-routing.pid")
        os.mkdir(self.proc)

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def pid(self, text):
        with open(self.pidfile, "w") as f:
            f.write(text)

    def test_running(self):
        fake_process(self.proc, 123, LAUNCHER_ARGV0)
        self.pid("123\n")
        self.assertEqual(routectl.launcher_pid(self.pidfile, self.proc), 123)
        self.assertTrue(routectl.is_launcher(123, self.proc))

    def test_exited(self):
        self.pid("123\n")
        for state in ("Z", "X"):
            fake_process(self.proc, 123, LAUNCHER_ARGV0, state)
            self.assertIsNone(routectl.launcher_pid(self.pidfile, self.proc, full=True))
        shutil.rmtree(os.path.join(self.proc, "123"))
        self.assertIsNone(routectl.launcher_pid(self.pidfile, self.proc, full=True))

    def test_a_stale_pid_file(self):
        fake_process(self.proc, 123, "/bin/sh")
        fake_process(self.proc, 456, LAUNCHER_ARGV0)
        self.pid("123")
        self.assertIsNone(routectl.launcher_pid(self.pidfile, self.proc))
        self.assertEqual(routectl.launcher_pid(self.pidfile, self.proc, full=True), 456)

    def test_no_pid_file(self):
        fake_process(self.proc, 123, "/bin/sh")
        self.assertIsNone(routectl.launcher_pid(self.pidfile, self.proc))
        self.assertIsNone(routectl.launcher_pid(self.pidfile, self.proc, full=True))
        self.pid("abc")
        self.assertIsNone(routectl.launcher_pid(self.pidfile, self.proc, full=True))
        fake_process(self.proc, 7, "audio-routing-service")  # started by its bare name
        self.assertEqual(routectl.launcher_pid(self.pidfile, self.proc, full=True), 7)

    def test_unreadable_entries(self):
        os.makedirs(os.path.join(self.proc, "77"))           # no cmdline or stat
        os.makedirs(os.path.join(self.proc, "self"))         # not a pid
        fake_process(self.proc, 88, LAUNCHER_ARGV0)
        os.remove(os.path.join(self.proc, "88", "stat"))
        fake_process(self.proc, 99, LAUNCHER_ARGV0)
        with open(os.path.join(self.proc, "99", "stat"), "w") as f:
            f.write("nonsense")
        open(os.path.join(self.proc, "100"), "w").close()   # a file, not a folder
        self.pid("88")
        self.assertIsNone(routectl.launcher_pid(self.pidfile, self.proc, full=True))
        self.assertIsNone(routectl.launcher_pid(self.pidfile, os.path.join(self.dir, "nowhere"), full=True))

    def test_a_name_with_brackets(self):
        fake_process(self.proc, 5, LAUNCHER_ARGV0)
        with open(os.path.join(self.proc, "5", "stat"), "w") as f:
            f.write("5 (a) Z) S 1 5\n")  # the state is after the last ") "
        self.assertTrue(routectl.is_launcher(5, self.proc))


USB_PORTS = [routectl.usb_out(n) for n in range(1, 11)] + [routectl.usb_in(n) for n in range(1, 11)]
APP_PORTS = set(routectl.SOURCES[2:]) | set(routectl.DESTS[2:])
FACTORY = ({(routectl.factory_out(n), routectl.usb_out(n)) for n in range(1, 11)}
           | {(routectl.usb_in(n), routectl.factory_in(n)) for n in range(1, 11)}
           | {("mix:out_1", "system:playback_2"), ("system:capture_2", "track1:in_1")})  # not USB: left alone


class FakeJack:
    """A JACK graph for Keeper and Helper: ports, connections (source, destination), and the calls that change it.
    result maps a connection to what connect() returns instead of making it."""

    def __init__(self, ports=None, conns=None):
        self.ports = set(USB_PORTS) | APP_PORTS if ports is None else set(ports)
        self.conns = set(FACTORY if conns is None else conns)
        self.calls = []
        self.result = {}
        self.can_open = True
        self.client = None
        self.changed = self.shutdown = False
        self.wake_r, self.wake_w = os.pipe()
        os.set_blocking(self.wake_r, False)
        os.set_blocking(self.wake_w, False)

    def free(self):
        os.close(self.wake_r)
        os.close(self.wake_w)

    def is_open(self):
        return self.client is not None

    def open(self, name):
        self.calls.append(("open", name))
        if self.can_open:
            self.client, self.changed = name, True
        return self.can_open

    def close(self):
        self.client = None

    def port_exists(self, name):
        return name in self.ports

    def connections(self, name):
        return sorted([d for s, d in self.conns if s == name] + [s for s, d in self.conns if d == name])

    def connect(self, src, dst):
        self.calls.append(("connect", src, dst))
        if (src, dst) in self.result:
            return self.result[(src, dst)]
        if (src, dst) in self.conns:
            return errno.EEXIST
        self.conns.add((src, dst))
        return 0

    def disconnect(self, src, dst):
        self.calls.append(("disconnect", src, dst))
        self.conns.discard((src, dst))
        return 0

    def changes(self):
        return [c for c in self.calls if c[0] in ("connect", "disconnect")]


class KeeperTest(unittest.TestCase):
    """Putting the rules in place (s4-routing.py's Keeper), against a fake JACK."""

    def setUp(self):
        self.jack, self.logs = FakeJack(), []
        self.k = s4routing.Keeper(self.jack, self.logs.append)

    def tearDown(self):
        self.jack.free()

    def test_an_out(self):
        j = self.jack
        self.assertEqual(self.k.enforce("usb-out:playback_1", "mix:out_3", True), (2, 0, 0))
        self.assertEqual(j.calls, [("disconnect", "mix:out_1", "usb-out:playback_1"),
                                   ("connect", "mix:out_3", "usb-out:playback_1")])
        self.assertEqual(j.connections("usb-out:playback_1"), ["mix:out_3"])
        self.assertIn(("mix:out_1", "system:playback_2"), j.conns)  # only the USB port's connections change
        self.assertEqual(self.logs, ["disconnect mix:out_1 -> usb-out:playback_1",
                                     "connect mix:out_3 -> usb-out:playback_1"])
        j.calls.clear()
        self.assertEqual(self.k.enforce("usb-out:playback_1", "mix:out_3", True), (0, 0, 0))  # in place
        self.assertEqual(j.calls, [])

    def test_silent(self):
        self.jack.conns.add(("track1:out_1", "usb-out:playback_2"))
        self.assertEqual(self.k.enforce("usb-out:playback_2", "-", True), (2, 0, 0))
        self.assertEqual(self.jack.connections("usb-out:playback_2"), [])
        self.assertEqual(self.k.enforce("usb-in:capture_9", "-", False), (1, 0, 0))
        self.assertEqual(self.jack.connections("usb-in:capture_9"), [])

    def test_missing_ports(self):
        j = self.jack
        j.ports.discard("track1:out_1")  # e.g. the S-4 app isn't running
        self.assertEqual(self.k.enforce("usb-out:playback_1", "track1:out_1", True), (1, 1, 0))
        self.assertNotIn("connect", [c[0] for c in j.calls])
        j.ports.discard("usb-out:playback_2")  # USB audio isn't up
        j.calls.clear()
        self.assertEqual(self.k.enforce("usb-out:playback_2", "mix:out_3", True), (0, 1, 0))
        self.assertEqual(self.k.enforce("usb-out:playback_2", "-", True), (0, 0, 0))
        self.assertEqual(j.calls, [])

    def test_connects_that_fail(self):
        j = self.jack
        j.result[("mix:out_3", "usb-out:playback_1")] = errno.EEXIST  # there already: in place, not a change
        self.assertEqual(self.k.enforce("usb-out:playback_1", "mix:out_3", True), (1, 0, 0))
        j.result[("mix:out_3", "usb-out:playback_1")] = -1
        self.assertEqual(self.k.enforce("usb-out:playback_1", "mix:out_3", True), (0, 0, 1))
        self.assertEqual(self.k.enforce("usb-out:playback_1", "mix:out_3", True), (0, 0, 1))
        self.assertEqual(sum("failed" in m for m in self.logs), 1)  # once per streak
        del j.result[("mix:out_3", "usb-out:playback_1")]
        self.assertEqual(self.k.enforce("usb-out:playback_1", "mix:out_3", True), (1, 0, 0))
        self.assertEqual(self.logs[-1], "connect mix:out_3 -> usb-out:playback_1 (after retrying)")

    def test_an_in(self):
        j = self.jack
        self.assertEqual(self.k.enforce("usb-in:capture_3", "mix:in_11", False), (2, 0, 0))
        self.assertEqual(j.calls, [("disconnect", "usb-in:capture_3", "track2:in_3"),
                                   ("connect", "usb-in:capture_3", "mix:in_11")])
        self.assertEqual(self.logs[0], "disconnect track2:in_3 <- usb-in:capture_3")
        self.assertEqual(self.k.apply([0] * 20, restore={12}), (2, 0, 0))  # back as the S-4 app connects it
        self.assertEqual(j.connections("usb-in:capture_3"), ["track2:in_3"])

    def test_apply_and_restore(self):
        j = self.jack
        self.assertEqual(self.k.apply(TRACKS_FIRST), (20, 0, 0))
        self.assertEqual([j.connections(routectl.usb_out(n)) for n in range(1, 11)],
                         [[f"mix:out_{n}"] for n in (3, 4, 5, 6, 7, 8, 9, 10, 1, 2)])
        self.assertTrue({c for c in FACTORY if c[0].startswith("usb-in")} <= j.conns)  # the ins as they were
        self.assertEqual(self.k.apply(TRACKS_FIRST), (0, 0, 0))
        self.assertEqual(self.k.apply([0] + TRACKS_FIRST[1:], restore={0}), (2, 0, 0))
        self.assertEqual(j.connections("usb-out:playback_1"), ["mix:out_1"])
        # the routed source goes even when the factory one isn't there; that one try isn't counted as missing
        self.k.apply([0, 0, 12] + [0] * 17)
        self.assertEqual(j.connections("usb-out:playback_3"), ["track1:out_1"])
        j.ports.discard("mix:out_3")
        self.assertEqual(self.k.apply([0] * 20, restore={2}), (1, 0, 0))
        self.assertEqual(j.connections("usb-out:playback_3"), [])

    def test_a_tug_of_war(self):
        now = [0.0]
        k = s4routing.Keeper(self.jack, self.logs.append, lambda: now[0])
        values = [4] + [0] * 19  # USB out 1 = T1 L, and another program keeps putting the main out back
        for passes in range(1000):
            if k.count(k.apply(values)[0]):
                break
            self.jack.conns.add(("mix:out_1", "usb-out:playback_1"))
            now[0] += 0.02
        self.assertEqual(passes, 299)  # 2 changes, then 1 each pass: the 301st change, 6 s in
        self.assertIn("more than 300 changes in 10 s: another program is changing the same connections; pausing 5 s",
                      self.logs)
        k = s4routing.Keeper(self.jack, self.logs.append, lambda: now[0])
        for _ in range(600):  # one change every 50 ms: 200 in 10 s, never too many
            self.jack.conns.add(("mix:out_1", "usb-out:playback_1"))
            self.assertFalse(k.count(k.apply(values)[0]))
            now[0] += 0.05


class HelperTest(unittest.TestCase):
    """The helper's service loop (s4-routing.py's Helper) in this process: a fake JACK, a fake clock, a pipe for
    stdin, a folder standing in for /proc."""

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="s4route-test-")
        self.conf = os.path.join(self.dir, "data", "routing.conf")
        self.pidfile = os.path.join(self.dir, "audio-routing.pid")
        self.proc = os.path.join(self.dir, "proc")
        self.jack = FakeJack()
        self.stdin_r, self.stdin_w = os.pipe()
        self.out, self.logs, self.now = io.StringIO(), [], [100.0]

    def tearDown(self):
        for fd in (self.stdin_r, self.stdin_w):
            try:
                os.close(fd)
            except OSError:
                pass
        self.jack.free()
        shutil.rmtree(self.dir, ignore_errors=True)

    def helper(self, conf=None):
        class Helper(s4routing.Helper):
            POLL = 0.01
        return Helper(self.jack, conf or self.conf, self.stdin_r, self.out, self.logs.append,
                      clock=lambda: self.now[0], env={"S4MB_LAUNCHER_PID": self.pidfile, "S4MB_PROC": self.proc},
                      sleep=lambda s: None)

    def send(self, text):
        os.write(self.stdin_w, text.encode())

    def apply_line(self, values):
        return "apply " + " ".join(map(str, values)) + "\n"

    def said(self):
        lines = self.out.getvalue().splitlines()
        self.out.seek(0)
        self.out.truncate()
        return lines

    def steps(self, h, n=4, dt=0.0):
        for _ in range(n):
            if h.quit:
                break
            h.step()
            self.now[0] += dt

    def outs(self):
        return [self.jack.connections(routectl.usb_out(n)) for n in range(1, 11)]

    def test_apply(self):
        h = self.helper()
        self.send(self.apply_line(TRACKS_FIRST))
        self.steps(h)
        self.assertEqual(self.said(), ["applied ok", "state keeping 0"])
        self.assertEqual(routectl.load(self.conf), TRACKS_FIRST)
        self.assertEqual(self.outs(), [[f"mix:out_{n}"] for n in (3, 4, 5, 6, 7, 8, 9, 10, 1, 2)])
        self.assertEqual(self.jack.calls[0], ("open", "s4-routing"))

    def test_a_bad_table(self):
        h = self.helper()
        self.send("apply 1 2 3\napply x\n" + self.apply_line([0] * 19 + [20]) + self.apply_line([22] + [0] * 19))
        self.steps(h)
        self.assertEqual(self.said(), ["applied fail bad table"] * 4 + ["state idle 0"])
        self.assertFalse(os.path.exists(self.conf))
        self.assertEqual(self.jack.calls, [])  # nothing to keep: JACK isn't even opened

    def test_a_table_that_cant_be_saved(self):
        h = self.helper()
        self.send(self.apply_line(TRACKS_FIRST))
        self.steps(h)
        self.said()
        with mock.patch.object(routectl, "save", side_effect=OSError(errno.EROFS, "Read-only file system")):
            self.send(self.apply_line([0] * 20))
            self.steps(h)
        self.assertEqual(self.said(), ["applied fail [Errno 30] Read-only file system"])
        self.assertEqual(h.table, TRACKS_FIRST)  # the old table is kept, and still kept in place
        self.assertEqual(self.outs()[0], ["mix:out_3"])
        open(os.path.join(self.dir, "file"), "w").close()
        h = self.helper(os.path.join(self.dir, "file", "routing.conf"))  # a folder that can't be made
        self.send(self.apply_line(TRACKS_FIRST))
        self.steps(h)
        said = self.said()
        self.assertTrue(said[0].startswith("applied fail [Errno "), said)
        self.assertEqual(h.table, [0] * 20)

    def test_a_channel_dropped_goes_back(self):
        h = self.helper()
        self.send(self.apply_line(TRACKS_FIRST))
        self.steps(h)
        self.send(self.apply_line([0] + TRACKS_FIRST[1:]))
        self.steps(h)
        self.assertEqual(self.said(), ["applied ok", "state keeping 0", "applied ok"])
        self.assertEqual(self.outs()[:2], [["mix:out_1"], ["mix:out_4"]])
        self.assertEqual(h.restore, set())
        self.send(self.apply_line([0] * 20))  # Factory everywhere: all back, then nothing to keep
        self.steps(h)
        self.assertEqual(self.said(), ["applied ok", "state idle 0"])
        self.assertEqual(self.jack.conns, FACTORY)
        self.assertEqual(routectl.load(self.conf), [0] * 20)

    def test_the_launchers_service(self):
        routectl.save(self.conf, TRACKS_FIRST)
        fake_process(self.proc, 4321, LAUNCHER_ARGV0)
        with open(self.pidfile, "w") as f:
            f.write("4321\n")
        h = self.helper()
        self.steps(h, 6, dt=0.5)
        self.assertEqual(self.said(), ["state launcher 0"])
        self.assertEqual(self.jack.changes(), [])  # never a connect or disconnect while it runs
        self.assertTrue(any("Audio Routing service is running (pid 4321)" in m for m in self.logs))
        self.jack.changed = True  # graph changes don't make it act either
        self.steps(h, 3, dt=0.5)
        self.assertEqual(self.jack.changes(), [])
        shutil.rmtree(os.path.join(self.proc, "4321"))  # it stops: its init script removes the pid file too
        os.remove(self.pidfile)
        self.steps(h, 6, dt=0.5)
        self.assertEqual(self.said(), ["state keeping 0"])
        self.assertEqual(self.outs()[0], ["mix:out_3"])

    def test_the_launchers_service_takes_over(self):
        """Found while the table is in place: the channels it set go back as the S-4 app connects them, once, and
        nothing more changes while that service runs. Once it has gone, the table is kept again."""
        routectl.save(self.conf, [20, 1] + [0] * 8 + [10] + [0] * 9)  # out 1 = input L, out 2 silent, in 1 = main mix
        h = self.helper()
        self.steps(h, 2)
        self.assertEqual(self.said(), ["state keeping 0"])
        self.assertEqual(self.jack.connections("usb-out:playback_1"), ["system:capture_2"])
        self.jack.calls.clear()
        fake_process(self.proc, 4321, LAUNCHER_ARGV0)
        with open(self.pidfile, "w") as f:
            f.write("4321\n")
        self.jack.conns.discard(("usb-in:capture_1", "mix:in_11"))  # the Launcher's service applies its own table
        self.jack.conns.add(("usb-in:capture_1", "track4:in_1"))
        self.jack.changed = True
        self.steps(h, 2, dt=0.5)
        self.assertEqual(self.said(), ["state launcher 0"])
        self.assertEqual(self.jack.conns, FACTORY)  # handed back, before any pass: nothing re-applied
        self.assertIn("handed 3 channel(s) back as the S-4 app connects them (5 change(s))", self.logs)
        self.jack.calls.clear()
        self.jack.conns.add(("usb-in:capture_1", "track4:in_1"))  # its service puts its own rule back: left alone
        self.jack.changed = True
        self.steps(h, 6, dt=0.5)
        self.assertEqual(self.jack.changes(), [])
        shutil.rmtree(os.path.join(self.proc, "4321"))
        os.remove(self.pidfile)
        self.steps(h, 6, dt=0.5)
        self.assertEqual(self.said(), ["state keeping 0"])
        self.assertEqual(self.jack.connections("usb-out:playback_1"), ["system:capture_2"])
        self.assertEqual(self.jack.connections("usb-in:capture_1"), ["mix:in_11"])

    def test_the_launchers_service_without_a_pid_file(self):
        """Found by the look at every process, and still found by the pid-file checks in between."""
        routectl.save(self.conf, TRACKS_FIRST)
        fake_process(self.proc, 555, LAUNCHER_ARGV0)
        h = self.helper()
        self.steps(h, 12, dt=0.5)  # past several pid-file checks
        self.assertEqual(self.said(), ["state launcher 0"])
        self.assertEqual(self.jack.changes(), [])

    def test_off(self):
        h = self.helper()
        self.send(self.apply_line(TRACKS_FIRST[:10] + [10] + [0] * 9))
        self.steps(h)
        self.send("off\n")
        self.assertEqual(h.run(), 0)
        self.assertTrue(h.quit)
        self.assertEqual(self.jack.conns, FACTORY)  # every channel it set is back
        self.assertFalse(self.jack.is_open())
        self.assertEqual(routectl.load(self.conf), TRACKS_FIRST[:10] + [10] + [0] * 9)  # the table stays

    def test_off_while_the_launchers_service_runs(self):
        """off puts the channels back all the same: that service then puts its own rules back."""
        routectl.save(self.conf, [20] + [0] * 19)
        fake_process(self.proc, 4321, LAUNCHER_ARGV0)
        with open(self.pidfile, "w") as f:
            f.write("4321\n")
        self.jack.conns.discard(("mix:out_1", "usb-out:playback_1"))  # left by a helper before this one
        self.jack.conns.add(("system:capture_2", "usb-out:playback_1"))
        h = self.helper()
        self.steps(h, 2)
        self.assertEqual(self.said(), ["state launcher 0"])
        self.assertEqual(self.jack.changes(), [])
        self.send("off\n")
        self.assertEqual(h.run(), 0)
        self.assertEqual(self.jack.conns, FACTORY)

    def test_end_of_input(self):
        h = self.helper()
        self.send(self.apply_line(TRACKS_FIRST))
        self.steps(h)
        calls = list(self.jack.calls)
        os.close(self.stdin_w)
        self.steps(h)
        self.assertTrue(h.quit)
        self.assertEqual(self.jack.calls, calls)  # no JACK calls after: the connections stay
        self.assertEqual(self.outs()[0], ["mix:out_3"])

    def test_waiting_for_jack(self):
        routectl.save(self.conf, TRACKS_FIRST)
        self.jack.can_open = False
        h = self.helper()
        self.steps(h, 6, dt=0.5)
        self.assertEqual(self.said(), ["state waiting 0"])
        self.assertEqual(sum(m == "waiting for JACK" for m in self.logs), 1)
        self.assertEqual(self.jack.calls.count(("open", "s4-routing")), 2)  # every 2 s
        self.jack.can_open = True
        self.steps(h, 6, dt=0.5)
        self.assertEqual(self.said(), ["state keeping 0"])
        self.jack.shutdown = True  # JACK went away
        self.jack.can_open = False
        self.steps(h)
        self.assertEqual(self.said(), ["state waiting 0"])

    def test_missing_ports_and_retries(self):
        routectl.save(self.conf, TRACKS_FIRST[:10] + [12] + [0] * 9)
        self.jack.ports.discard("track1:in_1")  # the S-4 app isn't running yet
        self.jack.result[("mix:out_3", "usb-out:playback_1")] = -1
        h = self.helper()
        self.steps(h, 2)
        self.assertEqual(self.said(), ["state keeping 2"])  # one port missing, one connect failing
        n = len(self.jack.changes())
        self.steps(h, 3)  # no time passes: no retry yet
        self.assertEqual(len(self.jack.changes()), n)
        self.now[0] += 0.3
        self.steps(h, 2)
        self.assertGreater(len(self.jack.changes()), n)  # retried after 250 ms
        del self.jack.result[("mix:out_3", "usb-out:playback_1")]
        self.jack.ports.add("track1:in_1")
        self.now[0] += 1
        self.steps(h, 3)
        self.assertEqual(self.said(), ["state keeping 0"])
        self.assertIn("connect mix:out_3 -> usb-out:playback_1 (after retrying)", self.logs)
        self.assertEqual(self.jack.connections("usb-in:capture_1"), ["track1:in_1"])

    def test_a_connect_that_keeps_failing(self):
        """A rule whose connect fails counts as not in place, so s4tools doesn't say the channel is kept."""
        routectl.save(self.conf, [4] + [0] * 19)
        self.jack.result[("mix:out_3", "usb-out:playback_1")] = -1
        h = self.helper()
        self.steps(h, 6, dt=1)
        self.assertEqual(self.said(), ["state keeping 1"])
        self.assertEqual(self.jack.connections("usb-out:playback_1"), [])

    def test_paused_by_a_tug_of_war(self):
        routectl.save(self.conf, TRACKS_FIRST)
        h = self.helper()
        h.keeper.WAR_CHANGES = 15  # the first pass makes 20 changes
        self.steps(h, 2)
        self.assertEqual(self.said(), ["state paused 0"])
        self.jack.conns |= FACTORY  # the other program again
        self.jack.changed = True
        calls = len(self.jack.calls)
        self.steps(h, 3, dt=1)
        self.assertEqual(len(self.jack.calls), calls)  # nothing for 5 s
        self.now[0] += 3
        self.steps(h, 3)
        self.assertEqual(self.said(), ["state keeping 0"])
        self.assertEqual(self.outs()[0], ["mix:out_3"])

    def test_main_without_libjack(self):
        logs = []
        with mock.patch.object(s4routing.ctypes, "CDLL", side_effect=OSError("libjack.so.0: cannot open")), \
                mock.patch.object(s4routing, "log", lambda *a: logs.append(" ".join(map(str, a)))):
            self.assertEqual(s4routing.main(["--conf", self.conf]), 3)
            self.assertIn("libjack can't be loaded: libjack.so.0: cannot open", logs)
            # started for a MIDI feedback that has gone already: exits at once
            self.assertEqual(s4routing.main(["--conf", self.conf, "--parent", str(os.getppid() + 1)]), 0)

    def test_restore(self):
        """--restore (when MIDI feedback is removed): each channel in the table back as the S-4 app connects it."""
        values = TRACKS_FIRST[:10] + [10, 1] + [0] * 8
        routectl.save(self.conf, values)
        logs = []
        with mock.patch.object(s4routing, "log", lambda *a: logs.append(" ".join(map(str, a)))):
            s4routing.Keeper(self.jack, logs.append).apply(values)
            self.jack.can_open = False  # JACK isn't running: nothing to do (a restart starts it afresh)
            self.assertEqual(s4routing.restore(self.jack, self.conf), 0)
            self.assertIn("JACK isn't running: nothing to put back", logs)
            self.jack.can_open = True
            self.jack.result[("mix:out_1", "usb-out:playback_1")] = -1  # a connect that fails: exit 1
            self.assertEqual(s4routing.restore(self.jack, self.conf), 1)
            del self.jack.result[("mix:out_1", "usb-out:playback_1")]
            self.assertEqual(s4routing.restore(self.jack, self.conf), 0)
            self.assertEqual(self.jack.conns, FACTORY)
            self.assertFalse(self.jack.is_open())
            self.assertEqual(s4routing.restore(self.jack, self.conf + ".none"), 0)  # no table: nothing
            # while the Launcher's Audio Routing service runs too: it puts its own rules back after
            s4routing.Keeper(self.jack, logs.append).apply(values)
            fake_process(self.proc, 4321, LAUNCHER_ARGV0)
            with open(self.pidfile, "w") as f:
                f.write("4321")
            with mock.patch.dict(os.environ, {"S4MB_LAUNCHER_PID": self.pidfile, "S4MB_PROC": self.proc}):
                self.assertEqual(s4routing.restore(self.jack, self.conf), 0)
            self.assertEqual(self.jack.conns, FACTORY)

    def test_the_real_libjack(self):
        """Where libjack is installed: every call it uses is there, and with no JACK running open() says no."""
        try:
            j = s4routing.Jack()
        except OSError as e:
            self.skipTest(f"no libjack here ({e})")
        try:
            if j.open("s4-routing-test"):  # a JACK server runs here: a client with no ports, closed at once
                self.assertFalse(j.port_exists("s4-routing-test:none"))
                self.assertEqual(j.connections("s4-routing-test:none"), [])
            else:
                self.assertFalse(j.is_open())
        finally:
            j.close()
            os.close(j.wake_r)
            os.close(j.wake_w)


class RouteStaticTest(unittest.TestCase):
    """What the routing files must and mustn't contain."""

    def read(self, name):
        with open(os.path.join(HERE, name), encoding="utf-8", newline="") as f:
            return f.read()

    def test_no_audio_cycle(self):
        """No audio ports and no process callback: JACK keeps the helper out of the audio cycle."""
        src = self.read("s4-routing.py")
        for name in ("jack_port_register", "jack_set_process_callback", "jack_set_thread_init_callback",
                     "jack_set_sync_callback", "jack_set_timebase_callback", "jack_set_process_thread",
                     "jack_set_freewheel_callback", "jack_set_buffer_size", "jack_transport"):
            self.assertNotIn(name, src)
        self.assertIn("jack_port_get_all_connections", src)

    def test_the_notice(self):
        """The Launcher's copyright and permission notice: a copy of its LICENSE, and in each ported file."""
        with open(os.path.join(HERE, "LICENSE-s4launcher.txt"), "rb") as f:
            raw = f.read()
        self.assertEqual(hashlib.sha256(raw).hexdigest(),
                         "fa6094984d4fef4160507f724c32fd0a8cbe80b87adeb20ba314813ddfac5ad5")
        notice = ("# Ported from Audio Routing in s4launcher by desolationjones "
                  "(https://github.com/desolationjones/s4launcher), under the MIT License:\n#\n"
                  + "".join(("# " + line if line else "#") + "\n" for line in raw.decode().splitlines()))
        self.assertTrue(self.read("routectl.py").startswith(notice))
        self.assertTrue(self.read("s4-routing.py").startswith("#!/usr/bin/env python3\n" + notice))
        for name in ("routectl.py", "s4-routing.py"):
            self.assertIn("Untested on the S-4", self.read(name))
            self.assertNotIn("\r", self.read(name))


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
exit $(cat "$FAKE_DIR/jack_connect_exit" 2>/dev/null || echo 0)
"""
FAKE_JACK_LSP = """#!/bin/sh
cat "$FAKE_DIR/lsp"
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
    """A temporary folder with the fake s4-thresh, its off and USB state files, and fake jack_connect and jack_lsp on
    PATH."""

    def __init__(self):
        self.dir = tempfile.mkdtemp(prefix="s4thresh-test-")
        self.bin = os.path.join(self.dir, "s4-thresh")
        self.off = os.path.join(self.dir, "s4-thresh.off")
        self.udc = os.path.join(self.dir, "udc-state")
        os.mkdir(os.path.join(self.dir, "bin"))
        executable(self.bin, FAKE_THRESH)
        executable(os.path.join(self.dir, "bin", "jack_connect"), FAKE_JACK_CONNECT)
        executable(os.path.join(self.dir, "bin", "jack_lsp"), FAKE_JACK_LSP)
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
        with mock.patch.object(threshctl.subprocess, "run", return_value=out), \
                mock.patch.object(threshctl, "start_time", start):
            self.assertEqual(threshctl.pidof_s4(), 200)
        with mock.patch.object(threshctl.subprocess, "run", return_value=types.SimpleNamespace(stdout="")):
            self.assertIsNone(threshctl.pidof_s4())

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
            self.assertEqual(self.th.app_start, threshctl.start_time(app.pid))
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
            with mock.patch.object(threshctl, "open", emfile, create=True):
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
        self.assertIsInstance(threshctl.start_time(os.getpid()), int)
        p = subprocess.Popen(["true"])
        end = time.monotonic() + 5
        while threshctl.start_time(p.pid) is not None:  # exited, not yet reaped: a zombie counts as gone
            self.assertLess(time.monotonic(), end)
            time.sleep(0.01)
        with open(f"/proc/{p.pid}/stat") as f:
            self.assertIn(") Z ", f.read())
        p.wait()
        self.assertIsNone(threshctl.start_time(p.pid))
        with mock.patch.object(threshctl, "open", side_effect=OSError(errno.ENOMEM, "Cannot allocate memory"),
                               create=True):
            with self.assertRaises(OSError):  # can't tell, which isn't "exited"
                threshctl.start_time(os.getpid())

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


# A stand-in for s4-routing.py, run as the real one is (python3 -u SCRIPT --conf PATH --parent PID). It writes its
# argv, pid and scheduling policy to $FAKE_ROUTE_DIR, appends each stdin line to $FAKE_ROUTE_DIR/stdin, and follows
# $FAKE_ROUTE_DIR/plan:
#   ok        "state keeping 0" at start when the table has rules; an apply: "applied ok", then "state keeping 0"
#             ("state idle 0" for factory everywhere); "off" or the end of stdin: exit 0
#   missing   the same, with "state keeping 3"
#   launcher  "state launcher 0" at start, then as ok
#   fail      an apply: "applied fail Read-only file system"
#   crash     exit 1 at once
#   silent    never answers
#   nojack    exit 3 at once (libjack can't be loaded)
FAKE_HELPER = r'''import os, sys
d = os.environ["FAKE_ROUTE_DIR"]
def put(name, text, mode="a"):
    with open(os.path.join(d, name), mode) as f:
        f.write(text)
with open("/proc/self/cmdline", "rb") as f:
    put("argv", "\n".join(a.decode() for a in f.read().split(b"\0")[:-1]) + "\n", "w")
put("pid", str(os.getpid()), "w")
put("sched", str(os.sched_getscheduler(0)), "w")
with open(os.path.join(d, "plan")) as f:
    plan = f.read().strip()
if plan == "crash":
    sys.exit(1)
if plan == "nojack":
    sys.exit(3)
conf = sys.argv[sys.argv.index("--conf") + 1]
try:
    with open(conf) as f:
        rules = any(line.startswith(("out ", "in ")) for line in f)
except OSError:
    rules = False
if plan == "launcher":
    print("state launcher 0", flush=True)
elif plan in ("ok", "missing") and rules:
    print("state keeping 0", flush=True)
for line in sys.stdin:
    put("stdin", line)
    w = line.split()
    if plan == "silent" or not w:
        continue
    if w[0] == "apply":
        if plan == "fail":
            print("applied fail Read-only file system", flush=True)
        else:
            print("applied ok", flush=True)
            n = 3 if plan == "missing" else 0
            print(f"state keeping {n}" if any(int(x) for x in w[1:]) else "state idle 0", flush=True)
    elif w[0] == "off":
        put("off", "1")
        sys.exit(0)
put("eof", "1")
'''


class FakeRoute:
    """A temporary folder with the fake helper, the table's place (data/routing.conf, not there yet), the off file's
    and the Launcher's pid file's."""

    def __init__(self):
        self.dir = tempfile.mkdtemp(prefix="s4route-test-")
        self.script = os.path.join(self.dir, "s4-routing.py")
        executable(self.script, FAKE_HELPER)
        self.conf = os.path.join(self.dir, "data", "routing.conf")
        self.off = os.path.join(self.dir, "s4-routing.off")
        self.pidfile = os.path.join(self.dir, "audio-routing.pid")
        self.plan("ok")
        self.env = {"S4MB_ROUTING_HELPER": self.script, "S4MB_ROUTING_CONF": self.conf,
                    "S4MB_ROUTING_OFF": self.off, "S4MB_LAUNCHER_PID": self.pidfile, "FAKE_ROUTE_DIR": self.dir}

    def plan(self, plan):
        self.write("plan", plan)

    def write(self, name, text):
        with open(os.path.join(self.dir, name), "w") as f:
            f.write(text)

    def read(self, name):
        try:
            with open(os.path.join(self.dir, name)) as f:
                return f.read()
        except FileNotFoundError:
            return ""

    def kill_helper(self):
        """A fake helper left behind by a failure."""
        try:
            os.kill(int(self.read("pid")), signal.SIGKILL)
        except (ValueError, ProcessLookupError):
            pass

    def remove(self):
        shutil.rmtree(self.dir, ignore_errors=True)


@unittest.skipUnless(LINUX, "needs Linux")
class RoutingTest(unittest.TestCase):
    """Audio routing in the bridge (routectl.Routing) with the fake helper."""

    def setUp(self):
        self.fake = FakeRoute()
        self.sent, self.logs = [], []
        self.patch = mock.patch.object(routectl, "log", lambda *a: self.logs.append(" ".join(map(str, a))))
        self.patch.start()
        self.r = self.launcher = None

    def tearDown(self):
        if self.r:
            self.r.stop(0.5)
        if self.launcher:
            self.launcher.kill()
            self.launcher.wait()
        self.patch.stop()
        self.fake.kill_helper()
        self.fake.remove()

    def make(self):
        class Routing(routectl.Routing):
            CHECK_EVERY, ANSWER_WAIT, RETRY, RETRY_MAX, STOP_WAIT = 0.05, 0.5, 0.2, 1.0, 0.3
        self.r = Routing(self.sent.extend, env=dict(os.environ, **self.fake.env))
        return self.r

    def run_until(self, cond, timeout=5.0):
        end = time.monotonic() + timeout
        while not cond():
            self.assertLess(time.monotonic(), end, f"timed out; sent {self.sent}, log {self.logs}")
            fd = self.r.fileno()
            if fd is not None and select.select([fd], [], [], 0.02)[0]:
                self.r.read()
            elif fd is None:
                time.sleep(0.02)
            self.r.tick()

    def ticks(self, seconds):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            fd = self.r.fileno()
            if fd is not None and select.select([fd], [], [], 0.02)[0]:
                self.r.read()
            else:
                time.sleep(0.02)
            self.r.tick()

    def apply(self, values=TRACKS_FIRST):
        got = [g for g in feed_control(routectl.Control(), route_burst(values)) if g]
        self.r.command(*got[0])

    def answered(self):
        return any(m[:2] == bytes([0xBD, 115]) for m in self.sent)

    def test_factory_without_a_table(self):
        r = self.make()
        self.assertEqual(r.block(), route_block([0] * 20, 0, 3))
        self.ticks(0.2)
        self.assertIsNone(r.helper)
        self.assertEqual(self.fake.read("argv"), "")  # never started
        self.assertEqual(self.sent, [])

    def test_apply(self):
        r = self.make()
        r.block()
        self.apply()
        self.run_until(lambda: self.sent[-2:] == [fb(112, 0), fb(111, 4)])
        # applied: the event and the block (the helper hasn't said how it is yet: waiting), then keeping
        self.assertEqual(self.sent, [fb(115, 1)] + route_block(TRACKS_FIRST, 0, 5) + [fb(112, 0), fb(111, 4)])
        self.assertEqual(self.fake.read("argv").splitlines(),
                         [sys.executable, "-u", self.fake.script, "--conf", self.fake.conf, "--parent", str(os.getpid())])
        self.assertEqual(self.fake.read("stdin"), "apply 4 5 6 7 8 9 10 11 2 3 0 0 0 0 0 0 0 0 0 0\n")
        self.assertEqual(r.table, TRACKS_FIRST)
        self.assertEqual(r.block(), route_block(TRACKS_FIRST, 0, 4))
        self.assertFalse(os.path.exists(self.fake.conf))  # the bridge itself never writes the table

    def test_refusals(self):
        r = self.make()
        r.block()
        regs = {10 + i: v for i, v in enumerate(TRACKS_FIRST)}
        for bad in ({k: v for k, v in regs.items() if k != 17}, {**regs, 12: 22}, {**regs, 25: 20}):
            self.sent.clear()
            r.command(1, bad)
            self.assertEqual(self.sent, [fb(115, 10)] + route_block([0] * 20, 0, 3))
        self.sent.clear()
        for cmd in (0, 2, 127):  # not a command: nothing
            r.command(cmd, dict(regs))
        self.ticks(0.1)
        self.assertEqual(self.sent, [])
        self.assertIsNone(r.helper)
        self.assertEqual(self.fake.read("argv"), "")

    def test_switched_off(self):
        open(self.fake.off, "w").close()
        r = self.make()
        self.assertEqual(r.block()[-1], fb(111, 1))
        self.sent.clear()
        self.apply()
        self.assertEqual(self.sent, [fb(115, 12)] + route_block([0] * 20, 0, 1))
        self.assertIsNone(r.helper)
        os.remove(self.fake.off)
        self.apply()
        self.run_until(lambda: self.sent[-2:] == [fb(112, 0), fb(111, 4)])
        # switched off while it runs: "off" within CHECK_EVERY, and the helper puts the connections back and exits
        self.sent.clear()
        open(self.fake.off, "w").close()
        self.run_until(lambda: r.helper is None, timeout=2)
        self.assertEqual(self.fake.read("off"), "1")
        self.assertTrue(self.fake.read("stdin").endswith("off\n"))
        self.assertEqual(self.sent, [fb(112, 0), fb(111, 1)])  # no event 20: it was asked to go
        self.ticks(0.2)
        self.assertIsNone(r.helper)
        # switched on again: the table is kept again, with no reinstall
        os.remove(self.fake.off)
        self.run_until(lambda: r.helper is not None, timeout=2)
        self.run_until(lambda: self.sent[-2:] == [fb(112, 0), fb(111, 5)])

    def test_switched_off_at_start(self):
        """With the off file there at start, nothing runs, even with a table: no helper has made a connection yet."""
        routectl.save(self.fake.conf, TRACKS_FIRST)
        open(self.fake.off, "w").close()
        r = self.make()
        self.assertEqual(r.block(), route_block(TRACKS_FIRST, 0, 1))
        self.ticks(0.3)
        self.assertIsNone(r.helper)
        self.assertEqual(self.fake.read("argv"), "")

    def crash(self):
        """Tracks first kept, then the helper dies; it isn't started again during the test. JACK would keep the
        connections it made."""
        r = self.make()
        r.block()
        self.apply()
        self.run_until(lambda: self.sent[-2:] == [fb(112, 0), fb(111, 4)])
        r.retry = 30.0
        first = r.helper
        os.kill(first, signal.SIGKILL)
        self.run_until(lambda: fb(115, 20) in self.sent)
        self.assertEqual(self.sent[-3:], [fb(115, 20), fb(112, 0), fb(111, 0)])
        self.assertIsNone(r.helper)
        self.assertEqual(r.state(), (0, 0))
        self.sent.clear()
        return r, first

    def test_switched_off_after_a_crash(self):
        """Switched off while the helper waits to be started again: one more helper puts the connections back, once."""
        r, first = self.crash()
        open(self.fake.off, "w").close()
        self.run_until(lambda: self.fake.read("off") == "1", timeout=2)
        self.run_until(lambda: r.helper is None, timeout=2)
        self.assertNotEqual(self.fake.read("pid"), str(first))
        self.assertEqual(self.fake.read("stdin").splitlines()[-1], "off")
        self.assertEqual(self.sent, [fb(112, 0), fb(111, 1)])  # no event 20: it was asked to go
        pid = self.fake.read("pid")
        self.ticks(0.3)
        self.assertIsNone(r.helper)  # once
        self.assertEqual(self.fake.read("pid"), pid)
        self.assertEqual(self.sent, [fb(112, 0), fb(111, 1)])
        self.assertEqual(sum("unexpectedly" in m for m in self.logs), 1, self.logs)  # the crash only

    def test_factory_after_a_crash(self):
        """While the helper waits to be started again (state 0), an apply starts it at once: Factory puts the channels
        back."""
        r, _ = self.crash()
        self.apply([0] * 20)
        self.run_until(self.answered)
        self.assertEqual(self.sent[0], fb(115, 1))
        self.run_until(lambda: r.helper is None and self.sent[-2:] == [fb(112, 0), fb(111, 3)])
        self.assertEqual(r.table, [0] * 20)
        self.assertEqual(self.fake.read("stdin").splitlines()[-1], "apply " + " ".join(["0"] * 20))

    def test_the_launchers_service(self):
        routectl.save(self.fake.conf, TRACKS_FIRST)  # rules: the helper would run
        app = os.path.join(self.fake.dir, "audio-routing-service")
        shutil.copy(shutil.which("sleep"), app)
        self.launcher = subprocess.Popen([app, "60"])
        with open(self.fake.pidfile, "w") as f:
            f.write(f"{self.launcher.pid}\n")
        r = self.make()
        r.tick()
        self.assertEqual(self.sent, [fb(112, 0), fb(111, 2)])  # unasked
        self.sent.clear()
        self.apply()
        self.assertEqual(self.sent, [fb(115, 11)] + route_block(TRACKS_FIRST, 0, 2))
        self.ticks(0.2)
        self.assertIsNone(r.helper)
        self.assertEqual(self.fake.read("argv"), "")  # never started while it runs
        self.launcher.kill()  # it stops: the routing works again, with no reinstall
        self.launcher.wait()
        self.launcher = None
        self.run_until(lambda: r.helper is not None, timeout=2)
        self.run_until(lambda: self.sent[-2:] == [fb(112, 0), fb(111, 4)])
        self.assertIn(fb(111, 5), self.sent)

    def test_the_helper_finds_the_launchers_service(self):
        """Without a pid file only the helper's look at every process finds it: state 2 all the same."""
        routectl.save(self.fake.conf, TRACKS_FIRST)
        self.fake.plan("launcher")
        r = self.make()
        r.block()
        self.run_until(lambda: self.sent[-2:] == [fb(112, 0), fb(111, 2)])
        self.sent.clear()
        self.apply()
        self.assertEqual(self.sent, [fb(115, 11)] + route_block(TRACKS_FIRST, 0, 2))

    def test_libjack_missing(self):
        self.fake.plan("nojack")
        r = self.make()
        r.block()
        self.apply()
        self.run_until(self.answered)
        self.assertEqual(self.sent, [fb(115, 14)] + route_block([0] * 20, 0, 0))
        self.assertFalse(r.ok)
        self.sent.clear()
        self.apply()  # refused at once now
        self.assertEqual(self.sent, [fb(115, 14)] + route_block([0] * 20, 0, 0))

    def test_a_crash_during_an_apply(self):
        self.fake.plan("crash")
        r = self.make()
        r.block()
        self.apply()
        self.run_until(self.answered)
        self.assertEqual(self.sent, [fb(115, 20)] + route_block([0] * 20, 0, 3))
        self.assertEqual(r.table, [0] * 20)
        self.ticks(0.3)
        self.assertIsNone(r.helper)  # no rules: nothing to start again

    def test_crashes_and_restarts(self):
        routectl.save(self.fake.conf, TRACKS_FIRST)
        self.fake.plan("crash")
        r = self.make()
        r.block()
        self.run_until(lambda: fb(115, 20) in self.sent)  # outside an apply: the event, then the status
        i = self.sent.index(fb(115, 20))
        self.assertEqual(self.sent[i:i + 3], [fb(115, 20), fb(112, 0), fb(111, 0)])
        first = self.fake.read("pid")
        self.fake.plan("ok")
        t = time.monotonic()
        self.run_until(lambda: self.fake.read("pid") != first, timeout=3)
        self.assertGreater(time.monotonic() - t, 0.1)  # after RETRY (0.2 s here)
        self.run_until(lambda: self.sent[-2:] == [fb(112, 0), fb(111, 4)])
        self.assertEqual((r.failures, r.retry), (0, r.RETRY))  # keeping: back to the first wait

    def test_no_answer(self):
        self.fake.plan("silent")
        r = self.make()
        r.block()
        self.apply()
        pid = r.helper
        t = time.monotonic()
        self.run_until(self.answered, timeout=3)
        self.assertGreater(time.monotonic() - t, r.ANSWER_WAIT)
        self.assertEqual(self.sent[0], fb(115, 20))
        self.run_until(lambda: r.helper is None, timeout=2)
        self.assertTrue(any(f"killed by signal {signal.SIGTERM}" in m for m in self.logs), self.logs)
        with self.assertRaises(ChildProcessError):
            os.waitpid(pid, os.WNOHANG)  # reaped
        self.assertEqual(self.sent.count(fb(115, 20)), 1)

    def test_one_apply_at_a_time(self):
        self.fake.plan("silent")
        r = self.make()
        r.block()
        self.apply()
        self.sent.clear()
        self.apply()
        self.assertEqual(self.sent, [fb(115, 15)] + route_block([0] * 20, 0, 5))

    def test_a_table_that_cant_be_saved(self):
        self.fake.plan("fail")
        r = self.make()
        r.block()
        self.apply()
        self.run_until(self.answered)
        self.assertEqual(self.sent[0], fb(115, 13))
        self.assertEqual(r.table, [0] * 20)
        self.assertTrue(any("Read-only file system" in m for m in self.logs))

    def test_rules_not_in_place(self):
        self.fake.plan("missing")
        r = self.make()
        r.block()
        self.apply()
        self.run_until(lambda: self.sent[-2:] == [fb(112, 3), fb(111, 4)])
        self.ticks(0.3)
        self.assertEqual(self.sent.count(fb(111, 4)), 1)  # sent once, not again
        self.assertEqual(self.sent[-2:], [fb(112, 3), fb(111, 4)])

    def test_factory_everywhere(self):
        """The helper puts the channels back, says idle, and is let go; an apply while it leaves waits for the next
        one."""
        r = self.make()
        r.block()
        self.apply()
        self.run_until(lambda: self.sent[-2:] == [fb(112, 0), fb(111, 4)])
        self.sent.clear()
        self.apply([0] * 20)
        self.run_until(lambda: r.leaving)
        self.assertEqual(self.sent, [fb(115, 1)] + route_block([0] * 20, 0, 4) + [fb(112, 0), fb(111, 3)])
        first = r.helper
        self.sent.clear()
        self.apply()  # while it leaves
        self.assertTrue(r.queued)
        self.run_until(self.answered)
        self.assertNotEqual(r.helper, first)
        self.assertEqual(self.sent[0], fb(115, 1))
        self.assertEqual(self.fake.read("stdin").splitlines()[-1], "apply 4 5 6 7 8 9 10 11 2 3 0 0 0 0 0 0 0 0 0 0")
        self.assertEqual(self.fake.read("eof"), "1")  # the first one went at the end of its input
        self.assertFalse(any("unexpectedly" in m for m in self.logs), self.logs)

    def test_stop(self):
        r = self.make()
        r.block()
        self.apply()
        self.run_until(lambda: self.sent[-2:] == [fb(112, 0), fb(111, 4)])
        pid = r.helper
        self.sent.clear()
        r.stop(0.5)
        self.assertEqual(self.sent, [fb(111, 0)])
        self.assertIsNone(r.helper)
        self.assertIsNone(r.fileno())
        with self.assertRaises(ChildProcessError):
            os.waitpid(pid, os.WNOHANG)  # reaped
        self.sent.clear()
        r.stop(0.5)  # with no helper: the state only
        self.assertEqual(self.sent, [fb(111, 0)])

    def test_spawn_arguments(self):
        r = self.make()
        with mock.patch.object(routectl.os, "posix_spawn", wraps=os.posix_spawn) as spawn:
            self.apply()
        kw = spawn.call_args.kwargs
        self.assertEqual(kw["setsigdef"], (signal.SIGPIPE,))
        self.assertEqual(kw["scheduler"][0], os.SCHED_OTHER)
        self.assertEqual([a[2] for a in kw["file_actions"]], [0, 1])  # stdin and stdout; stderr is the log
        self.run_until(self.answered)

    def test_helper_runs_at_normal_priority(self):
        try:  # the bridge runs at real-time priority on the S-4: do the same here
            os.sched_setscheduler(0, os.SCHED_FIFO, os.sched_param(1))
        except OSError:
            self.skipTest("needs permission to set SCHED_FIFO (root)")
        try:
            self.make()
            self.apply()
        finally:
            os.sched_setscheduler(0, os.SCHED_OTHER, os.sched_param(0))
        self.run_until(lambda: self.fake.read("sched") != "")
        self.assertEqual(int(self.fake.read("sched")), os.SCHED_OTHER)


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
    """The whole bridge, with pseudo-terminals for its four MIDI ports, no memory reading, the fake s4-thresh, the
    fake routing helper, and a copy of sleep named S4 for the S-4 app."""

    def setUp(self):
        import tty  # Unix only
        self.fake = FakeThresh()
        self.route = FakeRoute()
        self.app = None
        self.start_app()
        self.ports, env = {}, dict(self.fake.env, S4MB_MEM="0", **self.route.env)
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
        self.proc = subprocess.Popen([sys.executable, "-c", DRIVER, os.path.join(here, "s4-midi-bridge.py")], env=env,
                                     stdout=self.log, stderr=self.log)

    def tearDown(self):
        if self.proc.poll() is None:
            self.proc.kill()
            self.proc.wait()
        try:  # a fake s4-thresh left behind by a failure
            os.kill(int(self.fake.read("pid")), signal.SIGKILL)
        except (ValueError, ProcessLookupError):
            pass
        self.route.kill_helper()
        self.stop_app()
        for master, slave in self.ports.values():
            os.close(master)
            os.close(slave)
        self.log.close()
        self.fake.remove()
        self.route.remove()

    def start_app(self):
        app = os.path.join(self.fake.dir, "S4")
        shutil.copy(shutil.which("sleep"), app)
        self.app = subprocess.Popen([app, "60"])
        found = subprocess.run(["pidof", "S4"], capture_output=True, text=True).stdout.split()
        if str(self.app.pid) not in found:
            self.skipTest("pidof doesn't find a copy of sleep named S4 here")

    def stop_app(self):
        if self.app:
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
        # memory reading off here; threshold REC ready; audio routing factory
        hello = [fb(106, 2), fb(107, 0), fb(108, 2)] + route_block([0] * 20, 0, 3)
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
        self.expect("usb", [fb(110, 12), fb(108, 1)] + [fb(106, 2), fb(107, 0), fb(108, 1)]
                    + route_block([0] * 20, 0, 3))
        os.remove(self.fake.off)

        # audio routing: Tracks first from s4tools, through the fake helper. The commands reach neither the app nor
        # the TRS jacks
        self.send("usb", route_burst(TRACKS_FIRST))
        self.expect("usb", [fb(115, 1)] + route_block(TRACKS_FIRST, 0, 5) + [fb(112, 0), fb(111, 4)])
        self.assertEqual(self.route.read("stdin"), "apply 4 5 6 7 8 9 10 11 2 3 0 0 0 0 0 0 0 0 0 0\n")
        self.assertEqual(self.route.read("argv").splitlines()[-2:], ["--parent", str(self.proc.pid)])
        helper = int(self.route.read("pid"))
        self.nothing_more()

        # the bridge stopped while a take runs (init.d's SIGTERM): s4-thresh ends it and is reaped
        self.start_app()
        self.fake.plan("wait-take")
        self.send("usb", ARM_T2)
        self.expect("usb", [fb(109, 2), fb(108, 3), fb(110, 1), fb(109, 2), fb(108, 4)])
        child = int(self.fake.read("pid"))
        self.proc.terminate()
        self.assertEqual(self.proc.wait(timeout=5), 0)
        self.assertIn("thresh: stop: REC t2, at exit", self.bridge_log())
        for pid in (child, helper):  # s4-thresh and the routing helper stopped, and reaped
            with self.assertRaises(ProcessLookupError):
                os.kill(pid, 0)
        self.expect("usb", [fb(110, 8), fb(108, 0), fb(111, 0)])  # threshold REC and audio routing go with it
        self.nothing_more(0.1)


class PortsTest(unittest.TestCase):
    def test_rawmidi_path(self):
        self.assertEqual(bridge.rawmidi_path("hw:3,0"), "/dev/snd/midiC3D0")
        self.assertEqual(bridge.rawmidi_path("hw:0,0,0"), "/dev/snd/midiC0D0")


if __name__ == "__main__":
    unittest.main()
