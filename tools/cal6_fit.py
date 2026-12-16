#!/usr/bin/env python3
"""Calibration round 6 (VERIFY.md): reads tools/cal6_run.py's saved rounds against the plan.

  python tools/cal6_fit.py schema/s4cc.json DIR [--plan cal6_plan.json] [--out cal6out]

DIR holds the plan (tools/cal6_make.py) and the rounds fetched from the S-4 (OUT/round<r>.json); the report is
written to DIR/<plan>_report.json.

Modulators: every stored value of the Mix and Perform modulators against the track modulators' values for the CC
its own slot was sent (schema/s4cc.json, the type's row in the mode the value is stored with). A value counts as
equal within 1e-6 + 1e-5 of its size: s4cc.json rounds to 6 decimals, the S-4 stores 32-bit floats, and the
smallest step between neighbouring CCs (FOLLOW DELAY, CC 0 to 1) is 4.4e-5.
TAPE LENGTH (plans with TAPEs): each grid's stored beats against min(g * round(1 + x (B - 1)), 30 s), .5 rounded
up, g the grid in beats and B the grid steps in 30 s at the project tempo; also without the cap and with .5 to
even, to show what each part of the rule is needed for. FREE: the seconds against 1/48 s + x (30 s - 1/48 s).
"""
import argparse
import json
import math
import os

ap = argparse.ArgumentParser()
ap.add_argument('s4cc')
ap.add_argument('dir')
ap.add_argument('--plan', default='cal6_plan.json')
ap.add_argument('--out', default='cal6out')
o = ap.parse_args()
CC = json.load(open(o.s4cc))
plan = json.load(open(os.path.join(o.dir, o.plan)))
R, BPM = plan['rounds'], plan['bpm']
rounds = [json.load(open(os.path.join(o.dir, o.out, f'round{r}.json')))['data'] for r in range(R)]
BEATS = {'8/1': 32, '4/1': 16, '2/1': 8, '1/1': 4, '1/2': 2, '1/4': 1, '1/8': 0.5, '1/16': 0.25, '1/32': 0.125,
         '1/64': 0.0625}
KEY = {0: 'wave', 1: 'random', 2: 'follow', 4: 'adsr'}

rows = {}
for p in CC['parameters']:
    f = p['field'] or ''
    if f.startswith('modulator1-4.'):
        rows.setdefault(f.split('.', 1)[1], []).append(p)


def row_for(key, param, mode):
    for p in rows.get(f'{key}.{param}', []):
        m = p['mode'] or ''
        if mode == '' and (not p['mode'] or "('')" in m):
            return p
        if mode and f"('{mode}')" in m:
            return p
    return None


def close(a, b):
    return a == b or (isinstance(a, (int, float)) and isinstance(b, (int, float)) and abs(a - b) <= 1e-6 + 1e-5 * abs(b))


def half_up(v):
    return math.floor(v + 0.5)


report = {'modulators': {}, 'tape': {}}
for where, path in (('mix', ('mixer',)), ('perform', ())):
    for n in range(4):
        got_types, modes, checked, wrong, skipped = set(), set(), 0, [], []
        for r, d in enumerate(rounds):
            blk = d['global_slots']
            for k in path:
                blk = blk[k]
            blk = blk[f'modulator{n + 1}']
            key = KEY.get(blk.get('selected'))
            got_types.add(key)
            vals = blk.get(key, {})
            names = [x for x in vals if isinstance(vals[x], dict) and 'mode' in vals[x]]
            for i in range(8):
                cc = plan[where][r][8 * n + i]
                pname = names[i]
                v, mode = vals[pname]['value'], vals[pname].get('mode', '')
                modes.add(f'{pname}={mode!r}')
                row = row_for(key, pname, mode)
                if row is None or row.get('values') is None:
                    skipped.append((r, pname, mode, cc, v))
                    continue
                want = row['values'][cc]
                checked += 1
                if not close(v, want):
                    wrong.append((r, pname, mode, cc, v, want))
        report['modulators'][f'{where} {n + 1}'] = {'types': sorted(map(str, got_types)), 'modes': sorted(modes),
                                                    'checked': checked, 'wrong': wrong, 'skipped': skipped}

B30 = 30 * BPM / 60  # beats in 30 s
for mode in (plan.get('modes') if plan.get('tape') else []):
    pts, modes_seen = [], set()
    for r, d in enumerate(rounds):
        for k in range(36):
            if plan['modes'][k % 10] != mode:
                continue
            s, t = divmod(k, 4)
            L = d['scenes'][str(s)]['tracks'][t]['material']['tape']['length']
            modes_seen.add(L.get('mode'))
            pts.append((plan['tape'][r][k], L['value']))
    pts.sort()
    out = {'modes_saved': sorted(map(str, modes_seen)), 'points': pts}
    if mode in BEATS:
        g = BEATS[mode]
        B = B30 / g
        models = {
            'capped': lambda c: min(g * half_up(1 + c / 127 * (B - 1)), B30),
            'capped, .5 to even': lambda c: min(g * round(1 + c / 127 * (B - 1)), B30),
            'no cap': lambda c: g * half_up(1 + c / 127 * (B - 1)),
        }
        out['B_steps'] = B
        out['misses'] = {name: [(c, v, f(c)) for c, v in pts if not close(v, f(c))] for name, f in models.items()}
    else:
        out['misses'] = {'lin 1/48 s to 30 s': [(c, v) for c, v in pts if abs(v - (1 / 48 + c / 127 * (30 - 1 / 48))) > 1e-5]}
        out['max_error_s'] = max(abs(v - (1 / 48 + c / 127 * (30 - 1 / 48))) for c, v in pts)
    report['tape'][mode] = out
name = os.path.splitext(o.plan)[0].replace('_plan', '')
json.dump(report, open(os.path.join(o.dir, f'{name}_report.json'), 'w'), indent=1)
total = sum(v['checked'] for v in report['modulators'].values())
bad = sum(len(v['wrong']) for v in report['modulators'].values())
for k, v in report['modulators'].items():
    print(k, v['types'], 'checked', v['checked'], 'wrong', len(v['wrong']), v['wrong'][:3], 'skipped', len(v['skipped']))
    if [m for m in v['modes'] if not m.endswith("=''")]:
        print('   modes other than the default:', [m for m in v['modes'] if not m.endswith("=''")])
print('modulators: checked', total, 'wrong', bad)
npts = 0
for k, v in report['tape'].items():
    npts += len(v['points'])
    print('TAPE', k, 'saved modes', v['modes_saved'], 'B', round(v.get('B_steps', 0), 4),
          {m: len(x) for m, x in v['misses'].items()}, v.get('max_error_s', ''))
if report['tape']:
    print('TAPE points', npts)
