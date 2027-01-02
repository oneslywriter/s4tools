"""s4tools with the S-4 on the network instead of a USB cable.

    python tools/s4net.py [address of the S-4]

serves s4tools on this computer only (http://localhost:8765/), opens it in the browser, and connects it to the S-4
through SSH: Live over MIDI feedback (device/midi-bridge 1.4.0 or later on the S-4), and Build, Plugins and Files straight
onto the S-4's drive, with no USB storage mode. Without an address it looks for buildroot.local, the name every S-4 has on
the network. The recorder needs USB: no audio comes this way.

It needs Python 3.8 or later, ssh, and a key the S-4 knows (docs/S4-SAFETY.md, SSH and Wi-Fi): it never asks for a
password. Nothing is opened on the network, on either side. On the S-4, s4net_agent.py runs while this does; nothing is
installed. Ctrl+C ends both.
"""
import argparse
import base64
import hashlib
import heapq
import importlib.util
import json
import os
import queue
import re
import struct
import subprocess
import sys
import threading
import time
import urllib.parse
import webbrowser
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
# what the page needs of this folder: never the rest (.git, notes)
SERVED = re.compile(r"/(index\.html|LICENSE|version\.json|(css|js|docs|plugins|schema)/[^\\:]*)?$")
CHUNK = 128 * 1024
WHY = {
    "ssh": "Can't reach the S-4 over SSH.",
    "feedback": "The S-4 is there, but MIDI feedback 1.4.0 or later isn't running on it, so Live can't connect.",
    "ended": "MIDI feedback on the S-4 ended the connection. Trying again.",
    "taken": "Another computer has taken over the connection to the S-4. Reload this page to take it back.",
}


def load_parser():
    """MIDI feedback's own message parser."""
    path = os.path.join(ROOT, "device", "midi-bridge", "s4-midi-bridge.py")
    spec = importlib.util.spec_from_file_location("s4_midi_bridge", path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m.Parser


Parser = load_parser()


class Remote:
    """Starts s4net_agent.py on the S-4."""

    def __init__(self, host, command=None):
        self.host, self.command = host, command  # command: run here instead of through SSH (tests)
        with open(os.path.join(HERE, "s4net_agent.py"), "rb") as f:
            self.agent = f.read()

    def start(self, *args):
        boot = (f"import os,sys;b=b'';n={len(self.agent)}\n"
                "while len(b)<n:\n d=os.read(0,n-len(b))\n if not d: sys.exit(1)\n b+=d\n"
                "exec(compile(b,'s4net_agent','exec'))")
        if self.command:
            argv = self.command + ["-c", boot, *args]
        else:
            argv = ["ssh", "-T", "-o", "BatchMode=yes", "-o", "ConnectTimeout=6", "-o", "ServerAliveInterval=3",
                    "-o", "ServerAliveCountMax=3", "-o", "IPQoS=lowdelay", "root@" + self.host,
                    f'exec python3 -u -c "{boot}" ' + " ".join(args)]
        p = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, bufsize=0)
        p.errors = []
        p.reader = threading.Thread(target=lambda: p.errors.extend(p.stderr), daemon=True)
        p.reader.start()
        try:
            send(p, self.agent)
        except OSError:
            pass  # it has ended already: whoever reads from it finds out
        return p


def send(p, data):
    data = memoryview(data)
    while data:
        data = data[p.stdin.write(data):]


def last_line(p):
    """What ssh said before it ended."""
    p.reader.join(1)
    lines = [x.decode(errors="replace").strip() for x in p.errors]
    return next((x for x in reversed(lines) if x), "")


