#!/bin/sh
# demo_hidden.sh: records the S-4 playing the project CA RE, as it is, with MODES and with BLEND, for the demo
# video of those two hidden devices. tools/demo_hidden.html then makes the video from what lands in
# tools/uploads/hidden/.
#
#   sh tools/demo_hidden.sh S4_IP [--track N] [--mod N] [--secs S] [--video] [--yes]
#   S4_IP=... sh tools/demo_hidden.sh [options]
#
# UNTESTED ON THE S-4. It was written while the S-4 couldn't be reached. Some of what it does, s4panel.py and
# jackrec.py were tested doing, though not in this order and not with CA RE. Some has never been tried at all:
# starting and stopping playback with the panel's PLAY and checking it by its LED, recording the main out
# (mix:out_1/2: only track outs were), and moving up the MODULATION SOURCE menu with the hexagon. Watch the S-4's
# screen the first time it runs.
#
# ======================================== IT NEVER SAVES THE PROJECT ========================================
# CA RE is loaded fresh for each of the three takes, and once more at the end. The changes are in the app's
# memory only, and loading drops them.
# The square on the PROJECT page is SAVE (the hexagon SAVE AS, the circle NEW). The shape buttons are pressed only
# as: the triangle as LOAD on the PROJECT page, and as SELECT in the project browser and on a modulator's page;
# the circle as BACK in the browser and in the MODULATION SOURCE menu; the square and the hexagon to move down
# and up in that menu; and any of them with TRACK or MOD held, to pick a track or a modulator. Each comes after a
# screenshot shows which page is up. This script never saves and writes nothing to /data. Whether the app saves on its own while a project plays isn't known, so
# before anything changes a copy of CA RE's project.json comes to this computer (tools/uploads/hidden-backup/),
# and at the end its folder on the S-4 is checked against it: any change is reported loudly, with how to put
# the copy back. If a step fails, CA RE is loaded again the same way before it stops.
# ============================================================================================================
#
# Every sound in the video is the S-4 playing CA RE. Never make or synthesise music for a demo.
#
# S4_IP is the S-4's address on your network; there is no default. Needs key login as root (docs/S4-SAFETY.md,
# SSH and Wi-Fi), ssh and scp, experimental mode on, and CA RE on the S-4. Python on this computer only for
# --video. Runs in Git Bash on Windows or any POSIX shell.
#
#   --track N  the track whose FILTER becomes MODES (1-4, default 1). Pick the track whose sound suits a
#              resonator: a sustained or tonal part (pads, keys, a plucked line) rings best, a dry drum loop
#              least. The check lists each track's material and FILTER first.
#   --mod N    that track's modulator whose source becomes BLEND (1-4, default 4). It has to move something in
#              CA RE, or BLEND would change nothing you can hear: the check stops and names the ones that do.
#   --secs S   seconds per recording (default 16, 4 to 30). Kept short: jackrec.py holds a take in the S-4's
#              RAM until it writes the WAV.
#   --video    also record the S-4's screen while MODES and BLEND play (device/panel-shim/s4video.py, full size,
#              10 fps; on its own that cost the app no xruns). Without it the video shows the screenshots taken
#              every 3 s during each take.
#   --yes      don't ask before starting.
#
# What it does, printing each step:
#   - Copies the shim's scripts to /tmp/s4shim, and its helper, jackrec.py and screenshot.py to /tmp/s4demo (RAM:
#     nothing is installed), after clearing what an earlier run left there. Reads CA RE's project.json to check
#     the track and modulator in the scene selected when it was saved; changes nothing.
#   - Asks before going on: the project open on the S-4 now is dropped, saved or not.
#   - Copies CA RE's project.json, as it is then, to tools/uploads/hidden-backup/ on this computer.
#   - Starts the panel shim if it isn't running (the app restarts) and waits for the app to settle.
#   - Loads CA RE through the project browser, the way s4panel.py's load does, with its screen checks. (That
#     command takes only the S4T test projects, so the helper takes the same steps itself, for CA RE alone.)
#     Picks the track and shows its FILTER page.
#   - CA RE as it is: PLAY, then S seconds of the main out (mix:out_1 and 2) recorded inside the S-4 by
#     jackrec.py, then PLAY again to stop. A screenshot every 3 s. The app's xruns during the take are counted.
#   - Loads CA RE again (no save), so the MODES take starts from a fresh load as the as-is take did: whether
#     PLAY to stop rewinds the song, or resets its modulators, isn't known. The track and its FILTER page again.
#     FILTER to MODES (CTRL + FILTER, s4panel's set_type), its page, the same recording. MODES' knobs stay where
#     it starts them: their names aren't mapped yet.
#   - Loads CA RE again (no save): FILTER comes back exactly as saved, settings and all, and the BLEND take too
#     starts from a fresh load. The modulator's page, its source to BLEND, the same recording. Each take differs
#     from the as-is one in one device only.
#   - Makes the screenshots PNGs and copies the WAVs and PNGs to tools/uploads/hidden/, before anything else.
#     If a later step fails, the captures are here all the same; if the copy fails, they stay in /tmp/s4demo/out
#     on the S-4 and it says how to copy them.
#   - Puts the modulator's source back, then loads CA RE again without saving, which drops every change; stops
#     the shim if it started it; checks that CA RE's folder on the S-4 is as it was before the run; deletes
#     /tmp/s4demo.
# If a step fails, it stops there, loads CA RE again (no save), stops the shim if it started it, checks CA RE's
# folder the same way, and says why.
#
# Then, from the repo's top folder: python tools/devserver.py 8000 . and open
# http://localhost:8000/tools/demo_hidden.html in Chrome or Edge. It writes tools/uploads/s4tools-hidden-demo.webm.

set -u
ROOT=$(cd "$(dirname "$0")/.." && pwd) || exit 1
PROJECT='CA RE'
DEST=$ROOT/tools/uploads/hidden

say() { echo "   $*"; }
step() { echo; echo "== $*"; }
die() { echo; echo "STOPPED: $*" >&2; exit 1; }
usage() { awk 'NR > 1 && /^#/ { sub(/^# ?/, ""); print; next } NR > 1 { exit }' "$0"; }

HOST=; TRACK=1; MOD=4; SECS=16; VIDEO=0; YES=0
while [ $# -gt 0 ]; do
  case $1 in
    --track|--mod|--secs)
      [ $# -ge 2 ] || die "$1 needs a value (see --help)"
      case $1 in --track) TRACK=$2 ;; --mod) MOD=$2 ;; --secs) SECS=$2 ;; esac
      shift; shift ;;
    --track=*) TRACK=${1#*=}; shift ;;
    --mod=*) MOD=${1#*=}; shift ;;
    --secs=*) SECS=${1#*=}; shift ;;
    --video) VIDEO=1; shift ;;
    --yes|-y) YES=1; shift ;;
    -h|--help) usage; exit 0 ;;
    -*) die "unknown option: $1 (see --help)" ;;
    *) [ -z "$HOST" ] || die "one S-4 address only (got $HOST and $1)"; HOST=$1; shift ;;
  esac
done
[ -n "$HOST" ] || HOST=${S4_IP:-}
if [ -z "$HOST" ]; then
  echo "usage: sh tools/demo_hidden.sh S4_IP [--track N] [--mod N] [--secs S] [--video] [--yes]   (--help for more)" >&2
  die "no S-4 address: give it as the first argument, or set S4_IP. There is no default"
