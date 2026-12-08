"""Record the S-4 app's screen as video through s4shim, and save it as an animated PNG (no extra software needed).

    python s4video.py OUT.png --host root@S4_IP [--secs 10] [--fps 10] [--full]
    python s4video.py OUT.png --from IN.s4v

S4_IP is the S-4's address on your network. The shim streams the frames the app draws (its "v" command) to the FIFO
/tmp/s4shim/video, read here over SSH. The stream is kept as OUT.s4v, so it can be converted again. The animated PNG
plays in web browsers; it is upright and half size (480 x 320) unless --full (960 x 640). Only the part of each
frame that changed is stored, so a still screen costs almost nothing.
"""
import argparse
import os
import struct
import subprocess
import sys
import threading
import time
import zlib

HEAD = struct.Struct('<4sIIIQI')   # "S4VF", width, height, frame number, microseconds, length


def record(host, path, secs, fps, half):
    """Stream the shim's video to path for secs seconds. Returns the bytes received."""
    ms = int(secs * 1000)
    remote = ('cd /tmp/s4shim && [ -p cmd ] || { echo "no shim running" >&2; exit 1; }; rm -f video; '
              'mkfifo -m 600 video || exit 1; '
              f'(sleep 0.3; echo "v {ms} {fps} {2 if half else 1}" > cmd) & exec cat video')
    proc = subprocess.Popen(['ssh', '-o', 'BatchMode=yes', host, remote], stdout=subprocess.PIPE)
    got = [0]

    def watchdog():
        if not got[0]:
            print('no frames after 5 s: is the shim new enough? (see /tmp/s4shim/shim.log)', file=sys.stderr)
            proc.kill()
    timer = threading.Timer(5, watchdog)
    timer.start()
    try:
        with open(path, 'wb') as f:
            while True:
                b = proc.stdout.read(65536)
                if not b:
                    break
                f.write(b)
                got[0] += len(b)
    except KeyboardInterrupt:
        print('stopped early')
    finally:
        timer.cancel()
        proc.kill()
        proc.wait()
    return got[0]


def frames(path):
    """(microseconds, width, height, RGB with GL's rows, bottom first) for each frame of a .s4v stream."""
    prev = None
    with open(path, 'rb') as f:
        while True:
            h = f.read(HEAD.size)
            if len(h) < HEAD.size:
                return
            magic, w, hh, n, t, size = HEAD.unpack(h)
            if magic != b'S4VF':
                sys.exit(f'{path}: not a video stream (or cut short)')
            data = f.read(size)
            if len(data) < size:
                return   # cut short: the last frame is lost
            delta = zlib.decompress(data)
            cur = delta if prev is None or len(prev) != len(delta) else \
                (int.from_bytes(delta, 'little') ^ int.from_bytes(prev, 'little')).to_bytes(len(delta), 'little')
            prev = cur
            yield t, w, hh, cur


def upright(w, h, rgb, step=1):
    """The frame upright (the app draws the screen turned a quarter): rows of RGB bytes. Upright row r is GL column
    w - 1 - r, and upright column c is GL row h - 1 - c."""
    rows = []
    for r in range(0, w, step):
        x = w - 1 - r
        row = bytearray(3 * len(range(0, h, step)))
        for k in range(3):
            row[k::3] = rgb[3 * x + k::3 * w][::-1][::step]
        rows.append(bytes(row))
    return rows


def chunk(kind, body):
    return struct.pack('>I', len(body)) + kind + body + struct.pack('>I', zlib.crc32(kind + body) & 0xffffffff)


