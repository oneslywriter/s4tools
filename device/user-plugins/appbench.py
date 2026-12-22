#!/usr/bin/env python3
"""Measure projects in the S-4 app the same way each time, to compare them (the S4T IR PD and S4T IR CLAP
reverbs, for one): on the S-4, Python 3 with no extra modules.

    python3 appbench.py --out DIR [--runs "S4T IR NONE,S4T IR PD,S4T IR CLAP,..."] [--install DIR]
                        [--load-s 30] [--settle-s 15] [--stopped-s 60] [--playing-s 60] [--tail-s 12]
                        [--rec-s 12] [--ports P,P,...] [--logs GLOB] [--quiet-s 180] [--wait-max-s 7200]
                        [--retries 2] [--keep-shim]

Each run starts from a fresh app: panel-shim's shimctl.sh start restarts it (an unsaved project is lost). Once the
app has settled (its USB audio check has run, and no xrun for 10 s), a run goes through these phases; if the USB
bridge alsa_out quit while it settled (it can, in a burst of xruns), the run is an error and runs again, as alsa_out
runs in JACK's cycle and every run should start with it. It can still quit later, under load: runs.json shows it in
each phase's bridges, and appbench_report.py takes it into account.

  load     s4panel.py loads the project through the project browser. The phase lasts until every plugin's log
           says it is ready, then SETTLE_S more, and at least LOAD_S from the command. A load that fails twice,
           or a plugin that isn't ready within 90 s, makes the run an error (run again, see RETRIES).
  stopped  STOPPED_S seconds, the transport stopped
  playing  PLAY (a tap of note 24 on channel 16), PLAYING_S seconds playing
  record   STOP, TAIL_S seconds for the reverbs to die away, then REC_S seconds of PORTS recorded with jackrec.py
           (beside this script), PLAY at 0.5 s and STOP at the end; it writes DIR/runNN.wav, which takes a while
           and counts in this phase. Not for comparing CPU: jackrec runs Python in the audio cycle.

For each phase it records JACK's DSP load every 100 ms and the xruns (a JACK client with no ports, as jackload.py
does), the CPU time of each of the app's threads, summed by thread name (jack_track1-4, the Pd reverbs' irhall_wk
and the like, System, GUI...), of jackd, of the USB audio bridges (alsa_in, alsa_out: they run in JACK's cycle)
and of the whole system (/proc/<pid>/task/<tid>/schedstat, in ns, and /proc/stat), the app's memory (VmRSS, Pss
from smaps_rollup, MemAvailable), the SoC's temperature and clock, and the firmware's throttle flags. It checks at
each step that the app is the same process (its start time), and the run is an error if not.

Someone using the S-4 is never cut off: before each run, and before it starts the stock app at the end, it waits
until nobody has turned a knob or pressed a button on it for QUIET_S seconds (the app logs each one), for at most
WAIT_MAX_S, and stops there if they keep on (the app with the shim left running). Listening without touching
anything doesn't count as using it. A run is "disturbed" if someone touched the S-4 after the load, or if a
plugin's log shows its knobs moved or something failed; a disturbed or failed run runs again, at most RETRIES
times.

--install DIR copies DIR/<folder>/<file> into /data/PLUGINS/<folder>/ right after the first restart, while the
fresh app has no project and so no plugin loaded (it never lets go of a loaded .clap or .pd_linux), then checks
each file's MD5. Put every folder the projects use there: identical files are only checked, and runs.json keeps
all the MD5s, so it shows which builds were measured.

Run the projects in an order that cancels a drift, the same number of each, with a baseline at both ends: the
default is N P C C P C P P C N, four of each form. DIR should be on /data, not /tmp (RAM): each WAV is about 14 MB.
At the end it starts the stock app again (shimctl.sh stop) unless --keep-shim. Needs panel-shim's files in
/tmp/s4shim (shimctl.sh, s4panel.py, s4shim.so and the rest: see device/panel-shim) and the Launcher. Start it
with nohup (or setsid) so that it outlives the SSH session, and leave the S-4 alone while it runs (about 7 min a
run). appbench_report.py reads DIR on a computer.
"""
import argparse
import ctypes as C
import glob
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
SHIM = '/tmp/s4shim'
# shimctl.sh restarts the app, which must not inherit this tool's memory cap and OOM setting (cap_memory)
SHIMCTL = ['sh', '-c', 'ulimit -v unlimited; echo 0 >/proc/$$/oom_score_adj; exec sh "$@"', 'sh', f'{SHIM}/shimctl.sh']
TORSO = '/tmp/torso'
PROJECTS = '/data/PROJECTS'
PLUGINS = '/data/PLUGINS'
THROTTLED = '/sys/devices/platform/soc/soc:firmware/get_throttled'
DEFAULT_RUNS = ','.join('S4T IR ' + {'N': 'NONE', 'P': 'PD', 'C': 'CLAP'}[c] for c in 'NPCCPCPPCN')
DEFAULT_PORTS = ','.join(f'track{t}:out_{c}' for t in range(1, 5) for c in (1, 2))
READY_MAX_S = 90
# a plugin is ready when its log says so: the Pd form ("first IR (...)") or the CLAP form ("activate ... built in")
READY = re.compile(r'first IR \(|activate .* built in')
# a plugin's log after it is ready: its knobs moved (Pd: "knobs:", "new IR", the project's values applied; CLAP:
# "a knob sent"), or something went wrong
PLUGIN_FLAGS = re.compile(r"knobs:|new IR|knob values \(applied\)|a knob sent|FAILED|couldn't|out of memory|"
                          r"Pd runs at|hadn't taken")
