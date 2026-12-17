#!/usr/bin/env python3
"""Calibration round 6 (VERIFY.md): S4T CAL6's project.json, made from S4T CAL5's (90 BPM, 9 scenes of four TAPEs),
and the plan of CCs tools/cal6_run.py sends.

  python tools/cal6_make.py MODBLOCKS.json CAL5_project.json OUTDIR            round 6:  cal6_project.json, cal6_plan.json
  python tools/cal6_make.py MODBLOCKS.json CAL5_project.json OUTDIR --modes    round 6b: cal6b_project.json, cal6b_plan.json

Round 6: TAPE k (scene k // 4, track k % 4) gets LENGTH mode MODES[k % 10]; the Mix modulators 1-4 are WAVE, RANDOM,
FOLLOW, ADSR and the Perform modulators 1-4 ADSR, FOLLOW, RANDOM, WAVE, all in their default modes. Eight rounds: each
mode's TAPEs spread over CC 0-127, and each modulator CC on eight values 16 apart (CC c and c + 16 got the same
values, so round 6 alone can't tell MOD 1 from MOD 3, or MOD 2 from MOD 4).
Round 6b: the same modulator types in modes other than the default (MODES_6B), no TAPE CCs, and four rounds in which
all 64 modulator CCs get different values, which tells every MOD n apart.

MODBLOCKS.json: one modulator block per type as s4tools writes it, made in the app page:
  const o = {}; for (const t of ['WAVE','RANDOM','FOLLOW','ADSR']) { const b = { selected: S4.params.MOD[t].selected };
  S4.mods.ensure(b, 0); o[t] = b; }
Then on the S-4: copy "S4T CAL5.s4project" to "S4T CAL6.s4project" and put the project.json made here in it.
"""
import copy
import json
import os
import sys

MODES = ['8/1', '4/1', '2/1', '1/2', '1/4', '1/8', '1/16', '1/32', '1/64', 'free']
BEATS = {'8/1': 32, '4/1': 16, '2/1': 8, '1/2': 2, '1/4': 1, '1/8': 0.5, '1/16': 0.25, '1/32': 0.125, '1/64': 0.0625}
MIX = ['WAVE', 'RANDOM', 'FOLLOW', 'ADSR']
PERFORM = ['ADSR', 'FOLLOW', 'RANDOM', 'WAVE']
# round 6b: (slot list, slot index) -> {param: mode}
MODES_6B = {
    ('mix', 0): {'rate': 'free'},                                              # WAVE
    ('mix', 1): {'rate': 'triplet'},                                           # RANDOM
    ('mix', 2): {'input_level': 'track 2', 'sample_hold_rate': 'free'},        # FOLLOW
    ('perform', 1): {'input_level': 'mix', 'sample_hold_rate': 'dotted'},      # FOLLOW
    ('perform', 2): {'rate': 'free'},                                          # RANDOM
    ('perform', 3): {'rate': 'dotted'},                                        # WAVE
}

blocks = json.load(open(sys.argv[1]))
p = json.load(open(sys.argv[2]))
OUT = sys.argv[3]
six_b = '--modes' in sys.argv[4:]
d = p['data']
for k in range(36):
    s, t = divmod(k, 4)
    tape = d['scenes'][str(s)]['tracks'][t]['material']['tape']
    mode = MODES[k % 10]
    tape['length'] = {'value': 1.0 if mode == 'free' else BEATS[mode], 'mode': mode}
g = d['global_slots']
for n in range(4):
    for where, types, holder in (('mix', MIX, g['mixer']), ('perform', PERFORM, g)):
        b = copy.deepcopy(blocks[types[n]])
        if six_b:
            vals = next(v for k, v in b.items() if isinstance(v, dict))
            for param, mode in MODES_6B.get((where, n), {}).items():
                vals[param]['mode'] = mode
                if mode == 'free' or param == 'sample_hold_rate':   # a value that mode has: 1 Hz, or 1/4 (index 7)
                    vals[param]['value'] = 1.0 if mode == 'free' else 7
        holder[f'modulator{n + 1}'] = b
d['selected_scene'] = 0
name = 'cal6b' if six_b else 'cal6'
with open(os.path.join(OUT, f'{name}_project.json'), 'w', newline='\n') as f:
    json.dump(p, f, separators=(',', ':'))   # compact, as the S-4 writes it

if six_b:
    ROUNDS = 4
    # every CC of a round on its own value: CC 14 + i gets 4i (Mix) or 4i + 2 (Perform), turned by 33 each round
    mix = [[(4 * i + 33 * r) % 128 for i in range(32)] for r in range(ROUNDS)]
    perf = [[(4 * i + 2 + 33 * r) % 128 for i in range(32)] for r in range(ROUNDS)]
    plan = {'rounds': ROUNDS, 'mix_types': MIX, 'perform_types': PERFORM, 'modes': {f'{w} {n + 1}': m for (w, n), m in MODES_6B.items()},
            'bpm': d['tempo'], 'mix': mix, 'perform': perf}
else:
    ROUNDS = 8
    # TAPE: each mode's tapes, over the rounds, spread evenly over CC 0-127
    tape = [[0] * 36 for _ in range(ROUNDS)]
    for mode in MODES:
        ks = [k for k in range(36) if MODES[k % 10] == mode]
        n = ROUNDS * len(ks)
        for r in range(ROUNDS):
            for i, k in enumerate(ks):
                tape[r][k] = round((r * len(ks) + i) * 127 / (n - 1))
    # modulators: eight values per CC, 16 apart; the offset (5 cc mod 16) repeats every 16 CCs
    mix = [[(r * 16 + (cc * 5) % 16) % 128 for cc in range(14, 46)] for r in range(ROUNDS)]
    perf = [[(r * 16 + (cc * 5 + 7) % 16) % 128 for cc in range(14, 46)] for r in range(ROUNDS)]
    for m in (0, 2):  # the top too: Mix MOD 1's and 3's first CC at 127 in the last round
        mix[ROUNDS - 1][8 * m] = 127
    plan = {'rounds': ROUNDS, 'modes': MODES, 'mix_types': MIX, 'perform_types': PERFORM, 'bpm': d['tempo'],
            'tape': tape, 'mix': mix, 'perform': perf}
json.dump(plan, open(os.path.join(OUT, f'{name}_plan.json'), 'w'))
print(name, 'tempo', d['tempo'], 'rounds', ROUNDS)
