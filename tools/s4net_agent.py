"""The S-4's end of tools/s4net.py. s4net.py sends this file through SSH and runs it there: nothing is installed, and it
ends with the connection. Python's standard library only.

  midi <socket>   passes bytes between stdin / stdout and MIDI feedback's socket (device/midi-bridge, 1.4.0 and later)
  files <root>    lists, reads and writes files under <root> (/data, what USB storage mode shows)

files: a request is a 4-byte length (big-endian) and that much JSON, {op, path, ...}; a "write" is followed by `size`
bytes. The answer is the same: {ok, ...}, followed by `size` bytes for a "read".

Writing is limited to PROJECTS, PLUGINS, SAMPLES and the experimental-mode file. A file is written beside its place and
moved over the old one when it is whole: the S-4 app keeps a plugin's compiled part mapped, and one rewritten in place
has crashed it. With "new", a write never takes the place of a file. s4net.py lets a page remove only folders that it
has made.

No file is ever open while this waits for the network: USB storage mode unmounts the drive without checking that it
worked, and hands it to the computer either way. A connection that goes quiet in the middle of a file is given up.
"""
import errno
import glob
import json
import os
import re
import select
import shutil
import socket
import stat
import struct
import sys
import time

CHUNK = 128 * 1024
BLOCK = 1024 * 1024  # of a file, in memory, between two goes at the drive
STALL = 20           # seconds without a byte in the middle of a request or an answer
IDLE = 90            # seconds without a request: s4net.py ends this itself after less, unless the network went
KEEP_FREE = 20 * 1024 * 1024  # bytes left free on the drive: the S-4 app saves there too
WRITABLE = ("PROJECTS", "PLUGINS", "SAMPLES")
EXPERIMENTAL = "__torso_experimental_mode__"
LUN = "/sys/kernel/config/usb_gadget/*/functions/mass_storage.*/lun.*/file"  # what the computer has in storage mode


def wait(fd, writing=False, limit=STALL):
    if sys.platform != "win32" and not any(select.select([] if writing else [fd], [fd] if writing else [], [], limit)):
        raise EOFError


def read_exact(fd, n, limit=STALL):
    buf = bytearray()
    while len(buf) < n:
        wait(fd, limit=limit)
        data = os.read(fd, min(CHUNK, n - len(buf)))
        if not data:
            raise EOFError
        buf += data
    return bytes(buf)


def write_all(fd, data):
    data = memoryview(data)
    while data:
        wait(fd, writing=True)
        data = data[os.write(fd, data[:4096]):]  # a pipe that select() calls ready takes this much without waiting


class Refused(Exception):
    """kind: the DOMException name js/net.js raises for it."""

    def __init__(self, kind, text):
        super().__init__(text)
        self.kind = kind