# someone at the S-4: what the app logs for a knob turned or a button pressed (the shim's own presses log the same)
TOUCH = re.compile(r'KnobTurned|Knob turned|ButtonPressed|Button (?:long |double )?pressed')
LOG_TIME = re.compile(r'^(\d\d):(\d\d):(\d\d\.\d+) ')

jack = C.CDLL('libjack.so.0')
XRUN = C.CFUNCTYPE(C.c_int, C.c_void_p)
for _name, _res, _args in [
    ('jack_client_open', C.c_void_p, [C.c_char_p, C.c_int, C.POINTER(C.c_int)]),
    ('jack_set_xrun_callback', C.c_int, [C.c_void_p, XRUN, C.c_void_p]),
    ('jack_activate', C.c_int, [C.c_void_p]),
    ('jack_deactivate', C.c_int, [C.c_void_p]),
    ('jack_client_close', C.c_int, [C.c_void_p]),
    ('jack_cpu_load', C.c_float, [C.c_void_p]),
]:
    _f = getattr(jack, _name)
    _f.restype, _f.argtypes = _res, _args


class AppGone(RuntimeError):
    pass


def log(msg):
    print(time.strftime('%H:%M:%S ') + msg, flush=True)


def read(path, default=''):
    try:
        with open(path, errors='replace') as f:
            return f.read()
    except OSError:
        return default


def tail(path, size=1 << 20):
    """The last size bytes of a file, whole lines only."""
    try:
        with open(path, 'rb') as f:
            f.seek(0, 2)
            n = f.tell()
            f.seek(max(0, n - size))
            data = f.read().decode(errors='replace')
    except OSError:
        return ''
    return data if n <= size else data.partition('\n')[2]


def pidof(name):
    r = subprocess.run(['pidof', name], capture_output=True, text=True)
    pids = r.stdout.split()
    return int(pids[0]) if pids else None


def started(pid):
    """A process's start time (clock ticks after boot), to tell it from a later one with the same name."""
    f = read(f'/proc/{pid}/stat').rpartition(')')[2].split()
    return int(f[19]) if len(f) > 19 else None


def wait_for(cond, secs, step=0.25):
    t0 = time.monotonic()
    while time.monotonic() - t0 < secs:
        v = cond()
        if v:
            return v
        time.sleep(step)
    return None


def sod(t=None):
    """Seconds of the day (UTC, as the app's log has them) of time.time() or of t."""
    return (time.time() if t is None else t) % 86400


def touches(path, a, b):
    """The times (seconds of the day) of the knob turns and button presses path logs from a to b. Reads the
    log's last MB only, so a day-old line at the same time of day isn't in it."""
    out, span = [], (b - a) % 86400
    for line in tail(path).splitlines():
        m = LOG_TIME.match(line)
        if m and TOUCH.search(line):
            t = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
            if (t - a) % 86400 <= span:
                out.append(round(t, 2))
    return out


