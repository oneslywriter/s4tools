"""s4mem: reads the S-4 app's parameter values straight from its memory (read-only, /proc/<pid>/mem).

The S-4 app sends no MIDI when its own knobs turn. Its parameters are objects in its heap, though, and each
carries its project.json key and its current value. This module finds them after the app starts and reads
them; the bridge turns changes into CCs. Layout found on S-4 OS 2.2.0 (docs/S4-DEVICE-MAP.md §9):

  parameter object: type pointer S4+0x8b5408 at +0 (DISC SPEED / TEMPO: 0x8c6170; DISC START / LENGTH and TAPE
                    LENGTH: 0x8cc368), value float32 at +0x140, key std::string at +0x148, and at +0x198 a pointer
                    to the parameter's modes, each starting with the lowest and the highest value it can have now;
                    the mode it is in is a uint32 at +0x188
  device object:    a type pointer per device type, with its parameters inline after it (DISC's type pointer
                    comes after SPEED, TEMPO, START and LENGTH)
  track:            heap objects come in track order, ending with the track's SENDS device; devices in their
                    own memory mappings are found through the pointer to them that sits in their track's part
                    of the heap (the DISCs have no pointer of their own, only ones near them: that gave each its
                    right track in every run of the app it was tried in, 2026-12-26)
  material slot:    an object per track, in its track's part of the heap: type pointers S4+0x8b5b80 at +0 and
                    0x8b5b00 at +0x30, and at +0x28 a 32-bit word, the loaded material (project.json
                    track.material.selected: 0 DISC, 1 TAPE, 2 POLY, 3 USER, 4 BYPASS). It stays where it is while
                    the app runs. The open project's own copy of the word, which was read up to 1.3.0, moves with
                    project loads, and the one of the type menu (S4+0x8b7b60) runs ahead while the menu is open

Another OS version may move all of this; locate() then finds too few parameters and reports it.

Finding them reads about 1 GB, 6 s of work for one CPU. MIDI feedback does it with look(), in a process of its own.
"""
import bisect
import collections
import json
import os
import struct
import subprocess
import sys
import threading

APP = os.environ.get("S4MB_APP") or "/usr/bin/S4"  # another program file for tests
PARAM_VT = 0x8b5408
PARAM_VTS = (0x8b5408, 0x8c6170, 0x8cc368)  # the parameter classes: plain, rate/time, start/length
VALUE_OFF = 0x140
KEY_OFF = 0x148
DEVICES = {0x4a7410: "disc", 0x8ca908: "tape", 0x8c9060: "poly", 0x8c7ef8: "mosaic", 0x8c9c28: "ring",
           0x8c5d60: "deform", 0x8cbb68: "vast", 0x8cafa0: "sends"}
MIXER_KEYS = {f"{k}{t}" for k in ("level", "cutoff", "pan") for t in (1, 2, 3, 4)} | {"compress_amount", "main"}
RANGE_OFF = 0x198
MODE_OFF, MODE_SIZE, STEP_OFF = 0x188, 200, 0xc  # the mode a parameter is in; a mode's size, and its step in there
GRIDS = [0] + [2.0 ** (5 - i) for i in range(10)]  # START / LENGTH's modes: FREE (seconds), then 8/1 to 1/64 in beats
SLOT_VT, SLOT_VT2, SLOT_VT2_OFF, LOADED_OFF = 0x8b5b80, 0x8b5b00, 0x30, 0x28  # a track's material slot
MATERIALS = {0: "disc", 1: "tape", 2: "poly", 3: "user", 4: "bypass"}  # track.material.selected (3: a plugin)
MAX_OWNER_GAP = 0x4000  # a device's parameters follow its type pointer within this many bytes
MIN_PARAMS = 500        # fewer than this: the layout doesn't match (another OS version?)
CHUNK = 1 << 20


class Param:
    __slots__ = ("addr", "key", "device", "track", "value", "vt")

    def __init__(self, addr, key, device, track, value, vt=b""):
        self.addr, self.key, self.device, self.track, self.value = addr, key, device, track, value
        self.vt = vt  # the 8 bytes at addr: the object's type pointer, to check later that it's still there

    @property
    def value_addr(self):
        return self.addr + VALUE_OFF

    def __repr__(self):
        return f"Param(T{self.track} {self.device}.{self.key} = {self.value:.5g} @ {self.addr:#x})"


def app_pid(log=lambda *a: None):
    """The S-4 app's pid, or None. The oldest process called S4: a child the app has just forked has the name too,
    until it runs another program."""
    try:
        out = subprocess.run(["pidof", "S4"], capture_output=True, text=True, timeout=2).stdout.split()
    except (OSError, subprocess.SubprocessError):
        return None
    found = []
    for p in filter(str.isdigit, out):
        try:
            s = start_time(int(p))
        except OSError as e:
            log(f"pid {p}: {e}")
            continue
        if s is not None:
            found.append((s, int(p)))
    return min(found)[1] if found else None


