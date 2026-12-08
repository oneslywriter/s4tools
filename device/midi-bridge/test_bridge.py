"""Tests for the bridge's parsing and routing (run on any computer: python device/midi-bridge/test_bridge.py)."""
import importlib.util
import os
import struct
import sys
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
        t = json.load(open(os.path.join(os.path.dirname(__file__), "s4cc-bridge.json")))["params"]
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
                                     find_materials=lambda mem: [], read_material=s4mem.read_material)
        clock = types.SimpleNamespace(sleep=sleep, monotonic=lambda: sum(waits))
        w = bridge.MemWatcher(bridge.Router(), None, None)
        with mock.patch.dict(sys.modules, s4mem=stub), mock.patch.object(bridge, "time", clock), \
                mock.patch.object(bridge, "log", lambda *a: None), \
                mock.patch.object(os, "pread", lambda fd, n, at: state["mem"][at:at + n], create=True):
            with self.assertRaises(Stop):
                w.run()
        self.assertEqual([s for s in waits if s not in (w.POLL, w.SETTLE)], [10, 20, 40, 10, 10])

    def test_recently_in(self):
        r = bridge.Router()
        r.handle("usb", bytes([0xBF, 46, 100]))
        self.assertTrue(r.recently_in(16, 46, 100))
        self.assertFalse(r.recently_in(16, 46, 99))
        self.assertFalse(r.recently_in(16, 46, 100, within=-1))


class PortsTest(unittest.TestCase):
    def test_rawmidi_path(self):
        self.assertEqual(bridge.rawmidi_path("hw:3,0"), "/dev/snd/midiC3D0")
        self.assertEqual(bridge.rawmidi_path("hw:0,0,0"), "/dev/snd/midiC0D0")


if __name__ == "__main__":
    unittest.main()
