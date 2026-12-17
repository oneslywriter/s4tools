#!/usr/bin/env python3
"""Calibration round 6 on the S-4 (VERIFY.md): sends a plan's CCs to S4T CAL6 and saves the project after each round.

A plan (tools/cal6_make.py) has rounds of: TAPE LENGTHs (CC 49 on channels 1-4, scene by scene, each scene picked
by a program change on channel 16), and the Mix and Perform modulators' CCs (CC 14-45 on channels 16 and 15). After
each round the S-4 saves (PROJECT, square = SAVE, triangle = YES) and the saved project.json is kept as
OUT/round<r>.json.

Leaves people alone. It starts only once nobody has touched the S-4 for 3 minutes. From then on it counts the
presses the app logs ("Button pressed: ...", one per press; the app logs none for the four shape buttons, and after
a save it may log a press seconds late) against its own PROJECT and MATERIAL presses: one more is someone else, and
so is any knob turn (MIDI CCs log none) or another project in the app's log. It looks before each scene's CCs,
before the modulators', before each try at the PROJECT page, before SAVE, before YES and at the end; when it finds
someone it stops, sends and presses nothing more, and leaves the app as it is. Each save must change S4T CAL6's
project.json and no other project's. It starts the stock app again (appbench.restore, checked) only after all the
rounds or a kill (SIGTERM, SIGHUP), and only with nobody found; any other stop leaves the app with the shim running
(shimctl.sh stop restores it). Once the ending has begun, kills are ignored, so a restart is never cut in half. A
kill in the half second a press takes can count that press as someone's: then the app is left running too.

On the S-4, with device/panel-shim in /tmp/s4shim, from one folder holding this, the plan, and
device/user-plugins/appbench.py and jackrec.py:
  nohup python3 cal6_run.py --plan cal6_plan.json --out cal6out > cal6_run.log 2>&1 &
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import signal
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
ap = argparse.ArgumentParser()
ap.add_argument('--plan', default=os.path.join(HERE, 'cal6_plan.json'))
ap.add_argument('--out', default=os.path.join(HERE, 'cal6out'))
o = ap.parse_args()
sys.argv = sys.argv[:1]
import appbench as ab  # noqa: E402
import jackrec as jr  # noqa: E402

PANEL = ['python3', f'{ab.SHIM}/s4panel.py']
PROJ = '/data/PROJECTS'
TEST = 'S4T CAL6'
PJ = os.path.join(PROJ, TEST + '.s4project', 'project.json')
APPLOG = os.path.join(ab.TORSO, 'latest', 'torso.log')
SHAPES = {'triangle', 'square', 'hexagon', 'circle'}   # the app logs no press of these
plan = json.load(open(o.plan))
ROUNDS = plan['rounds']


class Quiet:
    quiet_s, wait_max_s = 180, 1800


class InUse(Exception):
    pass


# the presses the app has logged since `since` (seconds of the day), against the ones this script made
count = {'since': None, 'own': 0}


PRESS = re.compile(r'Button (?:long |double )?pressed: ')   # one line per press ('...ButtonPressed' state lines aside)
TURN = re.compile(r'Knob turned|KnobTurned')


def logged_since():
    """(presses, knob turns) the app logged since count['since']."""
    presses = turns = 0
    for line in ab.tail(APPLOG).splitlines():
        m = ab.LOG_TIME.match(line)
        if not m:
            continue
        t = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
        if (t - count['since']) % 86400 > 43200:   # before since
            continue
        presses += bool(PRESS.search(line))
        turns += bool(TURN.search(line))
    return presses, turns


def panel(*args, secs=120):
    rc, txt = ab.sh(PANEL + list(args), secs)
    if args[0] == 'press':
        count['own'] += sum(1 for b in args[1:] if b not in SHAPES and not b.startswith('-'))
    return rc, txt[-600:]


def loaded():
    got = re.findall(r'Loading project from (.*)', ab.tail(APPLOG))
    return got[-1] if got else ''


def guard(what):
    presses, turns = logged_since()
    if presses > count['own'] or turns:
        raise InUse(f"someone used the S-4 {what}: {presses} presses logged ({count['own']} of them this script's), {turns} knob turns")
    if TEST + '.s4project' not in loaded():
        raise InUse(f'another project was loaded {what}: {loaded()[:120]}')


def wait_logged(pattern, secs=15):
    """Waits (up to secs) for the app's newest line matching pattern to be one from after count['since'] (or any,
    before counting starts); its time of day, or None."""
    t0 = time.time()
    while time.time() - t0 < secs:
        for line in reversed(ab.tail(APPLOG).splitlines()[-400:]):
            m = ab.LOG_TIME.match(line)
            if m and re.search(pattern, line):
                t = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
                if count['since'] is None or (t - count['since']) % 86400 < 43200:
                    return t
                break
        time.sleep(0.2)
    return None


def pc(seq, ch, prog):
    seq.send(11, [ch - 1, 0, 0, 0, 0, 0, 0, 0] + list(prog.to_bytes(4, 'little', signed=True)))  # PGMCHANGE


def sums():
    out = {}
    for d in sorted(os.listdir(PROJ)):
        f = os.path.join(PROJ, d, 'project.json')
        if os.path.isfile(f):
            out[d] = hashlib.md5(open(f, 'rb').read()).hexdigest()
    return out


def to_project_page():
    """The PROJECT page: up to three tries, back to the tracks and the screen let settle between them (after a save
    the app reloads the project and takes presses late)."""
    for attempt in range(3):
        guard('before the PROJECT page: nothing saved')
        panel('press', 'project')
        time.sleep(1.5)
        rc, view = panel('view')
        if 'project' in view:
            return True
        ab.log(f'  the PROJECT page did not open ({view.strip()}): back to the tracks, then again')
        panel('press', 'material')
        time.sleep(2.5)
    return False


def save_project():
    before = sums()
    m0 = open(PJ, 'rb').read()
    if not to_project_page():
        panel('shot')
        shutil.copyfile(f'{ab.SHIM}/screen.ppm', os.path.join(o.out, 'no_project_page.ppm'))
        raise SystemExit("the PROJECT page didn't open: nothing saved, stopped (the screen: no_project_page.ppm)")
    guard('before SAVE: nothing saved')
    panel('press', 'square')      # SAVE: asks SAVE CURRENT PROJECT?
    time.sleep(1.2)
    guard('with the SAVE question open: not answered')
    panel('press', 'triangle')    # YES
    t = time.time()
    while time.time() - t < 20 and open(PJ, 'rb').read() == m0:
        time.sleep(0.2)
    time.sleep(2.0)
    panel('press', 'material')
    after = sums()
    changed = sorted(set(before) ^ set(after) | {d for d in after if before.get(d) != after[d]})
    if changed != [TEST + '.s4project']:
        raise SystemExit(f'the save changed {changed}, not only {TEST}: stopped')


def ending(*_):
    sys.exit(143)


if not os.path.isfile(PJ) or not os.path.exists(f'{ab.SHIM}/shimctl.sh'):
    raise SystemExit(f'needs {PJ} and {ab.SHIM}/shimctl.sh: nothing done')
signal.signal(signal.SIGTERM, ending)
signal.signal(signal.SIGHUP, ending)
if not ab.wait_quiet(Quiet, None):
    raise SystemExit('someone kept using the S-4: nothing done')
os.makedirs(o.out, exist_ok=True)
result = {'plan': o.plan, 'rounds_saved': 0}
restarted, outcome = False, 'stopped'
try:
    restarted = True
    applog, pid = ab.restart()
    rc, txt = panel('load', TEST)
    if rc or f'loaded {TEST}' not in txt:
        raise SystemExit(f'{TEST} did not load: {txt.strip()}')
    # the load ends with MATERIAL: count from just after the app has logged it
    t = wait_logged(r'Button released: materialButton')
    if t is None:
        raise SystemExit("the load's last press (MATERIAL) never reached the app's log: stopped")
    count['since'], count['own'] = t + 0.001, 0
    time.sleep(3)
    seq = jr.Seq()
    for r in range(ROUNDS):
        guard(f'before round {r + 1}')
        ab.log(f'round {r + 1} of {ROUNDS}')
        if plan.get('tape'):
            for s in range(9):
                guard(f'in round {r + 1}: nothing more sent')
                pc(seq, 16, s)
                time.sleep(0.8)
                for t in range(4):
                    seq.cc(t + 1, 49, plan['tape'][r][4 * s + t])
                time.sleep(0.3)
            pc(seq, 16, 0)
            time.sleep(0.8)
        guard(f'in round {r + 1}: nothing more sent')
        for ch, key in ((16, 'mix'), (15, 'perform')):
            for k, v in enumerate(plan[key][r]):
                seq.cc(ch, 14 + k, v)
                time.sleep(0.01)
        time.sleep(2.0)   # the screen settles after the CCs
        guard(f'during round {r + 1}: nothing saved')
        save_project()
        shutil.copyfile(PJ, os.path.join(o.out, f'round{r}.json'))
        result['rounds_saved'] = r + 1
        ab.log(f'round {r + 1} saved')
    outcome = 'done'
except InUse as e:
    ab.log(f'{e}: stopped')
except SystemExit as e:
    if e.code == 143:
        outcome = 'killed'
    raise
finally:
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    signal.signal(signal.SIGHUP, signal.SIG_IGN)
    result['outcome'] = outcome
    if restarted:
        try:
            if outcome not in ('done', 'killed') or count['since'] is None:
                raise InUse(f'the run {outcome}')
            time.sleep(6)   # the script's own last presses reach the log, however late
            guard('at the end')
            ab.restore(result)
        except InUse as e:
            ab.log(f'{e}: the app with the shim left as it is (shimctl.sh stop restores the stock app)')
    with open(os.path.join(o.out, 'run.json'), 'w') as f:
        json.dump(result, f)
