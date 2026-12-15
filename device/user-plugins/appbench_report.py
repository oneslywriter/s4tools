#!/usr/bin/env python3
"""Read what appbench.py measured on the S-4 and compare the projects: on a computer, with numpy.

    python appbench_report.py DIR [--out REPORT.md] [--a "S4T IR PD"] [--b "S4T IR CLAP"] [--base "S4T IR NONE"]

DIR is appbench.py's --out folder, copied from the S-4 (runs.json, runNN.wav, runNN_*.log). Prints and writes a
Markdown report:

- which runs count: not one that failed or was disturbed, whose project didn't load, whose plugins weren't all
  ready, whose app went missing or whose SoC throttled;
- per run and per phase: JACK's DSP load (mean, 99th percentile, peak), xruns (each callback, and events: callbacks
  within 50 ms of each other counted once), the app's CPU time by thread (each track's audio thread, the Pd reverbs'
  worker threads, the rest), jackd's, the USB bridges' and whether alsa_out ran through the phase, the whole
  system's, the app's memory, the SoC's temperature. alsa_out (the S-4's audio to the computer) sometimes quits in a
  burst of xruns, also before a project loads; it runs in JACK's cycle, so without it JACK's load reads lower;
- per project, the mean of its runs and their spread; A - B over the pairs of runs next to each other (an A and a
  B, in either order), with its standard deviation and 95% confidence interval; the same from a least-squares fit
  over the A and B runs that takes out the share of the phase alsa_out ran and the run's place in the order; and
  A - BASE, B - BASE: what each form costs;
- from the plugins' own logs: the settings and the IR each one built (they must match between the forms), the
  time it took, when it was ready, and its audio calls' CPU time if timing = on;
- the recordings: each pair of runs lined up on the first click, and the difference between them over it as a
  share of the signal (a null test) and over third-octave bands: A against B, and A against A and B against B as
  the floor that two runs of one project reach. Each track is lined up on its own too, so a delay shows as a delay
  and not as a different sound. And each run's level per track, its clicks' spacing, and the JACK periods its
  recording holds twice.
"""
import argparse
import json
import math
import os
import re
import wave

import numpy as np

SR = 48000
T95 = {1: 12.71, 2: 4.30, 3: 3.18, 4: 2.78, 5: 2.57, 6: 2.45, 7: 2.36, 8: 2.31, 9: 2.26, 10: 2.23}


def mean(xs):
    xs = [x for x in xs if x is not None]
    return sum(xs) / len(xs) if xs else None


def fmt(v, nd=1):
    return '-' if v is None else f'{v:.{nd}f}'


def fmt_ms(vs, nd=1):
    """mean (min-max) of a list"""
    vs = [v for v in vs if v is not None]
    if not vs:
        return '-'
    m, lo, hi = sum(vs) / len(vs), min(vs), max(vs)
    return f'{m:.{nd}f}' if len(vs) < 2 or lo == hi else f'{m:.{nd}f} ({lo:.{nd}f}-{hi:.{nd}f})'


def ci(ds):
    """mean, SD and the 95% confidence interval's half-width of paired differences"""
    ds = [d for d in ds if d is not None]
    if not ds:
        return None, None, None
    m = sum(ds) / len(ds)
    if len(ds) < 2:
        return m, None, None
    sd = math.sqrt(sum((d - m) ** 2 for d in ds) / (len(ds) - 1))
    return m, sd, T95.get(len(ds) - 1, 2.0) * sd / math.sqrt(len(ds))


def events(times, gap=0.05):
    """xrun callbacks put together: JACK calls back 2-3 times for one xrun, within a few ms."""
    n, last = 0, None
    for t in sorted(times):
        if last is None or t - last > gap:
            n += 1
        last = t
    return n


def bridge_share(p):
    """(share of the phase that alsa_out ran, a word for it): on at both ends with the same pid is 1, off at both
    ends 0; lost in the phase, until the last burst of xruns (>= 8 callbacks within 1 s) or else half of it."""
    b = p.get('bridges') or []
    if len(b) < 2:
        return None, '?'
    s0, s1 = b[0].get('alsa_out'), b[1].get('alsa_out')
    if s0 and s0 == s1:
        return 1.0, 'on'
    if not s0 and not s1:
        return 0.0, 'off'
    ts = sorted(p.get('xrun_at') or [])
    burst = [t for i, t in enumerate(ts) if sum(1 for u in ts[i:] if u - t <= 1.0) >= 8]
    if s0:
        if burst:
            return min(1.0, burst[-1] / p['secs']), f"lost at {burst[-1]:.0f} s"
        return 0.5, 'lost'
    return 0.5, 'restarted'


