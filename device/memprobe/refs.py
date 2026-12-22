"""Which objects point at each S-4 device object? Device = the object whose type marker sits just before a
run of parameters (the marker offsets come from runs.py)."""
import struct, subprocess, collections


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

# device type marker -> name
DEV = {0x4a7410: "DISC", 0x8ca908: "TAPE", 0x8c9060: "POLY", 0x8c7ef8: "MOSAIC", 0x8c9c28: "RING",
       0x8c5d60: "DEFORM", 0x8cbb68: "VAST", 0x8cafa0: "SENDS"}


def regions(anon_only=True):
    for f in maps:
        if not f[1].startswith("rw"):
            continue
        if len(f) > 5 and f[5] not in ("[heap]",):
            continue
        a, b = [int(x, 16) for x in f[0].split("-")]
        yield a, b


def chunks():
    for a, b in regions():
        for off in range(a, b, 4 << 20):
            try:
                m.seek(off)
                yield off, m.read(min(4 << 20, b - off))
            except OSError:
                continue


# 1. device objects: every 8-aligned qword equal to a device marker
pats = {struct.pack("<Q", s4 + k): v for k, v in DEV.items()}
devs = []
for off, buf in chunks():
    for pat, name in pats.items():
        i = buf.find(pat)
        while i != -1:
            if i % 8 == 0:
                devs.append((off + i, name))
            i = buf.find(pat, i + 1)
print(len(devs), "device objects:", collections.Counter(n for _, n in devs))

# 2. who points at each device object (or just inside it, within 64 bytes)
targets = {}
for d, name in devs:
    targets[struct.pack("<Q", d)] = (d, name)
refs = collections.defaultdict(list)
for off, buf in chunks():
    for pat, (d, name) in targets.items():
        i = buf.find(pat)
        while i != -1:
            if i % 8 == 0:
                refs[d].append(off + i)
            i = buf.find(pat, i + 1)
for d, name in sorted(devs, key=lambda x: (x[1], x[0])):
    print(name, hex(d), "<-", " ".join(hex(r) for r in refs[d][:6]))
