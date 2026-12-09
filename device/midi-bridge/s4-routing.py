#!/usr/bin/env python3
# Ported from Audio Routing in s4launcher by desolationjones (https://github.com/desolationjones/s4launcher), under the MIT License:
#
# MIT License
#
# Copyright (c) 2026 desolationjones
#
# Permission is hereby granted, free of charge, to any person obtaining a copy
# of this software and associated documentation files (the "Software"), to deal
# in the Software without restriction, including without limitation the rights
# to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
# copies of the Software, and to permit persons to whom the Software is
# furnished to do so, subject to the following conditions:
#
# The above copyright notice and this permission notice shall be included in all
# copies or substantial portions of the Software.
#
# THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
# IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
# FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
# AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
# LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
# OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
# SOFTWARE.
"""s4-routing: keeps the S-4's USB audio channels connected as routing.conf says, for s4tools' audio routing. Ported
from the Launcher's audio-routing-service (service.cpp).

A JACK client with no audio ports and no process callback, so JACK keeps it out of the audio cycle: it costs the
S-4's audio nothing, and the process is at normal priority. JACK tells it when ports appear or connections change
(the S-4 app connects its own way whenever it starts or its USB audio comes back); 150 ms later it puts the table back.
Connects that fail are tried again (250 ms, doubling to 5 s). More than 300 changes in 10 s means another program
keeps changing the same connections: it then waits 5 s. When it finds the Launcher's own Audio Routing service
running while it keeps a table, it puts the channels it set back as the S-4 app connects them, once (that service then
puts its own rules in place), and changes nothing more while that service runs.

    s4-routing.py --conf PATH --parent PID   the service: MIDI feedback (routectl.py) starts it, writes commands to
                                             its stdin and reads its answers on stdout
    s4-routing.py --restore --conf PATH      puts each channel the table names back as the S-4 app connects it,
                                             once (when MIDI feedback is removed)

Commands on stdin, one per line:
    apply V1 .. V20   saves the table (routectl.save), answers "applied ok" or "applied fail WHY", then keeps it
    off               puts every channel it set back as the S-4 app connects it, and exits
    (end of input)    exits, leaving the connections as they are
On stdout, also: "state NAME N" whenever it changes. NAME: launcher, waiting, paused, keeping, idle; N: the rules not
in place (keeping only). The log goes to stderr (MIDI feedback's log, /tmp/s4-midi-bridge.log).

Untested on the S-4: this has only run on a computer, in test_bridge.py, with a fake JACK.
"""
import argparse
import collections
import ctypes
import errno
import os
import select
import signal
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import routectl  # noqa: E402

NAME = "s4-routing"  # the JACK client


def log(*a):
    print("s4-routing:", *a, file=sys.stderr, flush=True)


# ---------------------------------------------------------------- JACK