def fit(rows):
    """Least squares over rows of (y, [x...]): the first x's coefficient and its 95% CI half-width, or None."""
    rows = [(y, xs) for y, xs in rows if y is not None and None not in xs]
    if len(rows) < 3:
        return None
    X = np.array([[1.0] + list(xs) for _, xs in rows])
    keep = [0] + [j for j in range(1, X.shape[1]) if np.ptp(X[:, j]) > 1e-9]
    if 1 not in keep:
        return None
    X = X[:, keep]
    y = np.array([y for y, _ in rows])
    df = len(y) - X.shape[1]
    if df < 1:
        return None
    beta, *_ = np.linalg.lstsq(X, y, rcond=None)
    res = y - X @ beta
    cov = float(res @ res) / df * np.linalg.inv(X.T @ X)
    return float(beta[1]), T95.get(df, 2.0) * math.sqrt(max(float(cov[1, 1]), 0.0))


def group(app_cpu):
    """The app's threads put together: each track's audio thread, the Pd reverbs' workers, everything else."""
    g = {'track1': 0.0, 'track2': 0.0, 'track3': 0.0, 'track4': 0.0, 'workers': 0.0, 'System': 0.0, 'GUI': 0.0,
         'other': 0.0}
    for name, v in app_cpu.items():
        m = re.fullmatch(r'jack_track(\d)', name)
        if m:
            g['track' + m.group(1)] += v
        elif name.endswith('_wk'):
            g['workers'] += v
        elif name in ('System', 'GUI'):
            g[name] += v
        else:
            g['other'] += v
    g['tracks'] = sum(g[f'track{t}'] for t in range(1, 5))
    return g


# ---- the plugins' logs ----
CPU_RE = re.compile(r"^(\d+\.\d+) .*t (\d+) s: .*its thread's CPU time: ([\d.]+) us = ([\d.]+)%")
BUILD_RE = re.compile(r'(?:first IR \(.*\)|activate [^:]*): (.*); built in ([\d.]+) ms')
SETTINGS_RE = re.compile(r'#\d+ settings: (.*)')


def plugin_log(d, tag, name):
    p = os.path.join(d, f'run{tag}_{name}.log')
    if not os.path.exists(p):
        return None
    cpu, build, ir, settings = [], None, None, None
    for line in open(p, errors='replace'):
        m = CPU_RE.search(line)
        if m:
            cpu.append((int(m.group(2)), float(m.group(4))))
        m = BUILD_RE.search(line)
        if m and build is None:
            ir, build = m.group(1).strip(), float(m.group(2))
        m = SETTINGS_RE.search(line)
        if m and settings is None:
            settings = m.group(1).strip()
    later = [c for t, c in cpu if t > 10]
    return {'dsp_cpu_pct': mean(later) if later else (cpu[0][1] if cpu else None), 'reports': len(cpu),
            'build_ms': build, 'ir': ir, 'settings': settings}


def dsp_settings(line):
    """A settings line without what differs only by form: the Pd form logs its level knob, the input and the
    storage; the CLAP form its knobs setting."""
    if not line:
        return line
    parts = [x.strip() for x in re.split(r'[,|]', line)]
    return ', '.join(x for x in parts if not re.match(r'(level|input|half|knobs) ', x))


# ---- the recordings ----
def read_wav(path):
    with wave.open(path, 'rb') as w:
        nc, sw, n = w.getnchannels(), w.getsampwidth(), w.getnframes()
        raw = w.readframes(n)
    assert sw == 3, path
    b = np.frombuffer(raw, dtype=np.uint8).reshape(-1, nc, 3).astype(np.int32)
    v = b[..., 0] | (b[..., 1] << 8) | (b[..., 2] << 16)
    v = np.where(v >= 1 << 23, v - (1 << 24), v)
    return v.astype(np.float64) / 8388607.0  # (frames, channels)


def onset(x, thr=1e-3):
    """The first frame where any channel passes thr: PLAY, on the click."""
    hit = np.nonzero(np.max(np.abs(x), axis=1) > thr)[0]
    return int(hit[0]) if len(hit) else None


def best_lag(a, b, maxlag):
    """The shift of b (frames) within +-maxlag that correlates best with a: b[k + lag] ~ a[k]."""
    n = len(a) + len(b)
    nfft = 1 << (n - 1).bit_length()
    c = np.fft.irfft(np.fft.rfft(a, nfft) * np.conj(np.fft.rfft(b, nfft)), nfft)
    lags = np.r_[np.arange(0, maxlag + 1), np.arange(-maxlag, 0)]
    vals = np.r_[c[:maxlag + 1], c[nfft - maxlag:]]
    return -int(lags[int(np.argmax(vals))])


