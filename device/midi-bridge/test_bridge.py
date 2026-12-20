"""Tests for MIDI feedback (the bridge): its parsing and routing, what it tells s4tools, and threshold REC with a
fake s4-thresh. Run on any computer: python device/midi-bridge/test_bridge.py. The threshold REC and end-to-end
tests need Linux (/proc, ptys, posix_spawn) and are skipped elsewhere."""
import errno
import importlib.util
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
LINUX = sys.platform.startswith("linux")


def fb(cc, v):
    return bytes([0xBD, cc, v])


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
        self.assertEqual(bridge.dump_msgs("usb", self.watcher(), thresh),
                         [fb(106, 1), fb(107, 3), fb(109, 2), fb(108, 3), fb(102, 1), bytes([0xBF, 47, 90])])
        self.assertEqual(bridge.dump_msgs("trs", self.watcher(), thresh), [bytes([0xBF, 47, 90])])

    def test_without_memory_reading_or_threshold_rec(self):
        self.assertEqual(bridge.dump_msgs("usb", None, None), [fb(106, 1), fb(107, 0), fb(108, 0)])
        self.assertEqual(bridge.dump_msgs("trs", None, None), [])
        self.assertEqual(bridge.hello(self.watcher(4), None), [fb(106, 1), fb(107, 4), fb(108, 0)])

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
    """The whole bridge, with pseudo-terminals for its four MIDI ports, no memory reading, the fake s4-thresh, and a
    copy of sleep named S4 for the S-4 app."""

    def setUp(self):
        import tty  # Unix only
        self.fake = FakeThresh()
        self.app = None
        self.start_app()
        self.ports, env = {}, dict(self.fake.env, S4MB_MEM="0")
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
        self.stop_app()
        for master, slave in self.ports.values():
            os.close(master)
            os.close(slave)
        self.log.close()
        self.fake.remove()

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


class PortsTest(unittest.TestCase):
    def test_rawmidi_path(self):
        self.assertEqual(bridge.rawmidi_path("hw:3,0"), "/dev/snd/midiC3D0")
        self.assertEqual(bridge.rawmidi_path("hw:0,0,0"), "/dev/snd/midiC0D0")


if __name__ == "__main__":
    unittest.main()
