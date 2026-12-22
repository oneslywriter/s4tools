#!/usr/bin/env python3
"""Log what happens to files under some folders (inotify through ctypes; the S-4 has Python 3.13 but no
compiler and no inotify tools).

    python3 watch.py [-o LOG] DIR [DIR ...]

Each line: seconds since start, the event, the path. Folders created later are watched too. Opening a
folder is logged (OPEN-DIR), so a line like "OPEN-DIR /data/PROJECTS" shows when the S-4 app reads its
project list. File reads show as OPEN and CLOSE, writes as WRITE (once, on close). Stops on Ctrl+C or
SIGTERM. It only reads, it changes nothing.
"""
import ctypes
import os
import select
import signal
import struct
import sys
import time

IN_MODIFY, IN_ATTRIB, IN_CLOSE_WRITE, IN_CLOSE_NOWRITE = 0x2, 0x4, 0x8, 0x10
IN_OPEN, IN_MOVED_FROM, IN_MOVED_TO, IN_CREATE = 0x20, 0x40, 0x80, 0x100
IN_DELETE, IN_DELETE_SELF, IN_MOVE_SELF, IN_UNMOUNT = 0x200, 0x400, 0x800, 0x2000
IN_Q_OVERFLOW, IN_IGNORED, IN_ISDIR = 0x4000, 0x8000, 0x40000000
MASK = (IN_CLOSE_WRITE | IN_CLOSE_NOWRITE | IN_OPEN | IN_MOVED_FROM | IN_MOVED_TO | IN_CREATE | IN_DELETE
        | IN_DELETE_SELF | IN_MOVE_SELF | IN_UNMOUNT | IN_ATTRIB)
NAMES = [(IN_CREATE, 'CREATE'), (IN_DELETE, 'DELETE'), (IN_MOVED_FROM, 'MOVED-FROM'), (IN_MOVED_TO, 'MOVED-TO'),
         (IN_CLOSE_WRITE, 'WRITE'), (IN_OPEN, 'OPEN'), (IN_CLOSE_NOWRITE, 'CLOSE'), (IN_ATTRIB, 'ATTRIB'),
         (IN_DELETE_SELF, 'DELETE-SELF'), (IN_MOVE_SELF, 'MOVE-SELF'), (IN_UNMOUNT, 'UNMOUNT'),
         (IN_Q_OVERFLOW, 'OVERFLOW'), (IN_IGNORED, 'IGNORED')]
HEAD = struct.Struct('iIII')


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


def main(argv):
    cap_memory(128)
    out = sys.stdout
    if len(argv) > 2 and argv[1] == '-o':
        out = open(argv[2], 'a', buffering=1)
        argv = argv[2:]
    roots = argv[1:]
    if not roots:
        print(__doc__.strip(), file=sys.stderr)
        return 2

    libc = ctypes.CDLL('libc.so.6', use_errno=True)
    fd = libc.inotify_init1(os.O_CLOEXEC)
    if fd < 0:
        raise OSError(ctypes.get_errno(), 'inotify_init1')
    wds = {}  # watch descriptor -> folder
    t0 = time.monotonic()

    def log(what, path):
        out.write(f'{time.monotonic() - t0:9.3f}  {what:<12} {path}\n')

    def watch(folder):
        wd = libc.inotify_add_watch(fd, folder.encode(), MASK)
        if wd < 0:
            log('NO-WATCH', f'{folder} ({os.strerror(ctypes.get_errno())})')
            return
        wds[wd] = folder

    def watch_tree(top):
        watch(top)
        for here, dirs, _ in os.walk(top):
            for d in dirs:
                watch(os.path.join(here, d))

    for r in roots:
        watch_tree(os.path.abspath(r))
    while select.select([fd], [], [], 0.2)[0]:  # our own walk through the folders, not the app's
        os.read(fd, 65536)
    log('WATCHING', f'{len(wds)} folders')

    stop = []
    signal.signal(signal.SIGTERM, lambda *_: stop.append(1))
    try:
        while not stop:
            if not select.select([fd], [], [], 0.5)[0]:
                continue
            buf = os.read(fd, 65536)
            i = 0
            while i < len(buf):
                wd, mask, cookie, n = HEAD.unpack_from(buf, i)
                name = buf[i + HEAD.size:i + HEAD.size + n].split(b'\0', 1)[0].decode(errors='replace')
                i += HEAD.size + n
                folder = wds.get(wd, '?')
                path = os.path.join(folder, name) if name else folder
                what = '+'.join(label for bit, label in NAMES if mask & bit) or hex(mask)
                if mask & IN_ISDIR:
                    what += '-DIR'
                if mask & (IN_MOVED_FROM | IN_MOVED_TO):
                    what += f' #{cookie}'
                log(what, path)
                if mask & IN_ISDIR and mask & (IN_CREATE | IN_MOVED_TO):
                    watch_tree(path)
                if mask & IN_IGNORED:
                    wds.pop(wd, None)
    except KeyboardInterrupt:
        pass
    log('STOPPED', '')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