fi
case $HOST in *@*) ;; *) HOST=root@$HOST ;; esac
case $TRACK in 1|2|3|4) ;; *) die "--track: 1 to 4" ;; esac
case $MOD in 1|2|3|4) ;; *) die "--mod: 1 to 4" ;; esac
case $SECS in ''|*[!0-9]*) die "--secs: whole seconds, 4 to 30" ;; esac
[ "$SECS" -ge 4 ] && [ "$SECS" -le 30 ] || die "--secs: 4 to 30 (jackrec.py holds a take in the S-4's RAM)"

for f in device/panel-shim/S4 device/panel-shim/shimctl.sh device/panel-shim/s4panel.py device/panel-shim/glyphs.py \
    device/panel-shim/glyphs.json device/panel-shim/screenshot.py device/user-plugins/jackrec.py; do
  [ -f "$ROOT/$f" ] || die "$f is missing from this copy of s4tools"
done
PY=
if [ $VIDEO = 1 ]; then
  [ -f "$ROOT/device/panel-shim/s4video.py" ] || die "device/panel-shim/s4video.py is missing (needed for --video)"
  for p in python3 python py; do
    if "$p" -c 'import sys; sys.exit(sys.version_info < (3, 6))' >/dev/null 2>&1; then PY=$p; break; fi
  done
  [ -n "$PY" ] || die "--video needs Python 3 on this computer (python3, python or py); or leave --video out"
fi

SSH="ssh -o BatchMode=yes -o ConnectTimeout=10 -o ServerAliveInterval=15"
SCP="scp -q -o BatchMode=yes -o ConnectTimeout=10"
on_s4() { $SSH "$HOST" "$@"; }
run() {   # one step of the helper on the S-4; it prints what it does, and why it stopped
  on_s4 "cd /tmp/s4demo && python3 -u hidden.py $*" || die "that step failed on the S-4 (its reason is above)"
}

# ---------- putting the S-4 back, on every way out ----------
SHIM_RUNNING=0; STARTED_SHIM=0; STOPPED_SHIM=0; MADE_SHIM_DIR=0; COPIED=0; TOUCHED=0; KEEP_W=0; FINISHED=0
CLEANED=0; VPID=; CHECKED=0; CHANGING=0; DIFF=; TAKEN=0; GOT=0; INCOMING=
BACKUP_DIR=$ROOT/tools/uploads/hidden-backup
BACKUP=$BACKUP_DIR/CA_RE-project-$(date +%Y%m%d-%H%M%S).json
BACKUP_REL=${BACKUP#"$ROOT"/}
restore_s4() {   # stop, and load CA RE again without saving. 0 when that's done, or when it was never loaded
  on_s4 'cd /tmp/s4demo && python3 -u hidden.py restore'
  case $? in
    0) say "$PROJECT is loaded again, as it was saved"; return 0 ;;
    3) say "$PROJECT was never loaded, so nothing of this run is in the app"; return 0 ;;
    *) return 1 ;;
  esac
}
cleanup() {
  trap '' INT TERM HUP
  [ $CLEANED = 1 ] && return
  CLEANED=1
  [ -n "$VPID" ] && kill "$VPID" 2>/dev/null
  [ -n "$INCOMING" ] && [ -d "$INCOMING" ] && rm -rf "$INCOMING"   # a copy that didn't finish; the S-4 keeps its own
  bad=0
  if [ $TOUCHED = 1 ]; then
    step "Putting the S-4 back: stop, then load $PROJECT again without saving (that drops every change)"
    restore_s4 || bad=1
  fi
  if [ $STARTED_SHIM = 1 ]; then
    step "Stopping the panel shim this started (the app restarts without it)"
    if on_s4 'cd /tmp/s4shim && sh shimctl.sh stop'; then
      STOPPED_SHIM=1
    else
      say "it didn't stop: switch the S-4 off and on, which also brings the stock app back"
    fi
  fi
  if [ $CHECKED = 1 ] && [ $CHANGING = 1 ]; then
    step "Checking that $PROJECT's folder on the S-4 is as it was before the run"
    on_s4 'cd /tmp/s4demo && python3 -u hidden.py unchanged'
    case $? in 0) DIFF=no ;; 4) DIFF=yes ;; 5) DIFF=same ;; *) DIFF=unknown ;; esac
  fi
  if [ $MADE_SHIM_DIR = 1 ] && { [ $STOPPED_SHIM = 1 ] || [ $STARTED_SHIM = 0 ]; }; then
    on_s4 'rm -rf /tmp/s4shim' && say "deleted /tmp/s4shim on the S-4"
  fi
  if [ $COPIED = 1 ] && [ $KEEP_W = 0 ]; then
    on_s4 'rm -rf /tmp/s4demo' && say "deleted /tmp/s4demo on the S-4" ||
      say "couldn't delete /tmp/s4demo on the S-4 (it's in RAM: switching the S-4 off and on clears it)"
  fi
  if [ $TAKEN = 1 ] && [ $GOT = 0 ]; then
    echo
    echo "The three takes, their screenshots and hidden.json are still in /tmp/s4demo/out on the S-4 (in RAM:"
    echo "switching the S-4 off clears them, and the next run of this script clears them first). To copy them here"
    echo "without recording again, from the repo's top folder:"
    echo "  mkdir -p tools/uploads/hidden && ssh $HOST 'cd /tmp/s4demo/out && tar -cf - .' | (cd tools/uploads/hidden && tar -xf -)"
  fi
  if [ $bad = 1 ]; then
    echo
    if [ $STOPPED_SHIM = 1 ]; then
      echo "$PROJECT couldn't be loaded again, but the app restarted when the shim stopped, and that drops unsaved"
      echo "changes too."
    else
      echo "!!! $PROJECT couldn't be loaded again. The open project on the S-4 may still have MODES or BLEND in it,"
      echo "!!! in the app's memory only. DON'T SAVE IT. Load $PROJECT again on the S-4 (PROJECT, LOAD), or switch"
      echo "!!! the S-4 off and on: either drops the changes."
    fi
  fi
  case $DIFF in
    yes)
      echo
      echo "!!! $PROJECT's folder on the S-4 changed during this run (listed above). This script never saves, so the"
      echo "!!! app wrote it on its own. Its project.json from before the run is on this computer:"
      echo "!!!   $BACKUP_REL"
      echo "!!! To put it back: switch the S-4 off and on (it then starts with no project open), then from the"
      echo "!!! repo's top folder:"
      echo "!!!   ssh $HOST 'cat > \"/data/PROJECTS/$PROJECT.s4project/project.json\" && sync' < \"$BACKUP_REL\""
      echo "!!! and load $PROJECT on the S-4. Other files listed above can't be put back from that copy." ;;
    same)
      echo
      echo "$PROJECT's project.json was written again during this run (the app did it on its own), with the same"
      echo "content as before. Nothing needs putting back. The copy from before the run: $BACKUP_REL" ;;
    unknown)
      echo
      echo "!!! Couldn't check that $PROJECT's folder on the S-4 is unchanged. Its project.json from before the run"
      echo "!!! is $BACKUP_REL: compare it with the one on the S-4 before saving anything there." ;;
  esac
  if [ $FINISHED = 0 ]; then
    echo "This script saved nothing on the S-4."
    if [ $GOT = 1 ]; then
      echo "The captures were all copied to tools/uploads/hidden/ before it stopped: the video can be made from them"
      echo "(python tools/devserver.py 8000 . and http://localhost:8000/tools/demo_hidden.html)."
    elif [ $TAKEN = 1 ]; then
      echo "Copy the takes as above, or run it again once the reason above is fixed."
    else
      echo "Run it again once the reason above is fixed."
    fi
  fi
}
trap 'cleanup' EXIT
trap 'exit 130' INT TERM HUP

