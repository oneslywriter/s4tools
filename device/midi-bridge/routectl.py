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
"""Audio routing for s4tools, through MIDI feedback (s4-midi-bridge.py imports this).

It chooses what each of the S-4's ten USB audio channels carries: USB out N (to the computer) gets one source only,
and USB in N (from the computer) goes to one destination only. A channel without a rule stays as the S-4 app
connects it ("factory").

- The table: routing.conf, in the line format of the Launcher's Audio Routing (`out N SOURCE`, `in N DEST`), at
  /opt/launcher/data/s4-midi-bridge/routing.conf (the package's $APP_DATA, kept across updates). Only the helper
  writes it.
- The register writes: s4tools sends the whole table on channel 14, as threshold REC's settings are sent. CC 3
  selects register 10-19 (USB out 1-10) or 20-29 (USB in 1-10), CC 9 writes a value (0-21 SOURCES, 0-19 DESTS). Register
  4 = 1 applies the table (Control).
- The reports, out of USB only: CC 111 the state, 112 the rules not in place, 113/114 each channel and its value,
  115 an event (README.md, "Talking to s4tools").
- The Launcher check: while the Launcher's own Audio Routing service runs, nothing is applied (state 2, event 11).
- The helper: s4-routing.py, a process of its own at normal priority. It is a JACK client with no audio ports and
  no process callback, keeps the table in place and saves it. Routing starts it only while the table has a rule, and
  talks to it through its stdin and stdout (one line each way). When routing is switched off after a helper failed,
  it starts one more, once, only to put the S-4 app's own connections back.

Routing runs in the bridge's main thread: it never writes to disk and never waits on the helper.

Untested on the S-4: this and s4-routing.py have only run on a computer, in test_bridge.py, with a fake JACK.
"""
import os
import signal
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))

FB = 0xBD            # control change on channel 14, MIDI feedback's channel
ROUTE_CC, MISSING_CC, CH_CC, VALUE_CC, EVENT_CC = 111, 112, 113, 114, 115
CMD_REG, OUT_REG0, IN_REG0 = 4, 10, 20   # registers: the command, USB out 1 (to 10), USB in 1 (to 10)
APPLY = 1            # the command
CHANNELS = 10        # USB channels each way

# states (CC 111)
UNAVAILABLE, OFF, LAUNCHER, FACTORY, KEEPING, WAITING, PAUSED = 0, 1, 2, 3, 4, 5, 6
STATE_NAMES = {UNAVAILABLE: "unavailable", OFF: "switched off", LAUNCHER: "the Launcher's Audio Routing service runs",
               FACTORY: "factory", KEEPING: "keeping the table", WAITING: "waiting", PAUSED: "paused"}
# events (CC 115)
APPLIED, BAD_TABLE, LAUNCHER_ON, SWITCHED_OFF = 1, 10, 11, 12
NOT_SAVED, NOT_AVAILABLE, BUSY, HELPER_DIED = 13, 14, 15, 20

# What USB out N can get (index = the value on the wire). 0 is factory (no line in the file), 1 silent.
SOURCES = [None, "-",
           "mix:out_1", "mix:out_2",                                       # the main out
           "mix:out_3", "mix:out_4", "mix:out_5", "mix:out_6",             # T1-T4 after the mixer
           "mix:out_7", "mix:out_8", "mix:out_9", "mix:out_10",
           "track1:out_1", "track1:out_2", "track2:out_1", "track2:out_2",  # T1-T4 before the mixer
           "track3:out_1", "track3:out_2", "track4:out_1", "track4:out_2",
           "system:capture_2", "system:capture_1"]                          # the S-4's input: capture_2 is left
# Where USB in N can go. 0 is factory, 1 nowhere. 20 entries: an in channel's value is 0-19.
DESTS = [None, "-",
         "track1:in_3", "track1:in_4", "track2:in_3", "track2:in_4",      # a track's USB input
         "track3:in_3", "track3:in_4", "track4:in_3", "track4:in_4",
         "mix:in_11", "mix:in_12",                                         # straight into the main mix
         "track1:in_1", "track1:in_2", "track2:in_1", "track2:in_2",      # a track's audio input
         "track3:in_1", "track3:in_2", "track4:in_1", "track4:in_2"]

LAUNCHER_EXE = "audio-routing-service"  # the Launcher's own Audio Routing service