class Jack:
    """libjack through ctypes: a client with no ports. Its callbacks run in JACK's notification thread, so they only
    set a flag and write to the wake pipe; every call into libjack happens in the main thread."""

    NO_START_SERVER = 0x01
    PORT_REG = ctypes.CFUNCTYPE(None, ctypes.c_uint32, ctypes.c_int, ctypes.c_void_p)
    PORT_CONNECT = ctypes.CFUNCTYPE(None, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_int, ctypes.c_void_p)
    SHUTDOWN = ctypes.CFUNCTYPE(None, ctypes.c_void_p)
    MESSAGE = ctypes.CFUNCTYPE(None, ctypes.c_char_p)

    def __init__(self):
        lib = ctypes.CDLL("libjack.so.0")  # OSError when it can't be loaded
        V, I, S = ctypes.c_void_p, ctypes.c_int, ctypes.c_char_p
        for name, res, args in (
                ("jack_client_open", V, [S, I, ctypes.POINTER(I)]),
                ("jack_activate", I, [V]),
                ("jack_client_close", I, [V]),
                ("jack_set_port_registration_callback", I, [V, self.PORT_REG, V]),
                ("jack_set_port_connect_callback", I, [V, self.PORT_CONNECT, V]),
                ("jack_on_shutdown", None, [V, self.SHUTDOWN, V]),
                ("jack_port_by_name", V, [V, S]),
                ("jack_port_get_all_connections", V, [V, V]),
                ("jack_free", None, [V]),
                ("jack_connect", I, [V, S, S]),
                ("jack_disconnect", I, [V, S, S]),
                ("jack_set_error_function", None, [self.MESSAGE]),
                ("jack_set_info_function", None, [self.MESSAGE])):
            try:
                f = getattr(lib, name)
            except AttributeError:
                raise OSError(f"libjack.so.0 has no {name}") from None
            f.restype, f.argtypes = res, args
        self.lib = lib
        self.client = None
        self.changed = self.shutdown = False
        self.wake_r, self.wake_w = os.pipe()
        os.set_blocking(self.wake_r, False)
        os.set_blocking(self.wake_w, False)
        # the callback objects live as long as this does (libjack keeps only their addresses)
        self.callbacks = [self.MESSAGE(lambda msg: None), self.MESSAGE(lambda msg: None),
                          self.PORT_REG(lambda *a: self.wake()), self.PORT_CONNECT(lambda *a: self.wake()),
                          self.SHUTDOWN(lambda arg: self.wake(shutdown=True))]
        lib.jack_set_error_function(self.callbacks[0])  # "cannot connect to server" while waiting is expected
        lib.jack_set_info_function(self.callbacks[1])

    def wake(self, shutdown=False):
        """From JACK's thread: no libjack calls here."""
        if shutdown:
            self.shutdown = True
        else:
            self.changed = True
        try:
            os.write(self.wake_w, b"x")
        except OSError:  # BlockingIOError: a wake-up is pending already
            pass

    def is_open(self):
        return self.client is not None

    def open(self, name):
        lib, cb = self.lib, self.callbacks
        status = ctypes.c_int(0)
        c = lib.jack_client_open(name.encode(), self.NO_START_SERVER, ctypes.byref(status))
        if not c:
            return False
        self.shutdown = False
        if (lib.jack_set_port_registration_callback(c, cb[2], None)
                or lib.jack_set_port_connect_callback(c, cb[3], None)):
            lib.jack_client_close(c)
            return False
        lib.jack_on_shutdown(c, cb[4], None)
        if lib.jack_activate(c):
            lib.jack_client_close(c)
            return False
        self.client = c
        self.changed = True
        return True

    def close(self):
        if self.client:
            self.lib.jack_client_close(self.client)
        self.client = None

    def port_exists(self, name):
        return bool(self.lib.jack_port_by_name(self.client, name.encode()))

    def connections(self, name):
        p = self.lib.jack_port_by_name(self.client, name.encode())
        if not p:
            return []
        raw = self.lib.jack_port_get_all_connections(self.client, p)
        if not raw:
            return []
        out = []
        try:
            names = ctypes.cast(raw, ctypes.POINTER(ctypes.c_char_p))
            i = 0
            while names[i] is not None:
                out.append(names[i].decode(errors="replace"))
                i += 1
        finally:
            self.lib.jack_free(raw)
        return out

    def connect(self, src, dst):
        return self.lib.jack_connect(self.client, src.encode(), dst.encode())

    def disconnect(self, src, dst):
        return self.lib.jack_disconnect(self.client, src.encode(), dst.encode())


# ---------------------------------------------------------------- keeping the table