def start_time(pid):
    """When process pid started (field 22 of /proc/<pid>/stat, in clock ticks since boot), or None once it has
    exited. A process that gets the pid later has another start time. Not the name: `pidof S4` also matches the
    program's file name, and a program can rename its main thread. Raises OSError when it can't tell (out of file
    descriptors or memory, say): only a missing pid, a zombie or a process without memory counts as exited."""
    try:
        with open(f"/proc/{pid}/stat", "rb") as f:
            stat = f.read()
    except (FileNotFoundError, ProcessLookupError):  # ESRCH: it exited while being read
        return None
    try:
        fields = stat[stat.rindex(b")") + 2:].split()  # from field 3 on: the name before it can hold anything
        state, start, size = fields[0], int(fields[19]), int(fields[20])
    except (ValueError, IndexError):
        raise OSError(f"/proc/{pid}/stat: can't read {stat[:80]!r}") from None
    # Z, X: exited, not yet reaped. No memory (field 23): exiting, which takes an app of the S-4's size a while
    return None if state in (b"Z", b"X") or not size else start


class Memory:
    """The S-4 app's memory, read-only."""

    def __init__(self, pid):
        self.pid = pid
        self.maps = []
        for line in open(f"/proc/{pid}/maps"):
            f = line.split()
            a, b = (int(x, 16) for x in f[0].split("-"))
            self.maps.append((a, b, f[1], f[5] if len(f) > 5 else ""))
        self.base = min(a for a, b, perm, path in self.maps if path == APP)
        self.fd = os.open(f"/proc/{pid}/mem", os.O_RDONLY)

    def close(self):
        os.close(self.fd)

    def read(self, addr, n):
        buf = os.pread(self.fd, n, addr)
        if n and not buf:  # nothing at all once the app has exited (an unmapped address raises EIO instead)
            raise ProcessLookupError(f"the app (pid {self.pid}) has exited")
        return buf

    def anon_rw(self):
        """Writable memory that isn't a file or device mapping: the heap and anonymous mappings."""
        for a, b, perm, path in self.maps:
            if perm.startswith("rw") and path in ("", "[heap]"):
                yield a, b, path

    def heap(self):
        return [(a, b) for a, b, path in self.anon_rw() if path == "[heap]"]

    def mapping_of(self, addr):
        for a, b, perm, path in self.maps:
            if a <= addr < b:
                return a, b
        return None

    def scan(self, patterns, regions=None):
        """Every 8-aligned address holding one of `patterns` (bytes -> tag): [(addr, tag)]."""
        hits = []
        for a, b, *_ in (regions if regions is not None else self.anon_rw()):
            for off in range(a, b, CHUNK):
                try:
                    buf = self.read(off, min(CHUNK, b - off))
                except OSError:
                    continue
                for pat, tag in patterns.items():
                    for i in find_all(buf, pat):
                        if i % 8 == 0:
                            hits.append((off + i, tag))
        return hits

    def std_string(self, addr):
        ptr, n = struct.unpack("<QQ", self.read(addr, 16))
        if not 0 < n < 64:
            return ""
        return self.read(ptr, n).decode("ascii", "replace")


def find_all(buf, pat):
    """Every place of `pat` in `buf`. It looks for `pat` without the zeros at its end, then checks the rest: most of
    the app's memory is zero, where bytes.find is over three times as fast for something that doesn't end in one."""
    cut = pat.rstrip(b"\0")
    i = buf.find(cut)
    while i != -1:
        if buf.startswith(pat, i):
            yield i
        i = buf.find(cut, i + 1)


def find_devices(mem, params):
    """Device type pointers shortly before each run of parameters, in the same memory mapping: [(addr, name)]."""
    marks = {struct.pack("<Q", mem.base + off): name for off, name in DEVICES.items()}
    found = {}
    prev = None
    for a in params:
        if prev is not None and a - prev <= 0x208 * 2:
            prev = a
            continue  # same run
        prev = a
        # and a little after it: DISC's type pointer follows its first parameters. Not outside its mapping: a TAPE or a
        # VAST can sit at the start of one of its own, and a read that begins before it fails
        m = mem.mapping_of(a)
        if m is None:
            continue
        lo = max(a - MAX_OWNER_GAP, m[0])
        try:
            buf = mem.read(lo, min(a + 0x1000, m[1]) - lo)
        except OSError:
            continue
        for pat, name in marks.items():
            i = buf.find(pat)
            while i != -1:
                if (lo + i) % 8 == 0:
                    found[lo + i] = name
                i = buf.find(pat, i + 1)
    return sorted(found.items())