def changed(a, b):
    """The box (top, bottom, left byte, right byte) where row lists a and b differ, or None."""
    rows = [r for r in range(len(a)) if a[r] != b[r]]
    if not rows:
        return None
    lo, hi, n = len(a[0]), 0, len(a[0])
    for r in rows:
        x = int.from_bytes(a[r], 'big') ^ int.from_bytes(b[r], 'big')
        lo = min(lo, n - (x.bit_length() + 7) // 8)
        hi = max(hi, n - 1 - ((x & -x).bit_length() - 1) // 8)
    return rows[0], rows[-1], lo, hi


DEBUG_ROWS = 46   # the app's debug line (fps, xruns, cpu ...) is drawn in rows 22-42 of 640, the header from 48


def apng(src, out, full, debug=False):
    """Write the .s4v stream src as an animated PNG, with the debug line blanked unless debug."""
    pending = []   # [fcTL fields, image data] of frames not yet written; a frame's delay needs the next one's time
    canvas = None
    seq = 0
    count = 0
    first_t = last_t = None
    for t, w, h, rgb in frames(src):
        rows = upright(w, h, rgb, 1 if full or w <= 320 else 2)
        if not debug:
            k = DEBUG_ROWS * len(rows) // 640
            rows[:k] = [bytes(len(rows[0]))] * k
        if canvas is None:
            W, H = len(rows[0]) // 3, len(rows)
            box = (0, H - 1, 0, 3 * W - 1)
            first_t = t
        else:
            box = changed(canvas, rows)
            if box is None:
                continue   # nothing new: the frame before stays up longer
            # whole pixels
            box = (box[0], box[1], box[2] - box[2] % 3, box[3] - box[3] % 3 + 2)
        top, bottom, left, right = box
        data = zlib.compress(b''.join(b'\0' + rows[r][left:right + 1] for r in range(top, bottom + 1)), 6)
        if pending:
            pending[-1][0]['delay'] = t - pending[-1][0]['t']
        pending.append([{'t': t, 'x': left // 3, 'y': top, 'w': (right - left + 1) // 3, 'h': bottom - top + 1},
                        data])
        canvas = rows
        last_t = t
        count += 1
    if not count:
        sys.exit('no frames in the stream')
    pending[-1][0]['delay'] = 100000 if count == 1 else (last_t - first_t) // (count - 1)
    W, H = len(canvas[0]) // 3, len(canvas)
    parts = [b'\x89PNG\r\n\x1a\n', chunk(b'IHDR', struct.pack('>IIBBBBB', W, H, 8, 2, 0, 0, 0)),
             chunk(b'acTL', struct.pack('>II', count, 0))]
    for i, (fc, data) in enumerate(pending):
        ms = max(1, min(65535, round(fc['delay'] / 1000)))
        parts.append(chunk(b'fcTL', struct.pack('>IIIIIHHBB', seq, fc['w'], fc['h'], fc['x'], fc['y'], ms, 1000, 0, 0)))
        seq += 1
        if i == 0:
            parts.append(chunk(b'IDAT', data))
        else:
            parts.append(chunk(b'fdAT', struct.pack('>I', seq) + data))
            seq += 1
    parts.append(chunk(b'IEND', b''))
    with open(out, 'wb') as f:
        f.write(b''.join(parts))
    secs = (last_t - first_t) / 1e6
    print(f'{out}: {count} frames that changed something, {W} x {H}, {secs:.1f} s, '
          f'{os.path.getsize(out) // 1024} KB')


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('out', help='the animated PNG to write')
    ap.add_argument('--secs', type=float, default=10)
    ap.add_argument('--fps', type=int, default=10, help='at most this many frames a second (the app draws about 35)')
    ap.add_argument('--full', action='store_true', help='full size (960 x 640) instead of half')
    ap.add_argument('--from', dest='src', help='convert this .s4v stream instead of recording')
    ap.add_argument('--debug', action='store_true', help="keep the app's debug line (fps, xruns, cpu ...) if it's on")
    ap.add_argument('--host', help="root@ and the S-4's address on your network: root@S4_IP (to record)")
    o = ap.parse_args()
    src = o.src
    if not src:
        if not o.host:
            ap.error("recording needs --host root@S4_IP, with the S-4's address on your network")
        src = os.path.splitext(o.out)[0] + '.s4v'
        t0 = time.time()
        n = record(o.host, src, o.secs, o.fps, not o.full)
        print(f'{src}: {n // 1024} KB in {time.time() - t0:.1f} s')
        if not n:
            sys.exit(1)
    apng(src, o.out, o.full, o.debug)


if __name__ == '__main__':
    main()