HEADER = """\
# s4tools audio routing, kept by MIDI feedback (s4-midi-bridge). s4tools writes it: edits here apply at the next start.
# The format of Audio Routing in s4launcher by desolationjones:
# out N SOURCE: USB out N (to the computer) gets only SOURCE; '-' = silent
# in N DEST: USB in N (from the computer) goes only to DEST; '-' = nowhere
# channels not listed are left as the S-4 app connects them
"""


def log(*a):
    print("s4-midi-bridge: audio routing:", *a, file=sys.stderr, flush=True)


def fb(cc, v):
    return bytes([FB, cc, v])


# ---------------------------------------------------------------- the table

def usb_out(n):
    return f"usb-out:playback_{n}"  # a JACK input port: sources connect into it


def usb_in(n):
    return f"usb-in:capture_{n}"    # a JACK output port: it connects to destinations


def factory_out(n):
    """What the S-4 app connects to USB out n (OS 2.2.0, docs/S4-DEVICE-MAP.md section 8)."""
    return f"mix:out_{n}"


def factory_in(n):
    """Where the S-4 app connects USB in n: 1-8 in pairs to each track's USB input, 9/10 to the main mix."""
    return f"track{(n + 1) // 2}:in_{4 - n % 2}" if n <= 8 else f"mix:in_{n + 2}"


def rule(i, v):
    """Channel index i (0-9 USB out 1-10, 10-19 USB in 1-10) with value v >= 1: (usb port, the port it should be
    connected to only, or "-" for none, whether the usb port is a JACK input)."""
    if i < CHANNELS:
        return usb_out(i + 1), SOURCES[v], True
    return usb_in(i - CHANNELS + 1), DESTS[v], False


def factory_rule(i):
    """The same with the S-4 app's own connection."""
    if i < CHANNELS:
        return usb_out(i + 1), factory_out(i + 1), True
    return usb_in(i - CHANNELS + 1), factory_in(i - CHANNELS + 1), False


def default_conf(here):
    """Where the table lives: the package's $APP_DATA in a Launcher install (kept across updates), else next to the
    bridge (the old /opt/s4tools/midi-bridge install)."""
    here = here.rstrip("/")
    if here.startswith("/opt/launcher/apps/"):
        return f"/opt/launcher/data/{os.path.basename(here)}/routing.conf"
    return os.path.join(here, "routing.conf")


def to_text(values):
    lines = [HEADER]
    for i, v in enumerate(values[:CHANNELS]):
        if v:
            lines.append(f"out {i + 1} {SOURCES[v]}\n")
    for i, v in enumerate(values[CHANNELS:2 * CHANNELS]):
        if v:
            lines.append(f"in {i + 1} {DESTS[v]}\n")
    return "".join(lines)


def parse(text, log=None):
    """The 20 values in a routing.conf. Lines this can't use are left out (and logged): another direction, a
    channel outside 1-10, a port s4tools doesn't offer. 'bridge' lines and comments are left out silently. The last
    line for a channel wins."""
    values = [0] * (2 * CHANNELS)
    for k, line in enumerate(text.splitlines(), 1):
        f = line.split()
        if not f or f[0].startswith("#") or f[0] == "bridge":
            continue
        ok = False
        if len(f) == 3 and f[0] in ("out", "in") and f[1].isdigit() and 1 <= int(f[1]) <= CHANNELS:
            names = SOURCES if f[0] == "out" else DESTS
            if f[2] in names[1:]:
                values[int(f[1]) - 1 + (0 if f[0] == "out" else CHANNELS)] = names.index(f[2], 1)
                ok = True
        if not ok and log:
            log(f"ignored line {k}: {line.strip()}")
    return values


def load(path, log=None):
    """The table in path; factory everywhere when there is none or it can't be read."""
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            text = f.read(65536)
    except OSError:
        return [0] * (2 * CHANNELS)
    return parse(text, log)


def save(path, values):
    """Writes the table safely: a .tmp file, flushed to disk, renamed over the old one, and the folder flushed too.
    Raises OSError when that fails (the old table is then unchanged)."""
    folder = os.path.dirname(path) or "."
    os.makedirs(folder, exist_ok=True)
    tmp = path + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8", newline="") as f:
            f.write(to_text(values))
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except OSError:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise
    if hasattr(os, "O_DIRECTORY"):  # the rename itself (POSIX only)
        fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def valid(values):
    """Whether values is a whole table: 20 ints, 0-21 for the outs (SOURCES) and 0-19 for the ins (DESTS)."""
    return (len(values) == 2 * CHANNELS
            and all(isinstance(v, int) and 0 <= v < len(SOURCES if i < CHANNELS else DESTS)
                    for i, v in enumerate(values)))