def owners_in_heap(mem, heap, targets):
    """For devices outside the heap: the lowest heap address holding a pointer into each one (into
    [addr - 0x2000, addr + 0x200], which covers its parameter list). {device addr: heap addr}"""
    pats = {}
    for d in targets:
        pats.setdefault(struct.pack("<Q", d)[2:], []).append(d)  # any pointer in the same 64 KiB
    owner, exact = {}, {}
    for lo, hi in heap:
        for off in range(lo, hi, CHUNK):
            try:
                buf = mem.read(off, min(CHUNK, hi - off))
            except OSError:
                continue
            for pat, ds in pats.items():
                for i in find_all(buf, pat):
                    j = i - 2
                    if j >= 0 and (off + j) % 8 == 0:
                        q = struct.unpack_from("<Q", buf, j)[0]
                        for d in ds:
                            if q == d and d not in exact:
                                exact[d] = off + j
                            if d - 0x2000 <= q <= d + 0x200 and d not in owner:
                                owner[d] = off + j
    # a pointer to the device itself says more than one into its range: a neighbouring track can point near it
    owner.update(exact)
    return owner


def owner_device(mem, dev_addrs, a, before=0x1000):
    """The device a parameter at `a` belongs to: the nearest type pointer before it, or, with none in its memory
    mapping within MAX_OWNER_GAP, the first one after it within `before` bytes (DISC). None if neither."""
    m = mem.mapping_of(a)
    same = lambda d: m is not None and m[0] <= d < m[1]  # noqa: E731
    i = bisect.bisect_right(dev_addrs, a) - 1
    if i >= 0 and a - dev_addrs[i] <= MAX_OWNER_GAP and same(dev_addrs[i]):
        return dev_addrs[i]
    if i + 1 < len(dev_addrs) and dev_addrs[i + 1] - a <= before and same(dev_addrs[i + 1]):
        return dev_addrs[i + 1]
    return None


def slot_vt(mem):
    """The 8 bytes a track's material slot starts with, its type pointer."""
    return struct.pack("<Q", mem.base + SLOT_VT)


def find_materials(mem):
    """Where each track's material slot is, track 1 first (for read_material()), or [] unless exactly four are
    found."""
    second = struct.pack("<Q", mem.base + SLOT_VT2)
    hits = []
    for a, _ in mem.scan({slot_vt(mem): None}, mem.heap()):
        try:
            if mem.read(a + SLOT_VT2_OFF, 8) == second:
                hits.append(a)
        except OSError:
            continue
    return sorted(hits) if len(hits) == 4 else []


def read_material(mem, addr):
    """A track's material ("disc", "tape", "poly", "user", "bypass"), or None for a value that isn't one."""
    return MATERIALS.get(struct.unpack("<I", mem.read(addr + LOADED_OFF, 4))[0])


def value_range(mem, addr):
    """The lowest and the highest value the parameter at addr can have now, in its first mode."""
    modes, = struct.unpack("<Q", mem.read(addr + RANGE_OFF, 8))
    return struct.unpack("<ff", mem.read(modes, 8))


def region(mem, addr):
    """DISC's START or LENGTH, or TAPE's LENGTH, at addr: (its mode as an index into GRIDS, the lowest and the highest value it can have
    now). The highest goes by the sample, LENGTH's by what START leaves of it. None when the modes aren't the ones
    known (another OS version)."""
    mode, = struct.unpack("<I", mem.read(addr + MODE_OFF, 4))
    if mode >= len(GRIDS):
        return None
    modes, = struct.unpack("<Q", mem.read(addr + RANGE_OFF, 8))
    lo, hi, _, step = struct.unpack("<4f", mem.read(modes + mode * MODE_SIZE, 16))
    return (mode, lo, hi) if step == GRIDS[mode] and 0 <= lo < 1e5 and 0 <= hi < 1e5 else None