class Midi(threading.Thread):
    """The MIDI connection, kept up while this runs, and shared by every open page. Pages say when a message goes
    out (so a batch keeps its spacing even if the browser slows the page down)."""

    RETRY = 3.0

    def __init__(self, remote, sock):
        super().__init__(daemon=True)
        self.remote, self.sock = remote, sock
        self.pages, self.lock = set(), threading.Lock()
        self.proc, self.state = None, {"state": "connecting"}
        self.queue, self.n, self.due = [], 0, threading.Condition()
        self.again = threading.Event()  # a page has come: reason to take the connection back
        threading.Thread(target=self.sender, daemon=True).start()

    def tell(self, **state):
        if state != self.state:
            print("MIDI:", state.get("text") or state["state"], flush=True)
        self.state = state
        self.each(1, json.dumps(state).encode())

    def each(self, kind, data):
        with self.lock:
            pages = list(self.pages)
        for p in pages:
            p.put(kind, data)

    def add(self, page):
        with self.lock:
            self.pages.add(page)
        self.again.set()
        page.put(1, json.dumps(self.state).encode())

    def remove(self, page):
        with self.lock:
            self.pages.discard(page)

    def run(self):
        while True:
            p = self.remote.start("midi", self.sock)
            parser, up = Parser(), False
            while True:
                data = p.stdout.read(4096)
                if not data:
                    break
                if not up:  # MIDI feedback says hello first
                    up, self.proc = True, p
                    self.tell(state="connected")
                for m in parser.feed(data):
                    self.each(2, m)
            self.proc = None
            p.stdin.close()
            code = p.wait()
            said = {3: "feedback", 4: "ended", 5: "taken"}.get(code, "ssh")
            self.again.clear()
            detail = last_line(p) if said == "ssh" else ""
            self.tell(state="down", why=said, text=" ".join(x for x in (WHY[said], detail) if x))
            time.sleep(self.RETRY)
            if said == "taken":  # not by itself: two computers would go on taking it from each other
                self.again.wait()

    def put(self, delay, msg):
        with self.due:
            # perf_counter: monotonic() stands still for 16 ms at a time on Windows, which put messages out of order
            self.n += 1  # messages due at the same time keep their order
            heapq.heappush(self.queue, (time.perf_counter() + delay, self.n, msg))
            self.due.notify()

    def sender(self):
        while True:
            with self.due:
                while not self.queue or self.queue[0][0] > time.perf_counter():
                    self.due.wait(self.queue[0][0] - time.perf_counter() if self.queue else None)
                out = []
                while self.queue and self.queue[0][0] <= time.perf_counter():
                    out.append(heapq.heappop(self.queue)[2])
            p = self.proc
            if p:
                try:
                    send(p, b"".join(out))
                except (OSError, ValueError):
                    pass  # it is going: run() says so


class Files:
    """The S-4's drive, one request at a time over a connection of its own, so a big file never holds MIDI up."""

    IDLE = 45  # seconds without a request before the connection is ended

    def __init__(self, remote, root):
        self.remote, self.root, self.lock, self.p = remote, root, threading.Lock(), None
        self.used, self.made = 0.0, set()  # made: the folders a page may remove again (a failed export's)
        threading.Thread(target=self.tidy, daemon=True).start()

    def tidy(self):
        while True:
            time.sleep(5)
            with self.lock:
                if self.p and time.perf_counter() - self.used > self.IDLE:
                    self.drop()

    def tell(self, data):
        try:
            send(self.p, data)
        except OSError:
            raise ConnectionError(last_line(self.p) or WHY["ssh"]) from None

    def exact(self, n):
        buf = bytearray()
        while len(buf) < n:
            data = self.p.stdout.read(n - len(buf))
            if not data:
                raise ConnectionError(last_line(self.p) or WHY["ssh"])
            buf += data
        return bytes(buf)

    def drop(self):
        p, self.p = self.p, None
        if p:
            p.kill()
            p.wait()

    def ask(self, req, body=None, out=None):
        """body: a function giving the next n bytes of a write. out(answer) -> a function taking a read's bytes."""
        if req["op"] == "remove" and req["path"] not in self.made:
            return {"ok": False, "error": "NoModificationAllowedError",
                    "text": "s4tools only removes what it has just made"}
        with self.lock:
            if self.p and self.p.poll() is not None:
                self.drop()
            if not self.p:
                self.p = self.remote.start("files", self.root)
            try:
                head = json.dumps(req).encode()
                self.tell(struct.pack(">I", len(head)) + head)
                left = req["size"] if req["op"] == "write" else 0
                while left:
                    data = body(min(CHUNK, left))
                    if not data:
                        raise ConnectionError("the page stopped sending")
                    left -= len(data)
                    self.tell(data)
                a = json.loads(self.exact(struct.unpack(">I", self.exact(4))[0]))
                if a["ok"] and out:
                    take, left = out(a), a["size"]
                    while left:
                        data = self.exact(min(CHUNK, left))
                        left -= len(data)
                        take(data)
                if req["op"] == "mkdir" and a.get("made"):
                    self.made.add(req["path"])
                elif req["op"] == "remove" and a["ok"]:
                    self.made.discard(req["path"])
                self.used = time.perf_counter()
                return a
            except BaseException:
                self.drop()  # half an exchange: start again with a fresh one
                raise