def table_from_regs(regs):
    """The 20 values s4tools wrote to registers 10-29, or None if one is missing or out of range."""
    values = [regs.get(OUT_REG0 + i) for i in range(2 * CHANNELS)]
    return values if valid(values) else None


# ---------------------------------------------------------------- the Launcher's own Audio Routing service

def is_launcher(pid, proc="/proc"):
    """Whether process pid is the Launcher's audio-routing-service, alive (not a zombie)."""
    try:
        with open(os.path.join(proc, str(pid), "cmdline"), "rb") as f:
            argv0 = f.read(4096).split(b"\0")[0]
        if os.path.basename(argv0) != LAUNCHER_EXE.encode():
            return False
        with open(os.path.join(proc, str(pid), "stat"), "rb") as f:
            stat = f.read(4096)
        state = stat[stat.rindex(b") ") + 2:].split()[0]  # after the name, which can hold anything
    except (OSError, ValueError, IndexError):
        return False
    return state not in (b"Z", b"X")


def launcher_pid(pidfile, proc="/proc", full=False):
    """The pid of the Launcher's Audio Routing service while it runs, else None. First its pid file (what its init
    script writes); with full, then every process."""
    try:
        with open(pidfile) as f:
            pid = int(f.read(32).strip())
    except (OSError, ValueError):
        pid = None
    if pid is not None and pid > 0 and is_launcher(pid, proc):
        return pid
    if full:
        try:
            names = os.listdir(proc)
        except OSError:
            return None
        for name in names:
            if name.isdigit() and is_launcher(int(name), proc):
                return int(name)
    return None


# ---------------------------------------------------------------- s4tools' commands

class Control:
    """s4tools' register writes for audio routing, read from the same stream as threshctl.Control's: CC 3 selects
    register 4 or 10-29 (any other value selects nothing here), CC 9 writes the selected one and clears the
    selection. Writing register 4 is the command: feed() returns (command, registers) and clears the registers."""

    SELECT, WRITE = 3, 9

    def __init__(self):
        self.sel = None
        self.regs = {}

    def feed(self, cc, v):
        if cc == self.SELECT:
            self.sel = v if v == CMD_REG or OUT_REG0 <= v < IN_REG0 + CHANNELS else None
            return None
        if cc != self.WRITE or self.sel is None:
            return None  # a CC 9 with nothing selected
        sel, self.sel = self.sel, None
        if sel != CMD_REG:
            self.regs[sel] = v
            return None
        regs, self.regs = self.regs, {}
        return v, regs


# ---------------------------------------------------------------- the bridge's side

