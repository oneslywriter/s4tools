"""Threshold REC on the S-4, armed from s4tools through MIDI feedback (s4-midi-bridge.py imports this).

s4tools writes the settings and a command as CCs on channel 14 of the S-4's USB port (README.md, "Talking to
s4tools"). Control turns those into a command; Thresh runs device/thresh's s4-thresh program for one take and
reports back on the same channel. s4-thresh is started with --once and stopped with SIGTERM: it then puts the
track's input back and sends REC to end a take it started. Only if it is still there 10 s later (stuck in JACK) does
it get SIGKILL, and this file then does that clean-up for it, as after a crash. When the S-4 app restarts, it gets
SIGKILL at once and nothing is cleaned up: the track's ports and the take went with the old app, and a REC would start
a take in the new one. The same holds when s4-thresh dies and the app it was armed against has gone too. Only clear
evidence counts as an app restart: its pid gone, or another start time. Nothing runs until s4tools arms it.

Untested on the S-4: the bridge, this file and the s4-thresh options it uses have only run on a computer, with a
fake s4-thresh (test_bridge.py), and with an x86-64 build of s4-thresh against stand-ins for JACK and ALSA
(device/thresh/README.md).
"""
import glob
import os
import re
import signal
import subprocess
import sys
import time

FB = 0xBD            # control change on channel 14, MIDI feedback's channel
THRESH_CC = 108      # the state: 0 not installed (or MIDI feedback stopping), 1 switched off, 2 ready, 3 armed,
                     # 4 recording
TARGET_CC = 109      # the run's target: 0 MAIN, 1-4 T1-T4 (before 108, while armed or recording)
EVENT_CC = 110       # what just happened (before the state it led to)

# events
TAKE_STARTED, TAKE_ENDED, STOPPED, NO_KEEPALIVE, USB_GONE, APP_RESTARTED, TAKE_TOO_LONG = 1, 2, 3, 4, 5, 6, 7
BRIDGE_EXIT = 8      # MIDI feedback is stopping (then 108 = 0)
BAD_SETTINGS, ALREADY_ARMED, NOT_AVAILABLE, NO_APP = 10, 11, 12, 13
FAILED, DIED, NOT_PUT_BACK = 20, 21, 22

# s4tools' commands (register 0)
ARM, STOP, KEEPALIVE = 1, 2, 3

REC_CH = 16          # the S-4's transport channel: REC notes 36 MAIN, 37-40 T1-T4 (js/ccmap.js)


def log(*a):
    print("s4-midi-bridge: threshold REC:", *a, file=sys.stderr, flush=True)


def fb(cc, v):
    return bytes([FB, cc, v])


def pidof_s4():
    """The S-4 app's pid, or None. The oldest process called S4: a child the app has just forked has the name too,
    until it runs another program."""
    try:
        out = subprocess.run(["pidof", "S4"], capture_output=True, text=True, timeout=2).stdout.split()
    except (OSError, subprocess.SubprocessError):
        return None
    found = []
    for p in filter(str.isdigit, out):
        try:
            s = start_time(int(p))
        except OSError as e:
            log(f"pid {p}: {e}")
            continue
        if s is not None:
            found.append((s, int(p)))
    return min(found)[1] if found else None


def jack(argv, end):
    """Runs a JACK tool (jack_connect, jack_lsp), giving up at the monotonic time end. Returns its stdout, or None if
    it failed."""
    try:
        r = subprocess.run(argv, capture_output=True, text=True, timeout=max(0.1, end - time.monotonic()))
    except (OSError, subprocess.SubprocessError) as e:
        log(f"{' '.join(argv)}: {e}")
        return None
    log(f"{' '.join(argv)}: exit {r.returncode} {r.stderr.strip()}".rstrip())
    return r.stdout if r.returncode == 0 else None


def connections(out):
    """jack_lsp -c's output as {port: set of the ports it is connected to}. Connections are the indented lines."""
    conns, port = {}, None
    for line in out.splitlines():
        if line[:1].isspace():
            if port is not None and line.strip():
                conns[port].add(line.strip())
        elif line.strip():
            port = line.strip()
            conns.setdefault(port, set())
    return conns


