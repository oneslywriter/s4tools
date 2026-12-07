"""Read the names in the S-4 app's browser lists from a screenshot, by matching glyph templates.

The lists use a fixed-width font: on the upright full-size screen (960 x 640), character j of row k sits at
x = 54 + 18 j (fitted: whole pixels), in a row 40 pixels high whose top is at y = 99 + 42.78 k. The highlighted
row is drawn dark on light, so it is turned over before matching. glyphs.json holds one template per character
(4-bit grey, 18 x 34 pixels), learned from screenshots of lists whose names are known:

    python glyphs.py learn glyphs.json SHOT.ppm FIRST NAMES.txt [SHOT.ppm FIRST NAMES.txt ...]
    python glyphs.py read glyphs.json SHOT.ppm [ROW ...]

FIRST is the list item shown in row 0 of that screenshot, NAMES.txt the list (one name per line, in the browser's
order). Reading uses the same code on the S-4 (s4panel.py) and on a computer.
"""
import json
import os
import sys

X0, PITCH, CW = 54, 18, 18          # first character's left edge, character pitch, cell width
Y0, ROW_H, BAND = 99, 42.78, (4, 38)  # first row's top, row pitch, the rows of a cell that hold ink (from the top)
MAXCH = 27                            # characters that fit before the scroll bar
HERE = os.path.dirname(os.path.abspath(__file__))


def load_ppm(path):
    d = open(path, 'rb').read()
    head = d.split(b'\n', 3)
    w, h = map(int, head[1].split())
    return w, h, head[3]


def lum_of(w, px):
    """Brightness at upright (column c, row r) of a raw 640 x 960 frame (the app draws the screen turned)."""
    def lum(c, r):
        i = (c * w + w - 1 - r) * 3
        return (px[i] + px[i + 1] + px[i + 2]) // 3
    return lum


def cell(lum, k, j, highlighted, dx=0):
    """Character j of row k as a flat list, ink high, background near 0."""
    top = round(Y0 + ROW_H * k)
    left = round(X0 + PITCH * j) + dx
    v = [lum(c, r) for r in range(top + BAND[0], top + BAND[1]) for c in range(left, left + CW)]
    if highlighted:
        v = [255 - x for x in v]
    floor = sorted(v)[len(v) // 4]
    return [max(0, x - floor) for x in v]


def _norm(v):
    m = sum(v) / len(v)
    z = [x - m for x in v]
    n = sum(x * x for x in z) ** 0.5
    return [x / n for x in z] if n else z


def learn(sets):
    """sets: [(lum, first, names, highlighted_row)]. Returns {char: template (0-15 per pixel)}."""
    acc = {}
    for lum, first, names, hl in sets:
        for k in range(10):
            if first + k >= len(names):
                break
            for j, ch in enumerate(names[first + k][:MAXCH]):
                if ch == ' ':
                    continue
                v = cell(lum, k, j, k == hl)
                a = acc.setdefault(ch, [[0.0] * len(v), 0])
                a[0] = [x + y for x, y in zip(a[0], v)]
                a[1] += 1
    out = {}
    for ch, (s, n) in acc.items():
        mean = [x / n for x in s]
        top = max(mean) or 1
        out[ch] = ''.join('%x' % min(15, round(15 * x / top)) for x in mean)
    return out


class Reader:
    def __init__(self, path=os.path.join(HERE, 'glyphs.json')):
        self.t = {ch: _norm([int(x, 16) for x in s]) for ch, s in json.load(open(path)).items()}

    def char(self, lum, k, j, highlighted):
        """The best match for one character and its correlation. A glyph it knows matches at 0.99 or more (the
        app draws text the same way each time); under 0.9 it returns '?', a character it has no template for."""
        best, score = ' ', 0.0
        for dx in (0, -1, 1):   # glyphs sit on whole pixels; a shift is only tried if the first match is weak
            v = cell(lum, k, j, highlighted, dx)
            if max(v) < 50:   # no ink: a space (or the end)
                return ' ', 1.0
            nv = _norm(v)
            for ch, t in self.t.items():
                s = sum(a * b for a, b in zip(nv, t))
                if s > score:
                    best, score = ch, s
            if score >= 0.9:
                break
        return (best if score >= 0.9 else '?'), score

    def row(self, lum, k, highlighted=False):
        """Row k's text ('?' for characters without a template) and its weakest character match."""
        chars, worst = [], 1.0
        for j in range(MAXCH):
            ch, s = self.char(lum, k, j, highlighted)
            if ch == ' ' and chars and chars[-1] == ' ':
                break   # two spaces: the end (names don't have them)
            chars.append(ch)
            worst = min(worst, s)
        return ''.join(chars).rstrip(), worst


def main():
    if len(sys.argv) < 4 or sys.argv[1] not in ('learn', 'read'):
        sys.exit(__doc__)
    if sys.argv[1] == 'learn':
        sets = []
        a = sys.argv[3:]
        for i in range(0, len(a), 3):
            w, h, px = load_ppm(a[i])
            lum = lum_of(w, px)
            first = int(a[i + 1])
            names = [l.rstrip('\n') for l in open(a[i + 2], encoding='utf-8')]
            # the highlighted row: the bright bar at x = 900
            hl = next((k for k in range(10) if lum(900, round(Y0 + ROW_H * k) + 20) > 150), None)
            sets.append((lum, first, names, hl))
        t = learn(sets)
        json.dump(t, open(sys.argv[2], 'w'), indent=0, sort_keys=True)
        print(f'{len(t)} characters: {"".join(sorted(t))}')
    else:
        r = Reader(sys.argv[2])
        w, h, px = load_ppm(sys.argv[3])
        lum = lum_of(w, px)
        for k in [int(x) for x in sys.argv[4:]] or range(10):
            hl = lum(900, round(Y0 + ROW_H * k) + 20) > 150
            text, worst = r.row(lum, k, hl)
            print(f'{k}{"*" if hl else " "} {worst:.2f} {text}')


if __name__ == '__main__':
    main()