echo "demo_hidden.sh: MODES and BLEND in $PROJECT, on the S-4 at $HOST"
echo "(untested on the S-4 so far: watch its screen the first time. It never saves the project.)"

step "1. Logging in to the S-4"
on_s4 true || die "can't log in to $HOST over SSH with a key. Check the address, and that key login works (docs/S4-SAFETY.md, SSH and Wi-Fi)"
st=$(on_s4 '[ -d /tmp/s4shim ] && echo dir; [ -f /tmp/s4shim/s4shim.so ] && echo lib
  [ -d /opt/launcher/apps/factory ] && echo launcher
  for a in $(pidof S4); do grep -q s4shim /proc/$a/maps 2>/dev/null && echo running; done; true') ||
  die "can't read the S-4's state over SSH"
case $st in *running*) SHIM_RUNNING=1 ;; esac
if [ $SHIM_RUNNING = 1 ]; then
  say "the app runs with the panel shim already"
else
  case $st in
    *launcher*) say "the app runs without the panel shim: it will be started (the app restarts)" ;;
    *) die "the app runs without the panel shim, and starting it needs the Launcher, which this S-4 hasn't got (device/panel-shim/README.md, How it works). Nothing was changed" ;;
  esac
fi

step "2. Copying the shim's scripts to /tmp/s4shim, and the recorder and helper to /tmp/s4demo (RAM; nothing is installed)"
on_s4 'mkdir -p /tmp/s4shim /tmp/s4demo/out' || die "can't make the folders in /tmp on the S-4"
COPIED=1
case $st in *dir*) ;; *) MADE_SHIM_DIR=1 ;; esac
$SCP "$ROOT/device/panel-shim/S4" "$ROOT/device/panel-shim/shimctl.sh" "$ROOT/device/panel-shim/s4panel.py" \
  "$ROOT/device/panel-shim/glyphs.py" "$ROOT/device/panel-shim/glyphs.json" "$HOST:/tmp/s4shim/" ||
  die "copying the shim's scripts to /tmp/s4shim failed"
$SCP "$ROOT/device/user-plugins/jackrec.py" "$ROOT/device/panel-shim/screenshot.py" "$HOST:/tmp/s4demo/" ||
  die "copying jackrec.py and screenshot.py to /tmp/s4demo failed"
if [ $SHIM_RUNNING = 0 ]; then
  if [ -f "$ROOT/device/panel-shim/s4shim.so" ]; then
    # under another name first, then renamed: never overwrite a copy the app has loaded
    $SCP "$ROOT/device/panel-shim/s4shim.so" "$HOST:/tmp/s4shim/s4shim.so.new" &&
      on_s4 'mv /tmp/s4shim/s4shim.so.new /tmp/s4shim/s4shim.so' || die "copying s4shim.so failed"
  else
    case $st in
      *lib*) say "using the s4shim.so already in /tmp/s4shim on the S-4" ;;
      *) die "no device/panel-shim/s4shim.so here and none on the S-4: build it first (device/panel-shim/README.md, Use)" ;;
    esac
  fi
fi
on_s4 'cat > /tmp/s4demo/hidden.py' <<'HIDDEN_PY' || die "copying the helper to /tmp/s4demo failed"
"""The S-4 side of tools/demo_hidden.sh, which writes it to /tmp/s4demo/hidden.py and runs it one step at a time:

    python3 hidden.py fresh                              clear what an earlier run left here
    python3 hidden.py check --track N --mod N --secs S   read CA RE's project.json and check; changes nothing
    python3 hidden.py keep                               note CA RE's folder, and copy its project.json here
    python3 hidden.py settle | ready                     after a restart, wait for the app; check the shim answers
    python3 hidden.py load | prep | reload | take NAME [--video] | modes | blend | convert | mod_back | restore
    python3 hidden.py unchanged                          is CA RE's folder as check found it?

It drives the app through s4shim (s4panel.py in /tmp/s4shim) and records the main out with jackrec.py. IT NEVER
SAVES THE PROJECT: the square on the PROJECT page is SAVE. While that page is up only its triangle (LOAD) is
pressed; the other shape buttons only with TRACK or MOD held, or in the MODULATION SOURCE menu, each after a
screenshot shows the PROJECT page isn't up, or that the menu is. reload and restore load CA RE again, which drops
every change made in the app's memory. A step stopped by SIGTERM (restore sends it to one still running)
puts a menu back and stops playing on its way out.
Exit codes besides 0 and 1: restore 3 when CA RE was never loaded (nothing to undo); unchanged 4 when CA RE's
folder changed, 5 when only its project.json was written again with the same content.
"""
import argparse
import hashlib
import json
import math
import os
import re
import shutil
import signal
import subprocess
import sys
import time

sys.path.insert(0, '/tmp/s4shim')
import s4panel as P   # noqa: E402
import screenshot     # noqa: E402  (beside this file: png() and upright())

PROJECT = 'CA RE'
EXPERIMENTAL = '/data/__torso_experimental_mode__'
W = os.path.dirname(os.path.abspath(__file__))
OUT = W + '/out'
STATE = W + '/state.json'
PIDFILE = W + '/run.pid'
BEFORE = W + '/before.json'     # CA RE's project.json as check read it; the computer keeps a copy
JACKREC = W + '/jackrec.py'
PORTS = 'mix:out_1,mix:out_2'   # the main out, as it goes to the S-4's own output (docs/S4-DEVICE-MAP.md, 8)
LEAD, TAIL = 1.5, 1.0           # seconds recorded before PLAY is pressed, and after the take
SHOT_FIRST, SHOT_EVERY = 1.5, 3.0
MATERIALS = ['DISC', 'TAPE', 'POLY', 'USER', 'BYPASS']
FILTERS = P.TYPES['filter']     # RING, MODES, USER, BYPASS: in the order of the project's filter.selected
MOD_DEFAULT = ['RANDOM', 'RANDOM', 'WAVE', 'WAVE']   # a track modulator's type when the project stores none


def say(*a):
    try:
        print('  ', *a, flush=True)
    except OSError:   # the computer's ssh has gone: carry on quietly
        pass


def state():
    try:
        with open(STATE) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save(st):
    with open(STATE + '.new', 'w') as f:
        json.dump(st, f, indent=1)
    os.replace(STATE + '.new', STATE)


def update(**kw):
    st = state()
    st.update(kw)
    save(st)
    return st


def xruns():
    """How many xruns the app's log has (a line each)."""
    r = subprocess.run(['grep', '-c', 'xrun', P.APPLOG], capture_output=True, text=True)
    try:
        return int(r.stdout.strip() or 0)
    except ValueError:
        return 0