class Routing:
    """Audio routing in the bridge. The main loop calls command() with what Control returns, read() when fileno() is
    readable, and tick() every round, all from its main thread. send(msgs) writes to s4tools on USB."""

    CHECK_EVERY = 2.0    # seconds between looks at the off file and the Launcher's pid file
    ANSWER_WAIT = 4.0    # seconds the helper has to answer an apply
    RETRY = 10.0         # seconds before the helper is started again after it failed; doubled up to RETRY_MAX
    RETRY_MAX = 300.0
    STOP_WAIT = 5.0      # seconds after "off" (or SIGTERM) before SIGTERM (or SIGKILL)

    def __init__(self, send, env=os.environ, clock=time.monotonic, here=HERE):
        self.send, self.env, self.clock = send, env, clock
        self.script = env.get("S4MB_ROUTING_HELPER") or os.path.join(here, "s4-routing.py")
        self.conf = env.get("S4MB_ROUTING_CONF") or default_conf(here)
        self.off = env.get("S4MB_ROUTING_OFF") or "/persistent/s4-routing.off"
        self.pidfile = env.get("S4MB_LAUNCHER_PID") or "/var/run/audio-routing.pid"
        self.proc = env.get("S4MB_PROC") or "/proc"
        self.table = load(self.conf, log)
        self.ok = os.path.isfile(self.script)
        self.helper = None        # its pid
        self.stdin = None         # our end of its stdin
        self.stdout = None        # our end of its stdout
        self.buf = b""
        self.helper_state = None  # what it said last: launcher, waiting, paused, keeping, idle
        self.missing = 0
        self.pending = None       # (values, when) while an apply waits for the helper's answer
        self.pending_line = None  # the line that carries it
        self.queued = False       # the pending apply waits for the helper that is leaving to exit
        self.leaving = False      # its stdin is closed or it was told "off": it is on its way out
        self.signalled = None     # why we signalled it: "off", "timeout" or "stop"
        self.ran = False          # a helper has run, so its connections may still be in place
        self.off_at = self.term_at = None
        self.killed = False
        self.failures = 0
        self.retry = self.RETRY
        self.retry_at = 0
        self.reported = None
        self.is_off = self.launcher = False
        self.next_check = 0
        if not self.ok:
            log(f"{self.script} is missing: audio routing can't run")
        self.refresh()

    # ---------------------------------------------------------------- state

    def refresh(self):
        was_off, was_launcher = self.is_off, self.launcher
        self.is_off = os.path.exists(self.off)
        self.launcher = launcher_pid(self.pidfile, self.proc) is not None
        self.next_check = self.clock() + self.CHECK_EVERY
        if self.is_off != was_off:
            log(f"switched off ({self.off})" if self.is_off else f"switched on again ({self.off} is gone)")
        if self.launcher != was_launcher:
            log("the Launcher's Audio Routing service is running: applying nothing while it runs" if self.launcher
                else "the Launcher's Audio Routing service has stopped")

    def state(self):
        """(CC 111, CC 112)."""
        if not self.ok:
            return UNAVAILABLE, 0
        if self.is_off:
            return OFF, 0
        if self.launcher or self.helper_state == "launcher":
            return LAUNCHER, 0
        if self.helper is not None:
            return {"keeping": (KEEPING, min(self.missing, 2 * CHANNELS)), "waiting": (WAITING, 0),
                    "paused": (PAUSED, 0), "idle": (FACTORY, 0)}.get(self.helper_state, (WAITING, 0))
        if any(self.table):
            return (UNAVAILABLE, 0) if self.failures else (WAITING, 0)
        return FACTORY, 0

    def block(self):
        """The routing block: every channel and its value, then 112 and 111 (which commits it)."""
        self.refresh()
        msgs = []
        for i, v in enumerate(self.table):
            msgs += [fb(CH_CC, i), fb(VALUE_CC, v)]
        return msgs + self.status()

    def status(self):
        s, m = self.reported = self.state()
        return [fb(MISSING_CC, m), fb(ROUTE_CC, s)]

    def fileno(self):
        return self.stdout

    def busy(self):
        """Whether an answer is awaited (the main loop then looks more often)."""
        return self.pending is not None

    # ---------------------------------------------------------------- the helper

    def spawn(self):
        """Starts the helper. From the main thread: it asks for SIGTERM when the thread that started it ends
        (--parent). The bridge runs at real-time priority; the helper gets the normal one. True when it runs."""
        argv = [sys.executable, "-u", self.script, "--conf", self.conf, "--parent", str(os.getpid())]
        in_r, in_w = os.pipe()
        out_r, out_w = os.pipe()
        try:
            pid = os.posix_spawn(sys.executable, argv, self.env,
                                 file_actions=[(os.POSIX_SPAWN_DUP2, in_r, 0), (os.POSIX_SPAWN_DUP2, out_w, 1)],
                                 setsigdef=(signal.SIGPIPE,), scheduler=(os.SCHED_OTHER, os.sched_param(0)))
        except OSError as e:
            os.close(in_w)
            os.close(out_r)
            log("couldn't start", self.script, ":", e)
            self.failed()
            return False
        finally:
            os.close(in_r)
            os.close(out_w)
        os.set_blocking(in_w, False)
        os.set_blocking(out_r, False)
        self.helper, self.stdin, self.stdout, self.buf = pid, in_w, out_r, b""
        self.helper_state, self.missing, self.leaving, self.signalled = None, 0, False, None
        self.off_at = self.term_at = None
        self.killed = False
        self.ran = True
        log(f"started the helper (pid {pid})")
        return True

    def write(self, line):
        """A line to the helper. A helper that has gone is reaped in tick()."""
        if self.stdin is None:
            return False
        try:
            os.write(self.stdin, line.encode())
            return True
        except OSError as e:
            log("couldn't write to the helper:", e)
            return False

    def close_stdin(self):
        if self.stdin is not None:
            try:
                os.close(self.stdin)
            except OSError:
                pass
            self.stdin = None
        self.leaving = True

    def kill(self, sig, why):
        if self.helper is None:
            return
        if sig == signal.SIGTERM:
            self.signalled, self.term_at = why, self.clock()
        else:
            self.killed = True
        try:
            os.kill(self.helper, sig)
        except ProcessLookupError:
            pass

    def failed(self):
        """The helper failed: start it again after a while, a longer one each time in a row."""
        self.failures += 1
        self.retry_at = self.clock() + self.retry
        log(f"starting the helper again in {self.retry:.0f} s")
        self.retry = min(self.retry * 2, self.RETRY_MAX)

    def forget(self):
        """After the helper has been reaped."""
        self.read()
        if self.stdout is not None:
            os.close(self.stdout)
            self.stdout = None
        self.close_stdin()
        self.helper, self.helper_state, self.missing, self.leaving = None, None, 0, False
        self.off_at = self.term_at = None

    def reap(self):
        try:
            pid, status = os.waitpid(self.helper, os.WNOHANG)
        except ChildProcessError:
            pid, status = self.helper, None
        if not pid:
            return
        signalled, killed, leaving = self.signalled, self.killed, self.leaving
        self.forget()  # its last lines first: an "applied ok" just before it exited counts
        if status is None:
            how = "was reaped elsewhere"
        elif os.WIFSIGNALED(status):
            how = f"was killed by signal {os.WTERMSIG(status)}"
        else:
            how = f"exited with {os.WEXITSTATUS(status)}"
        code = os.WEXITSTATUS(status) if status is not None and os.WIFEXITED(status) else None
        ours = signalled is not None or killed
        if code == 3:
            log(f"the helper {how}: audio routing can't run here (the lines above say why)")
            self.ok = False
            if self.pending:
                self.answer(NOT_AVAILABLE)
            return
        if signalled == "timeout":
            log(f"the helper {how}")
            table = load(self.conf)  # it may have saved the table before it stopped answering
            if table != self.table:
                log("the table on the S-4 changed after all")
                self.table = table
                self.send(self.block())
            return
        # it was asked to go: stdin closed, "off", or a signal from here. An exit it wasn't asked for, even with 0,
        # counts as a failure, so a helper that keeps exiting at once isn't started again every round.
        clean = status is not None and (ours or (leaving and code == 0))
        if leaving and code == 0 and signalled is None and not killed:
            self.ran = False  # it put the channels back ("off"), or had none to keep (its stdin closed)
        if clean and self.pending and self.queued:
            log(f"the helper {how}; starting it again for the apply")
            if not self.spawn():
                self.answer(NOT_AVAILABLE)
            elif not self.write(self.pending_line):
                pass  # it is gone already: reaped and answered next round
            self.queued = False
            return
        if clean and not self.pending:
            log(f"the helper {how}")
            return
        log(f"the helper stopped unexpectedly: it {how}")
        self.failed()
        if self.pending:
            self.answer(HELPER_DIED)
        else:
            self.send([fb(EVENT_CC, HELPER_DIED)] + self.status())

    def read(self):
        if self.stdout is None:
            return
        while True:
            try:
                data = os.read(self.stdout, 4096)
            except BlockingIOError:
                break
            except OSError:
                data = b""
            if not data:  # it closed its stdout: it has exited, or is about to
                os.close(self.stdout)
                self.stdout = None
                break
            self.buf += data
        *lines, self.buf = self.buf.split(b"\n")
        if len(self.buf) > 4096:
            self.buf = b""
        for line in lines:
            self.line(line.decode(errors="replace").strip())

    def line(self, s):
        f = s.split()
        if len(f) == 3 and f[0] == "state" and f[2].isdigit():
            self.helper_state, self.missing = f[1], int(f[2])
            if f[1] == "keeping":
                self.failures, self.retry = 0, self.RETRY
        elif s == "applied ok":
            if self.pending:
                self.table = list(self.pending[0])
                log("applied: " + (f"{sum(1 for v in self.table if v)} rule(s)" if any(self.table) else "factory"))
                self.answer(APPLIED)
            else:
                log("the helper saved a table no apply is waiting for")
        elif s.startswith("applied fail"):
            log("not applied: the table couldn't be saved:", s[len("applied fail"):].strip())
            if self.pending:
                self.answer(NOT_SAVED)
        elif s:
            log("helper:", s)

    # ---------------------------------------------------------------- commands

    def command(self, cmd, regs):
        if cmd != APPLY:
            return
        self.refresh()
        values = table_from_regs(regs)
        if self.pending:
            code, why = BUSY, "another apply is still in progress"
        elif values is None:
            code, why = BAD_TABLE, f"a channel register is missing or out of range ({sorted(regs.items())})"
        elif not self.ok:
            code, why = NOT_AVAILABLE, "it can't run here"
        elif self.is_off:
            code, why = SWITCHED_OFF, f"switched off ({self.off})"
        elif self.launcher or self.helper_state == "launcher":
            code, why = LAUNCHER_ON, "the Launcher's Audio Routing service is running"
        else:
            self.pending_line = "apply " + " ".join(map(str, values)) + "\n"
            self.pending = (values, self.clock())
            if self.helper is not None and self.leaving:
                self.queued = True  # the helper is on its way out: the next one gets it
                return
            if self.helper is None and not self.spawn():
                self.pending = None
                code, why = NOT_AVAILABLE, "the helper couldn't start"
            else:
                self.write(self.pending_line)
                return
        log("not applied:", why)
        self.send([fb(EVENT_CC, code)] + self.block())

    def answer(self, code):
        self.pending, self.queued = None, False
        self.send([fb(EVENT_CC, code)] + self.block())

    # ---------------------------------------------------------------- every round

    def tick(self):
        if self.helper is not None:
            self.reap()
        now = self.clock()
        if self.pending and now - self.pending[1] > self.ANSWER_WAIT:
            log(f"the helper didn't answer within {self.ANSWER_WAIT:g} s; stopping it")
            self.failed()
            self.kill(signal.SIGTERM, "timeout")
            self.answer(HELPER_DIED)
        if now >= self.next_check:
            self.refresh()
        if self.helper is not None:
            if self.is_off:
                if self.off_at is None and self.signalled is None:
                    log("switched off: the helper puts the S-4 app's own connections back")
                    self.write("off\n")
                    self.off_at = now
                    self.leaving = True
                elif self.off_at is not None and self.signalled is None and now - self.off_at > self.STOP_WAIT:
                    log(f"the helper is still there {self.STOP_WAIT:g} s after \"off\": SIGTERM")
                    self.kill(signal.SIGTERM, "off")
            elif not any(self.table) and self.helper_state == "idle" and not self.pending and not self.leaving:
                self.close_stdin()  # nothing to keep: it exits
            if self.term_at is not None and not self.killed and now - self.term_at > self.STOP_WAIT:
                log(f"the helper is still there {self.STOP_WAIT:g} s after SIGTERM: SIGKILL")
                self.kill(signal.SIGKILL, self.signalled)
        elif self.is_off and self.ran and self.ok and any(self.table) and not self.pending:
            # The helper failed, timed out or was stopped, and JACK keeps the connections it made: one more helper,
            # started at once whatever retry_at says, puts them back and exits. It reads "off" before it keeps
            # anything. Only once: ran stays False until a helper runs again.
            log("switched off: starting the helper once to put back the S-4 app's own connections")
            if self.spawn():
                self.write("off\n")
                self.off_at, self.leaving = now, True
            self.ran = False
        elif (self.ok and not self.is_off and not self.launcher and any(self.table) and now >= self.retry_at):
            self.spawn()
        if not self.pending and self.state() != self.reported:  # while an apply waits, its answer says it
            self.send(self.status())

    def stop(self, timeout=0.3):
        """When the bridge exits: the helper stops without changing any connection (the next start applies the table
        again). Then s4tools hears that routing has gone (111 = 0)."""
        if self.helper is not None:
            try:
                os.kill(self.helper, signal.SIGTERM)
            except ProcessLookupError:
                pass
            end = time.monotonic() + timeout
            while True:
                try:
                    pid, _ = os.waitpid(self.helper, os.WNOHANG)
                except ChildProcessError:
                    break
                if pid:
                    break
                if time.monotonic() >= end:
                    log(f"the helper hasn't exited after {timeout:g} s: SIGKILL")
                    try:
                        os.kill(self.helper, signal.SIGKILL)
                        os.waitpid(self.helper, 0)
                    except (ProcessLookupError, ChildProcessError):
                        pass
                    break
                time.sleep(0.02)
            self.pending = None
            self.signalled = "stop"
            self.forget()
        self.send([fb(ROUTE_CC, UNAVAILABLE)])
