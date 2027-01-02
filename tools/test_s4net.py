"""Tests for s4net.py and s4net_agent.py on a computer: the agent runs here instead of through SSH, on a folder that
stands in for the S-4's drive.   python tools/test_s4net.py"""
import http.client
import json
import os
import shutil
import socket
import struct
import sys
import tempfile
import threading
import time
import unittest
import urllib.parse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import s4net  # noqa: E402
import s4net_agent  # noqa: E402


class FakeMidi:
    """In place of ssh for MIDI: says hello, then sends back what it gets."""
    ECHO = ("import os,sys\nos.write(1,b'\\xbd\\x6a\\x01')\n"
            "while 1:\n d=os.read(0,99)\n if not d: break\n os.write(1,d)\n")


class Remote(s4net.Remote):
    def start(self, *args):
        if args[0] == "midi":
            fake = s4net.Remote(self.host, self.command)
            binary = "import msvcrt;msvcrt.setmode(0,32768);msvcrt.setmode(1,32768)\n" if sys.platform == "win32" else ""
            fake.agent = (binary + FakeMidi.ECHO).encode()
            return fake.start(*args)
        return super().start(*args)


class NetTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = tempfile.mkdtemp(prefix="s4net-test-")
        for d in ("PROJECTS", "PLUGINS", "SAMPLES"):
            os.mkdir(os.path.join(cls.root, d))
        cls.server = s4net.serve(0, "s4.test", Remote("s4.test", [sys.executable, "-u"]), root=cls.root)
        cls.port = cls.server.server_address[1]
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.server.RequestHandlerClass.files.drop()
        shutil.rmtree(cls.root, ignore_errors=True)

    def http(self, method, path, body=None, **headers):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        h = {"Host": f"localhost:{self.port}"}
        h.update({k.replace("_", "-"): v for k, v in headers.items()})
        c.request(method, path, body, h)
        r = c.getresponse()
        data, self.kind = r.read(), r.headers["Content-Type"]
        c.close()
        return r.status, data

    def ask(self, op, path, body=None, **more):
        status, data = self.http("POST", "/net/files", body,
                                 X_S4tools=urllib.parse.quote(json.dumps(dict(more, op=op, path=path))))
        self.assertEqual(status, 200)
        return data if self.kind == "application/octet-stream" else json.loads(data)

    def test_page(self):
        status, page = self.http("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn(b'<meta name="s4tools-net" content="s4.test">', page)
        self.assertEqual(self.http("GET", "/js/net.js")[0], 200)
        for p in ("/.git/config", "/.git", "/.env", "/js/../.git/config", "/js/%2e%2e/README.md",
                  "/tools/s4net.py", "/js/..%5c..%5cREADME.md", "/device/"):
            self.assertEqual(self.http("GET", p)[0], 404, p)

    def test_other_sites_stay_out(self):
        self.assertEqual(self.http("GET", "/", Host="evil.example")[0], 403)
        self.assertEqual(self.http("GET", "/net/midi", Origin="https://evil.example")[0], 403)
        q = urllib.parse.quote(json.dumps({"op": "list", "path": ""}))
        self.assertEqual(self.http("POST", "/net/files", X_S4tools=q, Origin="https://evil.example")[0], 403)
        self.assertEqual(self.http("POST", "/net/files")[0], 403)

    def test_files(self):
        big = os.urandom(700_001)
        self.assertTrue(self.ask("mkdir", "PROJECTS/A.s4project")["ok"])
        self.assertTrue(self.ask("write", "PROJECTS/A.s4project/a.wav", big)["ok"])
        self.assertEqual(self.ask("read", "PROJECTS/A.s4project/a.wav"), big)
        self.assertEqual(self.ask("read", "PROJECTS/A.s4project/a.wav", start=5, end=300_000), big[5:300_000])
        self.assertTrue(self.ask("write", "PROJECTS/A.s4project/a.wav", b"new")["ok"])
        self.assertTrue(self.ask("write", "PROJECTS/A.s4project/empty", b"")["ok"])
        got = self.ask("list", "PROJECTS/A.s4project")["entries"]
        self.assertEqual([(e["name"], e["kind"], e["size"]) for e in got], [("a.wav", "file", 3), ("empty", "file", 0)])
        self.assertEqual(self.ask("stat", "PROJECTS")["kind"], "directory")
        self.assertEqual(self.ask("read", "PROJECTS/none")["error"], "NotFoundError")
        self.assertTrue(self.ask("write", "__torso_experimental_mode__", b"")["ok"])
        self.assertTrue(self.ask("remove", "PROJECTS/A.s4project")["ok"])
        self.assertEqual(self.ask("stat", "PROJECTS/A.s4project")["error"], "NotFoundError")

    def test_whole_folders(self):
        """What js/files.js lists and downloads."""
        d = os.path.join(self.root, "SAMPLES", "kit")
        os.makedirs(os.path.join(d, "sub", "none"))
        self.addCleanup(shutil.rmtree, d)
        for name, n in (("a.wav", 10), ("sub/b.wav", 5), (".file_counter", 1)):
            with open(os.path.join(d, name), "wb") as f:
                f.write(b"x" * n)
        t = self.ask("tree", "SAMPLES/kit")
        self.assertEqual(t["files"], [{"path": "a.wav", "size": 10}, {"path": "sub/b.wav", "size": 5}])
        self.assertEqual((sorted(t["dirs"]), t["missed"]), (["sub", "sub/none"], 0))
        a = self.ask("list", "SAMPLES", deep=True)
        kit = [e for e in a["entries"] if e["name"] == "kit"][0]
        self.assertEqual((kit["files"], kit["bytes"], kit["missed"], a["missed"]), (2, 15, 0, 0))
        self.assertGreater(a["free"], 0)
        self.assertNotIn("files", [e for e in self.ask("list", "SAMPLES")["entries"] if e["name"] == "kit"][0])
        self.assertEqual(self.ask("tree", "SAMPLES/none")["error"], "NotFoundError")
        self.assertEqual(self.ask("tree", "../x")["error"], "TypeError")

    def test_a_new_file_never_takes_a_place(self):
        self.addCleanup(lambda: os.unlink(os.path.join(self.root, "SAMPLES", "new.wav")))
        self.assertTrue(self.ask("write", "SAMPLES/new.wav", b"first", new=True)["ok"])
        self.assertEqual(self.ask("write", "SAMPLES/new.wav", b"second" * 50_000, new=True)["error"],
                         "InvalidModificationError")
        self.assertEqual(self.ask("read", "SAMPLES/new.wav"), b"first")
        self.assertFalse([f for f in os.listdir(os.path.join(self.root, "SAMPLES")) if f.endswith(".part")])

    def test_why_an_upload_ended_reaches_the_page(self):
        files = self.server.RequestHandlerClass.files
        ask = files.ask

        def broken(req, body=None, out=None):
            body(1000)
            raise ConnectionError("Connection timed out")
        files.ask = broken
        self.addCleanup(setattr, files, "ask", ask)
        status, data = self.http("POST", "/net/files", b"x" * 30_000_000, X_S4tools=urllib.parse.quote(
            json.dumps({"op": "write", "path": "SAMPLES/a.wav"})))
        self.assertEqual((status, json.loads(data)["text"]), (502, "Connection timed out"))

    def test_storage_mode_in_the_middle_of_a_listing(self):
        f, calls = s4net_agent.Files(self.root), []

        def there():
            calls.append(1)
            if len(calls) > 2:
                raise s4net_agent.Refused("InvalidStateError", "the S-4 is in USB storage mode")
        f.there = there
        top = os.path.join(self.root, "SAMPLES", "deep")
        os.makedirs(os.path.join(top, "er", "still"))
        self.addCleanup(shutil.rmtree, top)
        with self.assertRaises(s4net_agent.Refused):
            f.op_tree({"path": "SAMPLES/deep"})

    def test_storage_mode_with_the_drive_still_mounted(self):
        lun = os.path.join(self.root, "lun")
        self.addCleanup(setattr, s4net_agent, "LUN", s4net_agent.LUN)
        self.addCleanup(os.unlink, lun)
        s4net_agent.LUN = lun
        for text, lent in (("", False), ("\n", False), ("/dev/mmcblk0p8\n", True)):
            with open(lun, "w") as f:
                f.write(text)
            self.assertEqual(s4net_agent.Files.lent(), lent)

    def test_what_it_refuses(self):
        os.makedirs(os.path.join(self.root, "PROJECTS", "MINE.s4project"), exist_ok=True)
        self.assertEqual(self.ask("remove", "PROJECTS/MINE.s4project")["error"], "NoModificationAllowedError")
        self.assertEqual(self.ask("write", "settings.json", b"x" * 300_000)["error"], "NoModificationAllowedError")
        for p in ("../x", "PROJECTS/../../x", "/etc/passwd", "PROJECTS//x"):
            self.assertEqual(self.ask("write", p, b"x")["error"], "TypeError", p)
            self.assertEqual(self.ask("read", p)["error"], "TypeError", p)
        # the connection is still in step after a refused write
        self.assertEqual(self.ask("list", "PROJECTS")["entries"][0]["name"], "MINE.s4project")

    def test_a_failed_export_is_cleared_away_after_the_connection_went(self):
        files = self.server.RequestHandlerClass.files
        self.assertTrue(self.ask("mkdir", "PROJECTS/HALF.s4project")["made"])
        self.assertFalse(self.ask("mkdir", "PROJECTS/HALF.s4project")["made"])
        files.p.kill()
        files.p.wait()
        self.assertTrue(self.ask("remove", "PROJECTS/HALF.s4project")["ok"])
        self.assertFalse(os.path.exists(os.path.join(self.root, "PROJECTS", "HALF.s4project")))

    def agent(self, *args):
        return s4net.Remote("x", [sys.executable, "-u"]).start(*args)

    def begin(self, p, size, data):
        req = json.dumps({"op": "write", "path": "SAMPLES/a.wav", "size": size}).encode()
        s4net.send(p, struct.pack(">I", len(req)) + req + data)

    def test_an_upload_left_behind_does_no_harm(self):
        """One whose network went sits there with half a file, while the next one writes the same file."""
        folder, mib = os.path.join(self.root, "SAMPLES"), 1 << 20
        old = self.agent("files", self.root)
        self.begin(old, 4 * mib, b"o" * (mib + 1000))
        end = time.monotonic() + 5
        while not any(f.endswith(".part") and os.path.getsize(os.path.join(folder, f)) == mib
                      for f in os.listdir(folder)) and time.monotonic() < end:
            time.sleep(0.02)
        if sys.platform == "linux":  # nothing open on the drive, or storage mode couldn't unmount it
            fds = f"/proc/{old.pid}/fd"
            self.assertFalse([x for x in (os.readlink(f"{fds}/{f}") for f in os.listdir(fds)) if self.root in x])
        self.assertTrue(self.ask("write", "SAMPLES/a.wav", b"n" * (2 * mib))["ok"])
        s4net.send(old, b"o" * mib)
        old.stdin.close()
        old.wait(10)
        with open(os.path.join(folder, "a.wav"), "rb") as f:
            self.assertEqual(f.read(), b"n" * (2 * mib))
        self.assertEqual(os.listdir(folder), ["a.wav"])

    @unittest.skipUnless(sys.platform == "linux", "the S-4's end, as on the S-4")
    def test_a_quiet_connection_is_given_up(self):
        p = s4net.Remote("x", [sys.executable, "-u"])
        p.agent = p.agent.replace(b"STALL = 20 ", b"STALL = 1 ")
        p = p.start("files", self.root)
        self.begin(p, 5000, b"x")
        p.wait(6)
        self.assertEqual([f for f in os.listdir(os.path.join(self.root, "SAMPLES")) if "part" in f], [])

    def test_why_ssh_failed(self):
        r = s4net.Remote("x", [sys.executable, "-c", "import sys;print('Connection timed out',file=sys.stderr);sys.exit(255)"])
        with self.assertRaisesRegex(ConnectionError, "Connection timed out"):
            s4net.Files(r, self.root).ask({"op": "list", "path": ""})

    def test_a_frozen_page_holds_nothing_up(self):
        a, b = socket.socketpair()
        page, t = s4net.Page(a), time.monotonic()
        for _ in range(200_000):
            page.put(2, b"\xf8")
        self.assertLess(time.monotonic() - t, 10)
        b.close()
        a.close()

    def test_another_computer_takes_over(self):
        r = s4net.Remote("x", [sys.executable, "-u"])
        r.agent = b"import os,sys,time\nos.write(1,b'\\xbd\\x6a\\x01');time.sleep(.2);sys.exit(5)"
        m, starts = s4net.Midi(r, ""), []
        m.RETRY, start = 0.1, r.start
        r.start = lambda *a: (starts.append(1), start(*a))[1]
        m.start()
        time.sleep(2)
        self.assertEqual((len(starts), m.state["why"]), (1, "taken"))  # it doesn't take it back by itself
        m.again.set()  # a page is opened
        time.sleep(1)
        self.assertEqual(len(starts), 2)

    def test_messages_keep_their_order(self):
        class P:
            out = []

            class stdin:
                @staticmethod
                def write(d):
                    P.out.append(bytes(d))
                    return len(d)
        m = s4net.Midi(None, "")
        m.proc = P
        for _ in range(40):  # the last of a batch is due just before a newer value
            P.out.clear()
            m.put(0.0105, b"old")
            time.sleep(0.011)
            m.put(0, b"new")
            time.sleep(0.03)
            self.assertEqual(b"".join(P.out), b"oldnew")

    def test_midi(self):
        got = []

        class P:
            def put(self, kind, data):
                got.append((time.monotonic(), kind, data))
        midi, page = self.server.RequestHandlerClass.midi, P()
        midi.add(page)
        end = time.monotonic() + 5
        while midi.state["state"] != "connected" and time.monotonic() < end:
            time.sleep(0.02)
        t = time.monotonic()
        midi.put(0.2, b"\xb0\x01\x02")
        midi.put(0, b"\x90\x3c\x7f")
        midi.put(0, b"\x80\x3c\x00")
        while len([g for g in got if g[1] == 2 and g[2][0] != 0xBD]) < 3 and time.monotonic() < end:
            time.sleep(0.01)
        midi.remove(page)
        notes = [(round(a - t, 1), d) for a, k, d in got if k == 2 and d[0] != 0xBD]
        self.assertEqual([d for _, d in notes], [b"\x90\x3c\x7f", b"\x80\x3c\x00", b"\xb0\x01\x02"])
        self.assertGreaterEqual(notes[2][0], 0.2)


if __name__ == "__main__":
    unittest.main()