def shim_running():
    for p in subprocess.run(['pidof', 'S4'], capture_output=True, text=True).stdout.split():
        try:
            with open(f'/proc/{p}/maps') as f:
                if 's4shim' in f.read():
                    return True
        except OSError:
            pass
    return False


# ---------- reading CA RE's project.json (nothing is written) ----------

def pick(names, v, default):
    return names[v] if isinstance(v, int) and 0 <= v < len(names) else default


def mod_type(tr, m):
    return pick(P.MOD_TYPES, (tr.get(f'modulator{m}') or {}).get('selected'), MOD_DEFAULT[m - 1])


def targets(tr, m):
    """What modulator m of a track moves: 'DEVICE PARAM' for each routing of it with an amount."""
    key, out = str(m - 1), []
    for devs in (tr.get('modulator_mappings') or {}).values():
        for dev, params in (devs.items() if isinstance(devs, dict) else []):
            for par, routes in (params.items() if isinstance(params, dict) else []):
                r = routes.get(key) if isinstance(routes, dict) else None
                if isinstance(r, dict) and r.get('value', 1) != 0:
                    out.append(f'{dev} {par}'.upper())
    return out


def project_dir():
    return f'{P.PROJECTS}/{PROJECT}.s4project'


def snapshot():
    """CA RE's folder now: project.json's sha256, and each file's size and time of change."""
    path, files = project_dir(), {}
    for d, _, names in os.walk(path):
        for n in names:
            st = os.stat(os.path.join(d, n))
            files[os.path.relpath(os.path.join(d, n), path)] = [st.st_size, st.st_mtime_ns]
    with open(path + '/project.json', 'rb') as f:
        return {'sha256': hashlib.sha256(f.read()).hexdigest(), 'files': files}


def scene_tracks(scenes, keys, key):
    """The four tracks of scene key as the app plays them: an empty modulator block is the scene before's
    (carried over), and an empty FILTER block keeps the scene before's type (tools/make_schema.py, VERIFY2)."""
    tracks = [dict(tr) for tr in (scenes[key].get('tracks') or [])]
    earlier = keys[:keys.index(key)]
    for t, tr in enumerate(tracks[:4]):
        for slot in ['filter'] + [f'modulator{m}' for m in range(1, 5)]:
            if tr.get(slot):
                continue
            for k in reversed(earlier):
                prev = scenes[k].get('tracks') or []
                if len(prev) > t and prev[t].get(slot):
                    tr[slot] = prev[t][slot]
                    break
    return tracks