class Keeper:
    """Puts the rules in place, as service.cpp's enforce() does. jack: a Jack (or a stand-in in tests)."""

    SETTLE = 0.15       # seconds to let a burst of graph changes finish before a pass
    RETRY0 = 0.25       # seconds before failed connects are tried again, doubling up to RETRY_MAX
    RETRY_MAX = 5.0
    WAR_WINDOW = 10.0   # more than WAR_CHANGES changes in WAR_WINDOW seconds: pause WAR_PAUSE seconds
    WAR_CHANGES = 300
    WAR_PAUSE = 5.0

    def __init__(self, jack, log, clock=time.monotonic):
        self.jack, self.log, self.clock = jack, log, clock
        self.failing = set()              # connects that failed: logged once per streak
        self.recent = collections.deque()  # when each recent change was made

    def enforce(self, usb, want, usb_is_input):
        """Connects the USB port to want only ("-": to nothing). usb_is_input: a usb-out port (sources connect into
        it); else a usb-in port (it connects to destinations). Returns (changes, missing, failed)."""
        j = self.jack
        if not j.port_exists(usb):
            return 0, (1 if want != "-" else 0), 0  # USB audio isn't up (yet)
        arrow = "->" if usb_is_input else "<-"
        changes, have = 0, False
        for other in j.connections(usb):
            if other == want:
                have = True
                continue
            r = j.disconnect(other, usb) if usb_is_input else j.disconnect(usb, other)
            self.log(f"disconnect {other} {arrow} {usb}" + (" (failed)" if r else ""))
            changes += 1
        if want == "-" or have:
            return changes, 0, 0
        if not j.port_exists(want):
            return changes, 1, 0  # e.g. the S-4 app isn't running: connected when its ports appear
        r = j.connect(want, usb) if usb_is_input else j.connect(usb, want)
        key = (want, usb)
        if r and r != errno.EEXIST:  # e.g. a port that has only just appeared: tried again
            if key not in self.failing:
                self.failing.add(key)
                self.log(f"connect {want} {arrow} {usb} failed ({r}), retrying")
            return changes, 0, 1
        again = " (after retrying)" if key in self.failing else ""
        self.failing.discard(key)
        if r == 0:
            self.log(f"connect {want} {arrow} {usb}{again}")
            changes += 1
        return changes, 0, 0

    def apply(self, values, restore=()):
        """The table's rules, after putting the channels in restore back as the S-4 app connects them (one try each;
        only their changes count). Returns (changes, missing, failed)."""
        total = [0, 0, 0]
        for i in sorted(restore):
            total[0] += self.enforce(*routectl.factory_rule(i))[0]
        for i, v in enumerate(values):
            if v:
                for k, n in enumerate(self.enforce(*routectl.rule(i, v))):
                    total[k] += n
        return tuple(total)

    def count(self, n):
        """Notes n changes. True when that makes more than WAR_CHANGES within WAR_WINDOW seconds: something else keeps
        undoing the table, so don't fight it every moment."""
        now = self.clock()
        self.recent.extend([now] * n)
        while self.recent and now - self.recent[0] > self.WAR_WINDOW:
            self.recent.popleft()
        if len(self.recent) > self.WAR_CHANGES:
            self.log(f"more than {self.WAR_CHANGES} changes in {self.WAR_WINDOW:g} s: another program is changing "
                     f"the same connections; pausing {self.WAR_PAUSE:g} s")
            self.recent.clear()
            return True
        return False


# ---------------------------------------------------------------- the service