def wait_quiet(o, since, wait_max=None):
    """Waits until nobody has touched the S-4 for o.quiet_s seconds, counting only touches after since (seconds of
    the day: the end of this script's own presses; None for none). False if they kept on for wait_max."""
    wait_max = o.wait_max_s if wait_max is None else wait_max
    t0, said = time.monotonic(), None
    while True:
        now = sod()
        a = (now - o.quiet_s) % 86400
        if since is not None and (now - since) % 86400 < o.quiet_s:
            a = since
        got = touches(os.path.join(TORSO, 'latest', 'torso.log'), a, now)
        if not got:
            return True
        waited = time.monotonic() - t0
        if waited > wait_max:
            return False
        if said is None or waited - said >= 60:
            log(f'  someone is using the S-4 (last touch {(now - got[-1]) % 86400:.0f} s ago): waiting')
            said = waited
        time.sleep(10)


def md5(path):
    h = hashlib.md5()
    with open(path, 'rb') as f:
        for b in iter(lambda: f.read(1 << 20), b''):
            h.update(b)
    return h.hexdigest()


def install(src, app):
    """Copies src/<folder>/<file> to /data/PLUGINS/<folder>/<file> where they differ, unless the app has a file of
    that folder mapped; checks each copy's MD5. Returns ({path: md5}, [what it copied])."""
    maps = read(f'/proc/{app}/maps')
    sums, done = {}, []
    for folder in sorted(os.listdir(src)):
        for name in sorted(os.listdir(os.path.join(src, folder))):
            s, d = os.path.join(src, folder, name), os.path.join(PLUGINS, folder, name)
            want = md5(s)
            if not (os.path.exists(d) and md5(d) == want):
                if f'{PLUGINS}/{folder}/' in maps:
                    raise RuntimeError(f'the app has {folder} loaded: not copying {name}')
                os.makedirs(os.path.dirname(d), exist_ok=True)
                shutil.copyfile(s, d)
                os.sync()
                if md5(d) != want:
                    raise RuntimeError(f'{d} differs from {s} after copying')
                done.append(f'{folder}/{name}')
            sums[f'{folder}/{name}'] = want
    return sums, done


class JackMonitor:
    """A JACK client with no ports: the xruns as they happen, and JACK's DSP load every 100 ms."""

    def __init__(self):
        st = C.c_int()
        self.c = jack.jack_client_open(b'appbench', 0x01, C.byref(st))  # JackNoStartServer
        if not self.c:
            raise OSError(f'jack_client_open failed ({st.value:#x})')
        self.xruns, self.loads, self.stop = [], [], False
        self.cb = XRUN(self._xrun)  # kept: ctypes doesn't keep the callback alive
        jack.jack_set_xrun_callback(self.c, self.cb, None)
        if jack.jack_activate(self.c):
            raise OSError('jack_activate failed')
        self.th = threading.Thread(target=self._sample, daemon=True)
        self.th.start()

    def _xrun(self, _arg):
        self.xruns.append(time.monotonic())
        return 0

    def _sample(self):
        while not self.stop:
            time.sleep(0.1)
            self.loads.append((time.monotonic(), jack.jack_cpu_load(self.c)))

    def window(self, t0, t1):
        xr = [round(t - t0, 3) for t in self.xruns if t0 <= t < t1]
        ld = sorted(v for t, v in self.loads if t0 <= t < t1)
        q = (lambda p: round(ld[min(len(ld) - 1, int(p * len(ld)))], 2)) if ld else (lambda p: None)
        return {'xruns': len(xr), 'xrun_at': xr, 'load_n': len(ld),
                'load_mean': round(sum(ld) / len(ld), 2) if ld else None,
                'load_p50': q(0.5), 'load_p95': q(0.95), 'load_p99': q(0.99), 'load_max': ld[-1] if ld else None}

    def last_xrun(self):
        return self.xruns[-1] if self.xruns else None

    def close(self):
        self.stop = True
        self.th.join()
        jack.jack_deactivate(self.c)
        jack.jack_client_close(self.c)