def check(track, mod, secs):
    if not os.path.isdir(P.PROJECTS):
        sys.exit(f'no {P.PROJECTS}: is the S-4 in USB storage mode? Eject it there first')
    path = project_dir()
    if not os.path.isdir(path):
        near = [e[:-len('.s4project')] for e in sorted(os.listdir(P.PROJECTS))
                if e.endswith('.s4project') and e.upper().startswith('CA')]
        sys.exit(f'no project named "{PROJECT}" on the S-4 (no {path})'
                 + (f'. Projects whose names start with CA: {", ".join(near)}' if near else ''))
    if not os.path.exists(EXPERIMENTAL):
        sys.exit(f'experimental mode is off (no {EXPERIMENTAL}), so no menu offers MODES or BLEND. Turn it on '
                 "(s4tools' Plugins view, or an empty file of that name) and switch the S-4 off and on")
    try:
        with open(path + '/project.json') as f:
            proj = json.load(f)
    except (OSError, ValueError) as e:
        sys.exit(f"can't read {PROJECT}'s project.json: {e}")
    data = proj.get('data') or {}
    scenes = data.get('scenes') or {}
    keys = sorted((k for k in scenes if str(k).isdigit()), key=int)
    if not keys:
        sys.exit(f"{PROJECT}'s project.json has no scenes")
    sel = data.get('selected_scene')
    key = str(sel) if isinstance(sel, int) and str(sel) in keys else keys[0]
    tracks = scene_tracks(scenes, keys, key)
    if len(tracks) < 4:
        sys.exit(f"{PROJECT}'s project.json has no four tracks in scene {int(key) + 1}")
    say(f'{PROJECT}: {len(keys)} scene(s). Scene {int(key) + 1}, '
        + ('the one selected when it was saved' if key == str(sel) else
           'its first (no scene it holds is stored as the selected one)')
        + ', as its project.json has it:')
    for t, tr in enumerate(tracks[:4], 1):
        mat = pick(MATERIALS, (tr.get('material') or {}).get('selected'), 'DISC')
        fil = pick(FILTERS, (tr.get('filter') or {}).get('selected'), 'RING')
        mods = []
        for m in range(1, 5):
            n = len(targets(tr, m))
            mods.append(f'{m} {mod_type(tr, m)}' + (f' ({n} routing{"s" * (n != 1)})' if n else ''))
        say(f'  T{t} {"<" if t == track else " "} {mat:6s} FILTER {fil:6s} modulators {", ".join(mods)}')
    tr = tracks[track - 1]
    fil = pick(FILTERS, (tr.get('filter') or {}).get('selected'), 'RING')
    if fil == 'MODES':
        sys.exit(f"track {track}'s FILTER is MODES already in {PROJECT}: pick another track (--track N)")
    typ = mod_type(tr, mod)
    if typ == 'BLEND':
        sys.exit(f'modulator {mod} of track {track} is BLEND already in {PROJECT}: pick another one (--mod N)')
    tg = targets(tr, mod)
    if not tg:
        here = [m for m in range(1, 5) if targets(tr, m)]
        there = [f'--track {t} --mod {m}' for t in range(1, 5) for m in range(1, 5) if targets(tracks[t - 1], m)]
        hint = (f'On track {track}, modulator{"s" * (len(here) > 1)} {" and ".join(map(str, here))} '
                f'{"do" if len(here) > 1 else "does"}: --mod {here[-1]}' if here else
                f'None of track {track}\'s do. Elsewhere: {"; ".join(there)}' if there else
                f'No track modulator moves anything in {PROJECT}, so BLEND has nothing to show in it')
        sys.exit(f'modulator {mod} of track {track} moves nothing in {PROJECT} (no routing in scene {int(key) + 1}), '
                 f'so BLEND there would change nothing you can hear. {hint}')
    say(f"track {track}: FILTER {fil} becomes MODES; modulator {mod} ({typ}, which moves {', '.join(tg)}) "
        'becomes BLEND')
    with open('/proc/meminfo') as f:
        free = next((int(line.split()[1]) // 1024 for line in f if line.startswith('MemAvailable:')), 0)
    vfs = os.statvfs('/tmp')
    tmp = vfs.f_bavail * vfs.f_frsize // 2 ** 20
    say(f'{free} MB of RAM free, {tmp} MB in /tmp')
    if free < 150:
        sys.exit(f'only {free} MB of RAM free: switch the S-4 off and on first (docs/S4-SAFETY.md)')
    if tmp < 80:
        sys.exit(f'only {tmp} MB free in /tmp: switch the S-4 off and on first')
    save({'track': track, 'mod': mod, 'secs': secs, 'scene': int(key) + 1, 'filter_was': fil, 'mod_was': typ,
          'mod_targets': tg})


def keep():
    """Just before anything changes: CA RE's folder as it is now, and its project.json as before.json, which the
    computer copies. unchanged() compares against them."""
    try:
        with open(project_dir() + '/project.json', 'rb') as f:
            raw = f.read()
        before = snapshot()
    except OSError as e:
        sys.exit(f"can't read {PROJECT}'s project.json: {e}")
    with open(BEFORE, 'wb') as f:
        f.write(raw)
    update(before=before)
    say(f"{PROJECT}'s project.json, {len(raw)} bytes, kept as it is now")


def unchanged():
    """Is CA RE's folder as check found it? Exits 4 if not, 5 if only project.json was written again with the
    same content."""
    b = state().get('before')
    if not b:
        sys.exit(f"no record of {PROJECT}'s folder from before the run (keep): can't compare")
    now = snapshot()
    if now == b:
        say(f"{PROJECT}'s folder on the S-4 is as it was: project.json byte for byte, and no file in it changed")
        return
    names = sorted(k for k in set(b['files']) | set(now['files']) if b['files'].get(k) != now['files'].get(k))
    if now['sha256'] != b['sha256'] and 'project.json' not in names:
        names = sorted(names + ['project.json'])
    for n in names:
        was, got = b['files'].get(n), now['files'].get(n)
        say(f'!!! {n}: ' + ('new' if was is None else 'gone' if got is None else
                            f'{was[0]} bytes before, {got[0]} now, written during the run'))
    try:
        with open(project_dir() + '/project.json', 'rb') as f, open(BEFORE, 'rb') as g:
            same = json.loads(f.read()) == json.loads(g.read())
    except (OSError, ValueError):
        same = False
    if names == ['project.json'] and same:
        say('project.json was written again, with the same content')
        sys.exit(5)
    say(f"!!! {PROJECT}'s folder on the S-4 changed during the run")
    sys.exit(4)


# ---------- the app ----------

def settle():
    """After the app restarts: wait until it runs with the shim and its log has had no xrun for 10 s."""
    t0, last, quiet = time.time(), -1, 0
    while quiet < 10:
        if time.time() - t0 > 150:
            sys.exit("the app hasn't settled 150 s after the restart (sh /tmp/s4shim/shimctl.sh status: what runs)")
        n = xruns()
        quiet = quiet + 1 if shim_running() and n == last else 0
        last = n
        time.sleep(1)
    say(f'the app has settled ({time.time() - t0:.0f} s)')


def ready():
    if not shim_running():
        sys.exit("the app isn't running with the shim (sh /tmp/s4shim/shimctl.sh status)")
    r = subprocess.run(['grep', '-q', 'EXPERIMENTAL MODE ON', P.APPLOG])
    if r.returncode:
        sys.exit("the app's log doesn't say EXPERIMENTAL MODE ON: it started before the mode was turned on. "
                 'Restart it (sh /tmp/s4shim/shimctl.sh start) and run this again')
    s = P.Screen()   # stops if the shim takes no screenshot
    P.idle()         # stops if the shim is too old for its state dump
    say(f'the shim answers; experimental mode is on; the screen shows: {s.view()}')


def load_project():
    """Load CA RE the app's own way, as s4panel.py's load does, with its checks of the screen before each press:
    PROJECT, LOAD (the triangle), SELECT to CA RE, its row, scroll bar and name checked, then SELECT (the triangle).
    s4panel's load takes only the S4T test projects, so this takes the same steps for this one project. Loading
    writes nothing; the project that was open is dropped, saved or not."""
    entries = sorted(e for e in os.listdir(P.PROJECTS) if not e.startswith('.'))
    want = PROJECT + '.s4project'
    if want not in entries:
        sys.exit(f'no {P.PROJECTS}/{want}')
    v = P.Screen().view()
    if v == 'source':
        P.press(['circle'], 120, quiet=True)   # BACK: the source menu closes with nothing changed
        v = P.Screen().view()
    if v == 'other':
        P.press(['project'], 120)
        v = P.Screen().view()
    if v == 'project':
        P.press(['triangle'], 120)   # LOAD
        v = P.Screen().view()
    if v != 'browser':
        sys.exit(f"the project browser didn't open (the screen shows: {v}); stopped")
    P.goto('browser', len(entries), entries.index(want), want, PROJECT)
    update(loaded=True)
    log = P.AppLog(every=True)
    P.press(['triangle'], 120)   # SELECT
    P.wait_log(log, re.compile(re.escape(f'Loading project from {P.PROJECTS}/{want}')), 'loaded ' + PROJECT)
    P.press(['material'], 120)   # back to the track's pages


def stop_playing():
    for _ in range(3):
        if not P.playing():
            return True
        P.press(['play'], 120, quiet=True)
        time.sleep(0.3)
    say('the S-4 still plays: press PLAY on it')
    return False


def lit(page):
    """True if a page button is lit (its page is up), False if not, None if the shim hasn't seen the LEDs yet."""
    rgb = P.leds().get(page)
    return None if rgb is None else max(rgb) >= 0x500


def show(page, other_page_up=False):
    """Bring up a page of the track with one press of its button: when the screen is known to show another page,
    or its button's LED is known to be off. Lit, or not known, it isn't pressed: a second press isn't needed."""
    if other_page_up or lit(page) is False:
        P.press([page], 120, quiet=True)
        time.sleep(0.4)
    if not lit(page):
        say(f"(the {page.upper()} button isn't known to be lit: the screenshot may show another page)")


def grab(name):
    """A full-size screenshot, kept as NAME.ppm until convert_ppms() makes it a PNG. Returns when it was asked for."""
    t = time.time()
    P.Screen()
    shutil.copyfile(P.SHOT, f'{W}/{name}.ppm')
    return t


def still(name):
    time.sleep(0.3)
    grab(name)
    st = state()
    st.setdefault('stills', {})[name] = name + '.png'
    save(st)
    convert_ppms()
    say(f'screenshot: {name}.png')


def convert_ppms():
    """Each NAME.ppm (the shim's 640 x 960, turned) as OUT/NAME.png, upright and full size (960 x 640)."""
    os.makedirs(OUT, exist_ok=True)
    for f in sorted(os.listdir(W)):
        if f.endswith('.ppm'):
            d = open(f'{W}/{f}', 'rb').read()
            head = d.split(b'\n', 3)
            w, h = map(int, head[1].split())
            screenshot.png(f'{OUT}/{f[:-4]}.png', screenshot.upright(head[3], w, h, 1))
            os.unlink(f'{W}/{f}')


def tail(path, n=8):
    try:
        return '\n'.join(open(path, errors='replace').read().splitlines()[-n:])
    except OSError:
        return ''


def video_offset(t_play):
    """Seconds from the start of the screen recording (s4video.py, run from the computer) to PLAY: the shim logs
    the video's start ("HH:MM:SS.ffffff video: on for ...") on the same clock as time.time()."""
    try:
        lines = open(P.SHIMLOG, errors='replace').read().splitlines()
    except OSError:
        return None
    for line in reversed(lines):
        m = re.match(r'(\d\d):(\d\d):(\d\d\.\d+) video: on for', line)
        if m:
            von = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
            d = (t_play % 86400 - von) % 86400
            return round(d, 3) if d < 60 else None
    return None


def connected(rec, n, limit=8.0):
    """Wait until jack_lsp -c shows jackrec's n inputs connected. Its start (Python, libjack, the connects) can
    take longer than LEAD on a busy S-4, and it records only once it has connected."""
    want, t0 = [f'jackrec:in_{i + 1}' for i in range(n)], time.time()
    while time.time() - t0 < limit and rec.poll() is None:
        try:
            out = subprocess.run(['jack_lsp', '-c'], capture_output=True, text=True, timeout=5).stdout
        except (OSError, subprocess.TimeoutExpired):
            return False
        links, cur = {}, None
        for line in out.splitlines():
            if line[:1].isspace():
                if cur:
                    links[cur].append(line.strip())
            else:
                cur = line.strip()
                links.setdefault(cur, [])
        if all(links.get(p) for p in want):
            return True
        time.sleep(0.25)   # each jack_lsp is a JACK client: not too often
    return False


def take(name, video):
    """PLAY, record the main out for secs seconds with jackrec.py, PLAY again to stop. A screenshot every 3 s."""
    secs = state()['secs']
    if not stop_playing():
        sys.exit("the S-4 doesn't stop playing; stopped")
    os.makedirs(OUT, exist_ok=True)
    wav, logname = f'{OUT}/{name}.wav', f'{W}/{name}.jackrec.txt'
    x0 = xruns()
    say(f'recording {name}.wav: {secs} s of the main out ({PORTS}) with jackrec.py; PLAY after {LEAD:g} s')
    with open(logname, 'w') as logf:
        rec = subprocess.Popen([sys.executable, '-u', JACKREC, '--ports', PORTS, '--seconds',
                                f'{LEAD + secs + TAIL:g}', '--out', wav], stdout=logf, stderr=subprocess.STDOUT)
    shots, t_play, stopped = [], None, False
    try:
        if not connected(rec, len(PORTS.split(','))):
            sys.exit(f"jackrec.py didn't connect to {PORTS} within 8 s, so PLAY wasn't pressed:\n" + tail(logname))
        time.sleep(LEAD)
        if rec.poll() is not None:
            sys.exit('jackrec.py quit at once:\n' + tail(logname))
        t_play = time.time()
        P.press(['play'], 120, quiet=True)
        if not P.playing():
            sys.exit("PLAY didn't start the S-4 (its LED doesn't pulse); stopped")
        say('playing')
        due, k = SHOT_FIRST, 1
        while rec.poll() is None:
            el = time.time() - t_play
            # jackrec prints its first row once the recording is over (unbuffered: -u)
            if el > LEAD + secs + TAIL + 0.5 or re.search(r'^\s*\d+\.\ds ', tail(logname, 40), re.M):
                break
            if due <= el < secs - 1:
                t = grab(f'{name}_{k}') - t_play
                shots.append({'png': f'{name}_{k}.png', 't': round(t + 0.03, 2)})
                k += 1
                due += SHOT_EVERY
            time.sleep(0.05)
        stopped = stop_playing()
        say('stopped; jackrec.py writes the WAV')
        rec.wait(180)
    finally:
        if rec.poll() is None:
            rec.terminate()
            try:
                rec.wait(5)
            except subprocess.TimeoutExpired:
                rec.kill()
        if not stopped:
            stop_playing()
    text = open(logname, errors='replace').read()
    if rec.returncode or 'could not connect' in text or not os.path.exists(wav):
        sys.exit(f'jackrec.py failed ({rec.returncode}):\n' + tail(logname))
    peak = max((float(x) for x in re.findall(r'peak\s+([0-9.]+)', text)), default=0)
    xr = xruns() - x0
    db = f'{20 * math.log10(peak):.1f} dB' if peak > 0 else 'silent'
    say(f'{name}.wav: peak {peak:.3f} ({db}), {len(shots)} screenshots, {xr} xrun{"s" * (xr != 1)} while it played'
        + (' (a click each: run again if there are many)' if xr else ''))
    if peak < 0.003:
        sys.exit(f'{name}.wav is silent (peak under -50 dB): does {PROJECT} play from PLAY, with its levels up?')
    entry = {'wav': f'{name}.wav', 'peak': round(peak, 4), 'xruns': xr, 'shots': shots}
    if video:
        off = video_offset(t_play)
        if off is None:
            say("(no screen recording started in the last minute: the video uses the screenshots)")
        else:
            entry['video'] = {'png': f'{name}_video.png', 'play_at': off}
            say(f'PLAY came {off:.2f} s into the screen recording')
    st = state()
    st.setdefault('takes', {})[name] = entry
    save(st)
    convert_ppms()
    manifest()   # out/ holds a whole set after each take, even if a later step fails


def modes():
    st = state()
    was = P.set_type('filter', FILTERS.index('MODES'))   # CTRL + FILTER: the menu opens at the slot's type
    update(filter_now=was, changed=True)
    if was == 'MODES':
        sys.exit(f"track {st['track']}'s FILTER was MODES already (the as-is take has it): pick another track")
    say(f"track {st['track']}'s FILTER: {was} -> MODES" + ('' if was == st['filter_was'] else
                                                            f" (project.json said {st['filter_was']})"))
    time.sleep(0.5)
    show('filter')
    still('modes_page')


def to_filter_page():
    """The track, and its FILTER page: where each take starts from."""
    pick_track(state()['track'])
    show('filter', other_page_up=True)   # track() leaves the TRACK page up


def reload():
    """CA RE loaded again (no save) before the MODES take and before the BLEND take, so that each starts from a
    fresh load, as the as-is take did, and differs from it in one device only. Whether PLAY to stop rewinds the
    song, or resets the modulators, isn't known. Loading also puts FILTER back exactly as saved, its settings too:
    whether a type keeps them through a round trip in the menu isn't known either."""
    st = state()
    say(f'loading {PROJECT} again (no save), so the next take starts from a fresh load as the as-is one did'
        + (f": track {st['track']}'s FILTER comes back as saved ({st['filter_now']})" if st.get('filter_now') else ''))
    load_project()
    to_filter_page()


def off_project_page():
    """The square is SAVE on the PROJECT page: before a shape button is pressed with TRACK or MOD held, MATERIAL
    takes the screen to the track's pages if the PROJECT page (or its browser) is up."""
    if P.Screen().view() in ('project', 'browser'):
        P.press(['material'], 120, quiet=True)
        if P.Screen().view() in ('project', 'browser'):
            sys.exit("the PROJECT page stays up: stopped before pressing a shape button")


def pick_track(n):
    off_project_page()
    P.track(n)


def mod_page(n):
    """Modulator n's page: MOD held and the nth shape button, unless it's showing (that would close it)."""
    if P.Screen().modulator() != n:
        off_project_page()
        P.press(['mod', P.SHAPES[n - 1]], 200, quiet=True)
    if P.Screen().modulator() != n:
        sys.exit(f"modulator {n}'s page didn't open; stopped")


def in_menu():
    """The square is SAVE on the PROJECT page, the hexagon SAVE AS and the circle NEW: they're pressed only after a
    screenshot shows the MODULATION SOURCE menu, where they move down, move up and close it."""
    if P.Screen().view() != 'source':
        sys.exit("the MODULATION SOURCE menu isn't on screen: stopped before pressing a shape button")


def close_menu():
    try:
        if P.Screen().view() == 'source':
            P.press(['circle'], 120, quiet=True)   # BACK: closes it with nothing changed
    except BaseException:
        pass


def set_source(n, want):
    """Modulator n's source to want: its page, SELECT (the triangle) opens the MODULATION SOURCE menu where its
    cursor was last left (not at the source), the square moves down, the hexagon up, SELECT picks."""
    mod_page(n)
    P.press(['triangle'], 120, quiet=True)
    s = P.Screen()
    r = s.menu_row()
    if s.view() != 'source' or r is None:
        sys.exit("the modulation source menu didn't open; stopped")
    goal = P.MOD_TYPES.index(want)
    try:
        while r != goal:
            btn, d = ('square', 1) if goal > r else ('hexagon', -1)
            in_menu()
            P.press([btn], 120, quiet=True)
            got = P.Screen().menu_row()
            if got != r + d:
                sys.exit(f'the source menu went from {P.MOD_TYPES[r]} to row {got}; closed it, nothing picked')
            r = got
        in_menu()
    except BaseException:
        close_menu()
        raise
    P.press(['triangle'], 120, quiet=True)   # SELECT picks it
    time.sleep(0.5)
    s = P.Screen()
    if s.view() == 'source':
        close_menu()
        sys.exit(f"picking {want} didn't close the source menu; closed it with BACK and stopped")
    say(f'modulator {n}: {want}' + ('' if s.modulator() == n else " (its page's header box isn't the one expected)"))


def blend():
    st = state()
    mod_page(st['mod'])
    still('mod_before')
    update(changed=True)
    set_source(st['mod'], 'BLEND')
    still('blend_page')


def mod_back():
    st = state()
    if st['mod_was'] not in ('WAVE', 'RANDOM', 'FOLLOW', 'ADSR'):
        say(f"modulator {st['mod']} was {st['mod_was']}: loading {PROJECT} again next puts it back")
        return
    try:
        set_source(st['mod'], st['mod_was'])
    except SystemExit as e:   # nothing is recorded after this: loading CA RE again puts it back all the same
        say(f"couldn't put it back here ({e}): loading {PROJECT} again next puts it back")


def other_step():
    """The pid of a step of this helper that still runs (run.pid, checked to be hidden.py), or None."""
    try:
        pid = int(open(PIDFILE).read())
        with open(f'/proc/{pid}/cmdline', 'rb') as f:
            cmd = f.read().split(b'\0')
    except (OSError, ValueError):
        return None
    return pid if pid != os.getpid() and any(a.endswith(b'hidden.py') for a in cmd) else None


def fresh():
    """Before a run: stop if a step of an earlier one still runs, else clear what it left (state, captures)."""
    pid = other_step()
    if pid:
        sys.exit(f'a step of an earlier run is still running on the S-4 (pid {pid}): wait a minute and run this '
                 'again, or switch the S-4 off and on')
    left = [f for f in os.listdir(W) if f in ('state.json', 'state.json.new', 'run.pid', 'before.json')
            or f.endswith(('.ppm', '.jackrec.txt'))]
    out = os.listdir(OUT) if os.path.isdir(OUT) else []
    if left or out:
        say(f'clearing what an earlier run left in {W}: '
            + ', '.join(left + ([f'{len(out)} capture(s) in out/'] if out else [])))
    for f in left:
        os.unlink(f'{W}/{f}')
    shutil.rmtree(OUT, ignore_errors=True)
    os.makedirs(OUT)


def stop_other():
    """A step may still run on the S-4 if the computer's ssh went away: SIGTERM lets it close a menu and stop."""
    pid = other_step()
    if not pid:
        return
    try:
        os.kill(pid, signal.SIGTERM)
    except OSError:
        return
    for _ in range(100):
        if other_step() != pid:
            break
        time.sleep(0.1)
    else:
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass
    say(f'stopped a step that was still running ({pid})')


def leave_project_pages():
    """Off the PROJECT page or its browser, without loading anything: MATERIAL, and in the browser BACK (the
    circle) only after a screenshot shows the browser, then MATERIAL from the PROJECT page."""
    try:
        for _ in range(2):
            v = P.Screen().view()
            if v not in ('project', 'browser', 'source'):
                return
            if v == 'source':
                P.press(['circle'], 120, quiet=True)   # BACK: the source menu closes with nothing changed
                continue
            P.press(['material'], 120, quiet=True)
            if v == 'browser' and P.Screen().view() == 'browser':
                P.press(['circle'], 120, quiet=True)   # BACK in the browser
        if P.Screen().view() in ('project', 'browser'):
            say('the PROJECT page is still up: press MATERIAL on the S-4 (not the square: that is SAVE)')
    except SystemExit:   # no screenshot: leave the screen as it is
        pass


def restore():
    """Stop, and load CA RE again if it was loaded (exit 3 if it never was: nothing of the run is in the app)."""
    stop_other()
    P.send(['x'])   # drop any panel frames left, and let go of a held button
    time.sleep(0.3)
    stop_playing()
    if not state().get('loaded'):
        leave_project_pages()
        say(f'{PROJECT} was never loaded: the project that was open before stays open, unchanged')
        sys.exit(3)
    say(f'loading {PROJECT} again: that drops every change made to it here (nothing was saved)')
    load_project()
    update(changed=False)


def manifest():
    """OUT/hidden.json: what has been captured so far, for tools/demo_hidden.html."""
    st = state()
    m = {'made_by': 'tools/demo_hidden.sh', 'when': time.strftime('%Y-%m-%d %H:%M'), 'project': PROJECT,
         'scene': st.get('scene'), 'track': st['track'], 'mod': st['mod'], 'secs': st['secs'], 'ports': PORTS,
         'filter_was': st.get('filter_now') or st['filter_was'], 'mod_was': st['mod_was'],
         'mod_targets': st['mod_targets'], 'stills': st.get('stills', {}), 'takes': st.get('takes', {})}
    with open(OUT + '/hidden.json.new', 'w') as f:
        json.dump(m, f, indent=1)
    os.replace(OUT + '/hidden.json.new', OUT + '/hidden.json')
    return m


def convert():
    os.nice(5)
    convert_ppms()
    m = manifest()
    for k, t in m['takes'].items():
        say(f"{k}: {t['wav']}, peak {t['peak']}, {t['xruns']} xruns, {len(t['shots'])} screenshots"
            + (', screen video' if 'video' in t else ''))
    say('hidden.json lists them')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('what', choices=['fresh', 'check', 'keep', 'settle', 'ready', 'load', 'prep', 'reload', 'take',
                                     'modes', 'blend', 'convert', 'mod_back', 'restore', 'unchanged'])
    ap.add_argument('name', nargs='?')
    ap.add_argument('--track', type=int, default=1)
    ap.add_argument('--mod', type=int, default=4)
    ap.add_argument('--secs', type=int, default=16)
    ap.add_argument('--video', action='store_true')
    o = ap.parse_args()

    def stop(*_):
        raise SystemExit(143)
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGHUP, stop)
    mine = o.what not in ('fresh', 'restore', 'unchanged')   # those read run.pid, or run after the steps
    if mine:
        with open(PIDFILE, 'w') as f:
            f.write(str(os.getpid()))
    try:
        if o.what == 'fresh':
            fresh()
        elif o.what == 'unchanged':
            unchanged()
        elif o.what == 'check':
            check(o.track, o.mod, o.secs)
        elif o.what == 'keep':
            keep()
        elif o.what == 'settle':
            settle()
        elif o.what == 'ready':
            ready()
        elif o.what == 'load':
            load_project()
        elif o.what == 'prep':
            to_filter_page()
            still('filter_before')
        elif o.what == 'reload':
            reload()
        elif o.what == 'take':
            if o.name not in ('asis', 'modes', 'blend'):
                sys.exit('take: asis, modes or blend')
            take(o.name, o.video)
        elif o.what == 'modes':
            modes()
        elif o.what == 'blend':
            blend()
        elif o.what == 'mod_back':
            mod_back()
        elif o.what == 'restore':
            restore()
        elif o.what == 'convert':
            convert()
    finally:
        try:
            if mine and int(open(PIDFILE).read()) == os.getpid():
                os.unlink(PIDFILE)
        except (OSError, ValueError):
            pass


if __name__ == '__main__':
    main()
HIDDEN_PY

KEEP_W=1   # until fresh has checked that no step of an earlier run still works from /tmp/s4demo
run fresh
KEEP_W=0

step "3. Checking $PROJECT, experimental mode, track $TRACK and modulator $MOD (this reads; it changes nothing)"
run check --track "$TRACK" --mod "$MOD" --secs "$SECS"

if [ $YES = 0 ]; then
  echo
  echo "Next, on the S-4:"
  [ $SHIM_RUNNING = 0 ] && echo "  - the app restarts with the panel shim, and again at the end without it"
  echo "  - $PROJECT is loaded: the project open now is dropped, saved or not. Save it on the S-4 first if it matters"
  echo "  - $PROJECT plays three times, $SECS s each, while its main out is recorded: as it is, with MODES in track"
  echo "    $TRACK's FILTER, and with BLEND as modulator $MOD's source"
  echo "  - $PROJECT is loaded again before the MODES take, before the BLEND take and at the end, which drops those"
  echo "    changes. Nothing is saved"
  printf 'Go on? [y/N] '
  read -r ans || ans=
  case $ans in y|Y|yes|YES) ;; *) die "stopped before changing anything" ;; esac