def start_time(pid):
    """When process pid started (field 22 of /proc/<pid>/stat, in clock ticks since boot), or None once it has
    exited. A process that gets the pid later has another start time. Not the name: `pidof S4` also matches the
    program's file name, and a program can rename its main thread. Raises OSError when it can't tell (out of file
    descriptors or memory, say): only a missing pid or a zombie counts as exited."""
    try:
        with open(f"/proc/{pid}/stat", "rb") as f:
            stat = f.read()
    except (FileNotFoundError, ProcessLookupError):  # ESRCH: it exited while being read
        return None
    try:
        fields = stat[stat.rindex(b")") + 2:].split()  # from field 3 on: the name before it can hold anything
        state, start = fields[0], int(fields[19])
    except (ValueError, IndexError):
        raise OSError(f"/proc/{pid}/stat: can't read {stat[:80]!r}") from None
    return None if state in (b"Z", b"X") else start  # Z, X: exited, not yet reaped


class Control:
    """s4tools' commands, as register writes: CC 3 selects register 0-3, CC 9 writes a value to the selected one
    and clears the selection. Registers 1-3 hold the settings (target, threshold, Stops after). Writing register 0
    is the command: feed() returns (command, settings) and clears the settings."""

    SELECT, WRITE = 3, 9

    def __init__(self):
        self.sel = None
        self.regs = {}

    def feed(self, cc, v):
        if cc == self.SELECT:
            self.sel = v if v <= 3 else None
            return None
        if cc != self.WRITE or self.sel is None:
            return None  # a CC 9 with nothing selected
        sel, self.sel = self.sel, None
        if sel:
            self.regs[sel] = v
            return None
        regs, self.regs = self.regs, {}
        return v, regs


