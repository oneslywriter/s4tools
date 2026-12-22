"""Find S-4 parameter objects (by type marker), group them into runs, and show what precedes each run."""
import struct, subprocess, collections, sys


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


cap_memory(128)
p = int(subprocess.run(["pidof", "S4"], capture_output=True, text=True).stdout.split()[0])
maps = [l.split() for l in open(f"/proc/{p}/maps")]
s4 = int([f for f in maps if f[-1] == "/usr/bin/S4"][0][0].split("-")[0], 16)
m = open(f"/proc/{p}/mem", "rb", 0)
PARAM_VT = 0x8b5408
VT = struct.pack("<Q", s4 + PARAM_VT)


def heap_regions():
    for f in maps:
        if not f[1].startswith("rw") or (len(f) > 5 and f[5] != "[heap]"):
            continue
        a, b = [int(x, 16) for x in f[0].split("-")]
        yield a, b


objs = []
for a, b in heap_regions():
    for off in range(a, b, 4 << 20):
        try:
            m.seek(off)
            buf = m.read(min(4 << 20, b - off))
        except OSError:
            continue
        i = buf.find(VT)
        while i != -1:
            if i % 8 == 0:
                objs.append(off + i)
            i = buf.find(VT, i + 1)


def sstr(addr):
    m.seek(addr)
    ptr, n = struct.unpack("<QQ", m.read(16))
    if n > 200:
        return "?"
    m.seek(ptr)
    return m.read(n).decode("ascii", "replace")


rows = []
for o in sorted(objs):
    m.seek(o + 320)
    v = struct.unpack("<f", m.read(4))[0]
    rows.append((o, sstr(o + 328), v))

runs, cur = [], [rows[0]]
for r in rows[1:]:
    if r[0] - cur[-1][0] <= 0x208 * 2:
        cur.append(r)
    else:
        runs.append(cur)
        cur = [r]
runs.append(cur)


def s4ptrs_before(addr, span=0x400):
    m.seek(addr - span)
    b = m.read(span)
    out = []
    for i in range(0, span, 8):
        q = struct.unpack_from("<Q", b, i)[0]
        if s4 <= q < s4 + 0x8e9000 and q - s4 not in (PARAM_VT, 0x8b52e8):
            out.append((i - span, q - s4))
    return out


print(len(rows), "params,", len(runs), "runs")
for run in runs:
    pb = s4ptrs_before(run[0][0])
    print(hex(run[0][0]), len(run), ",".join(r[1] for r in run)[:100], "|", " ".join(f"{o}:{v:#x}" for o, v in pb[-2:]))