fi

step "3b. A copy of $PROJECT's project.json to this computer, before anything changes: $BACKUP_REL"
run keep
mkdir -p "$BACKUP_DIR" || die "can't make $BACKUP_DIR. Nothing was changed on the S-4"
if ! $SCP "$HOST:/tmp/s4demo/before.json" "$BACKUP"; then
  rm -f "$BACKUP"
  die "couldn't copy $PROJECT's project.json to $BACKUP_REL. Nothing was changed on the S-4"
fi
n_s4=$(on_s4 'wc -c < /tmp/s4demo/before.json') || n_s4=
n_here=$(wc -c < "$BACKUP")
if ! { [ -n "$n_s4" ] && [ $n_s4 -gt 0 ] && [ $n_s4 = $n_here ]; }; then
  rm -f "$BACKUP"
  die "the copy of $PROJECT's project.json came to $n_here bytes, the S-4's is ${n_s4:-?} (deleted it). Nothing was changed on the S-4"
fi
CHECKED=1

CHANGING=1
if [ $SHIM_RUNNING = 0 ]; then
  step "4. Starting the panel shim: the app restarts (device/panel-shim/README.md)"
  STARTED_SHIM=1
  on_s4 'cd /tmp/s4shim && sh shimctl.sh start' || die "the shim didn't start (see above); a reboot brings the stock app back"
  say "waiting for the app to settle (after a restart it has about 20 s of xruns)"
  run settle