class Files:
    def __init__(self, root, fin=0, fout=1):
        self.root, self.fin, self.fout, self.parts = root, fin, fout, 0

    def full(self, path, write=False):
        parts = path.split("/") if path else []
        if any(p in ("", ".", "..") or "\\" in p or "\0" in p for p in parts):
            raise Refused("TypeError", "not a path on the S-4's drive")
        if write and not (parts and (parts[0] in WRITABLE or parts == [EXPERIMENTAL])):
            raise Refused("NoModificationAllowedError", "s4tools doesn't write there")
        return os.path.join(self.root, *parts)

    def there(self):
        # in USB storage mode the drive isn't mounted: /data is then an empty folder of the system's own
        # (and still mounted if that unmount failed, with the computer writing to it all the same)
        if self.root == "/data" and (not os.path.ismount(self.root) or self.lent()):
            raise Refused("InvalidStateError", "the S-4 is in USB storage mode")

    @staticmethod
    def lent():
        for name in glob.glob(LUN):
            try:
                with open(name) as f:
                    if f.read().strip():
                        return True
            except OSError:
                pass
        return False

    @staticmethod
    def about(path, name):
        st = os.stat(path)
        kind = "directory" if os.path.isdir(path) else "file"
        return {"name": name, "kind": kind, "size": st.st_size, "mtime": int(st.st_mtime * 1000)}

    def op_list(self, req):
        """With "deep", a folder also has what is in it: files, bytes and missed (names the S-4 can't read)."""
        d = self.full(req["path"])
        self.clear(d)  # before the free space is read
        out, missed = [], 0
        for name in sorted(os.listdir(d)):
            path = os.path.join(d, name)
            try:
                a = self.about(path, name)
                if req.get("deep") and a["kind"] == "directory" and not name.startswith("."):
                    t = self.tree(path)
                    a.update(files=len(t["files"]), bytes=sum(f["size"] for f in t["files"]), missed=t["missed"])
                out.append(a)
            except OSError:
                missed += 1  # gone since, or a name the S-4 can't read
        return {"entries": out, "missed": missed, "free": max(0, shutil.disk_usage(d).free - KEEP_FREE)}

    def op_tree(self, req):
        return self.tree(self.full(req["path"]))

    def tree(self, top):
        """Every file and folder under top, by its path from there. Names with a dot in front are the system's."""
        files, dirs, missed, todo = [], [], 0, [""]
        while todo:
            self.there()
            time.sleep(0.001)  # no folder open for a moment, should storage mode want the drive
            at = todo.pop()
            try:
                names = sorted(os.listdir(os.path.join(top, at)))
            except OSError:
                if not at:
                    raise
                missed += 1
                continue
            for name in names:
                if name.startswith("."):
                    continue
                path = at + "/" + name if at else name
                try:
                    st = os.stat(os.path.join(top, path))
                except OSError:
                    missed += 1
                    continue
                if stat.S_ISDIR(st.st_mode):
                    dirs.append(path)
                    todo.append(path)
                else:
                    files.append({"path": path, "size": st.st_size})
        return {"files": files, "dirs": dirs, "missed": missed}

    def op_stat(self, req):
        return self.about(self.full(req["path"]), req["path"].split("/")[-1])

    def op_mkdir(self, req):
        d = self.full(req["path"], write=True)
        try:
            os.mkdir(d)
        except FileExistsError:
            if not os.path.isdir(d):
                raise
            return {"made": False}
        return {"made": True}

    def op_remove(self, req):
        d = self.full(req["path"], write=True)
        if "/" not in req["path"]:
            raise Refused("NoModificationAllowedError", "s4tools doesn't remove that")
        shutil.rmtree(d)
        return {}

    @staticmethod
    def clear(folder):
        """Takes away the unfinished files of connections that ended too suddenly."""
        for name in os.listdir(folder):
            m = re.fullmatch(r"\.s4net-(\d+)-\d+\.part", name)
            if m and sys.platform != "win32" and not os.path.exists("/proc/" + m.group(1)):
                try:
                    os.unlink(os.path.join(folder, name))
                except OSError:
                    pass

    def part(self, folder):
        """A name of its own for a file on its way."""
        self.parts += 1
        return os.path.join(folder, f".s4net-{os.getpid()}-{self.parts}.part")

    @staticmethod
    def still_new(req, path):
        if req.get("new") and os.path.lexists(path):
            raise Refused("InvalidModificationError", "the S-4 already has a file with that name")

    def op_write(self, req):
        left = req["size"]
        tmp = None
        try:
            path = self.full(req["path"], write=True)
            self.there()
            if os.path.isdir(path):
                raise Refused("TypeMismatchError", "a folder has that name")
            self.still_new(req, path)
            folder = os.path.dirname(path)
            self.clear(folder)
            if shutil.disk_usage(folder).free - left < KEEP_FREE:
                raise Refused("QuotaExceededError", "the S-4's drive is full")
            part = self.part(folder)
            with open(part, "xb"):
                tmp = part
            while left:
                data = read_exact(self.fin, min(BLOCK, left))
                left -= len(data)
                self.there()  # storage mode may have begun meanwhile
                with open(part, "r+b") as f:  # not "ab": that would make a new file if this one were gone
                    f.seek(0, 2)
                    f.write(data)
            self.there()
            with open(part, "r+b") as f:
                os.fsync(f.fileno())
            self.still_new(req, path)
            os.replace(tmp, path)
            tmp = None
            return {}
        finally:
            if tmp:
                try:
                    os.unlink(tmp)
                except OSError:
                    pass
            while left:  # refused or failed: the rest of the file still comes
                left -= len(read_exact(self.fin, min(CHUNK, left)))

    def answer(self, a):
        body = json.dumps(a).encode()
        write_all(self.fout, struct.pack(">I", len(body)) + body)

    def read(self, req):
        path = self.full(req["path"])
        with open(path, "rb") as f:
            size = os.fstat(f.fileno()).st_size
        at = min(req.get("start", 0), size)
        left = max(0, min(req.get("end", size), size) - at)
        self.answer({"ok": True, "size": left})
        while left:
            try:
                with open(path, "rb") as f:
                    f.seek(at)
                    data = f.read(min(BLOCK, left))
            except OSError:
                data = b""
            if not data:
                raise EOFError  # it got shorter, or went: only ending the connection can say so now
            at += len(data)
            left -= len(data)
            write_all(self.fout, data)

    def serve(self):
        while True:
            try:
                n = struct.unpack(">I", read_exact(self.fin, 4, IDLE))[0]
                req = json.loads(read_exact(self.fin, n))
            except EOFError:
                return
            try:
                if req["op"] == "write":
                    a = self.op_write(req)  # checks the drive itself, once it can take the bytes that follow
                else:
                    self.there()
                    if req["op"] == "read":
                        self.read(req)
                        continue
                    a = getattr(self, "op_" + req["op"])(req)
                    if req["op"] in ("list", "tree"):
                        self.there()  # or what went missing meanwhile would look like names it can't read
                self.answer(dict(a, ok=True))
            except Refused as e:
                self.answer({"ok": False, "error": e.kind, "text": str(e)})
            except (FileNotFoundError, NotADirectoryError) as e:
                self.answer({"ok": False, "error": "NotFoundError", "text": e.strerror})
            except IsADirectoryError as e:
                self.answer({"ok": False, "error": "TypeMismatchError", "text": e.strerror})
            except UnicodeEncodeError:
                self.answer({"ok": False, "error": "TypeError", "text": "the S-4 can't store that name"})
            except OSError as e:
                if e.errno == errno.EINVAL and req["op"] in ("write", "mkdir"):  # the drive's answer to an accented letter
                    self.answer({"ok": False, "error": "TypeError", "text": "the S-4 can't store that name"})
                else:
                    self.answer({"ok": False, "error": "NotReadableError", "text": e.strerror or str(e)})