class Helper:
    """The service loop. step() is one round: wait for a command, a JACK change or a deadline, then do what is due."""

    PID_EVERY = 2.0    # seconds between looks at the Launcher's pid file (and before every pass)
    SCAN_EVERY = 10.0  # seconds between looks at every process for it
    JACK_EVERY = 2.0   # seconds between tries to reach JACK
    POLL = 0.5         # seconds a round waits at most

    def __init__(self, jack, conf, stdin_fd, out, log, clock=time.monotonic, env=os.environ, sleep=time.sleep):
        self.jack, self.conf, self.stdin, self.out, self.log = jack, conf, stdin_fd, out, log
        self.clock, self.env, self.sleep = clock, env, sleep
        self.pidfile = env.get("S4MB_LAUNCHER_PID") or "/var/run/audio-routing.pid"
        self.proc = env.get("S4MB_PROC") or "/proc"
        self.keeper = Keeper(jack, log, clock)
        self.table = routectl.load(conf, log)
        self.restore = set()   # channels to put back as the S-4 app connects them, in the next pass
        self.dirty = True      # a pass is due
        self.passed = False    # a pass has run since JACK was reached (and since the channels were handed back)
        self.quit = False
        self.launcher = None   # the Launcher's Audio Routing service, while it runs
        self.next_pid = self.next_scan = self.next_open = 0.0
        self.backoff_until = self.paused_until = 0.0
        self.retry = Keeper.RETRY0
        self.missing = 0
        self.said = None
        self.buf = b""
        self.rounds = 0
        self.waiting_said = False

    def say(self, line):
        try:
            print(line, file=self.out, flush=True)
        except OSError:  # MIDI feedback has gone
            self.quit = True

    def rules(self):
        return sum(1 for v in self.table if v)

    def channels(self):
        """The channels this may have changed: the table's rules, and those still to be put back."""
        return self.restore | {i for i, v in enumerate(self.table) if v}

    # ---------------------------------------------------------------- one round

    def run(self):
        self.log(f"start (pid {os.getpid()}), table {self.conf}: {self.rules()} rule(s)")
        try:
            while not self.quit:
                self.step()
        finally:
            self.jack.close()
        self.log("stop")
        return 0

    def step(self):
        self.wait(self.timeout())
        if self.quit:
            return
        now = self.clock()
        self.check_launcher(now)
        self.check_jack(now)
        self.do_pass()
        if not self.quit:
            self.report()

    def pass_due(self, now):
        return (self.dirty and self.jack.is_open() and self.launcher is None and now >= self.backoff_until
                and (any(self.table) or self.restore))

    def timeout(self):
        if self.rounds == 0:
            return 0  # the first round takes a command that is waiting, before anything else
        now = self.clock()
        if self.dirty and self.jack.is_open() and self.launcher is None and (any(self.table) or self.restore):
            return max(0.0, min(self.POLL, self.backoff_until - now))
        return self.POLL

    def wait(self, timeout):
        self.rounds += 1
        try:
            ready = select.select([self.jack.wake_r, self.stdin], [], [], timeout)[0]
        except InterruptedError:
            ready = []
        if self.jack.wake_r in ready:
            self.drain()
        if self.jack.changed:
            self.jack.changed = False
            self.dirty = True
        if self.stdin in ready:
            self.read_stdin()

    def drain(self):
        try:
            while os.read(self.jack.wake_r, 4096):
                pass
        except BlockingIOError:
            pass

    def find_launcher(self, full):
        if self.launcher is not None and routectl.is_launcher(self.launcher, self.proc):
            return self.launcher  # found by the full look, maybe without a pid file
        return routectl.launcher_pid(self.pidfile, self.proc, full=full)

    def check_launcher(self, now):
        if now < self.next_pid and not self.pass_due(now):
            return
        full = now >= self.next_scan
        if full:
            self.next_scan = now + self.SCAN_EVERY
        self.next_pid = now + self.PID_EVERY
        pid = self.find_launcher(full)
        if pid == self.launcher:
            return
        if pid is not None:
            self.log(f"the Launcher's Audio Routing service is running (pid {pid}): changing nothing while it runs. "
                     "To use s4tools' routing, remove its Audio Routing app or stop its service.")
            self.hand_back()
        else:
            self.log("the Launcher's Audio Routing service has stopped: keeping the table again")
            self.dirty = True
        self.launcher = pid

    def hand_back(self):
        """The Launcher's service has started while the table was in place. Puts the channels this set back as the S-4
        app connects them, once, so that none keeps s4tools' routing while s4tools says it changes nothing there (an
        S-4 input in a USB out would outlive even an S-4 app restart). That service sees the change and puts its own
        rules back about 150 ms later: one burst, not a fight."""
        if not self.passed or not self.jack.is_open() or self.jack.shutdown:
            return  # nothing of the table is in place in this JACK
        self.passed = False
        chans = self.channels()
        if not chans:
            return
        changes = self.keeper.apply([0] * (2 * routectl.CHANNELS), chans)[0]
        self.restore.clear()
        self.log(f"handed {len(chans)} channel(s) back as the S-4 app connects them ({changes} change(s))")

    def check_jack(self, now):
        if self.jack.shutdown and self.jack.is_open():
            self.log("JACK went away")
            self.jack.close()
            self.passed = False
        if self.jack.is_open() or now < self.next_open or not (any(self.table) or self.restore):
            return
        if self.jack.open(NAME):
            self.log("connected to JACK")
            self.dirty, self.passed, self.waiting_said = True, False, False
        else:
            self.next_open = now + self.JACK_EVERY
            if not self.waiting_said:
                self.log("waiting for JACK")
                self.waiting_said = True

    def do_pass(self):
        if not self.pass_due(self.clock()):
            return
        self.sleep(Keeper.SETTLE)  # let a burst of graph changes finish
        if self.quit:
            return
        self.drain()
        self.jack.changed = False
        self.dirty = False
        changes, missing, failed = self.keeper.apply(self.table, self.restore)
        self.restore.clear()
        # rules not in place: a port that isn't there, or a connect that failed and is tried again (one or the other)
        self.passed, self.missing = True, missing + failed
        now = self.clock()
        if failed:  # try again soon, backing off
            self.backoff_until = now + self.retry
            self.retry = min(self.retry * 2, Keeper.RETRY_MAX)
            self.dirty = True
        else:
            self.retry = Keeper.RETRY0
        if self.keeper.count(changes):
            self.paused_until = self.backoff_until = max(self.backoff_until, now + Keeper.WAR_PAUSE)
            self.dirty = True

    def state(self):
        if self.launcher is not None:
            return "launcher", 0
        if not any(self.table) and not self.restore:
            return "idle", 0  # nothing to keep and nothing to put back
        if not self.jack.is_open() or not self.passed:
            return "waiting", 0
        if self.clock() < self.paused_until:
            return "paused", 0
        if any(self.table):
            return "keeping", self.missing
        return "waiting", 0

    def report(self):
        st = self.state()
        if st != self.said:
            self.said = st
            self.say(f"state {st[0]} {st[1]}")

    # ---------------------------------------------------------------- commands

    def read_stdin(self):
        try:
            data = os.read(self.stdin, 4096)
        except BlockingIOError:
            return
        except OSError:
            data = b""
        if not data:  # MIDI feedback closed it: nothing to keep, or it is stopping
            self.quit = True
            return
        self.buf += data
        *lines, self.buf = self.buf.split(b"\n")
        for line in lines:
            if self.quit:
                break
            self.command(line.decode(errors="replace").strip())

    def command(self, line):
        f = line.split()
        if not f:
            return
        if f[0] == "apply":
            try:
                values = [int(x) for x in f[1:]]
            except ValueError:
                values = []
            if not routectl.valid(values):
                self.log(f"not applied, a bad table: {line}")
                self.say("applied fail bad table")
                return
            try:
                routectl.save(self.conf, values)
            except OSError as e:
                self.log(f"not applied: couldn't save {self.conf}: {e}")
                self.say(f"applied fail {e}")
                return
            self.say("applied ok")
            self.restore = ({i for i in self.restore if values[i] == 0}
                            | {i for i, v in enumerate(self.table) if v and values[i] == 0})
            self.table = values
            self.dirty = True
            self.log(f"applied and saved: {self.rules()} rule(s)" if any(values) else "applied and saved: factory")
        elif f[0] == "off":
            self.off()
        else:
            self.log(f"unknown command: {line}")

    def off(self):
        """Puts every channel it set back as the S-4 app connects them, then exits. Also while the Launcher's Audio
        Routing service runs: that service puts its own rules back about 150 ms later."""
        self.quit = True
        chans = self.channels()
        if not chans:
            return
        if self.jack.shutdown:
            self.jack.close()  # JACK went away: try a new client
        if not self.jack.is_open() and not self.jack.open(NAME):
            self.log("switched off; JACK isn't running, so there is nothing to put back")
            return
        self.keeper.apply([0] * (2 * routectl.CHANNELS), chans)
        self.log(f"switched off: {len(chans)} channel(s) are back as the S-4 app connects them")