class Page:
    """One browser page's WebSocket. It has a thread of its own to write to it, so one that stops reading (a frozen
    tab) holds nothing else up; it is let go once it is far behind."""

    def __init__(self, sock):
        self.sock, self.out = sock, queue.Queue(20000)
        threading.Thread(target=self.writer, daemon=True).start()

    def writer(self):
        while True:
            data = self.out.get()
            if data is None:
                return
            try:
                self.sock.sendall(data)
            except OSError:
                return  # its reader finds out

    def close(self):
        try:
            self.sock.shutdown(2)  # ends its reader, and a writer that waits
        except OSError:
            pass
        try:
            self.out.put_nowait(None)
        except queue.Full:
            pass

    def put(self, kind, data):
        n = len(data)
        head = bytes([0x80 | kind, n]) if n < 126 else bytes([0x80 | kind, 126]) + struct.pack(">H", n)
        try:
            self.out.put_nowait(head + data)
        except queue.Full:
            self.close()

    def frames(self, f):
        """What the page sends: whole binary messages."""
        def exact(n):
            data = f.read(n)
            if len(data) < n:
                raise EOFError
            return data
        while True:
            a, b = exact(2)
            n = b & 127
            if n == 126:
                n = struct.unpack(">H", exact(2))[0]
            if n == 127 or not b & 128:
                return  # nothing s4tools sends
            mask = exact(4)
            data = bytes(c ^ mask[i & 3] for i, c in enumerate(exact(n)))
            op = a & 15
            if op == 8:
                return
            if op == 9:
                self.put(10, data)
            elif op == 2:
                yield data