def threads(pid):
    """{tid: (name, ns on a CPU)} for every thread of pid."""
    out = {}
    if not pid:
        return out
    try:
        tids = os.listdir(f'/proc/{pid}/task')
    except OSError:
        return out
    for tid in tids:
        s = read(f'/proc/{pid}/task/{tid}/schedstat').split()
        if s:
            out[int(tid)] = (read(f'/proc/{pid}/task/{tid}/comm').strip(), int(s[0]))
    return out


def by_name(a, b, secs):
    """Each thread name's CPU time between two snapshots, as a share of one core (%). A thread that started in
    between counts from its start; one that ended in between is lost (none of the app's long-lived ones do)."""
    agg = {}
    for tid, (name, ns) in b.items():
        agg[name] = agg.get(name, 0) + ns - (a[tid][1] if tid in a else 0)
    return {k: round(v / 1e9 / secs * 100, 3) for k, v in sorted(agg.items())}


def cpu_stat():
    v = [int(x) for x in read('/proc/stat').split('\n')[0].split()[1:]]
    idle = v[3] + (v[4] if len(v) > 4 else 0)
    return sum(v), idle


def memory(pid):
    st, roll, mi = read(f'/proc/{pid}/status'), read(f'/proc/{pid}/smaps_rollup'), read('/proc/meminfo')

    def g(text, key):
        m = re.search(rf'^{key}:\s+(\d+)', text, re.M)
        return int(m.group(1)) if m else None
    return {'rss_kb': g(st, 'VmRSS'), 'pss_kb': g(roll, 'Pss'), 'avail_kb': g(mi, 'MemAvailable')}


class App:
    """The app process of this run; snap() fails if it has gone or been replaced."""

    def __init__(self, pid):
        self.pid, self.start = pid, started(pid)
        self.jackd = pidof('jackd')

    def check(self):
        if started(self.pid) != self.start:
            raise AppGone('the app quit or restarted during the run')

    def snap(self):
        self.check()
        temp = read('/sys/class/thermal/thermal_zone0/temp').strip()
        freq = read('/sys/devices/system/cpu/cpu0/cpufreq/scaling_cur_freq').strip()
        thr = read(THROTTLED).strip()
        bridges = {n: pidof(n) for n in ('alsa_in', 'alsa_out')}
        s = {'t': time.monotonic(), 'app': threads(self.pid), 'jackd': threads(self.jackd),
             'bridges': bridges, 'bridge_threads': {n: threads(p) for n, p in bridges.items()},
             'stat': cpu_stat(), 'mem': memory(self.pid),
             'temp_c': int(temp) / 1000 if temp.isdigit() else None,
             'freq_khz': int(freq) if freq.isdigit() else None, 'throttled': thr or None}
        self.check()
        return s


def phase(name, a, b, mon):
    secs = b['t'] - a['t']
    app = by_name(a['app'], b['app'], secs)
    tot, idle = b['stat'][0] - a['stat'][0], b['stat'][1] - a['stat'][1]
    br = {n: round(sum(by_name(a['bridge_threads'][n], b['bridge_threads'][n], secs).values()), 2)
          for n in a['bridges']}
    out = {'phase': name, 'secs': round(secs, 2), **mon.window(a['t'], b['t']),
           'app_cpu': app, 'app_total': round(sum(app.values()), 2),
           'jackd_total': round(sum(by_name(a['jackd'], b['jackd'], secs).values()), 2),
           'bridges': [a['bridges'], b['bridges']],
           'bridges_ok': all(a['bridges'][n] and a['bridges'][n] == b['bridges'][n] for n in a['bridges']),
           'bridge_cpu': br,
           'sys_busy_pct_of_4': round((tot - idle) / tot * 100, 2) if tot else None,
           'mem_end': b['mem'], 'temp_c': [a['temp_c'], b['temp_c']], 'freq_khz': [a['freq_khz'], b['freq_khz']],
           'throttled': [a['throttled'], b['throttled']]}
    log(f'  {name}: {secs:.0f} s, load {out["load_mean"]}% (p99 {out["load_p99"]}), {out["xruns"]} xruns, '
        f'app {out["app_total"]}% of a core, {b["temp_c"]} C' + ('' if out['bridges_ok'] else ', a USB bridge gone'))
    return out