def align(a, b, margin=512):
    """(a's start, b's start, frames): the two lined up on PLAY, the first click of the earliest track (the same
    sample in every run). A track that comes later in one of them shows in null() as its own lag."""
    oa, ob = onset(a), onset(b)
    if oa is None or ob is None:
        return None
    n = min(len(a) - oa, len(b) - ob) - margin
    return (oa, ob, n) if n >= SR else None


def null_db(xs, ys):
    r = math.sqrt(float(np.mean(xs ** 2)))
    d = math.sqrt(float(np.mean((xs - ys) ** 2)))
    return 20 * math.log10(max(d, 1e-12) / max(r, 1e-12)), float(np.max(np.abs(xs - ys)))


def clicks(x, thr=0.01, gap=4000):
    """The clicks' onsets (frames) on T1's left channel, whose reverb (IRROOM) dies away between them."""
    out, prev = [], -10 ** 9
    for i in np.nonzero(np.abs(x[:, 0]) > thr)[0]:
        if i - prev > gap:
            out.append(int(i))
        prev = i
    return out


def null(a, b, pre=64, maxlag=16):
    """Per stereo track: the difference of b from a over the first click, from the silence before PLAY to just
    before the second click, in dB under a's RMS, and the largest sample; also each track lined up on its own
    within +-maxlag frames (its lag, and the difference then). Only the first click lines up to the sample: the
    S-4 places later steps a few samples apart from run to run, and the tails run into the next click."""
    ca, cb = clicks(a), clicks(b)
    if not ca or not cb:
        return None
    oa, ob = ca[0], cb[0]
    n = min((ca[1] if len(ca) > 1 else len(a)) - oa, (cb[1] if len(cb) > 1 else len(b)) - ob) - maxlag - 8
    if n < SR // 2 or oa < pre + maxlag or ob < pre + maxlag:
        return None
    n -= n % 256
    x, y = a[oa - pre:oa - pre + n], b[ob - pre:ob - pre + n]
    # a dropout (an xrun: a JACK period lost or repeated) shows as 256-frame blocks whose difference, against the
    # block's own level, stands 30 dB over the other blocks' and above -40 dB, and is over -90 dBFS; they are
    # counted, and left out of the 'clean' figure
    e = ((x - y) ** 2).reshape(n // 256, 256, -1).mean(axis=(1, 2))
    lv = (x ** 2).reshape(n // 256, 256, -1).mean(axis=(1, 2))
    ratio = e / (lv + 1e-20)
    glitch = (ratio > max(float(np.median(ratio)) * 1000, 1e-4)) & (e > 1e-9)  # and the difference over -90 dBFS
    keep = np.repeat(~glitch, 256)
    out = []
    for t in range(x.shape[1] // 2):
        xs, ys = x[:, 2 * t:2 * t + 2], y[:, 2 * t:2 * t + 2]
        db, mx = null_db(xs, ys)
        clean = null_db(xs[keep], ys[keep])[0] if keep.any() else db
        bd = band_diff(xs, ys, ~keep)
        lag = best_lag(xs.sum(axis=1), ys.sum(axis=1), maxlag)
        own = db
        if lag:
            own = null_db(xs, b[ob - pre + lag:ob - pre + lag + n, 2 * t:2 * t + 2])[0]
        out.append({'track': t + 1, 'diff_db': db, 'max_abs_diff': mx, 'lag': lag, 'own_db': own, 'clean_db': clean,
                    'bands_db': bd})
    return {'offset': ob - oa, 'frames': n, 'tracks': out, 'glitches': int(glitch.sum()),
            'glitch_at': [round(float(k * 256 - pre) / SR, 3) for k in np.nonzero(glitch)[0][:5]]}


def repeats(x, period=256, quiet=1e-5, same=1e-6):
    """The JACK periods a recording holds twice: a period on the recording's period grid whose first half equals
    the next period's on every channel that carries signal (the one before it lost). Returns their starts (frames)."""
    out = []
    for k in range(x.shape[0] // period - 1):
        a = x[k * period:k * period + period // 2]
        b = x[(k + 1) * period:(k + 1) * period + period // 2]
        live = np.sqrt(np.mean(a ** 2, axis=0)) > quiet
        if live.any() and float(np.max(np.abs(a[:, live] - b[:, live]))) < same:
            out.append(k * period)
    return out


def band_diff(xs, ys, mask=None):
    """The largest third-octave difference (dB) between two stereo tracks, each band floored at 60 dB under the
    loudest of either (a band empty in both is no difference); blocks under mask are zeroed in both."""
    a, b = xs.sum(axis=1), ys.sum(axis=1)
    if mask is not None:
        a, b = np.where(mask, 0.0, a), np.where(mask, 0.0, b)
    ba, bb = bands(a), bands(b)
    floor = max(v for _, v in ba + bb) - 60
    return max(abs(max(p[1], floor) - max(q[1], floor)) for p, q in zip(ba, bb))


def bands(x):
    """Third-octave band levels (dB) of a mono signal, 50 Hz-16 kHz. The signal starts on a click, so the window
    only fades out its last 5% (a Hann window would all but erase the click)."""
    win = np.ones(len(x))
    k = max(len(x) // 20, 1)
    win[-k:] = 0.5 * (1 + np.cos(np.linspace(0, math.pi, k)))
    spec = np.abs(np.fft.rfft(x * win)) ** 2
    f = np.fft.rfftfreq(len(x), 1 / SR)
    cs = [50 * 2 ** (k / 3) for k in range(round(3 * math.log2(16000 / 50)) + 1)]
    return [(c, 10 * math.log10(float(np.sum(spec[(f >= c / 2 ** (1 / 6)) & (f < c * 2 ** (1 / 6))])) + 1e-20))
            for c in cs]


def why_out(r):
    """Why a run doesn't count, or None."""
    if 'error' in r:
        return 'failed: ' + r['error'][:160]
    if r.get('touches'):
        return f"someone touched the S-4 during it ({len(r['touches'])} times)"
    if r.get('plugin_flags'):
        n, fl = next(iter(r['plugin_flags'].items()))
        return f'{n} logged: {fl[0][:120]}'
    if r.get('disturbed'):
        return 'disturbed'
    if set(r.get('plugins', [])) - set(r.get('ready_s', {})):
        return 'not every plugin was ready'
    for p in r.get('phases', []):
        if p['phase'] in ('stopped', 'playing'):
            if not p['app_cpu']:
                return f"no app threads in {p['phase']}"
            if any(t not in (None, '0', '0x0') for t in p.get('throttled', [])):
                return f"the SoC was throttled in {p['phase']} ({p['throttled']})"
    if not r.get('phases'):
        return 'no phases'
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('dir')
    ap.add_argument('--out')
    ap.add_argument('--a', default='S4T IR PD')
    ap.add_argument('--b', default='S4T IR CLAP')
    ap.add_argument('--base', default='S4T IR NONE')
    o = ap.parse_args()
    res = json.load(open(os.path.join(o.dir, 'runs.json')))
    for r in res['runs']:
        r.setdefault('tag', f"{r['i']:02d}")
    runs = [r for r in res['runs'] if why_out(r) is None]
    lines = []
    w = lines.append
    w(f'# appbench: {o.a} against {o.b}' + (f', with {o.base}' if o.base else ''))
    w('')
    a = res['args']
    w(f"Runs in order: {', '.join(r['tag'] + ' ' + r['project'].replace('S4T IR ', '') for r in res['runs'])}. "
      f"Phases: load (until every plugin is ready, then {a.get('settle_s', 0):.0f} s, at least {a['load_s']:.0f} s), "
      f"stopped {a['stopped_s']:.0f} s, playing {a['playing_s']:.0f} s, then the recording.")
    w('')
    for r in res['runs']:
        why = why_out(r)
        if why:
            w(f"- run {r['tag']} ({r['project']}) left out: {why}")
    if res.get('stopped_early'):
        w(f"- stopped early: {res['stopped_early']}")
    if 'restored' in res:
        w(f"- the stock app {'was started again' if res['restored'] else 'did NOT start again'} at the end")
    w('')

    # ---- per run ----
    w('## Each run')
    w('')
    w('| run | project | phase | JACK load mean | p99 | max | xruns (events) | app CPU | tracks | T1 | T2 | T3 | T4 | '
      'workers | System | GUI | other | jackd | USB bridges | alsa_out | system busy (of 4) | Pss MiB | avail MiB | '
      'temp C | MHz |')
    w('|' + '---|' * 26)
    for r in runs:
        for p in r['phases']:
            g = group(p['app_cpu'])
            m = p['mem_end']
            w(f"| {r['tag']} | {r['project'].replace('S4T IR ', '')} | {p['phase']} | {fmt(p['load_mean'])} | "
              f"{fmt(p['load_p99'])} | {fmt(p['load_max'])} | {p['xruns']} ({events(p.get('xrun_at') or [])}) | "
              f"{fmt(p['app_total'])} | "
              f"{fmt(g['tracks'])} | {fmt(g['track1'])} | {fmt(g['track2'])} | {fmt(g['track3'])} | "
              f"{fmt(g['track4'])} | {fmt(g['workers'], 2)} | {fmt(g['System'])} | {fmt(g['GUI'])} | "
              f"{fmt(g['other'])} | {fmt(p['jackd_total'])} | {fmt(sum(p.get('bridge_cpu', {}).values()))} | "
              f"{bridge_share(p)[1]} | "
              f"{fmt(p['sys_busy_pct_of_4'])} | {fmt((m['pss_kb'] or 0) / 1024 or None, 0)} | "
              f"{fmt((m['avail_kb'] or 0) / 1024 or None, 0)} | {fmt(p['temp_c'][1])} | "
              f"{fmt((p['freq_khz'][1] or 0) / 1000 or None, 0)} |")
    w('')
    w('CPU figures are shares of one core (%) from each thread\'s time on a CPU. "tracks" is the four tracks\' audio '
      'threads together, where the reverbs run (T1 ROOM, T2 HALL, T3 PLATE, T4 SWELL then VAST); "workers" the Pd '
      'reverbs\' worker threads (they build IRs); "System" the app\'s threads of that name (where it makes plugins; '
      'the CLAP form builds its IR there); "USB bridges" alsa_in and alsa_out, which run in JACK\'s cycle, and '
      'whether alsa_out ran through the phase ("lost at": when the burst of xruns it quit in came). Memory in MiB.')
    w('')
    for r in res['runs']:
        if r.get('settle_xruns'):
            w(f"- run {r['tag']}: {r['settle_xruns']} xruns while it waited for JACK to settle, before the project "
              f"loaded" + (' (alsa_out quit then)' if all(bridge_share(p)[1] == 'off' for p in r.get('phases', []))
                           else ''))
    w('')

    # ---- per project ----
    projects = [p for p in (o.a, o.b, o.base) if p and any(r['project'] == p for r in runs)]
    keys = [('JACK load mean (%)', lambda p, g: p['load_mean'], True),
            ('JACK load p99 (%)', lambda p, g: p['load_p99'], False),
            ('JACK load max (%)', lambda p, g: p['load_max'], False),
            ('xrun callbacks per minute', lambda p, g: p['xruns'] / p['secs'] * 60, False),
            ('xrun events per minute', lambda p, g: events(p.get('xrun_at') or []) / p['secs'] * 60, True),
            ('alsa_out ran (share of the phase)', lambda p, g: bridge_share(p)[0], False),
            ('4 track threads', lambda p, g: g['tracks'], True),
            ('T1 (ROOM)', lambda p, g: g['track1'], True), ('T2 (HALL)', lambda p, g: g['track2'], True),
            ('T3 (PLATE)', lambda p, g: g['track3'], True), ('T4 (SWELL + VAST)', lambda p, g: g['track4'], True),
            ('app CPU (% of a core)', lambda p, g: p['app_total'], True),
            ('Pd workers', lambda p, g: g['workers'], False), ('System threads', lambda p, g: g['System'], False),
            ('GUI threads', lambda p, g: g['GUI'], False), ('other app threads', lambda p, g: g['other'], False),
            ('jackd', lambda p, g: p['jackd_total'], False),
            ('system busy (% of 4 cores)', lambda p, g: p['sys_busy_pct_of_4'], True)]

    def value(r, ph, f):
        p = next((p for p in r['phases'] if p['phase'] == ph), None)
        return None if p is None else f(p, group(p['app_cpu']))

    # pairs of an A and a B next to each other in the order run (each run in one pair at most)
    seq = [r for r in runs if r['project'] in (o.a, o.b)]
    pairs, k = [], 0
    while k < len(seq) - 1:
        if {seq[k]['project'], seq[k + 1]['project']} == {o.a, o.b}:
            ra, rb = (seq[k], seq[k + 1]) if seq[k]['project'] == o.a else (seq[k + 1], seq[k])
            pairs.append((ra, rb))
            k += 2
        else:
            k += 1

    def base_diff(proj, ph, f):
        va, vb = [value(r, ph, f) for r in runs if r['project'] == proj], \
                 [value(r, ph, f) for r in runs if r['project'] == o.base]
        ma, mb = mean(va), mean(vb)
        return None if ma is None or mb is None else ma - mb

    for ph in ('stopped', 'playing', 'load'):
        w(f'## Per project: {ph}')
        w('')
        cols = [f'{p.replace("S4T IR ", "")} (n={sum(r["project"] == p for r in runs)})' for p in projects]
        hb = o.base in projects
        w('| | ' + ' | '.join(cols) + f' | {o.a.replace("S4T IR ", "")} - {o.b.replace("S4T IR ", "")} '
          f'({len(pairs)} pairs): mean ± 95% CI (SD) | the same, alsa_out and order taken out |' +
          (f' {o.a.replace("S4T IR ", "")} - NONE | {o.b.replace("S4T IR ", "")} - NONE |' if hb else ''))
        w('|' + '---|' * (len(projects) + 3 + (2 if hb else 0)))
        for label, f, main_metric in keys:
            vals = {p: [value(r, ph, f) for r in runs if r['project'] == p] for p in projects}
            m, sd, half = ci([None if value(ra, ph, f) is None or value(rb, ph, f) is None
                              else value(ra, ph, f) - value(rb, ph, f) for ra, rb in pairs])
            d = '-' if m is None else f'{m:+.2f}' + ('' if half is None else f' ± {half:.2f} ({sd:.2f})')
            if half is not None and abs(m) > half:
                d = f'**{d}**'
            row = f"| {'**' + label + '**' if main_metric else label} | " + \
                ' | '.join(fmt_ms(vals[p], 2) for p in projects) + f' | {d} |'
            fr = None
            if not label.startswith('alsa_out'):
                fr = fit([(value(r, ph, f), [1.0 if r['project'] == o.a else 0.0,
                                             value(r, ph, lambda p, g: bridge_share(p)[0]), float(r['i'])])
                          for r in runs if r['project'] in (o.a, o.b)])
            fd = '-' if fr is None else f'{fr[0]:+.2f} ± {fr[1]:.2f}'
            if fr is not None and abs(fr[0]) > fr[1]:
                fd = f'**{fd}**'
            row += f' {fd} |'
            if hb:
                row += f' {fmt(base_diff(o.a, ph, f), 2)} | {fmt(base_diff(o.b, ph, f), 2)} |'
            w(row)
        w('')
    w(f'A difference in bold has a 95% confidence interval that leaves out 0: more than the runs\' own spread. The '
      f'pairs are runs next to each other in the order run, so a slow drift (the S-4 warming up) cancels. The '
      f'fit is a least-squares fit over every {o.a} and {o.b} run of the value on the form, the share of the phase '
      f'alsa_out ran, and the run\'s place in the order: the form\'s coefficient, with its 95% CI. alsa_out runs in '
      f'JACK\'s cycle and quit in some runs, not as often in both forms, so the paired difference in JACK\'s load '
      f'and xruns mixes the form with whether alsa_out ran; the fit separates them as far as 8 runs can. Xrun '
      f'events count callbacks within 50 ms once; a burst when alsa_out quits is one event.')
    w('')

    # memory
    w('## Memory')
    w('')
    w('The app\'s memory before the load and at the end of the load phase (MiB), and the difference: what the '
      'project with its plugins added. Pss shares out the pages the app shares with other processes, so it rises '
      'when alsa_out quits (about 3.5 MiB); runs where alsa_out changed between the two readings are left out of '
      'Pss. Rss does not depend on it.')
    w('')
    w('| project | Pss runs | Pss before | Pss loaded | Pss added | Rss added | MemAvailable fell by |')
    w('|---|---|---|---|---|---|---|')
    for pj in projects:
        before, after, rss, avail = [], [], [], []
        for r in runs:
            if r['project'] != pj:
                continue
            m0 = r.get('mem_before_load') or {}
            ld = next((p for p in r['phases'] if p['phase'] == 'load'), None)
            if not ld or not m0:
                continue
            m1 = ld['mem_end']
            if m0.get('rss_kb') and m1.get('rss_kb'):
                rss.append((m1['rss_kb'] - m0['rss_kb']) / 1024)
            if m0.get('avail_kb') and m1.get('avail_kb'):
                avail.append((m0['avail_kb'] - m1['avail_kb']) / 1024)
            if m0.get('pss_kb') and m1.get('pss_kb') and bridge_share(ld)[1] in ('on', 'off'):
                before.append(m0['pss_kb'] / 1024)
                after.append(m1['pss_kb'] / 1024)
        w(f'| {pj} | {len(before)} | {fmt_ms(before)} | {fmt_ms(after)} | '
          f'{fmt_ms([y - x for x, y in zip(before, after)])} | {fmt_ms(rss)} | {fmt_ms(avail)} |')
    w('')

    # plugins' own logs
    w('## The reverbs\' own logs')
    w('')
    w('Each plugin\'s settings and the IR it built must be the same in both forms (left: the first run\'s, checked '
      'against every other run of either form; the settings without what each form logs of its own: the Pd form\'s '
      'level knob, input and storage, the CLAP form\'s knobs line). The build time is the wall-clock time of making the IR: the Pd form '
      'makes its five at once on worker threads at a lower priority while the project loads, the CLAP form one '
      'after another as the app activates them. "Ready" counts from the load command, which spends some seconds '
      'walking the project browser first.')
    w('')
    per = {}
    for r in runs:
        for n in r['plugins']:
            per.setdefault(n.replace('_CLAP', ''), []).append((r, n, plugin_log(o.dir, r['tag'], n)))
    w(f'| plugin | IR (first run) | same settings and IR in every run | build ms: {o.a.replace("S4T IR ", "")} | '
      f'{o.b.replace("S4T IR ", "")} | ready s: {o.a.replace("S4T IR ", "")} | {o.b.replace("S4T IR ", "")} | '
      f'DSP CPU %: {o.a.replace("S4T IR ", "")} | {o.b.replace("S4T IR ", "")} |')
    w('|---|---|---|---|---|---|---|---|---|')
    for name in sorted(per):
        items = [(r, n, v) for r, n, v in per[name] if v]
        if not items:
            w(f'| {name} | no logs | | | | | | | |')
            continue
        ref = items[0][2]
        bad = [f"{r['tag']}" for r, n, v in items
               if (v['ir'], dsp_settings(v['settings'])) != (ref['ir'], dsp_settings(ref['settings']))]
        same = 'yes' if not bad else 'NO: runs ' + ', '.join(bad)

        def col(proj, key, nd):
            return fmt_ms([v[key] for r, n, v in items if r['project'] == proj], nd)

        def ready(proj):
            return fmt_ms([r.get('ready_s', {}).get(n) for r, n, v in items if r['project'] == proj], 1)
        w(f"| {name} | {(ref['ir'] or '-')[:90]} | {same} | {col(o.a, 'build_ms', 0)} | {col(o.b, 'build_ms', 0)} | "
          f"{ready(o.a)} | {ready(o.b)} | {col(o.a, 'dsp_cpu_pct', 2)} | {col(o.b, 'dsp_cpu_pct', 2)} |")
    w('')
    w('(DSP CPU is there only if the plugins ran with timing = on.)')
    w('')

    # ---- the recordings ----
    w('## The sound')
    w('')
    wavs = {r['tag']: os.path.join(o.dir, f"run{r['tag']}.wav") for r in runs
            if r.get('rec_ok') and os.path.exists(os.path.join(o.dir, f"run{r['tag']}.wav"))}
    audio = {i: read_wav(p) for i, p in sorted(wavs.items())}
    proj = {r['tag']: r['project'] for r in runs}
    spacing, rep_at = {}, {}
    for i, x in audio.items():
        on = onset(x)
        cl = clicks(x)
        spacing[i] = list(np.diff(cl))
        rep_at[i] = [(k - (on or 0)) / SR for k in repeats(x)]
        w(f"- run {i} ({proj[i]}): {x.shape[0] / SR:.2f} s, {x.shape[1]} channels, PLAY heard at "
          f"{'-' if on is None else f'{on / SR:.3f} s'}; peak {np.max(np.abs(x)):.3f}; clicks "
          f"{', '.join(str(int(d)) for d in spacing[i])} samples apart; periods held twice: "
          + (', '.join(f'{t:.2f}' for t in rep_at[i]) + ' s after PLAY' if rep_at[i] else 'none'))
    w('')
    allsp = [int(d) for v in spacing.values() for d in v]
    if allsp:
        w(f'The clicks come every 2 s (96,000 samples), but {min(allsp):,} to {max(allsp):,} samples apart from one '
          f'to the next, differently in each run: only the first click lines up to the sample between runs. A '
          f'period held twice is a 256-frame JACK period whose first half equals the next one\'s on every track '
          f'with signal: the period before it was lost, as an xrun can leave. The recorder is a Python JACK client in '
          f'JACK\'s cycle, so they may be the recording\'s and not the S-4\'s own output.')
        w('')
    w('Each pair of runs lined up on the first click, from just before PLAY to just before the second click (about '
      '2 s): how far the second run is from the first, per track, in dB under the first\'s RMS (lower is closer: '
      'identical recordings give -240). Where a track lines up better on its own, its lag (frames) and the '
      'difference then follow in brackets. Then the largest sample difference; the glitches: 256-frame blocks (a '
      'JACK period) where the difference, against the block\'s own level, stands 30 dB over the other blocks\' and '
      'above -40 dB, as a period held twice leaves (where there are any, the difference without them follows the '
      'slash); and the largest difference over third-octave bands (50 Hz-16 kHz, down to 60 dB under the '
      'loudest of either, quieter ones counted at that floor), over the four tracks, without the glitches.')
    w('')
    w('| runs | projects | T1 | T2 | T3 | T4 | largest difference | glitches | bands: largest dB |')
    w('|---|---|---|---|---|---|---|---|---|')
    ids = sorted(audio)
    summary = {}
    for k, i in enumerate(ids):
        for j in ids[k + 1:]:
            r = null(audio[i], audio[j])
            kind = ' / '.join(sorted({proj[i], proj[j]})) if proj[i] != proj[j] else proj[i] + ' twice'
            if r is None:
                w(f'| {i}-{j} | {kind} | could not line up | | | | | | |')
                continue
            tr = r['tracks']
            bd = max(t['bands_db'] for t in tr)
            for t in tr:
                summary.setdefault(kind, {}).setdefault(t['track'], []).append(
                    (t['clean_db'], t['own_db'], t['lag'], r['glitches'], bd))
            cells = [f"{t['diff_db']:.1f}" + (f" ({t['lag']:+d}: {t['own_db']:.1f})" if t['lag'] else '') +
                     (f" / {t['clean_db']:.1f}" if r['glitches'] else '') for t in tr]
            gl = f"{r['glitches']} at {', '.join(f'{v:.2f}' for v in r['glitch_at'])} s" if r['glitches'] else '-'
            w(f"| {i}-{j} | {kind} | " + ' | '.join(cells) +
              f" | {max(t['max_abs_diff'] for t in tr):.2e} | {gl} | {bd:.3f} |")
    w('')
    if summary:
        w('In short, per kind of pair: the median difference per track without the glitches (dB under the signal), '
          'and where the track lines up better on its own, the median lag (frames) and difference then; how many of '
          'the pairs had a glitch; and the band differences\' median and largest.')
        w('')
        w('| pairs | n | T1 | T2 | T3 | T4 | with glitches | bands dB: median | largest |')
        w('|---|---|---|---|---|---|---|---|---|')
        for kind, tr in sorted(summary.items()):
            cells = []
            for t in sorted(tr):
                d = float(np.median([v[0] for v in tr[t]]))
                lags = [v[2] for v in tr[t]]
                cell = f'{d:.1f}'
                if any(lags):
                    cell += f' ({float(np.median([abs(l) for l in lags])):+.0f}: {float(np.median([v[1] for v in tr[t]])):.1f})'
                cells.append(cell)
            bds = [v[4] for v in tr[1]]
            w(f'| {kind} | {len(tr[1])} | ' + ' | '.join(cells) + f' | {sum(v[3] > 0 for v in tr[1])} | '
              f'{float(np.median(bds)):.3f} | {max(bds):.3f} |')
        w('')
    w('Each run\'s level per track: RMS dBFS over the recording from PLAY, and over the first click\'s 2 s.')
    w('')
    w('| run | project | T1 | T2 | T3 | T4 | first click: T1 | T2 | T3 | T4 |')
    w('|---|---|---|---|---|---|---|---|---|---|')
    for i in ids:
        x = audio[i]
        on = onset(x) or 0
        cl = clicks(x)
        end = cl[1] - 16 if len(cl) > 1 else len(x)
        lv = [20 * math.log10(max(math.sqrt(float(np.mean(x[on:, 2 * t:2 * t + 2] ** 2))), 1e-12))
              for t in range(x.shape[1] // 2)]
        l1 = [20 * math.log10(max(math.sqrt(float(np.mean(x[on:end, 2 * t:2 * t + 2] ** 2))), 1e-12))
              for t in range(x.shape[1] // 2)]
        w(f'| {i} | {proj[i]} | ' + ' | '.join(f'{v:.1f}' for v in lv) + ' | ' + ' | '.join(f'{v:.1f}' for v in l1)
          + ' |')
    w('')

    text = '\n'.join(lines) + '\n'
    print(text)
    if o.out:
        with open(o.out, 'w', encoding='utf-8', newline='\n') as f:
            f.write(text)


if __name__ == '__main__':
    main()
