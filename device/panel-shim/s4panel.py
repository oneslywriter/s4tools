#!/usr/bin/env python3
"""Press the S-4's buttons and turn its knobs through s4shim (the app must be running with it: shimctl.sh start).

    python3 s4panel.py press NAME [NAME ...] [--ms 120]   press together (the first is held around the rest)
    python3 s4panel.py turn KNOB STEPS                   STEPS steps (select: + is down a list), - the other way
    python3 s4panel.py bit BYTE BIT [--ms 150]           flip one panel bit for a moment (for mapping)
    python3 s4panel.py probe                             flip each bit that isn't a button, show what the app saw
    python3 s4panel.py idle                              the panel's bytes at rest
    python3 s4panel.py shot                              screenshot to /tmp/s4shim/screen.ppm (screenshot.py fetches it)
    python3 s4panel.py view                              what the screen shows (from a screenshot, via the shim)
    python3 s4panel.py load NAME                         load /data/PROJECTS/NAME.s4project through the project browser

Buttons (the panel's six bytes, from the Launcher's s4::Panel kButtonBits; pressed reads 0): project config mod
triangle square hexagon circle material granular filter color space play copy clear ctrl track scene mix perform
temp. Presses of most buttons show in the app's log ("Button pressed: ..."); the four shape buttons' don't.

`load` checks the screen before each step and stops if it isn't what it should be: PROJECT, then LOAD (the
triangle) opens the browser; SELECT is turned all the way up, then down to the project, and the cursor's row and
the scroll bar must agree with the project's place in the list before the triangle (SELECT) is pressed. Loading
saves nothing: the project that was open is dropped, saved or not. For now it only loads the test projects
("S4T ..."), so that a slip can't open someone's own project.
"""
import argparse
import os
import re
import sys
import time

DIR = '/tmp/s4shim'
FIFO = DIR + '/cmd'
SHIMLOG = DIR + '/shim.log'
APPLOG = '/tmp/torso/latest/torso.log'
SHOT = DIR + '/screen.ppm'
PROJECTS = '/data/PROJECTS'
NB = 6

BUTTONS = {  # name: (byte, bit)
    'project': (5, 4), 'config': (4, 4), 'mod': (3, 7), 'triangle': (3, 0), 'square': (3, 6), 'hexagon': (3, 1),
    'circle': (3, 4), 'material': (3, 3), 'granular': (0, 4), 'filter': (0, 3), 'color': (3, 2), 'space': (3, 5),
    'play': (4, 1), 'copy': (4, 2), 'clear': (2, 3), 'ctrl': (2, 4), 'track': (4, 0), 'scene': (4, 3),
    'mix': (1, 4), 'perform': (1, 3), 'temp': (5, 3),
}
# Encoders: (A, B, press) as (byte, bit). A positive turn steps A before B: for SELECT that moves down a list.
KNOBS = {'select': ((4, 7), (4, 6), (4, 5))}


# The screen, upright (960 x 640; the app draws it as 640 x 960, turned). Bright pixels per 20-pixel column of the
# title (rows 56-95, from column 80) identify a view; these were measured from screenshots and repeat exactly.
TITLES = {
    'project': [100, 117, 131, 85, 101, 144, 88, 96, 20] + [0] * 12,
    'browser': [100, 117, 131, 85, 101, 144, 88, 96, 20, 28, 146, 158, 92, 139, 131, 111, 116, 158, 0, 0, 0],
}
LIST_TOP, ROW_H, ROWS = 99, 42.78, 10   # the project browser: first row's top, row pitch, rows shown
THUMB_C, TRACK_TOP, TRACK_H = 946, 100, 417.5   # its scroll bar: column, top, length (the thumb's top moves TRACK_H/n per item)