def restore(jack, conf):
    """--restore: each channel the table names back as the S-4 app connects it, once. Also while the Launcher's Audio
    Routing service runs: that service puts its own rules back about 150 ms later."""
    table = routectl.load(conf, log)
    chans = {i for i, v in enumerate(table) if v}
    if not chans:
        log("nothing to put back")
        return 0
    if not jack.open(NAME):
        log("JACK isn't running: nothing to put back")
        return 0
    keeper, changes, failed = Keeper(jack, log), 0, 0
    try:
        for i in sorted(chans):
            c, _, f = keeper.enforce(*routectl.factory_rule(i))
            changes, failed = changes + c, failed + f
    finally:
        jack.close()
    log(f"put back {len(chans)} channel(s) as the S-4 app connects them ({changes} change(s))")
    return 1 if failed else 0


def main(argv=None):
    ap = argparse.ArgumentParser(description="Keeps the S-4's USB audio channels routed as routing.conf says.")
    ap.add_argument("--conf", required=True, help="the table (routing.conf)")
    ap.add_argument("--parent", type=int, help="MIDI feedback's pid: exit with it")
    ap.add_argument("--restore", action="store_true", help="put the channels back as the S-4 app connects them")
    o = ap.parse_args(argv)
    if o.restore:
        signal.alarm(10)  # never hold up an uninstall
    if o.parent is not None:
        try:  # SIGTERM when the thread that started this ends (PR_SET_PDEATHSIG)
            libc = ctypes.CDLL(None)
            libc.prctl(ctypes.c_int(1), ctypes.c_ulong(signal.SIGTERM), ctypes.c_ulong(0), ctypes.c_ulong(0),
                       ctypes.c_ulong(0))
        except (OSError, AttributeError) as e:
            log("no parent-death signal:", e)
        if os.getppid() != o.parent:
            return 0  # MIDI feedback has gone already
    try:
        jack = Jack()
    except OSError as e:
        log("libjack can't be loaded:", e)
        return 3
    if o.restore:
        return restore(jack, o.conf)
    helper = Helper(jack, o.conf, 0, sys.stdout, log)

    def stop(*_):
        helper.quit = True
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    signal.set_wakeup_fd(jack.wake_w)  # a signal wakes the round's select
    return helper.run()


if __name__ == "__main__":
    sys.exit(main())