class Handler(SimpleHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    midi = files = host = None

    def __init__(self, *a, **kw):
        super().__init__(*a, directory=ROOT, **kw)

    def log_message(self, *a):
        pass

    def end_headers(self):
        self.send_header("Cache-Control", "no-cache")
        super().end_headers()

    def ours(self):
        """Only this page, from this computer: another site's page in the same browser can reach localhost too. The
        Host stops one whose name was pointed at this computer, the Origin and X-S4tools any other."""
        port = self.server.server_address[1]
        hosts = (f"localhost:{port}", f"127.0.0.1:{port}")
        origin = self.headers.get("Origin")
        return self.headers.get("Host") in hosts and (not origin or origin in ["http://" + h for h in hosts])

    def refuse(self, code):
        self.close_connection = True  # a body may be left unread
        self.send_error(code)

    def reply(self, a, code=200):
        body = json.dumps(a).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_HEAD(self):
        self.refuse(405)

    def do_GET(self):
        path = urllib.parse.unquote(self.path.split("?")[0].split("#")[0])
        if not self.ours():
            return self.refuse(403)
        if path == "/net/midi":
            return self.websocket()
        if not SERVED.match(path) or ".." in path:
            return self.refuse(404)
        if path in ("/", "/index.html"):
            with open(os.path.join(ROOT, "index.html"), encoding="utf-8") as f:
                page = f.read()
            # tells js/net.js that the S-4 is reached through here
            host = self.host.replace("&", "&amp;").replace('"', "&quot;")
            body = page.replace("<head>", f'<head>\n  <meta name="s4tools-net" content="{host}">', 1).encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        super().do_GET()

    def do_POST(self):
        """/net/files: X-S4tools holds the request (JSON, percent-encoded); a write's bytes are the body."""
        if not self.ours() or self.path != "/net/files" or not self.headers.get("X-S4tools"):
            return self.refuse(403)
        try:
            req = json.loads(urllib.parse.unquote(self.headers["X-S4tools"]))
            if req["op"] not in ("list", "tree", "stat", "read", "write", "mkdir", "remove") or not isinstance(req["path"], str):
                raise ValueError
            req["size"] = int(self.headers.get("Content-Length") or 0)
        except (ValueError, KeyError, TypeError):
            return self.refuse(400)
        started, unread = False, req["size"]

        def body(n):
            nonlocal unread
            data = self.rfile.read(n)
            unread -= len(data)
            return data

        def out(a):
            nonlocal started
            started = True
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Length", str(a["size"]))
            self.end_headers()
            return self.wfile.write
        try:
            if req["op"] != "write" and req["size"]:
                return self.refuse(400)
            a = self.files.ask(req, body, out if req["op"] == "read" else None)
        except OSError as e:
            self.close_connection = True
            # Closed with some of the file unread, Windows cuts the connection before the page has the answer
            end = time.perf_counter() + 20
            try:
                while unread and time.perf_counter() < end and body(min(CHUNK, unread)):
                    pass
            except OSError:
                return  # the page has gone
            if not started:
                self.reply({"ok": False, "error": "NetworkError", "text": str(e)}, 502)
            return
        if not started:
            self.reply(a)  # "not there" too: the page asks that all the time, and it isn't a failure

    def websocket(self):
        key = self.headers.get("Sec-WebSocket-Key")
        if not key or not self.headers.get("Origin"):
            return self.refuse(400)
        self.close_connection = True
        accept = base64.b64encode(hashlib.sha1((key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()).digest())
        self.send_response(101)
        self.send_header("Upgrade", "websocket")
        self.send_header("Connection", "Upgrade")
        self.send_header("Sec-WebSocket-Accept", accept.decode())
        self.end_headers()
        self.wfile.flush()
        page = Page(self.connection)
        self.midi.add(page)
        try:
            for data in page.frames(self.rfile):
                if len(data) > 4:  # milliseconds from now (a float), then the message
                    ms = struct.unpack("<f", data[:4])[0]
                    self.midi.put(min(max(ms, 0), 60000) / 1000 if ms == ms else 0, data[4:])
        except (OSError, EOFError):
            pass
        finally:
            self.midi.remove(page)
            page.close()


class Server(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 128  # the page asks for all its scripts at once; 5, the default, turned some away
    allow_reuse_address = os.name != "nt"  # on Windows that would share a port another server has

    def handle_error(self, request, client_address):
        if not isinstance(sys.exc_info()[1], OSError):  # a page that was closed
            super().handle_error(request, client_address)


def serve(port, host, remote, sock="/run/s4-midi-bridge.sock", root="/data"):
    midi = Midi(remote, sock)
    handler = type("H", (Handler,), {"midi": midi, "files": Files(remote, root), "host": host})
    server = Server(("127.0.0.1", port), handler)
    midi.start()
    return server


def main():
    a = argparse.ArgumentParser(description="s4tools with the S-4 on the network instead of a USB cable.")
    a.add_argument("host", nargs="?", default="buildroot.local", help="the S-4's address (default: %(default)s)")
    a.add_argument("--port", type=int, default=8765, help="the port on this computer (default: %(default)s)")
    a.add_argument("--no-open", action="store_true", help="don't open the browser")
    o = a.parse_args()
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.:%_-]*", o.host):
        a.error("that isn't an address")
    try:
        server = serve(o.port, o.host, Remote(o.host))
    except OSError as e:
        sys.exit(f"Port {o.port} can't be used ({e.strerror}). Is s4net.py running already? --port picks another.")
    url = f"http://localhost:{o.port}/"
    print(f"s4tools: {url}   S-4: {o.host}   Ctrl+C ends it.", flush=True)
    if not o.no_open:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