class Screen:
    """A screenshot, taken now through the shim."""

    def __init__(self):
        try:
            os.unlink(SHOT)
        except FileNotFoundError:
            pass
        send(['s'])
        for _ in range(50):
            if os.path.exists(SHOT):
                break
            time.sleep(0.1)
        else:
            sys.exit('no screenshot from the shim (is it running, and new enough?)')
        d = open(SHOT, 'rb').read()
        head = d.split(b'\n', 3)
        self.w, self.h = map(int, head[1].split())
        if (self.w, self.h) != (640, 960):
            sys.exit(f'unexpected screen size {self.w}x{self.h}')
        self.px = head[3]

    def lum(self, c, r):
        i = (c * self.w + self.w - 1 - r) * 3
        return (self.px[i] + self.px[i + 1] + self.px[i + 2]) // 3

    def view(self):
        bins = [sum(self.lum(c, r) > 128 for c in range(80 + 20 * b, 100 + 20 * b) for r in range(56, 96))
                for b in range(21)]
        for name, ref in TITLES.items():
            if sum(abs(a - b) for a, b in zip(bins, ref)) <= sum(ref) // 20:
                return name
        return 'other'

    def first_bright(self, c, r0=90, r1=560):
        return next((r for r in range(r0, r1) if self.lum(c, r) > 150), None)

    def row(self):
        """The browser's highlighted row on screen (0 = top), or None."""
        r = self.first_bright(900)
        return None if r is None else round((r - LIST_TOP) / ROW_H)

    def thumb(self):
        return self.first_bright(THUMB_C)


def send(lines):
    try:
        fd = os.open(FIFO, os.O_WRONLY | os.O_NONBLOCK)
    except OSError as e:
        sys.exit(f'{FIFO}: {e.strerror} (is the app running with the shim? shimctl.sh status)')
    os.write(fd, ''.join(l + '\n' for l in lines).encode())
    os.close(fd)


def masks(changes):
    """changes: {(byte, bit): value} -> AND and OR hex strings for a frame."""
    a, o = [0xFF] * NB, [0] * NB
    for (by, bi), v in changes.items():
        if v:
            o[by] |= 1 << bi
        else:
            a[by] &= ~(1 << bi) & 0xFF
    return ''.join(f'{x:02x}' for x in a), ''.join(f'{x:02x}' for x in o)


def frame(ms, changes):
    a, o = masks(changes)
    return f'f {ms} {a} {o}'


def idle():
    """The last panel bytes the shim logged that it didn't lay anything over."""
    last = None
    with open(SHIMLOG, errors='replace') as f:
        for line in f:
            m = re.search(r' m fd \d+ len \d+: ((?:[0-9a-f]{2} )+)', line)
            if m and '(shim)' not in line:
                last = bytes.fromhex(m.group(1))
    if last is None:
        sys.exit('no panel reads in the shim log yet')
    return last


class AppLog:
    """New lines in the app's log since this was made: panel events, or with every=True all but xruns."""
    PAT = re.compile(r'(Button pressed|Button released|Knob turned)')

    def __init__(self, every=False):
        self.f = open(APPLOG, errors='replace')
        self.f.seek(0, 2)
        self.every = every

    def new(self):
        return [l.rstrip() for l in self.f if (self.every and 'xrun' not in l) or self.PAT.search(l)]


def short(line):
    m = re.match(r'(\S+) .*\] \S+:\d+ +(.*)$', line)
    return f'{m.group(1)} {m.group(2)}' if m else line


def press(names, ms):
    bits = [BUTTONS[n] if n in BUTTONS else KNOBS[n][2] for n in names]
    log = AppLog()
    held = {bits[0]: 0}
    lines = [frame(60, held)]
    for b in bits[1:]:
        lines.append(frame(ms, {**held, b: 0}))
        lines.append(frame(60, held))
    if len(bits) == 1:
        lines = [frame(ms, held)]
    lines.append(frame(80, {}))  # a moment of the real panel between commands
    send(lines)
    time.sleep(sum(int(l.split()[1]) for l in lines) / 1000 + 0.3)
    for l in log.new():
        print('  ' + short(l))


def turn(name, steps, ms=12):
    a, b, _ = KNOBS[name]
    rest = idle()
    va, vb = rest[a[0]] >> a[1] & 1, rest[b[0]] >> b[1] & 1
    # Gray code from the resting state. One step is a whole cycle, four transitions, back to the resting state
    # (the Launcher's s4::Panel counts two per detent, but the app moves its lists one item per cycle)
    seq = [(0, 0), (0, 1), (1, 1), (1, 0)]
    i = seq.index((va, vb))
    d = 1 if steps > 0 else -1
    lines, log = [], AppLog()
    for _ in range(abs(steps) * 4):
        i = (i + d) % 4
        lines.append(frame(ms, {a: seq[i][0], b: seq[i][1]}))
    send(lines + [frame(80, {})])
    time.sleep(len(lines) * ms / 1000 + 0.4)
    for l in log.new():
        print('  ' + short(l))