def plugin_names(project):
    """The plugins a project uses: the folder names in its plugin_path entries."""
    text = read(os.path.join(PROJECTS, project + '.s4project', 'project.json'))
    return sorted(set(re.findall(r'"plugin_path"\s*:\s*"[^"]*/([^"/]+)\.torsoplugin"', text)))


def ready_times(names, t_cmd, secs):
    """Polls the plugins' logs until each says it is ready, for at most secs from t_cmd: {name: seconds}."""
    got = {}
    while time.monotonic() - t_cmd < secs and len(got) < len(names):
        for n in names:
            if n not in got and READY.search(read(f'/tmp/{n}.log')):
                got[n] = round(time.monotonic() - t_cmd, 2)
        time.sleep(0.05)
    return got


def tap_play():
    """PLAY or STOP: a tap of note 24 on channel 16."""
    sys.path.insert(0, HERE)
    from jackrec import Seq
    s = Seq()
    s.note(True, 16, 24, 127)
    time.sleep(0.02)
    s.note(False, 16, 24, 0)


def sh(args, timeout):
    try:
        r = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired as e:
        return -1, f'timed out after {timeout} s: {e}'
    return r.returncode, (r.stdout + r.stderr)[-3000:]


def restart():
    """A fresh app with the shim: (its torso.log, its pid), once it has read its settings."""
    old = os.path.realpath(os.path.join(TORSO, 'latest'))
    rc, out = sh(SHIMCTL + ['start'], 120)
    if rc:
        raise RuntimeError('shimctl.sh start failed: ' + out)

    def up():
        cur = os.path.realpath(os.path.join(TORSO, 'latest'))
        p = os.path.join(cur, 'torso.log')
        pid = pidof('S4')
        if cur != old and pid and 'Loaded from /data/settings.json' in read(p):
            return p, pid
        return None
    got = wait_for(up, 90)
    if not got:
        raise RuntimeError("the app didn't start (no new torso.log with its settings)")
    time.sleep(2)  # the wrapper starts it again if it aborts at once ('Could not set videomode')
    if up() != got:
        got = wait_for(up, 60)
        if not got:
            raise RuntimeError("the app didn't stay up")
    if 's4shim' not in read(f'/proc/{got[1]}/maps'):
        raise RuntimeError('the app runs without the shim')
    return got


def flags_of(path):
    """The lines of a plugin's log after it was ready that show its knobs moved or something went wrong."""
    lines = read(path).splitlines()
    k = next((i for i, l in enumerate(lines) if READY.search(l)), len(lines))
    return [l[:200] for l in lines[k + 1:] if PLUGIN_FLAGS.search(l)]