def midi(path):
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        s.connect(path)
    except OSError:
        sys.exit(3)  # s4net.py: MIDI feedback isn't there, or is older than 1.4.0
    taken = False
    while True:
        for f in select.select([0, s], [], [])[0]:
            data = os.read(0, 4096) if f == 0 else s.recv(4096)
            if not data:
                # s4net.py went, another computer took over (the service's last byte is 0xFF), or the service ended
                sys.exit(0 if f == 0 else 5 if taken else 4)
            if f == 0:
                s.sendall(data)
            else:
                taken = data[-1] == 0xFF
                write_all(1, data)


def careful():
    """The S-4 has 907 MB and no swap, and its audio comes first."""
    try:
        import resource
        resource.setrlimit(resource.RLIMIT_AS, (128 << 20, 128 << 20))
        with open("/proc/self/oom_score_adj", "w") as f:
            f.write("1000")
    except (ImportError, OSError, ValueError):
        pass


if __name__ == "__main__":
    careful()
    if sys.argv[1] == "midi":
        midi(sys.argv[2])
    else:
        if hasattr(os, "nice"):
            os.nice(10)
        if sys.platform == "win32":  # the tests
            import msvcrt
            msvcrt.setmode(0, os.O_BINARY)
            msvcrt.setmode(1, os.O_BINARY)
        try:
            Files(sys.argv[2]).serve()
        except EOFError:
            sys.exit(1)  # it stalled, or the page's file ended early