else
  step "4. The panel shim runs already"
fi
run ready

step "5. Loading $PROJECT through the project browser (never saved, now or later)"
TOUCHED=1
run load
step "6. Track $TRACK, its FILTER page, a screenshot"
run prep

vtake() {   # NAME: a take, with the screen recorded from this computer if --video
  if [ $VIDEO = 1 ] && [ "$1" != asis ]; then
    mkdir -p "$DEST" || die "can't make $DEST"
    # one from an earlier run would pass for this one's if this recording fails
    rm -f "$DEST/${1}_video.png" "$DEST/${1}_video.s4v" || die "can't delete the old ${1}_video.png"
    say "recording the S-4's screen too (s4video.py, full size): ${1}_video.png"
    "$PY" "$ROOT/device/panel-shim/s4video.py" "$DEST/${1}_video.png" --host "$HOST" --secs $((SECS + 12)) --full \
      >"$DEST/${1}_video.log" 2>&1 &
    VPID=$!
    sleep 3
    run take "$1" --video
    say "waiting for the screen recording to end and become ${1}_video.png"
    if ! wait "$VPID"; then
      rm -f "$DEST/${1}_video.png"   # part of one can't be read: without it the page uses the screenshots
      say "the screen recording failed (tools/uploads/hidden/${1}_video.log): the video uses the screenshots"
    fi
    VPID=
  else
    run take "$1"
  fi
}