def run(i, project, o, out, tag, state):
    rec = {'i': i, 'tag': tag, 'project': project, 'plugins': plugin_names(project)}
    log(f'run {tag}: {project} ({", ".join(rec["plugins"]) or "no plugins"})')
    t = time.monotonic()
    applog, pid = restart()
    app = App(pid)
    rec['restart_s'] = round(time.monotonic() - t, 1)
    rec['pid'] = pid
    if o.install and not state.get('installed'):
        state['md5'], copied = install(o.install, pid)
        state['installed'] = True
        rec['installed'] = copied
        log(f'  installed {len(copied)} files: {", ".join(copied) or "all were the same already"}')
    usb = wait_for(lambda: 'alsa_out is' in read(f'{SHIM}/usb.log') and read(f'{SHIM}/usb.log'), 180)
    if usb and 'gone' in usb:  # it restarts S4-jack-utils: let that finish
        wait_for(lambda: pidof('alsa_out'), 30)
        time.sleep(3)
    rec['usb'] = (usb or 'no verdict in 180 s').strip()[-200:]
    mon = JackMonitor()
    try:
        t_q = time.monotonic()
        wait_for(lambda: time.monotonic() - max(t_q, mon.last_xrun() or 0) >= 10, 120, 0.5)
        app.check()
        rec['settle_s'] = round(time.monotonic() - t, 1)
        rec['settle_xruns'] = len(mon.xruns)
        if not pidof('alsa_out'):  # it quit in a burst of xruns: JACK's load would read lower all through the run
            raise RuntimeError(f"alsa_out quit before the load ({rec['settle_xruns']} xruns while settling)")
        for f in glob.glob(o.logs):
            os.remove(f)
        rec['clock'] = {'real': time.time(), 'mono': time.monotonic()}  # to put the logs' clocks together
        rec['mem_before_load'] = memory(pid)
        phases = []
        s0 = app.snap()
        t_cmd = time.monotonic()
        ok = False
        for attempt in range(2):
            rc, txt = sh(['python3', f'{SHIM}/s4panel.py', 'load', project], 90)
            ok = rc == 0 and f'loaded {project}' in txt
            rec['load_out'] = txt[-600:]
            if ok:
                break
            log('  the load failed' + ('; trying once more' if not attempt else ''))
            time.sleep(3)
        state['own_until'] = sod()  # the script's last press; after it, a touch is someone else's
        t_free = sod() + 2
        rec['load_cmd_s'] = round(time.monotonic() - t_cmd, 2)
        if not ok:
            raise RuntimeError('the project did not load: ' + rec['load_out'][-200:])
        rec['ready_s'] = ready_times(rec['plugins'], t_cmd, READY_MAX_S)
        missing = sorted(set(rec['plugins']) - set(rec['ready_s']))
        if missing:
            raise RuntimeError(f'not ready in {READY_MAX_S} s: {", ".join(missing)}')
        t_ready = t_cmd + max(rec['ready_s'].values(), default=rec['load_cmd_s'])
        time.sleep(max(0.0, max(t_cmd + o.load_s, t_ready + o.settle_s) - time.monotonic()))
        s1 = app.snap()
        phases.append(phase('load', s0, s1, mon))
        time.sleep(o.stopped_s)
        s2 = app.snap()
        phases.append(phase('stopped', s1, s2, mon))
        tap_play()  # PLAY
        time.sleep(o.playing_s)
        s3 = app.snap()
        phases.append(phase('playing', s2, s3, mon))
        tap_play()  # STOP
        time.sleep(o.tail_s)
        wav = os.path.join(out, f'run{tag}.wav')
        avail = memory(pid)['avail_kb'] or 0
        args = ['python3', os.path.join(HERE, 'jackrec.py'), '--ports', o.ports, '--seconds', str(o.rec_s),
                '--tap', '16:24@0.5', '--tap', f'16:24@{o.rec_s - 0.3}']
        if avail > 150000:
            args += ['--out', wav]
        else:
            log(f'  only {avail // 1024} MB of memory left: recording without a WAV')
        rc, txt = sh(args, o.rec_s + 240)
        rec['rec_ok'], rec['rec_out'] = rc == 0 and os.path.exists(wav), txt[-1500:]
        s4 = app.snap()
        phases.append(phase('record', s3, s4, mon))
        rec['phases'] = phases
        rec['touches'] = touches(applog, t_free, sod())
    finally:
        mon.close()
    for f in glob.glob(o.logs):
        shutil.copy(f, os.path.join(out, f'run{tag}_{os.path.basename(f)}'))
    rec['plugin_flags'] = {n: fl for n in rec['plugins'] if (fl := flags_of(f'/tmp/{n}.log'))}
    rec['disturbed'] = bool(rec['touches'] or rec['plugin_flags'])
    if rec['touches']:
        log(f'  someone touched the S-4 during the run ({len(rec["touches"])} times)')
    for n, fl in rec['plugin_flags'].items():
        log(f'  {n}: {fl[0]}' + (f' (and {len(fl) - 1} more)' if len(fl) > 1 else ''))
    lines = read(applog).splitlines()
    start = next((k for k, l in enumerate(lines) if 'Loading project from' in l), 0)
    keep = [l for l in lines[start:] if 'ModMappingState' not in l and 'Shader loaded' not in l]
    with open(os.path.join(out, f'run{tag}_torso.log'), 'w') as f:
        f.write('\n'.join(keep[-5000:]) + '\n')
    rec['app_xrun_lines'] = sum('xrun' in l.lower() for l in keep)
    return rec