def load(name):
    entries = sorted(e for e in os.listdir(PROJECTS) if not e.startswith('.'))
    want = name + '.s4project'
    if want not in entries:
        sys.exit(f'no {PROJECTS}/{want}')
    if not name.startswith('S4T '):
        sys.exit('only test projects (S4T ...) for now')
    n, idx = len(entries), entries.index(want)

    v = Screen().view()
    if v == 'other':
        press(['project'], 120)
        v = Screen().view()
    if v == 'project':
        press(['triangle'], 120)
        v = Screen().view()
    if v != 'browser':
        sys.exit(f"the project browser didn't open (the screen shows: {v}); stopped")

    turn('select', -(n + 2))
    s = Screen()
    if s.view() != 'browser' or s.row() != 0:
        sys.exit(f"the cursor isn't at the top of the list (row {s.row()}); stopped")
    turn('select', idx)
    s = Screen()
    row, top = s.row(), s.thumb()
    want_row = min(idx, ROWS - 1)
    off = idx - want_row
    want_top = TRACK_TOP + off * TRACK_H / n
    print(f'{want}: item {idx} of {n}; row {row} (want {want_row}), scroll bar at {top} (want {want_top:.0f})')
    if s.view() != 'browser' or row != want_row or (n > ROWS and (top is None or abs(top - want_top) > 0.4 * TRACK_H / n)):
        sys.exit("the cursor isn't on the project; stopped without loading")

    log = AppLog(every=True)
    press(['triangle'], 120)
    line = f'Loading project from {PROJECTS}/{want}'
    for _ in range(50):
        got = log.new()
        if any(line in l for l in got):
            print('loaded', name)
            break
        time.sleep(0.1)
    else:
        sys.exit("the app didn't log loading it")
    press(['material'], 120)   # back to the track's pages


def flip(byte, bit, ms):
    rest = idle()
    v = rest[byte] >> bit & 1
    log = AppLog(every=True)
    send([frame(ms, {(byte, bit): 1 - v}), frame(80, {})])
    time.sleep(ms / 1000 + 0.4)
    return v, [short(l) for l in log.new()]


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('what', choices=['press', 'turn', 'bit', 'pair', 'probe', 'idle', 'shot', 'view', 'load'])
    ap.add_argument('args', nargs='*')
    ap.add_argument('--ms', type=int, default=120)
    o = ap.parse_args()
    if o.what == 'idle':
        print(idle().hex(' '))
    elif o.what == 'shot':
        Screen()
        print(SHOT)
    elif o.what == 'view':
        s = Screen()
        v = s.view()
        print(v + (f': row {s.row()}, scroll bar at {s.thumb()}' if v == 'browser' else ''))
    elif o.what == 'load':
        load(' '.join(o.args))
    elif o.what == 'press':
        bad = [n for n in o.args if n not in BUTTONS and n not in KNOBS]
        if not o.args or bad:
            sys.exit(f'unknown: {" ".join(bad)}; buttons: {" ".join(BUTTONS)}')
        press(o.args, o.ms)
    elif o.what == 'turn':
        turn(o.args[0], int(o.args[1]))
    elif o.what == 'bit':
        v, lines = flip(int(o.args[0]), int(o.args[1]), o.ms)
        print(f'byte {o.args[0]} bit {o.args[1]} (rest {v}):', *lines or ['nothing'], sep='\n  ')
    elif o.what == 'pair':  # pair BYTE BIT BYTE BIT STEPS: try two bits as an encoder's A and B
        a, b = (int(o.args[0]), int(o.args[1])), (int(o.args[2]), int(o.args[3]))
        KNOBS['?'] = (a, b, None)
        turn('?', int(o.args[4]))
    elif o.what == 'probe':
        used = set(BUTTONS.values())
        rest = idle()
        print('at rest:', rest.hex(' '))
        for by in range(NB):
            for bi in range(8):
                if (by, bi) in used:
                    continue
                v, lines = flip(by, bi, o.ms)
                print(f'byte {by} bit {bi} (rest {v}): ' + ('; '.join(l.split(' ', 1)[1] for l in lines) or 'nothing'))
                time.sleep(0.2)


if __name__ == '__main__':
    main()
