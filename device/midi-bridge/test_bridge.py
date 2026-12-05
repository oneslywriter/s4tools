"""Tests for the bridge's parsing and routing (run on any computer: python device/midi-bridge/test_bridge.py)."""
import importlib.util
import os
import unittest

spec = importlib.util.spec_from_file_location("bridge", os.path.join(os.path.dirname(__file__), "s4-midi-bridge.py"))
bridge = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bridge)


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

    def test_material_message(self):
        self.assertEqual(bridge.material_msg(4, "poly"), bytes([0xBD, 105, 2]))
        self.assertEqual(bridge.material_msg(2, "bypass"), bytes([0xBD, 103, 4]))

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
