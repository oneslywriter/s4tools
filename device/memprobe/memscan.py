#!/usr/bin/env python3
"""Read-only memory search in the running S-4 app (Cheat Engine style), plus a CC sender.

  memscan.py cc CH CC VAL          send a CC into the app (through the bridge's USB-side virtual port)
  memscan.py find F                every float32/float64 equal to F in anonymous rw memory -> /tmp/cand.json
                                   (stops at MAX_HITS: search for an odd value, not 0 or 1)
  memscan.py keep F [TOL]          keep the candidates now equal to F (within TOL)
  memscan.py show                  current values of the candidates
"""
import json, os, struct, sys, subprocess

CAND = "/tmp/cand.json"
# A common value (0 matches every zero word) would fill the S-4's RAM with hits. 100000 is about 10 MB.
MAX_HITS = 100000


def pid():
    return int(subprocess.run(["pidof", "S4"], capture_output=True, text=True).stdout.split()[0])


def regions(p):
    for line in open(f"/proc/{p}/maps"):
        f = line.split()
        if not f[1].startswith("rw"):
            continue
        path = f[5] if len(f) > 5 else ""
        if path and path != "[heap]":
            continue  # files, devices, [stack] etc.: skip
        a, b = (int(x, 16) for x in f[0].split("-"))
        yield a, b


def find(val):
    p = pid()
    pats = {"f32": struct.pack("<f", val), "f64": struct.pack("<d", val)}
    hits = []
    with open(f"/proc/{p}/mem", "rb", 0) as m:
        for a, b in regions(p):
            step = 4 << 20
            for off in range(a, b, step):
                n = min(step, b - off)
                try:
                    m.seek(off)
                    buf = m.read(n)
                except OSError:
                    continue
                for kind, pat in pats.items():
                    i = buf.find(pat)
                    while i != -1:
                        if i % 4 == 0:
                            hits.append([off + i, kind])
                            if len(hits) > MAX_HITS:
                                if os.path.exists(CAND):
                                    os.remove(CAND)  # so keep and show can't go on with an earlier search
                                sys.exit(f"more than {MAX_HITS} hits, nothing kept in {CAND}: search for a rarer value")
                        i = buf.find(pat, i + 1)
    json.dump({"pid": p, "c": hits}, open(CAND, "w"))
    print(len(hits), "candidates", {k: sum(1 for h in hits if h[1] == k) for k in pats})


def read_vals(d):
    out = []
    with open(f"/proc/{d['pid']}/mem", "rb", 0) as m:
        for addr, kind in d["c"]:
            try:
                m.seek(addr)
                b = m.read(8 if kind == "f64" else 4)
                out.append(struct.unpack("<d" if kind == "f64" else "<f", b)[0])
            except OSError:
                out.append(None)
    return out


def keep(val, tol):
    d = json.load(open(CAND))
    vals = read_vals(d)
    d["c"] = [c for c, v in zip(d["c"], vals) if v is not None and abs(v - val) <= tol]
    json.dump(d, open(CAND, "w"))
    print(len(d["c"]), "left")
    show(limit=20)


def show(limit=50):
    d = json.load(open(CAND))
    for (addr, kind), v in list(zip(d["c"], read_vals(d)))[:limit]:
        print(hex(addr), kind, v)


def cc(ch, num, val):
    fd = os.open("/dev/snd/midiC4D2", os.O_WRONLY | os.O_NONBLOCK)
    os.write(fd, bytes([0xB0 | (ch - 1), num, val]))
    os.close(fd)


def cap_memory(mb, jack=False):
    """On the S-4 (about 900 MB, no swap), keeps this tool from getting the S-4 app killed: caps its address space at
    MB (plus JACK's shared memory, about 100 MB, if it is a JACK client), so a runaway fails with a MemoryError, and
    makes it the first process the kernel kills if memory runs out anyway (otherwise the app, which has the highest
    oom_score). Programs it starts inherit both. Does nothing on a computer."""
    import glob, os, resource
    if not os.path.exists('/usr/bin/S4'):
        return
    if jack:
        mb += sum(os.path.getsize(p) for p in glob.glob('/dev/shm/jack-*')) >> 20
    soft, hard = resource.getrlimit(resource.RLIMIT_AS)
    lim = min(x for x in (mb << 20, soft, hard) if x != resource.RLIM_INFINITY)
    resource.setrlimit(resource.RLIMIT_AS, (lim, hard))
    with open('/proc/self/oom_score_adj', 'w') as f:
        f.write('1000')


if __name__ == "__main__":
    cap_memory(128)
    c = sys.argv[1]
    if c == "cc":
        cc(*map(int, sys.argv[2:5]))
    elif c == "find":
        find(float(sys.argv[2]))
    elif c == "keep":
        keep(float(sys.argv[2]), float(sys.argv[3]) if len(sys.argv) > 3 else 0.0)
    elif c == "show":
        show()