step "7. Recording $PROJECT as it is"
vtake asis
step "8. $PROJECT loaded again (no save), so this take too starts fresh; FILTER to MODES, its page, a recording"
run reload
run modes
vtake modes
step "9. $PROJECT loaded again (no save): FILTER as saved; modulator $MOD's source to BLEND, its page, a recording"
run reload
run blend
vtake blend
TAKEN=1; KEEP_W=1   # the three takes are in /tmp/s4demo/out: from here until they're copied, a failure keeps them

step "10. Screenshots to PNGs, and the list of captures (hidden.json)"
run convert
step "11. Copying the captures to tools/uploads/hidden/, before anything else"
INCOMING=$DEST/.incoming-demo_hidden   # an empty folder first, so a file from an earlier run can't pass for a new one
rm -rf "$INCOMING" && mkdir -p "$INCOMING" || die "can't make $INCOMING"
on_s4 'cd /tmp/s4demo/out && tar -cf - .' | (cd "$INCOMING" && tar -xf -) || die "copying the captures failed"
for f in hidden.json asis.wav modes.wav blend.wav filter_before.png modes_page.png mod_before.png blend_page.png; do
  [ -s "$INCOMING/$f" ] || die "$f didn't arrive"
done
for f in "$INCOMING"/*; do
  mv -f "$f" "$DEST/" || die "can't move $f into tools/uploads/hidden/"
done
rmdir "$INCOMING"
GOT=1; KEEP_W=0
ls -l "$DEST"

step "12. Modulator $MOD's source back, then $PROJECT loaded again without saving: that drops every change"
run mod_back
restore_s4 || die "loading $PROJECT again failed (its reason is above)"
TOUCHED=0

FINISHED=1
cleanup
echo
case $DIFF in
  no) echo "Done. Every capture is the S-4 playing $PROJECT. This script saved nothing, and $PROJECT on the S-4 is"
      echo "as it was (its copy from before the run: $BACKUP_REL)." ;;
  *) echo "Done. Every capture is the S-4 playing $PROJECT. This script saved nothing; read the note above about"
     echo "$PROJECT's folder on the S-4." ;;
esac
case $DIFF in no|same) ;; *) exit 2 ;; esac
echo "Next, from the repo's top folder: python tools/devserver.py 8000 . and open"
echo "http://localhost:8000/tools/demo_hidden.html in Chrome or Edge: it writes tools/uploads/s4tools-hidden-demo.webm."