class Thresh:
    """One s4-thresh run at a time. The bridge's main loop calls command() with what Control returns, read() when
    fileno() is readable, and tick() every round. send(msgs) writes to s4tools on USB; tap(msg) writes into the S-4
    app's USB input (used only after s4-thresh dies mid-take without cleaning up)."""

    ALIVE = 90         # seconds without a keepalive from s4tools before a run ends
    UDC_GRACE = 3      # seconds the USB connection may be down (the gadget not "configured")
    MAX_TAKE = 600     # seconds: the longest take
    START_WAIT = 5     # seconds for s4-thresh to say it is listening
    KILL_AFTER = 10    # seconds after SIGTERM before SIGKILL (s4-thresh stuck in JACK); it takes ms normally
    JACK_WAIT = 3      # seconds for putting the input back after s4-thresh died (the MIDI loop waits)
    CHECK_EVERY = 1    # seconds between those checks

    def __init__(self, send, tap, rec_dest=None, env=os.environ, app_pid=None, clock=time.monotonic,
                 app_alive=None):
        self.send, self.tap, self.rec_dest, self.env, self.clock = send, tap, rec_dest, env, clock
        self.bin = env.get("S4MB_THRESH") or "/opt/launcher/apps/s4-thresh/s4-thresh"
        self.off = env.get("S4MB_THRESH_OFF") or "/persistent/s4-thresh.off"
        self.delay = int(env.get("S4MB_THRESH_DELAY", "42"))  # ms of pre-roll for T1-T4; 0 for none
        self.ins = env.get("S4MB_THRESH_IN") or None           # s4-thresh's --in (for tests with jackhit.py)
        self.udc = env.get("S4MB_UDC")
        if self.udc is None:
            found = sorted(glob.glob("/sys/class/udc/*/state"))
            self.udc = found[0] if found else ""
        if not self.udc:
            log("no USB gadget state found: a run won't end when the USB connection goes")
        self.app_pid = app_pid or pidof_s4
        self.app_alive = app_alive or self.same_app
        self.pid = None    # the running s4-thresh
        self.fd = None     # its stdout
        self.quiet = False  # set while the bridge exits: no event for a take starting then

    # ---------------------------------------------------------------- state

    def available(self):
        """0 not installed, 1 switched off, 2 ready. Read every time, so installing or switching off needs no
        restart."""
        if not os.access(self.bin, os.X_OK):
            return 0
        if os.path.exists(self.off):
            return 1
        return 2

    def running(self):
        return self.pid is not None

    def same_app(self, pid):
        """Whether the S-4 app found at the arm still runs: the same pid with the same start time. When /proc can't
        be read for another reason, it counts as running: a wrong "restarted" would SIGKILL s4-thresh and leave the
        track's input held back, and a take running."""
        try:
            s = start_time(pid)
        except OSError as e:
            if not self.app_unsure:
                log(f"can't check the S-4 app ({e}); taking it as still running")
            self.app_unsure = True
            return True
        self.app_unsure = False
        if s is not None and self.app_start is None:
            self.app_start = s  # couldn't be read at the arm
        return s is not None and s == self.app_start

    def fileno(self):
        return self.fd

    def status_block(self):
        if self.running():
            return [fb(TARGET_CC, self.target), fb(THRESH_CC, 4 if self.started else 3)]
        return [fb(THRESH_CC, self.available())]

    def event(self, code):
        self.send([fb(EVENT_CC, code)] + self.status_block())

    # ---------------------------------------------------------------- commands

    def command(self, cmd, regs):
        if cmd == ARM:
            self.arm(regs)
        elif cmd == STOP:
            if self.running():
                self.end(STOPPED, "stopped from s4tools")
            else:
                self.send(self.status_block())
        elif cmd == KEEPALIVE:
            self.last_alive = self.clock()

    def arm(self, regs):
        t, th, h = regs.get(1), regs.get(2), regs.get(3)
        if self.running():
            why, code = "already armed", ALREADY_ARMED
        elif t is None or th is None or h is None or t > 4 or th > 60 or h > 20:
            why, code = f"settings missing or out of range ({regs})", BAD_SETTINGS
        elif self.available() != 2:
            why, code = ("switched off" if self.available() else "not installed"), NOT_AVAILABLE
        else:
            app = self.app_pid()
            if app is None:
                why, code = "the S-4 app isn't running", NO_APP
            else:
                return self.spawn(t, th, h, app)
        log("not armed:", why)
        self.event(code)

    def spawn(self, t, th, h, app):
        argv = [self.bin, "--thresh", str(-th), "--target", "main" if t == 0 else f"t{t}", "--hold", f"{h / 2:g}",
                "--once", "--parent", str(os.getpid())]
        if self.rec_dest:
            argv += ["--rec-dest", self.rec_dest]
        if t and self.delay > 0:
            argv += ["--delay", str(self.delay)]
        if self.ins:
            argv += ["--in", self.ins]
        r, w = os.pipe()
        try:
            # From the main thread: s4-thresh's --parent asks for SIGTERM when the thread that started it ends.
            # The bridge runs at real-time priority; s4-thresh gets the normal one (libjack raises its audio thread).
            pid = os.posix_spawn(self.bin, argv, self.env,
                                 file_actions=[(os.POSIX_SPAWN_DUP2, w, 1),
                                               (os.POSIX_SPAWN_OPEN, 0, "/dev/null", os.O_RDONLY, 0)],
                                 setsigdef=(signal.SIGPIPE,), scheduler=(os.SCHED_OTHER, os.sched_param(0)))
        except OSError as e:
            os.close(r)
            log("couldn't start", self.bin, ":", e)
            self.event(FAILED)
            return
        finally:
            os.close(w)
        os.set_blocking(r, False)
        now = self.clock()
        try:
            app_start = start_time(app)
        except OSError as e:
            log(f"can't check the S-4 app yet ({e})")
            app_start = None
        self.pid, self.fd, self.app, self.app_start, self.buf = pid, r, app, app_start, b""
        self.target, self.listening, self.started, self.stopped = t, False, False, False
        self.swaps, self.reason, self.take_at, self.udc_down = [], None, None, None
        self.term_at, self.killed, self.quiet, self.app_unsure = None, False, False, False
        self.t_spawn = self.last_alive = now
        self.next_check = now + self.CHECK_EVERY
        log("armed:", " ".join(argv))
        self.send(self.status_block())

    def end(self, reason, why, sig=signal.SIGTERM):
        """Ends the run once, with SIGTERM: s4-thresh cleans up after it. tick() sends SIGKILL if it is still there
        KILL_AFTER seconds later, or once the S-4 app has gone. When the app has restarted already, SIGKILL at once
        (finish() says why)."""
        if self.reason is not None or not self.running():
            return
        self.reason, self.term_at, self.killed = reason, self.clock(), sig == signal.SIGKILL
        log("ending the run:", why)
        try:
            os.kill(self.pid, sig)
        except ProcessLookupError:
            pass

    # ---------------------------------------------------------------- s4-thresh's output

    def read(self):
        if self.fd is None:
            return
        while True:
            try:
                data = os.read(self.fd, 4096)
            except BlockingIOError:
                break
            except OSError:
                data = b""
            if not data:  # s4-thresh closed its stdout (it has exited, or is about to)
                os.close(self.fd)
                self.fd = None
                break
            self.buf += data
        *lines, self.buf = self.buf.split(b"\n")
        for line in lines:
            self.line(line.decode(errors="replace").rstrip())

    def line(self, s):
        log("thresh:", s)
        m = re.search(r"jack_connect (\S+) (\S+)$", s)
        if s.startswith("pre-roll:") and m:
            self.swaps.append(m.groups())  # the input it took from the track, to put back if it dies
        elif s.startswith("listening to"):
            self.listening = True
        elif s.startswith("start:"):
            self.started, self.take_at = True, self.clock()
            if not self.quiet:
                self.event(TAKE_STARTED)
        elif s.startswith("stop:"):
            self.stopped = True

    # ---------------------------------------------------------------- watching the run

    def tick(self):
        if not self.running():
            return
        self.read()
        try:
            pid, status = os.waitpid(self.pid, os.WNOHANG)
        except ChildProcessError:
            pid, status = self.pid, None
        if pid:
            return self.finish(status)
        now = self.clock()
        if now < self.next_check:
            return
        self.next_check = now + self.CHECK_EVERY
        if self.term_at is not None:  # ending already
            if self.killed:
                return
            if not self.app_alive(self.app):
                # its own clean-up, if it got unstuck, would now reach the new app: nothing is cleaned up (finish())
                self.reason = APP_RESTARTED
                self.kill("the S-4 app restarted while s4-thresh was ending: SIGKILL")
            elif now - self.term_at > self.KILL_AFTER:
                self.kill(f"s4-thresh is still there {self.KILL_AFTER} s after SIGTERM: SIGKILL")
            return
        if not self.app_alive(self.app):  # first: the others end the run with SIGTERM, and its clean-up
            self.end(APP_RESTARTED, "the S-4 app restarted", signal.SIGKILL)
        elif not self.listening and now - self.t_spawn > self.START_WAIT:
            self.end(FAILED, f"s4-thresh didn't start listening within {self.START_WAIT} s")
        elif now - self.last_alive > self.ALIVE:
            self.end(NO_KEEPALIVE, f"nothing from s4tools for {self.ALIVE} s")
        elif self.usb_gone(now):
            self.end(USB_GONE, "the USB connection went")
        elif self.take_at is not None and now - self.take_at > self.MAX_TAKE:
            self.end(TAKE_TOO_LONG, f"the take reached {self.MAX_TAKE} s")

    def kill(self, why):
        self.killed = True
        log(why)
        try:
            os.kill(self.pid, signal.SIGKILL)  # finish() then cleans up after it, unless the app restarted
        except ProcessLookupError:
            pass

    def usb_gone(self, now):
        if not self.udc:
            return False
        try:
            with open(self.udc) as f:
                state = f.read().strip()
        except OSError:
            state = "?"
        if state == "configured":
            self.udc_down = None
            return False
        if self.udc_down is None:
            self.udc_down = now
        return now - self.udc_down >= self.UDC_GRACE

    def finish(self, status):
        """s4-thresh has exited: say why, and clean up after it if it couldn't."""
        self.read()
        if self.buf:
            self.line(self.buf.decode(errors="replace").rstrip())
            self.buf = b""
        if self.fd is not None:
            os.close(self.fd)
            self.fd = None
        self.pid = None  # reaped: nothing may signal its pid again, even if the bridge is stopped during put_back()
        take_on = self.started and not self.stopped
        if status is None:
            code = FAILED
            log("s4-thresh was reaped elsewhere")
        elif os.WIFSIGNALED(status):
            log(f"s4-thresh was killed by signal {os.WTERMSIG(status)}")
            if self.reason != APP_RESTARTED and (self.swaps or take_on) and not self.app_alive(self.app):
                self.reason = APP_RESTARTED  # it went before the next check found it gone
            if self.reason == APP_RESTARTED:
                # The track's ports and the take went with the old app. A REC now could reach the new app and start a
                # take there, and the new app connects its own inputs.
                log("nothing to put back or end: the S-4 app restarted")
                code = APP_RESTARTED
            elif self.swaps or take_on:
                # killed by a signal it doesn't catch: do what its own exit would have done. REC first: it is
                # instant, and putting the input back can take JACK_WAIT seconds, in which the bridge may be stopped
                if take_on:
                    n = 36 + self.target
                    self.tap(bytes([0x90 | (REC_CH - 1), n, 127]))
                    self.tap(bytes([0x80 | (REC_CH - 1), n, 0]))
                    log(f"sent REC {'MAIN' if n == 36 else f'T{n - 36}'} to end the take")
                code = DIED if self.put_back() else NOT_PUT_BACK
            else:
                code = self.reason or FAILED  # before it had changed anything (e.g. our SIGTERM during its start)
        elif os.WEXITSTATUS(status):
            log(f"s4-thresh exited with {os.WEXITSTATUS(status)}")
            code = FAILED
        elif self.reason is not None:
            code = self.reason
        elif self.started and self.stopped:
            code = TAKE_ENDED
        else:
            log("s4-thresh stopped by itself")
            code = FAILED
        self.send([fb(EVENT_CC, code), fb(THRESH_CC, self.available())])

    def put_back(self):
        """Reconnects the inputs s4-thresh took from the track (its pre-roll lines). Returns whether they are all back.
        Takes JACK_WAIT seconds at most."""
        end = time.monotonic() + self.JACK_WAIT
        ok = all([jack(["jack_connect", src, dst], end) is not None for src, dst in self.swaps])  # a list: each runs
        if not ok:
            # jack_connect also fails when they are connected already (s4-thresh died after putting them back): look
            out = jack(["jack_lsp", "-c"], end)
            conns = connections(out) if out is not None else {}
            ok = all(dst in conns.get(src, ()) for src, dst in self.swaps)
        if not ok:
            log("the track's input may still be held back. Put it back with:",
                "; ".join(f"jack_connect {src} {dst}" for src, dst in self.swaps), "(or restart the S-4)")
        return ok

    def stop(self, timeout):
        """When the bridge exits: SIGTERM, then wait up to timeout seconds for s4-thresh to clean up. Then it tells
        s4tools that threshold REC goes with MIDI feedback (event 8 if a run was on, then 108 = 0), so a page doesn't
        go on showing a run, or offering one nothing can arm. MIDI feedback's next hello says it is back."""
        was = self.running()
        if was:
            self.quiet = True
            try:
                os.kill(self.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
            end = time.monotonic() + timeout
            while True:
                try:
                    pid, _ = os.waitpid(self.pid, os.WNOHANG)
                except ChildProcessError:
                    break
                if pid:
                    break
                if time.monotonic() >= end:
                    log(f"s4-thresh hasn't exited after {timeout} s")
                    break
                time.sleep(0.05)
            self.read()
            if self.buf:
                self.line(self.buf.decode(errors="replace").rstrip())
                self.buf = b""
            if self.fd is not None:
                os.close(self.fd)
                self.fd = None
            self.pid = None
        self.send(([fb(EVENT_CC, BRIDGE_EXIT)] if was else []) + [fb(THRESH_CC, 0)])