def restore(result):
    """The stock app again; checked."""
    for attempt in range(2):
        rc, out = sh(SHIMCTL + ['stop'], 150)
        pid = wait_for(lambda: pidof('S4'), 60)
        ok = rc == 0 and pid and 's4shim' not in read(f'/proc/{pid}/maps')
        log(f'starting the stock app again: {"done" if ok else "FAILED: " + out[-300:]}')
        if ok:
            result['restored'] = True
            return
    result['restored'] = False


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


def main():
    cap_memory(384, jack=True)
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', required=True)
    ap.add_argument('--runs', default=DEFAULT_RUNS)
    ap.add_argument('--install')
    ap.add_argument('--load-s', type=float, default=30)
    ap.add_argument('--settle-s', type=float, default=15)
    ap.add_argument('--stopped-s', type=float, default=60)
    ap.add_argument('--playing-s', type=float, default=60)
    ap.add_argument('--tail-s', type=float, default=12)
    ap.add_argument('--rec-s', type=float, default=12)
    ap.add_argument('--ports', default=DEFAULT_PORTS)
    ap.add_argument('--logs', default='/tmp/S4T_IR*.log')
    ap.add_argument('--quiet-s', type=float, default=180)
    ap.add_argument('--wait-max-s', type=float, default=7200)
    ap.add_argument('--retries', type=int, default=2)
    ap.add_argument('--keep-shim', action='store_true')
    o = ap.parse_args()
    runs = [r.strip() for r in o.runs.split(',') if r.strip()]
    for r in sorted(set(runs)):
        if not os.path.isdir(os.path.join(PROJECTS, r + '.s4project')):
            sys.exit(f'no {PROJECTS}/{r}.s4project')
    if not os.path.exists(f'{SHIM}/shimctl.sh'):
        sys.exit(f'no {SHIM}/shimctl.sh: copy device/panel-shim there first')
    if o.install and not os.path.isdir(o.install):
        sys.exit(f'no {o.install}')
    os.makedirs(o.out, exist_ok=True)
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))  # a kill still runs the finally below
    result = {'args': vars(o), 'started': time.time(), 'runs': []}
    path = os.path.join(o.out, 'runs.json')
    state = {'own_until': None}
    flags = {'restarted': False, 'in_use': False}

    def save():
        result['md5'] = state.get('md5')
        try:
            with open(path, 'w') as f:
                json.dump(result, f, indent=1)
        except OSError as e:
            log(f"couldn't write {path}: {e}")
    try:
        for i, project in enumerate(runs, 1):
            for attempt in range(o.retries + 1):
                tag = f'{i:02d}' + ('' if not attempt else 'abcdefgh'[attempt - 1])
                if not wait_quiet(o, state['own_until']):
                    log(f'someone has used the S-4 for {o.wait_max_s:.0f} s: stopping here, the app left as it is')
                    result['stopped_early'] = f'before run {tag}: the S-4 was in use'
                    flags['in_use'] = True
                    return
                flags['restarted'] = True
                try:
                    rec = run(i, project, o, o.out, tag, state)
                except Exception as e:  # a failed run runs again
                    log(f'  run {tag} failed: {e!r}')
                    rec = {'i': i, 'tag': tag, 'project': project, 'error': repr(e)}
                    if o.install and not state.get('installed'):
                        result['runs'].append(rec)
                        result['stopped_early'] = 'the install failed'
                        return
                result['runs'].append(rec)
                save()
                if 'error' not in rec and not rec.get('disturbed'):
                    break
                for wav in glob.glob(os.path.join(o.out, f'run{tag}.wav')):
                    os.remove(wav)  # only the good runs' WAVs are kept
    finally:
        try:
            if flags['restarted'] and not o.keep_shim and not flags['in_use']:
                if wait_quiet(o, state['own_until']):
                    restore(result)
                else:
                    log('the S-4 is in use: the app with the shim left running (shimctl.sh stop restores it)')
        except BaseException as e:
            log(f'restoring the stock app: {e!r}')
        result['ended'] = time.time()
        save()
        log(f'wrote {path}')


if __name__ == '__main__':
    main()
