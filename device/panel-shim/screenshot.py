"""Take a screenshot of the S-4 app through s4shim and save it as a PNG on this computer (no Pillow needed).

    python screenshot.py OUT.png --host root@S4_IP [--full]

S4_IP is the S-4's address on your network. The shim writes the next frame the app draws to /tmp/s4shim/screen.ppm:
640 x 960, because the app draws the screen turned a quarter. This fetches it over SSH and saves it upright
(960 x 640), at half size unless --full.
"""
import argparse
import struct
import subprocess
import sys
import zlib


def upright(px, w, h, step):
    """Rows of the upright image: upright row R is raw column w-1-R, top to bottom."""
    rows = []
    for r in range(0, w, step):
        x = w - 1 - r
        rows.append(b''.join(px[i:i + 3] for i in range(x * 3, h * w * 3, w * 3 * step)))
    return rows


def png(path, rows):
    w = len(rows[0]) // 3
    raw = b''.join(b'\0' + row for row in rows)

    def chunk(kind, body):
        return struct.pack('>I', len(body)) + kind + body + struct.pack('>I', zlib.crc32(kind + body) & 0xffffffff)
    with open(path, 'wb') as f:
        f.write(b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', w, len(rows), 8, 2, 0, 0, 0))
                + chunk(b'IDAT', zlib.compress(raw, 6)) + chunk(b'IEND', b''))


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('out')
    ap.add_argument('--host', required=True, help="root@ and the S-4's address on your network: root@S4_IP")
    ap.add_argument('--full', action='store_true', help='full size (960 x 640)')
    o = ap.parse_args()
    run = subprocess.run(['ssh', '-o', 'BatchMode=yes', o.host,
                          'cd /tmp/s4shim && python3 s4panel.py shot >/dev/null && cat screen.ppm'],
                         capture_output=True)
    if run.returncode:
        sys.exit(run.stderr.decode(errors='replace').strip() or f'ssh failed ({run.returncode})')
    d = run.stdout
    head = d.split(b'\n', 3)
    if head[0] != b'P6' or len(head) < 4:
        sys.exit('not a screenshot')
    w, h = map(int, head[1].split())
    rows = upright(head[3], w, h, 1 if o.full else 2)
    png(o.out, rows)
    print(f'{o.out}: {len(rows[0]) // 3} x {len(rows)}')


if __name__ == '__main__':
    main()