def locate(mem, log=lambda *a: None):
    """All parameters with their track (1-4, 0 = whole project) and device. Returns [Param]."""
    vts = {struct.pack("<Q", mem.base + vt): struct.pack("<Q", mem.base + vt) for vt in PARAM_VTS}
    found = mem.scan(vts)
    vt_of = dict(found)
    params = sorted(vt_of)
    if len(params) < MIN_PARAMS:
        raise RuntimeError(f"found {len(params)} parameters, expected over {MIN_PARAMS}: another S-4 OS version?")
    devices = find_devices(mem, params)

    heap = mem.heap()
    in_heap = lambda a: any(lo <= a < hi for lo, hi in heap)  # noqa: E731
    sends = sorted(a for a, t in devices if t == "sends" and in_heap(a))
    if len(sends) != 4:
        raise RuntimeError(f"found {len(sends)} track send devices in the heap, expected 4")
    track_of_heap_addr = lambda a: min(4, 1 + bisect.bisect_left(sends, a))  # noqa: E731

    # devices outside the heap (in their own mappings): the track whose part of the heap points at them
    outside = [a for a, t in devices if not in_heap(a)]
    owner_track = {d: track_of_heap_addr(r) for d, r in owners_in_heap(mem, heap, outside).items()}
    dev_track = {}
    for a, t in devices:
        dev_track[a] = track_of_heap_addr(a) if in_heap(a) else owner_track.get(a)
        if dev_track[a] is None:
            log(f"no track found for the {t} device at {a:#x}")

    dev_addrs = [a for a, t in devices]
    dev_name = dict(devices)
    out, dev_of = [], {}
    for a in params:
        key = mem.std_string(a + KEY_OFF).replace(" ", "_")
        value = struct.unpack("<f", mem.read(a + VALUE_OFF, 4))[0]
        if key in MIXER_KEYS:
            out.append(Param(a, key, "mixer", 0, value, vt_of[a]))
            continue
        d = owner_device(mem, dev_addrs, a)
        if d is None:
            continue  # modulators, Perform, devices without a known type pointer: not handled yet
        if dev_track.get(d):
            out.append(Param(a, key, dev_name[d], dev_track[d], value, vt_of[a]))
            dev_of[a] = d

    # two devices of one type on one track: a device outside the heap was placed by the wrong pointer (most likely a
    # DISC, placed by a pointer near it). Leave out that type's devices outside the heap, rather than send their
    # values on another track's channel.
    per_track = collections.defaultdict(set)
    for d in dev_of.values():
        per_track[dev_name[d], dev_track[d]].add(d)
    unsure = {t for (t, _), ds in per_track.items() if len(ds) > 1 and not all(in_heap(d) for d in ds)}
    for t in sorted(unsure):
        log(f"two {t} devices on one track; leaving out the {t} devices outside the heap")
    return [p for p in out if not (p.device in unsure and not in_heap(dev_of[p.addr]))]


def end_with(fd):
    """Ends this process once the one that started it has gone, however it went: the other end of the pipe fd closes."""
    def wait():
        while os.read(fd, 1):
            pass
        os._exit(1)
    threading.Thread(target=wait, daemon=True).start()


def report(pid):
    """A look, as look() reads it."""
    said = []
    r = {"log": said}
    try:
        mem = Memory(pid)
        r["params"] = [(p.addr, p.key, p.device, p.track, p.value, struct.unpack("<Q", p.vt)[0])
                       for p in locate(mem, log=lambda *a: said.append(" ".join(map(str, a))))]
        r["materials"] = find_materials(mem)
    except Exception as e:  # noqa: BLE001 - look() raises it again
        r["error"] = str(e) if type(e) is RuntimeError else f"{type(e).__name__} {e}"
    return json.dumps(r)


LOOK = [sys.executable, "-S", os.path.abspath(__file__), "--look"]


def look(pid, log=lambda *a: None):
    """locate() and find_materials() in a process of its own: ([Param], [address]). They keep a CPU busy for seconds,
    and Python's lock (the GIL) with it. In a thread beside the MIDI loop they held MIDI clock up by as much as 0.17 s
    (measured on the S-4 under load), and by 0.37 s once that thread had normal priority. The process ends with the
    one that called this."""
    with subprocess.Popen(LOOK + [str(pid)], stdin=subprocess.PIPE, stdout=subprocess.PIPE) as p:
        out = p.stdout.read()
    try:
        r = json.loads(out)
    except ValueError:
        raise RuntimeError(f"the look ended with {p.returncode} and no result") from None
    for line in r["log"]:
        log(line)
    if "error" in r:
        raise RuntimeError(r["error"])
    return [Param(*a, struct.pack("<Q", vt)) for *a, vt in r["params"]], r["materials"]


if __name__ == "__main__":
    if sys.argv[1:2] == ["--look"]:
        end_with(0)
        print(report(int(sys.argv[2])))
        sys.exit()
    import time

    t0 = time.time()
    mem = Memory(app_pid())
    ps = locate(mem, log=print)
    print(f"{len(ps)} parameters in {time.time() - t0:.1f} s")
    c = collections.Counter((p.track, p.device) for p in ps)
    for k in sorted(c):
        print(f"  T{k[0]} {k[1]:7s} {c[k]}")
    mats = find_materials(mem)
    print("materials:", ", ".join(f"T{t} {read_material(mem, a)} @ {a:#x}" for t, a in enumerate(mats, 1)) or "not found")
    if len(sys.argv) > 1:
        for p in ps:
            if sys.argv[1] in f"{p.device}.{p.key}":
                print(p)
