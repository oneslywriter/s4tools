"""s4mem: reads the S-4 app's parameter values straight from its memory (read-only, /proc/<pid>/mem).

The S-4 app sends no MIDI when its own knobs turn. Its parameters are objects in its heap, though, and each
carries its project.json key and its current value. This module finds them after the app starts and reads
them; the bridge turns changes into CCs. Layout found on S-4 OS 2.2.0 (docs/S4-DEVICE-MAP.md §9):

  parameter object: type pointer S4+0x8b5408 at +0 (DISC SPEED / TEMPO: 0x8c6170; DISC START / LENGTH and TAPE
                    LENGTH: 0x8cc368), value float32 at +0x140, key std::string at +0x148
  device object:    a type pointer per device type, with its parameters inline after it (DISC's type pointer
                    comes after SPEED, TEMPO, START and LENGTH)
  track:            heap objects come in track order, ending with the track's SENDS device; devices in their
                    own memory mappings are found through the pointer to them that sits in their track's part
                    of the heap (the DISCs have no pointer of their own, only ones near them: their tracks
                    haven't been checked against the S-4)
  material choice:  per track a 32-bit word (project.json track.material.selected: 0 DISC, 1 TAPE, 2 POLY,
                    4 BYPASS; 3 USER is the project format's number, not yet seen in memory), then 1, 8 zero
                    bytes and the std::string "octaves"; the four are 0x3F00 apart in the heap, track 1 first

Another OS version may move all of this; locate() then finds too few parameters and reports it.
"""
import bisect
import collections
import os
import struct
import subprocess

PARAM_VT = 0x8b5408
PARAM_VTS = (0x8b5408, 0x8c6170, 0x8cc368)  # the parameter classes: plain, rate/time, start/length
VALUE_OFF = 0x140
KEY_OFF = 0x148
DEVICES = {0x4a7410: "disc", 0x8ca908: "tape", 0x8c9060: "poly", 0x8c7ef8: "mosaic", 0x8c9c28: "ring",
           0x8c5d60: "deform", 0x8cbb68: "vast", 0x8cafa0: "sends"}
MIXER_KEYS = {f"{k}{t}" for k in ("level", "cutoff", "pan") for t in (1, 2, 3, 4)} | {"compress_amount", "main"}
MATERIALS = {0: "disc", 1: "tape", 2: "poly", 3: "user", 4: "bypass"}  # track.material.selected (3: a plugin)
MAX_OWNER_GAP = 0x4000  # a device's parameters follow its type pointer within this many bytes
MIN_PARAMS = 500        # fewer than this: the layout doesn't match (another OS version?)
CHUNK = 4 << 20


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


def app_pid():
    out = subprocess.run(["pidof", "S4"], capture_output=True, text=True).stdout.split()
    return int(out[0]) if out else None


class Memory:
    """The S-4 app's memory, read-only."""

    def __init__(self, pid):
        self.pid = pid
        self.maps = []
        for line in open(f"/proc/{pid}/maps"):
            f = line.split()
            a, b = (int(x, 16) for x in f[0].split("-"))
            self.maps.append((a, b, f[1], f[5] if len(f) > 5 else ""))
        self.base = min(a for a, b, perm, path in self.maps if path == "/usr/bin/S4")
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
                    i = buf.find(pat)
                    while i != -1:
                        if i % 8 == 0:
                            hits.append((off + i, tag))
                        i = buf.find(pat, i + 1)
        return hits

    def std_string(self, addr):
        ptr, n = struct.unpack("<QQ", self.read(addr, 16))
        if not 0 < n < 64:
            return ""
        return self.read(ptr, n).decode("ascii", "replace")


def find_devices(mem, params):
    """Device type pointers shortly before each run of parameters: [(addr, name)]."""
    marks = {struct.pack("<Q", mem.base + off): name for off, name in DEVICES.items()}
    found = {}
    prev = None
    for a in params:
        if prev is not None and a - prev <= 0x208 * 2:
            prev = a
            continue  # same run
        prev = a
        lo = a - MAX_OWNER_GAP  # and a little after it: DISC's type pointer follows its first parameters
        try:
            buf = mem.read(lo, MAX_OWNER_GAP + 0x1000)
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
                i = buf.find(pat)
                while i != -1:
                    j = i - 2
                    if j >= 0 and (off + j) % 8 == 0:
                        q = struct.unpack_from("<Q", buf, j)[0]
                        for d in ds:
                            if q == d and d not in exact:
                                exact[d] = off + j
                            if d - 0x2000 <= q <= d + 0x200 and d not in owner:
                                owner[d] = off + j
                    i = buf.find(pat, i + 1)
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


def find_materials(mem):
    """Where each track's material choice is, track 1 first (read it as a little-endian uint32 and look it up in
    MATERIALS), or [] unless exactly four are found."""
    tag = b"octaves\x00"
    hits = []
    for lo, hi in mem.heap():
        for off in range(lo, hi, CHUNK):
            try:
                buf = mem.read(off, min(CHUNK + 0x28, hi - off))  # a little overlap: a match across the edge
            except OSError:
                continue
            i = buf.find(tag, 0x20)
            while i != -1 and i - 0x20 < CHUNK:
                a = off + i - 0x20
                v, one, zero, ptr, n = struct.unpack_from("<IIQQQ", buf, i - 0x20)
                if v in MATERIALS and one == 1 and zero == 0 and ptr == a + 0x20 and n == 7:
                    hits.append(a)
                i = buf.find(tag, i + 1)
    return sorted(hits) if len(hits) == 4 else []


def read_material(mem, addr):
    """A track's material ("disc", "tape", "poly", "user", "bypass"), or None for a value that isn't one."""
    return MATERIALS.get(struct.unpack("<I", mem.read(addr, 4))[0])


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


if __name__ == "__main__":
    import sys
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
